import assert from "node:assert/strict";
import M from "../static/bench-model.js";
import {registry} from "./bench_registry.mjs";

const rows = registry();
const row = rows.find(d => d.id === "x3s");
const sony = rows.find(d => d.id === "x3pros");
for (const mode of ["keybtn", "id99"]) {
  assert.deepEqual(M.validOptions(sony, {mode, native_ttl:true, id99_ttl:false}), {mode, native_ttl:false});
  assert.deepEqual(M.validOptions(sony, {mode, native_ttl:false, id99_ttl:true}), {mode, native_ttl:false});
}
const original = {min_power:"1024",preset:false,missing:true};
const settings = {queue:["x3s"],done:[],key:"D789",secret:"",autoFetch:true};
const request = (edits,extra={}) => M.directRequest(row,{dry_run:true},{...settings,...extra},edits);
assert.deepEqual(request(original).options,{min_power:"1024",preset:false});
for (const edits of [{},{foo:true},{min_power:"256"},{min_power:"512"},{preset:"false"},{min_power:null}]) {
  assert.equal("options" in request(edits),false);
}
assert.equal(request({min_power:"stock"}).options.min_power,"stock");
const detached = request(original);
detached.options.preset = true;
detached.queue.length = 0;
assert.equal(original.preset,false);
assert.deepEqual(settings.queue,["x3s"]);
const restore = request(original,{stock:true});
assert.equal(restore.mode,"stock");
for (const k of ["options","key","ar_secret","unified_config"]) assert.equal(k in restore,false);
for (const device of rows) {
  for (const spec of device.options || []) {
    for (const choice of M.optionValues(spec)) {
      const edits = {[spec.id]:choice.value};
      const result = M.directRequest(device,{dry_run:true},settings,edits);
      assert.deepEqual(result.options,edits,device.id + " " + spec.id);
    }
  }
}
const x3c = rows.find(d => d.id === "x3c");
assert.deepEqual(M.batchPatch(x3c, {native_ttl:false}), {native_ttl:false});
assert.deepEqual(M.validOptions(x3c, {canon_ttl:false}), {native_ttl:false});
assert.deepEqual(M.validOptions(x3c, {native_ttl:false,canon_ttl:true}), {native_ttl:false});
assert.deepEqual(M.validOptions(row, {canon_ttl:false}), {});
assert.deepEqual(M.directRequest(x3c,{dry_run:true},settings,{canon_ttl:false}).options,{native_ttl:false});
console.log("PASS real choices, stale/unknown values, false, independent snapshots and restore");
