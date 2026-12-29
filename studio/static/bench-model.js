/* Registry interpretation and USB identity rules. DOM-free so Node probes use the production code. */
const BenchModel = (() => {
  "use strict";

  const clean = text => String(text ?? "").normalize("NFKC").toLowerCase().replace(/[\s._()/·-]+/g, "");
  // Keep the candidate number with its label so "2" cannot match the model X2T.
  const tokens = text => String(text).trim().replace(/候选\s+(?=\d)/g, "候选").split(/\s+/).filter(Boolean).map(clean);

  function matches(row, query) {
    const mount = row.identity?.mount ?? row.mount ?? "";
    const words = [row.id, row.name, row.family, row.model, row.category, row.filename, mount,
      row.identity?.input_version, row.identity?.board, row.identity?.generation, row.board,
      row.generation, row.input_version, row.firmware_version].filter(Boolean).map(clean);
    const compact = words.join(" ");
    return tokens(query).every(word => {
      if (/^[cnsfolp]$/.test(word)) return mount.toLowerCase().split("/").includes(word);
      if (/^z0[12]$/.test(word)) return clean(row.identity?.board ?? row.board) === word ||
        (!row.identity && !row.board && clean(row.filename).includes(word));
      return compact.includes(word);
    });
  }

  function optionValues(spec) {
    if (spec.choices?.length) return spec.choices.map(choice =>
      typeof choice === "object" ? choice : {value:choice, label:String(choice)});
    return [{value:true, label:"开启"}, {value:false, label:"关闭"}];
  }

  function validOptions(row, source = {}) {
    const result = {};
    for (const spec of row?.options || []) {
      const name = Object.hasOwn(source, spec.id) ? spec.id :
        (spec.input_aliases || []).find(alias => Object.hasOwn(source, alias));
      if (!name) continue;
      const value = spec.input_aliases?.includes("id99_ttl") && source.id99_ttl === false ?
        false : source[name];
      if (optionValues(spec).some(choice => choice.value === value)) result[spec.id] = value;
    }
    return result;
  }

  function fieldValue(row, id, edits = {}) {
    const spec = row?.options?.find(o => o.id === id);
    if (!spec) return undefined;
    return validOptions(row, edits)[id] ?? spec.default;
  }

  function stockLabel(rows) {
    const minima = new Set(rows.map(row => row?.power?.min_power?.stock?.actual));
    const [value] = minima;
    return minima.size === 1 && /^\d+$/.test(value) ? "原版（1/" + value + "）" : "原版（按机型）";
  }

  // Translate display preferences using the server's power table. A per-device edit always wins.
  function batchPatch(row, choices) {
    const changes = {};
    for (const [key, value] of Object.entries(choices)) {
      if (key === "min_power" || key === "max_power") {
        Object.assign(changes, row.power?.[key]?.[value]?.patch);
      } else if (key === "touch_ui") {
        Object.assign(changes, {touch_ui:value, ui_redesign:value});
      } else {
        changes[key] = value;
      }
    }
    return validOptions(row, changes);
  }

  function batchValue(row, key, unified, overrides) {
    return fieldValue(row, key, {...batchPatch(row, unified), ...validOptions(row, overrides)});
  }

  function usbPreference(saved) {
    if (saved?.usb === "on" || saved?.usb === "off") return saved.usb;
    // Old releases stored "on" even before the user picked a value. Only retain explicit off.
    return saved?.unified?.usb_trigger === false ? "off" : "default";
  }

  function directRequest(row, target, settings, edits, unified = {}) {
    const body = {
      device_id:row.id, mode:settings.stock ? "stock" : "patch", ...target,
      queue:[...settings.queue], done:[...settings.done], auto_fetch:settings.autoFetch
    };
    if (!settings.stock) {
      body.key = settings.key;
      body.ar_secret = settings.secret;
      body.unified_config = {...unified};
      const options = validOptions(row, edits);
      if (Object.keys(options).length) body.options = options;
    }
    return body;
  }

  function sourceFingerprint(selected, source) {
    return JSON.stringify([selected?.id, selected?.hardware_key, selected?.protocol, source]);
  }

  function resolveTarget(usb, queue, done, manual, force = false) {
    const pending = queue.filter(id => !done.includes(id));
    const match = usb?.match || {};
    const exact = match.confidence === "hardware_exact" && match.hardware_verified === true;
    const matched = match.matched_device_id;
    const id = manual || (pending.includes(matched) ? matched : pending[0]);
    if (!id) return {kind:"empty"};
    const conflict = match.blocked || match.confidence === "hardware_mismatch" || (exact && matched !== id) ||
      (match.confidence === "hardware_ambiguous" && !match.candidates?.includes(id));
    if (conflict && !force) return {kind:"mismatch", reason:match.reason || "硬件报告与当前选择不符。"};
    return {kind: !conflict && exact && matched === id ? "exact" : "manual", deviceId:id};
  }

  function baseAllowed(host, file, spec) {
    return ["127.0.0.1", "localhost", "[::1]", "::1"].includes(host) &&
      file?.size > 0 && file.size <= 16 * 1024 * 1024 && file.size === spec?.base_size;
  }

  function downloadRequest(catalog, row, base) {
    const request = {source:catalog.source, id:row.id, sha256:row.sha256};
    if (base !== undefined) request.base = base;
    return request;
  }

  const running = job => ["queued", "running"].includes(job?.status);
  const retryDelay = failures => Math.min(5000, 500 * Math.pow(2, Math.max(failures - 1, 0)));

  // Process both an immediate terminal POST and later status responses through the same boundary.
  function settle(job, target, queue) {
    if (running(job)) return;
    if (job.status !== "done") {
      queue.auto = false;
      return;
    }
    if (!target) return;
    if (target.dryRun || job.result?.dry_run) {
      if (target.hardware) queue.skipped.add(target.hardware);
      return;
    }
    if (target.hardware) queue.written.add(target.hardware);
    if (target.id) queue.done.add(target.id);
  }

  class JobMonitor {
    constructor(fetchJob, render, later = (callback, delay) => setTimeout(callback, delay)) {
      this.fetchJob = fetchJob;
      this.render = render;
      this.later = later;
      this.generation = 0;
    }
    follow(job) {
      const ticket = ++this.generation;
      let failures = 0;
      const consume = next => {
        if (ticket !== this.generation) return;
        this.render(next, 0);
        if (running(next)) this.later(poll, 240);
      };
      const poll = async () => {
        if (ticket !== this.generation) return;
        let next;
        try {
          next = await this.fetchJob(job.job_id);
          if (next?.job_id !== job.job_id || !next.status) throw Error("任务标识不匹配");
        } catch (err) {
          if (ticket !== this.generation) return;
          if (err.status === 404) {
            consume({...job, status:"error", error:"任务已丢失，结果未知。请保持连接，核对设备状态。"});
            return;
          }
          this.render(null, ++failures);
          this.later(poll, retryDelay(failures));
          return;
        }
        failures = 0;
        consume(next);
      };
      consume(job);
    }
  }

  return { matches, optionValues, validOptions, fieldValue, stockLabel, batchPatch, batchValue,
    usbPreference, directRequest, sourceFingerprint, resolveTarget, baseAllowed, downloadRequest,
    running, retryDelay, settle, JobMonitor };
})();
if (typeof module !== "undefined") module.exports = BenchModel;
