/* Firmware workbench. Registry metadata is the only source for capabilities and defaults. */
(() => {
  "use strict";
  const {$, state, demo, pages, el, button, link, input, select, fold, stamp, note, hint, field,
    row, selected, bytes, saveFile, pick, dropping, toast, fault, attempt, locked, api, modal, readRegistry, go} = Bench;
  const M = BenchModel;
  const batchFields = new Map();
  let batchSelection = "";
  const picked = id => state.chosen.has(id);
  const settings = id => state.edits.get(id) || {};
  const effective = device => state.previews.get(device.id) || device;
  const description = device => [device.identity?.mount && device.identity.mount + " 卡口",
    Luma.boardName(device), device.identity?.input_version, device.identity?.generation].filter(Boolean).join(" · ");
  const original = device => device.firmware.matches ? "已就绪" : device.firmware.present ? "摘要不符" :
    device.firmware.fetchable ? "可获取" : "需导入";
  const labelFor = device => device.model + (Luma.boardName(device) && !device.model.includes(Luma.boardName(device)) ?
    " · " + Luma.boardName(device) : "");
  const atRisk = opts => opts.overdrive_level === "1.3";
  const risk = "1.3/1 会增加灯管发热，请勿连续闪光。";
  let activeId = "", keyRevision = 0, editing = false;

  function selectTargets(add, remove = []) {
    const before = new Set(state.chosen);
    for (const id of add) if (row(id)) state.chosen.add(id);
    for (const id of remove) state.chosen.delete(id);
    if (before.size !== state.chosen.size || [...state.chosen].some(id => !before.has(id))) batchFields.clear();
    if (!picked(activeId)) activeId = state.chosen.values().next().value || "";
    if (!state.chosen.size) state.stage = "select";
    $("output").replaceChildren();
    if (state.room === "workshop") renderWorkshop();
  }

  function filterRows() {
    return state.rows.filter(device => {
      const query = $("filter").value;
      if (!Luma.matchesBoard(device, query) || !M.matches({...device, board: Luma.boardName(device)}, query) ||
          ($("category").value && device.category !== $("category").value)) return false;
      const fw = device.firmware;
      switch ($("availability").value) {
        case "ready": return fw.matches;
        case "fetch": return !fw.matches && fw.fetchable;
        case "manual": return !fw.matches && !fw.fetchable;
        case "selected": return picked(device.id);
        default: return true;
      }
    });
  }

  function renderRegistry() {
    const list = filterRows();
    $("found").textContent = list.length + " 个硬件版本 · 已选 " + list.filter(d => picked(d.id)).length;
    $("selectAll").disabled = !list.some(d => !picked(d.id));
    const groups = new Map();
    for (const device of list) {
      if (!groups.has(device.family)) groups.set(device.family, []);
      groups.get(device.family).push(device);
    }
    const fragment = document.createDocumentFragment();
    for (const [family, devices] of groups) {
      const add = button("选整组", () => selectTargets(devices.map(d => d.id)), "ghost small");
      add.disabled = devices.every(d => picked(d.id));
      const section = el("section", devices.length === 1 ? "family single" : "family", el("header", "between",
        el("div", "wrap", Luma.instrument(family, devices[0].category), el("h3", "", family),
          el("span", "meta", devices[0].category + " · " + devices.length)), devices.length > 1 ? add : null));
      for (const device of devices) {
        const name = labelFor(device);
        const choose = input("checkbox", device.id, name);
        choose.dataset.device = device.id;
        choose.checked = picked(device.id);
        choose.onchange = () => {
          selectTargets(choose.checked ? [device.id] : [], choose.checked ? [] : [device.id]);
          $("registry").querySelector('[data-device="' + CSS.escape(device.id) + '"]')?.focus({preventScroll:true});
        };
        const info = button(original(device), () => showDevice(device), "small availability", "info");
        info.setAttribute("aria-label", name + " · " + original(device) + "，查看底包和功能");
        info.classList.toggle("ready", device.firmware.matches);
        info.classList.toggle("invalid", device.firmware.present && !device.firmware.matches);
        if (devices.length === 1) {
          section.replaceChildren();
        }
        section.append(el("div", "device-line",
          el("label", "device-pick", choose, devices.length === 1 ? Luma.instrument(family, device.category) : null, el("span", "device-copy", el("b", "", name),
            el("small", "", (devices.length === 1 ? device.category + " · " : "") + (description(device) || device.id)))),
          info));
      }
      fragment.append(section);
    }
    if (!list.length) fragment.append(note("没有匹配的设备。可以更换关键词或清除筛选。"));
    $("registry").replaceChildren(fragment);
  }

  function renderBasket() {
    const list = selected();
    const total = list.length;
    const ready = list.filter(d => d.firmware.matches).length;
    const missing = list.filter(d => !d.firmware.matches && !d.firmware.fetchable).length;
    $("selectedCount").textContent = total;
    const basket = $("selected").closest(".basket");
    basket.classList.toggle("empty", total === 0);
    if (!total) {
      $("basketToggle").setAttribute("aria-expanded", "false");
      $("basketToggle").textContent = "展开";
    }
    $("readyBar").style.width = (total ? 100 * ready / total : 0) + "%";
    $("availabilityInfo").textContent = total ? "底包就绪 " + ready + " / " + total +
      (missing ? " · " + missing + " 个需手动导入" : "") : "选择设备后检查底包";
    $("selected").replaceChildren(...list.map(device => {
      const item = button(labelFor(device), () => {
        if (state.stage === "configure") {
          activeId = device.id;
          renderOptions();
          $("individual").scrollIntoView({block:"start"});
        } else return showDevice(device);
      }, "basket-model");
      const remove = button("", () => selectTargets([], [device.id]), "ghost icon-btn small", "close");
      remove.setAttribute("aria-label", "移除 " + device.model);
      return el("div", "basket-row", el("div", "", item, hint(original(device) + " · " + (device.identity?.input_version || device.id))), remove);
    }));
    if (!total) $("selected").append(el("div", "basket-empty", Luma.icon("stack"),
      el("strong", "", "还没有选择设备"), hint("勾选机身版本，可同时为多台设备制作固件。")));
    for (const b of $("stages").children) {
      b.disabled = editing || (b.dataset.stage !== "select" && !total);
      b.setAttribute("aria-pressed", String(b.dataset.stage === state.stage));
    }
    $("clear").disabled = !total || editing;
    $("fetchSelected").disabled = demo || editing || !list.some(d => !d.firmware.matches && d.firmware.fetchable);
    $("nextStage").textContent = {select:"配置所选设备",configure:"核对生成清单",export:"返回调整选项"}[state.stage];
    $("nextStage").disabled = !total || editing;
    $("sendQueue").disabled = !total || demo || editing;
    $("sendQueue").title = demo ? "演示模式不操作设备" : "复制当前选择到 USB 刷写台，不会启动任务";
  }

  function changeStage(next) {
    if (editing || !["select","configure","export"].includes(next) || (next !== "select" && !state.chosen.size)) return;
    state.stage = next;
    fault("");
    renderWorkshop();
    window.scrollTo(0, 0);
  }

  function renderWorkshop() {
    for (const name of ["select","configure","export"]) $(name).hidden = name !== state.stage;
    renderBasket();
    if (state.stage === "select") renderRegistry();
    if (state.stage === "configure") {
      renderBatch();
      renderOptions();
      validateKey().catch(() => {});
    }
    if (state.stage === "export") renderPlan();
  }

  async function refreshSources(ids) {
    if (!ids.length) return;
    const result = await locked("正在获取并校验原版文件…", async () => {
      const reply = await api("/api/firmware/fetch", {devices:ids, force:ids.some(id => row(id).firmware.present)})
        .catch(err => { if (err.data?.results) return err.data; throw err; });
      await readRegistry();
      return reply;
    });
    renderWorkshop();
    const bad = ids.filter(id => !row(id)?.firmware.matches);
    if (bad.length) {
      return modal("部分底包未就绪", bad.map(id => note(labelFor(row(id)) + " · " +
        (result.results?.[id]?.error || "请手动导入匹配的设备底包。"), "warn")));
    }
    toast("已校验 " + ids.length + " 个底包。");
  }

  function usage(device) {
    const summary = effective(device);
    const details = summary.usage || device.usage || {};
    const legacy = summary.capabilities?.radio?.pairing === "id99";
    const labels = {on:"开启方式", tip:"操作提示", toggle:"开关位置", on_state:"启用后", off_state:"关闭后",
      persistence:"保存方式", indicator:"状态提示", preset:"布光预设", native_ttl:"线性测光",
      usb_trigger:"USB 引闪", side_effect:"原有功能影响", off:"关闭方式"};
    const content = [];
    if (device.danger_warning) content.push(note(device.danger_warning, "alert"));
    if (summary.lines?.length) content.push(fold("当前选项的实际效果",...summary.lines.map(text => hint(text))));
    if (summary.summary) content.push(note(summary.summary));
    const keys = device.feature_summary?.added_features || [];
    if (keys.length) {
      const dl = el("dl", "spec-list");
      for (const spec of keys) dl.append(el("dt", "", spec.name), el("dd", "", spec.effect));
      content.push(fold(legacy ? "默认构建的功能与影响清单" : "功能与影响清单", dl));
    }
    const tips = el("dl", "spec-list");
    for (const [key, value] of Object.entries(details)) {
      if (typeof value === "string" && value) tips.append(el("dt", "", labels[key] || key), el("dd", "", value));
    }
    if (tips.children.length) content.push(fold("机内操作与保存方式", tips));
    if (device.notes) content.push(fold(legacy ? "默认构建的版本说明" : "版本说明", hint(device.notes)));
    if (device.contributor) content.push(hint("贡献者 · " + device.contributor));
    return content;
  }

  async function showDevice(device) {
    const file = device.firmware;
    const upload = async blob => {
      if (blob.size <= 0 || blob.size > 16 * 1024 * 1024) throw Error("请选择不超过 16 MiB 的非空原版固件。");
      $("sheet").close();
      await locked("正在校验底包…", async () => {
        await api("/api/firmware/upload?device=" + encodeURIComponent(device.id), undefined, {file:blob});
        await readRegistry();
      });
      toast("已校验 " + device.model);
      if (state.room === "workshop") renderWorkshop();
      else renderCatalog();
    };
    const controls = el("div","dropzone stack", el("b", "", file.path?.split("/").pop() || device.id),
      hint("选择后将在本机核对文件内容。"));
    if (file.present) controls.append(hint("本机文件 · " + bytes(file.size) + " · " + original(device)));
    if (!demo) {
      const load = button("选择或拖入原版文件", () => pick(".bin,.fri,.dfu", upload), "small", "folder");
      const actions = el("div", "wrap", load);
      if (file.fetchable && !file.matches) actions.append(button("获取设备固件", () => {
        $("sheet").close();
        return refreshSources([device.id]);
      }, "primary small", "download"));
      controls.append(actions);
      dropping(controls, upload);
    }
    await modal(labelFor(device), [hint(description(device) + " · " + device.id), controls, ...usage(device)], {wide:true});
  }

  function renderCatalog() {
    const query = $("findFeature").value;
    const list = ($("compare").value === "chosen" ? selected() : state.rows).filter(device =>
      M.matches(device, query) || [effective(device).summary, device.notes, ...(device.feature_summary?.added_features || [])
        .map(item => item.name + " " + item.effect)].some(text => text && [text, LumaLanguage.english(text)].some(value => value.toLowerCase().includes(query.toLowerCase().trim()))));
    $("featureList").replaceChildren(hint("找到 " + list.length + " 个硬件版本"));
    for (const device of list) {
      const title = el("div", "feature-head", Luma.instrument(device.family, device.category),
        el("div", "", el("b", "", labelFor(device)), hint(description(device))), stamp(original(device)));
      const item = el("details", "feature card", el("summary", "", title), hint(effective(device).summary || "展开查看机型说明"));
      item.ontoggle = () => {
        if (!item.open || item.dataset.filled) return;
        item.dataset.filled = "1";
        const add = button(picked(device.id) ? "从本次选择移除" : "加入本次选择", button => {
          const exists = picked(device.id);
          selectTargets(exists ? [] : [device.id], exists ? [device.id] : []);
          if ($("compare").value === "chosen") renderCatalog();
          button.textContent = picked(device.id) ? "从本次选择移除" : "加入本次选择";
        }, "small");
        item.lastElementChild.replaceWith(el("div", "stack", ...usage(device),
          el("div", "wrap", add, button("查看底包", () => showDevice(device), "small"))));
      };
      $("featureList").append(item);
    }
  }

  function keyText() { return $("keyText").value.trim(); }
  function secret() { return $("arSecret").value.trim(); }

  async function validateKey() {
    const revision = ++keyRevision;
    const text = keyText();
    const status = $("validation");
    status.textContent = "正在校验…";
    status.className = "hint";
    try {
      const {key} = await api("/api/key/validate", {text});
      if (revision !== keyRevision || keyText() !== text) throw Error("配对值已更改，请重新核对。");
      status.textContent = [key.hex, "SYNC1 " + key.sync1, "SYNC0 " + key.sync0, "十进制 " + key.decimal].join("   ·   ");
      status.className = "mono valid";
      return key.hex;
    } catch (err) {
      if (revision === keyRevision) {
        status.className = "hint invalid";
        status.textContent = err.message;
        if (err.data?.suggest) status.append(button("采用 " + err.data.suggest, () => useKey(err.data.suggest), "small"));
      }
      throw err;
    }
  }

  function useKey(value) {
    $("keyText").value = value.replace(/^0x/i, "");
    $("output").replaceChildren();
    return validateKey();
  }

  async function presets() {
    const path = "/api/key/presets";
    const items = (await api(path)).presets;
    const name = input("text");
    name.maxLength = 40;
    const list = el("div", "stack", hint("预设会将配对值和抗重放密钥以明文保存至本机，仅在可信电脑使用。"));
    let action;
    for (const preset of items) {
      const use = button("使用", () => {
        action = {use:preset};
        $("sheet").close();
      }, "small");
      const remove = button("删除", () => {
        action = {remove:preset};
        $("sheet").close();
      }, "small ghost");
      const label = el("b", "", preset.name);
      label.translate = false;
      list.append(el("div", "between", label, el("div", "wrap", stamp(preset.hex), use, remove)));
    }
    const save = await modal("本机密钥预设", [list, field("将当前配对保存为", name)], {
      accept:"保存当前预设", check:() => {
        if (name.value.trim()) return true;
        fault("请填写预设名称。");
        return false;
      }
    });
    if (action?.use) {
      $("arSecret").value = action.use.ar_secret || "";
      return useKey(action.use.key);
    }
    function presetNotice(prefix, value) {
      const name = el("span", "", value);
      name.translate = false;
      return el("p", "hint", prefix, name, "」。");
    }
    if (action?.remove) {
      if (await modal("删除预设", presetNotice("将从本机删除「", action.remove.name), {accept:"确认删除",danger:true})) {
        await api(path + "/" + encodeURIComponent(action.remove.id), undefined, {method:"DELETE"});
        toast("已删除预设。");
      }
      return;
    }
    if (!save) return;
    const value = name.value.trim();
    if (items.some(p => p.name.toLowerCase() === value.toLowerCase()) &&
        !await modal("替换现有预设", presetNotice("已存在同名预设「", value), {accept:"替换",danger:true})) return;
    const key = await validateKey();
    await api(path, {name:value, key, ar_secret:secret()});
    toast("预设已保存到本机。");
  }

  function renderBatch() {
    const list = selected();
    const selection = JSON.stringify(list.map(d => d.id).sort());
    // Keep unconfirmed choices only while browsing with the same selected devices.
    const pending = selection === batchSelection ?
      new Map([...batchFields].map(([id, control]) => [id, control.value])) : new Map();
    batchSelection = selection;
    const available = new Set(list.flatMap(d => (d.options || []).map(o => o.id)));
    const bool = [["on","开启"],["off","关闭"]];
    const fields = [
      ["min_power", "最低功率", [["stock",M.stockLabel(list)], ...["256","512","1024","2048","4096","8192"].map(n => [n,"1/" + n])]],
      ["max_power", "最高功率", [["stock","原版（按机型）"],["1.1","1.1/1"],["1.3","1.3/1 · 勿连闪"]]],
      ["tx_id","机位编号",["0","1","2","3"].map(n => [n,"机位 " + n])],
      ["anti_replay","抗重放",bool], ["usb_trigger","USB 引闪",bool], ["touch_ui","增强界面",bool],
      ["led_mgr","独立常亮灯管理",bool], ["native_ttl","线性测光",bool], ["preset","可选布光预设",bool]
    ];
    $("batch").replaceChildren();
    batchFields.clear();
    for (const [id, title, values] of fields) {
      if (id === "min_power" || id === "max_power") {
        if (!list.some(d => Object.values(d.power?.[id] || {}).some(axis => axis.status !== "unmapped"))) continue;
      } else if (!available.has(id) && !(id === "touch_ui" && available.has("ui_redesign"))) continue;
      const saved = pending.get(id);
      const value = values.some(choice => choice[0] === saved) ? saved : "";
      const control = select([["","保留当前设置"], ...values],value,title);
      control.dataset.batch = id;
      control.onchange = countBatch;
      batchFields.set(id, control);
      $("batch").append(field(title, control));
    }
    countBatch();
  }

  function changesForBatch() {
    const choices = {};
    for (const [key, control] of batchFields) {
      const value = control.value;
      if (value) choices[key] = value === "on" ? true : value === "off" ? false : value;
    }
    return selected().map(device => {
      const patch = M.batchPatch(device, choices);
      const warnings = [];
      for (const axis of ["min_power", "max_power"]) {
        if (!choices[axis]) continue;
        const info = device.power?.[axis]?.[choices[axis]];
        if (!info || info.status === "unmapped") warnings.push((axis === "min_power" ? "下限" : "上限") + "未映射");
        else if (info.status === "range") warnings.push("按机型范围调整至 1/" + info.actual);
      }
      // A setting already customised in the single-device panel stays pinned.
      const pinned = state.pins?.get(device.id) || new Set();
      for (const key of pinned) delete patch[key];
      return {device, patch, warnings};
    });
  }

  function countBatch() {
    const changes = changesForBatch();
    const n = changes.filter(v => Object.keys(v.patch).length).length;
    $("batchCount").textContent = n ? "适用 " + n + " / " + changes.length + " 个版本" : "未选择批量调整项";
    $("applyBatch").disabled = !n;
  }

  function preview(device, changes) {
    return api("/api/options/preview", {device:device.id, current:settings(device.id), ...changes});
  }

  function remember(id, next, pins) {
    state.edits.set(id,next.saved);
    state.previews.set(id,next);
    state.pins.set(id,pins);
    $("output").replaceChildren();
  }

  async function applyBatch() {
    const changes = changesForBatch();
    const result = new Map();
    const queue = changes.filter(c => Object.keys(c.patch).length);
    const body = el("div","stack");
    await locked("正在核对各型号的有效选项…", async () => {
      // Bound concurrency so selecting the whole registry cannot exhaust local server workers.
      async function processRows() {
        while (queue.length) {
          const {device,patch} = queue.shift();
          result.set(device.id, await preview(device,{edits:patch}));
        }
      }
      await Promise.all(Array.from({length:Math.min(4,queue.length)}, processRows));
    });
    const high = [...result.values()].some(r => atRisk(r.after));
    if (high) body.append(note(risk, "alert"));
    for (const {device,warnings} of changes) {
      const next = result.get(device.id);
      const lines = next ? Object.keys(next.changed).map(k => {
        const field = next.states[k];
        const value = typeof field.requested === "boolean" ? (field.requested ? "开" : "关") : field.requested;
        return field.label + " " + value;
      }) : [];
      body.append(el("div","compact-line",el("b","",labelFor(device)),
        hint(lines.join(" · ") || (next ? "保留当前生效值" : "无适用项或已单独配置")),
        warnings.length ? hint(warnings.join(" · ")) : null));
    }
    if (await modal("核对批量更改", body, {accept:"应用到所选设备",danger:high,wide:true})) {
      for (const [id,next] of result) remember(id,next,state.pins.get(id) || new Set());
      batchFields.clear();
      renderWorkshop();
      toast("已应用到 " + result.size + " 个版本。");
    }
  }

  function renderOptions() {
    const device = row(activeId);
    if (!device) return;
    $("activeModel").replaceChildren(...selected().map(d => new Option(labelFor(d) + " · " + d.id,d.id)));
    $("activeModel").value = device.id;
    const current = effective(device);
    $("effect").textContent = current.summary || "本机型使用登记的构建选项。";
    $("singleOptions").replaceChildren();
    if (device.danger_warning) $("singleOptions").append(note(device.danger_warning, "alert"));
    if (atRisk(settings(activeId))) $("singleOptions").append(note(risk, "alert"));
    const detailed = $("expandOptions").getAttribute("aria-pressed") === "true";
    const fields = current.states || device.option_states;
    for (const spec of device.options || []) {
      const info = fields[spec.id];
      const label = info?.label || spec.label || spec.id;
      const value = M.fieldValue(device, spec.id, settings(activeId));
      const choices = M.optionValues(spec);
      const control = spec.choices?.length ?
        select(choices.map(c => [String(c.value), c.label]), value, label) : input("checkbox", "", label);
      if (control.type === "checkbox") control.checked = value;
      control.dataset.option = spec.id;
      control.onchange = () => {
        const edit = control.type === "checkbox" ? control.checked :
          choices.find(c => String(c.value) === control.value)?.value;
        attempt(() => editDevice(device, {edits:{[spec.id]:edit}}, spec.id));
      };
      const title = el("span", "option-label", label);
      const wrapper = el("div", "option", el("label", "option-main", title, control));
      const desc = spec.description || spec.desc || spec.label;
      if (desc) wrapper.title = desc;
      if (detailed && desc && desc !== label) wrapper.append(hint(desc));
      if (info?.reason) wrapper.append(hint(info.reason));
      if (Object.hasOwn(settings(activeId), spec.id)) {
        const reset = button("恢复默认", () => editDevice(device,{reset:[spec.id]},spec.id), "ghost small");
        wrapper.append(el("div","between",stamp(state.pins.get(activeId)?.has(spec.id) ? "单机设置" : "批量设置"),reset));
      }
      $("singleOptions").append(wrapper);
    }
    if (!device.options?.length) $("singleOptions").append(hint("本版本没有额外开关。"));
  }

  async function editDevice(device, update, focused) {
    if (editing) return;
    editing = true;
    try {
      await commitEdit(device, update, focused);
    } finally {
      editing = false;
      if (state.room === "workshop" && state.stage === "configure") {
        renderOptions();
        countBatch();
        if (focused) $("singleOptions").querySelector('[data-option="' + CSS.escape(focused) + '"]')?.focus({preventScroll:true});
      }
    }
  }

  async function commitEdit(device, update, focused) {
    const next = await locked("正在核对设置…", () => preview(device, update));
    const high = atRisk(next.after) && !atRisk(next.before);
    if (high || update.profile) {
      const ok = await modal(update.profile ? "核对导入的设置" : "确认高功率设置",
        [...(high ? [note(risk,"alert")] : []), hint(labelFor(device)), ...next.lines.map(line => hint(line))],
        {accept:"应用更改", danger:high});
      if (!ok) return;
    }
    const pins = new Set(update.profile ? Object.keys(next.saved) : state.pins.get(device.id));
    for (const key of Object.keys(update.edits || {})) pins.add(key);
    for (const key of update.reset || []) pins.delete(key);
    remember(device.id,next,pins);
    if (focused) toast("设置已更新。");
  }

  function renderPlan() {
    const list = selected();
    $("exportKey").textContent = "KEY " + keyText();
    $("plan").replaceChildren();
    for (const device of list) {
      const preview = effective(device);
      const lines = preview.lines || Object.values(device.option_states || {}).map(v =>
        v.label + " · " + (v.reason || (typeof v.effective === "boolean" ? (v.effective ? "开" : "关") : v.effective ?? "不适用")));
      const line = fold(labelFor(device) + " · " + original(device), hint(description(device)),
        hint(preview.summary || ""), ...lines.map(item => hint(item)),
        button("查看底包与说明", () => showDevice(device), "small"));
      if (atRisk(settings(device.id))) $("plan").append(note(device.model + " · " + risk,"alert"));
      if (device.danger_warning) $("plan").append(note(device.danger_warning,"warn"));
      $("plan").append(line);
    }
    $("generate").textContent = demo ? "预览生成清单" : $("verify").checked ? "生成并验证" : "生成固件";
  }

  // The display copy is separate from the verifier, the downloaded manifest,
  // and patch bytes. Word boundaries keep names such as fmt_RX and TTL_TX intact.
  function verificationText(text) {
    return String(text ?? "")
      .replace(/TTL[ \t]*(?:TX\b|发送|发射)/g, "TTL 发射")
      .replace(/TTL[ \t]*(?:RX\b|接收)/g, "TTL 接收")
      .replace(/TTL[ \t]*(?:Proto(?:col)?\b|协议)/g, "TTL 协议")
      .replace(/\b(?:Master[ \t/]+TX|主控[ \t/]+TX)\b/g, "主控发射")
      .replace(/\b(?:Receiver|Slave)[ \t/]+RX\b/g, "从机接收")
      .replace(/\bTX_ID\b/g, "机位编号")
      .replace(/\bTX\b/g, "发射")
      .replace(/\bRX\b/g, "接收");
  }

  function fileView(file, build) {
    const body = el("div", "stack");
    const details = fold(file.filename, body);
    details.classList.add("build-file");
    const path = "/api/builds/" + encodeURIComponent(build.id) + "/";
    const download = name => link("下载 " + name, path + encodeURIComponent(name));
    body.append(hint((file.name || file.device) + " · " + bytes(file.size)),
      el("code", "", "SHA-256  " + file.sha256));
    if (file.warnings?.length) body.append(note(file.warnings.join(" · "), "warn"));
    if (file.verify_results?.length) {
      const items = file.verify_results.map(step => ({status: step.ok ? "通过" : "未通过",
        original: step.msg, readable: verificationText(step.msg)}));
      const checks = fold("离线验证 · " + items.length + " 项",
        ...items.map(item => hint(item.status + " · " + item.readable)));
      if (items.some(item => item.original !== item.readable)) {
        checks.append(fold("原始验证记录（技术诊断）", el("pre", "",
          items.map(item => item.status + " · " + item.original).join("\n"))));
      }
      body.append(checks);
    }
    if (file.applied_options) body.append(fold("生成选项", el("pre", "", JSON.stringify(file.applied_options, null, 2))));
    const log = fold("补丁点 · " + (file.patch_count ?? 0));
    log.ontoggle = () => {
      if (log.open && log.children.length === 1) {
        const lines = (file.patch_log || []).map(entry => [entry.addr, entry.desc, entry.before, "→", entry.after].join(" "));
        log.append(el("pre", "", lines.join("\n")));
      }
    };
    body.append(log);
    const actions = el("div","wrap",download(file.filename),button("载入 USB 刷写台", () =>
      Bench.station.inspectBuild(build.id, file.filename), "small", "usb"));
    for (const fileName of file.extra_files || []) actions.append(download(fileName));
    body.append(actions);
    return details;
  }

  function presentBuild(build) {
    const result = el("div","card stack");
    const path = "/api/builds/" + encodeURIComponent(build.id) + "/";
    result.append(el("div","between",el("h2","","生成结果"),stamp(build.files.length + " 个版本","ok")),
      hint([build.created, build.key?.hex, build.verify ? "已离线验证" : "未执行离线验证",
        build.ar_security?.fingerprint && "AR " + build.ar_security.fingerprint].filter(Boolean).join(" · ")),
      link("下载全部 ZIP",path + "all.zip","action primary all-files"));
    for (const file of build.files) result.append(fileView(file,build));
    return result;
  }

  async function generate() {
    const list = selected();
    if (!list.length) throw Error("请先选择设备。");
    const options = Object.fromEntries(list.map(d => [d.id,M.validOptions(d,settings(d.id))]).filter(([,o]) => Object.keys(o).length));
    const data = {key:await validateKey(), ar_secret:secret(), devices:list.map(d => d.id), options,
      verify:$("verify").checked, container:$("container").checked, auto_fetch:$("autoFetch").checked};
    const output = $("output");
    output.replaceChildren();
    if (demo) {
      output.append(el("div","card stack",el("h2","","演示清单"),hint("未生成固件，也未执行离线验证。"),
        ...list.map(d => fold(labelFor(d),hint(description(d)),hint(effective(d).summary || "机型默认"),
          el("pre","",JSON.stringify(options[d.id] || {},null,2))))));
    } else {
      const missing = list.filter(d => !d.firmware.matches && (!data.auto_fetch || !d.firmware.fetchable));
      if (missing.length) throw Error("请先导入匹配底包或允许自动获取。" + missing.map(labelFor).join("、"));
      const hazards = list.filter(d => atRisk(options[d.id] || {}) || d.danger_warning);
      if ((!data.verify || hazards.length) && !await modal("请再次核对生成设置", [
        ...(!data.verify ? [note("未选择离线验证，导出后请先确认文件完整性。","warn")] : []),
        ...hazards.map(d => note(labelFor(d) + " · " + (d.danger_warning || risk), "alert"))],
        {accept:"继续生成",danger:true})) return;
      const result = await locked("正在准备底包并生成固件，请勿关闭窗口…", () => api("/api/generate",data));
      output.append(presentBuild(result.build));
      if (result.fetched?.length) {
        await readRegistry();
        renderPlan();
        renderBasket();
      }
    }
    output.scrollIntoView({block:"start"});
  }

  async function history(current) {
    $("history").replaceChildren(hint("正在载入生成记录…"));
    if (demo) return $("history").replaceChildren(note("演示模式不读取本机生成记录。"));
    const {builds} = await api("/api/builds");
    if (!current()) return;
    $("history").replaceChildren();
    if (!builds.length) {
      $("history").append(el("div","card stack",el("h2","","尚无生成记录"),hint("在固件定制中生成文件后，可在这里重新下载。"),
        button("前往固件定制", () => go("workshop"), "primary")));
    }
    for (const build of builds) {
      const result = el("div","stack");
      const id = encodeURIComponent(build.id);
      let loaded = false, loading = false;
      result.id = "history-files-" + id;
      result.hidden = true;
      const show = (b, expanded) => {
        result.hidden = !expanded;
        b.setAttribute("aria-expanded", String(expanded));
        b.textContent = expanded ? "收起" : "查看清单";
      };
      const toggle = button("查看清单", async b => {
        if (loading) return;
        if (loaded) return show(b, result.hidden);
        loading = true;
        b.setAttribute("aria-busy", "true");
        b.textContent = "正在载入…";
        try {
          const full = await api("/api/builds/" + id);
          if (!current()) return;
          result.replaceChildren(...full.files.map(f => fileView(f,full)));
          loaded = true;
          show(b, true);
        } catch (error) {
          if (!current()) return;
          show(b, false);
          throw error;
        } finally {
          loading = false;
          b.removeAttribute("aria-busy");
        }
      }, "small");
      toggle.setAttribute("aria-expanded", "false");
      toggle.setAttribute("aria-controls", result.id);
      const info = el("div","between",
        el("div","",el("h3","",build.created || build.id),hint((build.key || "") + " · " + build.files.length + " 个文件")),
        el("div","wrap",link("下载 ZIP", "/api/builds/" + id + "/all.zip"), toggle));
      $("history").append(el("section","card stack",info,result));
    }
  }

  async function downloads(current) {
    const area = $("downloads");
    if (demo) return area.replaceChildren(note("演示模式不下载文件。"));
    area.replaceChildren(hint("正在检查本机缓存…"));
    const [app,list] = await Promise.all([api("/api/android-trigger/info"),api("/api/x3-usb/list")]);
    if (!current()) return;
    area.replaceChildren(el("section","card stack",el("h2","","手机协同应用 · " + app.version),
      hint("独立的引闪和灯光控制应用。Android OTG 刷写器请从项目发布页获取。"),
      fold("支持范围",...app.supports.map(v => hint(v))),
      app.available ? el("div","stack",el("code","",app.sha256),link("下载应用 · " + bytes(app.size), app.download)) :
        note("当前工作区没有构建协同应用。")));
    const items = el("section","card stack",el("h2","","X3 USB 引闪固件"),
      hint("首次下载会先验证本机原版。请确认机身和卡口完全一致。"));
    for (const item of list.items) {
      items.append(el("div","between",el("div","",el("b","",item.label),hint(item.filename)),
        button(item.available ? "下载 · " + bytes(item.size) : "生成并下载", async () => {
          const file = await locked("正在准备引闪固件…",() => api(item.download,undefined,{binary:true}));
          saveFile(item.filename,file);
        },"small","download")));
      if (item.sha256) items.append(el("code","",item.sha256));
    }
    area.append(items);
  }

  function init() {
    state.pins = new Map();
    const bind = (name,fn) => { $(name).onclick = () => attempt(fn); };
    for (const category of new Set(state.rows.map(d => d.category))) $("category").add(new Option(category,category));
    $("filter").oninput = $("category").onchange = $("availability").onchange = renderRegistry;
    $("findFeature").oninput = $("compare").onchange = renderCatalog;
    for (const b of $("stages").children) b.onclick = () => changeStage(b.dataset.stage);
    bind("clearFilter", () => {
      $("filter").value = $("category").value = $("availability").value = "";
      renderRegistry();
    });
    bind("selectAll", () => selectTargets(filterRows().map(device => device.id)));
    bind("clear", () => selectTargets([],state.chosen));
    bind("basketToggle", () => {
      const b = $("basketToggle");
      const expanded = b.getAttribute("aria-expanded") !== "true";
      b.setAttribute("aria-expanded",String(expanded));
      b.textContent = expanded ? "收起" : "展开";
    });
    bind("nextStage", () => changeStage(state.stage === "configure" ? "export" : "configure"));
    bind("sendQueue", () => Bench.station.replaceQueue(selected().map(device => device.id)));
    bind("fetchSelected", () => refreshSources(selected().filter(d => !d.firmware.matches && d.firmware.fetchable).map(d => d.id)));
    $("profiles").disabled = demo;
    bind("profiles", presets);
    $("keyText").oninput = () => { $("output").replaceChildren(); validateKey().catch(() => {}); };
    $("arSecret").oninput = () => $("output").replaceChildren();
    bind("randomKey", async () => useKey((await api("/api/key/random",{})).key.hex));
    bind("derive", async () => {
      const phrase = input("password");
      if (!await modal("从口令派生配对值", [field("口令", phrase),hint("相同口令生成相同 KEY。口令不会随生成清单保存。")],
        {accept:"派生配对值"})) return;
      await useKey((await api("/api/key/derive",{passphrase:phrase.value})).key.hex);
    });
    bind("showSecret", () => {
      const visible = $("arSecret").type === "password";
      $("arSecret").type = visible ? "text" : "password";
      $("showSecret").textContent = visible ? "隐藏" : "显示";
    });
    bind("newSecret", async () => {
      $("arSecret").value = (await api("/api/key/random-ar",{})).ar_secret;
      $("output").replaceChildren();
      toast("已生成独立密钥，请先保存在可信位置。");
    });
    $("activeModel").onchange = () => { activeId = $("activeModel").value; renderOptions(); };
    bind("applyBatch", applyBatch);
    bind("resetAll", async () => {
      if (!await modal("恢复默认选项",hint("清除所选机型的批量和单机调整，保留配对信息。"), {accept:"恢复默认"})) return;
      batchFields.clear();
      for (const id of state.chosen) {
        state.edits.delete(id);
        state.pins.delete(id);
        state.previews.delete(id);
      }
      $("output").replaceChildren();
      renderWorkshop();
    });
    bind("resetOne", () => {
      state.edits.delete(activeId);
      state.pins.delete(activeId);
      state.previews.delete(activeId);
      $("output").replaceChildren();
      countBatch();
      renderOptions();
    });
    bind("expandOptions", () => {
      const b = $("expandOptions");
      const next = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", String(next));
      b.textContent = next ? "简洁样式" : "显示详情";
      renderOptions();
    });
    bind("importProfile", () => {
      const device = row(activeId);
      pick(".json", async file => {
        if (file.size > 65536) throw Error("设置文件过大。");
        await editDevice(device,{profile:JSON.parse(await file.text())});
      });
    });
    bind("exportProfile", async () => {
      const device = row(activeId);
      const {profile} = await preview(device,{});
      if (!profile) throw Error("当前版本尚未核实，不保存设置。");
      saveFile(device.id + ".json", new Blob([JSON.stringify(profile,null,2)], {type:"application/json"}));
    });
    for (const name of ["verify","autoFetch","container"]) $(name).onchange = () => {
      $("output").replaceChildren();
      renderPlan();
    };
    bind("generate",generate);
  }

  Bench.workshop = {settings, effective, labelFor, description, showDevice, validateKey, secret, keyText, selectTargets, changeStage};
  pages.set("workshop",{init,show:renderWorkshop});
  pages.set("catalog",{show:renderCatalog});
  pages.set("history",{show:history});
  pages.set("downloads",{show:downloads});
})();
