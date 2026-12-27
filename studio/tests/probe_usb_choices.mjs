// Exercise the actual mixed-queue UI and outgoing direct-build payload.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const src = fs.readFileSync(new URL('../static/app.js', import.meta.url), 'utf8');
const html = fs.readFileSync(new URL('../static/index.html', import.meta.url), 'utf8');
const form = html.match(/<select id="fl-cfg-usbtrig"[^>]*>([\s\S]*?)<\/select>/)[1];
assert.deepEqual([...form.matchAll(/value="(\w+)"/g)].map(m => m[1]), ['default', 'on', 'off']);
const initial = src.match(/unified: (\{\n +min_power:[\s\S]*?\n +\}),/)[1];
const functions = [
  'loadFlasherPrefs', 'saveFlasherPrefs', 'syncFlasherUnifiedDOM', 'flasherEffectiveCapsForDevice',
  'flasherRunDirect', 'optionDefaultOf', 'optionIdOf', 'normalizeDeviceOptions', 'sanitizeDevOptionsForDevice',
  'powerResolution', 'powerLabel',
].map(name => {
  const start = src.indexOf('  function ' + name + '(');
  assert.ok(start >= 0, name);
  return src.slice(start, src.indexOf('\n  }', start) + 4);
}).join('\n');
const from = src.indexOf('    var unifiedBindings = [');
const to = src.indexOf('    Array.prototype.forEach.call(document.querySelectorAll', from);
assert.ok(from > 0 && to > from);
const noop = () => {};
const boards = ['x1tc', 'x3pros', 'x3s', 'x2tc', 'ad300'].map((id, i) => ({
  id, options: i === 4 ? [] : [{ id: 'usb_trigger', type: 'bool', default: i >= 2 }],
}));
const select = { addEventListener: (name, callback) => { assert.equal(name, 'change'); select.change = callback; } };
let storage, body;
const ctx = vm.createContext({
  state: { deviceOptions: {}, flasher: { directKind: 'patch', queue: boards.map(d => d.id), done: [] } },
  document: { querySelectorAll: () => [] }, FL_PREFS_KEY: 'test',
  window: { localStorage: { getItem: () => storage, setItem: (_, value) => { storage = value; } } },
  $: name => name === 'fl-cfg-usbtrig' ? select : null, syncPowerRangeDOM: noop, syncStandaloneLights: noop,
  cancelFlasherCountdown: noop, updateFlasherWatchPill: noop, renderFlasherQueue: noop, renderFlasherCompatibility: noop,
  flasherIsJobActive: () => false, isFlasherUnifiedReady: () => true, deviceById: id => boards.find(d => d.id === id),
  resolveDirectPrimaryTarget: () => ({}), flasherFindUsbById: () => ({ id: 'test' }),
  apiPost: (url, value) => {
    assert.equal(url, '/api/flasher/direct-flash');
    body = JSON.parse(JSON.stringify(value));
    return { then: () => ({ catch: noop }) };
  },
});
vm.runInContext(functions + '\nstate.flasher.unified = ' + initial + ';\n' + src.slice(from, to), ctx);
function check(expected) {
  ctx.syncFlasherUnifiedDOM();
  assert.equal(select.value, expected === undefined ? 'default' : expected ? 'on' : 'off');
  for (const [i, target] of boards.entries()) {
    const panel = ctx.state.deviceOptions[target.id]?.usb_trigger;
    const actual = ctx.flasherEffectiveCapsForDevice(target).some(x => x.text === 'USB 引闪');
    assert.equal(actual, i < 4 && (panel ?? expected ?? (i >= 2)), target.id);
    body = null;
    ctx.flasherRunDirect(target.id, 'test', null, true);
    assert.equal(body.unified_config.usb_trigger, expected);
    assert.equal(body.options?.usb_trigger, panel);
  }
}
check();
for (const previous of [true, 'true', false]) {
  storage = JSON.stringify({ unified: { usb_trigger: previous } });
  ctx.loadFlasherPrefs();
  check(previous === false ? false : undefined);
}
ctx.state.deviceOptions = { x3pros: { usb_trigger: true }, x3s: { usb_trigger: false } };
for (const [key, expected] of [['on', true], ['off', false], ['default', undefined]]) {
  select.value = key;
  select.change();
  check(expected);
  ctx.state.flasher.unified = {};
  ctx.loadFlasherPrefs();
  check(expected);
}
console.log('USB per-model defaults, old preferences, overrides and direct queue requests passed');
