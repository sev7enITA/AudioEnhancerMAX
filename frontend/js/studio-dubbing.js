window.aemStudioDubbing = function ({snapshot, planScene, suggest, compare, apply}) {
    const field = name => document.getElementById('studio-dub-' + name);
    const dialog = field('dialog');
    const scenePicker = field('scene');
    const languagePicker = field('language');
    const lines = field('turns');
    const status = field('status');
    const audio = field('audio');
    const langNames = new Intl.DisplayNames(document.documentElement.lang || 'en', {type:'language'});
    const base = lang => lang.toLowerCase().split('-')[0];
    const label = lang => langNames.of(lang) || lang;
    let plan, receipt, comparison, openedProject;
    let rows = [];
    let pending = false;

    function clearComparison() {
        comparison = null;
        field('result').hidden = true;
        if (audio.hasAttribute('src')) {
            audio.pause();
            audio.removeAttribute('src');
            audio.load();
        }
    }

    function controls() {
        scenePicker.disabled = field('close').disabled = pending;
        languagePicker.disabled = pending || !languagePicker.options.length;
        field('translate').disabled = pending || !plan?.translation_available || !languagePicker.value;
        field('render').disabled = pending || !rows.length || rows.some(row => !row.voice.value || !row.script.value.trim());
        field('apply').disabled = pending || !comparison;
        for (const control of lines.querySelectorAll('input, select, textarea')) control.disabled = pending;
    }

    function update({project, unsaved} = {}) {
        const clips = new Set(project?.assets.filter(asset => asset.dialogue).map(asset => asset.id));
        const active = new Set(project?.tracks.filter(track => !track.muted).map(track => track.id));
        field('open').disabled = Boolean(unsaved) ||
            !project?.clips.some(clip => clips.has(clip.asset_id) && active.has(clip.track_id));
        if (dialog.open && plan && (unsaved || openedProject !== project?.id || plan.revision !== project.revision)) {
            clearComparison();
            plan = receipt = null;
            rows = [];
            lines.replaceChildren();
            languagePicker.replaceChildren();
            status.textContent = 'Studio changed. Select the scene again or reopen the dubbing editor.';
            controls();
        }
    }

    async function run(labelText, action) {
        if (pending) return;
        pending = true;
        controls();
        status.textContent = labelText;
        try {
            await action();
        } catch (error) {
            status.textContent = error.message;
        } finally {
            pending = false;
            controls();
        }
    }

    function editorLabel(text, control) {
        const wrapper = document.createElement('label');
        wrapper.append(text, control);
        return wrapper;
    }

    function showTurns() {
        receipt = null;
        clearComparison();
        const language = languagePicker.value;
        const voices = plan?.voices.filter(voice => base(voice.language) === language) || [];
        const byOriginal = new Map();
        rows = (voices.length ? plan.turns : []).map((turn, index) => {
            const row = document.createElement('fieldset');
            row.className = 'studio-dub-turn';
            const legend = document.createElement('legend');
            legend.textContent = `Turn ${index + 1} · ${turn.start.toFixed(2)} s · ${turn.duration.toFixed(2)} s available`;
            const original = document.createElement('p');
            original.textContent = turn.text;
            original.lang = turn.language;
            const script = document.createElement('textarea');
            script.rows = 2;
            script.maxLength = 2000;
            script.lang = language;
            if (base(turn.language) === language) script.value = turn.text;
            const voice = document.createElement('select');
            for (const choice of voices) {
                const option = new Option(`${choice.name} (${choice.language}${choice.engine === 'macos-ipa' ? ', IPA' : ''})`, choice.id);
                option.dataset.language = choice.language;
                voice.add(option);
            }
            if (!byOriginal.has(turn.voice_id)) {
                byOriginal.set(turn.voice_id, voices.find(value => value.id === turn.voice_id)?.id ||
                    voices[byOriginal.size % voices.length].id);
            }
            voice.value = byOriginal.get(turn.voice_id);
            const dictionary = document.createElement('details');
            const dictionaryTitle = document.createElement('summary');
            dictionaryTitle.textContent = 'IPA pronunciation';
            const ipa = document.createElement('textarea');
            ipa.rows = 2;
            ipa.maxLength = 4000;
            ipa.placeholder = 'Name = /IPA/';
            dictionary.append(dictionaryTitle, editorLabel('Pronunciation dictionary', ipa));
            row.append(legend, original, editorLabel('Localized line', script), editorLabel('Local voice', voice), dictionary);
            return {row, clip_id:turn.clip_id, script, voice, ipa};
        });
        lines.replaceChildren(...rows.map(row => row.row));
        controls();
    }

    async function loadScene() {
        clearComparison();
        plan = receipt = null;
        rows = [];
        lines.replaceChildren();
        languagePicker.replaceChildren();
        await run('Reading the dialogue and time slots…', async () => {
            plan = await planScene(Number(scenePicker.value));
            const languages = new Set(plan.voices.map(voice => base(voice.language)));
            if (new Set(plan.turns.map(turn => base(turn.language))).size === 1) {
                languages.delete(base(plan.turns[0].language));
            }
            const sorted = [...languages].sort((a, b) => label(a).localeCompare(label(b)));
            languagePicker.replaceChildren(...sorted.map(lang => new Option(label(lang), lang)));
            if (languages.has('en')) languagePicker.value = 'en';
            showTurns();
            status.textContent = !rows.length ? 'No installed voice is available in another language.'
                : plan.translation_available ? 'Edit the localized lines or ask macOS for a translation.'
                : 'Enter a localized script for the scene.';
        });
    }

    async function open() {
        const {project, playhead} = snapshot();
        const max = Math.max(...project.clips.map(clip => clip.start + clip.out_point - clip.in_point));
        const scenes = new Map([[0, 'Opening scene']]);
        for (const marker of project.markers) {
            if (marker.label.startsWith('Scene · ') && marker.time < max) {
                scenes.set(marker.time, marker.label.slice('Scene · '.length));
            }
        }
        const entries = [...scenes].sort(([first], [second]) => first - second);
        scenePicker.replaceChildren(...entries.map(([value, name]) => new Option(name, String(value))));
        scenePicker.value = String(entries.filter(([time]) => time <= playhead).at(-1)?.[0] ?? 0);
        openedProject = project.id;
        dialog.showModal();
        await loadScene();
    }

    function selectMode(mode, keepPosition = true) {
        if (!comparison) return;
        const url = comparison[`${mode}_url`];
        if (audio.getAttribute('src') === url) return;
        const time = keepPosition ? audio.currentTime : 0;
        const playing = keepPosition && !audio.paused;
        for (const variant of ['original', 'dubbed']) {
            field(variant).setAttribute('aria-pressed', String(mode === variant));
        }
        audio.src = url;
        audio.addEventListener('loadedmetadata', () => {
            if (audio.getAttribute('src') !== url) return;
            audio.currentTime = Math.min(time, audio.duration);
            if (playing) void audio.play().catch(() => {});
        }, {once:true});
    }

    scenePicker.addEventListener('change', loadScene);
    languagePicker.addEventListener('change', () => {
        showTurns();
        status.textContent = '';
    });
    lines.addEventListener('input', () => {
        clearComparison();
        status.textContent = '';
        controls();
    });
    field('translate').addEventListener('click', () => run('Translating with the installed macOS languages…', async () => {
        const result = await suggest({
            revision:plan.revision, scene_start:Number(scenePicker.value), language:languagePicker.value,
        });
        receipt = result.suggestion_id;
        for (const row of rows) {
            if (!row.script.value.trim()) row.script.value = result.lines[row.clip_id];
        }
        clearComparison();
        status.textContent = 'Translation ready for editing. Compare the voices and timing before applying.';
    }));
    field('form').addEventListener('submit', event => {
        event.preventDefault();
        if (field('render').disabled) return;
        clearComparison();
        void run('Synthesizing the localized lines and mixing both versions…', async () => {
            const result = await compare(Number(scenePicker.value), {
                language:languagePicker.value, suggestion_id:receipt,
                turns:rows.map(({clip_id, script, voice, ipa}) => ({
                    clip_id, pronunciation_ipa:ipa.value,
                    turn:{text:script.value.trim(), voice_id:voice.value, language:voice.selectedOptions[0].dataset.language},
                })),
            });
            if (!result || result.revision !== plan?.revision) {
                throw new Error('Studio changed. Compare the current scene again.');
            }
            comparison = result;
            field('original').textContent = 'Original · ' + result.original_languages.map(label).join(', ');
            field('dubbed').textContent = 'Dubbed · ' + label(result.target_language);
            field('original-file').href = result.original_url;
            field('dubbed-file').href = result.dubbed_url;
            field('report').href = result.report_url;
            field('result').hidden = false;
            selectMode('original', false);
            status.textContent = `Ready to audition · Studio r${result.revision}${result.clipped ? ' · Level exceeded 0 dBFS' : ''}`;
        });
    });
    for (const mode of ['original', 'dubbed']) {
        field(mode).addEventListener('click', () => selectMode(mode));
    }
    field('apply').addEventListener('click', () => run('Saving the auditioned takes as a Studio revision…', async () => {
        await apply(comparison.preview_id, comparison.revision);
        dialog.close();
    }));
    field('close').addEventListener('click', () => dialog.close());
    dialog.addEventListener('cancel', event => { if (pending) event.preventDefault(); });
    dialog.addEventListener('close', clearComparison);
    return {open, update, pause:() => audio.pause()};
};
