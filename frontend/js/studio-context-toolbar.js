(() => {
    const panel = document.getElementById('project-studio-panel');
    const studio = document.getElementById('project-studio');
    const activeProject = document.getElementById('studio-active-project');
    const phases = new Set(['record', 'edit', 'mix', 'export']);
    const ids = {
        'new-project': 'studio-project-new',
        'reset-view': 'studio-reset-view',
        'audio-devices': 'studio-audio-devices',
        'reset-timeline': 'studio-reset-timeline',
        import: 'studio-import',
        'add-track': 'studio-add-track',
        'add-marker': 'studio-add-marker',
        split: 'studio-split',
        undo: 'studio-timeline-undo',
        redo: 'studio-timeline-redo',
        play: 'studio-play',
        pause: 'studio-play',
        stop: 'studio-stop',
        'record-start': 'studio-record-start',
        'record-stop': 'studio-record-stop',
        'stream-preview': 'studio-mix-stream',
        export: 'studio-export',
    };
    const phaseOfStudio = () => phases.has(studio.dataset.phase) ? studio.dataset.phase : 'edit';
    const active = () => panel.classList.contains('active');

    function control(action) {
        if (action === 'panels') return document.querySelector('#studio-view-menu > summary');
        return Object.hasOwn(ids, action) ? document.getElementById(ids[action]) : null;
    }

    function enabled(action) {
        const element = control(action);
        return Boolean(element && !element.hidden && !element.matches(':disabled') && !element.closest('[inert]'));
    }

    function actionsForPhase(phase) {
        switch (phase) {
            case 'record':
                return ['import', studio.dataset.recording === 'true' ? 'record-stop' : 'record-start', 'add-track'];
            case 'mix':
                return [studio.dataset.playing === 'true' ? 'pause' : 'play', 'stop', 'stream-preview'];
            case 'export':
                return ['export', 'panels'];
            default:
                return [enabled('split') ? 'split' : 'add-track', 'add-marker', 'undo'];
        }
    }

    let submitted = '';
    let queued = false;
    function sync() {
        queued = false;
        const handler = window.webkit?.messageHandlers?.studioToolbar;
        if (!handler) return;
        const phase = phaseOfStudio();
        const isActive = active();
        const actions = isActive ? actionsForPhase(phase).map(id => ({id, enabled: enabled(id)})) : [];
        const message = {active: isActive, phase, actions, canResetTimeline: isActive && enabled('reset-timeline')};
        const encoded = JSON.stringify(message);
        if (submitted === encoded) return;
        try {
            handler.postMessage(message);
            submitted = encoded;
        } catch {
            // The browser controls remain available if the native bridge closes.
        }
    }

    function schedule() {
        if (queued) return;
        queued = true;
        requestAnimationFrame(sync);
    }

    function run(action) {
        if (!enabled(action) || document.querySelector('#preflight-overlay.visible, dialog[open]')) return;
        if (action === 'new-project' && !active()) {
            switchPanel('project-studio-panel');
        }
        if (!active()) return;
        control(action).click();
    }

    window.aemStudioToolbar = {
        run,
        setPhase(phase) {
            if (active() && phases.has(phase)) window.aemStudioLayout.setPhase(phase);
        },
        sync: schedule,
    };

    if (window.webkit?.messageHandlers?.studioToolbar) {
        const observer = new MutationObserver(schedule);
        observer.observe(panel, {attributes: true, attributeFilter: ['class']});
        observer.observe(studio, {attributes: true, attributeFilter: ['data-phase', 'data-playing', 'data-recording']});
        observer.observe(activeProject, {attributes: true, attributeFilter: ['disabled', 'inert']});
        for (const element of new Set(Object.keys(ids).map(control).filter(Boolean))) {
            observer.observe(element, {attributes: true, attributeFilter: ['disabled', 'hidden', 'inert']});
        }
        document.addEventListener('aem:panel', schedule);
        schedule();
    }
})();
