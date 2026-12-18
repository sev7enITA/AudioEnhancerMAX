const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const context = {window:{}};
vm.runInNewContext(fs.readFileSync('frontend/js/mains-reference.js','utf8'),context);
const {parseCsv, compare} = context.window.aemMainsReference;

test('grid reference comparison measures only the supplied alignment and comparable windows', () => {
    const reference = parseCsv('reference_seconds,frequency_hz\n14,50.100\n15,50.112\n20,50.120\n',50);
    const trace = {windows:[
        {status:'observed',start_seconds:0,end_seconds:8,frequency_hz:50.107},
        {status:'observed',start_seconds:4,end_seconds:12,frequency_hz:50.121},
        {status:'abstain',start_seconds:8,end_seconds:16},
    ]};
    const result = compare(trace,reference,10.5);
    assert.equal(result.paired_windows,1);
    assert.equal(result.observed_audio_windows,2);
    assert.equal(result.windows[0].reference_hz,50.106);
    assert.equal(result.windows[0].signed_residual_mhz,1);
    assert.equal(result.windows[1].reason,'reference-gap-or-outside-range');
    assert.equal(result.reference_attestation,'unconfirmed');
    assert.equal(result.mean_absolute_residual_mhz,1);
    assert.equal(compare(trace,reference,-7).status,'abstain');
});

test('reject duplicate times, invalid numeric data, and observations outside the selected band', () => {
    for (const body of ['0,50\n0,50','0,50\n1,NaN','0,50\n1,60','0,50.2\n1,50,extra']) {
        assert.throws(()=>parseCsv('reference_seconds,frequency_hz\n'+body,50),/Invalid reference line/);
    }
    assert.throws(()=>parseCsv('date,grid\n1,50',50),/Use two to 10,000 rows/);
});
