window.aemStudioEffects = function ({snapshot, prepare, apply, review, compare}) {
    const field = name => document.getElementById('studio-effect-' + name);
    const dialog = field('dialog');
    const form = field('form');
    const inputs = [...form.querySelectorAll('input, select')];
    const previewAudio = field('preview-audio');
    const previewStatus = field('preview-status');
    const comparisonStatus = field('compare-status');
    const comparisonAudio = field('comparison-audio');
    const sceneList = field('scene');
    const modeButtons = {without:field('without'), with:field('with')};
    const scenePrefix = 'Scene · ';
    let audition = null;
    let busy = false;
    let comparing = false;
    let comparison = null;
    let previousProject = '';
    let previousClip = '';

    function setBusy(value) {
        busy = value;
        inputs.forEach(input => {input.disabled = value;});
        field('preview').disabled = field('cancel').disabled = value;
        field('add').disabled = value || !audition;
    }

    function clearAudio(audio) {
        if (!audio.hasAttribute('src')) return;
        audio.pause();
        audio.removeAttribute('src');
        audio.load();
    }

    function clearPreview() {
        audition = null;
        clearAudio(previewAudio);
        previewAudio.hidden = true;
        previewStatus.textContent = '';
        field('add').disabled = true;
    }

    function clearComparison() {
        comparison = null;
        field('comparison').hidden = true;
        clearAudio(comparisonAudio);
        comparisonStatus.textContent = '';
    }

    function syncScenes(project, playhead, fresh) {
        const markers = new Map([[0, 'Opening scene']]);
        const end = Math.max(0, ...project.clips.map(clip => clip.start + clip.out_point - clip.in_point));
        for (const marker of project.markers) {
            if (marker.label.startsWith(scenePrefix) && marker.time < end) {
                markers.set(marker.time, marker.label.slice(scenePrefix.length));
            }
        }
        const entries = [...markers].sort(([a], [b]) => a - b);
        const selection = fresh ? String(entries.filter(([time]) => time <= playhead).at(-1)?.[0] ?? 0) : sceneList.value;
        sceneList.replaceChildren(...entries.map(([value, name]) => new Option(name, String(value))));
        sceneList.value = entries.some(([value]) => String(value) === selection) ? selection : '0';
    }

    function update({project, clip, asset, playhead, unsaved} = {}) {
        if (!project) return;
        const fresh = previousProject !== project.id;
        previousProject = project.id;
        syncScenes(project, playhead, fresh);
        if (comparison && (fresh || unsaved || comparison.revision !== project.revision)) clearComparison();
        const muted = new Set(project.tracks.filter(track => track.muted).map(track => track.id));
        const affected = new Set(project.assets.filter(item => item.sound_effect).map(item => item.id));
        field('compare').disabled = comparing || unsaved || !project.clips.some(item =>
            affected.has(item.asset_id) && !muted.has(item.track_id));
        const effect = asset?.sound_effect;
        field('clip').hidden = !effect;
        if (!effect) {
            previousClip = '';
            return;
        }
        if (previousClip !== clip.id) field('clip').open = true;
        previousClip = clip.id;
        const name = [...field('sound').options].find(option => option.value === effect.recipe.sound)?.text;
        const origin = effect.origin === 'project_package' ? 'Project package provenance' : 'Generated locally';
        field('origin').textContent = `${origin} · ${name} · seed ${effect.seed} · ${effect.scene.label}`;
        field('hash').textContent = 'Source SHA-256 ' + asset.sha256;
        const receipt = clip.effect_review;
        field('review-status').textContent = unsaved ? 'Saving the edit before checking review status.'
            : receipt ? `Reviewed locally in r${receipt.revision}`
            : muted.has(clip.track_id) ? 'Awaiting review · Unmute the track before reviewing.'
            : 'Awaiting review · Listen in the timeline before marking the effect reviewed.';
        field('review').disabled = Boolean(unsaved || receipt || muted.has(clip.track_id));
    }

    function open() {
        const {project, playhead} = snapshot();
        if (!project) throw new Error('Open a Studio project first.');
        clearPreview();
        field('start').value = playhead.toFixed(3);
        field('seed').value = '';
        dialog.showModal();
    }

    form.addEventListener('input', clearPreview);
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (busy) return;
        const recipe = {sound:field('sound').value, duration:Number(field('duration').value),
            intensity:Number(field('intensity').value)};
        const body = {recipe, start:Number(field('start').value),
            seed:field('seed').value === '' ? null : Number(field('seed').value)};
        clearPreview();
        setBusy(true);
        previewStatus.textContent = 'Generating on this device…';
        try {
            audition = await prepare(body);
            previewAudio.src = audition.audio_url;
            previewAudio.hidden = false;
            previewStatus.textContent = `Preview ready · ${audition.effect.scene.label} · seed ${audition.effect.seed}`;
        } catch (error) {
            previewStatus.textContent = error.message;
        } finally {
            setBusy(false);
        }
    });
    field('add').addEventListener('click', async () => {
        if (!audition || busy) return;
        setBusy(true);
        try {
            await apply(audition.preview_id, audition.effect.project_revision);
            dialog.close();
        } catch (error) {
            previewStatus.textContent = error.message;
        } finally {
            setBusy(false);
        }
    });
    field('cancel').addEventListener('click', () => dialog.close());
    dialog.addEventListener('cancel', event => {if (busy) event.preventDefault();});
    dialog.addEventListener('close', clearPreview);
    field('review').addEventListener('click', async () => {
        const {project, clip} = snapshot();
        field('review').disabled = true;
        try {
            await review(clip.id, project.revision);
        } catch (error) {
            update(snapshot());
            field('review-status').textContent = error.message;
        }
    });

    function selectMode(mode, keepPosition = true) {
        if (!comparison) return;
        const time = keepPosition ? comparisonAudio.currentTime : 0;
        const playing = keepPosition && !comparisonAudio.paused;
        for (const [variant, button] of Object.entries(modeButtons)) {
            button.setAttribute('aria-pressed', String(mode === variant));
        }
        const url = comparison[`${mode}_url`];
        if (comparisonAudio.getAttribute('src') === url) return;
        comparisonAudio.setAttribute('src', url);
        comparisonAudio.addEventListener('loadedmetadata', () => {
            if (comparisonAudio.getAttribute('src') !== url) return;
            comparisonAudio.currentTime = Math.min(time, comparisonAudio.duration || 0);
            if (playing) void comparisonAudio.play().catch(() => {});
        }, {once:true});
    }

    for (const [mode, button] of Object.entries(modeButtons)) {
        button.addEventListener('click', () => selectMode(mode));
    }
    sceneList.addEventListener('change', clearComparison);
    field('compare').addEventListener('click', async () => {
        if (comparing) return;
        const {project} = snapshot();
        const scene = sceneList.value;
        comparing = true;
        sceneList.disabled = true;
        field('compare').disabled = true;
        clearComparison();
        comparisonStatus.textContent = 'Rendering the same scene twice…';
        try {
            const result = await compare(Number(scene));
            const now = snapshot();
            if (!result || now.project.id !== project.id || now.project.revision !== result.revision || now.unsaved) {
                comparisonStatus.textContent = 'Studio changed. Compare the current saved revision again.';
                return;
            }
            comparison = result;
            field('dry-download').href = result.without_url;
            field('wet-download').href = result.with_url;
            field('compare-report').href = result.report_url;
            field('comparison').hidden = false;
            selectMode('without', false);
            comparisonStatus.textContent = `${result.scene.label} · r${result.revision}${result.clipped ? ' · Level exceeded 0 dBFS' : ''}`;
        } catch (error) {
            comparisonStatus.textContent = error.message;
        } finally {
            comparing = false;
            sceneList.disabled = false;
            update(snapshot());
        }
    });

    return {open, update, pause:() => {previewAudio.pause(); comparisonAudio.pause();}};
};
