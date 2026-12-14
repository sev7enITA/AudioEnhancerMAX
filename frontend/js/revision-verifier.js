(() => {
    'use strict';
    const form = document.getElementById('check');
    const status = document.getElementById('status');
    const results = document.getElementById('revisions');
    const encoder = new TextEncoder();
    const decoder = new TextDecoder('utf-8', {fatal:true});
    const approvalDomain = 'audioenhancermax.studio-approval/v1';
    const hex = (value, length = 64) => typeof value === 'string' && value.length === length && /^[a-f0-9]+$/.test(value);
    const bytes = value => Uint8Array.from(value.match(/../g), part => parseInt(part, 16));
    // Signed packages use deterministic lexical order, independent of browser locale.
    const lexicalOrder = (left, right) => left < right ? -1 : Number(left > right);
    const canonical = value => Array.isArray(value) ? '[' + value.map(canonical).join(',') + ']' :
        value && typeof value === 'object' ? '{' + Object.keys(value).sort(lexicalOrder)
            .map(key => JSON.stringify(key) + ':' + canonical(value[key])).join(',') + '}' : JSON.stringify(value);
    const hash = async input => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', input)),
        byte => byte.toString(16).padStart(2, '0')).join('');
    const hashText = value => hash(encoder.encode(value));
    function fields(object, expected) {
        const keys = expected.split(' ');
        return object && Object.keys(object).length === keys.length &&
            keys.every(key => Object.hasOwn(object, key));
    }
    function check(condition, message) {
        if (!condition) throw new Error(message);
    }

    async function verify(proof, value) {
        check(fields(proof, 'algorithm public_key fingerprint value') && proof.algorithm === 'Ed25519' &&
            hex(proof.public_key) && hex(proof.fingerprint) && hex(proof.value, 128), 'Invalid signature format.');
        const keyBytes = bytes(proof.public_key);
        check(await hash(keyBytes) === proof.fingerprint, 'The public key fingerprint differs.');
        const key = await crypto.subtle.importKey('raw', keyBytes, 'Ed25519', false, ['verify']);
        check(await crypto.subtle.verify('Ed25519', key, bytes(proof.value), encoder.encode(canonical(value))),
            'A signature could not be verified.');
        return proof.fingerprint;
    }

    // Studio's portable format contains exactly two stored entries. Read their
    // bounded ranges directly, including archives with a ZIP64 local header.
    async function storedEntries(file) {
        check(file.size >= 22 && file.size <= 520 * 1024 ** 2, 'Unsupported package size.');
        const read = async (start, end) => new DataView(await file.slice(start, end).arrayBuffer());
        const endAt = file.size - 22;
        const end = await read(endAt, file.size);
        check(end.getUint32(0, true) === 0x06054b50 && end.getUint32(4, true) === 0 &&
            end.getUint16(8, true) === 2 && end.getUint16(10, true) === 2 && end.getUint16(20, true) === 0,
            'Choose a ZIP exported by Studio.');
        const size = end.getUint32(12, true);
        const start = end.getUint32(16, true);
        check(size >= 92 && size <= 4096 && start + size === endAt, 'Invalid ZIP directory.');
        const directory = await read(start, endAt);
        const entries = new Map();
        const ranges = [];
        let cursor = 0;
        for (let index = 0; index < 2; index++) {
            check(cursor + 46 <= size && directory.getUint32(cursor, true) === 0x02014b50, 'Invalid ZIP entry.');
            const flags = directory.getUint16(cursor + 8, true);
            const packed = directory.getUint32(cursor + 20, true);
            const nameSize = directory.getUint16(cursor + 28, true);
            const next = cursor + 46 + nameSize + directory.getUint16(cursor + 30, true) + directory.getUint16(cursor + 32, true);
            const offset = directory.getUint32(cursor + 42, true);
            check(next <= size && (flags & ~0x800) === 0 && directory.getUint16(cursor + 10, true) === 0 &&
                packed === directory.getUint32(cursor + 24, true) && offset + 30 <= start, 'Unsupported ZIP entry.');
            const name = decoder.decode(new Uint8Array(directory.buffer, cursor + 46, nameSize));
            const local = await read(offset, offset + 30);
            check(local.getUint32(0, true) === 0x04034b50 && local.getUint16(6, true) === flags &&
                local.getUint16(8, true) === 0 && local.getUint16(26, true) === nameSize, 'Invalid ZIP local header.');
            const data = offset + 30 + nameSize + local.getUint16(28, true);
            check(data + packed <= start && !entries.has(name), 'Invalid ZIP data range.');
            check(decoder.decode(await file.slice(offset + 30, offset + 30 + nameSize).arrayBuffer()) === name,
                'ZIP entry names differ.');
            entries.set(name, file.slice(data, data + packed));
            ranges.push([offset, data + packed]);
            cursor = next;
        }
        ranges.sort((left, right) => left[0] - right[0]);
        check(cursor === size && ranges[0][0] === 0 && ranges[0][1] === ranges[1][0] && ranges[1][1] === start,
            'The ZIP contains unexpected data.');
        return entries;
    }

    async function verifyApprovals(nodes, mediaDigest) {
        check(Array.isArray(nodes) && nodes.length <= 128, 'Invalid approval history.');
        const roots = new Map(), known = new Map(), children = new Set(), represented = new Set();
        for (const node of nodes) {
            check(fields(node, 'id body signature subtitles report') &&
                fields(node.body, 'work_id parents media_sha256 project_id revision format action time subtitle_sha256 report_sha256'),
            'Invalid approval record.');
            const {id, body, signature, subtitles, report} = node;
            const key = await verify(signature, [approvalDomain, body]);
            check(hex(body.work_id, 32) && hex(body.project_id, 32) && Number.isSafeInteger(body.revision) && body.revision >= 1 &&
                /^(srt|vtt)$/.test(body.format) && /^(approved|official)$/.test(body.action) &&
                typeof body.time === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$/.test(body.time) &&
                hex(body.media_sha256) && Array.isArray(body.parents) && !known.has(id) &&
                canonical(body.parents) === canonical([...new Set(body.parents)].sort(lexicalOrder)) &&
                body.parents.every(parent => known.get(parent)?.body.work_id === body.work_id), 'Invalid approval chain.');
            if (!body.parents.length) {
                check(!roots.has(body.work_id) && body.action === 'approved', 'The work has an invalid starting revision.');
                roots.set(body.work_id, key);
            }
            check(body.action !== 'official' || roots.get(body.work_id) === key, 'The official decision uses an unexpected key.');
            check(id === await hashText(canonical([approvalDomain, body, signature])) &&
                typeof subtitles === 'string' && typeof report === 'string' &&
                body.subtitle_sha256 === await hashText(subtitles) && body.report_sha256 === await hashText(report),
            'The approval evidence differs from its checksum.');
            const evidence = JSON.parse(report);
            check(evidence && evidence.export_sha256 === body.subtitle_sha256 && evidence.project_id === body.project_id &&
                evidence.project_revision === body.revision && evidence.format === body.format &&
                evidence.approval_media_sha256 === body.media_sha256 && evidence.unreviewed_count === 0,
            'The report does not match the reviewed export.');
            known.set(id, node);
            if (body.media_sha256 === mediaDigest) represented.add(body.work_id);
            body.parents.forEach(parent => children.add(parent));
        }
        check(roots.size === represented.size, 'The approval history is unrelated to the enclosed media.');
        return nodes.filter(node => !children.has(node.id));
    }

    form.onsubmit = async event => {
        event.preventDefault();
        const button = form.querySelector('button');
        button.disabled = true;
        status.textContent = 'Verifying on this device…';
        results.replaceChildren();
        try {
            check(window.isSecureContext && crypto.subtle, 'Open this verifier over HTTPS or from the local Studio app.');
            const file = document.getElementById('package').files[0];
            const entries = await storedEntries(file);
            const register = entries.get('File Identity.json');
            check(register && register.size <= 16 * 1024 ** 2, 'Invalid register size.');
            const raw = decoder.decode(await register.arrayBuffer());
            const manifest = JSON.parse(raw);
            check(canonical(manifest) === raw && manifest.schema === 'audioenhancermax.file-identity/v2',
                'Choose a signed package generated by Studio.');
            const {register_signature, ...body} = manifest;
            const signer = await verify(register_signature, ['audioenhancermax.file-identity.register/v2', body]);
            const expected = document.getElementById('expected').value.trim().toLowerCase();
            check(!expected || signer === expected, 'The package signing key differs from the expected fingerprint.');
            const media = entries.get('Media/' + body.filename);
            check(media && media.size > 0 && hex(body.sha256) && body.identity === 'sha256:' + body.sha256 &&
                await hash(await media.arrayBuffer()) === body.sha256, 'The media does not match the register checksum.');
            const eventIds = new Set();
            check(Array.isArray(body.events), 'Invalid activity history.');
            for (const row of body.events) {
                const {id, signatures, ...activity} = row;
                check(Array.isArray(signatures) && !eventIds.has(id) &&
                    id === await hashText(canonical([body.sha256, activity])), 'An activity checksum differs.');
                eventIds.add(id);
                for (const proof of signatures) await verify(proof, ['audioenhancermax.file-identity.event/v2', body.sha256, activity]);
            }
            const nodes = body.approvals || [];
            const heads = await verifyApprovals(nodes, body.sha256);
            const branchIds = new Set(heads.map(node => node.id));
            const conflict = new Set(heads.map(node => node.body.work_id)).size < heads.length;
            status.textContent = `Package, media and ${nodes.length} approvals verified. ` +
                (conflict ? 'Concurrent branches are present. ' : '') +
                `Package signing key ${signer}.` + (expected ? ' The supplied fingerprint matches.' : '');
            for (const node of nodes) {
                const item = document.createElement('li');
                item.textContent = `${node.body.action === 'official' ? 'Official decision' : 'Approval'} · r${node.body.revision} ` +
                    `${node.body.format.toUpperCase()} · ${branchIds.has(node.id) ? 'Branch head' : 'Earlier revision'} · ${node.id}`;
                if (node.body.media_sha256 !== body.sha256) item.append(' · Media fingerprint from an earlier package');
                results.append(item);
            }
        } catch (error) {
            status.textContent = `Verification stopped. ${error.message}`;
        } finally {
            button.disabled = false;
        }
    };
})();
