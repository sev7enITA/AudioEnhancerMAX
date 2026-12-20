(() => {
    const inspector = document.getElementById('credentials-inspector');
    const exportPanel = document.getElementById('credentials-export');
    const exportButton = document.getElementById('credentials-export-button');
    const exportStatus = document.getElementById('credentials-export-status');
    const inspectionStatus = document.getElementById('credentials-inspection');
    const fileInput = document.getElementById('credentials-file');
    const watermarkShortcut = document.getElementById('watermark-credentials-shortcut');
    const aboutCredentials = document.getElementById('about-content-credentials');
    const aboutSigning = document.getElementById('about-credentials-signing');
    const trustedTimestamp = 'Trusted RFC 3161 timestamp verified.';
    const evidence = document.getElementById('media-verification-evidence');
    const fingerprint = document.getElementById('media-verification-fingerprint');
    const processingReport = document.getElementById('media-verification-processing-report');
    const declaredProcessing = document.getElementById('media-verification-declared-processing');
    const audioDetails = document.getElementById('media-verification-audio');
    const waveform = document.getElementById('media-verification-waveform');
    const audioseal = document.getElementById('media-verification-audioseal');
    const audiosealWindow = document.getElementById('media-verification-audioseal-window');
    const audiosealStart = document.getElementById('media-verification-audioseal-start');
    const watermarkDetails = document.getElementById('media-verification-watermark');
    const mains = document.getElementById('media-verification-mains');
    const mainsEvidence = document.getElementById('media-mains-evidence');
    const mainsStatus = document.getElementById('media-mains-status');
    const mainsWindows = document.getElementById('media-mains-windows');
    const mainsReference = document.getElementById('media-mains-reference');
    const mainsReferenceFile = document.getElementById('media-mains-reference-file');
    const mainsReferenceOffset = document.getElementById('media-mains-reference-offset');
    const mainsReferenceStatus = document.getElementById('media-mains-reference-status');
    let mainsComparison = null;
    let mainsRequest = 0;
    audioseal.addEventListener('change', () => { audiosealWindow.hidden = !audioseal.checked; });
    const studioMap = document.getElementById('media-studio-intervals');
    const studioMapList = document.getElementById('media-studio-interval-list');
    const downloadReport = document.getElementById('media-verification-download');
    const expectedFingerprint = document.getElementById('media-expected-fingerprint');
    const fingerprintComparison = document.getElementById('media-fingerprint-comparison');
    const linkedReportCheck = document.getElementById('media-linked-report-check');
    const linkedReportFile = document.getElementById('media-linked-report-file');
    const linkedReportStatus = document.getElementById('media-linked-report-status');
    const maxLinkedReportBytes = 16 * 1024 * 1024;
    let currentReport = null;
    let linkedComparison = null;
    let linkedComparisonRequest = 0;
    let canSign = false;
    let signing = false;
    let availabilityRequest = 0;

    const messages = {
        trusted: 'File binding and signature verified. The local validator trusts the signing certificate.',
        valid: 'File binding and signature verified. The local validator does not recognize the signer.',
        invalid: 'The Content Credentials did not pass validation.',
        missing: 'No embedded Content Credentials were found.',
        validator_unavailable: 'The C2PA validator is unavailable in this build.',
        format_mismatch: 'The file header does not match the selected media format.',
        unreadable: 'The C2PA verification could not read the file.',
        remote: 'The credential references an external manifest. This inspector verifies embedded credentials offline.',
    };

    async function refreshAvailability() {
        const requestId = ++availabilityRequest;
        const response = await fetch('/api/content-credentials', {cache: 'no-store'});
        if (!response.ok) return;
        const availability = await response.json();
        if (requestId !== availabilityRequest) return;
        const wasAvailable = canSign;
        canSign = availability.sign;
        inspector.hidden = false;
        const signingSupported = availability.signing_supported !== false;
        exportPanel.hidden = !availability.inspect || !signingSupported;
        watermarkShortcut.hidden = false;
        aboutCredentials.hidden = !availability.inspect;
        aboutSigning.hidden = !signingSupported;
        if (signing) return;
        exportButton.disabled = !canSign;
        if (!canSign) {
            exportStatus.textContent = availability.sign_error ||
                'Configure a C2PA signing certificate and its Keychain profile or local test key.';
        } else if (!wasAvailable) {
            exportStatus.textContent = '';
        }
    }

    exportPanel.addEventListener('toggle', () => {
        if (exportPanel.open) refreshAvailability().catch(() => {});
    });

    watermarkShortcut.addEventListener('click', () => {
        switchPanel('upload-panel', document.querySelector('[data-panel="upload-panel"]'));
        inspector.open = true;
        inspector.querySelector('summary').focus();
    });

    function showAudio(audio) {
        waveform.replaceChildren();
        waveform.style.display = audio.status === 'measured' ? '' : 'none';
        if (audio.status !== 'measured') {
            audioDetails.textContent = audio.status === 'no_audio_track'
                ? 'No audio track was found.' : 'Audio measurements could not be completed.';
            return;
        }
        const asDb = value => value === null ? '−∞ dBFS' : `${value} dBFS`;
        audioDetails.textContent = `First audio track, ${audio.analyzed_seconds} s, mono preview · ` +
            `Peak ${asDb(audio.peak_dbfs)} · RMS ${asDb(audio.rms_dbfs)} · ` +
            `${audio.near_full_scale_percent}% near full scale.`;
        const bars = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        const step = 256 / audio.waveform_peak.length;
        bars.setAttribute('d', audio.waveform_peak.map((value, index) => {
            const x = (index + 0.5) * step;
            const halfHeight = Math.max(0.5, 22 * Math.min(value, 1));
            return `M${x},${24 - halfHeight}V${24 + halfHeight}`;
        }).join(' '));
        bars.setAttribute('stroke', 'currentColor');
        bars.setAttribute('stroke-width', Math.max(1, step - 1));
        waveform.append(bars);
    }

    function normalizeFingerprint(value) {
        const candidate = typeof value === 'string' ? value.trim() : '';
        return /^[0-9a-f]{64}$/i.test(candidate) ? candidate.toLowerCase() : null;
    }

    function compareFingerprint(expected, actual) {
        return {expected_sha256: expected, result: expected === actual ? 'match' : 'mismatch'};
    }

    function reportVerification() {
        const credentials = currentReport?.credentials;
        const expected = normalizeFingerprint(expectedFingerprint.value);
        const integrity = !currentReport ? 'Not checked'
            : expected ? (compareFingerprint(expected, currentReport.asset.sha256).result === 'match'
                ? 'Fingerprint matches' : 'Fingerprint does not match')
            : 'Fingerprint recorded · no expected value';
        const signature = {trusted: 'Verified', valid: 'Verified', invalid: 'Validation failed', missing: 'No embedded signature'}[credentials?.status]
            || 'Not checked';
        const trust = credentials?.trust_snapshot_expired ? 'Trust lists expired'
            : {trusted: 'Trusted locally', valid: 'Signer not recognized'}[credentials?.status] || 'Not evaluated';
        document.dispatchEvent(new CustomEvent('aem:file-verification', {detail: {integrity, signature, trust}}));
    }

    expectedFingerprint.addEventListener('input', () => {
        const expected = normalizeFingerprint(expectedFingerprint.value);
        expectedFingerprint.setAttribute('aria-invalid', String(Boolean(expectedFingerprint.value.trim()) && !expected));
        reportVerification();
        if (!currentReport || !expected) {
            fingerprintComparison.textContent = expectedFingerprint.value.trim()
                ? 'Enter exactly 64 hexadecimal characters.' : '';
            return;
        }
        const {result} = compareFingerprint(expected, currentReport.asset.sha256);
        fingerprintComparison.textContent = result === 'match'
            ? 'The file fingerprint matches.' : 'The file fingerprint differs from the expected value.';
    });

    async function sha256Hex(bytes) {
        const digest = await crypto.subtle.digest('SHA-256', bytes);
        return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
    }

    linkedReportFile.addEventListener('change', async () => {
        const file = linkedReportFile.files[0];
        const expected = normalizeFingerprint(currentReport?.credentials.processing_report_sha256);
        if (!file || !expected) return;
        const request = ++linkedComparisonRequest;
        linkedComparison = null;
        linkedReportFile.value = '';
        linkedReportStatus.textContent = 'Comparing processing report…';
        try {
            if (!/\.json$/i.test(file.name) || file.size > maxLinkedReportBytes) {
                throw new Error('Choose a JSON processing report up to 16 MB.');
            }
            const actual = await sha256Hex(await file.arrayBuffer());
            if (request !== linkedComparisonRequest) return;
            linkedComparison = {...compareFingerprint(expected, actual), actual_sha256: actual};
            linkedReportStatus.textContent = linkedComparison.result === 'match'
                ? 'The report matches the fingerprint declared in the manifest.'
                : 'The report differs from the fingerprint declared in the manifest.';
        } catch (error) {
            if (request === linkedComparisonRequest) linkedReportStatus.textContent = error.message;
        }
    });

    const wavePanel = document.getElementById('media-wave-structure');
    const waveStatus = document.getElementById('media-wave-structure-status');
    const waveFindings = document.getElementById('media-wave-structure-findings');
    const waveChunks = document.getElementById('media-wave-structure-chunks');
    const waveBaseline = document.getElementById('media-wave-baseline');
    const waveBaselineStatus = document.getElementById('media-wave-baseline-status');
    const waveBaselineChanges = document.getElementById('media-wave-baseline-changes');
    let waveComparison = null;
    let waveRequest = 0;
    const waveFields = ['tag','channels','sample_rate_hz','byte_rate','block_align','bits_per_sample'];
    const waveMessages = {
        'short-header':'The file ends before the RIFF header.',
        'unsupported-container':'This container is outside the RIFF, RF64 and BW64 WAVE structure check.',
        'invalid-riff-size':'The declared RIFF size ends inside the header.',
        'truncated-riff':'The declared RIFF extent continues beyond the file.',
        'outside-riff':'Bytes follow the declared RIFF extent.',
        'short-chunk-header':'A chunk header is incomplete.',
        'chunk-past-boundary':'A declared chunk continues beyond the inspected extent.',
        'missing-padding':'An odd-sized chunk lacks its alignment byte.',
        'short-format':'The format chunk cannot hold the base WAVE structure.',
        'short-broadcast-extension':'The broadcast extension is shorter than its fixed header.',
        'chunk-limit-reached':'The inspection stopped at its 256-chunk limit.',
        'missing-format':'The format chunk was not found.',
        'multiple-format':'More than one format chunk was found.',
        'missing-audio-data':'A top-level audio data chunk was not found.',
        'multiple-audio-data':'More than one top-level audio data chunk was found.',
        'inconsistent-pcm-format':'The declared PCM geometry is inconsistent.',
        'partial-pcm-frame':'A data chunk ends inside a PCM frame.',
        'invalid-bw64-riff-placeholder':'The BW64 header must delegate the size to ds64.',
        'missing-rf64-ds64':'Extended WAVE requires a ds64 chunk immediately after the WAVE header.',
        'invalid-rf64-ds64-size':'The ds64 size is outside the supported bounds.',
        'truncated-rf64-ds64':'The ds64 chunk is incomplete.',
        'invalid-rf64-ds64-table':'The ds64 table count does not match its payload.',
        'duplicate-rf64-ds64':'A later ds64 chunk makes the layout ambiguous.',
        'missing-rf64-size-override':'A chunk has a 64-bit size placeholder without a matching ds64 entry.',
        'unused-rf64-size-override':'One or more ds64 size overrides had no matching chunk.',
    };
    const number = value => Number.isSafeInteger(value) && value >= 0;
    const decimalLength = value => typeof value === 'string' && /^\d{1,20}$/.test(value);
    const chunkGeometry = chunk => [chunk.header_offset, chunk.declared_bytes];
    const chunkValid = chunk => chunk && typeof chunk.id === 'string' && chunk.id.length <= 12
        && chunkGeometry(chunk).every(value => number(value) || decimalLength(value));
    function addLine(parent, content) {
        const row = document.createElement('li');
        row.textContent = content;
        parent.appendChild(row);
    }

    function showStudioIntervals(map) {
        studioMap.hidden = !map?.generated_intervals.length;
        studioMap.open = false;
        studioMapList.replaceChildren();
        for (const item of map?.generated_intervals || []) {
            const label = item.role === 'speech-synthesis' ? 'Synthesized speech' : 'Generated sound effect';
            const origin = item.evidence_origin === 'imported-declaration' ? 'imported declaration' : 'local Studio receipt';
            addLine(studioMapList, `${label} · ${item.first_frame / map.sample_rate_hz} to ${item.end_frame_exclusive / map.sample_rate_hz} s · ${origin}`);
        }
    }

    function showWaveStructure(structure) {
        wavePanel.hidden = !structure;
        wavePanel.open = false;
        waveFindings.replaceChildren();
        waveChunks.replaceChildren();
        waveBaselineStatus.textContent = '';
        waveBaselineChanges.replaceChildren();
        waveBaseline.disabled = !structure || !['mapped','findings'].includes(structure.status);
        if (!structure) return;
        const summaries = {
            'mapped':`The top-level ${structure.container}/WAVE structure was mapped.`,
            'findings':'The structure was mapped with findings.',
            'incomplete':'Only part of the structure could be mapped.',
            'not-covered':'The WAV structure check does not cover this header.',
        };
        waveStatus.textContent = summaries[structure.status];
        const facts = [];
        const format = structure.wave_format;
        if (format) facts.push(`${format.channels} channel(s), ${format.sample_rate_hz} Hz, ${format.bits_per_sample} bits`);
        if (structure.broadcast_extension_version !== null) {
            facts.push(`Broadcast extension version ${structure.broadcast_extension_version}`);
        }

        if (structure.rf64) {
            facts.push(`ds64 declares ${structure.rf64.data_size_bytes} audio byte(s) and ${structure.rf64.sample_count} sample frame(s)`);
        } else if (structure.bw64) {
            facts.push(`ds64 declares ${structure.bw64.data_size_bytes} audio byte(s)`);
        }
        if (structure.outside_riff_bytes) facts.push(`${structure.outside_riff_bytes} byte(s) beyond the declared extent`);
        if (facts.length) waveStatus.textContent += ' ' + facts.join(' · ') + '.';
        for (const finding of structure.findings) {
            const message = waveMessages[finding.code] || waveMessages[finding.code.replace('-bw64-', '-rf64-')] || finding.code;
            addLine(waveFindings, message + (finding.offset === null ? '' : ` Byte ${finding.offset}.`));
        }
        for (const chunk of structure.chunks) {
            addLine(waveChunks, `${chunk.id.trim()} · header byte ${chunk.header_offset} · ${chunk.declared_bytes} payload bytes`);
        }
    }

    function structureChanges(baseline, latest) {
        const fields = [['Container',baseline.container,latest.container],
            ...waveFields.map(name=>[name,baseline.wave_format?.[name],latest.wave_format?.[name]]),
            ['ds64 audio bytes',(baseline.bw64 || baseline.rf64)?.data_size_bytes,(latest.bw64 || latest.rf64)?.data_size_bytes],
            ['RF64 ds64 sample count',baseline.rf64?.sample_count,latest.rf64?.sample_count],
            ['Broadcast extension version',baseline.broadcast_extension_version,latest.broadcast_extension_version],
            ['Bytes outside RIFF',baseline.outside_riff_bytes,latest.outside_riff_bytes]];
        const changes = fields.filter(([,a,b])=>a!==b).map(([field,from,to])=>({
            field, before:from??null, after:to??null,
        }));
        const keyByOccurrence = (structure) => {
            const counts = new Map(), chunks = new Map();
            for (const chunk of structure.chunks) {
                const sequence = (counts.get(chunk.id) ?? 0) + 1;
                counts.set(chunk.id, sequence);
                chunks.set(`${chunk.id.trim()} #${sequence}`,chunkGeometry(chunk));
            }
            return chunks;
        };
        const before = keyByOccurrence(baseline), after = keyByOccurrence(latest);
        for (const field of new Set([...before.keys(),...after.keys()])) {
            const a = before.get(field) ?? null, b = after.get(field) ?? null;
            if (JSON.stringify(a)!==JSON.stringify(b)) changes.push({field,before:a,after:b});
        }
        return changes;
    }

    waveBaseline.addEventListener('change', async () => {
        const file = waveBaseline.files[0];
        const latest = currentReport;
        if (!file || !latest?.structure) return;
        const request = ++waveRequest;
        waveComparison = null;
        waveBaseline.value = '';
        waveBaselineStatus.textContent = 'Reading the baseline report locally…';
        waveBaselineChanges.replaceChildren();
        try {
            if (file.size < 1 || file.size > 256 * 1024) throw new Error('Choose a WAV verification report up to 256 KiB.');
            const previous = JSON.parse(await file.text());
            if (request !== waveRequest || latest !== currentReport) return;
            const source = normalizeFingerprint(previous?.asset?.sha256);
            const baseline = previous?.structure;
            if (!source || baseline?.schema !== 'audioenhancermax.wave-structure/v1'
                || !['mapped','findings'].includes(baseline.status)
                || (baseline.container != null && !['RIFF','RF64','BW64'].includes(baseline.container))
                || (baseline.rf64 != null && !decimalLength(baseline.rf64.sample_count))
                || (baseline.bw64 != null && (!decimalLength(baseline.bw64.data_size_bytes) || !decimalLength(baseline.bw64.riff_size_bytes)))
                || !Array.isArray(baseline.chunks) || baseline.chunks.length > 256 || !baseline.chunks.every(chunkValid)
                || !waveFields.every(key => baseline.wave_format == null || number(baseline.wave_format[key]))
                || !number(baseline.outside_riff_bytes)
                || !(baseline.broadcast_extension_version === null || number(baseline.broadcast_extension_version))) {
                throw new Error('Choose a report with a complete RIFF, RF64 or BW64 WAVE map.');
            }
            const changes = structureChanges(baseline,latest.structure);
            waveComparison = {baseline_sha256:source, changes};
            waveBaselineStatus.textContent = `${changes.length} structural change(s). Chunk values are [header offset, payload bytes].`;
            for (const {field,before,after} of changes) {
                addLine(waveBaselineChanges,`${field}: ${JSON.stringify(before)} → ${JSON.stringify(after)}`);
            }
        } catch (error) {
            if (request === waveRequest) waveBaselineStatus.textContent = error.message;
        }
    });

    function showMainsFrequency(result) {
        mainsEvidence.hidden = !result;
        mainsReference.hidden = result?.status !== 'observed';
        mainsReference.reset();
        clearMainsComparison();
        mainsWindows.replaceChildren();
        mainsStatus.textContent = '';
        if (!result) return;
        const summary = {
            'too-short':'At least eight seconds of audio are needed.',
            'audio-unavailable':'No audio was available for this check.',
            observed:`Observed a component near ${result.nominal_hz} Hz in ${result.observed_windows} of ${result.windows.length} windows.`,
            abstain:`No window supported a frequency estimate near ${result.nominal_hz} Hz.`,
        };
        mainsStatus.textContent = summary[result.status];
        const reasons = {'no-prominent-component':'weak or off-band', 'harmonics-disagree':'harmonics disagree'};
        for (const window of result.windows) {
            const reading = window.status === 'observed' ? `${window.frequency_hz.toFixed(3)} Hz` : reasons[window.reason];
            addLine(mainsWindows, `${window.start_seconds} to ${window.end_seconds} s · ${reading}`);
        }
    }

    function clearMainsComparison() {
        mainsRequest += 1;
        mainsComparison = null;
        mainsReferenceStatus.textContent = '';
    }

    mainsReferenceFile.addEventListener('change', clearMainsComparison);
    mainsReferenceOffset.addEventListener('input', clearMainsComparison);
    mainsReference.addEventListener('submit', async event => {
        event.preventDefault();
        const file = mainsReferenceFile.files[0];
        const trace = currentReport?.mains_frequency;
        if (!file || trace?.status !== 'observed') return;
        const request = ++mainsRequest;
        mainsComparison = null;
        mainsReferenceStatus.textContent = 'Comparing against the selected local reference…';
        try {
            if (file.size > 256 * 1024 || !/[.]csv$/i.test(file.name)) {
                throw new Error('Choose a reference CSV up to 256 KiB.');
            }
            const offset = mainsReferenceOffset.valueAsNumber;
            const bytes = await file.arrayBuffer();
            const csv = new TextDecoder('utf-8', {fatal:true}).decode(bytes);
            const reference = window.aemMainsReference.parseCsv(csv, trace.nominal_hz);
            const result = window.aemMainsReference.compare(trace, reference, offset);
            const reference_sha256 = await sha256Hex(bytes);
            if (request !== mainsRequest) return;
            mainsComparison = {...result, reference_sha256, source_sha256:currentReport.asset.sha256};
            mainsReferenceStatus.textContent = result.status === 'compared'
                ? `${result.paired_windows} of ${result.observed_audio_windows} observed windows paired · mean difference ${result.mean_absolute_residual_mhz} mHz. Reference origin awaits review.`
                : 'No observed window aligns with a sufficiently dense part of the selected reference.';
        } catch (error) {
            if (request === mainsRequest) mainsReferenceStatus.textContent = error.message;
        }
    });

    fileInput.addEventListener('change', async () => {
        const file = fileInput.files[0];
        if (!file) return;
        currentReport = null;
        expectedFingerprint.value = '';
        reportVerification();
        expectedFingerprint.removeAttribute('aria-invalid');
        fingerprintComparison.textContent = '';
        linkedComparison = null;
        linkedComparisonRequest += 1;
        linkedReportStatus.textContent = '';
        linkedReportCheck.hidden = true;
        evidence.hidden = true;
        waveRequest += 1;
        waveComparison = null;
        showWaveStructure(null);
        showStudioIntervals(null);
        showMainsFrequency(null);
        fileInput.disabled = true;
        inspectionStatus.textContent = 'Verifying the received file…';
        try {
            const supported = /\.(wav|mp3|flac|m4a|mp4|mov)$/i.exec(file.name);
            if (!supported) throw new Error('Choose a WAV, MP3, FLAC, M4A, MP4 or MOV file.');
            const extension = supported[1];
            const parameters = new URLSearchParams({extension, audioseal: audioseal.checked ? 'true' : 'false'});
            if (audioseal.checked && audiosealStart.value !== '') {
                const startMs = Math.round(audiosealStart.valueAsNumber * 1000);
                if (!audiosealStart.validity.valid || !Number.isSafeInteger(startMs)) {
                    throw new Error('Enter a nonnegative start time in seconds.');
                }
                parameters.set('audioseal_start_ms', String(startMs));
            }
            if (mains.value) parameters.set('mains', mains.value);
            const response = await fetch(`/api/media-verification?${parameters}`, {
                method: 'POST',
                headers: {'Content-Type': 'application/octet-stream'},
                body: file,
            });
            if (!response.ok) throw new Error(await readApiError(response, 'Verification failed.'));
            const report = await response.json();
            const result = report.credentials;
            const detail = [
                messages[result.status] || 'Verification did not complete.',
                result.timestamp_trusted && !result.trust_snapshot_expired && trustedTimestamp,
                result.trust_snapshot_expired && 'The built-in trust lists have expired. Update AudioEnhancerMAX to verify the signer and timestamp trust.',
                result.signer && `Issuer: ${result.signer}.`,
                result.actions?.length && `Actions: ${result.actions.join(', ')}.`,
                result.failure_codes?.length && `Checks: ${result.failure_codes.join(', ')}.`,
            ].filter(Boolean);
            inspectionStatus.textContent = detail.join(' ');
            fingerprint.textContent = report.asset.sha256;
            processingReport.hidden = !result.processing_report_sha256;
            linkedReportCheck.hidden = !normalizeFingerprint(result.processing_report_sha256);
            const referenceLabel = ['trusted', 'valid'].includes(result.status)
                ? 'Processing report SHA-256 claimed in the manifest' : 'Unverified processing report SHA-256';
            processingReport.textContent = result.processing_report_sha256
                ? `${referenceLabel}: ${result.processing_report_sha256}` : '';
            const declaredSteps = result.declared_processing_steps || [];
            const stepResult = {changed: 'signal changed', unchanged: 'no signal change', unknown: 'effect unrecorded'};
            declaredProcessing.hidden = declaredSteps.length === 0;
            declaredProcessing.textContent = declaredSteps.length
                ? `Processing declared by the signer: ${declaredSteps.map(({step, result}) =>
                    `${step.replaceAll('_', ' ')} (${stepResult[result]})`).join(' · ')}`
                : '';
            showAudio(report.audio);
            const measurement = report.watermark;
            watermarkDetails.hidden = !measurement;
            if (measurement) {
                const status = {
                    detector_unavailable: 'Install the verified AudioSeal detector package to run this check.',
                    audio_too_short: 'AudioSeal needs at least one second of audio.',
                    window_requires_wave: 'Choose a WAV to set the AudioSeal start time.',
                    unsupported_wave_window: 'This WAV format cannot be measured at a selected offset.',
                    window_outside_audio: 'The selected start time is at or beyond the end of the WAV.',
                };
                watermarkDetails.textContent = measurement.status === 'measured'
                    ? `Experimental AudioSeal 16-bit · ${(100 * measurement.fraction_above_signal_threshold).toFixed(1)}% of analyzed samples above the signal threshold over ${measurement.analyzed_seconds} s. This measures an AudioSeal signal only.`
                    : status[measurement.status] || 'AudioSeal measurement could not be completed.';
                if (measurement.status === 'measured' && measurement.method === 'selected_wave_pcm_window_v1') {
                    const rate = measurement.source_sample_rate_hz;
                    const first = (measurement.first_source_frame / rate).toFixed(3);
                    const end = (measurement.end_source_frame_exclusive / rate).toFixed(3);
                    watermarkDetails.textContent += ` Source range ${first} to ${end} s.`;
                }
            }
            delete report.audio.waveform_peak;
            currentReport = report;
            reportVerification();
            showWaveStructure(report.structure);
            showStudioIntervals(report.credentials?.studio_intervals);
            showMainsFrequency(report.mains_frequency);
            evidence.hidden = false;
        } catch (error) {
            inspectionStatus.textContent = error.message;
        } finally {
            fileInput.value = '';
            fileInput.disabled = false;
        }
    });

    downloadReport.addEventListener('click', () => {
        if (!currentReport) return;
        const expected = normalizeFingerprint(expectedFingerprint.value);
        const report = {...currentReport};
        if (expected) report.fingerprint_comparison = compareFingerprint(expected, currentReport.asset.sha256);
        if (linkedComparison) report.linked_report_comparison = linkedComparison;
        if (waveComparison) report.structure_comparison = waveComparison;
        if (mainsComparison) report.mains_frequency = {...report.mains_frequency, reference_comparison:mainsComparison};
        const json = new Blob([JSON.stringify(report, null, 2) + '\n'], {type: 'application/json'});
        const url = URL.createObjectURL(json);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = `media-verification-${currentReport.asset.sha256.slice(0, 12)}.json`;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
    });

    exportButton.addEventListener('click', async () => {
        if (signing || !canSign || !state.fileId || !state.hasProcessed || state.isProcessing || !state.processedRevision) return;
        const fileId = state.fileId;
        const revision = state.processedRevision;
        const formatPicker = document.getElementById('compliance-format');
        const format = formatPicker.value;
        const version = state.processedVersion;
        const isCurrent = () => fileId === state.fileId && revision === state.processedRevision &&
            version === state.processedVersion && format === formatPicker.value;
        signing = true;
        exportButton.disabled = true;
        exportStatus.textContent = 'Signing and verifying a copy…';
        try {
            const response = await fetch(`/api/content-credentials/export/${encodeURIComponent(fileId)}`, {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({format, version, revision}),
            });
            if (!response.ok) throw new Error(await readApiError(response, 'Signed export failed.'));
            const blob = await response.blob();
            if (!isCurrent()) {
                exportStatus.textContent = 'The result or format changed. Export the current selection to continue.';
                return;
            }
            const url = URL.createObjectURL(blob);
            const anchor = document.createElement('a');
            anchor.href = url;
            anchor.download = `AudioEnhancerMAX-${revision.slice(0, 8)}-credentials.${format}`;
            document.body.appendChild(anchor);
            anchor.click();
            anchor.remove();
            setTimeout(() => URL.revokeObjectURL(url), 30000);
            window.aemWorkspace?.refreshHistory?.();
            exportStatus.textContent = [
                messages[response.headers.get('X-Content-Credentials')],
                response.headers.get('X-C2PA-Timestamp') === 'trusted' && trustedTimestamp,
            ].filter(Boolean).join(' ');
        } catch (error) {
            exportStatus.textContent = isCurrent() ? error.message : '';
        } finally {
            signing = false;
            exportButton.disabled = !canSign;
        }
    });

    window.aemCredentialsReady = refreshAvailability().catch(() => {});
})();
