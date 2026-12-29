import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";

const controls = {pairingPreset: {value: "full-default"}, privateKey: {value: ""}};
const script = readFileSync(new URL("../static/fw_official.js", import.meta.url), "utf8");
const feed = runInNewContext(script + "\nofficialFirmware", {
  document: {getElementById: id => controls[id]}
});
const board = (id, mount, marker, container) => ({
  id, family: "X2T", mount, board: marker, generation: "G3", container
});
const rows = [
  board("x2tc", "C", "Z02", true), board("x2tc_z01", "C", "Z01", false),
  board("x2ts", "S", "Z01", false), board("x2ts_v1", "S", "无 Z01", false)
];
const buttons = [];
const groups = [];
feed.choices(rows, (_, title) => {
  const button = {title};
  return button;
}, group => groups.push(group), {append: button => buttons.push(button)});
buttons.forEach(b => b.onclick());
assert.equal(groups.length, 2);
assert.ok(groups[0].every(r => r.mount === "C"));
assert.ok(groups[1].every(r => r.mount === "S"));
assert.equal(feed.preferred(groups[0], {devices: []}).id, "x2tc");
const device = {protocol: "G3", driver_status: "ready", g3_v2: false};
const standard = {...board("x2tc_v1", "C", "标准版", false), searchBoard: "早期无标"};
assert.equal(feed.preferred([standard, ...groups[0]], {devices: [device]}).id, "x2tc_z01");
assert.equal(feed.preferred(groups[0], {devices: [device]}).id, "x2tc_z01");
const reported = {...device, g3_v2: true, g3_device_id: "X2T-C",
  match: {confidence: "hardware_exact", matched_device_id: "x2tc"}};
assert.equal(feed.preferred(groups[0], {devices: [reported]}).id, "x2tc");
assert.throws(() => feed.preferred(groups[1], {devices: [reported]}));
assert.throws(() => feed.preferred(groups[0], {devices: [{...reported, match: {blocked: true}}]}));
assert.throws(() => feed.preferred(groups[0], {devices: [device, reported]}));
assert.throws(() => feed.preferred(groups[0], {devices: [], busy: true}));

const body = {id: "x2ts", mode: "auto", panel: false};
assert.equal(feed.request(body).pairingProfile, "full-default");
assert.ok(!("pairingKey" in feed.request(body)));
controls.pairingPreset.value = "custom";
controls.pairingPreset.onchange();
assert.throws(() => feed.request(body));
controls.privateKey.value = "a17c";
assert.equal(feed.request(body).pairingKey, "A17C");
assert.equal(feed.request(body).pairingProfile, "custom");
assert.throws(() => feed.request({...body, mode: "file"}));
const delta = {...body, mode: "online", revision: "pinned", data: "input"};
assert.throws(() => feed.request(delta));
assert.throws(() => feed.request({...body, mode: "local", nativeTtl: true}));
controls.pairingPreset.value = "local-package";
controls.pairingPreset.onchange();
assert.equal(controls.privateKey.value, "");
assert.throws(() => feed.request(body));
assert.equal(feed.request(delta).revision, "pinned");
assert.equal(feed.request(delta).data, "input");
assert.equal(feed.request(delta).pairingProfile, "local-package");
assert.equal(feed.request({...body, mode: "local", nativeTtl: true}).nativeTtl, true);
controls.pairingPreset.value = "file-as-is";
controls.pairingPreset.onchange();
assert.equal(feed.request({...body, mode: "file"}).pairingProfile, "file-as-is");
assert.ok(!("pairingKey" in feed.request({...body, mode: "file"})));
assert.throws(() => feed.request(delta));
