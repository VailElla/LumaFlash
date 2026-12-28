import assert from "node:assert/strict";
import M from "../static/bench-model.js";
import {registry} from "./bench_registry.mjs";

const rows = registry();
const optional = rows.filter(row => M.fieldValue(row,"preset") !== undefined);
assert.deepEqual(optional.map(r => r.id).sort(), ["x3c","x3f","x3l","x3n","x3o","x3s"]);
for (const row of optional) {
  assert.equal(row.capabilities.preset_capacity,4);
  assert.equal(M.fieldValue(row,"preset"),true);
  assert.equal(M.fieldValue(row,"preset",{preset:false}),false);
  assert.deepEqual(M.batchPatch(row,{preset:false}),{preset:false});
  assert.equal(M.batchValue(row,"preset",{preset:false},{preset:true}),true);
}
const integrated = rows.filter(r => r.id.startsWith("x3pro"));
assert.equal(integrated.length,5);
for (const row of integrated) {
  assert.equal(row.capabilities.preset_capacity,8);
  assert.equal(M.fieldValue(row,"preset",{preset:true}),undefined);
  assert.deepEqual(M.batchPatch(row,{preset:true}),{});
}
for (const row of rows) {
  for (const spec of row.options || []) {
    assert.equal(M.fieldValue(row,spec.id),spec.default,row.id + " " + spec.id);
    assert.ok(M.optionValues(spec).some(c => c.value === spec.default), spec.id);
  }
}
console.log("PASS optional vs built-in presets and complete registry defaults");
