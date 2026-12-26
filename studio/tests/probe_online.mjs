// Run the real picker and queue resolver without a browser, network or USB.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const app = readFileSync(new URL('../static/app.js', import.meta.url), 'utf8');
const html = readFileSync(new URL('../static/index.html', import.meta.url), 'utf8');
const elements = {};
for (const [, id] of html.matchAll(/id="(fl-online-[a-z]+|fl-opt-force|fl-opt-dryrun)"/g)) {
  elements[id] = {value: '', checked: false};
}
const select = elements['fl-online-target'];
select.replaceChildren = function () { this.options = []; this.value = ''; };
select.add = function (option) {
  if (!this.options.length) this.value = option.value;
  this.options.push(option);
};
const state = {flasher: {queue: ['ad200a'], sourceMode: 'direct'}};
const rows = [
  {id: 'ad200a', model: 'AD200 Pro (VerA)', filename: 'AD200A.dfu', sha256: 'a'},
  {id: 'x2ts', model: 'X2T S', filename: 'X2T-Z01.bin', sha256: 'b'}
];
let loaded;
const ctx = {
  state, $: id => elements[id], flasherIsJobActive: () => false,
  Option: function (label, value) { Object.assign(this, {label, value}); },
  flasherSelectedDevice: () => ({match: {confidence: 'hardware_mismatch'}}),
  setFlasherSourceMode: mode => { state.flasher.sourceMode = mode; },
  flasherApplyInspectResult: result => { loaded = result.token; },
  apiPost: async (path, body) => {
    if (path === '/api/flasher/catalog') return {source: 'https://test/manifest.json', targets: rows, version: 'test'};
    assert.equal(path, '/api/flasher/download');
    assert.equal(body.id, 'x2ts');
    assert.equal(body.sha256, 'b');
    return {token: 'verified'};
  }
};
function section(start, end) {
  const from = app.indexOf('  function ' + start + '(');
  return app.slice(from, app.indexOf('  function ' + end + '(', from));
}
vm.runInNewContext(section('bindOnlineFirmware', 'bindFlasherEvents') +
  section('resolveDirectPrimaryTarget', 'renderFlasherCompatibility'), ctx);
assert.equal(ctx.resolveDirectPrimaryTarget().kind, 'mismatch');
elements['fl-opt-force'].checked = true;
assert.equal(ctx.resolveDirectPrimaryTarget().deviceId, 'ad200a');
ctx.bindOnlineFirmware();
await new Promise(resolve => setImmediate(resolve));
assert.equal(select.options.length, 2);
elements['fl-online-query'].value = 'X2T Z01';
elements['fl-online-query'].oninput();
assert.equal(select.options.length, 1);
await elements['fl-online-load'].onclick();
assert.equal(state.flasher.sourceMode, 'file');
assert.equal(loaded, 'verified');
console.log('PASS 在线清单、搜索、下载载入与手动选版');
