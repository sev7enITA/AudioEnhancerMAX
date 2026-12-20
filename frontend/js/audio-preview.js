window.aemAudioOutputTime = function (context, audioTime) {
    const stamp = context.getOutputTimestamp?.();
    if (stamp?.performanceTime > 0) {
        return {time:stamp.performanceTime + (audioTime - stamp.contextTime) * 1000, method:'output_timestamp'};
    }
    const latency = (context.baseLatency || 0) + (context.outputLatency || 0);
    return {time:performance.now() + (audioTime - context.currentTime + latency) * 1000,
        method:latency ? 'audio_clock_plus_reported_latency' : 'audio_clock'};
};

window.aemAudioPreview = function (controls, onSignal = () => {}, connectOutput) {
    const stopButton = controls.querySelector('[data-preview-stop]');
    const reportLink = controls.querySelector('[data-preview-evidence]');
    const Audio = window.AudioContext || window.webkitAudioContext;
    let active = null;
    let receiptUrl = null;
    const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
    const ms = value => Math.round(value * 100) / 100;

    function stop() {
        const session = active;
        active = null;
        stopButton.hidden = true;
        if (session) {
            session.abort.abort();
            session.route?.stop();
            void session.context.close().catch(() => {});
        }
    }

    function clear() {
        stop();
        if (receiptUrl) URL.revokeObjectURL(receiptUrl);
        receiptUrl = null;
        reportLink.hidden = true;
        reportLink.removeAttribute('href');
    }

    function begin() {
        clear();
        if (!Audio || !window.ReadableStream) return null;
        const started = performance.now();
        let context;
        try {
            context = new Audio();
        } catch {
            return null;
        }
        let route;
        try {
            route = connectOutput?.(context);
        } catch {
            void context.close().catch(() => {});
            return null;
        }
        const ready = (route?.ready || context.resume()).then(() => null, error => error);
        active = {context, ready, route, started, abort:new AbortController()};
        stopButton.hidden = false;
        return active;
    }

    function publish(evidence, result, client) {
        const report = {stream:evidence, result, browser:client};
        receiptUrl = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2) + '\n'],
            {type:'application/json'}));
        reportLink.href = receiptUrl;
        reportLink.download = 'AudioEnhancerMAX-preview-' + evidence.preview_id + '.json';
        reportLink.hidden = false;
    }

    async function stream(session, url, body) {
        const {context, ready, started, abort} = session;
        let metadata, complete, firstChunk, firstSignal, estimatedOutput, estimateMethod, lastNode;
        let frameCount = 0, gaps = 0, nextTime = 0, receivedAll = false;
        const keepGoing = () => {
            if (active !== session || abort.signal.aborted) throw new DOMException('Preview stopped.', 'AbortError');
        };

        async function packet(message) {
            keepGoing();
            if (message.type === 'error') throw new Error(message.message || 'The local preview stopped.');
            if (message.type === 'start' && !metadata) {
                if (message.format !== 'pcm_s16le' || ![1, 2].includes(message.channels)
                        || ![24000, 48000].includes(message.sample_rate)) throw new Error('Unsupported audio preview format.');
                metadata = message;
                return;
            }
            if (message.type === 'complete' && metadata && !complete) {
                if (message.stream.preview_id !== metadata.preview_id || message.stream.frame_count !== frameCount) {
                    throw new Error('The preview receipt does not match the audio received.');
                }
                complete = message;
                return;
            }
            if (message.type !== 'audio' || complete || !metadata || message.offset !== frameCount) {
                throw new Error('The audio preview arrived out of order.');
            }
            const received = performance.now();
            firstChunk ??= ms(received - started);
            // Bound scheduled audio and let fetch apply backpressure to the local producer.
            while (nextTime - context.currentTime > 1.25) {
                await sleep(40);
                keepGoing();
            }
            const {channels, sample_rate:rate} = metadata;
            const data = atob(message.pcm);
            if (!Number.isInteger(message.frames) || message.frames < 1 || message.frames > rate / 10
                    || data.length !== message.frames * channels * 2) throw new Error('An audio preview block is invalid.');
            const buffer = context.createBuffer(channels, message.frames, rate);
            for (let channel = 0; channel < channels; channel++) {
                const output = buffer.getChannelData(channel);
                for (let frame = 0; frame < output.length; frame++) {
                    const offset = (frame * channels + channel) * 2;
                    const signed = (data.charCodeAt(offset) | (data.charCodeAt(offset + 1) << 8)) << 16 >> 16;
                    output[frame] = signed / 32768;
                }
            }
            if (nextTime < context.currentTime + 0.006) {
                if (frameCount) gaps++;
                nextTime = context.currentTime + 0.06;
            }
            const node = context.createBufferSource();
            node.buffer = buffer;
            node.connect(session.route?.node || context.destination);
            node.onended = () => {
                node.disconnect();
                if (receivedAll && node === lastNode && active === session) stop();
            };
            node.start(nextTime);
            lastNode = node;
            if (message.first_signal !== null && firstSignal === undefined) {
                firstSignal = ms(received - started);
                if (session.route?.deviceCount) {
                    estimateMethod = 'routed_output_latency_unmeasured';
                    onSignal(null, firstSignal);
                } else {
                    const estimate = window.aemAudioOutputTime(context, nextTime + message.first_signal / rate);
                    estimatedOutput = ms(estimate.time - started);
                    estimateMethod = estimate.method;
                    onSignal(estimatedOutput, firstSignal);
                }
            }
            nextTime += buffer.duration;
            frameCount += message.frames;
        }

        try {
            const response = await fetch(url, {method:'POST', mode:'same-origin', cache:'no-store', redirect:'error',
                signal:abort.signal, headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                throw new Error(typeof error.detail === 'string' ? error.detail : 'The local preview could not start.');
            }
            const audioError = await ready;
            if (audioError) throw audioError;
            if (context.state !== 'running') throw new Error('The browser could not start audio playback.');
            if (!response.body) throw new Error('This browser did not open an audio stream.');
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let pending = '';
            while (true) {
                const part = await reader.read();
                if (part.done) break;
                pending += decoder.decode(part.value, {stream:true});
                let delimiter;
                while ((delimiter = pending.indexOf('\n')) >= 0) {
                    const line = pending.slice(0, delimiter);
                    pending = pending.slice(delimiter + 1);
                    await packet(JSON.parse(line));
                }
            }
            if (!complete || pending) throw new Error('The stream ended before a complete preview was verified.');
            keepGoing();
            receivedAll = true;
            const browser = {first_pcm_received_ms:firstChunk ?? null, first_signal_received_ms:firstSignal ?? null,
                estimated_first_output_ms:estimatedOutput ?? null, output_estimate_method:estimateMethod ?? null,
                scheduling_gaps:gaps, stream_completed_ms:ms(performance.now() - started)};
            publish(complete.stream, complete.result, browser);
            // The producer can finish after the last block was already played.
            if (context.currentTime >= nextTime) stop();
            return {...complete.result, stream:complete.stream, browser};
        } catch (error) {
            if (active === session) stop();
            throw error;
        }
    }

    stopButton.addEventListener('click', stop);
    return {begin, stream, stop, clear};
};
