(() => {
    const tool = document.getElementById('dialogue-tool');
    if (!tool) return;

    const form = document.getElementById('dialogue-form');
    const controls = document.getElementById('dialogue-controls');
    const turns = document.getElementById('dialogue-turns');
    const template = document.getElementById('dialogue-turn-template');
    const voiceList = document.getElementById('tts-voice');
    const glossary = document.getElementById('dialogue-pronunciation');
    const add = document.getElementById('dialogue-add');
    const restart = document.getElementById('dialogue-restart');
    const status = document.getElementById('dialogue-status');
    const preview = document.getElementById('dialogue-preview');
    const result = document.getElementById('dialogue-result');
    const maxTurns = 24;
    let previousRender = null;

    function refreshVoiceOptions(select, selected) {
        const placeholder = new Option('Choose a local voice', '', false, false);
        placeholder.disabled = true;
        const groups = [...voiceList.querySelectorAll('optgroup')].map(group => {
            const clone = group.cloneNode(false);
            clone.removeAttribute('id');
            clone.hidden = false;
            [...group.children].filter(option => option.value && !option.disabled)
                .forEach(option => clone.append(option.cloneNode(true)));
            return clone;
        }).filter(group => group.children.length);
        select.replaceChildren(placeholder, ...groups);
        select.value = [...select.options].some(option => option.value === selected) ? selected : '';
    }

    function updateTurns() {
        const rows = [...turns.children];
        rows.forEach((row, index) => {
            row.querySelector('legend').textContent = `Turn ${index + 1}`;
            row.querySelector('[data-turn-action="remove"]').disabled = rows.length === 1;
            row.querySelector('[data-turn-action="regenerate"]').hidden = !previousRender;
        });
        add.disabled = rows.length >= maxTurns;
        restart.hidden = !previousRender;
    }

    function markChanged() {
        preview.querySelector('audio').pause();
        preview.hidden = true;
        status.textContent = previousRender ? 'The mix below is from the previous script.' : '';
    }

    function addTurn(focus = true) {
        const row = template.content.firstElementChild.cloneNode(true);
        const select = row.querySelector('select');
        refreshVoiceOptions(select, voiceList.value);
        turns.append(row);
        updateTurns();
        if (focus) {
            markChanged();
            select.focus();
        }
    }

    function turnPayload(row) {
        const option = row.querySelector('select').selectedOptions[0];
        return {
            text: row.querySelector('textarea').value.trim(),
            voice_id: option.value,
            language: option.dataset.language || 'en',
            voice_profile_id: option.dataset.profileId || null,
        };
    }

    async function render({previewIndex, regenerateIndex, fromScratch = false} = {}) {
        if (controls.disabled) return;
        const allRows = [...turns.children];
        const rows = previewIndex === undefined ? allRows : [allRows[previewIndex]];
        const invalid = rows.flatMap(row => [...row.querySelectorAll('select, textarea')])
            .find(field => !field.checkValidity());
        if (invalid) {
            invalid.reportValidity();
            return;
        }

        const payload = {
            turns: rows.map(turnPayload),
            pronunciation: glossary.value,
        };
        if (previewIndex === undefined && previousRender && !fromScratch) {
            payload.previous_render_id = previousRender;
            if (regenerateIndex !== undefined) payload.regenerate_turn = regenerateIndex;
        }

        const focused = document.activeElement;
        controls.disabled = true;
        form.setAttribute('aria-busy', 'true');
        status.textContent = previewIndex === undefined ? 'Rendering dialogue on this Mac…' : 'Rendering turn on this Mac…';
        try {
            const response = await fetch('/api/tts/dialogue', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(payload),
            });
            const data = await response.json();
            if (!response.ok) {
                throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the dialogue script and voice selections.');
            }

            const playback = previewIndex === undefined ? result : preview;
            playback.querySelector('audio').src = data.audio_url;
            playback.hidden = false;
            if (previewIndex !== undefined) {
                document.getElementById('dialogue-preview-label').textContent = `Turn ${previewIndex + 1} preview`;
                status.textContent = 'Turn preview ready.';
                return;
            }

            previousRender = data.render_id;
            document.getElementById('dialogue-wav').href = data.audio_url;
            document.getElementById('dialogue-evidence').href = data.report_url;
            status.textContent = data.reused_turns
                ? `Mix ready. Kept the audio for ${data.reused_turns} of ${rows.length} turns.`
                : `Mix ready. Rendered ${rows.length === 1 ? '1 turn' : `${rows.length} turns`}.`;
            updateTurns();
        } catch (error) {
            status.textContent = error.message || 'Dialogue rendering failed.';
        } finally {
            controls.disabled = false;
            form.setAttribute('aria-busy', 'false');
            if (document.activeElement === document.body && focused instanceof HTMLElement) focused.focus();
        }
    }

    turns.addEventListener('click', event => {
        const button = event.target.closest('[data-turn-action]');
        if (!button) return;
        const row = button.closest('.dialogue-turn');
        const index = [...turns.children].indexOf(row);
        if (button.dataset.turnAction === 'preview') {
            void render({previewIndex: index});
        } else if (button.dataset.turnAction === 'regenerate') {
            void render({regenerateIndex: index});
        } else if (turns.children.length > 1) {
            const following = row.nextElementSibling || row.previousElementSibling;
            row.remove();
            updateTurns();
            markChanged();
            following.querySelector('select').focus();
        }
    });
    form.addEventListener('input', markChanged);
    form.addEventListener('submit', event => {
        event.preventDefault();
        void render();
    });
    add.addEventListener('click', () => addTurn());
    restart.addEventListener('click', () => void render({fromScratch: true}));
    tool.addEventListener('toggle', () => {
        if (tool.open && !turns.children.length) addTurn(false);
    });
    new MutationObserver(() => {
        const missing = [...turns.querySelectorAll('select')].some(select => {
            const selected = select.value;
            return selected && ![...voiceList.options].some(option => option.value === selected && !option.disabled);
        });
        turns.querySelectorAll('select').forEach(select => refreshVoiceOptions(select, select.value));
        if (missing && !controls.disabled) markChanged();
    }).observe(voiceList, {childList: true, subtree: true});
})();
