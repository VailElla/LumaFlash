import assert from "node:assert/strict";
import M from "../static/bench-model.js";
import {registry} from "./bench_registry.mjs";

const rows = registry();
const enabled = rows.filter(d => M.fieldValue(d,"usb_trigger") === true);
const optional = rows.filter(d => M.fieldValue(d,"usb_trigger") === false);
assert.equal(enabled.length,22);
assert.equal(optional.length,16);
assert.ok(enabled.every(d => /^(x2t|xpro2|x3[cfslno]$)/.test(d.id)));
assert.ok(optional.every(d => /^(x1t|xpro[cfnsop]$|x3pro)/.test(d.id)));
for (const legacy of [true, "true", false, null]) {
  assert.equal(M.usbPreference({unified:{usb_trigger:legacy}}), legacy === false ? "off" : "default");
}
for (const usb of ["default","on","off"]) {
  assert.equal(M.usbPreference({usb}),usb);
  const batch = usb === "default" ? {} : {usb_trigger:usb === "on"};
  const settings = {queue:rows.map(d => d.id),done:[],autoFetch:false,key:"D789",secret:""};
  for (const target of rows) {
    const hasUsb = [...enabled,...optional].includes(target);
    for (const panel of [{},{usb_trigger:false},{usb_trigger:true}]) {
      const actual = M.batchValue(target,"usb_trigger",batch,panel);
      const body = M.directRequest(target,{dry_run:true},settings,panel,batch);
      assert.equal(actual,hasUsb ? (panel.usb_trigger ?? batch.usb_trigger ?? enabled.includes(target)) : undefined);
      assert.equal(body.unified_config.usb_trigger,batch.usb_trigger);
      assert.equal(body.options?.usb_trigger,hasUsb ? panel.usb_trigger : undefined);
    }
  }
}
console.log("PASS mixed queue, USB defaults, legacy preference and explicit overrides");
