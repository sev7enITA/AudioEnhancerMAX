(() => {
    'use strict';
    const el = id => document.getElementById('studio-speaker-' + id);
    const form = el('form');
    if (!form) return;
    const player = el('player');
    const colours = ['#6bd4ff', '#f4ab69', '#aabaff', '#a5dc8e', '#e9a1d0'];
    const status = text => { el('status').textContent = text; };
    let project, report, pending, scan, selection, selectedToken;
    let decisions = [];
    let transcripts = new Map();
    let requestGeneration = 0;

    function make(tag, label) {
        const node = document.createElement(tag);
        if (label) node.textContent = label;
        return node;
    }

    function button(label, action) {
        const node = make('button', label);
        node.className = 'studio-button';
        node.type = 'button';
        node.addEventListener('click', action);
        return node;
    }

    function resetAudio() {
        player.pause();
        player.removeAttribute('src');
        player.load();
        selectedToken = null;
        selection = null;
    }

    function clear() {
        requestGeneration++;
        scan?.abort();
        scan = null;
        report = null;
        decisions = [];
        transcripts = new Map();
        resetAudio();
        el('result').hidden = true;
        status('');
    }

    function base() {
        const claim = report.claim;
        return '/api/studio/projects/' + encodeURIComponent(claim.project_id) +
            '/speaker-analysis/' + encodeURIComponent(claim.id) + '/';
    }

    async function request(url, options = {}) {
        const response = await fetch(url, {mode: 'same-origin', cache: 'no-store', redirect: 'error', ...options});
        if (response.status === 204) return null;
        const value = await response.json();
        if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail : 'Speaker analysis unavailable.');
        return value;
    }

    function json(method, value) {
        return {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(value)};
    }

    function play(token, range) {
        const current = player.currentTime || 0;
        selection = range || null;
        const start = range ? range[0] : current;
        if (selectedToken !== token) {
            selectedToken = token;
            player.src = base() + encodeURIComponent(token) + '.wav';
        }
        player.currentTime = start;
        el('playback').textContent = token === 'source' ? 'Source preview' :
            'Solo · ' + (report.claim.voices.findIndex(v => v.id === token) + 1);
        player.play().catch(() => { status('Press Play in the audio controls to start this preview.'); });
    }

    player.addEventListener('timeupdate', () => {
        for (const cursor of el('lanes').querySelectorAll('.studio-speaker-cursor')) {
            cursor.style.left = (player.duration > 0 ? player.currentTime / player.duration * 100 : 0) + '%';
        }
        if (selection && player.currentTime >= selection[1]) {
            player.pause();
            selection = null;
        }
    });
    player.addEventListener('error', () => {
        if (selectedToken) status('The saved audio preview is unavailable.');
    });

    function lane(title, peaks, regions, voiceIndex) {
        const node = make('div');
        node.className = 'studio-speaker-lane';
        const wave = make('div');
        wave.className = 'studio-speaker-wave';
        const chart = make('canvas');
        const cursor = make('span');
        cursor.className = 'studio-speaker-cursor';
        cursor.setAttribute('aria-hidden', 'true');
        wave.append(chart, cursor);
        chart.width = 960;
        chart.height = 76;
        chart.setAttribute('aria-hidden', 'true');
        const context = chart.getContext('2d');
        const interval = report.claim.interval;
        const width = interval.end_frame - interval.start_frame;
        for (const region of regions) {
            const start = (region.start_frame - interval.start_frame) / width * chart.width;
            const size = (region.end_frame - region.start_frame) / width * chart.width;
            const speakerIndex = report.claim.voices.findIndex(v => v.speaker === region.speakers[0]);
            const colour = region.speakers.length > 1 ? '#ffe078' : colours[speakerIndex % colours.length];
            context.fillStyle = colour + '35';
            context.fillRect(start, 0, size, chart.height);
        }
        context.strokeStyle = colours[voiceIndex % colours.length];
        context.beginPath();
        peaks.forEach((value, i) => {
            const x = (i + 0.5) * chart.width / peaks.length;
            const height = Math.min(1, value) * chart.height / 2;
            context.moveTo(x, chart.height / 2 - height);
            context.lineTo(x, chart.height / 2 + height);
        });
        context.stroke();
        const header = make('div');
        header.className = 'studio-speaker-lane-head';
        header.append(make('strong', title));
        node.append(header, wave);
        return {node, header};
    }

    async function decide(voice, action, profile_id) {
        if (action === 'enroll' && !window.confirm('I have permission to enroll this voice as a local acoustic profile.')) return;
        const generation = requestGeneration;
        try {
            const response = await request(base() + encodeURIComponent(voice.id) + '/decision',
                json('POST', {revision: report.claim.revision, action, profile_id}));
            if (generation !== requestGeneration) return;
            decisions = [...decisions.filter(item => item.claim.voice_id !== voice.id), response];
            render();
            await loadProfiles();
        } catch (error) {
            if (generation === requestGeneration) status(error.message);
        }
    }

    async function transcribe(voice, control) {
        const generation = requestGeneration;
        control.disabled = true;
        status('Transcribing this Solo locally…');
        try {
            const receipt = await request(base() + encodeURIComponent(voice.id) + '/transcript',
                json('POST', {revision: report.claim.revision}));
            if (generation !== requestGeneration) return;
            transcripts.set(voice.id, receipt);
            render();
        } catch (error) {
            if (generation === requestGeneration) status(error.message);
        } finally {
            control.disabled = false;
        }
    }

    function transcriptPanel(receipt, voice, interval) {
        const panel = make('details');
        panel.open = true;
        panel.append(make('summary', 'Transcript · review required'));
        if (!receipt.claim.utterances.length) panel.append(make('p', 'No supported words were transcribed for this Solo.'));
        const relative = frame => (frame - interval.start_frame) / interval.sample_rate_hz;
        for (const utterance of receipt.claim.utterances) {
            const row = make('p', (utterance.start_frame / interval.sample_rate_hz).toFixed(2) + ' s · ' + utterance.text + ' ');
            row.append(button('Listen', () => play(voice.id, [relative(utterance.start_frame), relative(utterance.end_frame)])));
            panel.append(row);
        }
        return panel;
    }

    function render() {
        const {voices, regions, interval, source_peaks, revision} = report.claim;
        const laneRoot = el('lanes');
        const source = lane('Source waveform', source_peaks, regions.filter(r => r.speakers.length), 0);
        source.header.append(button('Listen to source', () => play('source')));
        laneRoot.replaceChildren(source.node);
        const names = new Map(voices.map(({speaker}, i) => [speaker, 'Voice ' + (i + 1)]));
        voices.forEach((voice, i) => {
            const track = lane(names.get(voice.speaker), voice.peaks, regions.filter(r => r.speakers.includes(voice.speaker)), i);
            track.header.append(button('Solo', () => play(voice.id)));
            track.header.firstElementChild.style.color = colours[i % colours.length];
            const decision = decisions.find(item => item.claim.voice_id === voice.id);
            if (decision) track.header.append(make('span', 'Profile ' + decision.claim.profile_id));
            else {
                if (voice.profile_candidate) {
                    const {profile_id, similarity} = voice.profile_candidate;
                    track.header.append(button('Confirm candidate ' + profile_id.slice(0, 8) + ' · ' + similarity,
                        () => decide(voice, 'confirm', profile_id)));
                }
                if (voice.can_enroll) track.header.append(button('Enroll local profile', () => decide(voice, 'enroll')));
            }
            if (voice.evidence_fingerprint) {
                const fingerprint = make('span', 'Evidence ID ' + voice.evidence_fingerprint.slice(0, 12));
                fingerprint.title = voice.evidence_fingerprint;
                track.header.append(fingerprint);
                const receipt = transcripts.get(voice.id);
                if (receipt) track.node.append(transcriptPanel(receipt, voice, interval));
                else {
                    const control = button('Transcribe Solo', () => transcribe(voice, control));
                    track.header.append(control);
                }
            }
            laneRoot.append(track.node);
        });
        const seconds = frame => (frame / interval.sample_rate_hz).toFixed(3);
        el('intervals').replaceChildren(...regions.map(region => {
            const row = make('li');
            const description = region.speakers.map(s => names.get(s)).join(' + ') || 'No diarized speech';
            const separation = region.separation.status.replaceAll('-', ' ');
            const reason = region.screening.reason.replaceAll('-', ' ');
            row.append(make('strong', seconds(region.start_frame) + ' to ' + seconds(region.end_frame) + ' s · ' + description));
            row.append(make('span', ' · ' + separation + ' · F18 indeterminate (' + reason + ')'));
            const scored = (region.screening.windows || []).filter(w => Number.isFinite(w.raw_bona_fide_logit));
            if (scored.length) {
                const details = make('details');
                details.append(make('summary', 'Raw F18 scores'));
                const baseTime = region.start_frame / interval.sample_rate_hz;
                for (const window of scored) {
                    const time = (baseTime + window.start_seconds).toFixed(3) + ' to ' +
                        (baseTime + window.end_seconds).toFixed(3) + ' s';
                    details.append(make('p', time + ' · logit ' + window.raw_bona_fide_logit.toFixed(3)));
                }
                row.append(details);
            }
            const bounds = [region.start_frame, region.end_frame].map(
                frame => (frame - interval.start_frame) / interval.sample_rate_hz);
            row.append(button('Hear interval', () => play('source', bounds)));
            if (region.separation.status !== 'unresolved') {
                for (const voice of voices.filter(v => region.speakers.includes(v.speaker))) {
                    row.append(button('Solo ' + names.get(voice.speaker), () => play(voice.id, bounds)));
                }
            }
            return row;
        }));
        const originalLabelCount = report.claim.label_attribution?.labels.length ?? voices.length;
        const consolidated = originalLabelCount - voices.length;
        status('Revision ' + revision + ' · ' + voices.length + ' voices' +
            (consolidated > 0 ? ' · ' + consolidated + ' duplicate labels consolidated' : '') + ' · signed local audit');
        el('result').hidden = false;
    }

    function updateAvailability() {
        el('run').disabled = Boolean(scan || pending || !project || !el('source').value);
    }

    function rangeForSource() {
        const asset = project?.assets.find(item => item.id === el('source').value);
        el('start').value = '0';
        el('end').value = asset ? (Math.floor(Math.min(asset.duration, 60) * 1000) / 1000).toFixed(3) : '';
    }

    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (el('run').disabled) return;
        clear();
        const abort = new AbortController();
        const revision = project.revision;
        const id = project.id;
        scan = abort;
        updateAvailability();
        status('Analysing locally…');
        try {
            const options = json('POST', {revision, asset_id: el('source').value,
                start_seconds: el('start').valueAsNumber, end_seconds: el('end').valueAsNumber,
                speaker_count: el('count').valueAsNumber || null, language: el('language').value,
                screen: el('screen').checked, suggest_profiles: el('match').checked});
            const result = await request('/api/studio/projects/' + encodeURIComponent(id) + '/speaker-analysis',
                {...options, signal: abort.signal});
            if (scan !== abort || result.claim.project_id !== id || result.claim.revision !== revision) return;
            report = result;
            render();
        } catch (error) {
            if (scan === abort) status(error.message);
        } finally {
            if (scan === abort) {
                scan = null;
                updateAvailability();
            }
        }
    });

    el('source').addEventListener('change', rangeForSource);
    form.addEventListener('change', () => { clear(); updateAvailability(); });
    el('label-captions').addEventListener('click', async () => {
        if (!report || pending) return;
        pending = true;
        const button = el('label-captions');
        button.disabled = true;
        try {
            const result = await window.aemStudioLabelCaptions(base() + 'caption-labels', report.claim.revision);
            status(`${result.assigned} source subtitles now have suggested speaker labels. Review them before dubbing.`);
        } catch (error) {
            status(error.message);
        } finally {
            pending = false;
            button.disabled = false;
        }
    });
    el('report').addEventListener('click', () => {
        if (!report) return;
        const link = make('a');
        link.href = URL.createObjectURL(new Blob([JSON.stringify({analysis: report, decisions, transcripts: [...transcripts.values()]}, null, 2)], {type: 'application/json'}));
        link.download = 'speaker-analysis-' + report.claim.id + '.json';
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    });

    async function loadProfiles() {
        if (!el('profiles').open) return;
        const list = el('profile-list');
        try {
            const {profiles} = await request('/api/studio/speaker-profiles');
            list.replaceChildren(...profiles.map(id => {
                const item = make('li', id);
                item.append(button('Delete profile', async () => {
                    if (!window.confirm('Delete this acoustic template from this Mac?')) return;
                    try {
                        await request('/api/studio/speaker-profiles/' + encodeURIComponent(id), {method: 'DELETE'});
                        await loadProfiles();
                    } catch (error) { status(error.message); }
                }));
                return item;
            }));
            if (!profiles.length) list.append(make('li', 'No enrolled profiles.'));
        } catch (error) { list.replaceChildren(make('li', error.message)); }
    }
    el('profiles').addEventListener('toggle', loadProfiles);

    document.addEventListener('aem:panel', event => {
        if (event.detail.panel !== 'project-studio-panel') player.pause();
    });
    window.aemStudioSpeakers = {
        pause: () => player.pause(),
        setProject(next, isPending) {
            const switched = project?.id !== next?.id;
            const changed = switched || project?.revision !== next?.revision || Boolean(pending) !== Boolean(isPending);
            const assetsChanged = project?.assets !== next?.assets;
            project = next;
            pending = isPending;
            if (changed) clear();
            if (switched || assetsChanged) {
                const previous = el('source').value;
                const options = (next?.assets || []).filter(asset => !asset.offline).map(asset => {
                    const option = make('option', asset.name);
                    option.value = asset.id;
                    return option;
                });
                el('source').replaceChildren(...options);
                if (!switched && options.some(option => option.value === previous)) el('source').value = previous;
                else rangeForSource();
            }
            updateAvailability();
        },
    };
})();
