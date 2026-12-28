/* Lighting adapters. Discovery, OS permission prompts and writes require separate user actions. */
(() => {
  "use strict";
  const {$, state, demo, pages, el, button, input, select, checkbox, fold, stamp, note, hint, field,
    toast, locked, api, modal, fault} = Bench;
  let desk, trigger, outcome, group = "ALL", busy = false;
  const paired = new Map();
  const transports = {sim:"仅模拟",web_ble:"浏览器蓝牙",gateway_ble:"BLE 网关帧",x3pro_bridge:"X3 Pro 桥接帧"};
  const cables = {sim:"虚拟连接",backend_serial:"本机串口",webserial:"浏览器串口",webusb:"浏览器 USB"};
  const commands = {test_fire:"试闪",shutter_fire:"快门",preflash:"预闪",hss_fire:"高速同步",multi_fire:"频闪"};
  let serialPort = null, webDevice = null, usbEndpoint = null;
  const active = () => state.room === "lights";
  const json = data => el("pre","",JSON.stringify(data,null,2));
  const groups = (value = "ALL") => select(Object.keys(desk.group_colors).map(g => [g,g === "ALL" ? "全部组" : g + " 组"]),value,"灯组");
  const brands = () => Object.values(desk.brands);
  const brandOptions = () => brands().map(v => [v.id,v.short_label]);
  const brand = id => desk.brands[id];
  const locationOptions = () => desk.positions.map(p => [p.id,p.label]);
  const deviceUrl = light => "/api/ble/lights/" + encodeURIComponent(light.id);

  function numeric(value,min,max) {
    const control = input("number",value);
    control.min = min; control.max = max; control.required = true;
    return control;
  }

  async function refresh() {
    const reply = await api("/api/ble/status");
    desk = reply;
    if (active()) render();
  }

  function payload(hex) {
    const compact = hex.replace(/\s/g,"");
    if (!/^(?:[\da-f]{2})+$/i.test(compact)) throw Error("帧内容不完整，已停止。");
    return Uint8Array.from(compact.match(/../g),value => parseInt(value,16));
  }

  async function send(lightId, frames) {
    const link = paired.get(lightId);
    if (!link) return;
    if (!link.device.gatt.connected) throw Error("蓝牙已断开，需要重新连接。");
    for (const packet of frames || []) {
      if (!packet.frames_hex?.length) throw Error("没有可下发的灯光帧。");
      for (const hex of packet.frames_hex) {
        const bytes = payload(hex);
        if (link.out.properties.writeWithoutResponse) await link.out.writeValueWithoutResponse(bytes);
        else await link.out.writeValueWithResponse(bytes);
      }
    }
  }

  async function connectLight(cfg) {
    const deviceBrand = brand(cfg.brand);
    if (!navigator.bluetooth || !deviceBrand.gatt_service || !deviceBrand.gatt_write) {
      throw Error("当前设备或浏览器不支持直接蓝牙连接，请选择模拟或配套网关。");
    }
    const serviceId = deviceBrand.gatt_service.toLowerCase();
    const device = await navigator.bluetooth.requestDevice({filters:[{services:[serviceId]}]});
    try {
      const server = await device.gatt.connect();
      const service = await server.getPrimaryService(serviceId);
      const out = await service.getCharacteristic(deviceBrand.gatt_write.toLowerCase());
      const reply = await api("/api/ble/lights",{...cfg, name:device.name || cfg.name, address:device.id});
      const id = reply.light.id;
      paired.set(id,{device,out});
      device.addEventListener("gattserverdisconnected",() => {
        if (paired.get(id)?.device === device) paired.delete(id);
        if (active()) render();
      },{once:true});
      return reply;
    } catch (err) {
      device.gatt.disconnect();
      throw err;
    }
  }

  async function newLight(found = {}) {
    const type = select(brandOptions(),found.brand || "godox_mesh","品牌");
    const name = input("text",found.name || "");
    const address = input("text",found.address || "");
    const target = groups(found.group || "A");
    const position = select(locationOptions(),found.position || "key");
    const transport = select(Object.entries(transports),"sim");
    const extra = el("textarea"); extra.rows = 3;
    extra.placeholder = '{"mesh_dst":"0xC001"}';
    let params = {};
    const contents = [el("div","grid",field("品牌与协议",type),field("连接方式",transport),field("名称",name),
      field("地址",address),field("组别",target),field("灯位",position)),
      hint("默认创建虚拟灯具。网关和桥接模式只生成指令帧，需要配套硬件执行。浏览器直连会请求蓝牙权限。"),
      fold("设备专用配置",field("本机参数 JSON",extra),hint("可填写 profile、mesh_dst、mesh_iv_index 或 inkee_uuid 等参数。"))];
    if (!await modal("添加常亮灯",contents,{accept:"添加灯具",check:() => {
      if (extra.value.trim()) {
        try { params = JSON.parse(extra.value); } catch { throw Error("设备参数需要合法 JSON。"); }
        if (!params || Array.isArray(params) || typeof params !== "object") throw Error("设备参数须为对象。");
      }
      return true;
    }})) return;
    const cfg = {brand:type.value,name:name.value.trim(),address:address.value.trim(),group:target.value,
      position:position.value,transport:transport.value};
    for (const k of ["profile","mesh_dst","mesh_net_key","mesh_app_key","mesh_iv_index","inkee_uuid","inkee_group_id","is_lcp"]) {
      if (Object.hasOwn(params,k)) cfg[k] = params[k];
    }
    if (cfg.transport === "web_ble") outcome = await connectLight(cfg);
    else outcome = await api("/api/ble/lights",cfg);
    await refresh();
  }

  async function discover() {
    const filter = select([["all","全部品牌"],...brandOptions()],"all");
    const time = numeric(4,1,20);
    if (!await modal("扫描附近的蓝牙设备",[hint("仅在本次扫描期间读取附近广播。没有蓝牙支持时将标明模拟设备。"),
      field("品牌",filter),field("扫描秒数",time)],{accept:"开始扫描",check:() => time.reportValidity()})) return;
    const result = await locked("正在扫描…",() => api("/api/ble/scan",{brand:filter.value,timeout:time.valueAsNumber}));
    const list = el("div","stack",note(result.note,result.mode === "live" ? "ok" : "warn"));
    let single;
    for (const found of result.devices) {
      list.append(el("div","between",el("div","",el("b","",found.name || found.brand),hint(found.address || "")),
        button("选择",() => { single = found; $("sheet").close(); },"small")));
    }
    await modal("扫描结果",list);
    if (single) await newLight(single);
  }

  async function configure(light) {
    const specs = {
      group:["组别",groups(light.group)],position:["灯位",select(locationOptions(),light.position)],
      mode:["模式",select(["CCT",...(brand(light.brand).supports_hsi ? ["HSI"] : []),
        ...(brand(light.brand).supports_fx ? ["FX"] : [])].map(s => [s,s]),light.mode)],
      dim:["亮度 %",numeric(light.live_dim,0,100)],cct:["色温 K",numeric(light.cct,1800,10000)],
      pulse_ms:["同步时长 ms",numeric(light.pulse_ms,10,5000)],gm:["绿品偏移",numeric(light.gm,-10,10)]
    };
    if (brand(light.brand).supports_hsi) {
      specs.hue = ["色相",numeric(light.hue,0,360)];
      specs.sat = ["饱和度",numeric(light.sat,0,100)];
    }
    if (brand(light.brand).supports_fx) {
      specs.fx_id = ["效果 ID",numeric(light.fx_id,1,255)];
      specs.fx_speed = ["效果速度",numeric(light.fx_speed,0,100)];
    }
    const changes = {};
    const fields = el("div","grid");
    for (const [key,[title,control]] of Object.entries(specs)) {
      control.onchange = () => { changes[key] = control.type === "number" ? control.valueAsNumber : control.value; };
      fields.append(field(title,control));
    }
    const physical = paired.has(light.id);
    const content = [fields,checkbox("开启常亮灯",light.on,on => { changes.on = on; }),
      checkbox("闪光同步，待机时压暗灯光",light.flash_mode,on => { changes.flash_mode = on; })];
    if (physical) content.push(note("确认后将通过蓝牙下发到灯具。","warn"));
    if (await modal(light.name + " · 灯光设置",content,{accept:physical ? "应用到灯具" : "应用设置",
      check:() => Object.values(specs).every(([,control]) => control.reportValidity())})) {
      if (!Object.keys(changes).length) return;
      await adjust(light,changes);
    }
  }

  async function adjust(light,changes) {
    if (light.transport === "web_ble" && !paired.has(light.id)) throw Error("当前灯具已断开，请重新连接。");
    outcome = await api(deviceUrl(light) + "/config",changes);
    try { await send(light.id,outcome.encoded_frames); }
    finally { await refresh(); }
  }

  async function pulse(reply) {
    await Promise.all((reply?.pulses || []).filter(p => paired.has(p.light_id)).map(async p => {
      try {
        await send(p.light_id,p.rising_frames);
        await new Promise(resolve => setTimeout(resolve,p.pulse_ms));
      } finally { await send(p.light_id,p.falling_frames); }
    }));
  }

  async function remove(light) {
    paired.get(light.id)?.device.gatt.disconnect();
    paired.delete(light.id);
    await api(deviceUrl(light) + "/delete",{});
    await refresh();
  }

  function lamp(light) {
    const actions = el("div","wrap",button("调节",() => configure(light),"small","tools"),
      button("移除",() => remove(light),"small ghost","remove"));
    if (light.transport === "web_ble" && !paired.has(light.id)) {
      actions.prepend(button("重新连接",async () => {
        outcome = await connectLight({...light,connected:true});
        await refresh();
      },"small"));
    }
    const heading = el("div","between",el("h3","",light.name),stamp(light.group + " · " + light.position_label));
    const power = el("meter");
    power.min = 0; power.max = 100; power.value = light.live_dim;
    power.setAttribute("aria-label","当前亮度");
    const linkState = paired.has(light.id) ? "已连接" : light.transport === "web_ble" ? "已断开" : transports[light.transport];
    const more = fold("灯具信息与帧",json(light));
    if (light.brand === "godox_24g") {
      const pair = async action => {
        if (await modal("生成配对指令",hint("请确认所选灯具与组别。"),{accept:"生成指令"})) await adjust(light,{action});
      };
      more.append(el("div","wrap",button("配对",() => pair("pair"),"small"),button("解除配对",() => pair("unpair"),"small")));
    }
    return el("section","card stack",heading,hint(light.brand_label + " · " + linkState),
      el("div","between",el("b","",light.live_dim + "% · " + light.cct + " K"),stamp(light.flash_mode ? "闪光同步" : light.on ? "常亮" : "已关")),
      power,actions,more);
  }

  async function closeBrowserCable() {
    const serial = serialPort, device = webDevice;
    serialPort = webDevice = usbEndpoint = null;
    if (serial?.writable) await serial.close();
    if (device?.opened) await device.close();
  }

  async function connectCable() {
    const transport = select(Object.entries(cables),"sim");
    const backendPorts = (trigger?.ports || []).filter(p => p.port && !p.port.startsWith("SIM-"));
    const port = select(backendPorts.map(p => [p.port,p.port + " · " + p.description]),null);
    const address = field("本机串口",port);
    address.hidden = true;
    transport.onchange = () => { address.hidden = transport.value !== "backend_serial"; };
    if (!await modal("连接 Type-C 引闪器",[field("连接方式",transport),address,
      hint("默认使用虚拟连接。真实串口或浏览器 USB 仅用于已确认支持引闪协议的设备，禁止选择升级模式中的设备。")],
      {accept:"连接",check:() => {
        if (transport.value === "backend_serial" && !port.value) throw Error("当前未发现可用串口。");
        return true;
      }})) return;
    const cfg = {transport:transport.value};
    try {
      if (cfg.transport === "webserial") {
        if (!navigator.serial) throw Error("浏览器不支持 Web Serial。");
        serialPort = await navigator.serial.requestPort();
        await serialPort.open({baudRate:115200});
      } else if (cfg.transport === "webusb") {
        if (!navigator.usb) throw Error("浏览器不支持 WebUSB。");
        webDevice = await navigator.usb.requestDevice({filters:[{vendorId:0x0483,productId:0x5740}]});
        await webDevice.open();
        if (!webDevice.configuration) await webDevice.selectConfiguration(1);
        const intf = webDevice.configuration.interfaces.find(v => v.alternate.endpoints.some(e => e.direction === "out" && e.type === "bulk"));
        if (!intf) throw Error("没有兼容的 USB 数据接口。");
        await webDevice.claimInterface(intf.interfaceNumber);
        usbEndpoint = intf.alternate.endpoints.find(e => e.direction === "out" && e.type === "bulk").endpointNumber;
      } else if (cfg.transport === "backend_serial") cfg.port = port.value;
      trigger = await api("/api/usbc/connect",cfg);
    } catch (err) { await closeBrowserCable(); throw err; }
    render();
  }

  async function configureCable() {
    const initial = trigger.trigger_config;
    const channel = numeric(initial.channel,1,32), id = numeric(initial.rf_id,0,99);
    const key = input("text",initial.key_hex), delay = numeric(initial.sync_delay_ms,-100,200);
    const groupField = groups(initial.group), power = input("text",initial.power);
    let pairedKey = initial.key_enabled, hybrid = initial.hybrid_led_flash;
    const form = el("div","grid",field("频道",channel),field("无线 ID",id),field("组别",groupField),field("功率",power),
      field("同步延时 ms",delay),field("配对 KEY",key));
    if (!await modal("Type-C 引闪参数",[form,checkbox("启用配对",pairedKey,v => {pairedKey = v;}),
      checkbox("联动常亮灯",hybrid,v => {hybrid = v;})],{accept:"应用设置",check:() => [channel,id,delay].every(c => c.reportValidity())})) return;
    trigger = await api("/api/usbc/config",{channel:channel.valueAsNumber,rf_id:id.valueAsNumber,key_hex:key.value,
      key_enabled:pairedKey,sync_delay_ms:delay.valueAsNumber,hybrid_led_flash:hybrid,group:groupField.value,power:power.value});
    group = groupField.value;
    render();
  }

  async function writeCable(frames) {
    const bytes = Uint8Array.from([...frames.x3pro_b2_bytes,...frames.fast_4b_bytes]);
    if (trigger.transport === "webserial") {
      if (!serialPort?.writable) throw Error("串口已断开，请重新连接。");
      const writer = serialPort.writable.getWriter();
      try { await writer.write(bytes); } finally { writer.releaseLock(); }
    } else if (trigger.transport === "webusb") {
      if (!webDevice?.opened || usbEndpoint == null) throw Error("USB 已断开，请重新连接。");
      const result = await webDevice.transferOut(usbEndpoint,bytes);
      if (result.status !== "ok" || result.bytesWritten !== bytes.length) throw Error("引闪指令未完整发送。");
    } else if (trigger.transport === "backend_serial" && !frames.serial_written) {
      throw Error(frames.serial_error || "串口未确认发送。");
    }
  }

  async function fire(command, cable) {
    if (busy) return;
    if (cable && !trigger?.connected) throw Error("请先连接 Type-C 引闪器。");
    const actual = (cable && trigger.transport !== "sim") || paired.size > 0;
    if (actual && !await modal("设备试闪",note("所选设备将实际出光，请确认环境和组别安全。","warn"),
      {accept:"确认试闪",danger:true})) return;
    busy = true;
    try {
      outcome = await locked("正在执行灯光操作…",async () => {
        const reply = await api(cable ? "/api/usbc/trigger" : "/api/ble/flash_pulse",{group,fire_cmd:command});
        if (cable) await writeCable(reply.usbc_frames);
        await pulse(cable ? reply.ble_pulse : reply);
        return reply;
      });
      toast(actual ? "指令已提交，请核对设备响应。" : "已完成模拟，未向真机发送。");
    } finally { busy = false; await refresh(); }
  }

  function render() {
    if (!active()) return;
    const title = button("添加常亮灯",() => newLight(),"primary","plus");
    const scan = button("扫描蓝牙",discover,"","radio");
    const importDb = button("读取本机 Amaran 灯具",async () => {
      const data = await api("/api/ble/amaran/import-db");
      if (!data.available) throw Error(data.message || "未发现本机灯具数据。");
      let picked;
      const list = data.lights.map(l => button(l.name || l.address || "Amaran",() => {picked = l; $("sheet").close();}));
      await modal("本机灯具",list.length ? list : hint("没有可选灯具。"));
      if (picked) await newLight({...picked,brand:"amaran_mesh"});
    },"small");
    $("actions").replaceChildren(scan,title);
    const studio = el("div","stack");
    const cable = el("section","card stack",el("div","between",el("h2","","Type-C 引闪器"),
      stamp(trigger?.connected ? cables[trigger.transport] : "未连接")));
    if (!trigger) {
      cable.append(hint("按需读取串口列表，或使用无硬件的虚拟连接。"),
        button("查看连接方式",async () => { trigger = await api("/api/usbc/status"); render(); },"","usb"));
    } else if (!trigger.connected) {
      cable.append(button("选择连接方式",connectCable,"","usb"));
    } else {
      const cfg = trigger.trigger_config;
      cable.append(hint([trigger.device_name,"CH " + cfg.channel,"ID " + cfg.rf_id,cfg.power].join(" · ")),
        el("div","wrap",button("引闪参数",configureCable,"small","tools"),
          button("断开",async () => {
            await closeBrowserCable();
            trigger = await api("/api/usbc/disconnect",{});
            render();
          },"small")));
    }
    const target = groups(group), mode = select(Object.entries(commands),"shutter_fire","同步动作");
    target.onchange = () => {group = target.value;};
    const pulse = button("常亮灯同步",() => fire(mode.value,false),"primary");
    pulse.disabled = !desk.lights.length;
    const triggerButton = button("Type-C 引闪",() => fire(mode.value,true),"primary");
    triggerButton.disabled = !trigger?.connected;
    const deck = el("section","card stack",el("h2","","联动控制"),el("div","wrap",target,mode),
      el("div","wrap",pulse,triggerButton),hint("同步脉冲只作用于已设置闪光同步的灯具。"),
      fold("本机灯具资料",importDb));
    studio.append(el("div","station-columns",cable,deck));
    if (!desk.lights.length) studio.append(note("可以先添加虚拟常亮灯，调整亮度、色温和组别，再试用闪光同步。"));
    else studio.append(el("div","grid",...desk.lights.map(lamp)));
    if (outcome) studio.append(fold("最近操作与指令帧",json(outcome)));
    $("lights").replaceChildren(studio);
  }

  window.addEventListener("pagehide",() => {
    for (const link of paired.values()) link.device.gatt.disconnect();
    closeBrowserCable().catch(() => {});
  });

  pages.set("lights", {async show() {
    if (demo) return $("lights").replaceChildren(note("演示模式不访问灯具，请使用无线模拟。"));
    await refresh();
  }});
})();
