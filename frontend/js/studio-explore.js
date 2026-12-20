(() => {
    'use strict';

    const el = id => document.getElementById(id);
    const tabs = [...document.querySelectorAll('.studio-view-tabs [role="tab"]')];
    if (!tabs.length) return;

    const viewport = el('studio-timeline');
    const search = el('studio-index-search');
    const type = el('studio-index-kind');
    const scenePrefix = 'Scene · ';
    const rate = 10_000; // Matches the precision fields in the Timeline.
    const labels = {clip: 'Clip', marker: 'Marker', scene: 'Scene', gap: 'Gap', overlap: 'Overlap'};
    let active = tabs[0];
    let snapshot = {};
    let timelineScroll = {left: 0, top: 0};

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
            kind, time: seconds(start), name: 'To ' + timeLabel(seconds(end)),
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
            if (next.id !== snapshot.id) {
                search.value = '';
                type.value = 'all';
                timelineScroll = {left: 0, top: 0};
            }
            snapshot = next;
            el('studio-explore-revision').textContent = pending ? 'Working changes'
                : Number.isInteger(next.revision) ? 'Revision ' + next.revision : '';
            render();
        },
    };
})();
