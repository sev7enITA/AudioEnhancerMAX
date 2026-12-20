(() => {
    const byId = id => document.getElementById(id);
    const home = byId('upload-panel');
    const welcome = byId('studio-welcome');
    const inspector = byId('credentials-inspector');
    const evidence = byId('studio-home-evidence');
    const body = byId('studio-home-evidence-body');
    const content = byId('studio-home-evidence-content');
    const status = byId('studio-home-evidence-status');
    const retry = byId('studio-home-evidence-retry');
    const skip = byId('studio-home-tour-skip');
    const reopen = byId('studio-home-tour-reopen');
    const tour = byId('studio-home-tour-play');
    const preview = byId('studio-home-preview');
    const play = byId('studio-home-play');
    const position = byId('studio-home-position');
    const signal = evidence.querySelector('.studio-home-signal');
    const source = byId('studio-home-source-tag');
    const markerList = byId('studio-home-markers');
    const digest = byId('studio-home-digest');
    const copy = byId('studio-home-copy-digest');
    const storageKey = 'aemax_home_sample_skipped';
    const samplePath = '/static/media/studio-sample.wav';
    const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
    let markers = [];
    let markerButtons = [];
    let duration = 0;
    let activeMarker = 0;
    let loading = false;
    let loaded = false;
    let timer = null;

    function clock(seconds) {
        const whole = Math.floor(seconds);
        const minutes = String(Math.floor(whole / 60)).padStart(2, '0');
        return `${minutes}:${String(whole % 60).padStart(2, '0')}`;
    }

    function syncPreview() {
        const elapsed = preview.currentTime;
        const playing = !preview.paused && !preview.ended;
        const previewDuration = Number.isFinite(preview.duration) && preview.duration > 0 ? preview.duration : duration;
        if (previewDuration) {
            position.max = previewDuration;
            position.value = elapsed;
            position.disabled = preview.readyState < 1;
            byId('studio-home-time').textContent = `${clock(elapsed)} / ${clock(previewDuration)}`;
            signal.style.setProperty('--sample-position', `${100 * elapsed / previewDuration}%`);
        }
        byId('studio-home-play-label').textContent = playing ? 'Pause sample' : 'Play sample';
        play.toggleAttribute('data-playing', playing);
    }

    function showPreviewError() {
        const message = byId('studio-home-preview-status');
        message.textContent = 'The sample could not be played.';
        message.hidden = false;
    }

    function stopTour() {
        clearTimeout(timer);
        timer = null;
        tour.textContent = 'Start tour';
    }

    function selectMarker(index, seek = false) {
        activeMarker = index;
        const marker = markers[index];
        const timed = Number.isFinite(marker.time_seconds);
        for (const [buttonIndex, button] of markerButtons.entries()) {
            button.setAttribute('aria-pressed', String(buttonIndex === index));
        }
        evidence.dataset.focus = marker.focus;
        signal.toggleAttribute('data-marker', timed);
        if (timed) {
            signal.style.setProperty('--marker-position', `${100 * marker.time_seconds / duration}%`);
            if (seek) preview.currentTime = marker.time_seconds;
        }
        byId('studio-home-marker-title').textContent = timed
            ? `${marker.label} · ${marker.time_seconds.toFixed(3)} s`
            : marker.label;
        byId('studio-home-marker-detail').textContent = timed
            ? `${marker.detail} Frame ${marker.frame.toLocaleString()}.`
            : marker.detail;
    }

    function nextTourStop() {
        timer = setTimeout(() => {
            if (activeMarker + 1 === markers.length) {
                stopTour();
                return;
            }
            selectMarker(activeMarker + 1, true);
            nextTourStop();
        }, 3300);
    }

    function addMarker(marker, index) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'studio-home-marker';
        button.dataset.markerId = marker.id;
        button.textContent = marker.label;
        if (Number.isFinite(marker.time_seconds)) {
            const time = document.createElement('time');
            time.dateTime = `PT${marker.time_seconds.toFixed(3)}S`;
            time.textContent = `${marker.time_seconds.toFixed(2)} s`;
            button.append(time);
        }
        button.addEventListener('click', () => {
            stopTour();
            selectMarker(index, true);
        });
        return button;
    }

    function drawWaveform(envelope) {
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        const step = 640 / envelope.length;
        path.setAttribute('d', envelope.map((amplitude, index) => {
            const x = ((index + 0.5) * step).toFixed(2);
            const halfHeight = Math.max(0.65, 36 * amplitude);
            return `M${x},${(37 - halfHeight).toFixed(2)}V${(37 + halfHeight).toFixed(2)}`;
        }).join(' '));
        path.setAttribute('stroke', 'currentColor');
        path.setAttribute('stroke-width', step * 0.74);
        byId('studio-home-wave').replaceChildren(path);
    }

    function drawMarkerTicks(markers) {
        const ticks = markers.map(marker => {
            const tick = document.createElement('span');
            tick.className = 'studio-home-marker-tick';
            tick.style.insetInlineStart = `${100 * marker.time_seconds / duration}%`;
            return tick;
        });
        byId('studio-home-marker-ticks').replaceChildren(...ticks);
    }

    function setTourVisibility(skipped) {
        body.hidden = skipped;
        skip.hidden = skipped;
        reopen.hidden = !skipped;
        source.hidden = skipped || !loaded;
        tour.hidden = skipped || !loaded || reducedMotion.matches;
        if (skipped) {
            stopTour();
            preview.pause();
        } else if (home.classList.contains('active') && !welcome.hidden && !inspector.open) {
            void loadEvidence();
        }
    }

    async function loadEvidence() {
        if (loading || loaded || body.hidden) return;
        loading = true;
        retry.hidden = true;
        status.hidden = false;
        status.removeAttribute('data-error');
        status.textContent = 'Checking the bundled WAV…';
        try {
            const [manifestResponse, wavResponse] = await Promise.all([
                fetch('/static/media/studio-sample-evidence.json'),
                fetch(samplePath),
            ]);
            if (!manifestResponse.ok || !wavResponse.ok) throw new Error('Sample evidence could not be loaded.');
            const [manifest, bytes] = await Promise.all([manifestResponse.json(), wavResponse.arrayBuffer()]);
            if (manifest.schema !== 'audioenhancermax.studio-sample-evidence/v1' ||
                manifest.source !== 'studio-sample.wav' || !/^[0-9a-f]{64}$/.test(manifest.sha256) ||
                !Number.isFinite(manifest.duration_seconds) || manifest.duration_seconds <= 0 ||
                !Array.isArray(manifest.envelope) || !manifest.envelope.length || !Array.isArray(manifest.markers)) {
                throw new Error('The sample evidence record is incomplete.');
            }
            if (!globalThis.crypto?.subtle) throw new Error('Checksum verification is unavailable in this view.');
            const result = await crypto.subtle.digest('SHA-256', bytes);
            const actual = Array.from(new Uint8Array(result), byte => byte.toString(16).padStart(2, '0')).join('');
            if (actual !== manifest.sha256) throw new Error('The bundled WAV differs from its recorded checksum.');
            duration = manifest.duration_seconds;
            source.textContent = `${manifest.sample_rate_hz / 1000} kHz · ${manifest.channels === 1 ? 'mono' : `${manifest.channels} channels`}`;
            byId('studio-home-scale-middle').textContent = clock(duration / 2);
            byId('studio-home-scale-end').textContent = clock(duration);
            byId('studio-home-peak').textContent = manifest.sample_peak_dbfs === null
                ? '−∞ dBFS' : `${manifest.sample_peak_dbfs.toFixed(1)} dBFS`;
            byId('studio-home-full-scale').textContent = manifest.full_scale_samples.toLocaleString();
            digest.textContent = actual;
            drawWaveform(manifest.envelope);
            drawMarkerTicks(manifest.markers);
            markers = [...manifest.markers, {
                id: 'checksum',
                label: 'Checksum',
                detail: 'SHA-256 of the entire WAV matches the recorded value. Signature and signer trust are separate checks.',
                focus: 'integrity',
            }];
            markerButtons = markers.map(addMarker);
            markerList.replaceChildren(...markerButtons);
            preview.preload = 'metadata';
            preview.src = URL.createObjectURL(new Blob([bytes], {type:'audio/wav'}));
            syncPreview();
            selectMarker(0);
            loaded = true;
            status.hidden = true;
            content.hidden = false;
            setTourVisibility(body.hidden);
        } catch (error) {
            status.textContent = error.message || 'Sample evidence could not be checked.';
            status.setAttribute('data-error', '');
            retry.hidden = false;
        } finally {
            loading = false;
        }
    }

    function pauseHiddenPreview() {
        if (!home.classList.contains('active') || welcome.hidden || inspector.open || document.hidden) {
            preview.pause();
            stopTour();
        } else {
            void loadEvidence();
        }
    }

    function rememberVisibility(skipped) {
        try {
            localStorage.setItem(storageKey, skipped ? '1' : '0');
        } catch {
            // The current Home remains usable if preference storage is unavailable.
        }
        setTourVisibility(skipped);
    }

    skip.addEventListener('click', () => {
        rememberVisibility(true);
        reopen.focus();
    });
    reopen.addEventListener('click', () => {
        rememberVisibility(false);
        skip.focus();
    });
    retry.addEventListener('click', () => void loadEvidence());
    tour.addEventListener('click', () => {
        if (timer !== null) {
            stopTour();
            return;
        }
        preview.pause();
        selectMarker(0, true);
        tour.textContent = 'Pause tour';
        nextTourStop();
    });
    reducedMotion.addEventListener('change', () => {
        if (reducedMotion.matches) {
            if (document.activeElement === tour && !skip.hidden) skip.focus();
            stopTour();
        }
        tour.hidden = body.hidden || !loaded || reducedMotion.matches;
    });

    play.addEventListener('click', async () => {
        stopTour();
        if (!preview.paused) {
            preview.pause();
            return;
        }
        try {
            byId('studio-home-preview-status').hidden = true;
            if (preview.ended) preview.currentTime = 0;
            await preview.play();
            signal.setAttribute('data-started', '');
        } catch (error) {
            if (error.name !== 'AbortError') showPreviewError();
        }
    });
    position.addEventListener('input', () => {
        stopTour();
        preview.currentTime = position.valueAsNumber;
        signal.setAttribute('data-started', '');
    });
    for (const event of ['loadedmetadata', 'seeking', 'timeupdate', 'play', 'pause', 'ended']) {
        preview.addEventListener(event, syncPreview);
    }
    preview.addEventListener('error', showPreviewError);
    copy.addEventListener('click', async () => {
        try {
            await navigator.clipboard.writeText(digest.textContent);
            showToast('success', 'Sample checksum copied.');
        } catch {
            digest.focus();
            const selection = window.getSelection();
            const range = document.createRange();
            range.selectNodeContents(digest);
            selection.removeAllRanges();
            selection.addRange(range);
            showToast('info', 'Checksum selected. Use your keyboard to copy it.');
        }
    });

    new MutationObserver(pauseHiddenPreview).observe(welcome, {attributes:true, attributeFilter:['hidden']});
    inspector.addEventListener('toggle', pauseHiddenPreview);
    document.addEventListener('aem:panel', pauseHiddenPreview);
    document.addEventListener('visibilitychange', pauseHiddenPreview);
    let initiallySkipped = false;
    try {
        initiallySkipped = localStorage.getItem(storageKey) === '1';
    } catch {
        // Use the default when preferences are unavailable.
    }
    setTourVisibility(initiallySkipped);
})();
