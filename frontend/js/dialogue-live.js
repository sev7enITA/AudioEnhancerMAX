window.aemDialogueLive = function (controls, tell) {
    const interrupt = controls.querySelector('[data-live-interrupt]');
    const resume = controls.querySelector('[data-live-resume]');
    const stopButton = controls.querySelector('[data-live-stop]');
    const voice = controls.querySelector('[data-live-voice]');
    const voiceStatus = document.getElementById('dialogue-microphone-status');
    const evidence = controls.querySelector('[data-live-evidence]');
    const RATE = 24000;
    const milliseconds = value => Math.round(value * 100) / 100;
    let active = null, reportUrl = null;
    const aborted = () => new DOMException('Dialogue preview stopped.', 'AbortError');

    function buttons() {
        const phase = active?.phase;
        interrupt.hidden = resume.hidden = stopButton.hidden = !phase;
        interrupt.disabled = phase !== 'playing';
        resume.disabled = phase !== 'paused';
        stopButton.disabled = phase === 'stopping' || phase === 'finishing';
        voice.hidden = !phase || !navigator.mediaDevices?.getUserMedia;
        voice.disabled = !phase || ['opening', 'stopping', 'finishing'].includes(phase);
        voice.setAttribute('aria-pressed', String(Boolean(active?.mic)));
        voice.textContent = active?.mic ? 'Turn off microphone' : 'Enable voice interruption';
        if (!phase) voiceStatus.hidden = true;
    }

    function closeAudio(session) {
        stopMicrophone(session);
        if (session.node) session.node.disconnect();
        if (session.context.state !== 'closed') void session.context.close().catch(() => {});
    }

    function dispose(session) {
        closeAudio(session);
        clearTimeout(session.stopTimer);
        if (session.socket && session.socket.readyState < WebSocket.CLOSING) session.socket.close();
        if (active === session) {
            active = null;
            buttons();
        }
    }

    function clear() {
        if (active) {
            active.phase = 'stopping';
            dispose(active);
        }
        if (reportUrl) URL.revokeObjectURL(reportUrl);
        reportUrl = null;
        evidence.hidden = true;
        evidence.removeAttribute('href');
    }

    function begin() {
        clear();
        if (!window.AudioContext || !window.AudioWorkletNode || !window.WebSocket || !window.isSecureContext) return null;
        const started = performance.now();
        let context;
        try {
            context = new AudioContext({sampleRate:RATE});
        } catch {
            return null;
        }
        if (!context.audioWorklet || context.sampleRate !== RATE) {
            void context.close().catch(() => {});
            return null;
        }
        const ready = context.resume().then(() => null, error => error);
        active = {context, ready, started, phase:'opening', offset:0, events:[], checkpoint:null, pending:null,
            captureId:0, voiceOwner:null, lastUsedEdge:0};
        buttons();
        return active;
    }

    function transmit(session, packet) {
        session.socket.send(JSON.stringify(packet));
    }

    function microphoneStatus(message) {
        voiceStatus.hidden = !message;
        voiceStatus.textContent = message;
    }

    function stopMicrophone(session, notify = false, message = '') {
        const mic = session.mic;
        if (!mic) return;
        session.mic = null;
        session.latestEdge = session.voiceOwner = null;
        mic.source?.disconnect();
        mic.media?.getTracks().forEach(track => track.stop());
        session.node?.port.postMessage({type:'microphone', enabled:false});
        if (notify && mic.requested && session.socket?.readyState === WebSocket.OPEN) {
            transmit(session, {type:'microphone_off'});
        }
        microphoneStatus(message);
        if (active === session) buttons();
    }

    async function toggleMicrophone() {
        const session = active;
        if (!session || voice.disabled) return;
        if (session.mic) {
            stopMicrophone(session, true, 'Microphone off. The playback controls are available.');
            return;
        }
        const mic = {id:++session.captureId};
        session.mic = mic;
        buttons();
        microphoneStatus('Requesting microphone access for local speech detection…');
        try {
            const media = await navigator.mediaDevices.getUserMedia({video:false, audio:{
                echoCancellation:true, noiseSuppression:true, autoGainControl:false, channelCount:{ideal:1},
            }});
            if (session.mic !== mic || active !== session || session.phase === 'finishing') {
                media.getTracks().forEach(track => track.stop());
                return;
            }
            mic.media = media;
            const track = media.getAudioTracks()[0];
            if (!track || track.readyState !== 'live') throw new Error('No active microphone.');
            track.addEventListener('ended', () => {
                if (session.mic === mic) stopMicrophone(session, true, 'Microphone disconnected. Use the playback controls.');
            }, {once:true});
            mic.requested = true;
            transmit(session, {type:'microphone_on', capture_id:mic.id,
                echo_cancellation:track.getSettings?.().echoCancellation ?? null});
        } catch {
            if (session.mic === mic) stopMicrophone(session, false, 'Microphone access is unavailable. Use the playback controls.');
        }
    }

    function control(kind, edge = null) {
        const session = active;
        if (!session || session.phase !== (kind === 'interrupt' ? 'playing' : 'paused')) return;
        const entry = {id:session.events.length + 1, type:kind, sentAt:performance.now(),
            source:edge ? 'voice' : 'manual'};
        if (edge) {
            entry.edge_id = edge.id;
            entry.detected_graph_frame = edge.detected_graph_frame;
            entry.candidate_graph_frame = edge.candidate_graph_frame;
            session.lastUsedEdge = edge.id;
        } else if (session.latestEdge) {
            session.lastUsedEdge = session.latestEdge.id;
        }
        session.voiceOwner = kind === 'interrupt' && edge ? edge.capture_id : null;
        session.events.push(entry);
        session.pending = entry;
        session.phase = kind === 'interrupt' ? 'interrupting' : 'resuming';
        buttons();
        session.node.port.postMessage({type:kind, id:entry.id});
        const packet = {type:kind, id:entry.id, source:entry.source};
        if (edge) packet.edge_id = edge.id;
        if (kind === 'resume') packet.frame = session.checkpoint;
        transmit(session, packet);
    }

    function reactToVoice(session) {
        const edge = session.latestEdge;
        if (!edge || edge.id <= session.lastUsedEdge || edge.capture_id !== session.mic?.id) return;
        if (session.context.currentTime * RATE - edge.detected_graph_frame > RATE / 2) return;
        if (edge.edge === 'speech_start' && session.phase === 'playing') control('interrupt', edge);
        if (edge.edge === 'speech_end' && session.phase === 'paused' && session.voiceOwner === edge.capture_id) {
            control('resume', edge);
        }
    }

    function finishControl(session) {
        const entry = session.pending;
        if (entry?.graph_ack_ms === undefined || entry.server_ack_ms === undefined) return;
        session.pending = null;
        session.phase = entry.type === 'interrupt' ? 'paused' : 'playing';
        if (session.phase === 'paused') {
            tell(`Live audio interrupted${entry.source === 'voice' ? ' by speech' : ''} · frame ${entry.frame}`);
        } else {
            tell(`Live audio resumed${entry.source === 'voice' ? ' after silence' : ''} · frame ${entry.frame}`);
        }
        buttons();
        reactToVoice(session);
    }

    function output(session, graphFrame) {
        return window.aemAudioOutputTime(session.context, graphFrame / RATE);
    }

    function graphEvent(session, packet) {
        if (session.phase === 'stopping') return;
        if (packet.type === 'microphone') {
            if (!session.mic?.running) return;
            if (session.socket.bufferedAmount > 24576) {
                stopMicrophone(session, true, 'Speech detection fell behind. Use the playback controls.');
            } else {
                session.socket.send(packet.data);
            }
        } else if (packet.type === 'signal') {
            session.first = milliseconds(Math.max(0, output(session, packet.graphFrame).time - session.started));
            if (session.phase === 'playing') tell(`Live audio playing · first audio ≈ ${Math.round(session.first)} ms`);
        } else if (packet.type === 'played') {
            transmit(session, {type:'played', frame:packet.frame});
        } else if (packet.type === 'control') {
            const entry = session.pending;
            if (!entry || entry.id !== packet.id) throw new Error('The playback control acknowledgement is inconsistent.');
            const estimate = output(session, packet.graphFrame);
            Object.assign(entry, {frame:packet.frame, graph_frame:packet.graphFrame,
                graph_ack_ms:milliseconds(performance.now() - entry.sentAt),
                estimated_output_ms:milliseconds(Math.max(0, estimate.time - entry.sentAt)),
                output_method:estimate.method});
            if (entry.type === 'interrupt') {
                session.checkpoint = packet.frame;
                transmit(session, {type:'checkpoint', id:entry.id, frame:packet.frame});
            } else if (packet.frame !== session.checkpoint) {
                throw new Error('The live take did not resume at the interruption frame.');
            }
            finishControl(session);
        } else if (packet.type === 'finish') {
            session.phase = 'finishing';
            stopMicrophone(session);
            if (session.pending) {
                session.pending.playback_finished_before_control = true;
                session.pending = null;
            }
            session.underruns = packet.underruns;
            session.tailDelay = Math.max(0, output(session, packet.graphFrame).time - performance.now()) + 25;
            buttons();
            transmit(session, {type:'finish', frame:packet.frame});
        }
    }

    function receiveAudio(session, packet) {
        if (packet.offset !== session.offset || !Number.isInteger(packet.frames)
                || packet.frames <= 0 || packet.frames > RATE / 10) throw new Error('The live audio arrived out of order.');
        const bytes = atob(packet.pcm);
        if (bytes.length !== packet.frames * 2) throw new Error('A live audio block is invalid.');
        const pcm = new Float32Array(packet.frames);
        for (let frame = 0; frame < pcm.length; frame++) {
            const i = frame * 2;
            pcm[frame] = ((bytes.charCodeAt(i) | (bytes.charCodeAt(i + 1) << 8)) << 16 >> 16) / 32768;
        }
        session.offset += packet.frames;
        session.node.port.postMessage({type:'pcm', pcm}, [pcm.buffer]);
    }

    function publish(session, packet) {
        const browser = {
            estimated_first_output_ms:session.first ?? null,
            underruns:session.underruns ?? null,
            controls:session.events.map(({sentAt, ...entry}) => ({
                ...entry, initiated_ms:milliseconds(sentAt - session.started),
            })),
        };
        reportUrl = URL.createObjectURL(new Blob([JSON.stringify({
            server:packet.report, server_report_url:packet.report_url, browser,
        }, null, 2) + '\n'], {type:'application/json'}));
        evidence.href = reportUrl;
        evidence.download = 'AudioEnhancerMAX-live-' + packet.report.session_id + '.json';
        evidence.hidden = false;
        return browser;
    }

    function stop() {
        const session = active;
        if (!session || ['stopping', 'finishing'].includes(session.phase)) return;
        session.phase = 'stopping';
        buttons();
        closeAudio(session);
        if (session.socket?.readyState === WebSocket.OPEN) {
            transmit(session, {type:'stop'});
            session.stopTimer = setTimeout(() => dispose(session), 3000);
        } else {
            dispose(session);
        }
    }

    async function stream(session, draft) {
        try {
            const [audioError] = await Promise.all([session.ready,
                session.context.audioWorklet.addModule('/static/js/dialogue-audio-worklet.js')]);
            if (active !== session || session.phase === 'stopping') throw aborted();
            if (audioError) throw new Error('The browser could not start live audio playback.');
            const node = new AudioWorkletNode(session.context, 'aem-dialogue-audio', {
                numberOfInputs:1, numberOfOutputs:1, channelCount:1, channelCountMode:'explicit', outputChannelCount:[1],
            });
            session.node = node;
            node.connect(session.context.destination);
            const address = new URL('/api/tts/dialogue/live', location.href);
            address.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
            const socket = new WebSocket(address, 'aemax-dialogue.v1');
            session.socket = socket;
            const result = await new Promise((resolve, reject) => {
                socket.addEventListener('open', () => transmit(session, {type:'start', request:draft}));
                socket.addEventListener('close', () => reject(session.phase === 'stopping' ? aborted()
                    : new Error('The local Dialogue connection closed before playback finished.')));
                node.port.onmessage = ({data}) => {
                    try { graphEvent(session, data); } catch (error) { reject(error); }
                };
                node.onprocessorerror = () => reject(new Error('The browser stopped the live audio processor.'));
                socket.addEventListener('message', ({data}) => {
                    if (active !== session) return;
                    try {
                        const packet = JSON.parse(data);
                        if (packet.type === 'start') {
                            if (packet.sample_rate !== RATE || packet.format !== 'pcm_s16le') throw new Error('Unsupported live audio format.');
                            session.id = packet.session_id;
                            if (session.phase !== 'stopping') session.phase = 'playing';
                            buttons();
                        } else if (packet.type === 'audio' && session.phase !== 'stopping') {
                            receiveAudio(session, packet);
                        } else if (packet.type === 'rendered' && session.phase !== 'stopping') {
                            if (packet.frames !== session.offset) throw new Error('The completed audio is missing samples.');
                            node.port.postMessage({type:'end', frame:packet.frames});
                        } else if (packet.type === 'ack' && session.phase !== 'stopping') {
                            const entry = session.phase === 'finishing' ? session.events.at(-1) : session.pending;
                            if (!entry || packet.event.id !== entry.id) throw new Error('The live server acknowledgement is inconsistent.');
                            entry.server_ack_ms = milliseconds(performance.now() - entry.sentAt);
                            if (session.phase !== 'finishing') finishControl(session);
                        } else if (packet.type === 'microphone_ready' && session.mic?.id === packet.capture_id) {
                            const mic = session.mic;
                            mic.source = session.context.createMediaStreamSource(mic.media);
                            mic.source.connect(node);
                            mic.running = true;
                            node.port.postMessage({type:'microphone', enabled:true});
                            microphoneStatus('Microphone on · speech pauses playback and silence resumes it.');
                        } else if (packet.type === 'microphone_unavailable' && session.mic?.id === packet.capture_id) {
                            stopMicrophone(session, false, 'Local speech detection is unavailable. Use the playback controls.');
                        } else if (packet.type === 'voice_edge' && session.mic?.id === packet.event.capture_id) {
                            session.latestEdge = packet.event;
                            reactToVoice(session);
                        } else if (packet.type === 'receipt') {
                            if (packet.report.session_id !== session.id) throw new Error('The live session receipt is inconsistent.');
                            const browser = publish(session, packet);
                            if (packet.report.status === 'complete') {
                                resolve({...packet.report.render.result, browser});
                            } else {
                                reject(packet.report.status === 'stopped' ? aborted() : new Error(packet.message || 'Live Dialogue did not finish.'));
                            }
                        } else if (packet.type === 'error') {
                            throw new Error(packet.message);
                        }
                    } catch (error) { reject(error); }
                });
            });
            await new Promise(resolve => setTimeout(resolve, session.tailDelay || 0));
            return result;
        } catch (error) {
            if (session.phase === 'stopping') throw aborted();
            throw error;
        } finally {
            dispose(session);
        }
    }

    interrupt.addEventListener('click', () => control('interrupt'));
    resume.addEventListener('click', () => control('resume'));
    stopButton.addEventListener('click', stop);
    voice.addEventListener('click', () => void toggleMicrophone());
    document.addEventListener('visibilitychange', () => {
        if (active && document.hidden) stopMicrophone(active, true, 'Microphone off while Dialogue is in the background.');
    });
    return {begin, clear, stop, stream};
};
