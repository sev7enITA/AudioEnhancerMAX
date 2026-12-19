(() => {
    const home = document.getElementById('upload-panel');
    const list = document.getElementById('studio-recent-projects');
    const status = document.getElementById('studio-home-status');
    const sample = document.getElementById('open-workspace-sample');
    const retry = document.getElementById('studio-recent-retry');
    const transcribe = document.querySelector('#desktop-tool-tray [data-panel="stt-panel"]');
    const transcribeButton = document.getElementById('studio-home-transcribe');
    const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium'});
    const welcome = document.getElementById('studio-welcome');
    const inspector = document.getElementById('credentials-inspector');
    const preview = document.getElementById('studio-home-preview');
    const signal = home.querySelector('.studio-home-signal');
    const previewPlay = document.getElementById('studio-home-play');
    const previewLabel = document.getElementById('studio-home-play-label');
    const previewPosition = document.getElementById('studio-home-position');
    const previewTime = document.getElementById('studio-home-time');
    const previewStatus = document.getElementById('studio-home-preview-status');
    const sampleDuration = Number(previewPosition.max);
    let requestId = 0;
    let opening = false;

    function previewUnavailable() {
        previewStatus.textContent = 'The sample could not be played.';
        previewStatus.hidden = false;
    }

    function syncPreview() {
        const duration = Number.isFinite(preview.duration) && preview.duration > 0
            ? preview.duration : sampleDuration;
        const elapsed = Math.floor(preview.currentTime);
        const total = Math.floor(duration);
        const clock = seconds => `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
        previewPosition.max = duration;
        previewPosition.value = preview.currentTime;
        previewPosition.disabled = preview.readyState < 1;
        previewTime.textContent = `${clock(elapsed)} / ${clock(total)}`;
        signal.style.setProperty('--sample-position', `${100 * preview.currentTime / duration}%`);
        const playing = !preview.paused && !preview.ended;
        const label = playing ? 'Pause sample' : 'Play sample';
        previewLabel.textContent = label;
        previewPlay.setAttribute('aria-label', label);
        previewPlay.toggleAttribute('data-playing', playing);
    }

    previewPlay.addEventListener('click', async () => {
        if (!preview.paused) {
            preview.pause();
            return;
        }
        try {
            previewStatus.hidden = true;
            if (preview.ended) preview.currentTime = 0;
            await preview.play();
            signal.setAttribute('data-started', '');
        } catch (error) {
            if (error.name !== 'AbortError') previewUnavailable();
        }
    });
    previewPosition.addEventListener('input', () => { preview.currentTime = Number(previewPosition.value); });
    ['loadedmetadata', 'timeupdate', 'play', 'pause', 'ended'].forEach(event =>
        preview.addEventListener(event, syncPreview));
    preview.addEventListener('error', previewUnavailable);

    function pauseHiddenPreview() {
        if (!home.classList.contains('active') || welcome.hidden || inspector.open) preview.pause();
    }

    const visibility = new MutationObserver(pauseHiddenPreview);
    visibility.observe(welcome, {attributes: true, attributeFilter: ['hidden']});
    inspector.addEventListener('toggle', pauseHiddenPreview);

    function showStatus(message) {
        status.textContent = message;
        status.hidden = !message;
    }

    async function openInStudio(action, message, trigger) {
        if (opening) return;
        opening = true;
        showStatus(message);
        try {
            await action();
            if (home.classList.contains('active')) {
                switchPanel('project-studio-panel');
                document.getElementById('project-studio-title').focus();
            }
            showStatus('');
        } catch (error) {
            showStatus(error.message || 'The project could not be opened.');
            if (home.classList.contains('active')) trigger.focus({preventScroll: true});
        } finally {
            opening = false;
        }
    }

    function projectRow(project) {
        const item = document.createElement('li');
        const button = document.createElement('button');
        button.type = 'button';
        const name = document.createElement('strong');
        name.textContent = project.name;
        name.title = project.name;
        const detail = document.createElement('span');
        const updated = new Date(project.updated);
        detail.textContent = Number.isFinite(updated.getTime())
            ? dateFormat.format(updated) : `Revision ${project.revision}`;
        button.append(name, detail);
        button.addEventListener('click', () =>
            openInStudio(() => window.aemStudioProjects.open(project.id), 'Opening project…', button));
        item.append(button);
        return item;
    }

    async function refresh() {
        if (opening) return;
        const request = ++requestId;
        sample.hidden = true;
        retry.hidden = true;
        showStatus('Loading projects…');
        try {
            const response = await fetch('/api/studio/projects', {cache: 'no-store'});
            if (!response.ok) throw new Error('Projects could not be loaded.');
            const {projects} = await response.json();
            if (!Array.isArray(projects)) throw new Error('Projects could not be loaded.');
            if (request !== requestId || opening) return;
            list.replaceChildren(...projects.slice(0, 6).map(projectRow));
            sample.hidden = projects.length > 0;
            showStatus(projects.length ? '' : 'No projects yet.');
        } catch {
            if (request !== requestId || opening) return;
            list.replaceChildren();
            showStatus('Projects could not be loaded.');
            retry.hidden = false;
        }
    }

    sample.addEventListener('click', () =>
        openInStudio(() => window.aemStudioProjects.openSample(), 'Opening the sample project…', sample));
    retry.addEventListener('click', refresh);
    document.getElementById('studio-home-clean').addEventListener('click', () => {
        window.aemWorkspace.openClean();
    });
    document.getElementById('studio-home-edit').addEventListener('click', () => {
        switchPanel('project-studio-panel');
        document.getElementById('project-studio-title').focus({preventScroll: true});
    });
    transcribeButton.addEventListener('click', () => {
        transcribe.click();
        document.getElementById('stt-title').tabIndex = -1;
        document.getElementById('stt-title').focus({preventScroll:true});
    });
    function syncTranscribeAvailability() {
        transcribeButton.hidden = transcribe.hidden || transcribe.disabled;
    }
    new MutationObserver(syncTranscribeAvailability).observe(transcribe, {
        attributes:true, attributeFilter:['hidden', 'disabled'],
    });
    syncTranscribeAvailability();
    document.addEventListener('aem:panel', ({detail}) => {
        pauseHiddenPreview();
        if (detail.panel === home.id && !welcome.hidden) void refresh();
    });
    document.getElementById('close-studio-source').addEventListener('click', () => {
        if (!document.getElementById('studio-welcome').hidden) void refresh();
    });
    void refresh();
})();
