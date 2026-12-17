window.aemStudioDialogue = function ({snapshot, prepare, mutate}) {
    const field = name => document.getElementById('studio-dialogue-' + name);
    const pane = field('clip');
    const voice = field('voice');
    const line = field('line');
    const glossary = field('pronunciation');
    const audio = field('audio');
    const currentAudio = field('current');
    const status = field('status');
    const reviewStatus = field('review-status');
    let active = '';
    let revision = 0;
    let pending = false;
    let running = false;
    let audition = null;
    let stored = null;
    let reviewed = false;
    let muted = false;

    function clearAudio(element) {
        element.pause();
        element.removeAttribute('src');
        element.hidden = true;
        element.load();
    }

    function discardPreview(message = '') {
        if (audition) clearAudio(audio);
        audition = null;
        status.textContent = message;
    }

    function draftChanged() {
        return stored && ((voice.value && voice.value !== stored.turn.voice_id) || line.value !== stored.turn.text
            || glossary.value !== stored.pronunciation);
    }

    function adjustControls() {
        voice.disabled = line.disabled = glossary.disabled = running;
        field('preview').disabled = running || pending || !voice.value || !line.value.trim();
        field('apply').disabled = running || pending || !audition;
        field('review').disabled = running || pending || reviewed || muted || Boolean(draftChanged());
    }

    function update({project, clip, asset, unsaved} = {}) {
        pending = Boolean(unsaved);
        const source = asset?.dialogue;
        pane.hidden = !source;
        const key = source ? [project.id, clip.id, asset.id].join('/') : '';
        if (key !== active) {
            active = key;
            discardPreview();
            clearAudio(currentAudio);
            stored = source?.draft ?? null;
            if (source) {
                pane.open = true;
                line.value = stored.turn.text;
                glossary.value = stored.pronunciation;
                window.aemDialogue.refreshVoiceOptions(voice, stored.turn.voice_id);
                const take = source.take;
                field('origin').textContent = [
                    take.origin === 'project_package' ? 'Project package provenance' : 'Generated locally',
                    take.voice.voice_name || take.voice.voice_id, take.voice.engine, take.voice.language,
                    take.previous_source_sha256 ? 'Replacement take' : 'Original take',
                ].join(' · ');
                field('hash').textContent = 'Source SHA-256 ' + asset.sha256;
                currentAudio.src = '/api/studio/projects/' + project.id + '/assets/' + asset.id + '/media?original=true';
                currentAudio.hidden = !asset.available;
            }
        }
        if (!source) return;
        if (audition && (audition.revision !== project.revision || unsaved)) {
            discardPreview('Studio changed. Preview the current revision before replacing this clip.');
        }
        currentAudio.hidden = !asset.available;
        revision = project.revision;
        const review = clip.dialogue_review;
        reviewed = Boolean(review);
        muted = Boolean(project.tracks.find(track => track.id === clip.track_id)?.muted);
        reviewStatus.textContent = unsaved ? 'Saving the edit before checking review status.'
            : reviewed ? `Reviewed locally in r${review.revision} · ${new Date(review.reviewed_at).toLocaleString()}`
            : muted ? 'Awaiting review · Unmute the track to mark this clip reviewed.'
            : 'Awaiting review · Listen in the timeline before marking this clip reviewed.';
        adjustControls();
    }

    for (const element of [voice, line, glossary]) {
        element.addEventListener('input', () => {
            discardPreview();
            adjustControls();
        });
    }
    new MutationObserver(() => {
        if (!stored) return;
        window.aemDialogue.refreshVoiceOptions(voice, voice.value || stored.turn.voice_id);
        adjustControls();
    }).observe(document.getElementById('tts-voice'), {childList:true, subtree:true});

    async function run(task) {
        if (running) return;
        running = true;
        const key = active;
        adjustControls();
        try {
            await task(key);
        } catch (error) {
            if (active === key) status.textContent = error.message;
        } finally {
            running = false;
            adjustControls();
        }
    }

    field('preview').addEventListener('click', () => run(async key => {
        const {clip} = snapshot();
        const option = voice.selectedOptions[0];
        discardPreview('Synthesizing this turn locally…');
        currentAudio.pause();
        const requestedRevision = revision;
        const result = await prepare(clip.id, {
            turn:{text:line.value, voice_id:option.value, language:option.dataset.language || 'en',
                voice_profile_id:option.dataset.profileId || null},
            pronunciation:glossary.value,
        });
        if (active !== key || revision !== requestedRevision || pending) return;
        audition = {render_id:result.render_id, revision:requestedRevision};
        audio.src = result.audio_url;
        audio.hidden = false;
        status.textContent = 'Preview ready. Listen before replacing this clip.';
    }));
    field('apply').addEventListener('click', () => run(async () => {
        const {project, clip} = snapshot();
        const sourceCaptions = project.captions.some(cue => cue.asset_id === clip.asset_id);
        await mutate(clip.id, 'apply', audition);
        if (sourceCaptions) status.textContent = 'Take replaced. Source-linked subtitles still refer to the earlier take.';
    }));
    field('review').addEventListener('click', () => run(async () => {
        await mutate(snapshot().clip.id, 'review', {revision});
    }));

    return {update, pause: () => {audio.pause(); currentAudio.pause();}};
};
