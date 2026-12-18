window.aemStudioComparison = function ({snapshot, prepare, render, sign}) {
    const field = name => document.getElementById(`studio-comparison-${name}`);
    const openButton = document.getElementById('studio-compare-revisions');
    const dialog = field('dialog');
    const form = field('form');
    const player = field('audio');
    const status = field('status');
    const modes = [...dialog.querySelectorAll('[data-comparison-mode]')];
    const choice = field('original');
    const start = field('start');
    const end = field('end');
    let opened = null;
    let result = null;
    let currentMode = null;
    let renderRequest = 0;
    let playbackRequest = 0;
    let opening = false;
    let pendingPlayback = null;

    function clearAudio() {
        playbackRequest += 1;
        pendingPlayback = null;
        currentMode = null;
        result = null;
        player.pause();
        player.removeAttribute('src');
        player.load();
        field('results').hidden = true;
        field('wav').removeAttribute('href');
        field('report').removeAttribute('href');
        field('review').reset();
        field('review-status').textContent = '';
        field('review-receipt').removeAttribute('href');
        field('review-receipt').hidden = true;
        field('review-package').removeAttribute('href');
        field('review-package').hidden = true;
        field('package-scope').hidden = true;
        for (const control of field('review').elements) control.disabled = false;
        for (const button of modes) button.setAttribute('aria-pressed', 'false');
    }

    function choiceAvailable(project) {
        return project?.history.some(entry => entry.revision < project.revision);
    }

    function update() {
        const {project, unsaved} = snapshot();
        openButton.disabled = opening || !choiceAvailable(project);
        if (!dialog.open || !opened) return;
        if (opened.id !== project?.id || opened.revision !== project.revision || unsaved) {
            renderRequest += 1;
            opened = null;
            clearAudio();
            field('render').disabled = true;
            status.textContent = 'Studio changed. Reopen this comparison for the current saved revision.';
        }
    }

    function blockFields(disabled) {
        for (const control of form.elements) control.disabled = disabled;
    }

    openButton.addEventListener('click', async () => {
        if (opening) return;
        opening = true;
        update();
        try {
            await prepare();
            const {project, playhead, unsaved} = snapshot();
            if (!choiceAvailable(project) || unsaved) throw new Error('Save at least two Studio revisions before comparing.');
            opened = {id: project.id, revision: project.revision};
            const revisions = project.history.filter(entry => entry.revision < project.revision);
            choice.replaceChildren(...revisions.map(entry => new Option(`r${entry.revision} · ${entry.label}`, entry.revision)));
            const timelineEnd = project.clips.reduce((last, clip) => Math.max(last, clip.start + clip.out_point - clip.in_point), 0);
            const first = playhead < timelineEnd ? playhead : Math.max(0, timelineEnd - 10);
            const last = Math.min(first + 10, timelineEnd || first + 10);
            start.value = Math.round(first * 1000) / 1000;
            end.value = Math.round(last * 1000) / 1000;
            blockFields(false);
            clearAudio();
            status.textContent = `Compare r${project.revision} with an earlier revision over the same timeline interval, up to 60 seconds.`;
            dialog.showModal();
        } catch (error) {
            document.getElementById('studio-status').textContent = error.message;
        } finally {
            opening = false;
            update();
        }
    });

    function selectMode(mode) {
        if (!result || currentMode === mode) return;
        const request = ++playbackRequest;
        const position = pendingPlayback?.position ?? (Number.isFinite(player.currentTime) ? player.currentTime : 0);
        const resume = pendingPlayback?.resume ?? (!player.paused && !player.ended);
        pendingPlayback = {position, resume};
        currentMode = mode;
        for (const button of modes) button.setAttribute('aria-pressed', String(button.dataset.comparisonMode === mode));
        player.setAttribute('aria-label', `${mode[0].toUpperCase()}${mode.slice(1)} playback`);
        field('wav').href = result.urls[mode];
        player.addEventListener('loadedmetadata', () => {
            if (request !== playbackRequest) return;
            pendingPlayback = null;
            player.currentTime = Math.min(position, player.duration);
            if (resume) player.play().catch(() => {});
        }, {once: true});
        player.src = result.urls[mode];
    }

    form.addEventListener('change', () => {
        if (!result || !opened) return;
        clearAudio();
        status.textContent = 'Render again to compare the new selection.';
    });
    for (const button of modes) button.addEventListener('click', () => selectMode(button.dataset.comparisonMode));
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (!opened || field('render').disabled) return;
        const request = ++renderRequest;
        const draft = {original_revision:Number(choice.value), start:Number(start.value), end:Number(end.value),
            channel:field('channel').value};
        clearAudio();
        blockFields(true);
        status.textContent = 'Rendering the original, revision and residual locally…';
        try {
            const comparison = await render(draft);
            if (request !== renderRequest || !dialog.open || !opened) return;
            if (!comparison || comparison.revision !== opened.revision) {
                status.textContent = 'Studio changed. Reopen this comparison for the current saved revision.';
                return;
            }
            result = comparison;
            const gain = comparison.common_gain < 1
                ? ` · Shared level ${(20 * Math.log10(comparison.common_gain)).toFixed(1)} dB` : '';
            const first = comparison.first_frame / comparison.sample_rate_hz;
            const last = comparison.end_frame_exclusive / comparison.sample_rate_hz;
            status.textContent = `r${comparison.original_revision} → r${comparison.revision} · ${first.toFixed(3)} to ${last.toFixed(3)} s · ${comparison.channel}${gain} · Ready for review`;
            field('report').href = comparison.report_url;
            field('review').hidden = !comparison.review_url;
            field('results').hidden = false;
            selectMode('original');
        } catch (error) {
            if (request === renderRequest) status.textContent = error.message;
        } finally {
            if (request === renderRequest) blockFields(false);
        }
    });
    field('review').addEventListener('submit', async event => {
        event.preventDefault();
        if (!result || field('sign').disabled) return;
        const reviewed = result;
        const claim = {
            reviewer:field('reviewer').value.trim(), decision:field('decision').value,
            comparison_sha256:reviewed.report_sha256,
        };
        if (!claim.reviewer) {
            field('review-status').textContent = 'Enter a reviewer name or identifier.';
            return;
        }
        for (const control of field('review').elements) control.disabled = true;
        field('review-status').textContent = 'Checking the comparison files and signing locally…';
        try {
            const receipt = await sign(reviewed.review_url, claim);
            if (reviewed !== result) return;
            field('review-status').textContent = `Decision signed for r${receipt.claim.original_revision} → r${receipt.claim.revision}. Reviewer identity is self-declared.`;
            field('review-receipt').href = reviewed.review_url;
            field('review-receipt').hidden = false;
            field('review-package').href = `${reviewed.review_url}?bundle=true`;
            field('review-package').hidden = false;
            field('package-scope').hidden = false;
        } catch (error) {
            if (reviewed !== result) return;
            for (const control of field('review').elements) control.disabled = false;
            field('review-status').textContent = error.message;
        }
    });
    dialog.addEventListener('close', () => {
        renderRequest += 1;
        opened = null;
        clearAudio();
    });
    return {update, pause: () => player.pause()};
};
