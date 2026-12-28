import assert from "node:assert/strict";
import M from "../static/bench-model.js";
import {registry} from "./bench_registry.mjs";

const devices = registry();
const family = pattern => devices.filter(d => pattern.test(d.id));
const trigger = family(/^(x2t|xpro2)/);
const x3 = family(/^x3/);
assert.equal(trigger.length,16);
assert.equal(x3.length,11);
for (const [rows, expected] of [[trigger,"256"], [x3,"512"]]) {
  assert.equal(M.stockLabel(rows),"原版（1/" + expected + "）");
  for (const row of rows) {
    assert.equal(M.stockLabel([row]),"原版（1/" + expected + "）",row.id);
    const patch = M.batchPatch(row,{min_power:"stock"});
    assert.deepEqual(patch,{min_power:expected === "256" ? "256" : "stock"},row.id);
    const summary = row.feature_summary.added_features.find(f => f.name === "手动功率范围");
    assert.match(summary.effect,/随机型不同/);
    assert.doesNotMatch(summary.effect,/1\/(256|512)/);
  }
}
for (const rows of [[],[undefined],[{}],[...trigger,...x3],[x3[0],{}]]) {
  assert.equal(M.stockLabel(rows),"原版（按机型）");
}
for (const row of devices) {
  for (const [axis,table] of Object.entries(row.power)) {
    for (const [value, entry] of Object.entries(table)) {
      assert.deepEqual(M.batchPatch(row,{[axis]:value}),entry.patch,row.id + " " + axis + " " + value);
    }
  }
}
console.log("PASS all model power tables, original limits and mixed selections");
