const assert = require('node:assert/strict');
const test = require('node:test');
const { installFrontendGlobals } = require('./fixtures/frontend_globals.cjs');

function harness(t) {
  const elements = new Map();
  function makeElement() {
    return {
      style: {}, dataset: {}, classList: { add() {}, remove() {}, toggle() {} },
      lastChild: {}, innerHTML: '', textContent: '', children: [],
      querySelector() { return makeElement(); },
      querySelectorAll() { return []; },
      setAttribute() {}, removeAttribute() {}, options: [], selectedOptions: [],
      appendChild(child) { this.children.push(child); return child; },
      append(...children) { this.children.push(...children); },
    };
  }
  const document = {
    head: makeElement(), createElement: makeElement, addEventListener() {},
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, makeElement());
      return elements.get(id);
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  const page = { document, navigator: { clipboard: {} }, fetch: async () => { throw Error('unexpected request'); } };
  installFrontendGlobals(t, {
    document, navigator: page.navigator,
    window: { addEventListener() {}, location: { protocol: 'http:', host: 'localhost' } },
    WebSocket: class { close() {} },
    fetch(url, args) {
      if (url === '/api/health') return Promise.resolve({ json: async () => ({}) });
      if (url === '/api/cluster/status') return Promise.resolve({ json: async () => ({ online_workers: 0 }) });
      return page.fetch(url, args);
    },
  });
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  delete require.cache[require.resolve('../frontend/js/app.js')];
  const { state, options, ...actions } = require('../frontend/js/app.js');
  return Object.assign(page, actions, { stateRef: state, optionsRef: options });
}

test('starting a failed job removes the prior downloadable result', async(t)=>{
  const c=harness(t); Object.assign(c.stateRef,{fileId:'one',hasProcessed:true,processedRevision:'old',processedUrl:'/old.wav'});
  let destroyed=false;c.stateRef.wavesurferProcessed={stop(){},destroy(){destroyed=true}};
  c.fetch=async()=>({ok:false,json:async()=>({detail:'interrupted'})});
  await c.startProcessing();
  assert.equal(c.stateRef.hasProcessed,false);assert.equal(c.stateRef.processedRevision,null);assert.equal(destroyed,true);assert.equal(c.stateRef.isProcessing,false);
});
test('an old compliance response cannot replace new-revision evidence', async(t)=>{
  const c=harness(t);Object.assign(c.stateRef,{fileId:'one',hasProcessed:true,processedRevision:'old'});
  let finish;c.fetch=()=>new Promise(resolve=>{finish=resolve});
  const pending=c.loadDeliveryCompliance();c.stateRef.processedRevision='new';
  finish({ok:true,json:async()=>({revision:'old'})});await pending;assert.equal(c.stateRef.deliveryCompliance,null);
});
test('download is unavailable while processing and without a completed result', async(t)=>{
  const c=harness(t);Object.assign(c.stateRef,{fileId:'one',hasProcessed:true,processedRevision:'old',isProcessing:true});
  await c.downloadFile('mp3');c.stateRef.isProcessing=false;c.stateRef.hasProcessed=false;await c.downloadFile('wav');
});
test('a completed response for a replaced file is discarded', async(t)=>{
  const c=harness(t);Object.assign(c.stateRef,{fileId:'one'});let finish;
  c.fetch=()=>new Promise(resolve=>{finish=resolve});const pending=c.startProcessing();c.stateRef.fileId='two';
  finish({ok:true,json:async()=>({revision:'old',format:'wav',output_url:'/old.wav'})});await pending;
  assert.equal(c.stateRef.hasProcessed,false);assert.equal(c.stateRef.processedUrl,null);
});

test('unreadable privacy preferences disable controls and explain how to recover', async(t)=>{
  const c=harness(t);
  const safe={external_services_allowed:false,ollama_editorial_allowed:false,trusted_lan_processing_allowed:false,
    status:'invalid',warning:'Saved privacy preferences could not be read. Review and save your choices.'};
  c.fetch=async()=>({ok:true,json:async()=>safe});
  await c.loadRuntimePrivacySettings();
  assert.equal(c.document.getElementById('setting-external-services').checked,false);
  assert.equal(c.document.getElementById('setting-ollama-editorial').checked,false);
  assert.equal(c.document.getElementById('setting-offload-dsp').disabled,true);
  assert.equal(c.document.getElementById('privacy-settings-status').textContent,safe.warning);
  const [warning] = c.document.getElementById('toast-container').children;
  assert.equal(warning.className, 'toast warning');
  assert.equal(warning.children[1].textContent, safe.warning);
  c.document.getElementById('setting-ollama-editorial').checked=true;
  c.fetch=async(url,options)=>({ok:true,json:async()=>JSON.parse(options.body)});
  await c.saveRuntimePrivacySettings();
  assert.equal(c.stateRef.runtimePrivacy.ollama_editorial_allowed,true);
  assert.equal(c.stateRef.runtimePrivacy.external_services_allowed,false);
  assert.match(c.document.getElementById('privacy-settings-status').textContent,/Saved locally/);
});

test('processing selects preserve format strings and parse numeric sample rates', (t) => {
  const c = harness(t);
  c.document.querySelectorAll = () => [
    { dataset: { option: 'output_format' }, value: 'wav' },
    { dataset: { option: 'target_sample_rate' }, value: '48000' },
  ];
  c.updateOptions();
  assert.equal(c.optionsRef.output_format, 'wav');
  assert.equal(c.optionsRef.target_sample_rate, 48000);
});

test('clipboard feedback reflects whether the transcript was actually copied', async (t) => {
  const c = harness(t);
  c.document.getElementById('transcript-output').textContent = 'Spoken text';
  c.navigator.clipboard.writeText = async text => assert.equal(text, 'Spoken text');
  await c.copyTranscript();
  c.navigator.clipboard.writeText = async () => { throw Error('Denied'); };
  await c.copyTranscript();
  const messages = c.document.getElementById('toast-container').children;
  assert.deepEqual(messages.map(entry => entry.className), ['toast info', 'toast error']);
});
