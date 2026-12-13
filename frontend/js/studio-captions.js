(() => {
    window.aemStudioCaptions = ({read, apply, seek, request, runJob, flush, perform, location, token, tell}) => {
        const byId = id => document.getElementById(`studio-caption-${id}`);
        const panel = byId('panel');
        const select = byId('select');
        const form = byId('form');
        const preview = byId('preview');
        let returnToFinding;
        let selectedKey;
        let editorSignature;
        let previewSignature;
        let listSignature;
        let generating = false;
        let dirty = false;
        let checking = false;
        let checked;
        let shownFindings = 0;
        const findingLabels = {
            outside_media:'Ends after timeline media',
            cue_overlap:'Overlaps another subtitle',
            fast_reading:'High reading speed',
            cue_rounded:'Duration increased to 1 ms',
            vtt_word_timing_lost:'WebVTT will export cue timing only',
            needs_review:'Needs review',
        };
        const cjk = /[\u2e80-\u9fff\uf900-\ufaff\u{20000}-\u{323af}]/u;
        const spacing = (left, right, language) => ['zh', 'ja'].includes(language?.split('-')[0]) &&
            cjk.test(Array.from(left).at(-1)) && cjk.test(Array.from(right)[0]) ? '' : ' ';
        const wordsText = (words, language) => words.map((word, i) =>
            (i ? spacing(words[i - 1].text, word.text, language) : '') + word.text).join('');
        const key = cue => `${cue.id}:${cue.clip_id || ''}`;
        const formatTime = time => time.toFixed(3);
        const snapshot = () => read().project?.caption_timeline || [];
        const selected = () => snapshot().find(cue => key(cue) === selectedKey);
        const source = cue => read().project?.captions.find(item => item.id === cue?.id);
        const stamp = (value, label) => {
            const field = document.createElement('input');
            field.type = 'number';
            field.step = 'any';
            field.min = '0';
            field.max = '7200';
            field.required = true;
            field.value = value;
            field.setAttribute('aria-label', label);
            return field;
        };

        function drawEditor(cue) {
            const original = source(cue);
            byId('editor').hidden = !original;
            if (!original) {
                editorSignature = undefined;
                return;
            }
            const signature = JSON.stringify([key(cue), original]);
            if (editorSignature === signature) return;
            editorSignature = signature;
            dirty = false;
            const asset = read().project.assets.find(item => item.id === original.asset_id);
            const origin = {whisper:'Local Whisper', srt:'Imported SRT', vtt:'Imported WebVTT', manual:'Manual'}[original.origin];
            const details = [original.engine || origin, original.language?.toUpperCase(), asset ? `Source time · ${asset.name}` : 'Project time',
                original.words.length ? 'Timed words' : 'Cue timing only', original.edited ? 'Edited' : '',
                original.speaker, original.reviewed ? (original.reviewed_at ? `Cue reviewed · ${original.reviewed_at}` : 'Cue reviewed') : 'Needs review',
                original.source_sha256 && `SHA-256 ${original.source_sha256.slice(0, 12)}…`];
            byId('provenance').textContent = details.filter(Boolean).join(' · ');
            byId('provenance').title = original.source_sha256 || '';
            byId('start').value = original.start;
            byId('end').value = original.end;
            byId('text').value = original.text;
            byId('text-label').hidden = Boolean(original.words.length);
            byId('review').textContent = original.reviewed ? 'Reopen review' : 'Mark reviewed';
            byId('review').disabled = byId('split').disabled = byId('merge').disabled = false;
            const words = original.words.map((word, index) => {
                const row = document.createElement('div');
                row.className = 'studio-caption-word';
                const text = document.createElement('input');
                text.value = word.text;
                text.maxLength = 160;
                text.setAttribute('aria-label', `Word ${index + 1}`);
                row.append(text, stamp(word.start, `Word ${index + 1} start (s)`), stamp(word.end, `Word ${index + 1} end (s)`));
                return row;
            });
            byId('words').replaceChildren(...words);
            byId('word-heading').hidden = !words.length;
            byId('discard').hidden = true;
            byId('remove').disabled = false;
        }

        function refresh() {
            const {project, clip} = read();
            const cues = snapshot();
            const unreviewed = cues.filter(cue => !cue.reviewed).length;
            const untimed = cues.filter(cue => !cue.words.length).length;
            byId('count').textContent = project?.caption_sync_pending ? '· Updating timeline…' :
                cues.length ? `· ${cues.length} on timeline · ${unreviewed} to review · ${untimed} cue-only` : '';
            byId('generate').disabled = generating || !clip || Boolean(project?.captions.some(cue => cue.asset_id === clip.asset_id && cue.origin === 'whisper'));
            byId('import').disabled = !project;
            const signature = JSON.stringify(cues.map(cue => [key(cue), cue.start, cue.text]));
            if (signature !== listSignature) {
                listSignature = signature;
                select.replaceChildren(new Option('Choose a subtitle', ''), ...cues.map(cue =>
                    new Option(`${formatTime(cue.start)} s · ${cue.text.slice(0, 90)}`, key(cue))));
            }
            if (!selected()) {
                const matching = cues.find(cue => cue.id === selectedKey?.split(':')[0]);
                selectedKey = matching ? key(matching) : undefined;
            }
            select.value = selectedKey || '';
            drawEditor(selected());
            drawPreview(read().playhead);
            refreshPreflight();
        }

        function drawPreview(time) {
            const active = [];
            for (const cue of read().project?.caption_sync_pending ? [] : snapshot()) {
                if (cue.start > time) break;
                if (time < cue.end) active.push([cue, cue.words.findIndex(word => word.start <= time && time < word.end)]);
            }
            const signature = JSON.stringify(active.map(([cue, word]) => [key(cue), cue.text, word]));
            if (signature === previewSignature) return;
            previewSignature = signature;
            preview.hidden = !active.length;
            preview.replaceChildren(...active.map(([cue, current]) => {
                const line = document.createElement('div');
                if (!cue.words.length) line.textContent = cue.text;
                else cue.words.forEach((word, index) => {
                    const span = document.createElement('span');
                    span.textContent = word.text;
                    if (index === current) span.classList.add('is-spoken');
                    if (index) line.append(spacing(cue.words[index - 1].text, word.text, cue.language));
                    line.append(span);
                });
                return line;
            }));
        }

        function choose(value, {edit = false, finding} = {}) {
            if (dirty && value !== selectedKey) {
                select.value = selectedKey || '';
                throw new Error('Save or discard this subtitle draft before opening another.');
            }
            selectedKey = value;
            window.aemStudioLayout.openPanel('captions');
            refresh();
            const cue = selected();
            if (!cue) return;
            seek(cue.start);
            if (edit) {
                returnToFinding = finding;
                const textField = byId('words').querySelector('input') || byId('text');
                textField.focus();
            }
        }

        async function append(cues, label, replacing = false) {
            const {project} = read();
            if (!cues.length) throw new Error('No speech was found in the selected source.');
            const kept = replacing ? project.captions.filter(cue =>
                cue.asset_id !== cues[0].asset_id || !['srt', 'vtt'].includes(cue.origin)) : project.captions;
            if (kept.length + cues.length > 5000) throw new Error('A project can contain up to 5,000 subtitles.');
            selectedKey = `${cues[0].id}:`;
            await apply([...kept, ...cues], label);
            const first = snapshot().find(item => item.id === cues[0].id);
            if (first) choose(key(first));
        }

        async function generate() {
            const {project, clip} = read();
            if (generating || !clip) return;
            generating = true;
            refresh();
            try {
                const result = await runJob('captions', clip.asset_id);
                const current = read().project;
                if (!result || current?.id !== project.id) return;
                if (current.captions.some(cue => cue.asset_id === clip.asset_id && cue.origin === 'whisper')) return;
                await append(result.captions, 'Generated local subtitles');
            } finally {
                generating = false;
                refresh();
            }
        }

        function replace(original, replacements, label) {
            const {project} = read();
            selectedKey = replacements[0] ? key({...selected(), id:replacements[0].id}) : undefined;
            return apply(project.captions.flatMap(cue => cue.id === original.id ? replacements : [cue]), label);
        }

        function commit(event) {
            event.preventDefault();
            const original = source(selected());
            if (!original) return;
            const start = byId('start').valueAsNumber;
            const end = byId('end').valueAsNumber;
            const words = [...byId('words').children].map(row => {
                const [text, start, end] = row.querySelectorAll('input');
                return {text:text.value.trim(), start:start.valueAsNumber, end:end.valueAsNumber};
            }).filter(word => word.text);
            const text = original.words.length ? wordsText(words, original.language) : byId('text').value.trim();
            const {project} = read();
            const bound = project.assets.find(asset => asset.id === original.asset_id)?.duration ?? 7200;
            if (!text || text.length > 2000 || end <= start || end > bound + 1 / 48000 || words.some((word, i) =>
                word.start < start || word.end > end || word.end <= word.start || (i && word.start < words[i - 1].start))) {
                throw new Error('Enter subtitle text and ordered word times within the subtitle and its source.');
            }
            if (JSON.stringify([start, end, text, words]) === JSON.stringify([original.start, original.end, original.text,
                original.words.map(({text, start, end}) => ({text, start, end}))])) {
                byId('review').disabled = byId('split').disabled = byId('merge').disabled = false;
                dirty = false;
                byId('discard').hidden = true;
                byId('remove').disabled = false;
                refreshPreflight();
                return;
            }
            return replace(original, [{...original, start, end, text, words, edited:true, reviewed:false}], 'Edited subtitle');
        }

        function split() {
            const cue = selected();
            const original = source(cue);
            if (!original) return;
            const clip = read().project.clips.find(item => item.id === cue.clip_id);
            const offset = clip ? clip.start - clip.in_point : 0;
            const time = read().playhead - offset;
            const draft = {...original, edited:true, reviewed:false};
            if (!original.words.length) {
                const cursor = byId('text').selectionStart;
                const leftText = original.text.slice(0, cursor).trim();
                const rightText = original.text.slice(cursor).trim();
                if (!leftText || !rightText || time <= original.start || time >= original.end) {
                    throw new Error('Place the text cursor and playhead where you want to split.');
                }
                return replace(original, [
                    {...draft, text:leftText, end:time},
                    {...draft, id:token(), text:rightText, start:time},
                ], 'Split subtitle');
            }
            if (time <= original.start || time >= original.end) throw new Error('Place the playhead inside the subtitle.');
            let boundary, splitIndex, leftEnd = original.start;
            for (let index = 1; index < original.words.length; index += 1) {
                leftEnd = Math.max(leftEnd, original.words[index - 1].end);
                const rightStart = original.words[index].start;
                if (leftEnd > rightStart) continue;
                const candidate = Math.max(leftEnd, Math.min(time, rightStart));
                if (boundary === undefined || Math.abs(candidate - time) < Math.abs(boundary - time)) {
                    boundary = candidate;
                    splitIndex = index;
                }
            }
            if (boundary === undefined) throw new Error('Adjust overlapping word times before splitting this subtitle.');
            const left = original.words.slice(0, splitIndex), right = original.words.slice(splitIndex);
            return replace(original, [
                {...draft, end:boundary, text:wordsText(left, original.language), words:left},
                {...draft, id:token(), start:boundary, text:wordsText(right, original.language), words:right},
            ], 'Split subtitle');
        }

        function merge() {
            const first = source(selected());
            if (!first) return;
            const ordered = read().project.captions.filter(cue => cue.asset_id === first.asset_id)
                .sort((left, right) => left.start - right.start || left.end - right.end);
            const next = ordered[ordered.indexOf(first) + 1];
            if (!next || next.origin !== first.origin || next.source_sha256 !== first.source_sha256 ||
                Boolean(next.words.length) !== Boolean(first.words.length) || first.end > next.start) {
                throw new Error('Choose a subtitle followed by a non-overlapping cue from the same transcription or import.');
            }
            const words = [...first.words, ...next.words];
            const text = words.length ? wordsText(words, first.language) : `${first.text}\n${next.text}`;
            if (words.length > 256 || text.length > 2000) throw new Error('These subtitles are too long to merge.');
            return apply(read().project.captions.filter(cue => cue.id !== next.id).map(cue => cue.id === first.id ?
                {...first, end:next.end, text, words, edited:true, reviewed:false} : cue), 'Merged subtitles');
        }

        function matchesCheck(result) {
            const {project, conflict} = read();
            return Boolean(result && project && !conflict && !project.caption_sync_pending &&
                result.project_id === project.id && result.project_revision === project.revision &&
                result.format === byId('format').value);
        }

        function statusText(message) {
            for (const id of ['check-summary', 'export-status']) {
                const status = byId(id);
                if (status.textContent !== message) status.textContent = message;
            }
        }

        function refreshPreflight() {
            const {project, conflict} = read();
            const current = matchesCheck(checked) && !dirty;
            byId('check').disabled = !project || checking || dirty || conflict;
            byId('export').disabled = byId('report').disabled = !current || !checked.cue_count;
            byId('show-findings').hidden = !checked;
            const stale = Boolean(checked && !current);
            byId('preflight').dataset.stale = String(stale);
            byId('previous-results').hidden = !stale;
            byId('format-help').textContent = byId('format').value === 'srt' ?
                'SRT exports start and end times for each subtitle.' :
                'WebVTT keeps word timing when it can be represented. The report lists any downgrade.';
            if (!checked) {
                statusText(dirty ? 'Save or discard the draft before checking.' : 'Run the offline check before downloading subtitles.');
                return;
            }
            if (!current) {
                const message = dirty ? 'Save or discard the draft, then check again.' : 'Run the check again before exporting.';
                statusText(`Previous results · revision ${checked.project_revision} · ${checked.format.toUpperCase()}. ${message}`);
                return;
            }
            const anomalies = checked.findings.filter(finding => finding.codes.some(code => code !== 'needs_review')).length;
            const summary = checked.cue_count ?
                `${checked.cue_count} subtitles · ${anomalies} with anomalies · ${checked.counts.needs_review} to review` :
                'No visible subtitles to export';
            statusText(`Revision ${checked.project_revision} · ${checked.format.toUpperCase()} · ${summary}`);
        }

        function appendFindings() {
            if (!checked) return;
            const findings = checked.findings.slice(shownFindings, shownFindings + 50);
            for (const finding of findings) {
                const row = document.createElement('li');
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'studio-button';
                button.textContent = `${formatTime(finding.start_ms / 1000)} s · ${finding.text.slice(0, 100)}`;
                button.onclick = () => perform(() => {
                    const value = key({id:finding.cue_id, clip_id:finding.clip_id});
                    if (!snapshot().some(cue => key(cue) === value)) {
                        throw new Error('This subtitle is no longer visible at that placement. Check the current revision.');
                    }
                    choose(value, {edit:true, finding:button});
                });
                const labels = finding.codes.map(code => code === 'fast_reading' ?
                    `${findingLabels[code]} (${finding.characters_per_second} chars/s)` : findingLabels[code]);
                row.append(button, document.createTextNode(` · ${labels.join(' · ')}`));
                byId('findings').append(row);
            }
            shownFindings += findings.length;
            byId('next-findings').hidden = shownFindings >= checked.findings.length;
        }

        async function runPreflight() {
            checking = true;
            refreshPreflight();
            try {
                await flush();
                const {project} = read();
                const fmt = byId('format').value;
                const result = await request(`${location()}/captions/${fmt}?revision=${project.revision}&preflight=true`);
                if (!matchesCheck(result) || dirty) return;
                checked = result;
                shownFindings = 0;
                byId('preflight').hidden = false;
                byId('findings').replaceChildren();
                returnToFinding = undefined;
                appendFindings();
            } finally {
                checking = false;
                refreshPreflight();
            }
        }

        async function download(report) {
            if (dirty) throw new Error('Save the subtitle edits before exporting.');
            await flush();
            const {project} = read();
            if (!matchesCheck(checked) || dirty) throw new Error('Run the export check for this revision and format.');
            const result = checked;
            const fmt = byId('format').value;
            const url = `${location()}/captions/${fmt}?revision=${project.revision}`;
            const response = await fetch(report ? `${url}&report=true` : url, {cache:'no-store'});
            if (!response.ok) throw new Error((await response.json()).detail || 'Could not export subtitles.');
            const blob = report ? new Blob([JSON.stringify(await response.json(), null, 2)], {type:'application/json'}) : await response.blob();
            if (checked !== result || !matchesCheck(result) || dirty) throw new Error('The subtitle check changed. Check the current revision before downloading.');
            const link = document.createElement('a');
            link.href = URL.createObjectURL(blob);
            link.download = `AudioEnhancerMAX-r${project.revision}.${fmt}${report ? '.report.json' : ''}`;
            link.click();
            const downgraded = Number(response.headers.get('X-Subtitle-Timing-Downgraded'));
            if (!report && downgraded) tell(`${downgraded} VTT cues exported with cue timing only. See the revision report.`);
            setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        }

        byId('generate').onclick = () => perform(generate);
        byId('check').onclick = () => perform(runPreflight);
        byId('format').onchange = refreshPreflight;
        byId('open-export').onclick = () => window.aemStudioLayout.openPanel('export', true);
        byId('show-findings').onclick = () => {
            window.aemStudioLayout.openPanel('captions', true);
            byId('findings').querySelector('button')?.focus();
        };
        byId('discard').onclick = () => {
            editorSignature = undefined;
            refresh();
            (byId('words').querySelector('input') || byId('text')).focus();
        };
        panel.addEventListener('keydown', event => {
            if (event.key !== 'Escape' || !form.contains(event.target) || !returnToFinding?.isConnected) return;
            event.preventDefault();
            returnToFinding.focus();
        });
        byId('next-findings').onclick = appendFindings;
        byId('export').onclick = () => perform(() => download(false));
        byId('report').onclick = () => perform(() => download(true));
        byId('import').onclick = () => byId('file').click();
        byId('file').onchange = event => perform(async () => {
            const file = event.target.files[0];
            event.target.value = '';
            if (!file) return;
            const {project, clip} = read();
            const attached = byId('anchor').value === 'source';
            const replacing = byId('import-mode').value === 'replace';
            if (attached && !clip) throw new Error('Select an audio clip before importing at source times.');
            const data = new FormData();
            data.set('file', file);
            const result = await request(`${location()}/captions/import${attached ? `?asset_id=${clip.asset_id}` : ''}`, data);
            if (read().project?.id === project.id) await append(result.captions,
                replacing ? 'Replaced imported subtitles' : `Imported ${file.name.toLowerCase().endsWith('.vtt') ? 'WebVTT' : 'SRT'} subtitles`, replacing);
        });
        select.onchange = () => perform(() => choose(select.value));
        form.onsubmit = event => {
            event.preventDefault();
            perform(() => commit(event));
        };
        form.oninput = () => {
            dirty = true;
            byId('discard').hidden = false;
            byId('remove').disabled = true;
            refreshPreflight();
            byId('review').disabled = byId('split').disabled = byId('merge').disabled = true;
        };
        byId('review').onclick = () => perform(() => {
            const original = source(selected());
            if (original) return replace(original, [{...original, reviewed:!original.reviewed}], original.reviewed ? 'Reopened subtitle review' : 'Reviewed subtitle');
        });
        byId('split').onclick = () => perform(split);
        byId('merge').onclick = () => perform(merge);
        byId('remove').onclick = () => perform(() => {
            const original = source(selected());
            if (original) return replace(original, [], 'Deleted subtitle');
        });
        document.addEventListener('aem-studio-caption', event => perform(() => choose(event.detail.key, {edit:event.detail.edit})));
        return {refresh, drawPreview, hasDraft: () => dirty, reset: () => {
            selectedKey = undefined;
            returnToFinding = undefined;
            editorSignature = undefined;
            dirty = false;
            checked = undefined;
            shownFindings = 0;
            byId('preflight').hidden = true;
            byId('previous-results').hidden = true;
            byId('findings').replaceChildren();
            byId('next-findings').hidden = true;
        }};
    };
})();
