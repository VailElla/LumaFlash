/* Virtual radio bench. The simulator owns the node set, LCD frames and delivery log. */
(() => {
  "use strict";
  const {$, state, pages, el, button, input, select, checkbox, fold, stamp, note, hint, field,
    row, saveFile, toast, fault, attempt, locked, api, modal, workshop} = Bench;
  const path = "/api/sim/";
  const nodePath = node => path + "nodes/" + encodeURIComponent(node.node_id) + "/";
  let catalog, studio, focus = "", last = null, log = [], preset = "", generation = 0;
  const chosen = () => studio?.nodes.find(n => n.node_id === focus);
  const values = arr => arr.map(v => [v,v]);
  const actions = {
    set_mode_link:"模式联动", set_pairing_mode:"配对模式",
    test_fire:"试闪", test_flash:"单灯试闪", shutter_fire:"模拟快门", hss_fire:"高速同步", preflash:"预闪",
    multi_fire:"频闪", toggle_key:"切换 KEY", touch_key_mode:"触屏 KEY", long_press_wheel:"长按拨轮",
    toggle_anti_replay:"切换抗重放", advance_ar_counter:"推进计数器", clear_atk_alarm:"清除告警",
    toggle_beeper:"切换蜂鸣", toggle_modeling:"切换造型灯", toggle_led_flash_mode:"切换灯光同步",
    power_up:"提高功率", power_down:"降低功率", sync_all_groups:"同步全部组", tcm_convert:"TTL 转手动",
    prepare_exposure:"准备曝光", cancel_exposure:"取消曝光", begin_exposure:"开始曝光",
    channel_scan:"扫描频道", reboot_node:"重启节点", reset:"重置节点", set_power:"设置输出",
    set_power_bounds:"设置功率范围", set_group_mode:"分组模式", set_group_power:"分组功率",
    set_group_ev:"分组曝光补偿", set_zoom:"设置变焦", set_sync_mode:"同步方式", set_multi_params:"频闪参数",
    led_control:"常亮灯控制", set_tx_id:"机位编号", set_anti_replay:"抗重放设置", all_power_step:"全组步进",
    receive_preparation:"接收准备", send_raw:"虚拟原始帧", usb_report:"虚拟 USB 报文"
  };

  const pairing = n => n.anti_replay_active ? "AR" : n.key_enabled ? "KEY" : "OFF";
  const modeEdit = action => ["set_mode_link","set_pairing_mode","toggle_key","touch_key_mode",
    "long_press_wheel","toggle_anti_replay","set_anti_replay"].includes(action);

  function json(data) { return el("pre","",JSON.stringify(data,null,2)); }
  function number(value,min,max) {
    const control = input("number",value);
    control.min = min; control.max = max; control.required = true;
    return control;
  }
  function parseData(text) {
    let data;
    try { data = JSON.parse(text || "{}"); } catch { throw Error("请检查 JSON 格式。"); }
    if (!data || Array.isArray(data) || typeof data !== "object") throw Error("参数须为 JSON 对象。");
    return data;
  }
  function save(name,data) {
    saveFile(name + ".json",new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
  }

  async function reload() {
    const ticket = ++generation;
    const [scene,frames] = await Promise.all([api(path + "studio"),api(path + "rf/log?limit=200")]);
    if (ticket !== generation || state.room !== "sim") return;
    studio = scene;
    log = frames.frames.filter(frame => !frame.burst_tag?.startsWith("mode_link_"));
    if (!chosen()) focus = studio.nodes[0]?.node_id || "";
    render();
  }

  async function change(url, body, message) {
    const previous = new Map(studio.nodes.map(n => [n.node_id,n.flash_count]));
    const reply = modeEdit(body.action) ? await api(path + url,body) : await locked(message,() => api(path + url,body));
    if (reply.node?.node_id) focus = reply.node.node_id;
    last = modeEdit(body.action) ? null : reply.action_result || reply.mcu || reply.screen || null;
    if (reply.cmd) last = {...reply, node:undefined};
    await reload();
    if (modeEdit(body.action)) return reply;
    const direct = body.action === "test_flash";
    if ((reply.frames?.length || direct) && state.room === "sim") {
      const hits = new Set((reply.frames || []).flatMap(f => f.deliveries || [])
        .filter(d => d.status === "accepted" && d.effect === "flash").map(d => d.node_id));
      if (direct && reply.node?.flash_count > previous.get(reply.node.node_id)) hits.add(reply.node.node_id);
      let lit = 0;
      for (const unit of $("sim").querySelectorAll(".node-row")) {
        const node = studio.nodes.find(n => n.node_id === unit.dataset.unit);
        if (!node?.powered || !hits.has(node.node_id) || (!direct && node.radio_mode === "tx") ||
            state.models.get(node.device_id)?.relay) continue;
        unit.classList.add("lit");
        unit.querySelector(".tag").textContent = "已闪光 · " + node.flash_count;
        Luma.pulse(unit);
        lit++;
      }
      if (direct) toast(lit ? "本机试闪完成。" : "本机未闪光。");
      else if (["shutter_fire","hss_fire","multi_fire","test_fire"].includes(body.action)) {
        toast(lit ? lit + " 盏灯已响应。" : "没有灯具闪光，请核对分组与无线设置。");
      } else toast("发送完成，可展开无线记录查看每台设备的响应。");
    }
    return reply;
  }

  function operate(node,method,body) {
    return change("nodes/" + encodeURIComponent(node.node_id) + "/" + method,body,"正在更新虚拟设备…");
  }

  async function addNode() {
    const source = select(catalog.devices.map(d => [d.id, d.model + " · " + d.id]),null,"机型");
    const search = input("search","","搜索机型");
    search.placeholder = "查找设备";
    search.oninput = () => {
      source.replaceChildren(...catalog.devices.filter(d => BenchModel.matches(row(d.id) || d,search.value))
        .map(d => new Option(d.model + " · " + d.id,d.id)));
    };
    const label = input("text");
    const mode = select([["patched","增强"],["original","原版"]],"patched");
    const channel = number(1,1,32), rf = number(5,0,99), key = input("text",workshop.keyText());
    const group = select(values(["ALL",..."ABCDEF0123456789"]),"A");
    let enabled = true;
    const controls = [search,source,field("设备别名",label),el("div","grid",field("固件",mode),field("接收组",group),
      field("频道",channel),field("无线 ID",rf),field("配对 KEY",key)),checkbox("启用 KEY",true,v => { enabled = v; })];
    if (!await modal("添加模拟设备",controls,{accept:"添加",check:() => {
      if (!source.value) fault("请选择机型。");
      return source.value && channel.reportValidity() && rf.reportValidity();
    }})) return;
    const body = {device_id:source.value,firmware_mode:mode.value,key_enabled:mode.value === "patched" && enabled,
      key:key.value,channel:channel.valueAsNumber,rf_id:rf.valueAsNumber,group:group.value};
    if (label.value.trim()) body.label = label.value.trim();
    if (mode.value === "patched") body.options = workshop.settings(source.value);
    await change("nodes",body,"正在创建模拟设备…");
  }

  async function loadPreset() {
    const key = input("text",workshop.keyText());
    const entry = catalog.presets.find(p => p.id === preset);
    if (!entry) return;
    const content = [hint(entry.description), field("场景配对 KEY",key)];
    if (studio.nodes.length) content.push(note("将替换当前 " + studio.nodes.length + " 个模拟节点和帧记录。","warn"));
    if (await modal(entry.name,content,{accept:"载入场景"})) {
      focus = "";
      await change("preset",{preset:entry.id,key:key.value},"正在载入场景…");
    }
  }

  async function configure(node) {
    const fields = el("div","grid");
    const updated = {};
    const controls = [];
    function add(k,title,control) {
      control.onchange = () => {
        updated[k] = control.type === "number" ? control.valueAsNumber : control.value;
      };
      controls.push(control);
      fields.append(field(title,control));
    }
    add("label","别名",input("text",node.label));
    add("channel","频道",number(node.channel,1,32));
    if (node.supports_wireless_id) add("rf_id","无线 ID",number(node.rf_id,0,99));
    if (node.wireless_mode_choices?.length) add("wireless_mode","无线角色",select(values(node.wireless_mode_choices),node.wireless_mode));
    add("group","组别",select(values([...new Set([node.group,...node.supported_groups])]),node.group));
    add("power","输出功率",input("text",node.power));
    add("mode","工作模式",select(values([...new Set([node.mode,"M","TTL","MULTI","OFF"])]),node.mode));
    add("sync_mode","同步方式",select(values(["FRONT","REAR","HSS"]),node.sync_mode));
    if (node.shoot_modes?.length) add("shoot_mode","拍摄设置",select(values(node.shoot_modes),node.shoot_mode));
    add("key","配对 KEY",input("text",node.key_hex));
    if (node.supported_actions.includes("set_tx_id")) add("tx_id","机位编号",number(node.tx_id,0,3));
    const toggles = el("div","wrap");
    for (const [key,title] of Object.entries({beeper:"蜂鸣",modeling_lamp:"造型灯",muted:"静默"})) {
      if (typeof node[key] === "boolean") toggles.append(checkbox(title,node[key],value => { updated[key] = value; }));
    }
    const extra = el("textarea"); extra.rows = 4; extra.placeholder = '{"zoom_mm": 50}';
    const content = [fields,toggles,fold("其他模拟参数",hint("只提交要修改的字段。"),field("JSON 对象",extra))];
    if (await modal(node.label + " · 设置",content,{wide:true,accept:"更新模拟设备",
      check:() => { parseData(extra.value); return controls.every(c => c.reportValidity()); }})) {
      await operate(node,"config",{...parseData(extra.value),...updated});
    }
  }

  async function groupControl(node) {
    const group = select(values(Object.keys(node.groups_state)),Object.keys(node.groups_state)[0]);
    const mode = select(values(["M","TTL","MULTI","OFF"]),"M");
    const power = input("text");
    const ev = number(0,-3,3); ev.step = "0.1";
    function refresh() {
      const settings = node.groups_state[group.value];
      mode.value = settings.mode;
      power.value = settings.power;
      ev.value = settings.ttl_comp;
    }
    group.onchange = refresh;
    refresh();
    if (!await modal("调整分组",[el("div","grid",field("组别",group),field("模式",mode),field("手动功率",power),
      field("TTL 补偿",ev))],{accept:"应用",check:() => ev.reportValidity()})) return;
    const settings = {mode:mode.value,power:power.value,ttl_comp:ev.valueAsNumber};
    await operate(node,"config",{groups_state:{[group.value]:settings}});
  }

  async function advancedAction(node) {
    const selectAction = select(node.supported_actions.map(k => [k,(actions[k] || k) + " · " + k]),null);
    const params = el("textarea");
    params.rows = 5;
    const defaults = {
      set_mode_link:{enabled:!node.mode_link}, set_pairing_mode:{mode:pairing(node)},
      set_group_power:{group:"A",power:"1/16"}, set_group_mode:{group:"A",mode:"M"},
      set_group_ev:{group:"A",ev:0}, set_tx_id:{tx_id:0}, set_zoom:{zoom:50},
      set_power:{power:"1/16"}, set_sync_mode:{sync_mode:"FRONT"},set_multi_params:{times:3,hz:5}
    };
    selectAction.onchange = () => { params.value = JSON.stringify(defaults[selectAction.value] || {},null,2); };
    selectAction.onchange();
    if (await modal("设备指令",[field("可用模拟指令",selectAction), field("参数 JSON",params)],
      {accept:"在模拟器执行",check:() => Boolean(parseData(params.value))})) {
      await operate(node,"action",{action:selectAction.value,params:parseData(params.value)});
    }
  }

  async function mcu(node) {
    const command = select([["regs","读取寄存器"],["call_sync","同步计算"],["step","单步"],["run","运行"],
      ["read_mem","读取模拟内存"],["reset","复位模拟芯片"]]);
    const n = number(1,1,1000000);
    const addr = input("text","0x20000480");
    const len = number(32,1,1024);
    const result = json(node.mcu);
    const execute = button("执行",async () => {
      const {node:ignored,...data} = await api(nodePath(node) + "mcu",{cmd:command.value,params:{n:n.valueAsNumber,addr:addr.value,len:len.valueAsNumber}});
      result.textContent = JSON.stringify(data,null,2);
    },"primary");
    await modal("模拟芯片 · " + node.label,[hint(node.exec_mode + " · 模型模式仅提供状态和同步结果。"),
      el("div","grid",field("操作",command),field("指令数",n),field("内存地址",addr),field("长度",len)),execute,result],{wide:true});
    await reload();
  }

  function hardware(node, inDialog = false) {
    const panel = el("div","face-controls");
    const send = (action,params) => attempt(async () => {
      if (inDialog) $("sheet").close();
      await operate(node,"action",{action,params});
    });
    const remote = node.radio_mode === "tx" && node.supported_actions.includes("test_fire");
    const test = remote ? "test_fire" : "test_flash";
    if (node.powered && !state.models.get(node.device_id)?.relay && node.supported_actions.includes(test)) {
      panel.append(Rotary.face(remote ? "test" : "test_flash",node.label,() => send(test,{})));
    }
    panel.append(Rotary.power(node.powered,node.label,on => send("set_powered",{on})));
    return panel;
  }

  async function screen(node) {
    const base = nodePath(node);
    const output = el("div","stack");
    const display = el("div","lcd-box"), controls = el("div","wrap lcd-controls");
    const detail = hint("");
    const picture = el("img");
    picture.alt = node.label + " · 模拟设备画面";
    picture.draggable = false;
    let lcd, mounted, active = true;
    const current = () => active && output.isConnected && $("sheet").open;
    const queue = new Rotary.Sequence(current, (event,count) => attempt(async () => {
      const params = typeof event === "string" ? {key:event,repeat:count} : event;
      if (params) await api(base + "action",{action:"panel_input",params});
      if (!current()) return false;
      await read();
      return true;
    }), pending => {
      for (const b of controls.querySelectorAll("button:not(.dial-center)")) b.disabled = pending;
    },6);
    const send = key => queue.enqueue(key);
    const point = event => {
      const r = picture.getBoundingClientRect();
      const axis = (p,from,size,n) => Math.min(n-1,Math.max(0,Math.floor((p-from)*n/size)));
      return [axis(event.clientX,r.left,r.width,lcd.width),axis(event.clientY,r.top,r.height,lcd.height)];
    };
    let start;
    picture.onpointerdown = event => {
      if (!lcd.controls?.includes("tap") || !event.isPrimary || event.button !== 0) return;
      picture.setPointerCapture(event.pointerId);
      start = [...point(event),performance.now(),event.pointerId];
    };
    picture.onpointercancel = picture.onlostpointercapture = () => { start = null; };
    picture.onpointerup = event => {
      if (!start || start[3] !== event.pointerId) return;
      const [x,y,time] = start, [x2,y2] = point(event);
      const key = Math.hypot(x-x2,y-y2) > 10 && lcd.controls.includes("swipe") ? "swipe" :
        performance.now()-time > 550 && lcd.controls.includes("hold") ? "hold" : "tap";
      start = null;
      queue.enqueue({key,x,y,x2,y2});
    };
    async function read() {
      const result = await api(base + "screen?native=1");
      const blob = await api(base + "screen?native=1&format=png",undefined,{binary:true});
      if (!active) return;
      lcd = result.screen;
      const src = URL.createObjectURL(blob);
      picture.onload = picture.onerror = () => { URL.revokeObjectURL(src); };
      if (picture.src) URL.revokeObjectURL(picture.src);
      picture.src = src;
      detail.textContent = [lcd.source,lcd.width + " × " + lcd.height,lcd.scope].filter(Boolean).join(" · ");
      const keys = lcd.controls || [];
      const signature = keys.join("|");
      if (signature === mounted) return;
      mounted = signature;
      display.replaceChildren(picture);
      const hasDial = Rotary.supported(keys);
      if (hasDial) display.append(Rotary.dial(keys,node.label,send));
      controls.replaceChildren(button("刷新",() => queue.enqueue(null),"small","refresh"));
      for (const key of keys) {
        if (["tap","swipe","hold"].includes(key) || hasDial && ["left","right","press","long_press"].includes(key)) continue;
        controls.append(Rotary.face(key,node.label,() => send(key)));
      }
      controls.append(hardware(node,true));
    }
    output.append(display,controls,fold("屏幕诊断",detail));
    try {
      if (node.exec_mode === "protocol_model" && node.fallback_reason) throw Error("尚未载入匹配的屏幕镜像。");
      await read();
      if (lcd?.displayNote) output.append(hint(lcd.displayNote));
    } catch (err) {
      const data = await api(base + "screen");
      output.replaceChildren(note("暂无设备画面，仍可练习分组与试闪。"),hardware(node,true),
        fold("查看诊断与模拟状态",hint(err.message),json(data.screen.status_panel || data.screen)));
    }
    await modal(node.label + " · 屏幕",output,{wide:true});
    active = false;
    if (picture.src) URL.revokeObjectURL(picture.src);
    await reload();
  }

  function inspect(node) {
    const body = el("div","stack");
    if (!node) return body;
    const header = el("div","between",el("h2","",node.label),hardware(node));
    const remove = button("移除设备",() => operate(node,"delete",{}),"ghost small","remove");
    if (!node.powered) {
      body.append(header,note("设备已关机，长按电源键开机。"),remove);
      return body;
    }
    const fields = [["频道","CH " + node.channel],["无线 ID",node.rf_id],["分组",node.group],["功率",node.power],
      ["配对",pairing(node)],["模式",node.mode],["试闪",node.flash_count],["接收",node.rx_count]];
    const metrics = el("div","metrics",...fields.map(([name,value]) => el("div","",hint(name),el("strong","mono",String(value ?? "—")))));
    const quick = el("div","wrap");
    if (node.supported_actions.includes("set_mode_link")) {
      quick.append(checkbox("模式联动",node.mode_link,enabled =>
        attempt(() => operate(node,"action",{action:"set_mode_link",params:{enabled}}))));
    }
    if (node.supported_actions.includes("set_pairing_mode")) {
      const modes = node.supported_actions.includes("set_anti_replay") ? ["OFF","KEY","AR"] : ["OFF","KEY"];
      for (const mode of modes) {
        const choose = button(mode,() => operate(node,"action",{action:"set_pairing_mode",params:{mode}}),
          mode === pairing(node) ? "primary small" : "small");
        choose.setAttribute("aria-pressed",String(mode === pairing(node)));
        quick.append(choose);
      }
    }
    const order = ["shutter_fire","preflash","hss_fire","multi_fire","toggle_key","touch_key_mode",
      "power_down","power_up","toggle_modeling","toggle_beeper","tcm_convert","sync_all_groups"];
    for (const action of order) {
      if (!node.supported_actions.includes(action)) continue;
      const nativeTcm = node.wireless_mode === "ONCAM" ? node.native_tcm?.local : node.native_tcm?.groups;
      const title = action === "tcm_convert" && !nativeTcm ? "模拟 TTL 转手动" : actions[action];
      quick.append(button(title,() => operate(node,"action",{action,params:{}}),
        ["test_fire","shutter_fire","test_flash"].includes(action) ? "primary small" : "small"));
    }
    const controls = el("div","wrap",button("调整设置",() => configure(node),"small","tools"),
      ...(!node.display_limit ? [button("查看屏幕",() => screen(node),"small","device")] : []),
      button("设备指令",() => advancedAction(node),"small"),button("模拟芯片",() => mcu(node),"small"));
    if (node.radio_mode === "tx" && Object.keys(node.groups_state || {}).length) {
      controls.prepend(button("分组设置",() => groupControl(node),"small"));
    }
    body.append(header,el("div","wrap",stamp(node.wireless_mode_label || node.kind),
      stamp(node.firmware_mode === "patched" ? "增强" : "原版")),metrics,quick,controls);
    if (node.tcm_path) body.append(hint("机内 TCM · " + node.tcm_path));
    if (node.display_limit) body.append(hint(node.display_limit + " 仍可分组与试闪。"));
    else if (node.fallback_reason) body.append(hint("本机未能载入模拟镜像，当前仅模拟无线协议。"));
    if (last) body.append(fold("上次操作结果",json(last)));
    body.append(fold("完整状态",json(node)),remove);
    return body;
  }

  function frameList() {
    const list = el("section","card stack");
    const saveFrames = button("导出 JSON",() => save("radio-frames",log),"small","download");
    const clear = button("清空记录",() => change("rf/clear",{},"正在清空虚拟帧…"),"ghost small");
    list.append(el("div","between",el("h2","","无线帧记录"),el("div","wrap",saveFrames,clear)));
    if (!log.length) list.append(hint("选择一台主控并试闪，在这里查看每台接收设备的响应。"));
    for (const frame of [...log].reverse()) {
      const title = ["#" + frame.seq,frame.tx_label || frame.tx_device,"CH " + frame.channel,frame.sync_hex,
        frame.is_replay_attack ? "模拟重放" : frame.burst_tag].filter(Boolean).join(" · ");
      const details = fold(title);
      details.ontoggle = () => {
        if (!details.open || details.children.length > 1) return;
        for (const rx of frame.deliveries || []) {
          details.append(hint([rx.label,rx.status,Luma.radioFrameText(rx.reason)].filter(Boolean).join(" · ")));
        }
        if (!frame.is_replay_attack) {
          const mode = select([["hackrf","原帧"],["esp_sdr","短帧"],["tamper","修改后"]],"hackrf","模拟重放方式");
          details.append(el("div","wrap",mode,button("在模拟器重放",() => change("rf/replay_attack",
            {frame_seq:frame.seq,mode:mode.value === "esp_sdr" ? "esp_sdr" : "hackrf",tamper:mode.value === "tamper"},"正在模拟重放…"),"small")));
        }
        details.append(json(frame));
      };
      list.append(details);
    }
    return list;
  }

  function render() {
    const presets = select(catalog.presets.map(p => [p.id,p.name]),preset,"模拟预设");
    presets.onchange = () => { preset = presets.value; };
    const tools = el("div","wrap",presets,button("载入场景",loadPreset),button("添加设备",addNode,"primary","plus"));
    $("actions").replaceChildren(button("刷新",reload,"small","refresh"));
    const nodes = el("div","card stack",tools);
    if (!studio.nodes.length) {
      nodes.append(note("先载入一个场景，或添加自己的设备。虚拟操作不会触发真机。"));
      for (const p of catalog.presets) {
        nodes.append(el("div","stack scene-sample",el("div","between",el("b","",p.name),
          button("打开",() => { preset = p.id; return loadPreset(); },"small")),hint(p.description)));
      }
    }
    for (const node of studio.nodes) {
      const b = button("",() => { focus = node.node_id; last = null; render(); },"node-row");
      const device = row(node.device_id);
      b.dataset.unit = node.node_id;
      b.setAttribute("aria-pressed", String(focus === node.node_id));
      b.append(Luma.instrument(device?.family || node.model,device?.category),
        el("span","",el("b","",node.label),el("small","",["CH " + node.channel, "ID " + node.rf_id, node.group,
          pairing(node)].join(" · "))),
        stamp(!node.powered ? "已关机" : node.radio_mode === "tx" ? "发射 " + node.tx_count :
          state.models.get(node.device_id)?.relay ? "收信 " + node.flash_count : "闪光 " + node.flash_count));
      nodes.append(b);
    }
    const group = el("div","station-columns",nodes);
    if (chosen()) group.append(el("section","card",inspect(chosen())));
    else group.append(el("div","card stack",el("h2","","场景说明"),hint("机位和灯具分别设置频道、无线 ID、配对与功率。存在设备固件时可读取实际模拟屏幕。"),
      fold("频道频率表",...catalog.channels.map(c => hint("CH " + c.channel + " · " + c.freq_mhz + " MHz")))));
    $("sim").replaceChildren(group,fold("无线帧记录 · " + log.length,frameList()));
  }

  pages.set("sim", {
    async show(current) {
      $("sim").replaceChildren(hint("正在准备模拟器…"));
      catalog ||= await api(path + "catalog");
      if (!current()) return;
      preset ||= catalog.presets[0]?.id || "";
      await reload();
    },
    leave() { generation++; }
  });
})();
