/* USB jobs are independent of page navigation. No scan, download or write runs on initial load. */
(() => {
  "use strict";
  const {$, state, demo, pages, el, button, input, select, checkbox, fold, stamp, note, hint, field,
    row, selected, bytes, saveFile, pick, dropping, toast, fault, attempt, locked, api, modal, go, workshop} = Bench;
  const M = BenchModel;
  const station = {
    queue:[], done:new Set(), written:new Set(), skipped:new Set(), manual:"", devices:[], usbId:"",
    mode:"direct", inspected:null, stock:false, verify:true, autoFetch:true, force:false, usb:"default",
    monitor:false, auto:false, countdown:0, scanning:false, starting:false, job:null, active:null,
    warnings:[], pending:null, catalog:null, search:"", source:"", target:"", loading:false
  };
  let epoch = 0, scanTimer, countdownTimer, review = false;
  const flashed = () => station.starting || M.running(station.job);
  const busy = () => flashed() || station.loading || station.scanning || review;
  const usb = () => station.devices.find(d => d.id === station.usbId);
  const resolve = () => M.resolveTarget(usb(),station.queue,[...station.done],station.manual,station.force);
  const active = () => state.room === "station";
  const endpoint = "/api/flasher/";
  const preferenceKey = "lumaflash:station";
  const key = () => workshop.keyText();
  const visibleTargets = () => (station.catalog?.targets || []).filter(r => M.matches(r,station.search));
  const destination = () => visibleTargets().find(v => v.id === station.target);
  const autoUsb = () => station.usb === "default" ? {} : {usb_trigger:station.usb === "on"};

  function disarm() {
    station.auto = false;
    station.countdown = 0;
    clearInterval(countdownTimer);
  }

  function invalidateSource() {
    epoch++;
    disarm();
    station.pending = station.inspected = null;
    station.force = false;
  }

  function pauseWatch() {
    disarm();
    clearTimeout(scanTimer);
    station.monitor = false;
  }

  function changeMode(mode) {
    if (busy()) return;
    invalidateSource();
    station.mode = mode;
    station.job = null;
    station.manual = "";
    render();
  }

  function replaceQueue(ids) {
    if (busy()) throw Error("刷写台正在工作，请等当前任务完成。");
    pauseWatch();
    invalidateSource();
    station.queue = [...new Set(ids)].filter(id => row(id));
    station.done.clear();
    station.manual = "";
    station.mode = "direct";
    station.stock = false;
    go("station");
  }

  async function inspectBuild(build_id, filename) {
    if (busy()) throw Error("请等待当前刷写任务完成。");
    invalidateSource();
    station.mode = "file";
    go("station");
    return loadSource(() => api(endpoint + "inspect",{build_id, filename}));
  }

  async function loadSource(load) {
    if (busy()) return;
    invalidateSource();
    station.loading = true;
    const revision = epoch;
    station.job = null;
    render();
    try {
      const data = await load();
      if (revision !== epoch) return;
      if (data.base_required) {
        station.pending = {spec:data.base_required, id:station.target, revision};
        return;
      }
      if (!data.firmware?.valid || !data.token) throw Error(data.firmware?.errors?.join(" · ") || "固件未通过校验。");
      station.inspected = data;
      station.mode = "file";
      toast("已载入 " + data.firmware.filename);
    } finally {
      station.loading = false;
      render();
    }
  }

  function inspectFile(file) {
    return loadSource(() => {
      if (file.size <= 0 || file.size > 16 * 1024 * 1024) throw Error("请选择不超过 16 MiB 的非空固件。");
      return api(endpoint + "inspect",undefined,{file});
    });
  }

  function onlineSection() {
    const group = el("div","stack");
    const source = input("url",station.source,"清单地址");
    source.placeholder = "留空使用默认的 HTTPS 清单";
    const load = button("读取清单",async () => {
      if (busy()) return;
      invalidateSource();
      station.source = source.value.trim();
      station.loading = true;
      station.catalog = null;
      station.search = station.target = "";
      render();
      try {
        station.catalog = await api(endpoint + "catalog", {source:station.source});
        station.source = station.catalog.source;
        station.target = station.catalog.targets[0]?.id || "";
      } finally { station.loading = false; render(); }
    },"small","refresh");
    source.oninput = () => {
      station.source = source.value;
      invalidateSource();
      station.catalog = null;
      for (const item of [...group.children].slice(1)) item.remove();
    };
    group.append(el("div","wrap",source,load));
    if (!station.catalog) return group;
    const query = input("search",station.search,"筛选在线固件");
    query.placeholder = "搜索型号、卡口、基版或候选编号";
    const targets = select([],null,"选择在线固件");
    const download = button("下载并校验", () => {
      const target = destination();
      if (target) return loadSource(() => api(endpoint + "download",M.downloadRequest(station.catalog,target)));
    },"primary","download");
    const fingerprint = el("code");
    const prompt = el("div","stack");
    const refresh = () => {
      const list = visibleTargets();
      station.target = list.some(v => v.id === station.target) ? station.target : list[0]?.id || "";
      targets.replaceChildren(...list.map(entry => new Option(
        [entry.model, entry.mount && entry.mount + " 卡口", Luma.boardName(entry), entry.input_version, entry.id].filter(Boolean).join(" · "), entry.id)));
      if (!list.length) targets.add(new Option("没有匹配的固件",""));
      targets.value = station.target;
      const target = destination();
      fingerprint.textContent = target ? [target.filename,target.sha256].join("\n") : "";
      download.disabled = !target;
      prompt.hidden = !station.pending;
    };
    const reset = () => {
      invalidateSource();
      station.search = query.value;
      station.target = targets.value;
      refresh();
    };
    query.oninput = targets.onchange = reset;
    if (station.pending) {
      const pending = station.pending;
      const {spec} = pending;
      const upload = async file => {
        if (station.pending !== pending || epoch !== pending.revision) return;
        if (!M.baseAllowed(location.hostname,file,spec)) throw Error("请在本机选择字节数匹配的底包。");
        const data = new Uint8Array(await file.arrayBuffer());
        if (station.pending !== pending || epoch !== pending.revision) return;
        const target = destination();
        if (target?.id !== pending.id) return;
        const chunks = [];
        for (let i=0; i<data.length; i+=32768) chunks.push(String.fromCharCode(...data.subarray(i,i+32768)));
        const request = M.downloadRequest(station.catalog,target,btoa(chunks.join("")));
        return loadSource(() => api(endpoint + "download",request));
      };
      prompt.append(note((spec.base_kind === "baseline" ? "所需外部基线" : "所需设备底包") + " · " +
        spec.base_size + " 字节，选择后将在本机核对文件内容。","warn"),
        button("选择匹配的文件",() => pick(".bin,.fri,.dfu",upload),"","folder"));
    }
    group.append(hint(Luma.displayVersion(station.catalog.version) + (station.catalog.offline ? " · 离线缓存" : " · 在线清单")),
      query,targets,fingerprint,download,prompt);
    refresh();
    return group;
  }

  async function pack() {
    const inspected = station.inspected;
    const name = input("text",inspected.firmware.g3_container_name || inspected.firmware.filename);
    if (!await modal("封装 G3 V2.0 容器", [field("内嵌文件名",name),hint("另存一个容器文件，不替换当前选择。")],
      {accept:"封装并下载"})) return;
    if (inspected !== station.inspected) throw Error("固件已更换，请重新选择。");
    const file = await api(endpoint + "pack-v2",{token:inspected.token,embed_name:name.value.trim()},{binary:true});
    saveFile(name.value.trim().replace(/\.bin$/i,"") + "_v2_container.bin",file);
  }

  function fileSection() {
    const drop = el("div","dropzone stack",
      button("选择本机固件",() => pick(".bin,.dfu,.fri,.zip",inspectFile),"","folder"),
      hint("拖入一个 BIN、DFU、FRI 或受支持的 ZIP，最大 16 MiB。"));
    dropping(drop,inspectFile);
    const current = station.inspected?.firmware;
    const history = button("从生成记录载入",() => go("history"),"small");
    const stock = button("载入原版",async () => {
      const choice = select(state.rows.filter(d => d.firmware.matches).map(d => [d.id,workshop.labelFor(d)]),null,"本机原版");
      if (!choice.options.length) throw Error("本机还没有通过校验的原版，请先到固件定制中准备底包。");
      if (await modal("载入设备原版",choice,{accept:"载入"})) {
        await loadSource(() => api(endpoint + "inspect",{device_id:choice.value}));
      }
    },"small");
    const group = el("div","stack",drop,el("div","wrap",history,stock));
    if (current) {
      group.append(el("b","",current.filename),hint([current.protocol,current.format_id,bytes(current.file_size),
        current.g3_container_name || current.model_hint].filter(Boolean).join(" · ")),el("code","","SHA-256  " + current.sha256));
      if (current.warnings?.length) group.append(note(current.warnings.join(" · "), "warn"));
      if (current.protocol === "G3") group.append(button("另存 V2.0 容器",pack,"small"));
      group.append(fold("镜像详情",el("pre","",JSON.stringify(current,null,2))));
    }
    return group;
  }

  function queueSection() {
    const panel = el("div","stack");
    const add = button("添加设备",async () => {
      const choices = state.rows.filter(d => !station.queue.includes(d.id));
      if (!choices.length) throw Error("目录中的设备已全部加入。");
      const search = input("search","","搜索设备");
      search.placeholder = "型号、卡口、基版或候选编号";
      const picker = select([],null,"选择队列设备");
      picker.size = 8;
      const update = () => {
        picker.replaceChildren(...choices.filter(d => M.matches(d,search.value)).map(d =>
          new Option(workshop.labelFor(d) + " · " + workshop.description(d),d.id)));
        picker.selectedIndex = 0;
      };
      search.oninput = update;
      update();
      if (await modal("添加到刷写队列",[search,picker],{accept:"加入队列",check:() => !!picker.value})) {
        disarm();
        station.queue.push(picker.value);
        render();
      }
    },"small","plus");
    panel.append(el("div","between",hint(station.queue.length + " 个版本 · 真机完成 " + station.done.size),add));
    if (!station.queue.length) {
      panel.append(note("添加一个设备，或在固件定制中先选择和配置多台设备。"),
        button("前往固件定制",() => go("workshop"),"","stack"));
      if (selected().length) panel.append(button("加入当前选择",() => replaceQueue([...state.chosen])));
      return panel;
    }
    const list = el("div","flash-list");
    const choice = resolve();
    for (const id of station.queue) {
      const device = row(id);
      const completed = station.done.has(id);
      const caps = M.batchValue(device,"usb_trigger",autoUsb(),workshop.settings(id));
      const focus = button(workshop.labelFor(device),() => {
        station.manual = station.manual === id ? "" : id;
        disarm(); render();
      },"queue-choice");
      focus.setAttribute("aria-pressed",String(choice.deviceId === id));
      const details = [completed ? "已完成" : choice.deviceId === id ? "当前目标" : "待写入",device.identity?.generation,
        caps === undefined || station.stock ? "" : "USB 引闪" + (caps ? "开" : "关")].filter(Boolean);
      const remove = button("",() => {
        station.queue = station.queue.filter(d => d !== id);
        station.done.delete(id);
        if (station.manual === id) station.manual = "";
        disarm(); render();
      },"small ghost icon-btn","close");
      remove.setAttribute("aria-label","从队列移除 " + device.model);
      list.append(el("div","queue-row",el("div","",focus,hint(details.join(" · "))),remove));
    }
    const modes = select([["patch","制作增强固件并刷写"],["stock","恢复原版固件"]],station.stock ? "stock" : "patch","队列操作");
    modes.onchange = () => { station.stock = modes.value === "stock"; disarm(); render(); };
    panel.append(list,field("队列操作",modes));
    if (!station.stock) {
      const usbToggle = select([["default","遵循机型默认"],["on","统一开启"],["off","统一关闭"]],station.usb,"USB 引闪");
      usbToggle.id = "queueUsb";
      usbToggle.onchange = () => {
        station.usb = usbToggle.value;
        try { localStorage.setItem(preferenceKey,JSON.stringify({usb:station.usb})); } catch { /* optional */ }
        disarm(); render();
      };
      panel.append(field("USB 引闪",usbToggle),hint("KEY " + key() + " · 使用固件定制中的密钥与单机选项。单机设置优先。"),
        button("调整密钥与设备选项", () => {
          workshop.selectTargets(station.queue);
          state.stage = "configure";
          go("workshop");
        },"small","tools"));
      const device = row(choice.deviceId);
      if (device) panel.append(fold("当前目标设置",hint(workshop.effective(device).summary),
        ...Object.entries({...M.batchPatch(device,autoUsb()),...workshop.settings(device.id)})
          .map(([id,value]) => hint((device.option_states?.[id]?.label || id) + " · " + String(value)))));
    }
    panel.append(checkbox("缺少原版时自动获取并校验",station.autoFetch,on => { station.autoFetch = on; disarm(); render(); }));
    if (station.queue.length) panel.append(button("重置队列进度",async () => {
      if (await modal("重置进度",hint("完成记录和跳过记录将清空。设备不会受到影响。"),{accept:"重置进度"})) {
        pauseWatch();
        station.done.clear(); station.skipped.clear(); station.written.clear(); station.manual = "";
        render();
      }
    },"ghost small"));
    return panel;
  }

  function dispatchData(dryRun) {
    const device = dryRun ? null : usb();
    if (!dryRun && (!device || !device.hardware_key || device.driver_status !== "ready")) {
      throw Error("请先检查连接，核对驱动和硬件版本。");
    }
    const identity = {
      dry_run:dryRun, force:!dryRun && station.force, verify:station.verify,
      usb_device_id:device?.id || "", expected_hardware_key:device?.hardware_key || ""
    };
    if (station.mode === "file") {
      const inspected = station.inspected;
      if (!inspected?.firmware.valid || !inspected.token) throw Error("请先载入通过检查的固件。");
      if (device && device.protocol !== inspected.firmware.protocol) throw Error("设备升级方式与固件不符。");
      return {path:"start", body:{...identity,token:inspected.token}, name:inspected.firmware.filename,
        digest:inspected.firmware.sha256, protocol:inspected.firmware.protocol};
    }
    if (station.mode !== "direct") throw Error("请先选择并下载固件。");
    // The preview follows the highlighted choice even when no physical identity is sent.
    const target = dryRun ? resolve() : M.resolveTarget(device,station.queue,[...station.done],station.manual,station.force);
    const model = row(target.deviceId);
    if (!model) throw Error(target.reason || "请选择一个待写入的设备版本。");
    if (device && model.identity?.generation !== device.protocol) throw Error("当前目标与设备的升级方式不一致。");
    const body = M.directRequest(model, identity, {...station,key:key(),secret:workshop.secret()},
      workshop.settings(model.id),autoUsb());
    return {path:"direct-flash", body, name:workshop.labelFor(model), protocol:model.identity?.generation,
      model};
  }

  const monitor = new M.JobMonitor(async id => (await api(endpoint + "status/" + encodeURIComponent(id))).job,
    (job, failures) => {
      if (!job) {
        station.interrupted = failures;
        disarm();
        renderProgress();
        return;
      }
      station.job = job;
      station.interrupted = 0;
      if (M.running(job)) return renderProgress();
      const target = station.active;
      M.settle(job,target,station);
      station.active = null;
      state.writing = false;
      if (job.status !== "done" || !target?.dryRun && station.done.size === station.queue.length) pauseWatch();
      if (!target?.dryRun) {
        station.devices = [];
        station.usbId = station.manual = "";
        station.force = false;
      }
      if (target?.dryRun) disarm();
      render();
      scheduleScan();
      if (!active()) toast(job.status === "done" ? "USB 任务完成，请查看结果。" : "USB 任务已停止，请查看详情。");
    });

  function reviewInput(payload) {
    const device = usb();
    const manual = payload.body.force || device.match?.confidence !== "hardware_exact" ||
      !device.match?.hardware_verified || !payload.model || payload.model.id !== device.match?.matched_device_id;
    const confirmation = input("checkbox");
    const lines = [
      note("请先备份原版固件。写入时保持供电，不要拔线。","warn"),
      el("div","compact-line",hint("实际设备"),el("b","",device.g3_device_id || device.description),
        hint([device.protocol,device.vid,device.pid].join(" · "))),
      el("div","compact-line",hint(payload.model ? "目标与硬件版本" : "文件与 SHA-256"),
        el("b","",payload.name),el("code","",payload.model ?
          [payload.model.id,payload.model.identity?.input_version,payload.protocol].filter(Boolean).join(" · ") : payload.digest))
    ];
    if (payload.model?.danger_warning) lines.push(note(payload.model.danger_warning,"alert"));
    if (payload.model && payload.body.mode !== "stock") {
      lines.push(hint("增强固件 · KEY " + payload.body.key));
      if (payload.body.options?.overdrive_level === "1.3") lines.push(note("1.3/1 会增加灯管发热，请勿连续闪光。","alert"));
    }
    if (payload.body.force) lines.push(note("已手动选版。请核对设备型号、卡口、升级协议和所选固件。","alert"));
    if (manual) lines.push(el("label","check-line",confirmation,
      Luma.hasAlternate(payload.model?.id) && !device.g3_v2 ?
        "我已核对型号、卡口、升级协议和固件来源，确认写入所选版本。" :
        "已逐项核实机身型号、卡口、硬件版本和固件来源一致。"));
    return modal("核对并写入真机",lines,{accept:"确认写入真机",danger:true,check:() => {
      if (!manual || confirmation.checked) return true;
      fault("请先核对机身与所选版本。"); return false;
    }});
  }

  async function start(dryRun, autoToken = null) {
    if (busy() || demo || typeof dryRun !== "boolean") return;
    const payload = dispatchData(dryRun);
    const selected = usb();
    const signature = M.sourceFingerprint(selected,payload.body);
    review = true;
    clearTimeout(scanTimer);
    try {
      if (payload.model && !station.stock) await workshop.validateKey();
      if (!dryRun) {
        if (autoToken) {
          if (!canAuto() || signature !== autoToken) { disarm(); return; }
        } else {
          disarm();
          if (!await reviewInput(payload)) return;
        }
        if (!active() || signature !== M.sourceFingerprint(usb(),dispatchData(false).body)) {
          throw Error("所选设备、设置或文件已改变，请重新核对。");
        }
        payload.body.user_confirmed_model = !autoToken;
      }
      station.starting = true;
      station.interrupted = 0;
      station.job = null;
      station.active = {dryRun, name:payload.name, id:payload.model?.id, hardware:selected?.hardware_key};
      state.writing = !dryRun;
      render();
      const result = await api(endpoint + payload.path,payload.body);
      if (!result.job?.job_id) throw Error("未取得任务编号，请确认设备状态。");
      station.starting = false;
      monitor.follow(result.job);
    } catch (err) {
      if (station.starting && !dryRun) {
        station.devices = [];
        station.usbId = "";
        station.force = false;
        if (!err.status) err.message += " 写入结果未知，切勿重复提交。请保持连接并检查设备状态。";
      }
      station.active = null;
      station.starting = false;
      state.writing = false;
      pauseWatch();
      throw err;
    } finally {
      review = false;
      render();
      scheduleScan();
    }
  }

  function canAuto() {
    const device = usb();
    const choice = resolve();
    const model = row(choice.deviceId);
    return Boolean(active() && station.auto && station.monitor && station.devices.length === 1 &&
      station.mode === "direct" && !station.manual && !station.force && !station.stock &&
      device?.match?.auto_flash_safe && device.driver_status === "ready" && device.hardware_key &&
      choice.kind === "exact" && model && !model.danger_warning && !station.done.has(model.id) &&
      workshop.settings(model.id).overdrive_level !== "1.3" &&
      !station.written.has(device.hardware_key) && !station.skipped.has(device.hardware_key));
  }

  function countdown() {
    if (!canAuto() || busy() || station.countdown) return;
    const token = M.sourceFingerprint(usb(),dispatchData(false).body);
    station.countdown = 8;
    render();
    countdownTimer = setInterval(() => {
      if (!canAuto() || busy()) { disarm(); render(); scheduleScan(); return; }
      if (--station.countdown > 0) return renderProgress();
      clearInterval(countdownTimer);
      // Server performs a fresh identity and protocol check against this same hardware key.
      attempt(() => start(false,token));
    },1000);
  }

  function scheduleScan() {
    clearTimeout(scanTimer);
    if (active() && station.monitor && !busy() && !station.countdown) {
      scanTimer = setTimeout(() => attempt(() => scan(false)),2500);
    }
  }

  async function scan(force = true) {
    if (busy() || demo || station.countdown) return;
    const before = usb();
    const fingerprint = JSON.stringify([station.devices,station.warnings]);
    station.scanning = true;
    if (force) render();
    try {
      const reply = await api(endpoint + "scan-match", {probe:true,force_probe:force,queue:station.queue,done:[...station.done]});
      if (!active()) return;
      station.devices = reply.busy ? [] : reply.devices;
      station.warnings = [...(reply.scan_warnings || [])];
      if (reply.busy) station.warnings.push("另一项刷写正在运行，请等待完成后重试。");
      const preferred = station.devices.find(d => d.id === before?.id && d.hardware_key === before?.hardware_key);
      station.usbId = preferred?.id || (station.devices.length === 1 ? station.devices[0].id : "");
      if (!preferred) station.force = false;
      station.scanned = true;
    } catch (err) {
      station.devices = [];
      station.usbId = "";
      station.force = false;
      pauseWatch();
      throw err;
    } finally {
      station.scanning = false;
      if (force || fingerprint !== JSON.stringify([station.devices,station.warnings])) render();
      if (canAuto()) countdown();
      scheduleScan();
    }
  }

  async function arm() {
    if (busy()) return;
    if (station.auto) { disarm(); render(); scheduleScan(); return; }
    const models = station.queue.filter(id => !station.done.has(id)).map(row);
    if (station.mode !== "direct" || !models.length || station.stock || station.force) {
      throw Error("请先准备增强固件队列并关闭手动选版。");
    }
    await workshop.validateKey();
    const confirmation = input("checkbox");
    const accepted = await modal("允许本次队列自动写入真机", [
      note("仅对硬件唯一匹配的目标生效，每台倒计时 8 秒。请先保留回退文件。离开刷写台或出现异常会暂停自动写入。","alert"),
      hint("配对 KEY " + key() + " · " + (station.verify ? "启用回读校验" : "未启用回读校验")),
      ...models.map(d => el("p","",workshop.labelFor(d) + " · " + workshop.description(d))),
      el("label","check-line",confirmation,"我已核对整份队列，允许依次写入匹配的真机。")
    ], {accept:"开启自动写入",danger:true,check:() => {
      if (!confirmation.checked) fault("请先核对机身和队列。");
      return confirmation.checked;
    }});
    if (!accepted || !active()) return;
    station.manual = "";
    station.monitor = station.auto = true;
    await scan();
  }

  function connectionSection() {
    const panel = el("section","card stack",el("div","between",el("h2","","设备连接"),
      button(station.scanning ? "检查中…" : "扫描 USB",() => scan(),"small","usb")));
    const device = usb();
    panel.append(hint("进入升级模式后接入数据线。模拟演练无需扫描。"));
    const watch = checkbox("持续检测连接",station.monitor,on => {
      if (!on) { pauseWatch(); render(); return; }
      station.monitor = true; return scan();
    });
    panel.append(watch);
    if (station.devices.length) {
      const selectDevice = select([["","选择一台设备"], ...station.devices.map(item => [item.id,
        [item.g3_device_id || item.description,item.protocol,item.vid,item.pid].join(" · ")])],station.usbId,"USB 设备");
      selectDevice.onchange = () => {
        station.usbId = selectDevice.value;
        station.force = false;
        disarm(); render();
      };
      panel.append(selectDevice);
    } else if (station.scanned) panel.append(note("未发现可刷写设备。请检查升级模式、数据线和驱动。","warn"));
    if (device) {
      const m = device.match || {};
      panel.append(note(m.reason || device.driver_message || device.protocol,
        m.blocked ? "alert" : m.hardware_verified ? "ok" : "warn"));
      if (device.driver_message) panel.append(hint(device.driver_message));
      panel.append(fold("USB 信息",el("pre","",JSON.stringify(device,null,2))));
    }
    for (const warning of station.warnings) panel.append(note(warning,"warn"));
    panel.append(checkbox("G1 / G2 写入后回读校验", station.verify, on => {
      station.verify = on; disarm(); render();
    }));
    if (device) panel.append(checkbox("手动选版，单独核对型号差异", station.force, on => {
      station.force = on; disarm(); render();
    }));
    if (station.force) panel.append(note("无法核实机型时请取消，手动选版不会跳过协议和文件检查。","alert"));
    const dry = button("模拟演练", () => start(true),"","play");
    const real = button("核对并写入真机",() => start(false),"danger");
    let reason = "";
    try { dispatchData(true); } catch (err) { dry.disabled = true; reason = err.message; }
    try { dispatchData(false); } catch (err) { real.disabled = true; if (device) reason = err.message; }
    panel.append(el("div","wrap flash-actions",dry,real));
    if (reason) panel.append(hint(reason));
    if (station.mode === "direct" && station.queue.length && !station.stock && !station.force) {
      panel.append(button(station.auto ? "暂停自动写入" : "设置队列自动写入",arm,"small ghost"));
    }
    return panel;
  }

  function renderProgress() {
    const parent = $("flashProgress");
    if (!active() || !parent) return;
    parent.hidden = !(station.job || station.starting || station.countdown || station.auto);
    parent.replaceChildren();
    if (station.auto) {
      const text = station.countdown ? (usb()?.match?.matched_model || "设备") + " 将在 " + station.countdown + " 秒后写入真机" :
        "已允许自动写入，正在等待唯一匹配的目标。";
      parent.append(note(text,"alert"),button("暂停自动写入", () => { disarm(); render(); scheduleScan(); },"danger"));
    }
    if (station.starting) parent.append(hint("正在准备，请不要断开连接…"));
    const job = station.job;
    if (!job) return;
    const names = {queued:"等待执行",running:"进行中",done:"完成",error:"未完成",cancelled:"已中止"};
    const progress = el("progress");
    progress.max = 100; progress.value = job.progress?.percent || 0;
    const kind = job.result?.dry_run || job.device?.backend === "dry_run" || station.active?.dryRun ? "模拟" : "真机";
    const heading = el("div","between",el("h3","",kind + " · " + names[job.status]),stamp(progress.value.toFixed(0) + "%"));
    parent.append(heading,progress,hint(job.progress?.message || job.status));
    if (station.interrupted) parent.append(note("连接中断，正在重新查询任务。请勿重复提交。","warn"));
    if (job.error) parent.append(note(job.error,"alert"));
    if (job.status === "done") parent.append(note(kind === "模拟" ? "演练完成，未写入真机。" : "写入已完成。重启后请核对设备版本。","ok"));
    if (job.logs?.length) {
      const details = fold("任务日志",el("pre","",job.logs.join("\n")));
      details.open = Boolean(station.logsOpen);
      details.ontoggle = () => { if (details.isConnected) station.logsOpen = details.open; };
      parent.append(details);
    }
    if (M.running(job)) parent.append(button("中止任务",async () => {
      if (station.job?.job_id !== job.job_id || !M.running(station.job)) return;
      if (!await modal("中止任务",note("中止真机刷写可能需要重新进入升级模式恢复。","warn"),{accept:"确认中止",danger:true})) return;
      if (station.job?.job_id !== job.job_id || !M.running(station.job)) return;
      disarm();
      await api(endpoint + "cancel/" + encodeURIComponent(job.job_id), {});
      toast("已请求中止，正在等待任务结束。");
    },"small","stop"));
  }

  function render() {
    if (!active()) return;
    if (demo) {
      $("station").replaceChildren(note("演示模式不访问 USB。可在首页使用模拟引闪，或退出演示后导入固件演练。"));
      return;
    }
    const modes = el("div","segment");
    for (const [id,label] of [["direct","定制队列"],["file","本机文件"],["online","在线清单"]]) {
      const tab = button(label,() => changeMode(id));
      tab.setAttribute("aria-pressed",String(id === station.mode));
      modes.append(tab);
    }
    const target = el("section","card stack",el("h2","","固件来源"),modes,
      station.mode === "direct" ? queueSection() : station.mode === "file" ? fileSection() : onlineSection());
    if (station.loading) target.append(hint("正在读取并校验，请稍候…"));
    const device = connectionSection();
    const progress = el("section","card stack");
    progress.id = "flashProgress";
    const disable = flashed() || station.loading || !!station.countdown;
    target.inert = disable;
    device.inert = disable || station.scanning && !station.monitor;
    $("station").replaceChildren(el("div","station-columns",target,el("div","stack",progress,device)));
    renderProgress();
  }

  pages.set("station",{
    init() {
      try { station.usb = M.usbPreference(JSON.parse(localStorage.getItem(preferenceKey))); } catch { /* optional */ }
    },
    show:render,
    leave() {
      pauseWatch();
      station.force = false;
      station.devices = [];
      station.usbId = "";
      station.scanned = false;
      station.warnings = [];
    }
  });
  Bench.station = {replaceQueue,inspectBuild};
})();
