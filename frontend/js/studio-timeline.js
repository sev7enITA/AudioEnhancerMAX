(() => {
    'use strict';

    const LABEL_WIDTH = 96;
    // Leave one edit tick past the 10 ms API minimum to avoid rounding a trim below it.
    const MIN_CLIP_SECONDS = 0.0101;
    const MAX_PROJECT_SECONDS = 7200;
    const MAX_STAGE_WIDTH = 3_000_000;
    const DEFAULT_SHORTCUTS = Object.freeze({
        toggle: 'Space',
        backward: 'J',
        pause: 'K',
        forward: 'L',
        split: 'S',
        cut: 'Mod+X',
        copy: 'Mod+C',
        paste: 'Mod+V',
        undo: 'Mod+Z',
        redo: 'Mod+Shift+Z',
        marker: 'M',
        palette: 'Mod+K',
    });
    const SHORTCUT_LABELS = {
        toggle: 'Play or pause', backward: 'Shuttle backward', pause: 'Pause',
        forward: 'Shuttle forward', split: 'Split clip', cut: 'Cut clip or range',
        copy: 'Copy clip or range', paste: 'Paste at playhead', undo: 'Undo',
        redo: 'Redo', marker: 'Add marker', palette: 'Find a tool or action',
    };
    const SHORTCUTS_KEY = 'aemax.studio.shortcuts.v1';

    const byId = id => document.getElementById(id);
    const viewport = byId('studio-timeline');
    const zoom = byId('studio-zoom');
    const snapping = byId('studio-snap');
    if (!viewport || !zoom || !snapping) return;

    const rangeIn = byId('studio-edit-in');
    const rangeOut = byId('studio-edit-out');
    const exactPlayhead = byId('studio-edit-playhead');
    const pasteTrack = byId('studio-edit-track');
    const splitButton = byId('studio-split');
    const cutButton = byId('studio-clip-cut');
    const copyButton = byId('studio-clip-copy');
    const pasteButton = byId('studio-clip-paste');
    const clearRange = byId('studio-range-clear');
    const editStatus = byId('studio-edit-status');

    const make = (tag, className, label) => {
        const node = document.createElement(tag);
        node.className = className;
        if (label) node.textContent = label;
        return node;
    };
    const emit = (type, detail) => document.dispatchEvent(new CustomEvent(`aem-studio-${type}`, {detail}));
    const clamp = (value, minimum, maximum) => Math.max(minimum, Math.min(maximum, value));
    const roundTime = value => Math.round(value * 10_000) / 10_000;
    const clipLength = clip => clip.out_point - clip.in_point;
    const clipEnd = clip => clip.start + clipLength(clip);
    const px = value => `${value}px`;
    const timeWidth = seconds => `calc(${seconds} * var(--studio-scale))`;
    const timeLeft = seconds => `calc(${LABEL_WIDTH}px + ${timeWidth(seconds)})`;

    const surface = make('div', 'studio-waveform-layer');
    const stage = make('div', 'studio-timeline-stage');
    const ruler = make('div', 'studio-ruler');
    const ticks = make('div', 'studio-ruler-ticks');
    const markers = make('div', 'studio-marker-layer');
    ruler.append(ticks, markers);
    const tracks = make('div', 'studio-tracks');
    const playhead = make('div', 'studio-playhead');
    const guide = make('div', 'studio-snap-guide');
    guide.hidden = true;
    [surface, playhead, guide].forEach(node => node.setAttribute('aria-hidden', 'true'));
    const rangeOverlay = make('div', 'studio-edit-range');
    rangeOverlay.hidden = true;
    rangeOverlay.setAttribute('aria-hidden', 'true');
    stage.append(ruler, tracks, rangeOverlay, playhead, guide);
    viewport.append(surface, stage);

    let project = null;
    let selectedId = null;
    let playheadTime = 0;
    let pixelsPerSecond = 80;
    let duration = 0;
    let drag = null;
    let drawFrame = 0;
    let rulerFrame = 0;
    let rulerKey = '';
    let zoomLevel = Number(zoom.value);
    let gestureZoom = null;
    let shuttleRate = 0;
    let shortcuts = loadShortcuts();
    let renderedView;
    let assetById = new Map();
    let rowById = new Map();
    let clipNodes = new Map();
    let clipboard = null;
    let pendingPlacement = null;
    let chosenTrack = null;
    let trackOptionsKey = '';

    const waves = makeWavePainter(surface);

    function loadShortcuts() {
        try {
            const saved = JSON.parse(localStorage.getItem(SHORTCUTS_KEY) || '{}');
            const merged = {...DEFAULT_SHORTCUTS};
            for (const action of Object.keys(merged)) {
                if (typeof saved?.[action] === 'string') merged[action] = saved[action];
            }
            return merged;
        } catch {
            return {...DEFAULT_SHORTCUTS};
        }
    }

    function timeLabel(seconds, fractions = false) {
        const milliseconds = Math.round(Math.max(0, seconds) * 1000);
        const hours = Math.floor(milliseconds / 3_600_000);
        const minutes = Math.floor(milliseconds / 60_000) % 60;
        const whole = Math.floor(milliseconds / 1000) % 60;
        const suffix = fractions ? `.${String(milliseconds % 1000).padStart(3, '0')}` : '';
        const lead = hours ? `${hours}:${String(minutes).padStart(2, '0')}` : String(minutes);
        return `${lead}:${String(whole).padStart(2, '0')}${suffix}`;
    }

    function setPlayhead(seconds) {
        if (!Number.isFinite(seconds)) return;
        playheadTime = clamp(seconds, 0, duration);
        updateSplitButton();
        if (exactPlayhead && document.activeElement !== exactPlayhead) {
            exactPlayhead.value = project ? (pendingPlacement ?? playheadTime).toFixed(4) : '';
        }
        playhead.style.left = timeLeft(playheadTime);
        const display = byId('studio-time');
        if (display) display.textContent = `${timeLabel(playheadTime, true)} / ${timeLabel(duration, true)}`;
    }

    function seek(seconds) {
        pendingPlacement = null;
        setPlayhead(seconds);
        emit('seek', {time: playheadTime});
    }

    function reveal(time, clipId, markerIndex) {
        if (!project || drag || !Number.isFinite(time)) return;
        const clip = clipNodes.get(clipId);
        if (clip) select(clipId);
        seek(time);

        const position = LABEL_WIDTH + time * pixelsPerSecond;
        const relative = position - viewport.scrollLeft;
        if (relative < LABEL_WIDTH + 8 || relative > viewport.clientWidth - 24) {
            viewport.scrollLeft = position - (LABEL_WIDTH + viewport.clientWidth) / 2;
        }
        const target = clip || markers.children[markerIndex];
        if (clip) {
            const bounds = viewport.getBoundingClientRect();
            const row = clip.getBoundingClientRect();
            const rulerBottom = ruler.getBoundingClientRect().bottom;
            if (row.top < rulerBottom) viewport.scrollTop += row.top - rulerBottom - 4;
            else if (row.bottom > bounds.bottom) viewport.scrollTop += row.bottom - bounds.bottom + 8;
        }
        (target || viewport).focus({preventScroll: true});
    }

    function setSelection(clipId) {
        const next = clipId && clipNodes.has(clipId) ? clipId : null;
        if (next === selectedId) return;
        clipNodes.get(selectedId)?.setAttribute('aria-pressed', 'false');
        selectedId = next;
        clipNodes.get(selectedId)?.setAttribute('aria-pressed', 'true');
        resetRange();
    }

    function select(id) {
        setSelection(id);
        emit('select', {clipId: selectedId});
    }

    function setProject(next) {
        const changedProject = next?.id !== project?.id;
        const previousDuration = duration;
        if (changedProject) {
            gestureZoom = null;
            playheadTime = 0;
            selectedId = null;
            viewport.scrollLeft = 0;
            clipboard = null;
            pendingPlacement = null;
            chosenTrack = null;
            resetRange();

        }
        project = next;
        const assets = project?.assets || [];
        if (!changedProject && renderedView && renderedView.clips === project?.clips && renderedView.tracks === project?.tracks
                && renderedView.markers === project?.markers && renderedView.bpm === project?.bpm
                && renderedView.captions === project?.caption_timeline
                && renderedView.captionSyncPending === project?.caption_sync_pending
                && renderedView.assets.length === assets.length && renderedView.assets.every((asset, index) => asset === assets[index])) return;
        renderedView = {clips: project?.clips, tracks: project?.tracks, markers: project?.markers,
            bpm: project?.bpm, captions: project?.caption_timeline, captionSyncPending: project?.caption_sync_pending, assets: [...assets]};
        duration = Math.max(0, ...(project?.clips || []).map(clipEnd),
            ...(project?.caption_sync_pending ? [] : project?.caption_timeline || []).map(cue => cue.end),
            ...(project?.markers || []).map(marker => marker.time));
        assetById = new Map(assets.map(asset => [asset.id, asset]));
        if (changedProject || (!previousDuration && duration)) updateScale();
        drawLayout();
    }

    function updateScale() {
        const available = Math.max(1, viewport.clientWidth - LABEL_WIDTH - 28);
        const fit = available / Math.max(duration * 1.06, 5);
        pixelsPerSecond = clamp(Math.min(100, fit) * zoomLevel, 0.002, 1500);
        pixelsPerSecond = Math.min(pixelsPerSecond, (MAX_STAGE_WIDTH - LABEL_WIDTH) / Math.max(duration, 5));
        stage.style.setProperty('--studio-scale', px(pixelsPerSecond));
    }

    function sizeStage() {
        const width = Math.max(viewport.clientWidth, LABEL_WIDTH + duration * pixelsPerSecond + 28, 300);
        stage.style.width = px(Math.min(MAX_STAGE_WIDTH, width));
    }

    function drawLayout() {
        const focusId = document.activeElement?.closest('.studio-clip')?.dataset.clipId;
        const focusedTrack = document.activeElement?.closest('.studio-track-mute')?.dataset.muteTrackId;
        sizeStage();
        rowById = new Map();
        clipNodes = new Map();
        tracks.replaceChildren();
        if (!project?.tracks?.length) {
            tracks.append(make('p', 'studio-timeline-empty', 'Add a recording or an audio file to start editing.'));
        }
        for (const track of project?.tracks || []) {
            const lane = make('div', 'studio-track-lane');
            lane.dataset.trackId = track.id;
            lane.setAttribute('aria-label', track.muted ? `${track.name}, muted` : track.name);
            lane.classList.toggle('is-muted', Boolean(track.muted));
            const label = make('div', 'studio-track-label');
            const mute = make('button', 'studio-track-mute', 'M');
            mute.type = 'button';
            mute.dataset.muteTrackId = track.id;
            mute.title = `Mute ${track.name}`;
            mute.setAttribute('aria-label', mute.title);
            mute.setAttribute('aria-pressed', String(Boolean(track.muted)));
            mute.addEventListener('click', () => {
                const next = project.tracks.map(item => item.id === track.id ? {...item, muted: !item.muted} : item);
                const message = track.muted ? 'Unmute track' : 'Mute track';
                setProject({...project, tracks: next});
                emit('change', {project, label: message});
            });
            label.append(make('span', 'studio-track-name', track.name), mute);
            lane.append(label);
            tracks.append(lane);
            rowById.set(track.id, lane);
        }
        for (const clip of project?.clips || []) {
            const lane = rowById.get(clip.track_id);
            if (!lane) continue;
            const asset = assetById.get(clip.asset_id);
            const button = make('button', 'studio-clip');
            button.type = 'button';
            button.dataset.clipId = clip.id;
            button.setAttribute('aria-haspopup', 'menu');
            button.setAttribute('aria-pressed', String(clip.id === selectedId));
            const label = asset?.name || 'Audio clip';
            const availability = asset?.available === false ? ', offline' : '';
            button.setAttribute('aria-label', `${label}, ${timeLabel(clip.start, true)} to ${timeLabel(clipEnd(clip), true)}${availability}`);
            button.classList.toggle('is-offline', asset?.available === false);
            button.append(make('span', 'studio-clip-title', asset?.available === false ? `${label} · offline` : label));
            button.append(make('span', 'studio-fade studio-fade-in'), make('span', 'studio-fade studio-fade-out'));
            drawAutomation(button, clip);
            lane.append(button);
            clipNodes.set(clip.id, button);
            positionClip(button, clip);
        }
        drawCaptionLane();
        drawCrossfades();
        setSelection(selectedId);
        setPlayhead(playheadTime);
        drawRuler();
        drawMarkers();
        refreshEditControls();
        requestWaves();
        if (focusId) clipNodes.get(focusId)?.focus({preventScroll: true});
        if (focusedTrack) rowById.get(focusedTrack)?.querySelector('.studio-track-mute')?.focus({preventScroll: true});
    }

    function drawCaptionLane() {
        const cues = project?.caption_sync_pending ? [] : project?.caption_timeline || [];
        if (!cues.length) return;
        const lane = make('div', 'studio-track-lane studio-caption-lane');
        lane.setAttribute('aria-label', 'Subtitle track');
        lane.append(make('div', 'studio-track-label', 'Subtitles'));
        const ends = [];
        for (const cue of cues) {
            let row = ends.findIndex(end => end <= cue.start);
            if (row === -1) row = ends.length;
            ends[row] = cue.end;
            const button = make('button', 'studio-caption-block', cue.text);
            button.type = 'button';
            button.style.left = timeLeft(cue.start);
            button.style.width = `max(6px, ${timeWidth(cue.end - cue.start)})`;
            button.style.top = px(4 + row * 26);
            button.classList.toggle('is-reviewed', cue.reviewed);
            button.title = `${timeLabel(cue.start, true)} to ${timeLabel(cue.end, true)} · ${cue.reviewed ? 'Reviewed' : 'Needs review'} · ${cue.text}`;
            button.dataset.cueKey = `${cue.id}:${cue.clip_id || ''}`;
            button.setAttribute('aria-haspopup', 'menu');
            button.addEventListener('click', () => emit('caption', {key:button.dataset.cueKey}));
            lane.append(button);
        }
        lane.style.height = px(8 + ends.length * 26);
        tracks.append(lane);
    }

    function positionClip(node, clip) {
        const length = Math.max(MIN_CLIP_SECONDS, clipLength(clip));
        node.style.left = timeLeft(clip.start);
        node.style.width = `max(8px, ${timeWidth(length)})`;
        node.style.setProperty('--fade-in', `${100 * clamp(clip.fade_in || 0, 0, length) / length}%`);
        node.style.setProperty('--fade-out', `${100 * clamp(clip.fade_out || 0, 0, length) / length}%`);
    }

    function drawCrossfades() {
        for (const track of project?.tracks || []) {
            const clips = project.clips.filter(clip => clip.track_id === track.id).sort((a, b) => a.start - b.start);
            const intervals = new Map(clips.map(clip => [clip.id, []]));
            // The mixer applies these ramps only to partial overlaps on a track.
            for (const [index, left] of clips.entries()) {
                const end = clipEnd(left);
                for (const right of clips.slice(index + 1)) {
                    if (right.start >= end) break;
                    if (right.start > left.start && clipEnd(right) > end) {
                        intervals.get(left.id).push([right.start, end]);
                        intervals.get(right.id).push([right.start, end]);
                    }
                }
            }
            for (const clip of clips) {
                const bands = [];
                for (const interval of intervals.get(clip.id).sort((a, b) => a[0] - b[0])) {
                    const previous = bands.at(-1);
                    if (previous && interval[0] <= previous[1]) previous[1] = Math.max(previous[1], interval[1]);
                    else bands.push(interval);
                }
                for (const [start, end] of bands) {
                    const node = make('span', 'studio-crossfade');
                    node.style.left = `${100 * (start - clip.start) / clipLength(clip)}%`;
                    node.style.width = `${100 * (end - start) / clipLength(clip)}%`;
                    node.title = `Equal-power crossfade, ${(end - start).toFixed(2)} seconds`;
                    clipNodes.get(clip.id)?.append(node);
                }
            }
        }
    }

    function drawAutomation(button, clip) {
        if (!clip.automation?.length) return;
        const width = Math.max(8, clipLength(clip) * pixelsPerSecond);
        const height = 62;
        const overlay = make('span', 'studio-automation');
        overlay.setAttribute('aria-hidden', 'true');
        let previous = null;
        const points = [...clip.automation].sort((a, b) => a.time - b.time);
        if (points[0].time > 0) points.unshift({...points[0], time: 0});
        if (points.at(-1).time < clipLength(clip)) points.push({...points.at(-1), time: clipLength(clip)});
        for (const point of points) {
            const x = clamp(point.time / clipLength(clip), 0, 1) * width;
            const y = height * (0.15 + 0.8 * (1 - clamp((point.db + 48) / 60, 0, 1)));
            const dot = make('span', 'studio-automation-dot');
            dot.style.left = px(x);
            dot.style.top = px(y);
            overlay.append(dot);
            if (previous) {
                const dx = x - previous.x;
                const dy = y - previous.y;
                const line = make('span', 'studio-automation-segment');
                line.style.left = px(previous.x);
                line.style.top = px(previous.y);
                line.style.width = px(Math.hypot(dx, dy));
                line.style.transform = `rotate(${Math.atan2(dy, dx)}rad)`;
                overlay.append(line);
            }
            previous = {x, y};
        }
        button.append(overlay);
    }

    function drawRuler() {
        const candidates = [0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];
        const interval = candidates.find(value => value * pixelsPerSecond >= 70) || 7200;
        const first = Math.max(0, (viewport.scrollLeft - LABEL_WIDTH) / pixelsPerSecond);
        const last = (viewport.scrollLeft + viewport.clientWidth) / pixelsPerSecond;
        const key = `${pixelsPerSecond},${viewport.clientWidth},${project?.bpm},${Math.floor(first / interval)},${Math.ceil(last / interval)}`;
        if (key === rulerKey) return;
        rulerKey = key;
        stage.style.setProperty('--studio-grid-step', px(interval * pixelsPerSecond));
        stage.style.setProperty('--studio-grid-start', px(LABEL_WIDTH));
        const fragment = document.createDocumentFragment();
        for (let index = Math.floor(first / interval); index <= Math.ceil(last / interval); index++) {
            const time = index * interval;
            const tick = make('span', 'studio-ruler-tick', timeLabel(time, interval < 1));
            tick.style.left = px(LABEL_WIDTH + time * pixelsPerSecond);
            tick.setAttribute('aria-hidden', 'true');
            fragment.append(tick);
        }
        if (project?.bpm > 0) {
            const timePerBeat = 60 / project.bpm;
            const visibleStep = timePerBeat * pixelsPerSecond >= 16 ? 1 : 4;
            if (timePerBeat * pixelsPerSecond * visibleStep >= 12) {
                const lower = Math.floor(first / interval) * interval;
                const upper = Math.ceil(last / interval) * interval;
                for (let beat = Math.ceil(lower / timePerBeat / visibleStep) * visibleStep; beat * timePerBeat <= upper; beat += visibleStep) {
                    const tick = make('span', 'studio-beat-tick');
                    tick.style.left = px(LABEL_WIDTH + beat * timePerBeat * pixelsPerSecond);
                    tick.setAttribute('aria-hidden', 'true');
                    fragment.append(tick);
                }
            }
        }
        ticks.replaceChildren(fragment);
    }

    function drawMarkers() {
        const markerFocus = document.activeElement?.closest('.studio-marker')?.dataset.markerIndex;
        const fragment = document.createDocumentFragment();
        for (const [index, marker] of (project?.markers || []).entries()) {
            const node = make('button', 'studio-marker', marker.label || 'Marker');
            node.type = 'button';
            node.dataset.markerIndex = index;
            node.style.left = timeLeft(marker.time);
            node.setAttribute('aria-label', `${marker.label || 'Marker'} at ${timeLabel(marker.time, true)}${marker.note ? ', has a note' : ''}`);
            node.setAttribute('aria-haspopup', 'menu');
            node.title = marker.note ? `${marker.label} · ${marker.note}` : marker.label;
            node.addEventListener('click', event => {
                event.stopPropagation();
                seek(marker.time);
            });
            node.addEventListener('dblclick', event => {
                event.stopPropagation();
                emit('marker-edit', {index});
            });
            fragment.append(node);
        }
        markers.replaceChildren(fragment);
        if (markerFocus !== undefined) markers.children[Number(markerFocus)]?.focus({preventScroll: true});
    }

    function closestSnap(target, excludeId, event) {
        if (!snapping.checked || event?.altKey) return null;
        const tolerance = Math.min(0.3, 8 / pixelsPerSecond);
        const targets = [0, playheadTime, ...(project?.markers || []).map(marker => marker.time)];
        for (const clip of project?.clips || []) {
            if (clip.id !== excludeId) targets.push(clip.start, clipEnd(clip));
        }
        if (project?.bpm > 0) {
            const period = 60 / project.bpm;
            targets.push(Math.round(target / period) * period);
        }
        let best = null;
        for (const time of targets) {
            if (Math.abs(time - target) <= tolerance && (best === null || Math.abs(time - target) < Math.abs(best - target))) best = time;
        }
        return best;
    }

    function hitMode(button, event) {
        const bounds = button.getBoundingClientRect();
        const x = event.clientX - bounds.left;
        const y = event.clientY - bounds.top;
        const edge = Math.min(11, bounds.width / 4);
        if (bounds.width >= 42 && y <= 20 && x < 24) return 'fade-in';
        if (bounds.width >= 42 && y <= 20 && x > bounds.width - 24) return 'fade-out';
        if (x < edge) return 'trim-in';
        if (x > bounds.width - edge) return 'trim-out';
        return 'move';
    }

    function viewTime(clientX) {
        return (clientX - viewport.getBoundingClientRect().left + viewport.scrollLeft - LABEL_WIDTH) / pixelsPerSecond;
    }

    function applyEdit(session, event) {
        const original = session.original;
        const elapsed = viewTime(event.clientX) - session.origin;
        const limit = assetById.get(original.asset_id)?.duration ?? original.out_point;
        const clip = {...original};
        const end = clipEnd(original);
        let snapped = null;

        if (session.mode === 'move') {
            let start = clamp(original.start + elapsed, 0, MAX_PROJECT_SECONDS - clipLength(original));
            const leftSnap = closestSnap(start, original.id, event);
            const rightSnap = closestSnap(start + clipLength(original), original.id, event);
            if (leftSnap !== null && (rightSnap === null || Math.abs(leftSnap - start) <= Math.abs(rightSnap - start - clipLength(original)))) {
                start = snapped = leftSnap;
            } else if (rightSnap !== null && rightSnap >= clipLength(original)) {
                start = rightSnap - clipLength(original);
                snapped = rightSnap;
            }
            clip.start = clamp(roundTime(start), 0, MAX_PROJECT_SECONDS - clipLength(original));
            const lane = document.elementFromPoint(event.clientX, event.clientY)?.closest('.studio-track-lane');
            clip.track_id = lane?.dataset.trackId || original.track_id;
        } else if (session.mode.startsWith('trim')) {
            const trimIn = session.mode === 'trim-in';
            const boundary = (trimIn ? original.start : end) + elapsed;
            const minimum = trimIn ? Math.max(0, original.start - original.in_point) : original.start + MIN_CLIP_SECONDS;
            const maximum = trimIn ? end - MIN_CLIP_SECONDS : Math.min(MAX_PROJECT_SECONDS, original.start + limit - original.in_point);
            const target = closestSnap(boundary, original.id, event);
            const time = clamp(roundTime(target ?? boundary), minimum, maximum);
            if (target !== null && Math.abs(target - time) < 0.001) snapped = target;
            if (trimIn) {
                clip.start = time;
                clip.in_point = clamp(roundTime(original.in_point + time - original.start), 0, original.out_point - MIN_CLIP_SECONDS);
            } else {
                clip.out_point = clamp(roundTime(original.in_point + time - original.start), original.in_point + MIN_CLIP_SECONDS, limit);
            }
            clip.automation = adjustedAutomation(original, clip.in_point, clip.out_point);
        } else {
            const key = session.mode === 'fade-in' ? 'fade_in' : 'fade_out';
            const boundary = session.mode === 'fade-in'
                ? original.start + (original.fade_in || 0) + elapsed
                : end - (original.fade_out || 0) + elapsed;
            const target = closestSnap(boundary, original.id, event);
            const time = clamp(target ?? boundary, original.start, end);
            clip[key] = roundTime(key === 'fade_in' ? time - original.start : end - time);
            if (target === time) snapped = time;
        }
        shortenFades(clip);
        return {clip, snapped};
    }

    function shortenFades(clip) {
        const length = clipLength(clip);
        clip.fade_in = roundTime(clamp(clip.fade_in || 0, 0, length));
        clip.fade_out = roundTime(clamp(clip.fade_out || 0, 0, length));
    }

    function commit(clips, label, clipId = selectedId) {
        if (selectedId !== clipId) {
            selectedId = clipId;
            resetRange();
        }
        setProject({...project, clips});
        emit('change', {project, label});
        emit('select', {clipId});
    }

    function canSplit(clip) {
        return Boolean(clip && playheadTime >= clip.start + MIN_CLIP_SECONDS && playheadTime <= clipEnd(clip) - MIN_CLIP_SECONDS);
    }

    function updateSplitButton(clip = project?.clips.find(item => item.id === selectedId)) {
        const disabled = !canSplit(clip);
        if (splitButton && splitButton.disabled !== disabled) splitButton.disabled = disabled;
    }

    function split() {
        const clip = project?.clips.find(item => item.id === selectedId);
        if (!canSplit(clip)) {
            emit('notice', {message: 'Place the playhead inside a selected clip to split it.'});
            return;
        }
        const boundary = roundTime(clip.in_point + playheadTime - clip.start);
        const left = {...clip, out_point: boundary, fade_out: 0,
            automation: adjustedAutomation(clip, clip.in_point, boundary)};
        const right = {...clip, id: crypto.randomUUID(), start: roundTime(playheadTime), in_point: boundary, fade_in: 0,
            automation: adjustedAutomation(clip, boundary, clip.out_point)};
        shortenFades(left);
        shortenFades(right);
        commit(project.clips.flatMap(item => item.id === clip.id ? [left, right] : [item]), 'Split clip', right.id);
    }

    function resetRange() {
        if (rangeIn && rangeOut) rangeIn.value = rangeOut.value = '';
        refreshEditControls();
    }

    function selectedRange() {
        const clip = project?.clips.find(item => item.id === selectedId);
        if (!clip) return null;
        if (!rangeIn?.value && !rangeOut?.value && !rangeIn?.validity.badInput && !rangeOut?.validity.badInput) {
            return {clip, start:clip.start, end:clipEnd(clip), whole:true};
        }
        if (!rangeIn?.value || !rangeOut?.value || !rangeIn.validity.valid || !rangeOut.validity.valid) {
            return {error:'Enter both In and Out in seconds.'};
        }
        const start = roundTime(rangeIn.valueAsNumber);
        const end = roundTime(rangeOut.valueAsNumber);
        const limit = clipEnd(clip);
        if (start < clip.start - 1e-8 || end > limit + 1e-8 || end - start < 0.01 - 1e-8) {
            return {error:'Set an In and Out range of at least 0.0100 s inside the selected clip.'};
        }
        const first = Math.max(start, clip.start);
        const last = Math.min(end, limit);
        return {clip, start:first, end:last, whole:first <= clip.start + 1e-8 && last >= limit - 1e-8};
    }

    function clipSection(clip, start, end, id = clip.id) {
        const keepsStart = Math.abs(start - clip.start) < 1e-8;
        const keepsEnd = Math.abs(end - clipEnd(clip)) < 1e-8;
        const inPoint = keepsStart ? clip.in_point : clip.in_point + (start - clip.start);
        const outPoint = keepsEnd ? clip.out_point : clip.in_point + (end - clip.start);
        const length = outPoint - inPoint;
        const automation = keepsStart && keepsEnd ? clip.automation : adjustedAutomation(clip, inPoint, outPoint);
        return {
            ...clip, id, start, in_point:inPoint, out_point:outPoint,
            fade_in:keepsStart ? Math.min(clip.fade_in || 0, length) : 0,
            fade_out:keepsEnd ? Math.min(clip.fade_out || 0, length) : 0,
            automation:automation?.map(point => ({...point, time:clamp(point.time, 0, length)})) || [],
            dialogue_review:null, effect_review:null,
        };
    }

    function refreshEditControls() {
        const range = selectedRange();
        const clip = range?.clip;
        const selectedClip = project?.clips.find(item => item.id === selectedId);
        const selected = Boolean(selectedClip);
        updateSplitButton(selectedClip);
        if (rangeIn) rangeIn.disabled = !selected;
        if (rangeOut) rangeOut.disabled = !selected;
        if (clearRange) clearRange.disabled = !selected || !(rangeIn?.value || rangeOut?.value ||
            rangeIn?.validity.badInput || rangeOut?.validity.badInput);
        if (copyButton) copyButton.disabled = !clip;
        if (cutButton) cutButton.disabled = !clip;
        if (pasteButton) pasteButton.disabled = !clipboard || !project?.tracks.length;
        if (exactPlayhead) exactPlayhead.disabled = !project;
        if (pasteTrack) {
            const available = project?.tracks || [];
            const key = JSON.stringify(available.map(track => [track.id, track.name]));
            if (key !== trackOptionsKey) {
                trackOptionsKey = key;
                pasteTrack.replaceChildren(...available.map(track => new Option(track.name, track.id)));
            }
            if (!available.some(track => track.id === chosenTrack)) chosenTrack = null;
            const selectedTrack = project?.clips.find(item => item.id === selectedId)?.track_id;
            pasteTrack.value = chosenTrack || selectedTrack || available[0]?.id || '';
            pasteTrack.disabled = !available.length;
        }
        const lane = clip && rowById.get(clip.track_id);
        rangeOverlay.hidden = !lane || range.whole;
        if (!rangeOverlay.hidden) {
            rangeOverlay.style.left = timeLeft(range.start);
            rangeOverlay.style.width = timeWidth(range.end - range.start);
            rangeOverlay.style.top = px(lane.getBoundingClientRect().top - stage.getBoundingClientRect().top);
            rangeOverlay.style.height = px(lane.offsetHeight);
        }
        if (editStatus) {
            const scope = range?.error || (range ? (range.whole ? 'Whole clip'
                : `${range.start.toFixed(4)} to ${range.end.toFixed(4)} s`) : 'Select a clip');
            const buffer = clipboard ? ` · Clipboard ${clipLength(clipboard).toFixed(4)} s` : '';
            const placement = pendingPlacement === null ? '' : ` · Paste target ${pendingPlacement.toFixed(4)} s`;
            const status = scope + buffer + placement;
            if (editStatus.textContent !== status) editStatus.textContent = status;
        }
    }

    function copyOrCut(cut) {
        const range = selectedRange();
        const notice = message => emit('notice', {message});
        if (!range?.clip) {
            notice(range?.error || 'Select a clip to cut or copy.');
            return;
        }
        const {clip, start, end, whole} = range;
        const copied = clipSection(clip, start, end);
        if (clipLength(copied) < 0.01) {
            notice('The selected part must be at least 0.0100 s.');
            return;
        }
        if (!cut) {
            clipboard = copied;
            refreshEditControls();
            notice(whole ? 'Copied clip to Studio clipboard.' : 'Copied range to Studio clipboard.');
            return;
        }
        const pieces = [];
        if (start > clip.start + 1e-8) pieces.push(clipSection(clip, clip.start, start));
        if (end < clipEnd(clip) - 1e-8) {
            pieces.push(clipSection(clip, end, clipEnd(clip), pieces.length ? crypto.randomUUID() : clip.id));
        }
        if (pieces.some(piece => clipLength(piece) < 0.01)) {
            notice('Adjust In or Out so each remaining piece is at least 0.0100 s.');
            return;
        }
        if (project.clips.length - 1 + pieces.length > 256) {
            notice('This cut would exceed the 256-clip project limit.');
            return;
        }
        const focused = document.activeElement?.closest('.studio-clip, #studio-clip-cut');
        clipboard = copied;
        resetRange();
        const nextId = pieces[0]?.id || null;
        commit(project.clips.flatMap(item => item.id === clip.id ? pieces : item), whole ? 'Cut clip' : 'Cut range', nextId);
        if (focused && (!focused.isConnected || focused.disabled)) (clipNodes.get(nextId) || viewport).focus({preventScroll:true});
    }

    function pasteClip() {
        if (!clipboard) {
            emit('notice', {message:'Copy or cut audio into the Studio clipboard first.'});
            return;
        }
        if (!exactPlayhead?.value || !exactPlayhead.validity.valid) {
            emit('notice', {message:'Enter a valid paste position in seconds.'});
            return;
        }
        const start = roundTime(exactPlayhead.valueAsNumber);
        const trackId = pasteTrack?.value || project?.tracks[0]?.id;
        if (!trackId || !project?.tracks.some(track => track.id === trackId)
                || !assetById.has(clipboard.asset_id)) return;
        if (start + clipLength(clipboard) > MAX_PROJECT_SECONDS || project.clips.length >= 256) {
            emit('notice', {message:'Paste would exceed the two-hour or 256-clip project limit.'});
            return;
        }
        const pasted = {...clipboard, id:crypto.randomUUID(), track_id:trackId, start};
        commit([...project.clips, pasted], 'Paste clip', pasted.id);
        seek(start);
        refreshEditControls();
    }

    [rangeIn, rangeOut].forEach(field => field?.addEventListener('input', refreshEditControls));
    clearRange?.addEventListener('click', resetRange);
    copyButton?.addEventListener('click', () => copyOrCut(false));
    cutButton?.addEventListener('click', () => copyOrCut(true));
    pasteButton?.addEventListener('click', pasteClip);
    pasteTrack?.addEventListener('change', () => { chosenTrack = pasteTrack.value; });
    exactPlayhead?.addEventListener('change', () => {
        if (!exactPlayhead.reportValidity() || !exactPlayhead.value) return;
        const requested = roundTime(exactPlayhead.valueAsNumber);
        if (requested > duration) {
            pendingPlacement = requested;
        } else {
            seek(requested);
        }
        exactPlayhead.value = requested.toFixed(4);
        refreshEditControls();
    });
    exactPlayhead?.addEventListener('keydown', event => {
        if (event.key === 'Enter') {
            event.preventDefault();
            exactPlayhead.blur();
        }
    });

    function restorePreview() {
        if (!drag) return;
        drag.button.style.transform = '';
        positionClip(drag.button, drag.original);
        guide.hidden = true;
        viewport.classList.remove('is-editing');
    }

    const contextMenu = make('div', 'studio-timeline-menu');
    contextMenu.setAttribute('role', 'menu');
    contextMenu.hidden = true;
    document.body.append(contextMenu);
    let menuAnchor;

    function dismissContextMenu(restoreFocus = false) {
        if (contextMenu.hidden) return;
        contextMenu.hidden = true;
        if (restoreFocus) (menuAnchor?.isConnected ? menuAnchor : viewport).focus({preventScroll:true});
        menuAnchor = null;
    }

    function openContextMenu(event, anchor, keyboard = false) {
        if (!project || drag || !anchor) return;
        const cueKey = anchor.dataset.cueKey;
        const markerIndex = Number(anchor.dataset.markerIndex);
        const marker = project.markers?.[markerIndex];
        const clip = project.clips.find(item => item.id === anchor.dataset.clipId);
        if (!cueKey && !clip && !marker) return;
        event.preventDefault();
        event.stopPropagation();
        menuAnchor = anchor;
        const actions = cueKey ? [
            ['Go to subtitle', () => emit('caption', {key:cueKey})],
            ['Edit subtitle', () => emit('caption', {key:cueKey, edit:true}), true],
            ['Open export', () => window.aemStudioLayout.openPanel('export', true), true],
        ] : marker ? [
            ['Go to marker', () => seek(marker.time)],
            ['Edit marker or note', () => emit('marker-edit', {index:markerIndex}), true],
        ] : [
            ['Go to clip start', () => { select(clip.id); seek(clip.start); }],
            ['Cut clip or range', () => { select(clip.id); copyOrCut(true); }],
            ['Copy clip or range', () => { select(clip.id); copyOrCut(false); }],
            ['Paste at playhead', pasteClip],
            ['Split at playhead', () => { select(clip.id); split(); }],
            ['Open clip inspector', () => { select(clip.id); window.aemStudioLayout.openPanel('inspector', true); }, true],
        ];
        contextMenu.setAttribute('aria-label', cueKey ? 'Subtitle actions' : marker ? 'Marker actions' : 'Clip actions');
        contextMenu.replaceChildren(...actions.map(([label, run, focusMoves]) => {
            const item = make('button', 'studio-button', label);
            item.type = 'button';
            item.setAttribute('role', 'menuitem');
            item.tabIndex = -1;
            item.addEventListener('click', () => { dismissContextMenu(!focusMoves); run(); });
            return item;
        }));
        contextMenu.hidden = false;
        const rect = anchor.getBoundingClientRect();
        const x = keyboard ? rect.left : event.clientX;
        const y = keyboard ? rect.bottom : event.clientY;
        contextMenu.style.left = `${Math.max(8, Math.min(x, innerWidth - contextMenu.offsetWidth - 8))}px`;
        contextMenu.style.top = `${Math.max(8, Math.min(y, innerHeight - contextMenu.offsetHeight - 8))}px`;
        contextMenu.firstElementChild.focus({preventScroll:true});
    }

    const contextTarget = target => target.closest('.studio-clip, .studio-caption-block, .studio-marker');
    viewport.addEventListener('contextmenu', event => openContextMenu(event, contextTarget(event.target)));
    viewport.addEventListener('keydown', event => {
        if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
            openContextMenu(event, contextTarget(event.target), true);
        }
    });
    contextMenu.addEventListener('keydown', event => {
        const {key} = event;
        if (key === 'Escape' || key === 'Tab') {
            if (key === 'Escape') event.preventDefault();
            event.stopPropagation();
            dismissContextMenu(true);
        } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(key)) {
            event.preventDefault();
            event.stopPropagation();
            const items = [...contextMenu.children];
            const index = items.indexOf(document.activeElement);
            const next = key === 'Home' ? 0 : key === 'End' ? items.length - 1 :
                (index + (key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
            items[next].focus({preventScroll:true});
        } else if (key === ' ') {
            event.stopPropagation();
        }
    });
    document.addEventListener('pointerdown', event => {
        if (!contextMenu.contains(event.target)) dismissContextMenu();
    }, true);
    document.addEventListener('aem:panel', () => dismissContextMenu());
    window.addEventListener('resize', () => dismissContextMenu(true));
    viewport.addEventListener('scroll', () => dismissContextMenu(true), {passive:true});

    viewport.addEventListener('pointerdown', event => {
        const button = event.target.closest('.studio-clip');
        if (!button || event.button !== 0 || event.ctrlKey || !project || drag) return;
        const original = project.clips.find(clip => clip.id === button.dataset.clipId);
        if (!original) return;
        button.focus({preventScroll: true});
        select(original.id);
        drag = {
            original, button, mode: hitMode(button, event), origin: viewTime(event.clientX),
            clientX: event.clientX, clientY: event.clientY, pointerId: event.pointerId, edited: null,
        };
        viewport.setPointerCapture(event.pointerId);
        event.preventDefault();
    });

    viewport.addEventListener('pointermove', event => {
        if (!drag) {
            const button = event.target.closest('.studio-clip');
            if (button) button.dataset.hoverTool = hitMode(button, event);
            return;
        }
        if (event.pointerId !== drag.pointerId) return;
        if (!drag.edited && Math.hypot(event.clientX - drag.clientX, event.clientY - drag.clientY) < 2) return;
        const {clip, snapped} = applyEdit(drag, event);
        drag.edited = clip;
        viewport.classList.add('is-editing');
        positionClip(drag.button, clip);
        const sourceLane = rowById.get(drag.original.track_id);
        const lane = rowById.get(clip.track_id);
        drag.button.style.transform = lane ? `translateY(${lane.offsetTop - sourceLane.offsetTop}px)` : '';
        guide.hidden = snapped === null;
        if (snapped !== null) guide.style.left = px(LABEL_WIDTH + snapped * pixelsPerSecond);
        requestWaves();
    });

    function endDrag(event, cancelled) {
        if (!drag || drag.pointerId !== event.pointerId) return;
        const {original, edited, mode} = drag;
        const changed = edited && ['start', 'track_id', 'in_point', 'out_point', 'fade_in', 'fade_out'].some(field => (
            (edited[field] ?? 0) !== (original[field] ?? 0)
        ));
        restorePreview();
        drag = null;
        if (!cancelled && changed) {
            const label = mode === 'move' ? 'Move clip' : mode.startsWith('trim') ? 'Trim clip' : 'Change clip fade';
            commit(project.clips.map(clip => clip.id === original.id ? edited : clip), label);
        } else requestWaves();
    }

    viewport.addEventListener('pointerup', event => endDrag(event, false));
    viewport.addEventListener('pointercancel', event => endDrag(event, true));
    viewport.addEventListener('lostpointercapture', event => endDrag(event, true));

    viewport.addEventListener('click', event => {
        if (event.ctrlKey) return;
        const clip = event.target.closest('.studio-clip');
        if (clip) select(clip.dataset.clipId);
        else if (event.target.closest('.studio-ruler, .studio-track-lane') && !event.target.closest('.studio-track-label, .studio-caption-block')) seek(viewTime(event.clientX));
    });

    viewport.addEventListener('scroll', () => {
        if (!rulerFrame) rulerFrame = requestAnimationFrame(() => {
            rulerFrame = 0;
            drawRuler();
        });
        requestWaves();
    }, {passive: true});

    const zoomPercent = byId('studio-zoom-percent');
    const minZoom = Number(zoom.min);
    const maxZoom = Number(zoom.max);
    const centerOffset = () => (viewport.clientWidth + LABEL_WIDTH) / 2;

    function gestureAvailable() {
        return project && activeStudio() && contextMenu.hidden
            && !byId('studio-active-project')?.inert
            && !document.querySelector('dialog[open], #preflight-overlay.visible');
    }

    const zoomAvailable = () => !drag && gestureAvailable();

    function gestureOffset(x, y) {
        const left = viewport.getBoundingClientRect().left + viewport.clientLeft;
        const offset = x - left;
        return offset >= LABEL_WIDTH && offset < viewport.clientWidth
            && viewport.contains(document.elementFromPoint(x, y)) ? offset : null;
    }

    function applyZoom(value, offset = centerOffset(), fit = false) {
        const time = Math.max(0, (viewport.scrollLeft + offset - LABEL_WIDTH) / pixelsPerSecond);
        zoomLevel = clamp(value, minZoom, maxZoom);
        zoom.value = String(zoomLevel);
        const percent = `${Math.round(zoomLevel * 100)}%`;
        zoom.setAttribute('aria-valuetext', percent);
        zoomPercent.textContent = percent;
        updateScale();
        sizeStage();
        viewport.scrollLeft = fit ? 0 : time * pixelsPerSecond + LABEL_WIDTH - offset;
        for (const clip of project?.clips || []) {
            const node = clipNodes.get(clip.id);
            if (!node || !clip.automation?.length) continue;
            node.querySelector('.studio-automation')?.remove();
            drawAutomation(node, clip);
        }
        drawRuler();
        requestWaves();
    }

    function fitZoom() {
        gestureZoom = null;
        applyZoom(1, centerOffset(), true);
    }

    function resetView() {
        if (drag) {
            const {pointerId} = drag;
            endDrag({pointerId}, true);
            if (viewport.hasPointerCapture(pointerId)) viewport.releasePointerCapture(pointerId);
        }
        dismissContextMenu();
        pendingPlacement = null;
        chosenTrack = null;
        select(null);
        resetRange();
        if (exactPlayhead) exactPlayhead.value = project ? playheadTime.toFixed(4) : '';
        fitZoom();
        viewport.scrollTop = 0;
    }

    function stepZoom(factor) {
        gestureZoom = null;
        applyZoom(zoomLevel * factor);
    }

    function queueGestureZoom(factor, offset) {
        if (gestureZoom) {
            gestureZoom.level = clamp(gestureZoom.level * factor, minZoom, maxZoom);
            gestureZoom.offset = offset;
            return;
        }
        const queued = {level: clamp(zoomLevel * factor, minZoom, maxZoom), offset};
        gestureZoom = queued;
        requestAnimationFrame(() => {
            if (gestureZoom !== queued) return;
            gestureZoom = null;
            if (zoomAvailable() && queued.level !== zoomLevel) applyZoom(queued.level, queued.offset);
        });
    }

    function nativeGesture(kind, x, y, delta) {
        if (!gestureAvailable()) return;
        if (kind === 'inspect') {
            const clip = document.elementFromPoint(x, y)?.closest('.studio-clip');
            if (!clip || !viewport.contains(clip) || (drag && (drag.edited || drag.button !== clip))) return;
            if (drag) {
                const {pointerId} = drag;
                endDrag({pointerId}, true);
                if (viewport.hasPointerCapture(pointerId)) viewport.releasePointerCapture(pointerId);
            }
            select(clip.dataset.clipId);
            window.aemStudioLayout.openPanel('inspector', true);
            return;
        }
        if (drag) return;
        const offset = gestureOffset(x, y);
        if (offset === null) return;
        if (kind === 'magnify' && Number.isFinite(delta)) {
            queueGestureZoom(clamp(1 + delta, 0.5, 2), offset);
        } else if (kind === 'smart') {
            gestureZoom = null;
            if (zoomLevel > 1.01) fitZoom();
            else applyZoom(2, offset);
        }
    }

    function wheelPixels(event) {
        return event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? viewport.clientHeight : 1);
    }

    viewport.addEventListener('wheel', event => {
        const wantsZoom = !event.metaKey && (event.altKey || (event.ctrlKey && !window.aemNativeTimelineGestures));
        if (wantsZoom && event.deltaY && zoomAvailable()) {
            const offset = gestureOffset(event.clientX, event.clientY);
            if (offset === null) return;
            event.preventDefault();
            queueGestureZoom(Math.exp(clamp(-wheelPixels(event) * 0.005, -0.55, 0.55)), offset);
        } else if (event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey
                && event.deltaX === 0 && viewport.scrollWidth > viewport.clientWidth) {
            event.preventDefault();
            viewport.scrollLeft += wheelPixels(event);
        }
    }, {passive: false});

    // Safari can host the frontend without the AppKit shell.
    if (!window.aemNativeTimelineGestures) {
        let scale = null;
        viewport.addEventListener('gesturestart', event => {
            if (!zoomAvailable() || gestureOffset(event.clientX, event.clientY) === null) return;
            event.preventDefault();
            scale = 1;
        }, {passive: false});
        viewport.addEventListener('gesturechange', event => {
            if (scale === null || !zoomAvailable() || !(event.scale > 0)) return;
            event.preventDefault();
            const offset = gestureOffset(event.clientX, event.clientY);
            if (offset !== null) queueGestureZoom(event.scale / scale, offset);
            scale = event.scale;
        }, {passive: false});
        viewport.addEventListener('gestureend', () => { scale = null; });
    }

    zoom.addEventListener('input', () => {
        gestureZoom = null;
        applyZoom(Number(zoom.value));
    });
    byId('studio-zoom-out').addEventListener('click', () => stepZoom(0.8));
    byId('studio-zoom-in').addEventListener('click', () => stepZoom(1.25));
    byId('studio-zoom-fit').addEventListener('click', fitZoom);
    viewport.addEventListener('keydown', event => {
        if (event.defaultPrevented || event.isComposing || event.metaKey || event.altKey || event.ctrlKey
                || !zoomAvailable() || Object.values(shortcuts).includes(keyFor(event))) return;
        if (event.key === '+') stepZoom(1.25);
        else if (event.key === '-') stepZoom(0.8);
        else if (event.key === '0') fitZoom();
        else return;
        event.preventDefault();
    });
    byId('studio-split')?.addEventListener('click', split);
    byId('studio-stop')?.addEventListener('click', () => { shuttleRate = 0; });
    new ResizeObserver(() => {
        if (!viewport.clientWidth) return;
        updateScale();
        drawLayout();
    }).observe(viewport);

    function adjustedAutomation(clip, sourceFrom, sourceTo) {
        if (!Array.isArray(clip.automation) || !clip.automation.length) return clip.automation;
        const points = [...clip.automation].sort((a, b) => a.time - b.time);
        const from = sourceFrom - clip.in_point;
        const to = sourceTo - clip.in_point;
        function valueAt(time) {
            if (time <= points[0].time) return points[0].db;
            const index = points.findIndex(point => point.time >= time);
            if (index < 0) return points.at(-1).db;
            const left = points[index - 1];
            const right = points[index];
            return left.db + (right.db - left.db) * (time - left.time) / (right.time - left.time);
        }
        const keep = points.filter(point => point.time >= from && point.time <= to)
            .map(point => ({...point, time: roundTime(point.time - from)}));
        if (from > points[0].time && from < points.at(-1).time && keep[0]?.time !== 0) {
            keep.unshift({time: 0, db: valueAt(from)});
        }
        const length = roundTime(to - from);
        if (to > points[0].time && to < points.at(-1).time && keep.at(-1)?.time !== length) {
            keep.push({time: length, db: valueAt(to)});
        }
        return keep.length ? keep : [{time: 0, db: valueAt(from)}];
    }

    function requestWaves() {
        if (drawFrame) return;
        drawFrame = requestAnimationFrame(() => {
            drawFrame = 0;
            if (!viewport.clientWidth || !viewport.clientHeight) return;
            const rect = viewport.getBoundingClientRect();
            const width = viewport.clientWidth;
            const height = viewport.clientHeight;
            const segments = [];
            const samples = project?.clips || [];
            let budget = Math.max(1400, width * 8);
            // Cap samples by the visible area, independently of the duration or zoomable stage width.
            for (const stored of samples) {
                if (budget <= 0) break;
                const clip = drag?.original.id === stored.id && drag.edited ? drag.edited : stored;
                const asset = assetById.get(clip.asset_id);
                const peaks = asset?.peaks;
                const node = clipNodes.get(clip.id);
                if (!node || !peaks?.length || !asset.duration || asset.available === false) continue;
                const bounds = node.getBoundingClientRect();
                const x = bounds.left - rect.left;
                const y = bounds.top - rect.top + 17;
                const waveHeight = Math.max(1, bounds.height - 19);
                if (y > height || y + waveHeight < 0 || x + bounds.width < LABEL_WIDTH || x > width) continue;
                const low = Math.max(LABEL_WIDTH + 1, x + 3);
                const high = Math.min(width, x + bounds.width - 3);
                if (high <= low) continue;
                const step = Math.max(2, (high - low) / budget);
                const midpoint = y + waveHeight / 2;
                for (let horizontal = low; horizontal < high; horizontal += step) {
                    const relative = (horizontal - x) / bounds.width;
                    const next = (horizontal + step - x) / bounds.width;
                    const point = (clip.in_point + relative * clipLength(clip)) / asset.duration;
                    const nextPoint = (clip.in_point + next * clipLength(clip)) / asset.duration;
                    const start = clamp(Math.floor(point * peaks.length), 0, peaks.length - 1);
                    const finish = clamp(Math.ceil(nextPoint * peaks.length), start + 1, peaks.length);
                    let max = 0;
                    for (let index = start; index < finish; index++) max = Math.max(max, peaks[index]);
                    const amplitude = Math.max(1, clamp(max, 0, 1) * waveHeight * 0.45);
                    segments.push(horizontal - 0.5, midpoint - amplitude, horizontal - 0.5, midpoint + amplitude);
                    budget--;
                }
            }
            waves.draw(width, height, segments);
        });
    }

    function makeWavePainter(host) {
        let canvas = make('canvas', 'studio-waveform-canvas');
        host.append(canvas);
        let gl, buffer, program, position, scale;
        let fallback;
        const setFallback = () => {
            const fresh = make('canvas', 'studio-waveform-canvas');
            canvas.replaceWith(fresh);
            canvas = fresh;
            gl = null;
            fallback = canvas.getContext('2d');
            host.dataset.renderer = 'canvas2d';
        };
        try {
            gl = canvas.getContext('webgl', {alpha: true, antialias: false, powerPreference: 'high-performance'});
            if (!gl) {
                setFallback();
            } else {
                const shader = (type, source) => {
                    const object = gl.createShader(type);
                    gl.shaderSource(object, source);
                    gl.compileShader(object);
                    if (!gl.getShaderParameter(object, gl.COMPILE_STATUS)) throw new Error('Waveform shader compilation unavailable');
                    return object;
                };
                program = gl.createProgram();
                gl.attachShader(program, shader(gl.VERTEX_SHADER,
                    'attribute vec2 a; uniform vec2 s; void main(){gl_Position=vec4(a.x*2.0/s.x-1.0,1.0-a.y*2.0/s.y,0.0,1.0);}'));
                gl.attachShader(program, shader(gl.FRAGMENT_SHADER,
                    'precision mediump float; void main(){gl_FragColor=vec4(0.47,0.90,0.99,0.95);}'));
                gl.linkProgram(program);
                if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('Waveform shader link unavailable');
                position = gl.getAttribLocation(program, 'a');
                scale = gl.getUniformLocation(program, 's');
                buffer = gl.createBuffer();
                gl.clearColor(0, 0, 0, 0);
                host.dataset.renderer = 'webgl';
                canvas.addEventListener('webglcontextlost', () => {
                    setFallback();
                    requestWaves();
                }, {once: true});
            }
        } catch {
            setFallback();
        }
        return {
            draw(width, height, segments) {
                const ratio = Math.min(devicePixelRatio || 1, 2);
                const rasterWidth = Math.round(width * ratio);
                const rasterHeight = Math.round(height * ratio);
                if (canvas.width !== rasterWidth || canvas.height !== rasterHeight) {
                    canvas.width = rasterWidth;
                    canvas.height = rasterHeight;
                    canvas.style.width = px(width);
                    canvas.style.height = px(height);
                }
                if (gl) {
                    gl.viewport(0, 0, rasterWidth, rasterHeight);
                    gl.clear(gl.COLOR_BUFFER_BIT);
                    if (!segments.length) return;
                    gl.useProgram(program);
                    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
                    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(segments), gl.DYNAMIC_DRAW);
                    gl.enableVertexAttribArray(position);
                    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
                    gl.uniform2f(scale, width, height);
                    gl.drawArrays(gl.LINES, 0, segments.length / 2);
                } else if (fallback) {
                    fallback.setTransform(ratio, 0, 0, ratio, 0, 0);
                    fallback.clearRect(0, 0, width, height);
                    fallback.strokeStyle = '#78e6fc';
                    fallback.beginPath();
                    for (let i = 0; i < segments.length; i += 4) {
                        fallback.moveTo(segments[i], segments[i + 1]);
                        fallback.lineTo(segments[i + 2], segments[i + 3]);
                    }
                    fallback.stroke();
                }
            },
        };
    }

    function keyFor(event) {
        const value = event.key === ' ' ? 'Space' : event.key?.length === 1 ? event.key.toUpperCase() : event.key;
        if (!value || ['Alt', 'AltGraph', 'Control', 'Meta', 'Shift', 'Dead', 'Unidentified'].includes(value)) return '';
        return [event.metaKey || event.ctrlKey ? 'Mod' : '', event.altKey ? 'Alt' : '', event.shiftKey ? 'Shift' : '', value]
            .filter(Boolean).join('+');
    }

    function activeStudio() {
        return byId('project-studio-panel')?.classList.contains('active');
    }

    function runTransport(action) {
        if (action === 'backward' || action === 'forward') {
            const sign = action === 'backward' ? -1 : 1;
            shuttleRate = Math.sign(shuttleRate) === sign ? sign * Math.min(4, Math.abs(shuttleRate) * 2) : sign;
            emit('transport', {action: 'shuttle', rate: shuttleRate});
        } else {
            shuttleRate = 0;
            emit('transport', {action});
        }
    }

    const actions = {
        toggle: () => runTransport('toggle'),
        backward: () => runTransport('backward'),
        pause: () => runTransport('pause'),
        forward: () => runTransport('forward'),
        split,
        cut: () => copyOrCut(true),
        copy: () => copyOrCut(false),
        paste: pasteClip,
        undo: () => emit('command', {action: 'undo'}),
        redo: () => emit('command', {action: 'redo'}),
        marker: () => emit('command', {action: 'marker'}),
    };
    document.addEventListener('keydown', event => {
        if (!activeStudio() || event.defaultPrevented || event.isComposing || event.repeat || !project) return;
        if (drag && event.key === 'Escape') {
            event.preventDefault();
            const {pointerId} = drag;
            endDrag({pointerId}, true);
            if (viewport.hasPointerCapture(pointerId)) viewport.releasePointerCapture(pointerId);
            return;
        }
        if (event.target.isContentEditable || event.target.closest?.('input, textarea, select, dialog[open]')) return;
        if (drag || document.querySelector('dialog[open]') || byId('studio-active-project')?.inert) return;
        if (event.key === ' ' && event.target.closest?.('button:not(.studio-clip), a, summary')) return;
        const timelineHidden = byId('studio-timeline-view')?.hidden;
        const focused = timelineHidden ? null : event.target.closest?.('.studio-clip');
        if (focused && !event.ctrlKey && !event.metaKey && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) {
            const clip = project.clips.find(item => item.id === focused.dataset.clipId);
            if (!clip) return;
            const direction = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1;
            const edited = {...clip};
            if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
                edited.start = roundTime(clamp(clip.start + direction * (event.shiftKey ? 1 : 0.1),
                    0, MAX_PROJECT_SECONDS - clipLength(clip)));
            } else {
                const trackIndex = project.tracks.findIndex(track => track.id === clip.track_id);
                const lane = project.tracks[trackIndex + direction];
                if (!lane) return;
                edited.track_id = lane.id;
            }
            event.preventDefault();
            commit(project.clips.map(item => item.id === clip.id ? edited : item), 'Move clip with keyboard', clip.id);
            return;
        }
        const key = keyFor(event);
        const action = Object.keys(actions).find(candidate => shortcuts[candidate] === key) ||
            (key === 'B' && shortcuts.split === DEFAULT_SHORTCUTS.split && !Object.values(shortcuts).includes('B') ? 'split' : null);
        if (!action || (timelineHidden && !['toggle', 'pause', 'backward', 'forward'].includes(action))) return;
        event.preventDefault();
        actions[action]();
    });

    const shortcutDialog = byId('studio-shortcuts');
    const fields = byId('studio-shortcuts-fields');

    function updateShortcutHints() {
        const targets = {
            palette: 'command-search-button', toggle: 'studio-play', split: 'studio-split',
            undo: 'studio-undo', redo: 'studio-redo', marker: 'studio-add-marker',
            cut: 'studio-clip-cut', copy: 'studio-clip-copy', paste: 'studio-clip-paste',
        };
        for (const [action, id] of Object.entries(targets)) {
            const key = shortcuts[action];
            const aliases = key.includes('Mod+') ? [key.replace('Mod+', 'Meta+'), key.replace('Mod+', 'Control+')] : [key];
            if (action === 'split' && key === DEFAULT_SHORTCUTS.split && !Object.values(shortcuts).includes('B')) aliases.push('B');
            byId(id)?.setAttribute('aria-keyshortcuts', aliases.join(' '));
        }
        const hint = byId('command-search-button')?.querySelector('kbd');
        if (hint) hint.textContent = shortcuts.palette.replace('Mod+', '⌘').replace('Shift+', '⇧').replace('Alt+', '⌥');
    }

    function saveShortcuts() {
        updateShortcutHints();
        try {
            localStorage.setItem(SHORTCUTS_KEY, JSON.stringify(shortcuts));
        } catch {
            emit('notice', {message: 'Shortcuts are available for this session only.'});
        }
    }

    function editShortcuts() {
        if (!shortcutDialog || !fields) return;
        const status = make('p', 'studio-shortcut-status');
        status.setAttribute('role', 'status');
        const rows = Object.keys(SHORTCUT_LABELS).map(action => {
            const label = make('label', 'studio-shortcut-field', SHORTCUT_LABELS[action]);
            const input = make('input', 'studio-shortcut-input');
            input.type = 'text';
            input.readOnly = true;
            input.value = shortcuts[action];
            input.setAttribute('aria-label', SHORTCUT_LABELS[action]);
            input.addEventListener('keydown', event => {
                if (event.key === 'Tab' || event.key === 'Escape') return;
                event.preventDefault();
                event.stopPropagation();
                const key = keyFor(event);
                if (!key) return;
                if (Object.entries(shortcuts).some(([other, bound]) => other !== action && key === bound)) {
                    status.textContent = `The ${key} shortcut is already assigned.`;
                    return;
                }
                shortcuts = {...shortcuts, [action]: key};
                input.value = key;
                status.textContent = `${SHORTCUT_LABELS[action]} uses ${key}.`;
                saveShortcuts();
            });
            label.append(input);
            return label;
        });
        fields.replaceChildren(...rows, status);
        if (!shortcutDialog.open) shortcutDialog.showModal();
        fields.querySelector('input')?.focus();
    }

    byId('studio-shortcuts-action')?.addEventListener('click', editShortcuts);
    byId('studio-shortcuts-reset')?.addEventListener('click', () => {
        shortcuts = {...DEFAULT_SHORTCUTS};
        saveShortcuts();
        editShortcuts();
    });

    function showStudio() {
        if (!activeStudio()) document.querySelector('[data-panel="project-studio-panel"]')?.click();
    }

    function commands() {
        const timelineCommands = Object.entries(actions).map(([action, run]) => ({
            label: `${SHORTCUT_LABELS[action]} · ${shortcuts[action]}`,
            keywords: `studio timeline ${action}`,
            run: () => {
                showStudio();
                run();
            },
        }));
        const toolbar = [...document.querySelectorAll('#project-studio [data-studio-action], #project-studio [data-studio-phase]')]
            .filter(node => node.textContent.trim() && !node.hidden && !node.matches(':disabled'));
        return [
            {label: 'Open Project Studio', keywords: 'edit timeline record mix export', run: showStudio},
            {label: 'Customize shortcuts', keywords: 'remap keyboard bindings', run: () => { showStudio(); editShortcuts(); }},
            ...timelineCommands,
            ...toolbar.map(node => ({
                label: node.getAttribute('aria-label') || node.textContent.trim(),
                keywords: 'studio workspace effect action',
                run: () => { showStudio(); node.click(); },
            })),
        ];
    }

    window.aemStudioTimeline = {
        setProject, setPlayhead, setSelection, split, commands, nativeGesture, reveal, resetView,
        matchesPaletteShortcut: event => keyFor(event) === shortcuts.palette,
        duration: () => duration,
        inspect: () => ({clipId: selectedId, time: playheadTime}),
        measurementRange() {
            const range = selectedRange();
            return range?.clip ? {start: range.start, end: range.end} : null;
        },
        renderer: () => surface.dataset.renderer,
    };
    updateShortcutHints();
    applyZoom(zoomLevel, 0, true);
    drawLayout();
})();
