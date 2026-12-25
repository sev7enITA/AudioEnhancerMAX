(() => {
    const el = id => document.getElementById(id);
    const panel = el('project-studio-panel');
    if (!panel) return;

    const studio = el('project-studio');
    const path = '/api/studio/projects';
    const signersPath = '/api/studio/trusted-signers';
    const audio = el('studio-audio');
    const video = el('studio-video');
    const select = el('studio-project-select');
    const stage = el('studio-active-project');
    const status = el('studio-status');
    const progress = el('studio-progress');
    const duration = clip => clip.out_point - clip.in_point;
    const copy = value => JSON.parse(JSON.stringify(value));
    const token = () => crypto.randomUUID();
    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
    const asDocument = ({name, tracks, clips, markers, bpm, aspect, captions}) => ({name, tracks, clips, markers, bpm, aspect, captions});
    const studioTimeline = () => window.aemStudioTimeline;
    const refreshStudioExplore = (committed = false) => window.aemStudioExplore?.setProject(
        project, !committed && Boolean(pending.length || saving || conflict));
    const items = new Map();
    let project;
    let selected;
    let playhead = 0;
    let resumeTimer;
    let queuedResume;
    let resumeWrites = Promise.resolve();
    const pending = [];
    let saving = null;
    let saveTimer;
    let conflict = false;
    let replacingSigner;
    let navigating = false;
    let previewRevision = 0;
    let activeJob = 0;
    let playToken = 0;
    let recorder = null;
    let relinkId;
    let resetTarget = null;
    let resetSubmitting = false;
    let newProjectPending = false;
    let reverseTimer;
    let isolationAvailable = false;
    let lastVideo;
    let projectTransition = 0;
    let openingProject = null;
    let studioDeparture = 0;
    let sceneTarget = null;
    let markerProject = null;
    let markerIndex = null;
    let microphonePending = false;
    let welcomePending = false;
    let playbackFrame = 0;
    let nextMeterUpdate = 0;
    let audioContext;
    let playbackSource;
    let playbackRoute;
    let meterChannels = [];
    let mixStreaming = false;
    let renderedWav = null;

    const tell = message => { status.textContent = message; };
    const selectedClip = () => project?.clips.find(clip => clip.id === selected);
    const assetFor = clip => project?.assets.find(asset => asset.id === clip?.asset_id);
    // Match the server's Studio identity format, including existing project packages.
    function studioId(value) {
        if (typeof value !== 'string' || !/^[A-Za-z0-9_-]{1,64}$/.test(value)) {
            throw new Error('Studio returned an invalid identifier.');
        }
        return value;
    }
    const location = () => `${path}/${studioId(project.id)}`;
    window.aemStudioTimelineValues({
        context: () => project ? {url:location(), revision:project.revision} : null,
        flush, request, perform, tell,
        apply: (url, body) => changeSavedProject(url, body, () => selected),
    });
    const captions = window.aemStudioCaptions({
        read: () => ({project, clip:selectedClip(), playhead, conflict}),
        apply: (captions, label) => {
            change({...project, captions}, label, false);
            return flush();
        },
        seek, request, runJob, flush, perform, location, token, tell,
    });
    const dialogueSnapshot = () => ({
        project, clip:selectedClip(), asset:assetFor(selectedClip()), unsaved:Boolean(pending.length || conflict),
    });
    const dialogue = window.aemStudioDialogue({
        snapshot:dialogueSnapshot,
        prepare:prepareDialogueTake,
        mutate:mutateDialogueTake,
        markScene:markDialogueScene,
    });
    const effectSnapshot = () => ({...dialogueSnapshot(), playhead});
    const effects = window.aemStudioEffects({
        snapshot:effectSnapshot,
        prepare:prepareSoundEffect,
        apply:applySoundEffect,
        review:reviewSoundEffect,
        compare:compareSceneEffects,
    });
    const dubbing = window.aemStudioDubbing({
        snapshot:effectSnapshot,
        planScene:async (scene, source) => {
            await flush();
            return request(`${location()}/dubbing?revision=${project.revision}&scene_start=${encodeURIComponent(scene)}&source_mode=${source}`);
        },
        suggest:body => request(`${location()}/dubbing/translate`, body),
        importSrt:(file, revision, scene) => {
            const form = new FormData();
            form.append('file', file);
            form.append('revision', revision);
            form.append('scene_start', scene);
            return fetch(`${location()}/dubbing/import-srt`, {method:'POST', body:form}).then(async response => {
                const result = await response.json();
                if (!response.ok) throw new Error(result.detail || 'Could not align the imported subtitles.');
                return result;
            });
        },
        compare:(scene_start, draft) => runJob('dubbing-comparison', null, 'wav', {scene_start, dubbing:draft}),
        apply:(preview_id, revision, source) => changeSavedProject(`${location()}/dubbing/apply?source_mode=${source}`,
            {preview_id, revision}, () => selected),
    });
    const comparison = window.aemStudioComparison({
        snapshot: effectSnapshot,
        prepare: async () => {
            await flush();
            pause();
            dialogue.pause();
            effects.pause();
            dubbing.pause();
        },
        render: draft => runJob('revision-comparison', null, 'wav', {comparison:draft}),
        sign: (url, claim) => request(url, claim),
    });
    const audioRouting = window.aemStudioAudioRouting({
        onRecord: inputId => perform(() => record(inputId)),
        onOutputChange: pause,
        canProbe: () => !recorder && !microphonePending,
        onOutputLost: message => { pause(); tell(message); },
    });
    const mixPlayer = window.aemAudioPreview(el('studio-mix-stream-controls'), time => {
        tell(time === null ? 'Playing mix preview on the selected outputs' :
            `Playing mix preview · first audio ≈ ${Math.round(time)} ms`);
    }, audioRouting.playback);

    function updateMixStreamButton() {
        const active = new Set(project?.tracks.filter(track => !track.muted).map(track => track.id));
        el('studio-mix-stream').disabled = mixStreaming || !project?.clips.some(clip => active.has(clip.track_id));
    }

    async function streamMix() {
        if (mixStreaming || !project) return;
        const id = project.id;
        pause();
        dialogue.pause();
        effects.pause();
        dubbing.pause();
        const session = mixPlayer.begin();
        if (!session) throw new Error('Streaming playback is unavailable in this browser. Use Play to preview the timeline.');
        mixStreaming = true;
        updateMixStreamButton();
        try {
            await flush();
            if (project?.id !== id) return mixPlayer.stop();
            const revision = project.revision;
            tell(`Preparing local mix preview · revision ${revision}`);
            const result = await mixPlayer.stream(session, `${location()}/preview/stream`, {revision});
            const first = result.browser.estimated_first_output_ms;
            tell(`Mix preview · r${revision}${first === null ? '' : ` · first audio ≈ ${Math.round(first)} ms`}` +
                (result.clipped ? ' · Level exceeded 0 dBFS' : ''));
        } catch (error) {
            mixPlayer.stop();
            if (error.name !== 'AbortError') throw error;
            tell('Mix streaming stopped.');
        } finally {
            mixStreaming = false;
            updateMixStreamButton();
        }
    }

    async function request(url, body, method = body === undefined ? 'GET' : 'POST', keepalive = false) {
        if (!/^\/api\/studio\/(?:projects|trusted-signers)(?:\/[A-Za-z0-9_-]+)*(?:\?[A-Za-z0-9_=&%-]+)?$/.test(url)) {
            throw new Error('Invalid Studio request address.');
        }
        const options = body === undefined ? {method} : body instanceof FormData
            ? {method, body}
            : {method, headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)};
        const response = await fetch(url, {...options, keepalive, cache:'no-store', mode:'same-origin', redirect:'error'});
        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
            const error = new Error(typeof result.detail === 'string' ? result.detail : 'Studio could not complete the request.');
            error.status = response.status;
            throw error;
        }
        return result;
    }

    function saveResumePosition(keepalive = false) {
        clearTimeout(resumeTimer);
        if (!queuedResume) return resumeWrites;
        const {id, ...position} = queuedResume;
        queuedResume = null;
        resumeWrites = resumeWrites.then(async () => {
            await request(`${path}/${studioId(id)}/resume-position`, position, 'PUT', keepalive);
            document.dispatchEvent(new CustomEvent('aem:studio-resume-saved', {detail:{id}}));
        }).catch(() => {
            // Resume position does not change the document or block its editing.
        });
        return resumeWrites;
    }

    function rememberResumePosition(opened = false) {
        if (!project || conflict) return;
        if (queuedResume && queuedResume.id !== project.id) void saveResumePosition();
        queuedResume = {
            id: project.id, revision: project.revision, time: Math.round(playhead * 48000) / 48000,
            opened: opened || Boolean(queuedResume?.opened),
        };
        clearTimeout(resumeTimer);
        resumeTimer = setTimeout(saveResumePosition, 400);
    }

    function action(label, handler, modifier) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'studio-control';
        button.textContent = label;
        if (modifier) button.setAttribute('aria-label', modifier);
        button.addEventListener('click', () => perform(handler));
        return button;
    }

    function perform(handler) {
        Promise.resolve().then(handler).catch(error => tell(error.message));
    }

    function change(document, label, affectsAudio = true) {
        if (!project || navigating) return;
        if (conflict) {
            tellsConflict();
            studioTimeline()?.setProject(project);
            return;
        }
        Object.assign(project, copy(asDocument(document)));
        project.caption_sync_pending = Boolean(project.captions.length || project.caption_timeline?.length);
        if (!selectedClip()) selected = null;
        if (affectsAudio) clearPreview();
        else mixPlayer.clear();
        clearReviewerPreflight();
        pending.push({document: copy(asDocument(project)), label});
        clearTimeout(saveTimer);
        saveTimer = setTimeout(() => perform(flush), 450);
        refresh();
        tell('Saving changes…');
    }

    function tellsConflict() {
        el('studio-reload').hidden = false;
        tell('Project changed in another window. Use Reload project to continue.');
    }

    function flush() {
        clearTimeout(saveTimer);
        if (conflict) return Promise.reject(new Error('Reload the latest project before saving edits.'));
        if (!saving && pending.length) saving = drainSaves().finally(() => { saving = null; });
        return saving || Promise.resolve();
    }

    async function drainSaves() {
        while (pending.length) {
            const submitted = pending.shift();
            try {
                const saved = await request(location(), {...submitted, revision: project.revision}, 'PUT');
                project.revision = saved.revision;
                project.history = saved.history;
                project.can_undo = saved.can_undo;
                project.can_redo = saved.can_redo;
                const assets = new Map([...project.assets, ...saved.assets].map(asset => [asset.id, asset]));
                project.assets = [...assets.values()];
                renderHistory();
                if (!pending.length) {
                    project.caption_sync_pending = false;
                    project.clips = saved.clips;
                    project.captions = saved.captions;
                    project.caption_timeline = saved.caption_timeline;
                    studioTimeline()?.setProject(project);
                    refreshStudioExplore(true);
                    captions.refresh();
                    dialogue.update(dialogueSnapshot());
                    effects.update(effectSnapshot());
                    comparison.update();
                    dubbing.update(effectSnapshot());
                    refreshNavigation();
                    tell(`Saved · revision ${saved.revision}`);
                    if (panel.classList.contains('active')) rememberResumePosition();
                }
            } catch (error) {
                pending.unshift(submitted);
                conflict = error.status === 409;
                if (conflict) {
                    tellsConflict();
                    captions.refresh();
                    refreshNavigation();
                }
                throw error;
            }
        }
    }

    function clearPreview() {
        mixPlayer.clear();
        audio.pause();
        releasePlaybackRoute();
        video.pause();
        clearInterval(reverseTimer);
        reverseTimer = null;
        previewRevision = 0;
        playToken += 1;
    }

    async function showProject(id, discard = false) {
        if (recorder || microphonePending) throw new Error('Stop the recording before switching projects.');
        if (resetSubmitting) throw new Error('Wait for the timeline reset before switching projects.');
        const transition = ++projectTransition;
        openingProject = transition;
        let loaded;
        try {
            if (!discard) await flush();
            else if (saving) await saving.catch(() => {});
            if (project && panel.classList.contains('active') && (!audio.paused || reverseTimer)) pause();
            await saveResumePosition();
            clearPreview();
            loaded = await request(`${path}/${studioId(id)}?include_resume=true`);
        } finally {
            if (openingProject === transition) openingProject = null;
        }
        if (transition !== projectTransition) return;
        project = loaded;
        captions.reset();
        el('studio-identity-verified').hidden = true;
        el('studio-identity-expected-key').value = '';
        el('studio-identity-expected-signer').value = '';
        pending.length = 0;
        conflict = false;
        selected = null;
        playhead = 0;
        lastVideo = null;
        audio.removeAttribute('src');
        video.removeAttribute('src');
        video.load();
        audio.load();
        items.clear();
        const option = [...select.options].find(entry => entry.value === id);
        if (!option) select.add(new Option(project.name, id));
        select.value = id;
        stage.disabled = false;
        el('studio-reload').hidden = true;
        clearDownloads();
        refresh();
        perform(async () => renderTrustedSigners(await request(signersPath)));
        seek(loaded.resume_time ?? 0, false);
        if (panel.classList.contains('active')) rememberResumePosition(true);
        const missing = project.assets.filter(asset => !asset.available).length;
        tell(missing ? `${missing} source files need to be relinked.` : `Opened · revision ${project.revision}`);
    }

    async function initialize(preferredProject) {
        const loaded = await request(path);
        isolationAvailable = loaded.isolation_available;
        const isolate = panel.querySelector('[data-studio-action=isolate-voice]');
        if (isolate) {
            isolate.disabled = isolate.hidden = !isolationAvailable;
            isolate.title = isolationAvailable ? 'Create a separate voice asset' : 'Requires a local Demucs runtime and model';
        }
        select.replaceChildren(new Option('Choose a project', ''), ...loaded.projects.map(entry => new Option(entry.name, entry.id)));
        const requested = preferredProject || loaded.projects[0]?.id;
        if (requested) await showProject(requested);
    }

    function refresh() {
        if (!project) return;
        studio.dataset.aspect = project.aspect;
        const activeName = el('studio-active-name');
        if (activeName) activeName.textContent = project.name;
        for (const button of panel.querySelectorAll('[data-studio-aspect]')) {
            button.setAttribute('aria-pressed', String(button.dataset.studioAspect === project.aspect));
        }
        if (el('studio-bpm') !== document.activeElement) el('studio-bpm').value = project.bpm ?? '';
        studioTimeline()?.setProject(project);
        refreshStudioExplore();
        studioTimeline()?.setSelection(selected);
        studioTimeline()?.setPlayhead(playhead);
        refreshNavigation();
        const inspector = selectedClip();
        el('studio-inspector-empty').hidden = Boolean(inspector);
        el('studio-clip-fields').hidden = !inspector;
        el('studio-add-track').disabled = project.tracks.length >= 32;
        el('studio-add-marker').disabled = project.markers.length >= 128;
        el('studio-export').disabled = !project.clips.length;
        const audibleTracks = new Set(project.tracks.filter(track => !track.muted).map(track => track.id));
        el('studio-export-fcpxml').disabled = !project.clips.some(clip => audibleTracks.has(clip.track_id));
        el('studio-delivery-preflight').disabled = !el('studio-delivery-policy').value;
        el('studio-redact').disabled = !project.clips.length;
        el('studio-play').disabled = !project.clips.length;
        updateMixStreamButton();
        const option = select.options[select.selectedIndex];
        if (option && option.value === project.id) option.text = project.name;
        el('studio-use-current').disabled = !state.fileId;
        renderAssets();
        renderHistory();
        renderInspector();
        dialogue.update(dialogueSnapshot());
        effects.update(effectSnapshot());
        dubbing.update(effectSnapshot());
        comparison.update();
        el('studio-dialogue-package-note').hidden = !project.assets.some(asset => asset.dialogue);
        renderVideo();
        captions.refresh();
        loadTranscript();
    }

    function hasTimelineContent() {
        return Boolean(project && (project.clips.length || project.markers.length || project.captions.length));
    }

    function refreshResetAction() {
        const button = el('studio-reset-timeline');
        if (button) button.disabled = !hasTimelineContent() || conflict || navigating || Boolean(recorder || microphonePending);
    }

    function renderAssets() {
        const rows = project.assets.map(asset => {
            const row = document.createElement('li');
            row.className = 'studio-list-item';
            const title = document.createElement('span');
            title.textContent = asset.available ? asset.name : `${asset.name} · offline`;
            row.append(title, asset.available
                ? action('Add', () => addClip(asset), `Add ${asset.name} to timeline`)
                : action('Relink', () => {
                    relinkId = asset.id;
                    el('studio-relink-input').click();
                }, `Relink ${asset.name}`));
            if (asset.available) row.append(action('File identity', () => showFileIdentity(asset), `File identity for ${asset.name}`));
            return row;
        });
        el('studio-assets').replaceChildren(...rows);
        el('studio-compare-sources').disabled = project.assets.filter(asset => asset.available).length < 2;
    }

    function clearSourceSimilarity() {
        const link = el('studio-similarity-report');
        if (link.href.startsWith('blob:')) URL.revokeObjectURL(link.href);
        link.removeAttribute('href');
        link.hidden = true;
        el('studio-similarity-status').textContent = '';
        el('studio-similarity-identity').textContent = '';
    }

    function showSourceSimilarity() {
        const available = project.assets.filter(asset => asset.available);
        if (available.length < 2) throw new Error('Import two source files to compare.');
        for (const id of ['studio-similarity-reference', 'studio-similarity-candidate']) {
            el(id).replaceChildren(...available.map(asset => new Option(asset.name, asset.id)));
        }
        el('studio-similarity-candidate').selectedIndex = 1;
        clearSourceSimilarity();
        el('studio-source-comparison').showModal();
    }

    async function compareSources() {
        await flush();
        const root = location();
        const revision = project.revision;
        const reference = el('studio-similarity-reference');
        const candidate = el('studio-similarity-candidate');
        const reference_id = reference.value;
        const candidate_id = candidate.value;
        const status = el('studio-similarity-status');
        const dialog = el('studio-source-comparison');
        if (!dialog.open) return;
        clearSourceSimilarity();
        if (reference_id === candidate_id) {
            status.textContent = 'Choose two different assets.';
            return;
        }
        const controls = [reference, candidate, el('studio-similarity-run')];
        controls.forEach(control => { control.disabled = true; });
        status.textContent = 'Comparing the prepared audio locally…';
        try {
            const result = await request(`${root}/source-similarity`, {revision, reference_id, candidate_id});
            if (!dialog.open || root !== location() || project.revision !== revision
                || reference.value !== reference_id || candidate.value !== candidate_id) return;
            const label = {
                candidate:'Possible acoustic match. Listen before deciding.',
                'below-threshold':'The compared region scored below the candidate threshold.',
                abstain:'Too little suitable overlapping audio to score.',
            };
            const details = result.alignment
                ? ` Score ${result.alignment.score.toFixed(3)} · candidate offset ${result.alignment.candidate_offset_seconds.toFixed(2)} s.`
                : '';
            status.textContent = label[result.result] + details;
            el('studio-similarity-identity').textContent = result.file_identity === 'same-sha256'
                ? 'Original file SHA-256 values match.' : 'Original file SHA-256 values differ.';
            const link = el('studio-similarity-report');
            link.href = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2) + '\n'], {type:'application/json'}));
            link.hidden = false;
        } catch (error) {
            if (dialog.open) status.textContent = error.message;
        } finally {
            controls.forEach(control => { control.disabled = false; });
        }
    }

    async function showFileIdentity(asset) {
        const id = project.id;
        await flush();
        if (project?.id !== id) return;
        const url = `${location()}/assets/${studioId(asset.id)}/identity`;
        const record = await request(url);
        if (project?.id !== id) return;
        const dialog = el('studio-file-identity');
        const revision = project.revision;
        el('studio-identity-name').textContent = record.filename;
        el('studio-identity-sha').textContent = record.identity;
        el('studio-identity-key').textContent = record.local_signer_fingerprint;
        const {status, manifest_label: manifest, signer} = record.c2pa;
        const states = {
            trusted:'Trusted manifest', valid:'Valid manifest', invalid:'Invalid manifest',
            missing:'No embedded manifest', remote:'Remote manifest, not fetched',
            unsupported_format:'Unsupported media format', unavailable:'Local verifier unavailable', unreadable:'Verification failed',
        };
        el('studio-identity-c2pa').textContent = ['C2PA', states[status] || status, signer, manifest].filter(Boolean).join(' · ');
        const signed = record.events.filter(event => event.signatures.length).length;
        el('studio-identity-count').textContent = `${signed} of ${record.events.length} activities have verified signatures. Sharing signs the entire register.`;
        const list = el('studio-identity-events');
        const more = el('studio-identity-more');
        const events = record.events.slice().reverse();
        const localEvents = new Set(record.local_event_ids);
        list.replaceChildren();
        let shown = 0;
        more.onclick = () => {
            for (const event of events.slice(shown, shown + 50)) {
                const item = document.createElement('li');
                const source = localEvents.has(event.id) ? 'Local' : 'Shared';
                const signers = event.signatures.map(signature => signature.fingerprint);
                const evidence = signers.length ? signers.map(value => {
                    const trust = record.event_signer_trust[value];
                    if (trust?.status === 'trusted') return `Trusted key · ${trust.name}`;
                    if (trust?.status === 'retired') return `Retired key · ${trust.name}`;
                    if (value === record.local_signer_fingerprint) return 'This installation’s key';
                    return `Unknown key · ${value.slice(0, 12)}`;
                }).join(', ') : 'Unsigned legacy activity';
                item.textContent = `${new Date(event.time).toLocaleString()} · ${source} · Project ${event.project_id.slice(0, 8)} · r${event.revision} · ${event.action} · ${evidence}`;
                if (signers.length) item.title = signers.join('\n');
                list.append(item);
            }
            shown += 50;
            more.hidden = shown >= events.length;
        };
        more.onclick();
        el('studio-identity-download').href = `${url}?package=true`;
        renderApprovals(record, `${location()}/assets/${studioId(asset.id)}/approvals`, id, revision);
        if (!dialog.open) dialog.showModal();
    }

    function renderApprovals(record, url, projectId, revision) {
        const approvals = record.approvals;
        const heads = approvals.filter(item => item.head);
        const parentList = el('studio-approval-parents');
        const status = el('studio-approval-status');
        const official = el('studio-approval-official');
        const externalParent = el('studio-approval-external-parent');
        const form = el('studio-approval-form');
        const submit = form.querySelector('button[type="submit"]');
        const fields = approvals.slice().reverse().map(item => {
            const label = document.createElement('label');
            const field = document.createElement('input');
            field.type = 'checkbox';
            field.value = item.id;
            field.checked = heads.length === 1 && item.head;
            const description = [item.action === 'official' ? 'Official' : 'Approved', item.head ? 'Branch head' : '',
                `r${item.revision} ${item.format.toUpperCase()}`, item.id.slice(0, 12), `Work ${item.work_id.slice(0, 8)}`];
            label.append(field, ' ' + description.filter(Boolean).join(' · '));
            const fullId = document.createElement('small');
            fullId.textContent = ' · ' + item.id;
            label.append(fullId);
            label.title = `${item.id} · ${item.fingerprint} · ${item.time}`;
            return label;
        });
        parentList.replaceChildren(parentList.querySelector('legend'), ...fields);
        parentList.hidden = !fields.length;
        el('studio-approval-count').textContent = approvals.length ? `· ${approvals.length} signed · ${heads.length} branch heads` : '';
        const conflicts = new Set(heads.map(item => item.work_id)).size < heads.length;
        status.textContent = conflicts ? 'Concurrent branches detected. Select the revisions you reviewed before signing a merge.' :
            approvals.length ? `Current Studio revision r${revision}. Review the export before signing.` :
                `Current Studio revision r${revision}. Sign a reviewed export to start its history.`;
        official.checked = false;
        externalParent.value = '';
        official.disabled = !heads.some(item => item.owner_key === record.local_signer_fingerprint);
        form.onsubmit = event => {
            event.preventDefault();
            if (submit.disabled) return;
            submit.disabled = true;
            void (async () => {
                try {
                    if (captions.hasDraft()) throw new Error('Save the current subtitle before approving.');
                    await flush();
                    if (project?.id !== projectId || project.revision !== revision) {
                        throw new Error('Reopen the file identity for the latest Studio revision.');
                    }
                    const parents = [...parentList.querySelectorAll('input:checked')].map(field => field.value);
                    if (externalParent.value) parents.push(externalParent.value);
                    const result = await request(url, {
                        revision, parents, official:official.checked, format:el('studio-approval-format').value,
                    });
                    renderApprovals(result, url, projectId, revision);
                    status.textContent += ' Signed revision saved.';
                } catch (error) {
                    status.textContent = error.message;
                } finally {
                    submit.disabled = false;
                }
            })();
        };
    }

    function signerForm(signer) {
        replacingSigner = signer;
        const name = el('studio-signer-name');
        name.value = signer?.name || '';
        name.readOnly = Boolean(signer);
        el('studio-signer-fingerprint').value = '';
        el('studio-signer-save').textContent = signer ? 'Confirm replacement key' : 'Confirm signer';
        el('studio-signer-cancel').hidden = !signer;
    }

    function renderTrustedSigners(signers) {
        const expected = el('studio-identity-expected-signer');
        const selected = expected.value;
        expected.replaceChildren(new Option('Any signer', ''), ...signers.map(signer => new Option(signer.name, signer.id)));
        expected.value = signers.some(signer => signer.id === selected) ? selected : '';
        const rows = signers.map(signer => {
            const row = document.createElement('li');
            const name = document.createElement('strong');
            name.textContent = signer.name;
            name.title = `Confirmed ${new Date(signer.confirmed_at).toLocaleString()}`;
            const key = document.createElement('code');
            key.textContent = signer.fingerprint;
            row.append(name, key, action('Replace key', () => {
                signerForm(signer);
                el('studio-signer-fingerprint').focus();
                el('studio-signers-status').textContent = `Confirm a new key for ${signer.name}.`;
            }, `Replace key for ${signer.name}`), action('Remove trust', () => updateSignerList(
                () => request(`${signersPath}/${studioId(signer.id)}?fingerprint=${encodeURIComponent(signer.fingerprint)}`, undefined, 'DELETE'),
                `Removed trust for ${signer.name}.`
            ), `Remove trust for ${signer.name}`));
            return row;
        });
        el('studio-signers-list').replaceChildren(...rows);
    }

    async function updateSignerList(change, message) {
        const status = el('studio-signers-status');
        try {
            renderTrustedSigners(await change());
            signerForm();
            status.textContent = message;
        } catch (error) {
            status.textContent = error.message;
        }
    }

    function renderHistory() {
        const rows = project.history.map(entry => {
            const row = document.createElement('li');
            row.className = 'studio-list-item';
            const copy = document.createElement('span');
            copy.textContent = `r${entry.revision} · ${entry.label}`;
            copy.title = new Date(entry.time).toLocaleString();
            const restore = action('Restore', () => restoreState('restore', {target:entry.revision}),
                `Restore revision ${entry.revision}: ${entry.label}`);
            restore.disabled = entry.revision === project.revision;
            row.append(copy, restore);
            return row;
        });
        el('studio-history').replaceChildren(...rows);
    }

    const fields = {
        start:'start', in:'in_point', out:'out_point', 'fade-in':'fade_in', 'fade-out':'fade_out',
        gain:'gain_db', clarity:'clarity', warmth:'warmth', echo:'echo', eq:'eq_hz', ratio:'ratio', threshold:'threshold_db',
    };

    function renderInspector() {
        const clip = selectedClip();
        const t = el('studio-transcript');
        t.replaceChildren();
        if (!clip) return;
        for (const [id,key] of Object.entries(fields)) {
            const input = el(`studio-clip-${id}`);
            input.value = Number(clip[key] ?? {eq_hz:2200,ratio:1,threshold_db:-18}[key] ?? 0).toFixed(['start','in','out','fade-in','fade-out'].includes(id) ? 4 : 1);
        }
        el('studio-clip-bypass').checked = Boolean(clip.effects_bypass);
        const track = el('studio-clip-track');
        track.replaceChildren(...project.tracks.map(item => new Option(item.name, item.id)));
        track.value = clip.track_id;
        const points = el('studio-automation-points');
        points.replaceChildren(...(clip.automation || []).map((point, index) => {
            const row = document.createElement('li');
            row.className = 'studio-list-item';
            const caption = document.createElement('span');
            caption.textContent = `${point.time.toFixed(2)} s · ${point.db.toFixed(1)} dB`;
            row.append(caption, action('Remove', () => updateClip({...clip,
                automation:clip.automation.filter((_, position) => position !== index)}), 'Remove gain keyframe'));
            return row;
        }));
        for (const segment of (items.get(clip.asset_id) || []).filter(item => item.end > clip.in_point && item.start < clip.out_point)) {
            const row = document.createElement('li');
            const phrase = document.createElement('p');
            phrase.textContent = segment.text;
            row.append(phrase,
                action('Seek', () => seek(clip.start + Math.max(0, segment.start - clip.in_point)), `Seek to phrase ${segment.text}`),
                action('Cut', () => editPhrase(clip, segment, false), `Cut phrase ${segment.text}`),
                action('Move to playhead', () => editPhrase(clip, segment, true), `Move phrase ${segment.text} to playhead`));
            t.append(row);
        }
    }

    const transcriptReads = new Set();
    function loadTranscript() {
        const clip = selectedClip();
        const asset = assetFor(clip);
        if (!asset?.has_transcript || items.has(asset.id) || transcriptReads.has(asset.id)) return;
        const root = location();
        transcriptReads.add(asset.id);
        request(`${root}/assets/${studioId(asset.id)}/transcript`).then(result => {
            if (location() !== root) return;
            items.set(asset.id, result.segments);
            if (selectedClip()?.asset_id === asset.id) renderInspector();
        }).catch(error => tell(error.message)).finally(() => transcriptReads.delete(asset.id));
    }

    function renderVideo() {
        const clip = selectedClip();
        const asset = assetFor(clip);
        const show = Boolean(asset?.available && asset.video);
        studio.dataset.media = show ? 'video' : clip ? 'audio' : 'empty';
        const captionPreview = el('studio-caption-preview');
        const target = el(show ? 'studio-preview-frame' : 'studio-caption-audio-preview');
        if (captionPreview.parentNode !== target) target.append(captionPreview);
        video.hidden = !show;
        const next = show ? asset.id : null;
        if (next !== lastVideo) {
            lastVideo = next;
            if (show) video.src = `${location()}/assets/${studioId(asset.id)}/media?original=true`;
            else {
                video.pause();
                video.removeAttribute('src');
                video.load();
            }
        }
        alignVideo();
    }

    function alignVideo() {
        if (video.hidden || video.readyState === 0) return;
        const clip = selectedClip();
        const time = clip.in_point + playhead - clip.start;
        const position = Math.max(clip.in_point, Math.min(clip.out_point, time));
        if (Math.abs(video.currentTime - position) > 0.18) video.currentTime = position;
        if (audio.paused || time < clip.in_point || time >= clip.out_point) video.pause();
        else {
            if (video.playbackRate !== audio.playbackRate) video.playbackRate = audio.playbackRate;
            if (video.paused) video.play().catch(() => {});
        }
    }

    function makeClip(asset, trackId, start) {
        return {id:token(), asset_id:asset.id, track_id:trackId, start,
            in_point:0, out_point:asset.duration, fade_in:0, fade_out:0, gain_db:0,
            clarity:0, warmth:0, echo:0, automation:[]};
    }

    function addClip(asset, append = false) {
        if (project.clips.length >= 256) throw new Error('This project already contains 256 clips.');
        const trackId = selectedClip()?.track_id || project.tracks[0].id;
        const ends = project.clips.filter(item => item.track_id === trackId).map(item => item.start + duration(item));
        const start = append ? Math.max(playhead, ...ends) : playhead;
        const clip = makeClip(asset, trackId, start);
        if (clip.start + asset.duration > 7200) throw new Error('The clip would extend beyond the two-hour timeline.');
        selected = clip.id;
        change({...project, clips:[...project.clips, clip]}, 'Added clip');
    }

    function updateClip(clip, label = 'Adjusted clip') {
        const length = duration(clip);
        const asset = assetFor(clip);
        if (!asset || length < 0.01 || clip.start < 0 || clip.in_point < 0 || clip.out_point > asset.duration + 0.00002
            || clip.start + length > 7200 || Math.max(clip.fade_in, clip.fade_out) > length + 0.00002) {
            throw new Error('The adjustment goes beyond the clip or source.');
        }
        clip.automation = (clip.automation || []).filter(point => point.time <= length);
        change({...project, clips:project.clips.map(item => item.id === clip.id ? clip : item)}, label);
    }

    function substitute(clip, replacements, label) {
        const updated = project.clips.flatMap(item => item.id === clip.id ? replacements : [item]);
        if (updated.length > 256) throw new Error('This edit would create too many clips.');
        selected = replacements[0]?.id || null;
        change({...project, clips:updated}, label);
    }

    function slice(clip, first, last, start) {
        if (last - first < 0.01 - 1e-8) return null;
        return {...clip, id:token(), start, in_point:first, out_point:last,
            fade_in:first === clip.in_point ? Math.min(clip.fade_in, last - first) : 0,
            fade_out:last === clip.out_point ? Math.min(clip.fade_out, last - first) : 0,
            automation:(clip.automation || []).filter(point => point.time + clip.in_point >= first && point.time + clip.in_point <= last)
                .map(point => ({...point, time:point.time + clip.in_point - first}))};
    }

    function editPhrase(clip, phrase, move) {
        const first = Math.max(clip.in_point, phrase.start);
        const last = Math.min(clip.out_point, phrase.end);
        if (last - first < 0.01) return;
        if (move && playhead + last - first > 7200) throw new Error('The phrase would exceed the timeline.');
        const before = slice(clip, clip.in_point, first, clip.start);
        const after = slice(clip, last, clip.out_point, clip.start + first - clip.in_point);
        const moved = move ? slice(clip, first, last, playhead) : null;
        substitute(clip, [before, after, moved].filter(Boolean), move ? 'Moved spoken phrase' : 'Cut spoken phrase');
    }

    async function importInput(file, appending, relink) {
        if (!file || !project) return;
        const id = project.id;
        await flush();
        if (project.id !== id) return;
        const data = new FormData();
        data.set('file', file);
        const suffix = relink ? `/${studioId(relink)}/relink` : '';
        const item = await busy('Importing media…', () => request(`${location()}/assets${suffix}`, data));
        if (project.id !== id) return;
        acceptAsset(item, appending);
        return item;
    }

    function acceptAsset(item, appending) {
        const index = project.assets.findIndex(asset => asset.id === item.id);
        if (index === -1) project.assets.push(item);
        else project.assets[index] = item;
        if (appending) addClip(item, true);
        else refresh();
        if (!pending.length) tell(item.name);
    }

    async function busy(label, operation) {
        activeJob += 1;
        progress.hidden = false;
        progress.removeAttribute('value');
        tell(label);
        try {
            return await operation();
        } finally {
            activeJob -= 1;
            progress.hidden = !activeJob;
        }
    }

    async function runJob(kind, asset_id = null, format = 'wav', parameters = {}) {
        await flush();
        const root = location();
        const revision = project.revision;
        const response = await busy({
            preview:'Preparing mix preview…', render:'Rendering audio…', consolidate:'Collecting original sources…',
            transcribe:'Transcribing locally…', captions:'Generating subtitles locally…', silences:'Finding silent gaps…', isolate:'Separating voice…', 'split-stems':'Extracting voice and background locally…', 'voice-conversion':'Converting this source with local RVC…',
            'effect-comparison':'Rendering both versions of the scene…',
            'dubbing-comparison':'Generating and aligning local dialogue…',
            'revision-comparison':'Rendering aligned passages locally…',
            'redacted-delivery':'Creating and verifying the minimized WAV…',
            'signed-studio-wav':'Signing and verifying Studio Content Credentials…',
            'fcpxml-delivery':'Packaging the editable timeline and checking media…',
            'audioseal-delivery':'Marking generated speech and measuring the saved WAV…',
            'reviewer-delivery':'Checking sources and signing the reviewer package…',
        }[kind], async () => {
            let job = await request(`${root}/jobs`, {kind,revision,asset_id,format,...parameters});
            const jobPath = `${root}/jobs/${studioId(job.id)}`;
            while (job.status === 'running') {
                if (location() === root && activeJob === 1) progress.value = job.progress * 100;
                await wait(320);
                job = await request(jobPath);
            }
            if (job.status !== 'complete') throw new Error(job.error || 'Studio job failed.');
            const result = job.result;
            if (kind === 'preview' || kind === 'render' || kind === 'consolidate') {
                const url = `${jobPath}/file`;
                return {...result, job_id:job.id, url, report_url: `${url}?report=true`};
            }
            return result;
        });
        if (location() !== root) return null;
        return {...response, revision};
    }

    function seek(time, remember = true) {
        const maximum = studioTimeline()?.duration() || 0;
        playhead = Math.max(0, Math.min(maximum, time));
        if (audio.src && Number.isFinite(audio.duration) && Math.abs(audio.currentTime - playhead) > 0.01) {
            audio.currentTime = Math.min(audio.duration, playhead);
        }
        drawPlayhead();
        if (remember) rememberResumePosition();
    }

    function drawPlayhead() {
        studioTimeline()?.setPlayhead(playhead);
        alignVideo();
        captions.drawPreview(playhead);
    }

    function preparePlaybackMeter() {
        const meter = el('studio-live-meter');
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        if (!meter || !AudioContext) return;
        if (!audioContext) {
            try {
                audioContext = new AudioContext();
                playbackSource = audioContext.createMediaElementSource(audio);
                const splitter = audioContext.createChannelSplitter(2);
                playbackSource.connect(splitter);
                meterChannels = ['left', 'right'].map((side, index) => {
                    const analyser = audioContext.createAnalyser();
                    analyser.fftSize = 1024;
                    splitter.connect(analyser, index);
                    return {analyser, samples:new Float32Array(analyser.fftSize), fill:el(`studio-level-${side}`)};
                });
            } catch {
                meterChannels = [];
                meter.hidden = true;
            }
        }
    }

    function releasePlaybackRoute() {
        if (!playbackRoute) return;
        playbackSource.disconnect(playbackRoute.node);
        playbackRoute.stop();
        playbackRoute = null;
    }

    function readPlaybackMeter() {
        if (!meterChannels.length) return;
        const hasSignal = meterChannels.map(({analyser, samples, fill}) => {
            analyser.getFloatTimeDomainData(samples);
            let peak = 0;
            for (const sample of samples) peak = Math.max(peak, Math.abs(sample));
            const level = Math.max(0, Math.min(1, (20 * Math.log10(peak) + 60) / 60));
            fill.style.setProperty('--studio-level', level.toFixed(3));
            return level > 0;
        }).some(Boolean);
        el('studio-live-meter').dataset.signal = hasSignal ? 'on' : 'off';
    }

    function playbackTick(timestamp) {
        if (audio.paused || audio.ended) return;
        playhead = audio.currentTime;
        drawPlayhead();
        if (timestamp >= nextMeterUpdate) {
            readPlaybackMeter();
            nextMeterUpdate = timestamp + 48;
        }
        playbackFrame = requestAnimationFrame(playbackTick);
    }

    function playbackState(playing) {
        const button = el('studio-play');
        const label = playing ? 'Pause' : 'Play';
        button.setAttribute('aria-pressed', String(playing));
        button.setAttribute('aria-label', label);
        const visibleLabel = button.querySelector('[data-studio-play-label]');
        if (visibleLabel) visibleLabel.textContent = label;
        studio.dataset.playing = String(playing);
        cancelAnimationFrame(playbackFrame);
        if (playing) {
            nextMeterUpdate = 0;
            playbackFrame = requestAnimationFrame(playbackTick);
        } else {
            releasePlaybackRoute();
            for (const {fill} of meterChannels) fill.style.setProperty('--studio-level', '0');
            const meter = el('studio-live-meter');
            if (meter) meter.dataset.signal = 'off';
            video.pause();
        }
    }

    async function play(rate = 1) {
        if (!project || !project.clips.length) return;
        mixPlayer.stop();
        dialogue.pause();
        preparePlaybackMeter();
        clearInterval(reverseTimer);
        reverseTimer = null;
        const token = ++playToken;
        releasePlaybackRoute();
        if (!playbackSource && audioRouting.hasCustomOutput()) {
            throw new Error('This runtime could not open the selected audio route.');
        }
        const route = playbackSource && audioRouting.playback(audioContext);
        if (route) {
            playbackRoute = route;
            playbackSource.connect(route.node);
        }
        try {
            await route?.ready;
            if (token !== playToken) return;
            if (!previewRevision) {
                const result = await runJob('preview');
                if (!result || token !== playToken) return;
                audio.src = result.url;
                previewRevision = result.revision;
            }
            if (audio.ended) seek(0);
            audio.currentTime = playhead;
            audio.playbackRate = Math.min(4, Math.max(0.5, rate));
            await audio.play();
            tell('Playing project');
        } catch (error) {
            if (token !== playToken) return;
            releasePlaybackRoute();
            throw error;
        }
    }

    function pause() {
        mixPlayer.stop();
        const wasPlaying = !audio.paused;
        if (wasPlaying) playhead = audio.currentTime;
        playToken += 1;
        audio.pause();
        releasePlaybackRoute();
        video.pause();
        clearInterval(reverseTimer);
        reverseTimer = null;
        if (wasPlaying) {
            rememberResumePosition();
            tell('Playback paused');
        }
    }

    function transport(event) {
        const {action, rate} = event.detail;
        if (action === 'pause') pause();
        if (action === 'toggle') {
            if (audio.paused && !reverseTimer) return play();
            pause();
        }
        if (action === 'shuttle') {
            if (rate >= 0) return play(rate || 1);
            pause();
            reverseTimer = setInterval(() => {
                seek(playhead + rate * 0.045);
                if (playhead === 0) pause();
            }, 45);
        }
    }

    function clearDownloads() {
        for (const id of ['studio-consolidation-download', 'studio-render-download', 'studio-render-report',
            'studio-redaction-audio', 'studio-redaction-public', 'studio-redaction-internal',
            'studio-fcpxml-download', 'studio-fcpxml-report']) {
            const link = el(id);
            if (!link) continue;
            if (link.href.startsWith('blob:')) URL.revokeObjectURL(link.href);
            link.removeAttribute('href');
            link.hidden = true;
        }
        clearStudioSignature();
        clearReviewerPreflight();
        clearRedactionPreview();
        el('studio-delivery-preflight-status').textContent = '';
    }

    function clearRedactionPreview() {
        const preview = el('studio-redaction-preview');
        if (preview.hasAttribute('src')) {
            preview.pause();
            preview.removeAttribute('src');
            preview.load();
        }
        preview.hidden = true;
    }

    async function exportRedactedDelivery() {
        const start = el('studio-redaction-start').valueAsNumber;
        const end = el('studio-redaction-end').valueAsNumber;
        if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start) {
            throw new Error('Enter a silence interval with an end later than its start.');
        }
        const frameRate = 48000;
        const ranges = [{first_frame:Math.floor(start * frameRate), end_frame_exclusive:Math.ceil(end * frameRate)}];
        const files = {
            'studio-redaction-audio':'url', 'studio-redaction-public':'report_url',
            'studio-redaction-internal':'internal_report_url',
        };
        for (const id of Object.keys(files)) {
            const link = el(id);
            link.hidden = true;
            link.removeAttribute('href');
        }
        clearRedactionPreview();
        const result = await runJob('redacted-delivery', null, 'wav', {redaction:{ranges}});
        if (!result) return;
        for (const [id, key] of Object.entries(files)) {
            const link = el(id);
            link.href = result[key];
            link.hidden = false;
        }
        const preview = el('studio-redaction-preview');
        preview.src = result.url;
        preview.hidden = false;
        tell(`Minimized WAV from r${result.revision} verified. Listen before sharing.`);
    }

    function clearReviewerPreflight() {
        const link = el('studio-reviewer-report');
        if (link.href.startsWith('blob:')) URL.revokeObjectURL(link.href);
        link.removeAttribute('href');
        link.hidden = true;
        el('studio-reviewer-status').textContent = '';
        el('studio-reviewer-holds').replaceChildren();
        const form = el('studio-reviewer-delivery');
        form.reset();
        form.hidden = true;
        for (const id of ['studio-reviewer-zip', 'studio-reviewer-receipt']) {
            const download = el(id);
            download.removeAttribute('href');
            download.hidden = true;
        }
    }

    async function checkReviewerHandoff() {
        await flush();
        const root = location();
        const revision = project.revision;
        const status = el('studio-reviewer-status');
        clearReviewerPreflight();
        status.textContent = 'Checking voice evidence for all sources in the project package…';
        const evidence = await busy('Checking reviewer handoff…', () => request(`${root}/reviewer-preflight?revision=${revision}`));
        if (root !== location() || project.revision !== revision || pending.length || saving) return;
        const labels = {
            'voice-license-unrecorded':'Voice licence not recorded',
            'scope-does-not-declare-distribution':'Declared scope excludes distribution',
            'local-source-integrity-unavailable':'Local source missing or changed',
        };
        const assetName = new Map(project.assets.map(asset => [asset.id, asset.name]));
        const rows = evidence.entries.filter(item => item.hold_reasons.length).map(item => {
            const row = document.createElement('li');
            const scope = item.clips.some(clip => clip.included_in_mix) ? '' : ' · carried in package only';
            row.textContent = `${assetName.get(item.asset_id) || item.asset_id}${scope} · ${item.hold_reasons.map(reason => labels[reason]).join(' · ')}`;
            return row;
        });
        el('studio-reviewer-holds').replaceChildren(...rows);
        const description = {
            hold:`Hold review for ${rows.length} generated voice source(s).`,
            'ready-for-rights-review':`${evidence.voice_assets_checked} generated voice source(s) have declared distribution scope. Confirm recipient rights before sharing.`,
            'no-generated-voice':'The project package contains no Studio-generated voice sources.',
        };
        status.textContent = description[evidence.status];
        const link = el('studio-reviewer-report');
        link.href = URL.createObjectURL(new Blob([JSON.stringify(evidence, null, 2) + '\n'], {type:'application/json'}));
        link.hidden = false;
        el('studio-reviewer-delivery').hidden = evidence.status === 'hold';
    }

    async function prepareReviewerDelivery() {
        const form = el('studio-reviewer-delivery');
        if (form.hidden) return;
        const root = location();
        const reviewer_delivery = {
            recipient_reference:el('studio-reviewer-recipient').value.trim(),
            authorization_reference:el('studio-reviewer-authorization').value.trim(),
            disclosure_reviewed:el('studio-reviewer-attest').checked,
        };
        if (!reviewer_delivery.recipient_reference || !reviewer_delivery.authorization_reference) {
            el('studio-reviewer-status').textContent = 'Enter a recipient and an authorization reference.';
            return;
        }
        const result = await runJob('reviewer-delivery', null, 'wav', {reviewer_delivery});
        if (!result || root !== location() || result.revision !== project.revision) return;
        for (const [id, key] of [['studio-reviewer-zip','url'],['studio-reviewer-receipt','report_url']]) {
            const link = el(id);
            link.href = result[key];
            link.hidden = false;
        }
        form.reset();
        el('studio-reviewer-status').textContent = `Signed handoff ready for r${result.revision}. Keep the ZIP and signed receipt together.`;
    }

    async function checkDeliveryPolicy() {
        await flush();
        const delivery_policy = el('studio-delivery-policy').value;
        const format = el('studio-format').value;
        const root = location();
        const revision = project.revision;
        if (!delivery_policy) return;
        const evidence = await busy('Checking the saved revision…', () => request(`${root}/delivery-preflight`, {
            revision, format, delivery_policy,
        }));
        if (root !== location() || revision !== project.revision || format !== el('studio-format').value
            || delivery_policy !== el('studio-delivery-policy').value) return;
        const conditions = {'wav-requested':'select WAV', 'audio-present':'add at least one clip to an unmuted track'};
        const corrections = evidence.rules.filter(rule=>rule.result==='fail').map(rule=>conditions[rule.id] || rule.id);
        el('studio-delivery-preflight-status').textContent = corrections.length
            ? `r${revision} blocked. To continue, ${corrections.join(' and ')}.`
            : `r${revision} passed WAV archive v${evidence.policy.version} preflight. File checks run during rendering.`;
    }

    function clearStudioSignature() {
        renderedWav = null;
        el('studio-sign-render').hidden = true;
        el('studio-audioseal-delivery').hidden = true;
        for (const id of ['studio-signed-wav', 'studio-signed-report', 'studio-marked-wav', 'studio-marked-report', 'studio-video-download', 'studio-video-report']) {
            const link = el(id);
            link.removeAttribute('href');
            link.hidden = true;
        }
    }

    async function markStudioWav() {
        const source = renderedWav;
        await flush();
        if (!source || renderedWav !== source || source.revision !== project.revision) {
            throw new Error('Render the current revision as WAV first.');
        }
        const result = await runJob('audioseal-delivery', null, 'wav', {render_job_id:source.job});
        if (!result || renderedWav !== source) return;
        for (const [id, url] of [['studio-marked-wav', result.url], ['studio-marked-report', result.report_url]]) {
            const link = el(id);
            link.href = url;
            link.hidden = false;
        }
        tell(`AudioSeal signal measured in ${result.marked_window_count} marked window(s). Listen before sharing.`);
    }

    const videoAdditional = el('studio-video-additional');
    let videoTrackProject;
    function syncVideoTracks() {
        if (project?.id !== videoTrackProject) {
            videoAdditional.replaceChildren();
            videoTrackProject = project?.id;
        }
    }

    async function addVideoTrack() {
        syncVideoTracks();
        if (!videoTrackProject || videoAdditional.childElementCount >= 7) throw new Error('You can add up to seven saved WAVs.');
        const projectId = videoTrackProject;
        const {renders} = await request(`/api/studio/projects/${projectId}/video-renders`);
        if (project?.id !== projectId) return;
        const candidates = renders.filter(item => item.id !== renderedWav?.job);
        if (!candidates.length) throw new Error('Render another language as WAV in this project first.');
        const row = document.createElement('div');
        row.className = 'studio-inline';
        const select = document.createElement('select');
        select.setAttribute('aria-label', 'Saved Studio WAV');
        select.add(new Option('Choose a saved WAV', ''));
        for (const item of candidates) select.add(new Option(`Revision ${item.revision} · ${item.seconds.toFixed(2)} s · ${item.id.slice(0, 8)}`, item.id));
        const language = document.createElement('input');
        language.maxLength = 3;
        language.placeholder = 'Language code';
        language.setAttribute('aria-label', 'Alternate audio language code');
        const remove = document.createElement('button');
        remove.className = 'studio-button';
        remove.type = 'button';
        remove.textContent = 'Remove';
        remove.addEventListener('click', () => row.remove());
        row.append(select, language, remove);
        videoAdditional.append(row);
    }

    el('studio-video-add-track').addEventListener('click', event => {
        const button = event.currentTarget;
        button.disabled = true;
        void addVideoTrack().catch(error => tell(error.message)).finally(() => { button.disabled = false; });
    });

    async function deliverVideo() {
        const source = renderedWav;
        await flush();
        if (!source || renderedWav !== source || source.revision !== project.revision) {
            throw new Error('Render the current revision as WAV first.');
        }
        const clip = project.clips.find(item => item.id === selected);
        const asset = project.assets.find(item => item.id === clip?.asset_id && item.video);
        if (!asset) throw new Error('Select the source video clip on the timeline.');
        const language = el('studio-video-language').value.trim().toLowerCase();
        if (!/^[a-z]{2,3}$/.test(language)) throw new Error('Enter a two or three letter language code.');
        syncVideoTracks();
        const additional_tracks = [...videoAdditional.children].map(row => {
            const code = row.querySelector('input').value.trim().toLowerCase();
            const render_job_id = row.querySelector('select').value;
            if (!render_job_id || !/^[a-z]{2,3}$/.test(code)) throw new Error('Choose a saved WAV and language code for every track.');
            return {render_job_id, language:code, title:`Studio mix (${code})`};
        });
        const video_delivery = {language, title:`Studio mix (${language})`, additional_tracks};
        const result = await runJob('video-delivery', asset.id, 'wav', {render_job_id:source.job, video_delivery});
        if (!result || renderedWav !== source) return;
        for (const [id, url] of [['studio-video-download', result.url], ['studio-video-report', result.report_url]]) {
            const link = el(id);
            link.href = url;
            link.hidden = false;
        }
        tell(`MP4 ready · ${result.audio_tracks} selectable audio tracks`);
    }

    el('studio-video-export').addEventListener('click', () => void deliverVideo().catch(error => tell(error.message)));

    const conversionForm = el('studio-conversion-form');
    const conversionStatus = el('studio-conversion-status');
    const conversionButton = conversionForm.querySelector('button');
    el('studio-conversion').addEventListener('toggle', async event => {
        if (!event.currentTarget.open) return;
        conversionButton.disabled = true;
        try {
            const response = await fetch('/api/voice-production/conversion/targets', {cache:'no-store'});
            if (!response.ok) throw new Error('Could not inspect local RVC configuration.');
            const {configured, models} = await response.json();
            conversionForm.elements.model.replaceChildren(...models.map(id => new Option(id, id)));
            conversionForm.elements.second_model.replaceChildren(new Option('Single voice', ''), ...models.map(id => new Option(id, id)));
            conversionButton.disabled = !configured || !models.length;
            conversionStatus.textContent = conversionButton.disabled
                ? 'Install the optional RVC Project CLI and register local target weights. See the release notes.' : '';
        } catch (error) { conversionStatus.textContent = error.message; }
    });
    conversionForm.addEventListener('submit', event => {
        event.preventDefault();
        const clip = project?.clips.find(item => item.id === selected);
        if (!clip) { conversionStatus.textContent = 'Select an isolated spoken source in Studio.'; return; }
        const fields = conversionForm.elements;
        const voice_conversion = {model:fields.model.value, second_model:fields.second_model.value || null,
            mix:Number(fields.mix.value) / 100, permission:fields.permission.checked};
        fields.permission.checked = false;
        conversionButton.disabled = true;
        void runJob('voice-conversion', clip.asset_id, 'wav', {voice_conversion}).then(result => {
            if (!result) return;
            acceptAsset(result.asset, false);
            conversionStatus.textContent = 'Converted source added. Audition it before applying it to the timeline.';
        }).catch(error => { conversionStatus.textContent = error.message; }).finally(() => { conversionButton.disabled = false; });
    });

    async function signStudioWav() {
        const source = renderedWav;
        await flush();
        if (!source || renderedWav !== source || source.revision !== project.revision) {
            throw new Error('Render the current revision as WAV before signing.');
        }
        const result = await runJob('signed-studio-wav', null, 'wav', {render_job_id:source.job});
        if (!result || renderedWav !== source) return;
        for (const [id, url] of [['studio-signed-wav', result.url], ['studio-signed-report', result.report_url]]) {
            const link = el(id);
            link.href = url;
            link.hidden = false;
        }
        tell(`Signed WAV verified · ${result.interval_count} declared generated interval(s).`);
    }

    let returnPreview = null;

    function clearFcpxmlReview() {
        returnPreview = null;
        el('studio-fcpxml-apply').disabled = true;
        el('studio-fcpxml-return-status').textContent = '';
        el('studio-fcpxml-edits').replaceChildren();
        const link = el('studio-fcpxml-return-report');
        if (link.href.startsWith('blob:')) URL.revokeObjectURL(link.href);
        link.removeAttribute('href');
        link.hidden = true;
    }

    function showFcpxmlReview() {
        el('studio-fcpxml-return-form').reset();
        clearFcpxmlReview();
        el('studio-fcpxml-return').showModal();
    }

    function showFcpxmlReport(evidence) {
        const link = el('studio-fcpxml-return-report');
        if (link.href.startsWith('blob:')) URL.revokeObjectURL(link.href);
        link.href = URL.createObjectURL(new Blob([JSON.stringify(evidence, null, 2) + '\n'], {type:'application/json'}));
        link.hidden = false;
        const seconds = frames => (frames / evidence.sample_rate_hz).toFixed(4);
        const items = evidence.changes.map(change => {
            const item = document.createElement('li');
            item.textContent = `${change.name} · start ${seconds(change.before.first_frame)} → ${seconds(change.after.first_frame)} s`
                + ` · source in ${seconds(change.before.source_first_frame)} → ${seconds(change.after.source_first_frame)} s`
                + ` · duration ${seconds(change.before.frames)} → ${seconds(change.after.frames)} s`;
            return item;
        });
        el('studio-fcpxml-edits').replaceChildren(...items);
        el('studio-fcpxml-return-status').textContent = evidence.applied
            ? `Applied timing in revision ${evidence.output_revision}.`
            : `${items.length} clip(s) with timing changes. Confirm to save a new revision.`;
    }

    async function reviewReturnedFcpxml(apply) {
        await flush();
        const dialog = el('studio-fcpxml-return');
        if (!dialog.open) return;
        const [exchangeReport, timeline] = ['studio-fcpxml-original-report', 'studio-fcpxml-returned-timeline']
            .map(id => el(id).files[0]);
        if (!exchangeReport || !timeline) return;
        const root = location();
        const revision = project.revision;
        const body = new FormData();
        body.set('revision', revision);
        body.set('exchange_report', exchangeReport);
        body.set('timeline', timeline);
        if (apply && returnPreview) body.set('preview_sha256', returnPreview.review_sha256);
        else if (apply) return;
        clearFcpxmlReview();
        try {
            if (apply) {
                const updated = await changeSavedProject(`${root}/fcpxml-return`, body, () => selected);
                if (dialog.open) showFcpxmlReport(updated.fcpxml_evidence);
            } else {
                const evidence = await request(`${root}/fcpxml-return`, body);
                if (!dialog.open || root !== location() || project.revision !== revision
                    || exchangeReport !== el('studio-fcpxml-original-report').files[0]
                    || timeline !== el('studio-fcpxml-returned-timeline').files[0]) return;
                returnPreview = evidence;
                showFcpxmlReport(evidence);
                el('studio-fcpxml-apply').disabled = !evidence.changes.length;
            }
        } catch (error) {
            if (dialog.open) el('studio-fcpxml-return-status').textContent = error.message;
        }
    }

    async function exportFcpxml() {
        const links = [[el('studio-fcpxml-download'), 'url'], [el('studio-fcpxml-report'), 'report_url']];
        for (const [link] of links) {
            link.hidden = true;
            link.removeAttribute('href');
        }
        const result = await runJob('fcpxml-delivery');
        if (!result || result.revision !== project.revision) return;
        for (const [link, key] of links) {
            link.href = result[key];
            link.hidden = false;
        }
        tell(`Timeline ready · r${result.revision} · ${result.clip_count} clip(s).`);
    }

    async function exportFile(kind) {
        const delivery_policy = kind === 'render' ? el('studio-delivery-policy').value : '';
        const result = await runJob(kind, null, el('studio-format').value || 'wav',
            delivery_policy ? {delivery_policy} : {});
        if (!result) return;
        const link = el(kind === 'consolidate' ? 'studio-consolidation-download' : 'studio-render-download');
        link.href = result.url;
        link.hidden = false;
        if (kind === 'consolidate') link.click();
        link.textContent = kind === 'render' ? `Download audio · r${result.revision}` : `Download project · r${result.revision}`;
        if (kind === 'render' && el('studio-render-report')) {
            clearStudioSignature();
            if (result.extension === 'wav' && result.revision === project.revision) {
                renderedWav = {job:result.job_id, revision:result.revision};
                el('studio-sign-render').hidden = false;
                const generatedAssets = new Set(project.assets.filter(asset => asset.dialogue?.take?.origin === 'local_render')
                    .map(asset => asset.id));
                const unmutedTracks = new Set(project.tracks.filter(track => !track.muted).map(track => track.id));
                el('studio-audioseal-delivery').hidden = !project.clips.some(clip => generatedAssets.has(clip.asset_id)
                    && unmutedTracks.has(clip.track_id));
            }
            el('studio-render-report').href = result.report_url;
            el('studio-render-report').hidden = false;
        }
        tell(result.clipped ? 'Render complete. The mix exceeded 0 dBFS. Lower gain and render again.' :
            kind === 'render' ? 'Audio render complete' : 'Portable project folder is ready to download');
    }

    async function prepareDialogueTake(clipId, draft, session, player) {
        const id = project.id;
        pause();
        await flush();
        if (project.id !== id || selected !== clipId) throw new Error('Select the dialogue clip again.');
        const url = `${location()}/dialogue/${studioId(clipId)}/preview`;
        const payload = {revision:project.revision, ...draft};
        return session ? player.stream(session, url + '/stream', payload) : request(url, payload);
    }

    async function markDialogueScene(clipId, name) {
        await flush();
        const clip = selectedClip();
        if (clip?.id !== clipId) throw new Error('Select the dialogue clip again.');
        return saveSceneMarker(clip.start, name);
    }

    async function saveSceneMarker(time, name) {
        if (!name.trim()) throw new Error('Enter a scene name.');
        const atStart = marker => marker.label.startsWith('Scene · ') && marker.time === time;
        const previous = project.markers.find(atStart);
        const markers = project.markers.filter(marker => !atStart(marker));
        if (markers.length >= 128) throw new Error('This project already has 128 markers.');
        change({...project, markers:[...markers, {...previous, time, label:`Scene · ${name.trim()}`}]}, 'Set scene start', false);
        await flush();
    }

    window.aemStudioLabelCaptions = async (url, revision) => {
        if (captions.hasDraft() || navigating) throw new Error('Save or discard the current subtitle edit first.');
        const root = location();
        await flush();
        if (location() !== root || revision !== project.revision) throw new Error('Run the analysis again on the current revision.');
        const result = await request(url, {revision});
        if (location() === root && project.revision === revision) {
            project = result.project;
            clearPreview();
            clearDownloads();
            refresh();
        }
        return result;
    };

    async function changeSavedProject(url, body, selectedAfter, method = 'POST') {
        if (navigating || recorder || microphonePending) throw new Error('Finish the current Studio operation first.');
        if (captions.hasDraft()) throw new Error('Save or discard the current subtitle edit first.');
        const id = project.id;
        navigating = true;
        stage.inert = true;
        refreshNavigation();
        try {
            await flush();
            if (project.id !== id) throw new Error('The active project changed. Open the intended project again.');
            const payload = body instanceof FormData ? body : {revision:project.revision, ...body};
            if (payload instanceof FormData) payload.set('revision', project.revision);
            const revised = await request(url, payload, method);
            if (project.id !== id) return revised;
            project = revised;
            selected = selectedAfter(revised);
            clearPreview();
            clearDownloads();
            refresh();
            tell(`${revised.history[0].label} · revision ${revised.revision}`);
            return revised;
        } catch (error) {
            if (error.status === 409) {
                conflict = true;
                tellsConflict();
                dialogue.update(dialogueSnapshot());
                effects.update(effectSnapshot());
                dubbing.update(effectSnapshot());
            }
            throw error;
        } finally {
            navigating = false;
            stage.inert = false;
            refreshNavigation();
        }
    }

    async function mutateDialogueTake(clipId, action, body) {
        return changeSavedProject(`${location()}/dialogue/${studioId(clipId)}/${action}`, body, () => clipId);
    }

    async function prepareSoundEffect(body) {
        const id = project.id;
        await flush();
        if (project.id !== id) throw new Error('The active project changed. Open the intended project again.');
        return request(`${location()}/effects/preview`, {revision:project.revision, ...body});
    }

    async function applySoundEffect(preview_id, revision) {
        await changeSavedProject(`${location()}/effects/apply`, {preview_id, revision}, state => state.clips.at(-1)?.id);
        window.aemStudioLayout.openPanel('inspector', true);
        if (selectedClip()) seek(selectedClip().start);
    }

    async function reviewSoundEffect(clipId, revision) {
        return changeSavedProject(`${location()}/effects/${studioId(clipId)}/review`, {revision}, () => clipId);
    }

    async function compareSceneEffects(sceneStart) {
        try {
            const result = await runJob('effect-comparison', null, 'wav', {scene_start:sceneStart});
            if (result) tell(`Scene comparison ready · r${result.revision}`);
            return result;
        } catch (error) {
            tell(error.message);
            throw error;
        }
    }

    function refreshNavigation() {
        const noUndo = navigating || conflict || !(project.can_undo || pending.length || saving);
        const noRedo = navigating || conflict || !project.can_redo || Boolean(pending.length || saving);
        el('studio-timeline-undo').disabled = el('studio-undo').disabled = el('studio-caption-undo').disabled = noUndo;
        el('studio-timeline-redo').disabled = el('studio-redo').disabled = el('studio-caption-redo').disabled = noRedo;
        refreshResetAction();
    }

    function requireTimelineResetReady() {
        if (recorder || microphonePending) throw new Error('Stop the recording before resetting the timeline.');
        if (captions.hasDraft()) throw new Error('Save or discard the current subtitle edit before resetting the timeline.');
        if (conflict) throw new Error('Reload the latest project before resetting the timeline.');
        if (navigating || activeJob || welcomePending || newProjectPending) {
            throw new Error('Wait for the current Studio operation to finish, then reset the timeline.');
        }
    }

    async function openTimelineReset() {
        const dialog = el('studio-reset-dialog');
        if (dialog.open || !hasTimelineContent()) return;
        const current = project;
        const transition = projectTransition;
        requireTimelineResetReady();
        await flush();
        if (dialog.open) return;
        if (current !== project || transition !== projectTransition) {
            throw new Error('The active project changed. Review the timeline before resetting it.');
        }
        requireTimelineResetReady();
        if (!hasTimelineContent()) return;
        resetTarget = {project, transition, revision: project.revision, trigger:document.activeElement};
        const {name, revision, clips, markers, captions:subtitles} = project;
        const count = (items, label) => `${items.length} ${label}${items.length === 1 ? '' : 's'}`;
        el('studio-reset-summary').textContent = `${name} · r${revision} · ${count(clips, 'clip')} · ${count(markers, 'marker')} · ${count(subtitles, 'subtitle')}`;
        el('studio-reset-status').textContent = '';
        el('studio-reset-confirm').disabled = false;
        dialog.showModal();
        el('studio-reset-cancel').focus();
    }

    async function resetTimeline() {
        const dialog = el('studio-reset-dialog');
        if (!dialog.open || !resetTarget || resetSubmitting) return;
        const confirm = el('studio-reset-confirm');
        const cancel = el('studio-reset-cancel');
        const resetStatus = el('studio-reset-status');
        const target = resetTarget;
        const targetIsCurrent = () => target.project === project && target.revision === project.revision &&
            target.transition === projectTransition && !pending.length && !saving;
        resetStatus.textContent = '';
        if (!targetIsCurrent()) {
            confirm.disabled = true;
            resetStatus.textContent = 'The project changed. Cancel and open Reset Timeline again to review the current revision.';
            return;
        }
        try {
            requireTimelineResetReady();
            resetSubmitting = confirm.disabled = cancel.disabled = true;
            resetStatus.textContent = 'Saving the reset…';
            await changeSavedProject(location(), {revision:target.revision, label:'Reset timeline',
                document:asDocument({...project, clips:[], markers:[], captions:[]})}, () => null, 'PUT');
            seek(0);
            dialog.close();
        } catch (error) {
            resetStatus.textContent = error.status === 409
                ? 'The project changed in another window. Cancel, reload the project and review the current timeline.'
                : error.message;
        } finally {
            resetSubmitting = cancel.disabled = false;
            confirm.disabled = conflict || !targetIsCurrent();
            if (dialog.open) (confirm.disabled ? cancel : confirm).focus();
        }
    }

    function resetView() {
        if (navigating) return;
        window.aemStudioLayout.reset();
        el('studio-view-timeline').click();
        studioTimeline().resetView();
        tell('Studio view restored.');
    }

    async function restoreState(endpoint, parameters) {
        if (!project || navigating) return;
        if (captions.hasDraft()) throw new Error('Save the current subtitle before navigating history.');
        const current = project.id;
        const historyTrigger = document.activeElement?.closest('#studio-timeline-undo, #studio-timeline-redo');
        navigating = true;
        stage.inert = true;
        refreshNavigation();
        try {
            await flush();
            if (project.id !== current) return;
            const restored = await request(`${location()}/${endpoint}`, {revision:project.revision, ...parameters});
            if (project.id !== current) return;
            project = restored;
            if (!selectedClip()) selected = null;
            clearPreview();
            refresh();
            tell(restored.history[0].label);
        } catch (error) {
            if (project.id === current && error.status === 409) {
                conflict = true;
                tellsConflict();
            }
            throw error;
        } finally {
            navigating = false;
            stage.inert = false;
            refreshNavigation();
            if (historyTrigger && document.activeElement === document.body) {
                (historyTrigger.disabled ? el('studio-timeline') : historyTrigger).focus({preventScroll:true});
            }
        }
    }

    function undoOrRedo(isUndo) {
        return restoreState('navigate', {direction:isUndo ? 'undo' : 'redo'});
    }

    function addTrack() {
        if (project.tracks.length >= 32) return;
        change({...project, tracks:[...project.tracks, {id:token(),name:`Audio ${project.tracks.length + 1}`,muted:false}]}, 'Added track');
    }

    function selectMarker(index) {
        markerIndex = index;
        const marker = index === null ? null : project.markers[index];
        el('studio-marker-label').value = marker?.label ?? `Marker ${project.markers.length + 1}`;
        el('studio-marker-time').value = (marker?.time ?? playhead).toFixed(4);
        el('studio-marker-note').value = marker?.note ?? '';
        el('studio-marker-delete').hidden = !marker;
        el('studio-marker-save').disabled = !marker && project.markers.length >= 128;
        for (const button of el('studio-marker-list').querySelectorAll('[data-marker-index]')) {
            button.setAttribute('aria-pressed', String(Number(button.dataset.markerIndex) === index));
        }
    }

    function openMarkers(index = null) {
        if (!project || conflict || navigating || (index !== null && !project.markers[index])) return;
        const dialog = el('studio-marker-dialog');
        markerProject = project.id;
        const list = el('studio-marker-list');
        const ordered = project.markers.map((marker, index) => ({marker, index}))
            .sort((a, b) => a.marker.time - b.marker.time);
        list.replaceChildren(...ordered.map(({marker, index}) => {
            const row = document.createElement('li');
            const edit = action(`${marker.label} · ${marker.time.toFixed(4)} s`, () => selectMarker(index));
            edit.dataset.markerIndex = String(index);
            const jump = action('Go to', () => {
                seek(marker.time);
                dialog.close();
                el('studio-timeline').focus({preventScroll:true});
            }, `Go to ${marker.label} at ${marker.time.toFixed(4)} seconds`);
            row.append(edit, jump);
            return row;
        }));
        if (!ordered.length) {
            const empty = document.createElement('li');
            empty.textContent = 'No markers yet.';
            list.append(empty);
        }
        el('studio-marker-new').disabled = project.markers.length >= 128;
        selectMarker(index);
        if (!dialog.open) dialog.showModal();
        el('studio-marker-label').select();
    }

    function addMarker() {
        if (project?.markers.length < 128) openMarkers();
    }

    function commitMarker(remove = false) {
        if (!project || project.id !== markerProject || conflict || navigating) return;
        const markers = [...project.markers];
        const editing = markerIndex !== null;
        if (editing && !markers[markerIndex]) return;
        const dialog = el('studio-marker-dialog');
        if (remove) {
            if (!editing) return;
            markers.splice(markerIndex, 1);
            change({...project, markers}, 'Deleted marker', false);
        } else {
            const label = el('studio-marker-label');
            const name = label.value.trim();
            if (!name) {
                label.setCustomValidity('Enter a marker label.');
                label.reportValidity();
                return;
            }
            const time = el('studio-marker-time').valueAsNumber;
            const note = el('studio-marker-note').value.trim();
            if (!Number.isFinite(time) || time < 0 || time > 7200 || (!editing && markers.length >= 128)) return;
            const next = {time, label:name, ...(note ? {note} : {})};
            const before = markers[markerIndex];
            if (editing && before.time === time && before.label === name && (before.note || '') === note) {
                dialog.close();
                return;
            }
            if (editing) markers[markerIndex] = next;
            else markers.push(next);
            change({...project, markers}, editing ? 'Edited marker' : 'Added marker', false);
        }
        dialog.close();
    }

    async function contextAction(kind) {
        const clip = selectedClip();
        if (!clip) return;
        if (kind === 'remove-clip') substitute(clip, [], 'Removed clip');
        if (kind === 'automation') {
            const time = Math.max(0, Math.min(duration(clip), playhead - clip.start));
            const field = el('studio-keyframe-gain');
            if (!field.reportValidity()) return;
            const db = Number(field.value);
            const automation = (clip.automation || []).filter(point => Math.abs(point.time - time) > 0.01);
            if (automation.length >= 100) throw new Error('A clip can have up to 100 gain points.');
            automation.push({time,db});
            updateClip({...clip, automation}, 'Set gain automation');
        }
        if (kind === 'align-beat') {
            if (!project.bpm) throw new Error('Set a tempo before aligning a clip.');
            const beat = 60 / project.bpm;
            updateClip({...clip, start:Math.round(clip.start / beat) * beat}, 'Aligned clip to beat');
        }
        const jobs = {'remove-silences':'silences','isolate-voice':'isolate','split-stems':'split-stems',transcribe:'transcribe'};
        if (!jobs[kind]) return;
        const result = await runJob(jobs[kind], clip.asset_id);
        if (!result) return;
        const current = project.clips.find(item => item.id === clip.id);
        if (kind === 'split-stems') {
            for (const asset of Object.values(result.stems)) acceptAsset(asset, false);
            tell('Voice and background assets are ready. Audition them before using them in a mix.');
            return;
        }
        if (kind === 'isolate-voice') {
            acceptAsset(result, false);
            tell('Voice asset added. Use Add to place it on the timeline.');
            return;
        }
        if (kind === 'remove-silences') {
            if (!current || pending.length || project.revision !== result.revision) {
                tell('The clip changed while it was being analysed. Run the analysis again.');
                return;
            }
            let cursor = current.in_point;
            let next = current.start;
            const remaining = [];
            for (const [start, end] of result.regions) {
                if (end <= cursor || start >= current.out_point) continue;
                const part = slice(current, cursor, Math.max(cursor, start), next);
                if (part) { remaining.push(part); next += duration(part); }
                cursor = Math.min(current.out_point, end);
            }
            const last = slice(current, cursor, current.out_point, next);
            if (last) remaining.push(last);
            if (remaining.length === 1 && duration(remaining[0]) === duration(current)) tell('No long silences found in this clip.');
            else substitute(current, remaining, 'Removed long silences');
            return;
        }
        items.set(clip.asset_id, result.segments);
        renderInspector();
        tell('Transcript ready');
    }

    async function record(inputId) {
        if (!project || recorder || microphonePending || !panel.classList.contains('active')) return;
        if (openingProject !== null || navigating || conflict) {
            throw new Error('Wait for the intended project to finish opening before recording.');
        }
        const targetId = project.id;
        const departure = studioDeparture;
        if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error('Microphone recording is unavailable in this runtime.');
        if (project.clips.length >= 256 || project.tracks.length >= 32) {
            throw new Error('Free a clip and a track slot before recording.');
        }
        microphonePending = true;
        refreshResetAction();
        let stream;
        try {
            stream = await navigator.mediaDevices.getUserMedia({
                audio:{...(inputId ? {deviceId:{exact:inputId}} : {}),
                    echoCancellation:false, noiseSuppression:false, autoGainControl:false},
            });
            if (departure !== studioDeparture || !panel.classList.contains('active') || project?.id !== targetId) {
                stream.getTracks().forEach(track => track.stop());
                return;
            }
            const track = stream.getAudioTracks()[0];
            const actualInput = track?.getSettings().deviceId;
            if (!track || (inputId && actualInput && actualInput !== inputId)) {
                stream.getTracks().forEach(track => track.stop());
                throw new Error('Studio could not open the requested input. No recording was started.');
            }
        } finally {
            microphonePending = false;
            refreshResetAction();
        }
        const candidates = ['audio/mp4','audio/webm;codecs=opus','audio/webm'];
        const mimeType = candidates.find(type => MediaRecorder.isTypeSupported(type));
        const position = playhead;
        const chunks = [];
        const maxRecordingBytes = 480 * 1024 * 1024;
        let recordedBytes = 0;
        let stoppedAtLimit = false;
        let session;
        try {
            session = new MediaRecorder(stream, mimeType ? {mimeType} : {});
            session.addEventListener('dataavailable', event => {
                if (!event.data.size) return;
                recordedBytes += event.data.size;
                if (recordedBytes <= maxRecordingBytes) chunks.push(event.data);
                if (recordedBytes >= maxRecordingBytes - 8 * 1024 * 1024) {
                    stoppedAtLimit = true;
                    if (session.state === 'recording') session.stop();
                }
            });
            session.addEventListener('stop', () => {
                stream.getTracks().forEach(track => track.stop());
                recorder = null;
                microphonePending = Boolean(chunks.length);
                refreshResetAction();
                studio.dataset.recording = 'false';
                el('studio-record-stop').disabled = el('studio-record-stop').hidden = true;
                const recordStatus = el('studio-record-status');
                recordStatus.textContent = chunks.length ? 'Saving recording…' : 'No audio was recorded.';
                if (!chunks.length) {
                    el('studio-record-start').disabled = false;
                    return;
                }
                const type = session.mimeType || mimeType || 'audio/webm';
                const extension = type.includes('mp4') ? 'm4a' : 'webm';
                const filename = `Recording ${new Date().toISOString().slice(0,19).replaceAll(':','-')}.${extension}`;
                const file = new File(chunks, filename, {type});
                perform(async () => {
                    let asset;
                    try {
                        if (project?.id !== targetId) throw new Error('The active project changed before the take could be saved.');
                        asset = await importInput(file, false);
                        if (!asset) throw new Error('Studio could not save the take to project media.');
                        if (position + asset.duration > 7200 || project.clips.length >= 256 || project.tracks.length >= 32) {
                            throw new Error('Recording is in project media. The clip would exceed the timeline or track limit.');
                        }
                        const track = {id:token(),name:`Recording ${project.tracks.length + 1}`,muted:false};
                        const clip = makeClip(asset, track.id, position);
                        selected = clip.id;
                        change({...project,tracks:[...project.tracks, track],clips:[...project.clips,clip]}, 'Recorded microphone take');
                        await flush();
                        recordStatus.textContent = stoppedAtLimit
                            ? 'Recording reached the size limit and was saved to its own track.'
                            : 'Recording saved to its own track.';
                    } catch (error) {
                        if (!asset) {
                            const recovery = el('studio-record-recovery');
                            if (recovery.hasAttribute('href')) URL.revokeObjectURL(recovery.href);
                            recovery.href = URL.createObjectURL(file);
                            recovery.download = filename;
                            recovery.hidden = false;
                        }
                        recordStatus.textContent = error.message;
                        throw error;
                    } finally {
                        microphonePending = false;
                        el('studio-record-start').disabled = false;
                        refreshResetAction();
                    }
                });
            }, {once:true});
            session.start(1000);
        } catch (error) {
            stream.getTracks().forEach(track => track.stop());
            throw error;
        }
        recorder = session;
        refreshResetAction();
        studio.dataset.recording = 'true';
        el('studio-record-start').disabled = true;
        el('studio-record-stop').disabled = el('studio-record-stop').hidden = false;
        el('studio-record-status').textContent = 'Microphone recording';
        tell('Microphone recording');
    }

    el('studio-project-form').addEventListener('submit', event => {
        event.preventDefault();
        const submit = event.currentTarget.querySelector('[type=submit]');
        perform(async () => {
            if (newProjectPending) return;
            const message = el('studio-new-status');
            if (message) message.textContent = '';
            const name = el('studio-project-name').value.trim();
            try {
                if (!name) throw new Error('Enter a project name.');
                if (recorder || microphonePending) throw new Error('Stop the recording before creating a new project.');
                if (captions.hasDraft()) throw new Error('Save or discard the current subtitle edit before creating a new project.');
                newProjectPending = submit.disabled = true;
                await flush();
                const created = await request(path, {name});
                await addOptionAndOpen(created);
            } catch (error) {
                if (message) message.textContent = error.message;
                throw error;
            } finally {
                newProjectPending = submit.disabled = false;
            }
        });
    });
    async function addOptionAndOpen(created) {
        await showProject(created.id);
        el('studio-new-dialog').close();
    }
    select.addEventListener('change', () => {
        if (!select.value) return;
        const requested = select.value;
        if (project) select.value = project.id;
        perform(() => showProject(requested));
    });
    const on = (id, handler) => el(id)?.addEventListener('click', () => perform(handler));
    on('studio-reset-view', resetView);
    on('studio-reset-timeline', openTimelineReset);
    on('studio-reset-confirm', resetTimeline);
    on('studio-reset-cancel', () => { if (!resetSubmitting) el('studio-reset-dialog').close(); });
    el('studio-reset-dialog')?.addEventListener('cancel', event => {
        if (resetSubmitting) event.preventDefault();
    });
    el('studio-reset-dialog')?.addEventListener('close', () => {
        const trigger = resetTarget?.trigger;
        resetTarget = null;
        const summary = el('studio-project-menu').querySelector('summary');
        for (const destination of [trigger, summary, el('studio-timeline')]) {
            if (!destination?.matches(':enabled, [tabindex="0"], summary')) continue;
            destination.focus({preventScroll:true});
            if (document.activeElement === destination) break;
        }
    });
    on('studio-import', () => el('studio-file-input').click());
    el('studio-welcome-import')?.addEventListener('click', () => el('studio-file-input').click());
    on('studio-welcome-sample', () => startWithFile());
    on('studio-reload', () => {
        if (window.confirm('Reload the saved project and discard the current unsaved changes?')) return showProject(project.id, true);
    });
    on('studio-project-bundle', () => el('studio-bundle-input').click());
    el('studio-bundle-input')?.addEventListener('change', event => {
        const [file] = event.target.files;
        event.target.value = '';
        if (!file) return;
        perform(async () => {
            await flush();
            const body = new FormData();
            body.set('file', file);
            const restored = await busy('Opening consolidated project…', () => request(`${path}/from-package`,body));
            await showProject(restored.id);
        });
    });
    on('studio-use-current', async () => {
        if (!state.fileId) throw new Error('Open an audio file in Home first.');
        await flush();
        const id = project.id;
        const item = await busy('Copying the source into the project…', () => request(`${location()}/assets/from-workspace`,
            {file_id:state.fileId,name:state.fileName}));
        if (project?.id === id) acceptAsset(item, true);
    });
    el('studio-file-input').addEventListener('change', event => {
        const [file] = event.target.files;
        event.target.value = '';
        if (file) perform(() => project ? importInput(file, true) : startWithFile(file));
    });
    async function startWithFile(file) {
        if (welcomePending) return;
        welcomePending = true;
        const welcomeButtons = ['studio-welcome-import', 'studio-welcome-sample'].map(el).filter(Boolean);
        for (const button of welcomeButtons) button.disabled = true;
        try {
            const isSample = !file;
            if (isSample) {
                const response = await fetch('/static/media/studio-sample.wav');
                if (!response.ok) throw new Error('The bundled sample could not be opened.');
                file = new File([await response.blob()], 'Studio sample.wav', {type:'audio/wav'});
            }
            const name = isSample ? 'Studio sample' : file.name.replace(/\.[^.]+$/, '').trim().slice(0, 100) || 'New project';
            await flush();
            const created = await request(path, {name});
            await showProject(created.id);
            if (project.id !== created.id) return;
            const item = await importInput(file, !isSample);
            if (isSample && item) {
                const [firstTrack] = project.tracks;
                const secondTrack = {id:token(), name:'Audio 2', muted:false};
                const cut = 5;
                const first = {...makeClip(item, firstTrack.id, 0), out_point:cut};
                const second = {...makeClip(item, secondTrack.id, cut), in_point:cut};
                selected = first.id;
                change({...project, tracks:[firstTrack, secondTrack], clips:[first, second]}, 'Opened sample edit');
            }
            el('studio-timeline').focus({preventScroll:true});
        } finally {
            welcomePending = false;
            for (const button of welcomeButtons) button.disabled = false;
        }
    }
    el('studio-relink-input').addEventListener('change', event => {
        const [file] = event.target.files;
        const identity = relinkId;
        event.target.value = '';
        relinkId = null;
        perform(() => importInput(file, false, identity));
    });
    on('studio-add-track', addTrack);
    on('studio-compose-dialogue', () => window.aemDialogue.compose(project?.id));
    on('studio-generate-effect', effects.open);
    on('studio-dub-open', dubbing.open);
    on('studio-add-marker', addMarker);
    on('studio-markers-open', () => openMarkers(project?.markers.length ? 0 : null));
    on('studio-marker-new', () => {
        selectMarker(null);
        el('studio-marker-label').select();
    });
    on('studio-marker-cancel', () => el('studio-marker-dialog').close());
    on('studio-marker-delete', () => commitMarker(true));
    el('studio-marker-label')?.addEventListener('input', event => event.target.setCustomValidity(''));
    el('studio-marker-form')?.addEventListener('submit', event => {
        event.preventDefault();
        commitMarker();
    });
    document.addEventListener('aem-studio-marker-edit', event => openMarkers(event.detail.index));
    on('studio-add-scene', () => {
        if (!project) return;
        sceneTarget = {id:project.id, time:Math.round(playhead * 48000) / 48000};
        const current = project.markers.find(marker => marker.time === sceneTarget.time && marker.label.startsWith('Scene · '));
        el('studio-scene-name').value = current?.label.slice('Scene · '.length) || '';
        el('studio-scene-position').textContent = `Playhead · ${sceneTarget.time.toFixed(3)} s`;
        el('studio-scene-status').textContent = '';
        el('studio-scene-dialog').showModal();
    });
    on('studio-scene-cancel', () => el('studio-scene-dialog').close());
    el('studio-scene-form').addEventListener('submit', event => {
        event.preventDefault();
        perform(async () => {
            const button = el('studio-scene-save');
            if (button.disabled) return;
            button.disabled = true;
            try {
                await flush();
                if (project?.id !== sceneTarget?.id) throw new Error('Open the intended project and select the scene start.');
                await saveSceneMarker(sceneTarget.time, el('studio-scene-name').value);
                el('studio-scene-dialog').close();
            } catch (error) {
                el('studio-scene-status').textContent = error.message;
            } finally {
                button.disabled = false;
            }
        });
    });
    on('studio-play', () => transport({detail:{action:'toggle'}}));
    on('studio-mix-stream', streamMix);
    on('studio-stop', () => { pause(); seek(0); });
    for (const id of ['studio-format','studio-delivery-policy']) {
        el(id).addEventListener('change', () => {
            el('studio-delivery-preflight-status').textContent = '';
            el('studio-delivery-preflight').disabled = !el('studio-delivery-policy').value;
        });
    }
    on('studio-compare-sources', showSourceSimilarity);
    el('studio-source-comparison').addEventListener('close', clearSourceSimilarity);
    for (const id of ['studio-similarity-reference', 'studio-similarity-candidate']) {
        el(id).addEventListener('change', clearSourceSimilarity);
    }
    el('studio-source-similarity-form').addEventListener('submit', event => {
        event.preventDefault();
        perform(compareSources);
    });
    on('studio-delivery-preflight', checkDeliveryPolicy);
    on('studio-reviewer-preflight', checkReviewerHandoff);
    el('studio-reviewer-delivery').addEventListener('submit', event => {
        event.preventDefault();
        perform(prepareReviewerDelivery);
    });
    on('studio-export', () => exportFile('render'));
    on('studio-sign-render', signStudioWav);
    on('studio-mark-dialogue', markStudioWav);
    on('studio-redact', exportRedactedDelivery);
    on('studio-consolidate', () => exportFile('consolidate'));
    on('studio-export-fcpxml', exportFcpxml);
    on('studio-review-fcpxml', showFcpxmlReview);
    on('studio-fcpxml-apply', () => reviewReturnedFcpxml(true));
    el('studio-fcpxml-return').addEventListener('close', clearFcpxmlReview);
    el('studio-fcpxml-return-form').addEventListener('change', clearFcpxmlReview);
    el('studio-fcpxml-return-form').addEventListener('submit', event => {
        event.preventDefault();
        perform(() => reviewReturnedFcpxml(false));
    });
    on('studio-timeline-undo', () => undoOrRedo(true));
    on('studio-timeline-redo', () => undoOrRedo(false));
    on('studio-undo', () => undoOrRedo(true));
    on('studio-redo', () => undoOrRedo(false));
    on('studio-caption-undo', () => undoOrRedo(true));
    on('studio-caption-redo', () => undoOrRedo(false));
    on('studio-trusted-signers', async () => {
        renderTrustedSigners(await request(signersPath));
        signerForm();
        el('studio-signers-status').textContent = '';
        el('studio-signers-dialog').showModal();
    });
    on('studio-signer-cancel', () => signerForm());
    el('studio-signer-form').addEventListener('submit', event => {
        event.preventDefault();
        const fingerprint = el('studio-signer-fingerprint').value;
        const name = el('studio-signer-name').value.trim();
        const signer = replacingSigner;
        perform(() => updateSignerList(
            () => signer ? request(`${signersPath}/${studioId(signer.id)}`, {previous_fingerprint:signer.fingerprint, fingerprint}, 'PUT') :
                request(signersPath, {name, fingerprint}),
            signer ? `Confirmed replacement key for ${name}.` : `Confirmed key for ${name}.`
        ));
    });
    on('studio-identity-import', () => {
        if (el('studio-identity-expected-key').reportValidity()) el('studio-identity-input').click();
    });
    el('studio-identity-input').addEventListener('change', event => {
        const [file] = event.target.files;
        event.target.value = '';
        if (!file || !project) return;
        const expected = el('studio-identity-expected-key').value;
        const expectedSigner = el('studio-identity-expected-signer').value;
        const verified = el('studio-identity-verified');
        verified.hidden = true;
        perform(async () => {
            const id = project.id;
            await flush();
            if (project.id !== id) return;
            const body = new FormData();
            body.set('file', file);
            if (expected) body.set('expected_fingerprint', expected);
            if (expectedSigner) body.set('expected_signer', expectedSigner);
            let item;
            try {
                item = await busy('Importing file identity…', () => request(`${location()}/file-identities`, body));
            } catch (error) {
                if (project.id === id) {
                    verified.textContent = error.message;
                    verified.hidden = false;
                }
                throw error;
            }
            if (project.id === id) {
                acceptAsset(item, !item.reused);
                const result = item.signature.expected_key_matched ? 'Signature verified against the expected key' : 'Signature verified';
                const trust = item.signer_trust;
                const prior = trust.previous_trusted_signers?.join(', ');
                const label = trust.status === 'trusted' ? `Trusted signer · ${trust.name}` :
                    trust.status === 'retired' ? `Retired key for ${trust.name}` :
                    prior ? `Unknown key for this file. Previously imported with trusted keys from ${prior}.` : 'Unknown signing key';
                verified.textContent = `${result} · ${label} · Ed25519 · ${item.signature.fingerprint}`;
                verified.hidden = false;
            }
        });
    });
    on('studio-record-start', () => audioRouting.open(true));
    on('studio-record-stop', () => recorder?.stop());
    el('studio-bpm').addEventListener('change', event => {
        if (project && event.target.reportValidity()) change({...project, bpm:event.target.value ? Number(event.target.value) : null}, 'Set beat grid');
    });
    for (const [id,key] of Object.entries(fields)) {
        el(`studio-clip-${id}`).addEventListener('change', event => perform(() => {
            if (event.target.reportValidity()) updateClip({...selectedClip(),[key]:Number(event.target.value)});
        }));
    }
    el('studio-clip-bypass').addEventListener('change', event => perform(() => updateClip({...selectedClip(),effects_bypass:event.target.checked}, 'Changed effect bypass')));
    el('studio-clip-track').addEventListener('change', event => perform(() => updateClip({...selectedClip(),track_id:event.target.value})));
    for (const button of panel.querySelectorAll('[data-studio-action]')) {
        button.addEventListener('click', () => perform(() => contextAction(button.dataset.studioAction)));
    }
    audio.addEventListener('timeupdate', () => {
        if (!audio.paused || audio.ended) {
            playhead = audio.currentTime;
            drawPlayhead();
        }
    });
    audio.addEventListener('play', () => playbackState(true));
    audio.addEventListener('pause', () => playbackState(false));
    audio.addEventListener('ended', () => {
        playbackState(false);
        rememberResumePosition();
        tell('Playback finished');
    });
    video.addEventListener('loadedmetadata', alignVideo);
    video.addEventListener('error', () => tell('This video codec cannot be previewed. Its audio is available.'));
    document.addEventListener('studio:aspect', event => {
        if (project && project.aspect !== event.detail.aspect) change({...project, aspect:event.detail.aspect}, 'Changed preview aspect', false);
    });
    document.addEventListener('aem-studio-change', event => change(event.detail.project, event.detail.label));
    document.addEventListener('aem-studio-select', event => {
        selected = event.detail.clipId;
        refresh();
    });
    document.addEventListener('aem-studio-seek', event => seek(event.detail.time));
    document.addEventListener('aem-studio-transport', event => perform(() => transport(event)));
    document.addEventListener('aem-studio-notice', event => tell(event.detail.message));
    document.addEventListener('aem-studio-command', event => {
        if (!project) return;
        const handlers = {undo:()=>undoOrRedo(true), redo:()=>undoOrRedo(false), render:()=>exportFile('render'),
            consolidate:()=>exportFile('consolidate'), import:()=>el('studio-file-input').click(), marker:addMarker,
            'track-add':addTrack, 'remove-silences':()=>contextAction('remove-silences'), transcribe:()=>contextAction('transcribe')};
        if (handlers[event.detail.action]) perform(handlers[event.detail.action]);
    });
    window.addEventListener('beforeunload', event => {
        if (pending.length || saving || recorder || microphonePending) {
            event.preventDefault();
            event.returnValue = '';
        }
    });
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden) return;
        if (panel.classList.contains('active') && !audio.paused) {
            playhead = audio.currentTime;
            rememberResumePosition();
        }
        void saveResumePosition(true);
    });
    window.addEventListener('pagehide', () => void saveResumePosition(true));
    let checkingMedia = false;
    setInterval(async () => {
        if (!panel.classList.contains('active') || !project || !project.assets.length || checkingMedia) return;
        const root = location();
        checkingMedia = true;
        try {
            const result = await request(`${root}/availability`);
            if (location() !== root) return;
            let missing = 0;
            let changed = false;
            const assets = project.assets.map(asset => {
                const available = result[asset.id];
                if (typeof available !== 'boolean' || available === asset.available) return asset;
                changed = true;
                if (!available) missing += 1;
                return {...asset, available};
            });
            if (changed) {
                project.assets = assets;
                studioTimeline()?.setProject(project);
                refreshStudioExplore();
                renderAssets();
                renderVideo();
            }
            if (missing) tell(missing === 1 ? 'A source went offline. Use Relink in Media.' :
                `${missing} sources went offline. Use Relink in Media.`);
        } catch {
            // A transient status request must not overwrite an active job message.
        } finally {
            checkingMedia = false;
        }
    }, 3500);
    let initialized = false;
    let initializing;
    async function loadStudio(preferredProject) {
        if (initializing) await initializing;
        if (initialized) {
            if (preferredProject && preferredProject !== project?.id) await showProject(preferredProject);
            else if (project) refresh();
            return;
        }
        studio.dataset.loading = 'true';
        tell('Loading projects…');
        initializing = initialize(preferredProject).then(() => {
            initialized = true;
            if (!project) tell('Ready.');
        }).finally(() => {
            initializing = null;
            delete studio.dataset.loading;
        });
        await initializing;
    }
    window.aemStudioProjects = {
        open: loadStudio,
        async resume(projectId, {time, revision} = {}) {
            if (initialized) await showProject(projectId);
            else await loadStudio(projectId);
            if (project?.id !== projectId) throw new Error('The active project changed. Open the intended project again.');
            if (Number.isFinite(time) && (revision === undefined || revision === project.revision)) seek(time, false);
            rememberResumePosition(true);
            await saveResumePosition();
        },
        async listForDialogue() {
            return (await request(path)).projects;
        },
        async addDialogue(projectId, name, payload) {
            await loadStudio();
            if (captions.hasDraft()) throw new Error('Save or discard the current subtitle edit first.');
            const target = projectId || (await request(path, {name:name.trim()})).id;
            if (project?.id !== target) await showProject(target);
            if (project?.id !== target) throw new Error('Open the target project and try again.');
            const previous = new Set(project.clips.map(clip => clip.id));
            const updated = await changeSavedProject(`${location()}/dialogue`, payload,
                revised => revised.clips.find(clip => !previous.has(clip.id))?.id);
            if (project.id !== updated.id) return updated.id;
            window.aemStudioLayout.openPanel('inspector', true);
            if (selectedClip()) seek(selectedClip().start);
            return updated.id;
        },
        async openSample() {
            await loadStudio();
            await startWithFile();
        },
    };
    let studioActive;
    function activateStudio() {
        const active = panel.classList.contains('active');
        if (active === studioActive) return;
        studioActive = active;
        if (active) perform(async () => {
            await loadStudio();
            if (!panel.classList.contains('active')) return;
            rememberResumePosition(true);
        });
        else {
            studioDeparture += 1;
            if (recorder && recorder.state !== 'inactive') recorder.stop();
            pause();
            void saveResumePosition();
            dialogue.pause();
            effects.pause();
            dubbing.pause();
            comparison.pause();
        }
    }
    new MutationObserver(activateStudio).observe(panel, {attributes:true, attributeFilter:['class']});
    activateStudio();
})();
