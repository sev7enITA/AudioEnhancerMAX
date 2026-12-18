(() => {
    'use strict';

    const header = 'reference_seconds,frequency_hz';
    const decimal = /^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$/;
    const maxRows = 10_000;
    const maxGapSeconds = 2;

    function parseCsv(value, nominal) {
        const [first, ...lines] = value.trim().split(/\r?\n/);
        if (first?.trim() !== header || lines.length < 2 || lines.length > maxRows) {
            throw new Error('Use two to 10,000 rows with the header reference_seconds,frequency_hz.');
        }
        let previousTime = -1;
        return lines.map((line, index) => {
            const values = line.split(',').map(field => field.trim());
            const [time, hz] = values.map(Number);
            if (values.length !== 2 || !values.every(field => decimal.test(field))
                || !Number.isFinite(time) || time < 0 || time <= previousTime
                || !Number.isFinite(hz) || Math.abs(hz - nominal) > 2) {
                throw new Error(`Invalid reference line ${index + 2}. Use increasing seconds and frequencies near ${nominal} Hz.`);
            }
            previousTime = time;
            return {time, hz};
        });
    }

    function compare(trace, reference, offset) {
        if (!Number.isFinite(offset)) throw new Error('Enter the reference time that corresponds to audio time zero.');
        const windows = [];
        let i = 1;
        for (const window of trace.windows) {
            if (window.status !== 'observed') continue;
            const midpoint = (window.start_seconds + window.end_seconds) / 2;
            const aligned = midpoint + offset;
            while (i < reference.length - 1 && reference[i].time < aligned) i++;
            const [left, right] = [reference[i - 1], reference[i]];
            const windowResult = {
                audio_midpoint_seconds: midpoint,
                reference_seconds: aligned,
                observed_hz: window.frequency_hz,
            };
            const exact = aligned === left.time ? left.hz : aligned === right.time ? right.hz : null;
            const gap = right.time - left.time;
            if (exact === null && (aligned < left.time || aligned > right.time || gap > maxGapSeconds)) {
                windows.push({...windowResult, status:'abstain', reason:'reference-gap-or-outside-range'});
                continue;
            }
            const hz = exact ?? (left.hz + (right.hz - left.hz) * (aligned - left.time) / gap);
            windows.push({
                ...windowResult, status:'compared', reference_hz:Number(hz.toFixed(5)),
                signed_residual_mhz:Number(((window.frequency_hz - hz) * 1000).toFixed(2)),
            });
        }
        const compared = windows.filter(window => window.status === 'compared');
        const mean = compared.length
            ? compared.reduce((sum, window) => sum + Math.abs(window.signed_residual_mhz), 0) / compared.length
            : null;
        return {
            method:'operator-offset-window-midpoint-linear-v1',
            status:compared.length ? 'compared' : 'abstain',
            offset_seconds:offset, maximum_interpolation_gap_seconds:maxGapSeconds,
            reference_rows:reference.length, paired_windows:compared.length, observed_audio_windows:windows.length,
            mean_absolute_residual_mhz:mean === null ? null : Number(mean.toFixed(2)),
            reference_attestation:'unconfirmed', review_status:'pending-human-review', windows,
        };
    }

    window.aemMainsReference = {parseCsv, compare};
})();
