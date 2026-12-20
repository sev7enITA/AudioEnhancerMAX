window.aemStudioTimelineValues = ({context, flush, request, apply, perform, tell}) => {
    const el = id => document.getElementById(id);
    const review = el('studio-timeline-values');
    const form = el('studio-timeline-values-form');
    const file = el('studio-timeline-values-file');
    const previewButton = el('studio-timeline-values-preview');
    const applyButton = el('studio-timeline-values-apply');
    const closeReview = review.querySelector('form[method=dialog] button');
    const reviewStatus = el('studio-timeline-values-status');
    const reviewResult = el('studio-timeline-values-result');
    const audit = el('studio-timeline-audit');
    const revisions = el('studio-timeline-audit-revisions');
    const older = el('studio-timeline-audit-older');
    const download = el('studio-timeline-audit-download');
    const auditStatus = el('studio-timeline-audit-status');
    const auditResult = el('studio-timeline-audit-result');
    const fields = {
        bpm: 'BPM', muted: 'Muted', track_id: 'Track', start: 'Start (s)', in_point: 'Source in (s)',
        out_point: 'Source out (s)', fade_in: 'Fade in (s)', fade_out: 'Fade out (s)', time: 'Time (s)',
        gain_db: 'Gain (dB)', ratio: 'Compressor ratio', threshold_db: 'Threshold (dBFS)',
        eq_hz: 'EQ (Hz)', effects_bypass: 'Bypass effects', automation: 'Gain automation',
    };
    let reviewRun = 0;
    let reviewed = null;
    let auditRun = 0;
    let auditProject;
    let cursor = null;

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

    function changesTable(destination, changes, title) {
        destination.replaceChildren();
        if (!changes.length) return;
        const table = node('table');
        table.className = 'studio-timeline-diff-table';
        table.setAttribute('aria-label', title);
        const headers = table.createTHead().insertRow();
        for (const label of ['Item', 'Field', 'Before', 'After']) {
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
            const stop = Math.min(offset + pageSize, changes.length);
            const rows = changes.slice(offset, stop).map(change => {
                const row = node('tr');
                const entity = change.entity.charAt(0).toUpperCase() + change.entity.slice(1);
                const item = change.entity === 'project' ? entity : entity + ' ' + change.id;
                row.append(node('td', item), node('td', fields[change.field] || change.field.replaceAll('_', ' ')));
                fieldValue(row.insertCell(), change.before, change.operation === 'added');
                fieldValue(row.insertCell(), change.after, change.operation === 'removed');
                return row;
            });
            body.replaceChildren(...rows);
            scroll.scrollTop = 0;
            prev.disabled = offset === 0;
            next.disabled = stop === changes.length;
            range.textContent = 'Fields ' + (offset + 1) + ' to ' + stop + ' of ' + changes.length;
        }
        prev.addEventListener('click', () => { offset -= pageSize; renderPage(); });
        next.addEventListener('click', () => { offset += pageSize; renderPage(); });
        if (changes.length > pageSize) {
            pager.append(prev, range, next);
            destination.append(pager);
        }
        renderPage();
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

    function clearReview() {
        reviewRun += 1;
        reviewed = null;
        applyButton.disabled = true;
        previewButton.disabled = false;
        file.disabled = closeReview.disabled = false;
        reviewResult.hidden = true;
        el('studio-timeline-values-changes').replaceChildren();
        status(reviewStatus, '');
    }

    async function reviewFile(commit) {
        const input = file.files[0];
        if (!input || (commit && !reviewed)) return;
        const format = input.name.split('.').at(-1).toLowerCase();
        if (!['csv', 'json'].includes(format)) {
            status(reviewStatus, 'Choose a .csv or .json file.', true);
            return;
        }
        const confirmed = reviewed;
        const opening = savedContext();
        const run = ++reviewRun;
        const current = () => review.open && run === reviewRun && file.files[0] === input;
        previewButton.disabled = applyButton.disabled = file.disabled = true;
        closeReview.disabled = commit;
        reviewed = null;
        reviewResult.hidden = true;
        status(reviewStatus, commit ? 'Saving the reviewed values locally…' : 'Comparing with the saved revision…');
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
            const url = project.url + '/timeline-values';
            if (commit) body.set('preview_sha256', confirmed.evidence.review_sha256);
            const response = commit ? await apply(url, body) : await request(url, body);
            if (!current() || (!commit && !sameContext(project))) return;
            const evidence = commit ? response.timeline_values_evidence : response;
            const count = evidence.changes.length;
            el('studio-timeline-values-context').textContent =
                format.toUpperCase() + ' · ' + input.name + ' · Base r' + evidence.base_revision +
                (commit ? ' · Saved as r' + evidence.output_revision : '');
            reviewResult.hidden = !count;
            changesTable(el('studio-timeline-values-changes'), evidence.changes, 'Before and after by field');
            if (commit) {
                status(reviewStatus, 'Saved revision ' + evidence.output_revision + '. One Undo reverses this import.');
            } else if (count) {
                reviewed = {project, evidence};
                applyButton.disabled = false;
                status(reviewStatus, (count === 1 ? '1 field will change.' : count + ' fields will change.'));
            } else {
                status(reviewStatus, 'The file matches the saved timeline. No values will change.');
            }
        } catch (error) {
            if (current()) status(reviewStatus, error.message, true);
        } finally {
            if (current()) {
                file.disabled = closeReview.disabled = false;
                previewButton.disabled = false;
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
            el('studio-timeline-audit-context').textContent = 'r' + evidence.base_revision + ' to r' + evidence.revision +
                ' · ' + evidence.action + ' · ' + new Date(evidence.time).toLocaleString() +
                (evidence.source?.format ? ' · Imported ' + evidence.source.format.toUpperCase() : '');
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
        clearReview();
        review.showModal();
    }));
    file.addEventListener('change', clearReview);
    review.addEventListener('close', clearReview);
    review.addEventListener('cancel', event => {
        if (closeReview.disabled) event.preventDefault();
    });
    form.addEventListener('submit', event => {
        event.preventDefault();
        perform(() => reviewFile(false));
    });
    applyButton.addEventListener('click', () => perform(() => reviewFile(true)));

    for (const button of document.querySelectorAll('[data-studio-timeline-audit]')) {
        button.addEventListener('click', () => perform(async () => {
            auditProject = savedContext();
            cursor = null;
            revisions.replaceChildren();
            older.hidden = true;
            clearDownload();
            audit.showModal();
            await loadAuditList();
        }));
    }
    revisions.addEventListener('change', () => perform(loadAuditRevision));
    older.addEventListener('click', () => perform(() => loadAuditList(true)));
    audit.addEventListener('close', () => {
        auditRun += 1;
        clearDownload();
    });
};
