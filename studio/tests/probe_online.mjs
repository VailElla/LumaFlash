// Search and input constraints without a browser, USB, external network or real files.
// test_ui.mjs additionally drives these operations through the rendered app and fake endpoints.
import assert from "node:assert/strict";
import M from "../static/bench-model.js";

const catalog = {source:"https://example.invalid/manifest.json",targets:[
  {id:"ad200a",model:"AD200 Pro (VerA)",filename:"AD200A.dfu",sha256:"a"},
  {id:"x2ts",model:"X2T S",mount:"S",board:"Z01",filename:"X2T-Z01.bin",sha256:"b"},
  {id:"x2ts_v1",model:"X2T S",mount:"S",board:"无 Z01",filename:"X2T-early.bin",sha256:"c"}
]};
for (const query of ["X2T S Z01","x2t z01","Ｘ２Ｔ　Ｚ０１"]) {
  assert.deepEqual(catalog.targets.filter(v => M.matches(v,query)),[catalog.targets[1]]);
}
assert.equal(M.matches(catalog.targets[1],"X2T C"),false);
const request = M.downloadRequest(catalog,catalog.targets[1]);
assert.deepEqual(request,{source:catalog.source,id:"x2ts",sha256:"b"});
assert.deepEqual(M.downloadRequest(catalog,catalog.targets[1],"AQIDBA=="),{...request,base:"AQIDBA=="});
assert.equal(M.baseAllowed("studio.example.org",{size:4},{base_size:4}),false);
assert.equal(M.baseAllowed("127.0.0.1",{size:3},{base_size:4}),false);
assert.equal(M.baseAllowed("localhost",{size:0},{base_size:0}),false);
assert.equal(M.baseAllowed("localhost",{size:17000000},{base_size:17000000}),false);
for (const host of ["localhost","127.0.0.1","[::1]"]) assert.equal(M.baseAllowed(host,{size:4},{base_size:4}),true);
const mismatch = {match:{confidence:"hardware_mismatch",blocked:true}};
assert.equal(M.resolveTarget(mismatch,["ad200a"],[]).kind,"mismatch");
assert.deepEqual(M.resolveTarget(mismatch,["ad200a"],[],"",true),{kind:"manual",deviceId:"ad200a"});
const connected = {match:{confidence:"hardware_exact",hardware_verified:true,matched_device_id:"x2ts"}};
assert.deepEqual(M.resolveTarget(connected,["ad200a","x2ts"],[]),{kind:"exact",deviceId:"x2ts"});
assert.equal(M.resolveTarget(connected,["ad200a","x2ts"],["x2ts"]).kind,"mismatch");
assert.equal(M.resolveTarget(connected,["x2ts"],["x2ts"]).kind,"empty");
assert.equal(M.resolveTarget(connected,["x2ts","ad200a"],[],"ad200a").kind,"mismatch");
console.log("PASS online catalog, board filters, source binding, local base input and queue resolution");
