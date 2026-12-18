(() => {
    const byId = id => document.getElementById(id);
    const panel = byId('dialogue-conversation');
    const tool = byId('dialogue-tool');
    const script = byId('dialogue-controls');
    const start = byId('dialogue-conversation-start');
    const end = byId('dialogue-conversation-end');
    const status = byId('dialogue-conversation-status');
    const language = byId('dialogue-conversation-language');
    const notes = byId('dialogue-conversation-context');
    const licenseReference = byId('dialogue-conversation-license');
    const licenseScope = byId('dialogue-conversation-license-scope');
    language.addEventListener('change', () => {
        licenseReference.value = '';
        licenseScope.value = '';
    });
    const report = byId('dialogue-conversation-report');
    const transcript = byId('dialogue-conversation-transcript');
    const RATE = 24000;
    let active = null, receiptUrl = null;
    const tell = message => { status.textContent = message; };

    function sync() {
        start.disabled = script.disabled || Boolean(active);
        language.disabled = notes.disabled = licenseReference.disabled = licenseScope.disabled = Boolean(active);
        end.hidden = !active;
        end.disabled = Boolean(active?.stopping);
    }

    function send(session, data) {
        if (session.socket?.readyState === WebSocket.OPEN) {
            session.socket.send(typeof data === 'string' || data instanceof ArrayBuffer ? data : JSON.stringify(data));
        }
    }

    function releaseAudio(session) {
        if (session.released) return;
        session.released = true;
        session.media?.getTracks().forEach(track => track.stop());
        session.source?.disconnect();
        session.node?.port.postMessage({type:'microphone', enabled:false});
        session.node?.disconnect();
        if (session.context.state !== 'closed') void session.context.close().catch(() => {});
    }

    function dispose(session) {
        if (active !== session) return;
        active = null;
        clearTimeout(session.timer);
        session.preflight.abort();
        releaseAudio(session);
        if (session.socket?.readyState < WebSocket.CLOSING) session.socket.close();
        script.disabled = false;
        sync();
    }

    function stop() {
        const session = active;
        if (!session || session.stopping) return;
        session.stopping = true;
        tell('Ending local conversation…');
        sync();
        releaseAudio(session);
        if (session.socket?.readyState === WebSocket.OPEN) {
            send(session,{type:'stop'});
            session.timer = setTimeout(() => {
                if (active !== session) return;
                tell('Conversation ended.');
                dispose(session);
            }, 2500);
        } else {
            tell('Conversation ended.');
            dispose(session);
        }
    }

    function line(session, turn, role, text) {
        const key = turn + ':' + role;
        if (!session.lines.has(key)) {
            const row = document.createElement('li');
            const title = document.createElement('strong');
            title.textContent = role;
            const body = document.createElement('p');
            row.append(title,body);
            transcript.append(row);
            transcript.hidden = false;
            session.lines.set(key,body);
        }
        session.lines.get(key).textContent = text;
    }

    function clearTranscript() {
        transcript.replaceChildren();
        transcript.hidden = true;
    }

    function clearEvidence() {
        if (receiptUrl) URL.revokeObjectURL(receiptUrl);
        receiptUrl = null;
        report.removeAttribute('href');
        report.hidden = true;
    }

    function saveEvidence(packet) {
        clearEvidence();
        receiptUrl = URL.createObjectURL(new Blob([packet.report_json ?? JSON.stringify(packet.report,null,2)],
            {type:'application/json'}));
        report.href = receiptUrl;
        report.download = 'AudioEnhancerMAX-conversation-' + packet.report.session_id + '.json';
        report.textContent = packet.report.receipt_signature
            ? 'Download signed conversation report' : 'Download unsigned conversation report';
        report.hidden = false;
    }

    function audio(session, packet) {
        if (packet.turn !== session.turn) return;
        const data = atob(packet.pcm);
        if (packet.offset !== session.offset || !Number.isInteger(packet.frames) || packet.frames <= 0
                || packet.frames > RATE / 10 || data.length !== packet.frames * 2) {
            throw new Error('The local voice stream arrived out of order.');
        }
        const pcm = new Float32Array(packet.frames);
        for (let frame=0; frame<pcm.length; frame++) {
            const i = frame * 2;
            pcm[frame] = ((data.charCodeAt(i) | data.charCodeAt(i+1) << 8) << 16 >> 16) / 32768;
        }
        session.offset += packet.frames;
        session.node.port.postMessage({type:'pcm', turn:packet.turn, pcm}, [pcm.buffer]);
    }

    function packet(session, data) {
        if (data.type === 'receipt') {
            if (!session.started) clearTranscript();
            saveEvidence(data);
            const finishes = {turn_limit:'Conversation reached its turn limit.',
                time_limit:'Conversation reached its time limit.', timed_out:'The local audio stream timed out.'};
            tell(data.message || finishes[data.report.status] || 'Conversation ended.');
            dispose(session);
        } else if (data.type === 'error') {
            throw new Error(data.message);
        } else if (session.stopping) {
            return;
        } else if (data.type === 'preparing') {
            tell('Loading local speech and response models…');
        } else if (data.type === 'start') {
            if (data.sample_rate !== RATE) throw new Error('Unsupported conversation audio format.');
            session.started = true;
            clearTranscript();
            clearEvidence();
            session.node.port.postMessage({type:'microphone', enabled:true});
            tell('Listening locally. Speak now.');
        } else if (data.type === 'listening') {
            tell('Hearing your turn…');
        } else if (data.type === 'working') {
            tell('Transcribing locally…');
        } else if (data.type === 'transcript') {
            line(session,data.turn,'You',data.text);
            if (data.final) tell('Preparing a local reply…');
        } else if (data.type === 'reply') {
            session.turn = data.turn;
            session.offset = 0;
            session.node.port.postMessage(data);
        } else if (data.type === 'answer') {
            line(session,data.turn,'Dialogue',data.text);
        } else if (data.type === 'audio') {
            audio(session,data);
        } else if (data.type === 'reply_end' && data.turn === session.turn) {
            if (data.frames !== session.offset) throw new Error('The local reply is missing audio samples.');
            session.node.port.postMessage({type:'end',turn:data.turn,frame:data.frames});
        } else if (data.type === 'discard') {
            session.node.port.postMessage(data);
            if (data.turn === session.turn) session.turn = null;
        } else if (data.type === 'ready') {
            tell('Listening locally. Speak when ready.');
        } else if (data.type === 'notice') {
            tell(data.message);
        }
    }

    function graph(session, data) {
        if (active !== session || session.stopping) return;
        if (data.type === 'microphone') {
            if (session.socket.bufferedAmount > 24576) {
                stop();
                tell('Live audio fell behind. Start a new conversation.');
            } else send(session,data.data);
        } else if (data.turn === session.turn && data.type === 'signal') {
            send(session,{type:'first_audio',turn:data.turn,graph_frame:data.graphFrame});
            tell('Dialogue is answering locally…');
        } else if (data.turn === session.turn && ['played','finish'].includes(data.type)) {
            send(session,{type:data.type === 'finish' ? 'finished' : 'played',turn:data.turn,frame:data.frame});
        }
    }

    async function begin() {
        if (active || script.disabled) return;
        const reference = licenseReference.value.trim();
        const scope = licenseScope.value;
        if (Boolean(reference) !== Boolean(scope)) {
            tell('Enter a voice license reference and choose a scope, or leave both blank.');
            return;
        }
        if (!window.AudioWorkletNode || !navigator.mediaDevices?.getUserMedia || !window.isSecureContext) {
            tell('Live microphone audio requires a supported local browser.');
            return;
        }
        let context;
        try {
            context = new AudioContext({sampleRate:RATE});
        } catch {
            tell('This browser could not start the conversation audio engine.');
            return;
        }
        const configuration = {language:language.value, context:notes.value,
            voice_license:reference ? {reference, scope} : null};
        const session = {context, lines:new Map(), turn:null, preflight:new AbortController(), started:false};
        active = session;
        script.disabled = true;
        sync();
        tell('Checking local voice conversation…');
        try {
            const ready = context.resume().then(() => null, error => error);
            const response = await fetch('/api/tts/dialogue/conversation',{
                cache:'no-store', signal:session.preflight.signal,
            });
            if (!response.ok) throw new Error('Could not check the local conversation engine.');
            const capability = await response.json();
            if (active !== session) return;
            if (!capability.available) {
                throw new Error(capability.reason || 'The local conversation engine is unavailable.');
            }
            if (await ready || context.sampleRate !== RATE) {
                throw new Error('The browser could not open the required audio format.');
            }
            if (active !== session) return;
            tool.querySelectorAll('audio').forEach(audio => audio.pause());
            tell('Requesting microphone access…');
            const media = await navigator.mediaDevices.getUserMedia({video:false,audio:{
                echoCancellation:true, noiseSuppression:true, autoGainControl:false, channelCount:{ideal:1},
            }});
            if (active !== session) {
                media.getTracks().forEach(track => track.stop());
                return;
            }
            session.media = media;
            await context.audioWorklet.addModule('/static/js/dialogue-audio-worklet.js');
            if (active !== session) return;
            const track = media.getAudioTracks()[0];
            if (!track || track.readyState !== 'live') throw new Error('No active microphone.');
            track.addEventListener('ended', () => {if (active === session) stop();},{once:true});
            const node = new AudioWorkletNode(context,'aem-dialogue-audio',{
                numberOfInputs:1, numberOfOutputs:1, channelCount:1, channelCountMode:'explicit',
                outputChannelCount:[1], processorOptions:{conversation:true},
            });
            session.node = node;
            session.source = context.createMediaStreamSource(media);
            session.source.connect(node);
            node.connect(context.destination);
            node.port.onmessage = ({data}) => graph(session,data);
            node.onprocessorerror = () => {
                if (active !== session) return;
                stop();
                tell('The browser stopped the conversation audio processor.');
            };
            const url = new URL('/api/tts/dialogue/conversation', location.href);
            url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
            const socket = new WebSocket(url,'aemax-dialogue.v1');
            session.socket = socket;
            socket.addEventListener('open', () => send(session,{
                type:'start', ...configuration,
                echo_cancellation:track.getSettings?.().echoCancellation ?? null,
            }));
            socket.addEventListener('message', ({data}) => {
                if (active !== session) return;
                try { packet(session,JSON.parse(data)); }
                catch (error) { tell(error.message); dispose(session); }
            });
            socket.addEventListener('close', () => {
                if (active !== session) return;
                tell(session.stopping ? 'Conversation ended.' : 'The local conversation connection closed.');
                dispose(session);
            });
        } catch (error) {
            if (active !== session) return;
            tell(error.name === 'NotAllowedError' ? 'Microphone access is required to start a conversation.' : error.message);
            dispose(session);
        }
    }

    start.addEventListener('click', () => void begin());
    end.addEventListener('click',stop);
    panel.addEventListener('toggle', () => {if (!panel.open) stop();});
    tool.addEventListener('toggle', () => {if (!tool.open) stop();});
    document.addEventListener('visibilitychange', () => {if (document.hidden) stop();});
    new MutationObserver(() => {
        if (!byId('tts-panel').classList.contains('active')) stop();
    }).observe(byId('tts-panel'),{attributes:true,attributeFilter:['class']});
    new MutationObserver(sync).observe(script,{attributes:true,attributeFilter:['disabled']});
})();
