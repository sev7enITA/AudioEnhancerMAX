(() => {
    'use strict';
    const el = id => document.getElementById(id);
    const root = '/api/voice-production';
    const json = async (path, body) => {
        const reply = await fetch(root + path, body === undefined ? {cache:'no-store'} : {
            method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
        });
        const data = await reply.json();
        if (!reply.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the values and try again.');
        return data;
    };
    const size = value => new Intl.NumberFormat(undefined, {maximumFractionDigits:2}).format(value / 2 ** 30) + ' GiB';
    const design = el('voice-design-form');
    const player = el('voice-design-preview');
    const designStatus = el('voice-design-status');
    const save = el('voice-design-save');
    let candidate;
    design.addEventListener('submit', event => {
        event.preventDefault();
        const values = Object.fromEntries(new FormData(design));
        values.seed = values.seed === '' ? null : Number(values.seed);
        const submit = design.querySelector('button[type="submit"]');
        submit.disabled = true;
        save.disabled = true;
        designStatus.textContent = 'Rendering on this Mac…';
        void json('/design', values).then(result => {
            candidate = result;
            player.src = result.audio_url;
            player.hidden = false;
            save.disabled = false;
            designStatus.textContent = `Seed ${result.seed}. Listen before saving the voice reference.`;
        }).catch(error => {
            save.disabled = !candidate;
            designStatus.textContent = error.message;
        }).finally(() => { submit.disabled = false; });
    });
    save.addEventListener('click', () => {
        if (!candidate) return;
        save.disabled = true;
        void json(`/design/${candidate.id}/accept`, {reference_sha256:candidate.reference_sha256}).then(result => {
            designStatus.textContent = `${result.name} is available in the local voice selector.`;
            void window.loadTTSEngines?.();
            if (el('narration-control').open) void showNarrations();
        }).catch(error => { designStatus.textContent = error.message; save.disabled = false; });
    });

    const selectedVoice = el('tts-voice');
    const managedProfiles = el('voice-profile-manage');
    const withdraw = el('voice-profile-withdraw');
    const profileId = () => managedProfiles.value;
    const exportVoice = el('voice-profile-export');
    function updateProfileActions() {
        const option = managedProfiles.selectedOptions[0];
        withdraw.disabled = !profileId() || option.disabled;
        exportVoice.disabled = withdraw.disabled || option.dataset.source !== 'audioenhancer';
    }
    window.addEventListener('voice-profiles-updated', event => {
        const { profiles, selectedId } = event.detail;
        const previous = selectedId || profileId();
        managedProfiles.replaceChildren(new Option('Choose a saved profile', ''));
        for (const profile of profiles) {
            const label = profile.revoked_at ? `${profile.name} — consent withdrawn` : profile.name;
            const option = new Option(label, profile.id);
            option.disabled = Boolean(profile.revoked_at);
            option.dataset.source = profile.source;
            managedProfiles.appendChild(option);
        }
        managedProfiles.value = profiles.some(profile => profile.id === previous && !profile.revoked_at) ? previous : '';
        updateProfileActions();
    });
    managedProfiles.addEventListener('change', updateProfileActions);
    exportVoice.addEventListener('click', () => {
        const id = profileId();
        if (!id || !window.confirm('Save a ZIP containing the local voice reference and transcript? Share it only where you have permission.')) return;
        exportVoice.disabled = true;
        void fetch(`${root}/profiles/${encodeURIComponent(id)}/bundle`).then(async response => {
            if (!response.ok) throw new Error((await response.json()).detail || 'Could not export this voice.');
            const url = URL.createObjectURL(await response.blob());
            const link = document.createElement('a');
            link.href = url;
            link.download = 'AudioEnhancerMAX-voice.zip';
            link.click();
            setTimeout(() => URL.revokeObjectURL(url), 30000);
        }).catch(error => { el('clone-status').textContent = error.message; }).finally(updateProfileActions);
    });
    el('voice-profile-import').addEventListener('change', event => {
        const file = event.currentTarget.files[0];
        event.currentTarget.value = '';
        if (!file || !el('clone-consent').checked) {
            if (file) el('clone-status').textContent = 'Confirm permission before importing a voice profile.';
            return;
        }
        if (file.size > 16 * 1024 * 1024) { el('clone-status').textContent = 'Choose a voice bundle up to 16 MB.'; return; }
        const form = new FormData();
        form.append('file', file);
        form.append('permission', 'true');
        void fetch(`${root}/profiles/import`, {method:'POST', body:form}).then(async response => {
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || 'Could not import this voice.');
            el('clone-status').textContent = `Imported ${result.name}.`;
            return window.loadVoiceProfiles?.(result.id);
        }).catch(error => { el('clone-status').textContent = error.message; });
    });
    selectedVoice.addEventListener('change', () => {
        const id = selectedVoice.selectedOptions[0]?.dataset.profileId;
        if (id && [...managedProfiles.options].some(option => option.value === id && !option.disabled)) {
            managedProfiles.value = id;
            updateProfileActions();
        }
    });
    withdraw.addEventListener('click', () => {
        const id = profileId();
        if (!id || !window.confirm('Withdraw consent for future synthesis with this voice? Existing audio is kept.')) return;
        withdraw.disabled = true;
        void json(`/profiles/${encodeURIComponent(id)}/withdraw-consent`, {}).then(() => {
            el('clone-status').textContent = 'Consent withdrawn. Future renders using this profile are blocked.';
            return window.loadVoiceProfiles?.();
        }).catch(error => { el('clone-status').textContent = error.message; }).finally(updateProfileActions);
    });

    const narration = el('narration-form');
    const narrationStatus = el('narration-status');
    const narrator = el('narration-voice');
    let timer;
    async function showNarrations() {
        clearTimeout(timer);
        try {
            const {voices, jobs} = await json('/narration');
            const previous = narrator.value;
            narrator.replaceChildren(...voices.map(voice => new Option(`${voice.name} · ${voice.id}`, voice.id)));
            if (voices.some(voice => voice.id === previous)) narrator.value = previous;
            const list = el('narration-jobs');
            list.replaceChildren();
            for (const job of jobs) {
                const entry = document.createElement('li');
                entry.textContent = `${job.title} · ${job.status} · ${job.complete}/${job.total} chapters `;
                if (job.error) entry.append(`· ${job.error} `);
                if (job.status === 'complete') {
                    const zip = document.createElement('a');
                    zip.href = `${root}/narration/${job.id}/book.zip`;
                    zip.textContent = 'Chapter WAVs and report';
                    const download = document.createElement('form');
                    download.method = 'POST';
                    download.action = `${root}/narration/${job.id}/book.m4b`;
                    const button = document.createElement('button');
                    button.type = 'submit';
                    button.className = 'btn btn-sm btn-secondary';
                    button.textContent = 'Export M4B';
                    download.append(button);
                    download.addEventListener('submit', event => {
                        event.preventDefault();
                        button.disabled = true;
                        void fetch(download.action, {method:'POST'}).then(async response => {
                            if (!response.ok) throw new Error((await response.json()).detail || 'Could not assemble the M4B');
                            const url = URL.createObjectURL(await response.blob());
                            const link = document.createElement('a');
                            link.href = url;
                            link.download = 'AudioEnhancerMAX-Audiobook.m4b';
                            link.click();
                            setTimeout(() => URL.revokeObjectURL(url), 30000);
                        }).catch(error => { narrationStatus.textContent = error.message; })
                            .finally(() => { button.disabled = false; });
                    });
                    entry.append(zip, ' ', download);
                } else if (['error', 'interrupted'].includes(job.status)) {
                    const resume = document.createElement('button');
                    resume.type = 'button';
                    resume.className = 'btn btn-sm btn-secondary';
                    resume.textContent = 'Resume narration';
                    resume.addEventListener('click', () => {
                        resume.disabled = true;
                        void json(`/narration/${job.id}/resume`, {}).then(showNarrations).catch(error => {
                            narrationStatus.textContent = error.message;
                            resume.disabled = false;
                        });
                    });
                    entry.append(resume);
                }
                list.append(entry);
            }
            if (jobs.some(job => ['queued', 'running'].includes(job.status)) && el('narration-control').open) {
                timer = setTimeout(showNarrations, 2200);
            }
        } catch (error) {
            narrationStatus.textContent = error.message;
        }
    }
    el('narration-control').addEventListener('toggle', event => {
        if (event.currentTarget.open) void showNarrations();
        else clearTimeout(timer);
    });
    el('narration-refresh').addEventListener('click', showNarrations);
    el('narration-import').addEventListener('change', async event => {
        const file = event.currentTarget.files[0];
        if (!file) return;
        try {
            if (/\.(epub|pdf)$/i.test(file.name)) {
                if (file.size > 16 * 1024 * 1024) throw new Error('Choose an EPUB or PDF up to 16 MB.');
                const form = new FormData();
                form.append('file', file);
                narrationStatus.textContent = 'Extracting the text on this Mac…';
                const response = await fetch(`${root}/narration/import`, {method:'POST', body:form});
                const imported = await response.json();
                if (!response.ok) throw new Error(imported.detail || 'Could not extract the manuscript.');
                narration.elements.script.value = imported.script;
                if (!narration.elements.title.value) narration.elements.title.value = imported.title;
                const empty = imported.empty_sections;
                narrationStatus.textContent = `Imported ${imported.sections} sections. Review the text and chapter breaks before rendering.`
                    + (empty.length ? ` No selectable text in sections ${empty.join(', ')}.` : '');
            } else {
                if (file.size > 640000) throw new Error('Choose a manuscript up to 160,000 characters.');
                const script = await file.text();
                if (script.length > 160000) throw new Error('Choose a shorter manuscript.');
                narration.elements.script.value = script;
            }
        } catch (error) {
            narrationStatus.textContent = error.message;
        } finally {
            event.target.value = '';
        }
    });
    narration.addEventListener('submit', event => {
        event.preventDefault();
        const values = Object.fromEntries(new FormData(narration));
        const pairs = values.cast.split(/\r?\n/).filter(line => line.trim()).map(line => line.split('=').map(part => part.trim()));
        if (pairs.some(pair => pair.length !== 2 || !pair[0] || !pair[1]) || new Set(pairs.map(pair => pair[0])).size !== pairs.length) {
            narrationStatus.textContent = 'Use a distinct character name and voice ID on each line.';
            return;
        }
        values.cast = Object.fromEntries(pairs);
        const submit = narration.querySelector('button[type="submit"]');
        submit.disabled = true;
        void json('/narration', values).then(job => {
            narrationStatus.textContent = `Queued ${job.total} chapters. Finished takes can be reused after interruption.`;
            return showNarrations();
        }).catch(error => { narrationStatus.textContent = error.message; }).finally(() => { submit.disabled = false; });
    });

    async function showModels(verify = false) {
        const status = el('model-workspace-status');
        const refresh = el('model-workspace-refresh');
        refresh.disabled = true;
        try {
            const {packs, free_bytes} = await json(`/models?verify=${verify === true}`);
            const list = el('model-workspace-list');
            list.replaceChildren();
            status.textContent = `${size(free_bytes)} free on the app data volume.`;
            for (const pack of packs) {
                const item = document.createElement('details');
                const title = document.createElement('summary');
                title.textContent = `${pack.name} · ${pack.state}`;
                const body = document.createElement('p');
                body.textContent = [pack.use, pack.runtime, pack.license, pack.bytes ? size(pack.bytes) : '', pack.detail].filter(Boolean).join(' · ');
                const source = document.createElement('a');
                source.href = pack.source;
                source.rel = 'noopener noreferrer';
                source.target = '_blank';
                source.textContent = 'Model source and terms';
                item.append(title, body, source);
                if (pack.revision) {
                    const version = document.createElement('p');
                    version.textContent = `Revision ${pack.revision}`;
                    item.append(version);
                }
                if (pack.files) {
                    const files = document.createElement('ul');
                    for (const file of pack.files) {
                        const row = document.createElement('li');
                        row.textContent = `${file.name} · ${file.integrity}`;
                        files.append(row);
                    }
                    item.append(files);
                }
                if (pack.install_stems && pack.state !== 'ready') {
                    const install = document.createElement('button');
                    install.type = 'button';
                    install.className = 'btn btn-secondary';
                    install.textContent = 'Download separation model';
                    install.addEventListener('click', () => {
                        install.disabled = true;
                        status.textContent = 'Downloading and verifying the pinned model…';
                        void json('/models/stems/install', {}).then(() => showModels(true)).catch(error => {
                            status.textContent = error.message;
                            install.disabled = false;
                        });
                    });
                    item.append(install);
                }
                list.append(item);
            }
        } catch (error) {
            status.textContent = error.message;
        } finally {
            refresh.disabled = false;
        }
    }
    el('model-workspace-refresh').addEventListener('click', () => showModels(true));
    window.aemVoiceProduction = {showModels};
})();

