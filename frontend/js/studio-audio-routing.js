window.aemStudioAudioRouting = function ({onRecord, onOutputChange, onOutputLost, canProbe}) {
    const byId = id => document.getElementById(id);
    const dialog = byId('studio-audio-devices-dialog');
    const form = byId('studio-audio-devices-form');
    const input = byId('studio-input-device');
    const output = byId('studio-output-devices');
    const systemOutput = byId('studio-output-default');
    const status = byId('studio-audio-devices-status');
    const trigger = byId('studio-audio-devices');
    const unlock = byId('studio-enable-devices');
    const picker = byId('studio-select-output');
    const apply = byId('studio-audio-devices-apply');
    const media = navigator.mediaDevices;
    const canRoute = typeof HTMLMediaElement.prototype.setSinkId === 'function';
    const canRecord = Boolean(media?.getUserMedia && window.MediaRecorder);
    let inputs = [];
    let outputs = [];
    let recording = false;
    let requesting = false;
    let returnFocus;
    let activeInput = '';
    let activeOutputs = [];
    let requestNumber = 0;

    function devicesOf(devices, kind) {
        const unique = new Map();
        for (const device of devices) {
            if (device.kind !== kind || !device.deviceId || ['default', 'communications'].includes(device.deviceId)) continue;
            unique.set(device.deviceId, {id:device.deviceId, label:device.label || ''});
        }
        return [...unique.values()].map(({id,label}, index) =>
            ({id,label:label || `${kind === 'audioinput' ? 'Input' : 'Output'} ${index + 1}`}));
    }

    function draftOutputs() {
        return [...output.querySelectorAll('input:checked')].map(element => element.value);
    }

    function renderDevices(inputId, outputIds, useDefault) {
        const knownInput = inputs.some(device => device.id === inputId);
        input.replaceChildren(new Option('System default', ''), ...inputs.map(({id,label}) => new Option(label,id)));
        if (inputId && !knownInput) input.add(new Option('Selected input unavailable', inputId));
        input.value = inputId;
        systemOutput.checked = useDefault;
        const unavailable = outputIds.filter(id => !outputs.some(device => device.id === id));
        output.replaceChildren(...[
            ...outputs,
            ...unavailable.map(id => ({id, label:'Selected output unavailable'})),
        ].map(device => {
            const label = document.createElement('label');
            label.className = 'studio-inline';
            const check = document.createElement('input');
            check.type = 'checkbox';
            check.value = device.id;
            check.checked = outputIds.includes(device.id);
            label.append(check, document.createTextNode(device.label));
            return label;
        }));
        input.disabled = !canRecord;
        systemOutput.disabled = !canRoute;
        picker.hidden = !canRoute || typeof media?.selectAudioOutput !== 'function';
        unlock.hidden = !media?.getUserMedia || Boolean(inputs.length && (outputs.length || !canRoute));
        byId('studio-device-permissions-note').hidden = unlock.hidden;
        byId('studio-output-unavailable').hidden = canRoute && outputs.length > 0;
        byId('studio-output-unavailable').textContent = canRoute
            ? 'Additional outputs appear when this app can access their device names.'
            : 'This runtime follows the macOS or browser system output.';
        trigger.textContent = activeOutputs.length ? `Audio Devices · ${activeOutputs.length} out` : 'Audio Devices';
    }

    async function refresh(fromDeviceChange = false) {
        if (!media?.enumerateDevices) return;
        const current = ++requestNumber;
        const devices = await media.enumerateDevices();
        if (current !== requestNumber) return;
        inputs = devicesOf(devices, 'audioinput');
        outputs = canRoute ? devicesOf(devices, 'audiooutput') : [];
        if (dialog.open) renderDevices(input.value, draftOutputs(), systemOutput.checked);
        if (fromDeviceChange && activeOutputs.some(id => !outputs.some(device => device.id === id))) {
            onOutputLost('A selected output is unavailable. Playback stopped. Open Audio Devices to change the route.');
        }
    }

    function handleError(error) {
        status.textContent = error.message || 'The selected audio device could not be opened.';
    }

    function open(forRecording = false) {
        if (dialog.open) return;
        recording = forRecording;
        returnFocus = document.activeElement;
        byId('studio-audio-devices-title').textContent = forRecording ? 'Record Audio' : 'Audio Devices';
        apply.textContent = forRecording ? 'Start Recording' : 'Apply';
        status.textContent = '';
        renderDevices(activeInput, activeOutputs, activeOutputs.length === 0);
        dialog.showModal();
        (forRecording && canRecord ? input : systemOutput.disabled ? apply : systemOutput).focus();
        void refresh().catch(handleError);
    }

    trigger.addEventListener('click', () => open());
    byId('studio-audio-devices-close').addEventListener('click', () => dialog.close());
    byId('studio-refresh-devices').addEventListener('click', () => {
        status.textContent = '';
        void refresh().catch(handleError);
    });
    dialog.addEventListener('close', () => {
        returnFocus?.focus({preventScroll:true});
        if (!document.activeElement || document.activeElement === document.body) trigger.focus({preventScroll:true});
    });
    systemOutput.addEventListener('change', () => {
        if (systemOutput.checked) for (const device of output.querySelectorAll('input')) device.checked = false;
        else if (!draftOutputs().length) output.querySelector('input')?.focus();
    });
    output.addEventListener('change', () => { systemOutput.checked = !draftOutputs().length; });
    unlock.addEventListener('click', async () => {
        if (requesting) return;
        if (!canProbe()) {
            status.textContent = 'Finish the current recording before refreshing device access.';
            return;
        }
        requesting = unlock.disabled = true;
        status.textContent = 'Requesting access to list audio devices…';
        try {
            const stream = await media.getUserMedia({audio:true});
            try { await refresh(); }
            finally { stream.getTracks().forEach(track => track.stop()); }
            status.textContent = 'Device list updated.';
        } catch (error) {
            handleError(error);
        } finally {
            requesting = unlock.disabled = false;
            unlock.hidden = Boolean(inputs.length && (outputs.length || !canRoute));
            byId('studio-device-permissions-note').hidden = unlock.hidden;
        }
    });
    picker.addEventListener('click', async () => {
        try {
            const device = await media.selectAudioOutput();
            await refresh();
            if (!outputs.some(({id}) => id === device.deviceId)) {
                outputs.push({id:device.deviceId, label:device.label || 'Selected output'});
            }
            renderDevices(input.value, [...new Set([...draftOutputs(), device.deviceId])], false);
        } catch (error) {
            handleError(error);
        }
    });
    media?.addEventListener('devicechange', () => void refresh(true).catch(() => {}));

    form.addEventListener('submit', event => {
        event.preventDefault();
        try {
            if (requesting) return;
            const requestedInput = input.value;
            const requestedOutputs = systemOutput.checked ? [] : draftOutputs();
            if (!systemOutput.checked && !requestedOutputs.length) throw new Error('Choose an output or use System default.');
            if (requestedInput && !inputs.some(device => device.id === requestedInput)) {
                throw new Error('The selected input is unavailable. Choose a connected device.');
            }
            if (requestedOutputs.some(id => !outputs.some(device => device.id === id))) {
                throw new Error('The selected output is unavailable. Choose a connected device.');
            }
            const outputChanged = JSON.stringify(activeOutputs) !== JSON.stringify(requestedOutputs);
            activeInput = requestedInput;
            activeOutputs = requestedOutputs;
            if (outputChanged) onOutputChange();
            trigger.textContent = activeOutputs.length ? `Audio Devices · ${activeOutputs.length} out` : 'Audio Devices';
            dialog.close();
            if (recording) onRecord(activeInput);
        } catch (error) {
            handleError(error);
        }
    });

    function playback(context) {
        if (!activeOutputs.length) {
            return {node:context.destination, ready:context.resume(), stop() {}, deviceCount:0};
        }
        const selected = [...activeOutputs];
        const destination = context.createMediaStreamDestination();
        const sinks = [];
        let closed = false;
        function stop() {
            if (closed) return;
            closed = true;
            destination.stream.getTracks().forEach(track => track.stop());
            for (const player of sinks) {
                player.pause();
                player.srcObject = null;
            }
        }
        const ready = Promise.all([context.resume(), ...selected.map(async id => {
            const player = new Audio();
            sinks.push(player);
            player.addEventListener('error', () => {
                if (!closed) onOutputLost('A selected output stopped. Open Audio Devices to review the route.');
            });
            await player.setSinkId(id);
            if (closed) return;
            player.srcObject = destination.stream;
            await player.play();
        })]).catch(() => {
            stop();
            throw new Error('A selected output could not start. Open Audio Devices to review the route.');
        });
        return {node:destination, ready, stop, deviceCount:selected.length};
    }

    return {open, playback, hasCustomOutput:() => activeOutputs.length > 0};
};
