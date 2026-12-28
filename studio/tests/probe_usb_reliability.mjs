// Deterministic timer and transport boundary for the production job monitor.
import assert from "node:assert/strict";
import M from "../static/bench-model.js";

const device = {id:"g2:a",protocol:"G2",hardware_key:"port:1"};
const file = {token:"selected",verify:true};
const first = M.sourceFingerprint(device,file);
for (const change of [{id:"g2:b"},{protocol:"G3"},{hardware_key:"port:2"}]) {
  assert.notEqual(M.sourceFingerprint({...device,...change},file),first);
}
for (const change of [{token:"new"},{verify:false},{force:true}]) {
  assert.notEqual(M.sourceFingerprint(device,{...file,...change}),first);
}
const replies = [], timers = [], requests = [], events = [];
const state = {done:new Set(),written:new Set(),skipped:new Set(),auto:true};
const target = {id:"x3s",hardware:"slot1"};
const watcher = new M.JobMonitor(async id => {
  requests.push(id);
  const answer = replies.shift();
  if (answer instanceof Error) throw answer;
  return answer;
}, (job,retries) => {
  events.push([job?.status,retries]);
  if (job) M.settle(job,target,state);
}, (callback,delay) => timers.push({callback,delay}));

async function tick(ms) {
  const step = timers.shift();
  assert.equal(step.delay,ms);
  await step.callback();
}

const running = {job_id:"active",status:"running"};
replies.push(Error("offline"),Error("offline"),running,{...running,status:"error"});
watcher.follow(running);
await tick(240);
await tick(500);
assert.equal(state.auto,true);
assert.deepEqual(events.at(-1),[undefined,2]);
await tick(1000);
await tick(240);
assert.deepEqual(requests,Array(4).fill("active"));
assert.equal(state.auto,false);
assert.equal(timers.length,0);
assert.equal(state.done.size,0);
state.auto = true;
replies.push(Object.assign(Error("lost"),{status:404}));
watcher.follow({job_id:"lost",status:"queued"});
await tick(240);
assert.equal(events.at(-1)[0],"error");
assert.equal(timers.length,0);
assert.equal(state.auto,false);
for (const status of ["error","cancelled"]) {
  state.auto = true;
  watcher.follow({job_id:"instant",status});
  assert.equal(state.auto,false);
  assert.equal(timers.length,0);
}
state.auto = true;
watcher.follow({job_id:"dry",status:"done",result:{dry_run:true}});
assert.ok(state.skipped.has("slot1"));
assert.equal(state.done.size,0);
assert.equal(state.written.size,0);
watcher.follow(running);
watcher.follow({job_id:"ok",status:"done"});
await tick(240); // This belongs to the superseded follow() and must issue no request.
assert.equal(requests.length,5);
assert.equal(state.auto,true);
assert.deepEqual([...state.written],["slot1"]);
assert.deepEqual([...state.done],["x3s"]);
assert.equal(M.retryDelay(50),5000);
console.log("PASS USB identity, status loss, backoff, stale timers, dry run and terminal job state");
