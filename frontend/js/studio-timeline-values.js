window.aemStudioTimelineValues = ({context, flush, request, apply, perform, tell}) => {
    const el = id => document.getElementById(id);
    const review = el('studio-timeline-values');
    const form = el('studio-timeline-values-form');
    const file = el('studio-timeline-values-file');
    const csvSettings = el('studio-timeline-csv-settings');
    const csvRegion = el('studio-timeline-csv-region');
    const csvDateOrder = el('studio-timeline-csv-date-order');
    const csvConfirm = el('studio-timeline-csv-confirm');
    const csvExample = el('studio-timeline-csv-example');
    const previewButton = el('studio-timeline-values-preview');
    const applyButton = el('studio-timeline-values-apply');
    const recoverButton = el('studio-timeline-values-recover');
    const recoveryReview = el('studio-timeline-values-recovery');
    const recoveryFields = el('studio-timeline-recovery-fields');
    const closeReview = review.querySelector('form[method=dialog] button');
    const reviewStatus = el('studio-timeline-values-status');
    const reviewResult = el('studio-timeline-values-result');
    const audit = el('studio-timeline-audit');
    const revisions = el('studio-timeline-audit-revisions');
    const older = el('studio-timeline-audit-older');
    const download = el('studio-timeline-audit-download');
    const auditStatus = el('studio-timeline-audit-status');
    const auditResult = el('studio-timeline-audit-result');
    const auditDateOrder = el('studio-timeline-audit-date-order');
    const regions = {
        'en-US': ['United States', '.', 'mdy'],
        'en-GB': ['United Kingdom', '.', 'dmy'],
        'it-IT': ['Italy', ',', 'dmy'],
        'de-DE': ['Germany', ',', 'dmy'],
        'fr-FR': ['France', ',', 'dmy'],
        'es-ES': ['Spain', ',', 'dmy'],
        'en-CA': ['Canada', '.', 'ymd'],
        'ja-JP': ['Japan', '.', 'ymd'],
    };
    const preferenceKey = 'aem.studio.timeline-format';
    const dateOrders = new Set(['dmy', 'mdy', 'ymd']);
    const fields = {
        bpm: 'BPM', muted: 'Muted', track_id: 'Track', start: 'Start (s)', in_point: 'Source in (s)',
        out_point: 'Source out (s)', fade_in: 'Fade in (s)', fade_out: 'Fade out (s)', time: 'Time (s)',
        gain_db: 'Gain (dB)', ratio: 'Compressor ratio', threshold_db: 'Threshold (dBFS)',
        eq_hz: 'EQ (Hz)', effects_bypass: 'Bypass effects', automation: 'Gain automation',
    };
    const recoveryReasons = {
        'both-changed': 'Edited in Studio and in the file.',
        removed: 'This item was removed from Studio.',
        'marker-identity': 'The marker list changed since the file was exported.',
        'marker-review': 'The marker was found in the changed list. Confirm the value to use.',
        'source-changed': 'This clip now uses a different source.',
        'target-track-missing': 'The track from the file is unavailable.',
    };
    let reviewRun = 0;
    let reviewed = null;
    let recoveryChoices = {};
    let auditRun = 0;
    let auditProject;
    let cursor = null;
    for (const [region, [country]] of Object.entries(regions)) {
        csvRegion.add(new Option(country + ' (' + region + ')', region));
    }

    function fileFormat() {
        return file.files[0]?.name.split('.').at(-1).toLowerCase();
    }

    function preferences() {
        let saved;
        try {
            saved = JSON.parse(localStorage.getItem(preferenceKey));
        } catch {
            // The import flow can still be used with storage unavailable.
        }
        const languages = navigator.languages?.length ? navigator.languages : [navigator.language];
        const detected = languages.find(language => Object.hasOwn(regions, language)) ||
            Object.keys(regions).find(region => languages.some(language => language?.split('-')[0] === region.split('-')[0]));
        const region = Object.hasOwn(regions, saved?.region) ? saved.region : (detected || 'en-US');
        return {region, order: dateOrders.has(saved?.order) ? saved.order : regions[region][2]};
    }

    function savePreference(region, order) {
        try {
            localStorage.setItem(preferenceKey, JSON.stringify({region, order}));
        } catch {
            // The selected format still applies to the current operation.
        }
    }

    function orderedDate(isoDate, order) {
        const [year, month, day] = isoDate.split('-');
        if (order === 'mdy') return [month, day, year].join('/');
        if (order === 'dmy') return [day, month, year].join('/');
        return isoDate;
    }

    function updateCSVExample() {
        const separator = regions[csvRegion.value][1];
        csvExample.textContent = 'Decimal separator ' + (separator === ',' ? 'comma' : 'point') +
            ' (1' + separator + '25). Date example ' + orderedDate('2026-04-13', csvDateOrder.value) + '.';
    }

    function syncCSV() {
        const enabled = fileFormat() === 'csv';
        csvSettings.hidden = !enabled;
        previewButton.disabled = recoverButton.disabled = enabled && !csvConfirm.checked;
    }

    function resetCSV() {
        const {region, order} = preferences();
        csvRegion.value = region;
        csvDateOrder.value = order;
        csvConfirm.checked = false;
        updateCSVExample();
        clearReview();
    }

    function auditTime(timestamp) {
        const date = new Date(timestamp);
        if (!Number.isFinite(date.getTime())) return timestamp;
        const iso = date.toISOString();
        return orderedDate(iso.slice(0, 10), auditDateOrder.value) + ' ' + iso.slice(11, 19) + ' UTC';
    }

    function node(tag, value) {
        const element = document.createElement(tag);
        if (value !== undefined) element.textContent = value;
        return element;
    }

    function status(target, message, error = false) {
        target.textContent = message;
        target.toggleAttribute('data-error', error);
    }

    function savedContext() {
        const project = context();
        if (!project) throw new Error('Open a Studio project first.');
        return project;
    }

    function sameContext(project) {
        const current = context();
        return current?.url === project.url && current.revision === project.revision;
    }

    function fieldValue(cell, value, absent) {
        const text = absent ? 'Not present' : JSON.stringify(value);
        if (text && text.length > 150) {
            const details = node('details');
            details.append(node('summary', 'Show value'), node('pre', JSON.stringify(value, null, 2)));
            cell.append(details);
        } else {
            cell.textContent = text;
        }
    }

    function fieldName(name) {
        return fields[name] || name.replaceAll('_', ' ');
    }

    function itemName(change) {
        const entity = change.entity.charAt(0).toUpperCase() + change.entity.slice(1);
        return change.entity === 'project' ? entity : entity + ' ' + change.id;
    }

    function fieldTable(destination, entries, title, labels, renderRow) {
        destination.replaceChildren();
        if (!entries.length) return;
        const table = node('table');
        table.className = 'studio-timeline-diff-table';
        table.setAttribute('aria-label', title);
        const headers = table.createTHead().insertRow();
        for (const label of labels) {
            const heading = node('th', label);
            heading.scope = 'col';
            headers.append(heading);
        }
        const body = table.createTBody();
        const scroll = node('div');
        scroll.className = 'studio-timeline-diff-scroll';
        scroll.append(table);
        destination.append(scroll);

        const pageSize = 40;
        let offset = 0;
        const pager = node('div');
        pager.className = 'studio-timeline-diff-pager';
        const prev = node('button', 'Previous fields');
        const next = node('button', 'Next fields');
        for (const button of [prev, next]) {
            button.type = 'button';
            button.className = 'studio-button';
        }
        const range = node('span');
        range.setAttribute('aria-live', 'polite');
        function renderPage() {
            const stop = Math.min(offset + pageSize, entries.length);
            body.replaceChildren(...entries.slice(offset, stop).map(renderRow));
            scroll.scrollTop = 0;
            prev.disabled = offset === 0;
            next.disabled = stop === entries.length;
            range.textContent = 'Fields ' + (offset + 1) + ' to ' + stop + ' of ' + entries.length;
        }
        prev.addEventListener('click', () => { offset -= pageSize; renderPage(); });
        next.addEventListener('click', () => { offset += pageSize; renderPage(); });
        if (entries.length > pageSize) {
            pager.append(prev, range, next);
            destination.append(pager);
        }
        renderPage();
    }

    function changesTable(destination, changes, title) {
        fieldTable(destination, changes, title, ['Item', 'Field', 'Before', 'After'], change => {
            const row = node('tr');
            row.append(node('td', itemName(change)), node('td', fieldName(change.field)));
            fieldValue(row.insertCell(), change.before, change.operation === 'added');
            fieldValue(row.insertCell(), change.after, change.operation === 'removed');
            return row;
        });
    }

    function recoveryTable(evidence) {
        const disputed = new Set(evidence.conflicts.map(entry => entry.key));
        const entries = [...evidence.conflicts, ...evidence.proposals];
        el('studio-timeline-recovery-context').textContent =
            'File based on r' + evidence.base_revision + ' · Current r' + evidence.current_revision;
        recoveryReview.hidden = false;
        fieldTable(recoveryFields, entries, 'Original, current and file values', ['Field', 'Original', 'Current', 'File', 'Decision'], entry => {
            const row = node('tr');
            const intro = row.insertCell();
            const needsChoice = disputed.has(entry.key);
            intro.append(node('strong', fieldName(entry.field)), node('small', itemName(entry)));
            if (needsChoice) {
                const warning = node('small', entry.can_use_file ? 'Conflict' : 'Current only');
                warning.className = 'studio-timeline-recovery-conflict';
                intro.append(warning);
                if (recoveryReasons[entry.reason]) intro.append(node('small', recoveryReasons[entry.reason]));
            }
            for (const [label, value, absent] of [
                ['Original', entry.base, false], ['Current', entry.current, entry.reason === 'removed'],
                ['File', entry.incoming, false],
            ]) {
                const cell = row.insertCell();
                cell.dataset.recoveryValue = label;
                fieldValue(cell, value, absent);
            }
            const select = node('select');
            select.dataset.recoveryKey = entry.key;
            select.setAttribute('aria-label', 'Decision for ' + itemName(entry) + ' · ' + fieldName(entry.field));
            if (needsChoice) select.add(new Option('Choose…', ''));
            select.add(new Option('Keep current', 'current'));
            if (entry.can_use_file) select.add(new Option('Use file', 'file'));
            select.value = recoveryChoices[entry.key] ?? entry.choice ?? (needsChoice ? '' : 'file');
            select.addEventListener('change', () => {
                if (select.value) recoveryChoices[entry.key] = select.value;
                else delete recoveryChoices[entry.key];
                reviewed = null;
                applyButton.disabled = true;
                status(reviewStatus, 'Choices changed. Preview recovery again before applying.');
            });
            row.insertCell().append(select);
            return row;
        });
    }

    async function exportValues(format) {
        const opening = savedContext();
        await flush();
        const project = savedContext();
        if (project.url !== opening.url) throw new Error('The active project changed. Select it again before exporting.');
        const response = await fetch(project.url + '/timeline-values?revision=' + project.revision + '&format=' + format,
            {cache:'no-store', mode:'same-origin', redirect:'error'});
        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(typeof error.detail === 'string' ? error.detail : 'Studio could not export the timeline values.');
        }
        const blob = URL.createObjectURL(await response.blob());
        const anchor = node('a');
        anchor.href = blob;
        anchor.download = 'Studio-timeline-r' + project.revision + '.' + format;
        document.body.append(anchor);
        anchor.click();
        anchor.remove();
        setTimeout(() => URL.revokeObjectURL(blob), 30000);
        tell('Exported timeline values for revision ' + project.revision + '.');
    }

    function clearRecovery() {
        recoveryChoices = {};
        recoveryReview.hidden = true;
        recoveryFields.replaceChildren();
        recoverButton.textContent = 'Recover outdated file';
        recoverButton.hidden = true;
        previewButton.hidden = false;
    }

    function clearReview() {
        reviewRun += 1;
        reviewed = null;
        applyButton.disabled = true;
        csvSettings.disabled = file.disabled = closeReview.disabled = false;
        syncCSV();
        reviewResult.hidden = true;
        el('studio-timeline-values-changes').replaceChildren();
        clearRecovery();
        status(reviewStatus, '');
    }

    async function reviewFile({commit = false, recover = false} = {}) {
        const input = file.files[0];
        if (!input || (commit && !reviewed)) return;
        const format = fileFormat();
        if (format === 'csv' && !csvConfirm.checked) return;
        const csvLocale = format === 'csv' ? {region: csvRegion.value, order: csvDateOrder.value} : null;
        if (!['csv', 'json'].includes(format)) {
            status(reviewStatus, 'Choose a .csv or .json file.', true);
            return;
        }
        const confirmed = reviewed;
        const recovery = commit ? confirmed.recovery : recover;
        const choices = commit ? confirmed.choices : {...recoveryChoices};
        const opening = savedContext();
        const run = ++reviewRun;
        const current = () => review.open && run === reviewRun && file.files[0] === input;
        if (!recovery) clearRecovery();
        previewButton.disabled = recoverButton.disabled = applyButton.disabled = file.disabled = true;
        csvSettings.disabled = true;
        for (const select of recoveryFields.querySelectorAll('select')) select.disabled = true;
        closeReview.disabled = commit;
        reviewed = null;
        reviewResult.hidden = true;
        status(reviewStatus, commit ? 'Saving the reviewed values locally…' :
            recovery ? 'Comparing the file, its saved base and the current revision…' : 'Comparing with the saved revision…');
        try {
            await flush();
            if (!current()) return;
            const project = savedContext();
            if (project.url !== opening.url || (commit && !sameContext(confirmed.project))) {
                throw new Error('The active revision changed. Preview the intended values again.');
            }
            const body = new FormData();
            body.set('revision', project.revision);
            body.set('format', format);
            body.set('file', input);
            if (csvLocale) {
                body.set('csv_region', csvLocale.region);
                body.set('date_order', csvLocale.order);
            }
            const url = project.url + (recovery ? '/timeline-values-recovery' : '/timeline-values');
            if (recovery && Object.keys(choices).length) body.set('resolutions', JSON.stringify(choices));
            if (commit) body.set('preview_sha256', confirmed.evidence.review_sha256);
            const response = commit ? await apply(url, body) : await request(url, body);
            if (!current() || (!commit && !sameContext(project))) return;
            const evidence = commit ? response.timeline_values_evidence : response;
            const count = evidence.changes.length;
            el('studio-timeline-values-context').textContent =
                format.toUpperCase() + ' · ' + input.name + ' · Base r' + evidence.base_revision +
                (commit ? ' · Saved as r' + evidence.output_revision : '');
            reviewResult.hidden = !count || (recovery && !commit && !evidence.ready);
            changesTable(el('studio-timeline-values-changes'), evidence.changes, 'Before and after by field');
            if (commit) {
                clearRecovery();
                status(reviewStatus, 'Saved revision ' + evidence.output_revision + '. One Undo reverses this import.');
            } else if (recovery) {
                previewButton.hidden = true;
                recoverButton.hidden = false;
                recoverButton.textContent = 'Preview recovery';
                recoveryTable(evidence);
                if (evidence.ready) {
                    reviewed = {project, evidence, recovery, choices};
                    applyButton.disabled = false;
                    status(reviewStatus, count === 1 ? '1 field is ready to change.' : count + ' fields are ready to change.');
                } else {
                    const open = evidence.conflicts.filter(conflict => !conflict.choice).length;
                    const message = evidence.validation_error ||
                        (open ? open + (open === 1 ? ' conflict needs a decision.' : ' conflicts need decisions.') :
                            'The reviewed choices preserve the current timeline.');
                    status(reviewStatus, message, Boolean(evidence.validation_error));
                }
            } else if (count) {
                reviewed = {project, evidence, recovery, choices};
                applyButton.disabled = false;
                status(reviewStatus, count === 1 ? '1 field will change.' : count + ' fields will change.');
            } else {
                status(reviewStatus, 'The file matches the saved timeline. No values will change.');
            }
        } catch (error) {
            if (current()) {
                status(reviewStatus, error.message, true);
                if (!commit && !recovery && error.status === 409) recoverButton.hidden = false;
            }
        } finally {
            if (current()) {
                csvSettings.disabled = file.disabled = closeReview.disabled = false;
                syncCSV();
                for (const select of recoveryFields.querySelectorAll('select')) select.disabled = false;
            }
        }
    }

    function clearDownload() {
        if (download.href.startsWith('blob:')) URL.revokeObjectURL(download.href);
        download.removeAttribute('href');
        download.hidden = true;
        auditResult.hidden = true;
        el('studio-timeline-audit-changes').replaceChildren();
    }

    async function loadAuditRevision() {
        if (!revisions.value) return;
        const run = ++auditRun;
        const selected = revisions.value;
        clearDownload();
        status(auditStatus, 'Reading the saved field changes…');
        try {
            const evidence = await request(auditProject.url + '/timeline-values-audit?revision=' + selected);
            if (!audit.open || run !== auditRun || context()?.url !== auditProject.url) return;
            const timestamp = node('time', auditTime(evidence.time));
            timestamp.dateTime = evidence.time;
            const source = evidence.source?.format ? ' · Imported ' + evidence.source.format.toUpperCase() : '';
            const base = evidence.source?.original_base_revision ?? evidence.source?.recovery?.base_revision;
            el('studio-timeline-audit-context').replaceChildren(
                'r' + evidence.base_revision + ' to r' + evidence.revision + ' · ' + evidence.action + ' · ',
                timestamp, source + (base ? ' · Recovered from r' + base : ''),
            );
            changesTable(el('studio-timeline-audit-changes'), evidence.changes, 'Audited before and after values');
            download.href = URL.createObjectURL(new Blob([JSON.stringify(evidence, null, 2) + '\n'], {type: 'application/json'}));
            download.download = 'Studio-timeline-audit-r' + evidence.revision + '.json';
            download.hidden = false;
            auditResult.hidden = false;
            const count = evidence.changes.length;
            status(auditStatus, count === 1 ? '1 field changed.' : count + ' fields changed.');
        } catch (error) {
            if (audit.open && run === auditRun) status(auditStatus, error.message, true);
        }
    }

    async function loadAuditList(append = false) {
        const run = ++auditRun;
        const selected = revisions.value;
        const project = auditProject;
        const suffix = append ? '?before_revision=' + cursor : '';
        older.disabled = revisions.disabled = true;
        status(auditStatus, 'Reading saved edits…');
        try {
            await flush();
            const result = await request(project.url + '/timeline-values-audit' + suffix);
            if (!audit.open || run !== auditRun || context()?.url !== project.url) return;
            for (const row of result.entries) {
                revisions.add(new Option('r' + row.revision + ' · ' + row.action, row.revision));
            }
            cursor = result.next_before_revision;
            older.hidden = cursor == null;
            if (append && selected) revisions.value = selected;
            if (revisions.options.length) {
                revisions.disabled = false;
                await loadAuditRevision();
            } else {
                status(auditStatus, 'No saved field changes have been recorded for this project.');
            }
        } catch (error) {
            if (audit.open && run === auditRun) {
                revisions.disabled = !revisions.options.length;
                status(auditStatus, error.message, true);
            }
        } finally {
            older.disabled = false;
        }
    }

    for (const format of ['csv', 'json']) {
        el('studio-export-timeline-' + format).addEventListener('click', () => perform(() => exportValues(format)));
    }
    el('studio-import-timeline-values').addEventListener('click', () => perform(() => {
        savedContext();
        form.reset();
        resetCSV();
        review.showModal();
    }));
    file.addEventListener('change', resetCSV);
    review.addEventListener('close', clearReview);
    csvRegion.addEventListener('change', () => {
        csvDateOrder.value = regions[csvRegion.value][2];
        csvConfirm.checked = false;
        updateCSVExample();
        clearReview();
    });
    csvDateOrder.addEventListener('change', () => {
        csvConfirm.checked = false;
        updateCSVExample();
        clearReview();
    });
    csvConfirm.addEventListener('change', () => {
        if (csvConfirm.checked) savePreference(csvRegion.value, csvDateOrder.value);
        clearReview();
    });
    review.addEventListener('cancel', event => {
        if (closeReview.disabled) event.preventDefault();
    });
    form.addEventListener('submit', event => {
        event.preventDefault();
        perform(reviewFile);
    });
    recoverButton.addEventListener('click', () => perform(() => reviewFile({recover: true})));
    applyButton.addEventListener('click', () => perform(() => reviewFile({commit: true})));

    for (const button of document.querySelectorAll('[data-studio-timeline-audit]')) {
        button.addEventListener('click', () => perform(async () => {
            auditProject = savedContext();
            auditDateOrder.value = preferences().order;
            cursor = null;
            revisions.replaceChildren();
            older.hidden = true;
            clearDownload();
            audit.showModal();
            await loadAuditList();
        }));
    }
    auditDateOrder.addEventListener('change', () => {
        savePreference(preferences().region, auditDateOrder.value);
        const timestamp = el('studio-timeline-audit-context').querySelector('time');
        if (timestamp) timestamp.textContent = auditTime(timestamp.dateTime);
    });
    revisions.addEventListener('change', () => perform(loadAuditRevision));
    older.addEventListener('click', () => perform(() => loadAuditList(true)));
    audit.addEventListener('close', () => {
        auditRun += 1;
        clearDownload();
    });
};
