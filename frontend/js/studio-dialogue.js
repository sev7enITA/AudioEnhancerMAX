window.aemStudioDialogue = function ({snapshot, prepare, mutate, markScene}) {
    const field = name => document.getElementById('studio-dialogue-' + name);
    const pane = field('clip');
    const voice = field('voice');
    const line = field('line');
    const licenseReference = field('license');
    const licenseScope = field('license-scope');
    const governanceExport = document.getElementById('studio-governance-report');
    const glossary = field('pronunciation');
    const ipa = field('ipa');
    const audio = field('audio');
    const currentAudio = field('current');
    const status = field('status');
    const reviewStatus = field('review-status');
    const reference = field('reference');
    const follow = field('follow');
    const sceneName = field('scene-name');
    const sceneStart = field('scene-start');
    const continuityHelp = field('continuity-help');
    const streamPlayer = window.aemAudioPreview(field('stream-controls'), time => {
        status.textContent = `Playing local take · first audio ≈ ${Math.round(time)} ms`;
    });
    const scenePrefix = 'Scene · ';
    let active = '';
    let revision = 0;
    let pending = false;
    let running = false;
    let audition = null;
    let stored = null;
    let decision = null;
    let muted = false;

    function clearAudio(element) {
        element.pause();
        element.removeAttribute('src');
        element.hidden = true;
        element.load();
    }

    function discardPreview(message = '') {
        streamPlayer.clear();
        if (audition) clearAudio(audio);
        audition = null;
        status.textContent = message;
    }

    function license() {
        const reference = licenseReference.value.trim();
        const scope = licenseScope.value;
        return reference || scope ? {reference, scope} : null;
    }

    function draftChanged() {
        return stored && ((voice.value && voice.value !== stored.turn.voice_id) || line.value !== stored.turn.text
            || glossary.value !== stored.pronunciation || ipa.value !== (stored.pronunciation_ipa || '')
            || JSON.stringify(license()) !== JSON.stringify(stored.turn.voice_license ?? null));
    }

    function adjustControls() {
        voice.disabled = line.disabled = glossary.disabled = ipa.disabled = licenseReference.disabled = licenseScope.disabled = running;
        field('preview').disabled = running || pending || !voice.value || !line.value.trim();
        field('apply').disabled = running || pending || !audition;
        const cannotDecide = running || pending || muted || Boolean(draftChanged()) || !snapshot().asset?.available;
        field('review').disabled = cannotDecide || decision === 'approved';
        field('reject').disabled = cannotDecide || decision === 'rejected';
        reference.disabled = running || pending || reference.options.length <= 1;
        follow.disabled = running || !reference.value;
        sceneName.disabled = running;
        sceneStart.disabled = running || pending || !sceneName.value.trim();
    }

    function sceneAt(project, position) {
        return project.markers.filter(marker => marker.label.startsWith(scenePrefix) && marker.time <= position)
            .sort((a, b) => b.time - a.time)[0]?.label.slice(scenePrefix.length) ?? 'Opening scene';
    }

    function describeContinuity(project, clip, asset, fresh) {
        const scene = sceneAt(project, clip.start);
        const take = asset.dialogue.take.continuity;
        field('scene').textContent = 'Timeline scene · ' + scene;
        const evidence = field('context-evidence');
        evidence.hidden = !take;
        if (take) {
            const anchor = take.reference.source_sha256.slice(0, 12);
            const recent = take.prior_turn ? ' plus a matching turn in the scene' : '';
            evidence.textContent = `Rendered for ${take.scene.label} in r${take.project_revision} using reference ${anchor}${recent}.`;
        }
        const voiceOption = voice.selectedOptions[0];
        const usable = voiceOption?.dataset.continuity === 'true';
        const assets = new Map(project.assets.map(item => [item.id, item]));
        const options = [new Option('Independent delivery', '')];
        if (usable) {
            const candidates = project.clips.filter(item => item.start < clip.start).sort((a, b) => a.start - b.start);
            for (const candidate of candidates) {
                const source = assets.get(candidate.asset_id);
                const original = source?.dialogue;
                if (candidate.dialogue_review?.decision === 'rejected' || !source?.available
                        || original?.take.origin !== 'local_render' || original.take.continuity
                        || original.take.voice.engine !== 'qwen3-voice-design'
                        || original.draft.turn.voice_id !== voiceOption.value
                        || original.draft.turn.language !== voiceOption.dataset.language
                        || source.duration < 2.5 || source.duration > 15) continue;
                const choice = new Option(`${sceneAt(project, candidate.start)} · ${candidate.start.toFixed(2)} s`, candidate.id);
                choice.dataset.sourceHash = source.sha256;
                options.push(choice);
            }
        }
        const selected = fresh ? options.find(item => item.value === take?.reference.clip_id
            && item.dataset.sourceHash === take.reference.source_sha256)?.value : reference.value;
        reference.replaceChildren(...options);
        reference.value = options.some(item => item.value === selected) ? selected : '';
        if (fresh) {
            sceneName.value = project.markers.find(marker => marker.time === clip.start && marker.label.startsWith(scenePrefix))
                ?.label.slice(scenePrefix.length) || '';
            follow.checked = take?.follow_scene ?? true;
            field('continuity').open = Boolean(take);
        }
        continuityHelp.textContent = !usable ? 'Available with the local Qwen3 Base checkpoint and an Italian or English VoiceDesign voice.'
            : options.length === 1 ? 'Generate an earlier original take with the same voice and language to use as a reference.'
            : 'Choose an earlier take with the same delivery style. Reuse it across scenes to carry the voice forward.';
    }

    function update({project, clip, asset, unsaved} = {}) {
        pending = Boolean(unsaved);
        if (pending) streamPlayer.stop();
        const source = asset?.dialogue;
        governanceExport.hidden = !project?.assets.some(item => item.dialogue) || pending;
        if (!governanceExport.hidden) {
            governanceExport.href = `/api/studio/projects/${project.id}/ai-governance?revision=${project.revision}`;
        }
        pane.hidden = !source;
        const key = source ? [project.id, clip.id, asset.id].join('/') : '';
        const fresh = key !== active;
        if (fresh) {
            active = key;
            discardPreview();
            clearAudio(currentAudio);
            stored = source?.draft ?? null;
            if (source) {
                pane.open = true;
                line.value = stored.turn.text;
                glossary.value = stored.pronunciation;
                ipa.value = stored.pronunciation_ipa || '';
                window.aemDialogue.refreshVoiceOptions(voice, stored.turn.voice_id);
                const take = source.take;
                licenseReference.value = stored.turn.voice_license?.reference || '';
                licenseScope.value = stored.turn.voice_license?.scope || '';
                const declared = take.governance?.voice_license;
                field('governance').textContent = [
                    take.voice.model || 'Model not disclosed by the runtime',
                    take.voice.model_revision ? `Model revision: ${take.voice.model_revision}` : null,
                    take.voice.engine_version ? `Runtime: ${take.voice.engine_version}` : null,
                    declared ? `Voice terms declared: ${declared.reference} · ${declared.scope}` : 'Voice license unrecorded',
                    ...(take.dialogue_decision ? [`Dialogue decision: ${take.dialogue_decision.decision}`] : []),
                ].filter(Boolean).join(' · ');
                field('origin').textContent = [
                    take.origin === 'project_package' ? 'Project package provenance' : 'Generated locally',
                    take.voice.voice_name || take.voice.voice_id, take.voice.engine, take.voice.language,
                    take.dubbing ? `Dubbed for ${take.dubbing.scene.label} · source r${take.dubbing.project_revision}`
                        : take.previous_source_sha256 ? 'Replacement take' : 'Original take',
                    ...(take.pronunciation ? [`IPA matches ${take.pronunciation.matches}`] : []),
                ].join(' · ');
                field('hash').textContent = 'Source SHA-256 ' + asset.sha256;
                currentAudio.src = '/api/studio/projects/' + project.id + '/assets/' + asset.id + '/media?original=true';
                currentAudio.hidden = !asset.available;
            }
        }
        if (!source) return;
        describeContinuity(project, clip, asset, fresh);
        if (audition && (audition.revision !== project.revision || unsaved)) {
            discardPreview('Studio changed. Preview the current revision before replacing this clip.');
        }
        currentAudio.hidden = !asset.available;
        revision = project.revision;
        const review = clip.dialogue_review;
        decision = review ? (review.decision || 'approved') : null;
        muted = Boolean(project.tracks.find(track => track.id === clip.track_id)?.muted);
        reviewStatus.textContent = unsaved ? 'Saving the edit before checking review status.'
            : decision ? `${decision === 'approved' ? 'Approved' : 'Rejected'} locally in r${review.revision} · ${new Date(review.reviewed_at).toLocaleString()}`
            : muted ? 'Awaiting review · Unmute the track before recording a decision.'
            : 'Awaiting review · Listen to the current take before recording a decision.';
        adjustControls();
    }

    for (const element of [voice, line, glossary, ipa, reference, follow, licenseReference, licenseScope]) {
        element.addEventListener('input', () => {
            discardPreview();
            if (element === voice) {
                licenseReference.value = '';
                licenseScope.value = '';
                update(snapshot());
            }
            adjustControls();
        });
    }
    sceneName.addEventListener('input', adjustControls);
    new MutationObserver(() => {
        if (!stored) return;
        window.aemDialogue.refreshVoiceOptions(voice, voice.value || stored.turn.voice_id);
        update(snapshot());
    }).observe(document.getElementById('tts-voice'), {childList:true, subtree:true});

    async function run(task) {
        if (running) return;
        running = true;
        const key = active;
        adjustControls();
        try {
            await task(key);
        } catch (error) {
            if (active === key) status.textContent = error.name === 'AbortError' ? 'Take preview stopped.' : error.message;
        } finally {
            running = false;
            adjustControls();
        }
    }

    field('preview').addEventListener('click', () => run(async key => {
        const {clip} = snapshot();
        const option = voice.selectedOptions[0];
        const declaration = license();
        if (declaration && (!declaration.reference || !declaration.scope)) {
            throw new Error('Enter a voice license reference and choose a scope, or leave both blank.');
        }
        const continuity = reference.value ? {reference_clip_id:reference.value, follow_scene:follow.checked} : null;
        discardPreview(continuity ? 'Synthesizing with the verified reference…' : 'Synthesizing this turn locally…');
        currentAudio.pause();
        const requestedRevision = revision;
        const session = streamPlayer.begin();
        const draft = {
            turn:{text:line.value, voice_id:option.value, language:option.dataset.language || 'en',
                voice_profile_id:option.dataset.profileId || null, voice_license:declaration},
            pronunciation:glossary.value,
            pronunciation_ipa:ipa.value,
            continuity,
        };
        let result;
        try {
            result = await prepare(clip.id, draft, session, streamPlayer);
        } catch (error) {
            streamPlayer.stop();
            throw error;
        }
        if (active !== key || revision !== requestedRevision || pending) return;
        audition = {render_id:result.render_id, revision:requestedRevision};
        audio.src = result.audio_url;
        audio.hidden = false;
        const message = result.ipa_matches ? `Preview ready. Applied IPA to ${result.ipa_matches} ${result.ipa_matches === 1 ? 'match' : 'matches'}.`
            : ipa.value.trim() ? 'Preview ready. No IPA entry matched this turn.'
            : result.continuity?.prior_turn ? 'Preview ready. Used the reference and an earlier take in this scene.'
            : result.continuity ? 'Preview ready. Used the fixed voice reference.'
            : 'Preview ready. Listen before replacing this clip.';
        const first = result.browser?.estimated_first_output_ms;
        status.textContent = message + (first == null ? '' : ` First audio ≈ ${Math.round(first)} ms.`);
    }));
    field('apply').addEventListener('click', () => run(async () => {
        const {project, clip} = snapshot();
        const sourceCaptions = project.captions.some(cue => cue.asset_id === clip.asset_id);
        await mutate(clip.id, 'apply', audition);
        if (sourceCaptions) status.textContent = 'Take replaced. Source-linked subtitles still refer to the earlier take.';
    }));
    for (const [action, verdict] of [['review', 'approved'], ['reject', 'rejected']]) {
        field(action).addEventListener('click', () => run(async () => {
            await mutate(snapshot().clip.id, 'review', {revision, decision:verdict});
        }));
    }
    sceneStart.addEventListener('click', () => run(async () => {
        await markScene(snapshot().clip.id, sceneName.value);
        status.textContent = 'Scene start saved.';
    }));

    return {update, pause: () => {streamPlayer.stop(); audio.pause(); currentAudio.pause();}};
};