(() => {
    const native = window.webkit?.messageHandlers?.aemWatchFolder;
    if (!native) return;
    const el = id => document.getElementById(id);
    const status = el('batch-watch-status');
    const list = el('batch-watch-files');
    const pick = el('batch-watch-pick');
    const stop = el('batch-watch-stop');
    const sent = new Set();
    let folder, timer;
    const api = async (step, body) => {
        const response = await fetch(`/api/voice-production/folder/${step}`, {method:'POST',
            headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Folder intake failed');
        return data;
    };
    el('batch-watch').hidden = false;
    pick.addEventListener('click', () => native.postMessage('choose'));
    window.addEventListener('aem-watch-folder', event => {
        if (!event.detail) return;
        if (event.detail.error) { status.textContent = event.detail.error; return; }
        clearTimeout(timer);
        folder = event.detail;
        sent.clear();
        status.textContent = `Watching ${folder.label}`;
        pick.disabled = false;
        stop.disabled = false;
        void scan();
    });
    async function scan() {
        const source = folder;
        if (!source) return;
        try {
            const {files} = await api('scan', {token:source.token});
            if (source !== folder) return;
            const existing = new Map([...list.children].map(node => [node.dataset.id, node]));
            for (const file of files) {
                if (sent.has(file.id) || existing.has(file.id)) continue;
                const row = document.createElement('li');
                row.dataset.id = file.id;
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'btn btn-sm btn-secondary';
                button.textContent = 'Add to batch';
                row.append(`${file.name} `, button);
                button.addEventListener('click', async () => {
                    button.disabled = true;
                    try {
                        const imported = await api('ingest', {token:source.token, file:file.id});
                        sent.add(file.id);
                        if (!imported.duplicate) window.dispatchEvent(new CustomEvent('aem-folder-ingested', {detail:imported}));
                        row.remove();
                    } catch (error) {
                        status.textContent = error.message;
                        button.disabled = false;
                    }
                });
                list.append(row);
            }
            const ids = new Set(files.map(item => item.id));
            for (const [id, row] of existing) if (!ids.has(id)) row.remove();
        } catch (error) {
            if (source === folder) status.textContent = error.message;
        } finally {
            if (source === folder) timer = setTimeout(scan, 2300);
        }
    }
    stop.addEventListener('click', () => {
        const source = folder;
        folder = null;
        clearTimeout(timer);
        list.replaceChildren();
        status.textContent = 'Folder monitoring stopped.';
        stop.disabled = true;
        if (source) void api('stop', {token:source.token}).catch(error => { status.textContent = error.message; });
    });
})();

(() => {
    const el = id => document.getElementById(id);
    const trigger = el('dictation-hold');
    const shortcut = el('dictation-shortcut');
    const status = el('dictation-status');
    const output = el('dictation-text');
    const copy = el('dictation-copy');
    const native = window.webkit?.messageHandlers?.aemDictationShortcut;
    const root = '/api/voice-production/dictation';
    let recorder, source, requested, timer, processing, shortcutActive;
    shortcut.hidden = !native;
    const responseJSON = async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Dictation failed');
        return data;
    };
    async function recognize(id) {
        status.textContent = 'Transcribing locally…';
        const data = await responseJSON(await fetch(`${root}/${id}/transcribe`, {method:'POST'}));
        output.value = data.text;
        copy.disabled = !data.text;
        status.textContent = data.text ? 'Dictation ready to review and copy.' : 'No spoken text was recognized.';
    }
    function stop() {
        requested = false;
        clearTimeout(timer);
        if (recorder?.state === 'recording') recorder.stop();
    }
    async function start() {
        if (requested || recorder || processing) return;
        if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
            status.textContent = 'Microphone recording is not available in this runtime.';
            return;
        }
        requested = true;
        status.textContent = 'Opening the microphone…';
        try {
            const stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:{ideal:1}}});
            if (!requested) { stream.getTracks().forEach(track => track.stop()); return; }
            source = stream;
            const chunks = [];
            recorder = new MediaRecorder(stream);
            recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
            recorder.onstop = async () => {
                const mime = recorder.mimeType;
                recorder = null;
                source?.getTracks().forEach(track => track.stop());
                source = null;
                processing = true;
                try {
                    const form = new FormData();
                    form.append('file', new Blob(chunks, {type:mime}), 'Dictation');
                    const saved = await responseJSON(await fetch(root, {method:'POST', body:form}));
                    await recognize(saved.id);
                } catch (error) {
                    status.textContent = error.message;
                } finally {
                    processing = false;
                }
            };
            recorder.start(250);
            timer = setTimeout(stop, 60000);
            status.textContent = 'Recording. Release to transcribe.';
        } catch (error) {
            requested = false;
            recorder = null;
            source?.getTracks().forEach(track => track.stop());
            source = null;
            status.textContent = error.message;
        }
    }
    trigger.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        trigger.setPointerCapture(event.pointerId);
        void start();
    });
    for (const event of ['pointerup', 'pointercancel', 'lostpointercapture']) trigger.addEventListener(event, stop);
    trigger.addEventListener('keydown', event => {
        if (event.code === 'Space' || event.code === 'Enter') { event.preventDefault(); if (!event.repeat) void start(); }
    });
    trigger.addEventListener('keyup', event => {
        if (event.code === 'Space' || event.code === 'Enter') { event.preventDefault(); stop(); }
    });
    shortcut.addEventListener('click', () => native?.postMessage(shortcutActive ? 'disable' : 'enable'));
    window.addEventListener('aem-dictation-status', event => {
        shortcutActive = event.detail.active;
        shortcut.textContent = shortcutActive ? 'Disable global shortcut' : 'Enable global shortcut';
        status.textContent = event.detail.requires_accessibility
            ? 'Allow AudioEnhancerMAX in macOS Accessibility to use the global shortcut.'
            : shortcutActive ? 'Hold Control–Option–Command–D to dictate.' : 'Global shortcut is off.';
    });
    window.addEventListener('aem-dictation-key', event => {
        if (event.detail === 'start') void start();
        if (event.detail === 'stop') stop();
    });
    copy.addEventListener('click', () => void navigator.clipboard.writeText(output.value)
        .catch(() => { status.textContent = 'Select the text and copy it manually.'; }));
    el('dictation-restore').addEventListener('click', async () => {
        if (recorder || requested || processing) return;
        processing = true;
        try {
            const {recordings} = await responseJSON(await fetch(root, {cache:'no-store'}));
            if (recordings[0]) await recognize(recordings[0].id);
            else status.textContent = 'No local recordings yet.';
        } catch (error) {
            status.textContent = error.message;
        } finally {
            processing = false;
        }
    });
})();
