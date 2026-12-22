(() => {
    'use strict';

    const el = id => document.getElementById(id);
    const tabs = [...document.querySelectorAll('.studio-view-tabs [role="tab"]')];
    if (!tabs.length) return;

    const viewport = el('studio-timeline');
    const search = el('studio-index-search');
    const type = el('studio-index-kind');
    const form = el('studio-measure-form');
    const measureStart = el('studio-measure-start');
    const measureEnd = el('studio-measure-end');
    const measureSubmit = el('studio-measure-submit');
    const measureStatus = el('studio-measure-status');
    const measureResult = el('studio-measure-result');
    const measureReport = el('studio-measure-report');
    const scenePrefix = 'Scene · ';
    const rate = 10_000; // Matches the precision fields in the Timeline.
    const measurementTolerance = 0.000001; // Range inputs round to microseconds before the server snaps to frames.
    const labels = {clip: 'Clip', marker: 'Marker', scene: 'Scene', gap: 'Gap', overlap: 'Overlap'};
    let active = tabs[0];
    let snapshot = {};
    let timelineScroll = {left: 0, top: 0};
    let activeScan = null;

    const make = (tag, className, text) => {
        const node = document.createElement(tag);
        node.className = className;
        if (text) node.textContent = text;
        return node;
    };
    const seconds = ticks => ticks / rate;

    function timeLabel(time) {
        const ticks = Math.round(time * rate);
        const minutes = Math.floor(ticks / (60 * rate));
        const whole = Math.floor(ticks / rate) % 60;
        return minutes + ':' + String(whole).padStart(2, '0') + '.' + String(ticks % rate).padStart(4, '0');
    }

    function choose(tab, focus = false) {
        if (tab !== active) {
            if (active === tabs[0]) {
                timelineScroll = {left: viewport.scrollLeft, top: viewport.scrollTop};
            }
            active = tab;
            if (tab.id !== "studio-view-analysis") window.aemStudioSpeakers?.pause();
            for (const candidate of tabs) {
                const shown = candidate === tab;
                candidate.setAttribute('aria-selected', String(shown));
                candidate.tabIndex = shown ? 0 : -1;
                el(candidate.getAttribute('aria-controls')).hidden = !shown;
            }
            el('studio-explore-revision').hidden = tab === tabs[0];
            if (tab === tabs[0]) viewport.scrollTo(timelineScroll);
            render();
        }
        if (focus) tab.focus({preventScroll: true});
    }

    for (const tab of tabs) tab.addEventListener('click', () => choose(tab));
    tabs[0].parentElement.addEventListener('keydown', event => {
        const index = tabs.indexOf(event.target);
        if (index < 0 || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        event.preventDefault();
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
            : (index + (event.key === 'ArrowLeft' ? -1 : 1) + tabs.length) % tabs.length;
        choose(tabs[next], true);
    });

    function reveal(entry) {
        choose(tabs[0]);
        window.aemStudioTimeline?.reveal(entry.time, entry.clipId, entry.markerIndex);
    }

    function row(entry) {
        const item = make('li', 'studio-explore-item');
        const button = make('button', 'studio-explore-row');
        const kind = make('span', 'studio-explore-kind', labels[entry.kind]);
        kind.dataset.kind = entry.kind;
        const text = make('span', 'studio-explore-text');
        text.append(make('strong', 'studio-explore-name', entry.name));
        if (entry.detail) text.append(make('span', 'studio-explore-detail', entry.detail));
        button.type = 'button';
        button.append(make('span', 'studio-explore-time', timeLabel(entry.time)), kind, text,
            make('span', 'studio-explore-goto', '›'));
        button.lastElementChild.setAttribute('aria-hidden', 'true');
        button.addEventListener('click', () => reveal(entry));
        item.append(button);
        if (typeof entry.end === 'number') {
            item.classList.add('studio-analysis-range');
            const measure = make('button', 'studio-button studio-analysis-measure', 'Measure');
            measure.type = 'button';
            measure.setAttribute('aria-label', 'Measure ' + labels[entry.kind].toLowerCase() +
                ' from ' + timeLabel(entry.time) + ' to ' + timeLabel(entry.end));
            measure.addEventListener('click', () => {
                setMeasurementRange(entry.time, entry.end, true);
                if (!measureSubmit.disabled) form.requestSubmit();
            });
            item.append(measure);
        }
        return item;
    }

    function renderIndex() {
        const {clips = [], markers = [], assets = [], tracks = []} = snapshot;
        const sourceById = new Map(assets.map(asset => [asset.id, asset]));
        const trackById = new Map(tracks.map(track => [track.id, track]));
        const entries = clips.map(clip => {
            const source = sourceById.get(clip.asset_id);
            const track = trackById.get(clip.track_id);
            const state = [track?.name || 'Unknown track'];
            if (track?.muted) state.push('Muted');
            if (!source || source.available === false) state.push('Offline');
            return {kind: 'clip', time: clip.start, name: source?.name || 'Missing source',
                detail: state.join(' · '), clipId: clip.id};
        });
        markers.forEach((marker, markerIndex) => {
            const scene = marker.label.startsWith(scenePrefix);
            entries.push({kind: scene ? 'scene' : 'marker', time: marker.time,
                name: scene ? marker.label.slice(scenePrefix.length) : marker.label,
                detail: marker.note, markerIndex});
        });
        const query = search.value.trim().toLocaleLowerCase();
        const results = entries.filter(entry => (type.value === 'all' || type.value === entry.kind)
            && [labels[entry.kind], entry.name, entry.detail, timeLabel(entry.time)]
                .some(value => value?.toLocaleLowerCase().includes(query)));
        results.sort((left, right) => left.time - right.time);
        el('studio-index-items').replaceChildren(...results.map(row));
        el('studio-index-count').textContent = !entries.length ? 'Add clips or markers to build the index.'
            : !results.length ? 'No matching clips or markers.' : (results.length + ' of ' + entries.length + ' items');
    }

    function coverage(project) {
        const {end = 0, clips = [], assets = [], tracks = []} = project;
        const last = Math.round(end * rate);
        const changes = new Map([[0, 0], [last, 0]]);
        const sources = new Map(assets.map(asset => [asset.id, asset]));
        const activeTracks = new Set(tracks.filter(track => !track.muted).map(track => track.id));
        const offline = new Set();
        const add = (point, adjustment) => changes.set(point, (changes.get(point) || 0) + adjustment);
        for (const clip of clips) {
            const source = sources.get(clip.asset_id);
            if (!source || source.available === false) {
                offline.add(clip.asset_id);
                continue;
            }
            if (!activeTracks.has(clip.track_id)) continue;
            add(Math.round(clip.start * rate), 1);
            add(Math.round((clip.start + clip.out_point - clip.in_point) * rate), -1);
        }
        const totals = {gap: 0, single: 0, overlap: 0};
        const intervals = [];
        let count = 0;
        let start = 0;
        for (const boundary of [...changes.keys()].sort((left, right) => left - right)) {
            if (boundary > start) {
                const kind = count === 0 ? 'gap' : count === 1 ? 'single' : 'overlap';
                const previous = intervals.at(-1);
                if (previous?.kind === kind) previous.end = boundary;
                else intervals.push({kind, start, end: boundary});
                totals[kind] += boundary - start;
            }
            count += changes.get(boundary);
            start = boundary;
        }
        return {last, intervals, totals, offline: offline.size};
    }

    function measurementStatus(message, tone = '') {
        measureStatus.textContent = message;
        measureStatus.dataset.tone = tone;
        measureStatus.classList.toggle('sr-only', tone === 'success');
        measureStatus.hidden = !message;
    }

    function updateMeasurementAvailability() {
        measureSubmit.disabled = !Number.isInteger(snapshot.revision) || !snapshot.end || snapshot.pending || Boolean(activeScan);
        measureSubmit.textContent = activeScan ? 'Measuring…' : 'Measure range';
        form.setAttribute('aria-busy', String(Boolean(activeScan)));
    }

    function clearMeasurement() {
        activeScan?.abort();
        activeScan = null;
        measureResult.hidden = true;
        const url = measureReport.getAttribute('href');
        if (url) {
            URL.revokeObjectURL(url);
            measureReport.removeAttribute('href');
        }
        measurementStatus(snapshot.pending ? 'Save the current changes to measure this revision.' : '');
        updateMeasurementAvailability();
    }

    function setMeasurementRange(start, end, focus = false) {
        measureStart.value = Number.isFinite(start) ? start.toFixed(6) : '';
        measureEnd.value = Number.isFinite(end) ? end.toFixed(6) : '';
        clearMeasurement();
        if (focus) measureStart.focus();
    }

    function showMeasurement(report) {
        const {interval, measurements, loudness_status: loudness} = report;
        const hertz = interval.sample_rate_hz;
        const count = measurements.clipped_sample_count;
        const metric = (value, unit, unavailable) => Number.isFinite(value)
            ? value.toFixed(2).replace(/^-/, '−') + ' ' + unit : unavailable;
        el('studio-measure-lufs').textContent = metric(measurements.integrated_loudness_lufs, 'LUFS', 'Unavailable');
        el('studio-measure-true-peak').textContent = metric(measurements.estimated_true_peak_dbtp, 'dBTP', 'No signal');
        const clipping = el('studio-measure-clipping');
        clipping.textContent = count.toLocaleString('en');
        clipping.dataset.clipped = String(count > 0);

        const note = el('studio-measure-loudness-note');
        note.textContent = loudness === 'too-short' ? 'Integrated loudness requires at least 0.4 seconds.'
            : loudness === 'below-gate' ? 'Signal below the integrated loudness gate.' : '';
        note.hidden = !note.textContent;
        const start = timeLabel(interval.start_frame / hertz);
        const end = timeLabel(interval.end_frame / hertz);
        el('studio-measure-provenance').textContent = 'Revision ' + report.revision + ' · ' + start + ' to ' + end;
        const frames = interval.start_frame.toLocaleString('en') + ' to ' + interval.end_frame.toLocaleString('en');
        el('studio-measure-method').textContent = hertz.toLocaleString('en') + ' Hz · ' + measurements.channels +
            ' channels · Frames ' + frames + ' (end exclusive) · ' + measurements.true_peak_method;
        measureReport.href = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2) + '\n'], {type: 'application/json'}));
        measureReport.download = 'AudioEnhancerMAX-r' + report.revision + '-' +
            interval.start_frame + '-' + interval.end_frame + '.measurements.json';
        measureResult.hidden = false;
        measurementStatus('Measurements ready for revision ' + report.revision + '.', 'success');
    }

    async function measureSelection(event) {
        event.preventDefault();
        if (measureSubmit.disabled) return;
        clearMeasurement();
        const start = measureStart.valueAsNumber;
        const end = measureEnd.valueAsNumber;
        if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start || end > snapshot.end + measurementTolerance) {
            measurementStatus('Choose a range between 0 and ' + snapshot.end.toFixed(6) + ' seconds.', 'error');
            return;
        }
        if (end - start > 60 + measurementTolerance) {
            measurementStatus('Shorten the range to 60 seconds or less.', 'error');
            return;
        }
        const {id, revision} = snapshot;
        const scan = new AbortController();
        activeScan = scan;
        updateMeasurementAvailability();
        measurementStatus('Measuring the saved mix for revision ' + revision + '…');
        try {
            const response = await fetch('/api/studio/projects/' + encodeURIComponent(id) + '/selection-measurements', {
                method: 'POST', cache: 'no-store', mode: 'same-origin', redirect: 'error', signal: scan.signal,
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({revision, start_seconds: start, end_seconds: end}),
            });
            const report = await response.json();
            if (activeScan !== scan) return;
            if (!response.ok) throw new Error(typeof report.detail === 'string'
                ? report.detail : 'Studio could not measure this range.');
            if (report.project_id !== id || report.revision !== revision) {
                throw new Error('The saved project changed. Open the latest revision and try again.');
            }
            showMeasurement(report);
        } catch (error) {
            if (activeScan === scan) measurementStatus(error.message || 'Studio could not measure this range.', 'error');
        } finally {
            if (activeScan === scan) {
                activeScan = null;
                updateMeasurementAvailability();
            }
        }
    }

    form.addEventListener('submit', measureSelection);
    for (const input of [measureStart, measureEnd]) input.addEventListener('input', clearMeasurement);
    el('studio-measure-from-timeline').addEventListener('click', () => {
        const range = window.aemStudioTimeline?.measurementRange();
        if (range) setMeasurementRange(range.start, range.end, true);
        else measurementStatus('Select a clip or set In and Out in Timeline first.');
    });

    function renderAnalysis() {
        const {last, intervals, totals, offline} = coverage(snapshot);
        el('studio-analysis-span').textContent = timeLabel(seconds(last));
        el('studio-analysis-gaps').textContent = timeLabel(seconds(totals.gap));
        el('studio-analysis-overlaps').textContent = timeLabel(seconds(totals.overlap));
        el('studio-analysis-offline').textContent = String(offline);
        el('studio-analysis-figure').hidden = !last;
        el('studio-analysis-end').textContent = timeLabel(seconds(last));
        const segments = intervals.map(({kind, start, end}) => {
            const span = make('span', 'studio-coverage-part');
            span.dataset.coverage = kind;
            span.style.flexGrow = String(end - start);
            return span;
        });
        el('studio-analysis-plot').replaceChildren(...segments);
        const review = intervals.filter(interval => interval.kind !== 'single');
        el('studio-analysis-status').textContent = !last ? 'Add a clip or marker to analyse project timing.'
            : !review.length ? 'No gaps or overlapping clips in this span.'
            : review.length + (review.length === 1 ? ' range to inspect.' : ' ranges to inspect.');
        el('studio-analysis-ranges').replaceChildren(...review.map(({kind, start, end}) => row({
            kind, time: seconds(start), end: seconds(end), name: 'To ' + timeLabel(seconds(end)),
            detail: timeLabel(seconds(end - start)) + ' duration',
        })));
    }

    function render() {
        if (active.id === 'studio-view-index') renderIndex();
        if (active.id === 'studio-view-analysis') renderAnalysis();
    }

    search.addEventListener('input', renderIndex);
    type.addEventListener('change', renderIndex);

    window.aemStudioExplore = {
        setProject(project, pending) {
            const next = {id: project?.id, revision: project?.revision, end: window.aemStudioTimeline?.duration() || 0,
                clips: project?.clips, markers: project?.markers, assets: project?.assets, tracks: project?.tracks, pending};
            if (Object.entries(next).every(([key, value]) => value === snapshot[key])) return;
            const switched = next.id !== snapshot.id;
            const invalidated = switched || next.revision !== snapshot.revision || next.pending !== snapshot.pending
                || next.assets !== snapshot.assets;
            if (switched) {
                search.value = '';
                type.value = 'all';
                timelineScroll = {left: 0, top: 0};
            }
            const initialized = !snapshot.end && next.end;
            snapshot = next;
            window.aemStudioSpeakers?.setProject(project, pending);
            if (switched || initialized) {
                setMeasurementRange(next.end ? 0 : null, next.end ? Math.min(next.end, 60) : null);
            } else if (invalidated) clearMeasurement();
            el('studio-explore-revision').textContent = pending ? 'Working changes'
                : Number.isInteger(next.revision) ? 'Revision ' + next.revision : '';
            render();
        },
    };
})();
