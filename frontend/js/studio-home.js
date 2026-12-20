(() => {
    const byId = id => document.getElementById(id);
    const home = byId('upload-panel');
    const welcome = byId('studio-welcome');
    const inspector = byId('credentials-inspector');
    const list = byId('studio-recent-projects');
    const projectMarkers = byId('studio-home-project-markers');
    const tracks = byId('studio-home-tracks');
    const ruler = byId('studio-home-ruler');
    const status = byId('studio-home-status');
    const retry = byId('studio-recent-retry');
    const resume = byId('studio-home-resume');
    const privacy = byId('studio-home-privacy');
    const privacyStatus = byId('studio-home-privacy-status');
    const upload = byId('upload-zone');
    const verifier = byId('home-verify-content');
    const launch = byId('studio-home-launch');
    const taskButtons = [...welcome.querySelectorAll('[data-home-task]')];
    const transcribe = document.querySelector('#desktop-tool-tray [data-panel="stt-panel"]');
    const dates = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium'});
    const preferences = '/api/settings/home-preferences';
    const projectPath = '/api/studio/projects';
    const tasks = {
        clean: ['Audio restoration', 'Clean up a recording', 'Reduce noise and listen to a preview before creating a new revision.', 'Open audio', () => window.aemWorkspace.openClean()],
        edit: ['Project Studio', 'Start a Studio session', 'Arrange and mix clips in a multitrack timeline.', 'Open Studio', () => navigate('project-studio-panel', 'project-studio-title')],
        verify: ['Evidence review', 'Verify a recording', 'Inspect file integrity, embedded signatures and local signer trust.', 'Verify a file', () => window.aemWorkspace.openVerifier(launch)],
        transcribe: ['Speech to text', 'Transcribe a recording', 'Create an editable transcript on this Mac.', 'Open Transcribe', () => transcribe.click()],
    };
    let projects = [];
    let listState = 'loading';
    let selectedId;
    let projectRequest = 0;
    let previewRequest;
    let preview;
    let previewState = 'idle';
    let marker;
    let hiddenPreviews = true;
    let opening = false;
    let activeTask = 'clean';
    let mode;

    function visibleHome() {
        return home.classList.contains('active') && !welcome.hidden && !inspector.open;
    }

    function navigate(panel, heading) {
        switchPanel(panel, document.querySelector(`[data-panel="${panel}"]`));
        if (heading) byId(heading).focus({preventScroll: true});
    }

    function showStatus(message = '', retryable = false) {
        status.textContent = message;
        status.hidden = !message;
        retry.hidden = !retryable;
    }

    function setPrivacyStatus(message = '') {
        privacyStatus.textContent = message;
        privacyStatus.hidden = !message;
    }

    function text(tag, value) {
        const node = document.createElement(tag);
        node.textContent = value;
        return node;
    }

    function actionLabel(button, value) {
        const arrow = text('span', '→');
        arrow.setAttribute('aria-hidden', 'true');
        button.replaceChildren(document.createTextNode(`${value} `), arrow);
    }

    function updateTask() {
        activeTask = taskButtons.find(button => button.dataset.homeTask === activeTask)?.disabled ? 'edit' : activeTask;
        for (const button of taskButtons) {
            button.setAttribute('aria-pressed', String(button.dataset.homeTask === activeTask));
        }
        welcome.querySelector('.studio-home-launch-feature').dataset.task = activeTask;
        const [nextKind, nextTitle, nextDescription, nextLabel] = tasks[activeTask];
        byId('studio-home-task-kind').textContent = nextKind;
        byId('studio-home-task-title').textContent = nextTitle;
        byId('studio-home-task-description').textContent = nextDescription;
        actionLabel(launch, nextLabel);
    }

    function syncTaskAvailability() {
        const disabled = {clean: upload.disabled, verify: verifier.disabled, transcribe: transcribe.hidden || transcribe.disabled};
        for (const button of taskButtons) button.disabled = Boolean(disabled[button.dataset.homeTask]);
        updateTask();
    }

    function clock(seconds) {
        const centiseconds = Math.round(Math.max(0, seconds) * 100);
        const minutes = Math.floor(centiseconds / 6000);
        const remaining = centiseconds % 6000;
        return `${String(minutes).padStart(2, '0')}:${(remaining / 100).toFixed(2).padStart(5, '0')}`;
    }

    function clearPreview() {
        previewRequest?.abort();
        previewRequest = undefined;
        preview = undefined;
        previewState = 'idle';
        marker = undefined;
        tracks.replaceChildren();
        ruler.replaceChildren();
        projectMarkers.replaceChildren();
        byId('studio-home-revision').textContent = '';
        byId('studio-home-cursor').textContent = '';
        byId('studio-home-project-note').textContent = '';
        tracks.style.removeProperty('--home-cursor-position');
    }

    function drawSelection() {
        const time = marker?.time ?? preview.time;
        byId('studio-home-cursor').textContent = clock(time);
        tracks.style.setProperty('--home-cursor-position', `${Math.min(100, 100 * time / Math.max(1, preview.duration))}%`);
        for (const button of projectMarkers.querySelectorAll('button')) {
            button.setAttribute('aria-pressed', String(button.dataset.markerId === marker?.id));
        }
        byId('studio-home-project-note').textContent = marker
            ? [marker.label, marker.note].filter(Boolean).join(' · ')
            : 'Select a marker to review its position before opening Studio.';
        byId('studio-home-project-note').hidden = !preview.markers.length;
        actionLabel(resume, marker ? 'Open at marker' : 'Resume project');
    }

    function waveform(peaks) {
        const namespace = 'http://www.w3.org/2000/svg';
        const image = document.createElementNS(namespace, 'svg');
        const bars = document.createElementNS(namespace, 'path');
        image.classList.add('studio-home-clip-wave');
        image.setAttribute('viewBox', '0 0 640 40');
        image.setAttribute('preserveAspectRatio', 'none');
        image.setAttribute('aria-hidden', 'true');
        const step = 640 / peaks.length;
        bars.setAttribute('d', peaks.map((value, index) => {
            const amplitude = Math.max(.4, Math.min(1, Math.abs(value)) * 18);
            return `M${(index + .5) * step},${20 - amplitude}v${2 * amplitude}`;
        }).join(' '));
        bars.setAttribute('stroke-width', String(Math.max(1, step * .48)));
        image.append(bars);
        return image;
    }

    function drawTimeline() {
        byId('studio-home-revision').textContent = `Revision ${preview.revision}`;
        const duration = Math.max(1, preview.duration);
        const tickTimes = [0, duration / 4, duration / 2, duration * 3 / 4, duration];
        ruler.replaceChildren(text('span', 'Time'), ...tickTimes.map(time => text('span', clock(time))));
        const trackRows = preview.tracks.slice(0, 5).map(track => {
            const row = document.createElement('div');
            row.className = 'studio-home-track';
            const name = text('span', track.name);
            name.title = track.name;
            const lane = document.createElement('div');
            lane.className = 'studio-home-lane';
            for (const clip of track.clips.slice(0, 80)) {
                const item = document.createElement('span');
                const peaks = Array.isArray(clip.peaks) ? clip.peaks.slice(0, 64).filter(Number.isFinite) : [];
                if (peaks.length) item.append(waveform(peaks));
                item.append(text('span', clip.title));
                item.className = 'studio-home-clip';
                item.style.insetInlineStart = `${100 * clip.start / duration}%`;
                item.style.inlineSize = `${100 * (clip.end - clip.start) / duration}%`;
                item.title = clip.title;
                lane.append(item);
            }
            row.append(name, lane);
            return row;
        });
        tracks.replaceChildren(...trackRows);
        if (!preview.tracks.some(track => track.clips.length)) {
            tracks.append(text('p', 'This project has no clips in its timeline.'));
        }
        projectMarkers.replaceChildren(...preview.markers.slice(0, 8).map(point => {
            const button = text('button', `${clock(point.time)} · ${point.label}`);
            button.type = 'button';
            button.className = 'studio-home-secondary';
            button.dataset.markerId = point.id;
            button.addEventListener('click', () => {
                marker = marker?.id === point.id ? undefined : point;
                drawSelection();
            });
            return button;
        }));
        drawSelection();
    }

    function drawProjects() {
        list.replaceChildren(...projects.slice(0, 6).map(project => {
            const item = document.createElement('li');
            const button = document.createElement('button');
            button.type = 'button';
            button.dataset.projectId = project.id;
            button.setAttribute('aria-pressed', String(project.id === selectedId));
            const name = text('strong', project.name);
            name.title = project.name;
            const updated = new Date(project.updated);
            const detail = Number.isFinite(updated.getTime()) ? dates.format(updated) : `Revision ${project.revision}`;
            button.append(name, text('span', detail));
            button.addEventListener('click', () => {
                if (project.id === selectedId) return;
                selectedId = project.id;
                clearPreview();
                for (const item of list.querySelectorAll('button')) {
                    item.setAttribute('aria-pressed', String(item.dataset.projectId === selectedId));
                }
                showProjectHeading();
                void loadPreview();
            });
            item.append(button);
            return item;
        }));
    }

    function showProjectHeading() {
        const project = projects.find(item => item.id === selectedId);
        byId('studio-welcome-title').textContent = hiddenPreviews ? 'Resume Studio' : project.name;
        byId('studio-home-description').textContent = hiddenPreviews
            ? 'Continue your last local project.'
            : 'Pick up where you left off or select another recent project.';
    }

    function render() {
        const profile = document.documentElement.dataset.usageProfile;
        const profileReady = document.documentElement.dataset.usageProfileReady === 'true';
        mode = !profileReady ? 'loading'
            : profile === 'verification' ? 'evidence'
            : listState === 'loading' ? 'loading'
            : listState === 'error' ? 'error'
            : projects.length ? 'resume' : 'launcher';
        welcome.dataset.homeMode = mode;
        welcome.dataset.previewsHidden = String(hiddenPreviews);
        resume.hidden = mode !== 'resume';
        resume.disabled = opening;
        byId('studio-home-resume-view').hidden = mode !== 'resume';
        byId('studio-home-launcher').hidden = mode !== 'launcher';
        byId('studio-home-evidence-desk').hidden = mode !== 'evidence';
        byId('studio-home-evidence').hidden = mode !== 'launcher' && mode !== 'evidence';
        byId('studio-home-help').hidden = mode !== 'launcher';
        byId('studio-home-private').hidden = mode !== 'resume' || !hiddenPreviews;
        byId('studio-home-timeline').hidden = mode !== 'resume' || hiddenPreviews || previewState !== 'ready';
        byId('studio-recent').hidden = mode !== 'resume' || hiddenPreviews || projects.length < 2;
        if (hiddenPreviews || mode !== 'resume') {
            list.replaceChildren();
            clearPreview();
        }
        if (mode === 'resume') {
            byId('studio-home-kicker').textContent = 'Resume Studio';
            showProjectHeading();
            actionLabel(resume, marker ? 'Open at marker' : 'Resume project');
            if (!hiddenPreviews) drawProjects();
        } else {
            const [kicker, title, description] = {
                launcher: ['Home', 'Workflow Launcher', 'Choose what to do with your first recording.'],
                evidence: ['Verification / Custody', 'Evidence Desk', 'Check the file, the embedded signature and locally established trust.'],
                loading: ['Home', 'Opening workspace…', 'Loading local projects and preferences.'],
                error: ['Home', 'Projects unavailable', 'Try again to retrieve your local projects, or import a recording.'],
            }[mode];
            byId('studio-home-kicker').textContent = kicker;
            byId('studio-welcome-title').textContent = title;
            byId('studio-home-description').textContent = description;
        }
        if (mode === 'error') showStatus('Could not load projects.', true);
        else if (!opening) showStatus();
        if (mode === 'resume' && !hiddenPreviews) void loadPreview();
    }

    async function loadPreview() {
        if (hiddenPreviews || mode !== 'resume' || !visibleHome() || !selectedId || previewState !== 'idle') return;
        const controller = new AbortController();
        const projectId = selectedId;
        previewRequest = controller;
        previewState = 'loading';
        byId('studio-home-timeline').hidden = true;
        showStatus('Loading timeline preview…');
        try {
            const response = await fetch(`${projectPath}/${encodeURIComponent(projectId)}/resume-preview`, {
                cache: 'no-store', signal: controller.signal,
            });
            if (!response.ok) throw new Error('Timeline preview could not be loaded.');
            const result = await response.json();
            if (controller.signal.aborted || hiddenPreviews || mode !== 'resume') return;
            preview = result;
            previewState = 'ready';
            drawTimeline();
            byId('studio-home-timeline').hidden = false;
            showStatus();
        } catch {
            if (controller.signal.aborted) return;
            previewState = 'error';
            showStatus('Timeline preview could not be loaded. You can still resume the project.', true);
        }
    }

    async function refresh() {
        const request = ++projectRequest;
        try {
            const response = await fetch(projectPath, {cache: 'no-store'});
            if (!response.ok) throw new Error('Could not load projects.');
            const result = await response.json();
            if (!Array.isArray(result.projects)) throw new Error('Could not load projects.');
            if (request !== projectRequest) return;
            projects = result.projects;
            selectedId = projects.some(project => project.id === result.resume_project_id)
                ? result.resume_project_id : projects[0]?.id;
            listState = 'ready';
            clearPreview();
        } catch {
            if (request !== projectRequest) return;
            listState = 'error';
        }
        render();
    }

    async function runStudio(action, trigger) {
        if (opening) return;
        opening = true;
        resume.disabled = true;
        showStatus('Opening Studio…');
        try {
            await action();
            if (home.classList.contains('active')) navigate('project-studio-panel', 'project-studio-title');
            showStatus();
        } catch (error) {
            showStatus(error.message || 'The project could not be opened.');
            trigger.focus({preventScroll: true});
        } finally {
            opening = false;
            resume.disabled = false;
        }
    }

    async function loadPrivacy() {
        try {
            const response = await fetch(preferences, {cache: 'no-store'});
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (typeof data.hide_previews !== 'boolean') throw new Error();
            hiddenPreviews = data.hide_previews;
        } catch {
            setPrivacyStatus('The preview preference could not be loaded. Project previews are hidden.');
        } finally {
            privacy.checked = hiddenPreviews;
            privacy.disabled = false;
            render();
        }
    }

    privacy.addEventListener('change', async () => {
        const next = privacy.checked;
        privacy.disabled = true;
        setPrivacyStatus();
        if (next) {
            hiddenPreviews = true;
            render();
        }
        try {
            const response = await fetch(preferences, {
                method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({hide_previews: next}),
            });
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (data.hide_previews !== next) throw new Error();
            hiddenPreviews = next;
        } catch {
            hiddenPreviews = true;
            setPrivacyStatus('Previews are hidden in this window. The preference could not be saved.');
        } finally {
            privacy.checked = hiddenPreviews;
            privacy.disabled = false;
            render();
            if (visibleHome()) privacy.focus({preventScroll: true});
        }
    });

    resume.addEventListener('click', () => {
        if (!selectedId) return;
        const options = marker && !hiddenPreviews ? {time: marker.time, revision: preview.revision} : {};
        void runStudio(() => window.aemStudioProjects.resume(selectedId, options), resume);
    });

    const sample = byId('open-workspace-sample');
    sample.addEventListener('click', () => void runStudio(() => window.aemStudioProjects.openSample(), sample));
    launch.addEventListener('click', () => tasks[activeTask][4]());
    byId('studio-home-review').addEventListener('click', () => navigate('review-desk-panel'));
    retry.addEventListener('click', () => void refresh());
    for (const button of taskButtons) {
        button.addEventListener('click', () => {
            activeTask = button.dataset.homeTask;
            updateTask();
        });
        button.addEventListener('keydown', event => {
            const direction = {ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1}[event.key];
            if (!direction) return;
            event.preventDefault();
            const enabled = taskButtons.filter(item => !item.disabled);
            const current = enabled.indexOf(button);
            const next = enabled[(current + direction + enabled.length) % enabled.length];
            next.click();
            next.focus();
        });
    }
    const observer = new MutationObserver(syncTaskAvailability);
    for (const element of [upload, verifier, transcribe]) {
        observer.observe(element, {attributes: true, attributeFilter: ['hidden', 'disabled']});
    }
    syncTaskAvailability();

    document.addEventListener('aem:usage-profile', ({detail}) => {
        if (detail.profile === 'creator') activeTask = 'clean';
        if (detail.profile === 'studio') activeTask = 'edit';
        syncTaskAvailability();
        render();
    });
    document.addEventListener('aem:panel', ({detail}) => {
        if (detail.panel === home.id && !welcome.hidden) void refresh();
        else if (previewRequest) clearPreview();
    });
    document.addEventListener('aem:studio-resume-saved', () => {
        if (visibleHome()) void refresh();
    });
    document.addEventListener('aem:file-verification', ({detail}) => {
        byId('studio-home-integrity').textContent = detail.integrity;
        byId('studio-home-signature').textContent = detail.signature;
        byId('studio-home-trust').textContent = detail.trust;
    });
    inspector.addEventListener('toggle', () => {
        if (visibleHome()) void loadPreview();
    });
    byId('close-studio-source').addEventListener('click', () => {
        if (!welcome.hidden) void refresh();
    });
    void refresh();
    void loadPrivacy();
})();
