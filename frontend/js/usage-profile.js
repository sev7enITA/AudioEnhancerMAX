(() => {
    const endpoint = '/api/settings/usage-profile';
    const profiles = {
        all: {note: 'All activities have equal emphasis.', tools: []},
        creator: {
            note: 'Highlights cleanup, presets, and transcription.',
            tools: ['presets-panel', 'smart-panel', 'stt-panel'],
        },
        studio: {
            note: 'Highlights Studio, the Precision Editor, and Review Desk.',
            tools: ['project-studio-panel', 'speech-editor-panel', 'review-desk-panel'],
        },
        verification: {
            note: 'Highlights file verification and Review Desk.',
            tools: ['review-desk-panel'],
        },
    };
    const selectors = document.querySelectorAll('[data-usage-profile-select]');
    const actions = document.querySelectorAll('[data-usage-action]');
    const tools = document.querySelectorAll('#workspace-dock [data-panel]');
    const note = document.getElementById('usage-profile-note');
    const status = document.getElementById('usage-profile-status');
    const storageKey = 'aemax_usage_profile';
    const knownProfile = profile => Object.hasOwn(profiles, profile);
    let generation = 0;
    let writes = Promise.resolve();

    function cachedProfile() {
        try {
            const cached = localStorage.getItem(storageKey);
            if (knownProfile(cached)) return cached;
            return localStorage.getItem('aemax_intent_profile') === 'podcast' ? 'creator' : 'all';
        } catch {
            return 'all';
        }
    }

    function cache(profile) {
        try {
            localStorage.setItem(storageKey, profile);
            return true;
        } catch {
            return false;
        }
    }

    function show(profile) {
        for (const select of selectors) select.value = profile;
        for (const action of actions) {
            const recommended = action.dataset.usageAction === profile;
            action.toggleAttribute('data-usage-recommended', recommended);
            if (recommended) action.setAttribute('aria-describedby', 'usage-profile-recommended');
            else action.removeAttribute('aria-describedby');
        }
        for (const tool of tools) {
            tool.toggleAttribute('data-usage-recommended', profiles[profile].tools.includes(tool.dataset.panel));
        }
        note.textContent = profiles[profile].note;
        document.documentElement.dataset.usageProfile = profile;
        document.dispatchEvent(new CustomEvent('aem:usage-profile', {detail: {profile}}));
    }

    function save(profile) {
        const current = ++generation;
        const cached = cache(profile);
        status.hidden = true;
        writes = writes.then(async () => {
            if (current !== generation) return;
            try {
                const response = await fetch(endpoint, {
                    method: 'PUT', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({profile}),
                });
                if (!response.ok) throw new Error('Could not save profile');
            } catch {
                if (current !== generation) return;
                status.textContent = cached ? 'This preference is saved for this browser address.' :
                    'This preference is active for this session.';
                status.hidden = false;
            }
        });
    }

    for (const select of selectors) {
        select.addEventListener('change', () => {
            if (!knownProfile(select.value)) return;
            document.documentElement.dataset.usageProfileReady = 'true';
            show(select.value);
            save(select.value);
        });
    }

    async function restore() {
        const fallback = cachedProfile();
        document.documentElement.dataset.usageProfile = fallback;
        let resolved = fallback;
        let migrate = false;
        try {
            const response = await fetch(endpoint, {cache: 'no-store'});
            if (!response.ok) return;
            const saved = await response.json();
            if (generation) return;
            if (saved && knownProfile(saved.profile)) {
                resolved = saved.profile;
                cache(saved.profile);
            } else if (saved === null && fallback !== 'all') {
                migrate = true;
            }
        } catch {
            // The profile remains usable with browser storage or for this session.
        } finally {
            if (!generation) {
                document.documentElement.dataset.usageProfileReady = 'true';
                show(resolved);
                if (migrate) save(resolved);
            }
        }
    }

    void restore();
})();
