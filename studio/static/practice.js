"use strict";

function fillSelect(select, rows) {
  select.replaceChildren(...rows.map(row => {
    const duplicate = rows.some(other => other.name === row.name && other.id !== row.id);
    return new Option(row.name + (duplicate ? " · " + (row.board || row.version) : ""), row.id);
  }));
}

const rig = {senders: [], lamps: [], active: 0};
// Keep local file metadata and UI state out of the simulation request.
const limitedFileHint = "绑定文件可用于无线模拟，无法提供屏控器图集。";
const profiles = new WeakMap();
const identifying = new WeakMap();
const profileErrors = new WeakMap();
const checkingFiles = () => [current(), ...rig.lamps].some(item => identifying.has(item));
const current = () => rig.senders[rig.active];
const modelFor = item => state.models.find(m => m.id === item.model);
let nextCard = 0;
const radio = model => ({model, firmware: "patched", channel: 1, radioId: 0, ar: false});
const position = model => ({...radio(model), powers: {A: "1/16", B: "1/32"}});

function resetScene() {
  closeStudio();
  rig.senders = [position("x3pros")];
  rig.active = state.attempts = 0;
  rig.lamps = [{...radio("ad200proii_mask"), group: "A"}, {...radio("ad100"), group: "B"}];
  if (!$("practice").hidden) showStudio();
}

function element(tag, content, className) {
  const el = document.createElement(tag);
  if (content !== undefined) el.textContent = content;
  if (className) el.className = className;
  return el;
}

function localPowerChoices(item) {
  const bound = cards.get(item)?.data;
  if (bound?.device_id !== item.model) return powers;
  if (item.firmware === "original") return bound.stockLocalPowerChoices ?? powers;
  return (bound.firmware_mode !== "original" ? bound.localPowerChoices : null) ?? powers;
}

function setRadioField(field, item) {
  const key = field.dataset.field;
  const value = key === "firmware" && item.ar ? "ar" : item[key] ?? "1/16";
  if (key === "localPower") {
    const choices = localPowerChoices(item);
    const stamp = choices.join(",");
    if (field.dataset.choices !== stamp) {
      field.replaceChildren(...choices.map(p => new Option(p, p)));
      field.dataset.choices = stamp;
    }
    // A physical dial may stop between the whole-power presets.
    const live = field.querySelector("[data-fine]");
    if (live && live.value !== value) live.remove();
    const bound = cards.get(item)?.data;
    const awaitingStock = item.firmware === "original" && bound?.firmware_mode !== "original" &&
      bound?.stockLocalPowerChoices;
    if (!awaitingStock && !choices.includes(value) && !field.querySelector("[data-fine]")) {
      const option = new Option(value, value);
      option.dataset.fine = "";
      field.add(option);
    }
  }
  field.value = value;
}

function settings(item, remove) {
  const form = $("settings").content.cloneNode(true);
  const sender = !item.group;
  const row = modelFor(item);
  form.querySelector(".variant").textContent = [row.board, "基版 " + row.version,
    row.attachment ? "模拟 S 卡口模块" : row.role].filter(Boolean).join(" · ");
  const button = form.querySelector(".remove");
  button.hidden = !remove;
  button.onclick = remove;
  const input = form.querySelector("input");
  const identify = form.querySelector(".identify");
  const status = form.querySelector(".file-profile small");
  const profile = profiles.get(item);
  identify.disabled = identifying.has(item);
  if (!identify.disabled && !profile && !profileErrors.has(item)) status.classList.add("file-help");
  status.textContent = identify.disabled ? "正在本机核对型号和文件…" :
    (profileErrors.get(item) || "") + (profile?.description || "默认只检查本机已有的固件");
  const existing = cards.get(item)?.data;
  if (existing?.device_id === item.model && existing.display_limit && status.classList.contains("file-help"))
    status.textContent = limitedFileHint;
  identify.onclick = () => input.click();
  if (profile || identify.disabled) {
    const clear = element("button", "取消绑定", "identify");
    clear.onclick = () => {
      profiles.delete(item);
      identifying.delete(item);
      profileErrors.delete(item);
      renderScene();
    };
    status.after(clear);
  }
  input.onchange = async () => {
    const file = input.files[0];
    if (!file) return;
    input.value = "";
    // A sibling result rebuilds the DOM. Bind completion to this device
    // and selection, never to the lifetime of the file input.
    const ticket = {};
    identifying.set(item, ticket);
    profileErrors.delete(item);
    renderScene();
    try {
      const result = await request("/api/guide/practice-profile",
        {id: row.id, filename: file.name, data: await binary(file)});
      if (identifying.get(item) !== ticket) return;
      if (!result.imageToken) throw new Error("文件不在可执行镜像清单内。");
      item.firmware = result.firmware;
      item.ar = false;
      credentials.delete(item);
      profiles.set(item, {imageToken: result.imageToken, description: file.name + " · " + result.label + " · " +
        result.digest.slice(0, 12)});
    } catch (err) {
      if (identifying.get(item) === ticket) profileErrors.set(item, err.message + " 原配置未变。");
    } finally {
      if (identifying.get(item) === ticket) {
        identifying.delete(item);
        if (item === current() || rig.lamps.includes(item)) renderScene();
      }
    }
  };
  for (const field of form.querySelectorAll("select")) {
    const key = field.dataset.field;
    if (key === "model") {
      fillSelect(field, rig.catalog.filter(m => sender ? m.transmitter : m.receiver));
    } else if (key === "localPower") {
      if (sender || row.relay) { field.parentElement.remove(); continue; }
    } else if (key === "group") {
      if (sender) { field.parentElement.remove(); continue; }
      for (const g of "ABCDEF0123456789") field.add(new Option(g, g));
    } else if (key === "channel" || key === "radioId") {
      const ch = key === "channel";
      for (let i = ch ? 1 : 0; i <= (ch ? 32 : 99); i++) field.add(new Option(i || "关闭", i));
    }
    if (key === "firmware" && cards.get(item)?.data?.radioPolicy?.ar_selectable === false)
      field.querySelector('[value="ar"]')?.remove();
    setRadioField(field, item);
    field.onchange = () => {
      if (key === "model" || key === "firmware") {
        identifying.delete(item);
        profileErrors.delete(item);
      }
      if (key === "model" || (key === "firmware" &&
          (item.firmware === "original" || field.value === "original"))) profiles.delete(item);
      if (key === "firmware") {
        const card = cards.get(item);
        if (item.firmware !== "original" && field.value !== "original" &&
            card?.data?.actions.includes("set_pairing_mode")) {
          const mode = field.value === "ar" ? "AR" : field.value === "paired" ? "KEY" : "OFF";
          dispatch(card, "action", {action:"set_pairing_mode", params:{mode}}).then(reply => {
            if (!reply) setRadioField(field, item);
          });
          return;
        }
        // Verified heads retain a compatible setting; the rebound OEM node clamps outside stops.
        if (field.value === "original" && item.firmware !== "original" &&
            !card?.data?.stockLocalPowerChoices &&
            localPowerChoices(item).includes(item.localPower) && !powers.includes(item.localPower)) {
          item.localPower = "1/16";
        }
        item.ar = field.value === "ar";
        item.firmware = item.ar ? "paired" : field.value;
        if (field.value === "original") credentials.delete(item);
      } else {
        item[key] = typeof item[key] === "number" ? Number(field.value) : field.value;
      }
      if (key === "model") {
        credentials.delete(item);
      }
      if (sender && key === "model") {
        for (const g of Object.keys(item.powers)) if (!modelFor(item).panelGroups.includes(g)) delete item.powers[g];
      }
      renderScene();
    };
  }
  return form;
}

// Each device retains its own server-side CPU across DOM updates and shots.
const cards = new Map();
const credentials = new WeakMap();
let studio, inspected, expandedGroups = false, zoom = 0;
const endpoint = "/api/guide/practice-live";

function control(label, fn, style = "small-action") {
  const b = element("button", label, style);
  b.type = "button";
  b.onclick = fn;
  return b;
}

function showStudio() {
  if (!rig.senders.length) return;
  if (!studio) {
    studio = request(endpoint, {op: "begin"}).then(reply => reply.session);
  }
  renderScene();
}

function closeStudio() {
  const previous = studio;
  studio = null;
  cards.clear();
  inspected = null;
  expandedGroups = false;
  if ($("deviceView").open) $("deviceView").close();
  if (previous) previous.then(session => request(endpoint, {op: "end", session})).catch(() => {});
}

function allCards() {
  return [...rig.senders, ...rig.lamps];
}

function cardFor(item) {
  if (!cards.has(item)) {
    const id = (item.group ? "rx" : "tx") + (++nextCard);
    cards.set(item, {id, item, version: 0, log: [], packets: []});
  }
  return cards.get(item);
}

function signature(item) {
  return JSON.stringify([item.model, item.firmware, item.channel, item.radioId, item.ar,
    item.group, item.localPower, item.powers, profiles.get(item)?.imageToken, item.mount]);
}

function report(card, error) {
  card.error = error?.detail || error?.message || "";
  if (inspected === card) {
    $("deviceMessage").classList.toggle("failure", !!card.error);
    text("deviceMessage", card.error);
  }
  refreshCard(card);
}

function updateNode(card, node, watch = false) {
  if (!node || node.node !== card.id) return;
  const prior = card.data;
  const next = prior && prior.generation === node.generation ? {...prior, ...node} : node;
  if (next.displayExecution !== "firmware") {
    delete next.screen;
    delete next.pixelHash;
    next.controls = [];
  } else {
    delete next.reason;
  }
  if (node.panelPackets?.length) {
    card.packets = [...node.panelPackets.slice().reverse(), ...card.packets].slice(0, 16);
    if (inspected === card) frameList(card);
  }
  if (prior?.generation !== next.generation) {
    card.turns = null;
    clearTimeout(card.unlock);
    card.unlock = card.edit = null;
  }
  card.data = next;
  card.error = "";
  if (watch) {
    const item = card.item;
    item.channel = next.channel;
    item.radioId = next.rf_id;
    item.firmware = next.firmware_mode === "original" ? "original" : next.key_enabled ? "paired" : "patched";
    item.ar = next.anti_replay_active;
    if (item.group) {
      const changedGroup = item.group !== next.group;
      item.group = next.group;
      if (changedGroup) clearShot();
      item.localPower = next.power;
    }
    if (item.powers && next.groups) {
      item.powers = Object.fromEntries(Object.entries(next.groups)
        .filter(([, row]) => row.mode !== "OFF").map(([g, row]) => [g, row.power]));
    }
    card.signature = signature(item);
    if (item === current()) renderLevels();
    const form = item.group ? $("heads").querySelector('[data-unit="' + card.id + '"]') : item === current() && $("senderSettings");
    if (form) for (const selector of form.querySelectorAll("[data-field]")) {
      if (selector !== document.activeElement && selector.dataset.field !== "model") setRadioField(selector, item);
    }
  }
  if (combinedHeads.has(next.device_id) || node.screen || !prior || prior.generation !== node.generation || next.reason) refreshCard(card);
  else updateReadouts(card);
}

function prepareCard(card, mode = "auto", draft) {
  const rebuilding = mode === "rebuild";
  const force = mode !== "auto";
  const download = mode === "download";
  const item = card.item;
  if (card.data?.powered === false) return;
  const stamp = signature(item);
  if (!force && stamp === card.signature) return card.wait;
  if (!studio || identifying.has(item)) return;
  const previous = card.wait;
  const previousData = card.data;
  const reload = previousData && (mode === "retry" || download);
  const source = JSON.stringify([item.model, item.firmware === "original", profiles.get(item)?.imageToken]);
  const keep = !force && previousData && !card.busy && card.source === source;
  const version = ++card.version;
  card.turns = null;
  card.edit = null;
  clearTimeout(card.unlock);
  card.unlock = null;
  card.dragging = false;
  card.signature = stamp;
  card.error = "";
  card.downloading = download;
  if (!keep && !reload && !rebuilding) {
    card.data = null;
    card.log = [];
    card.packets = [];
  }
  card.busy = true;
  refreshCard(card);
  if (force) ready();
  // A simulated device remembers local UI choices across separately built
  // modes. Only the actual chosen build options go to the simulator.
  const {pairKey, arSecret, options} = (rebuilding ? draft : credentials.get(item)) ?? {};
  const config = {...item, pairKey, arSecret, options, imageToken: profiles.get(item)?.imageToken};
  // Consent is for this request only. It must not survive a device change or a reset.
  if (download) config.download = true;
  const opening = studio;
  card.wait = (async () => {
    try {
      // Serialize replacements of one board even when a tab changes its
      // selection while a slow image is being verified.
      await previous;
      const session = await opening;
      if (studio !== opening || version !== card.version) return;
      const params = keep && {channel:config.channel, rf_id:config.radioId, key_enabled:config.firmware === "paired",
        anti_replay:config.ar, ...(config.group ? {group:config.group, power:config.localPower || "1/16"} : {})};
      const answer = await request(endpoint, {node:card.id, session, ...(keep ?
        {op:"configure", generation:previousData.generation, params, known:previousData.pixelHash} :
        reload ? {op:"reload",generation:previousData.generation,config} : {op:"attach",config})});
      card.bound = answer.node.generation;
      if (studio !== opening || version !== card.version || !cards.has(item)) return;
      card.source = source;
      if (rebuilding) {
        // A rejected build must never replace a working profile or erase its history.
        if (draft) credentials.set(item, draft);
        else credentials.delete(item);
        card.log = [];
        card.packets = [];
        clearShot();
        text("shotResult",modelFor(item).name + " 已重新启动");
        if (inspected === card) {
          frameList(card);
          $("deviceMessage").classList.remove("failure");
          text("deviceMessage","已应用设置并重新启动这台模拟设备。");
        }
      }
      if (reload && answer.node.screen) text("shotResult",modelFor(item).name + " 已载入画面");
      updateNode(card, answer.node);
      if (item.group) {
        const field = $("heads").querySelector('[data-unit="' + card.id + '"] [data-field="localPower"]');
        if (field) {
          item.localPower = answer.node.power;
          card.signature = signature(item);
          setRadioField(field, item);
        }
      }
      if (item === current()) renderLevels();
      if (inspected === card) inspector(card);
    } catch (error) {
      if (version === card.version) {
        if (keep) {
          // The simulator validates edits before applying them. Put the
          // controls and card labels back in sync with the unchanged radio.
          updateNode(card, {node:card.id, generation:previousData.generation}, true);
          renderScene();
        } else if (!reload && !rebuilding) {
          card.signature = null;
          card.data = null;
        }
        report(card, rebuilding ? new Error("未能应用新配置。" + error.message) : error);
      }
    } finally {
      if (version === card.version) {
        card.busy = card.downloading = false;
        refreshCard(card);
        ready();
      }
    }
  })();
  return card.wait;
}

async function dispatch(card, op, fields = {}) {
  if (card.busy || !card.data || !studio || (card.data.powered === false && op !== "power")) return;
  const version = card.version;
  const scene = state.sceneRevision;
  const exposure = op === "action" && card.item === current() &&
    ["shutter_fire", "test_fire", "hss_fire", "preflash", "multi_fire"].includes(fields.action);
  if (exposure) clearShot();
  let release;
  const completed = new Promise(resolve => { release = resolve; });
  card.dispatchDone = completed;
  card.busy = true;
  card.error = "";
  ready();
  updateReadouts(card);
  try {
    const session = await studio;
    const reply = await request(endpoint, {session, node: card.id, generation: card.data.generation,
      known: card.data.pixelHash, op, ...fields});
    if (version !== card.version || !cards.has(card.item)) return;
    const radioEdit = ["set_pairing_mode","set_mode_link","toggle_key","long_press_wheel",
      "touch_key_mode","toggle_anti_replay","set_anti_replay"].includes(fields.action) ||
      reply.frames?.some(frame => frame.burst_tag?.startsWith("mode_link_"));
    recordFrames((reply.frames || []).filter(f => !f.burst_tag?.startsWith("mode_link_")));
    if (op === "power") {
      card.turns = null;
      card.dragging = false;
      card.bound = reply.node.generation;
    }
    updateNode(card, reply.node, op !== "frame");
    for (const other of cards.values()) {
      const update = reply.nodes?.[other.id];
      if (update && other.data?.generation === update.generation) updateNode(other, update, radioEdit);
    }
    if (inspected === card && op !== "frame") {
      $("deviceMessage").classList.remove("failure");
      text("deviceMessage", radioEdit ? "" : reply.result?.sampleExecution ?
        (reply.result.note || ((reply.result.sampleExecution === "firmware" ? "固件采样" : "协议采样") +
        (reply.result.monitor_display ? " · 比较值 " + reply.result.monitor_display : " · " + reply.result.bars + " 格") +
        (reply.result.low_blink ? " · 低电告警" : ""))) :
        reply.result?.channels ? "推荐频道 " + reply.result.channels.join("、") :
        op === "replay" ? "重放拦截 " + reply.result.blocked_count + " 台，触发 " + reply.result.triggered_count + " 台" :
        op === "input" ? (card.data.reason ? "画面暂停，可展开诊断查看原因。" : "") :
        reply.result?.note || reply.result?.ignored || "已执行");
      if (op !== "replay") inspector(card);
    }
    if (scene === state.sceneRevision && card.item === current() && reply.result?.flashes &&
        (exposure || reply.frames?.length && Object.values(reply.result.flashes).some(n => n > 0))) {
      showShot(card, reply);
    }
    if (scene === state.sceneRevision && op === "action" && fields.action === "test_flash" && !modelFor(card.item).relay)
      showLocalTest(card, reply);
    return reply;
  } catch (err) {
    if (version === card.version) report(card, err);
  } finally {
    release();
    if (card.dispatchDone === completed) card.dispatchDone = null;
    if (version === card.version) {
      card.busy = false;
      updateReadouts(card);
      ready();
    }
  }
}

function recordFrames(frames) {
  if (!frames.length) return;
  for (const card of cards.values()) {
    const events = frames.filter(f => f.tx_node_id === card.id || f.deliveries.some(d => d.node_id === card.id));
    card.log = [...events.reverse(), ...card.log].slice(0, 100);
    if (inspected === card) frameList(card);
  }
}

function panelKey(card, key, extra = {}) {
  return dispatch(card, "input", {input: {key, ...extra}});
}

// The AD manuals distinguish a wheel below the screen from a selector
// next to it. Compact touch flashes share the pilot, not the AD keypad.
const verticalHeads = new Set(["ad100proii", "ad300proii"]);
const combinedHeads = new Set(["ad100proii", "ad200proii_mask", "ad300proii", "ad400proii", "ad600proii", "ad600bmii"]);

function powerProfile(id) {
  if (id === "ad100proii") return {shared:true, unlock:"向下转动拨轮解锁", direction:"left"};
  if (id === "ad300proii") return {shared:true, unlock:"转动拨轮解锁"};
  if (id === "it32" || id === "it32_wz")
    return {shared:true, unlock:"向上拨轮或上滑屏幕解锁", direction:"right", swipe:"up"};
  if (id === "it32r") return {shared:true, unlock:"转动拨轮或上滑屏幕解锁", swipe:"up"};
  if (/^it30pro[cnsofl]$/.test(id)) return {shared:true, unlock:"逆时针拨轮或右滑屏幕解锁", direction:"left", swipe:"right"};
  if (combinedHeads.has(id)) return {shared:true, unlock:"顺时针转动解锁", direction:"right"};
  return {};
}

function beginUnlock(card) {
  const generation = card.data.generation;
  clearTimeout(card.unlock);
  card.unlock = setTimeout(() => {
    card.unlock = null;
    if (cards.get(card.item) === card && card.data?.generation === generation) refreshCard(card);
  },6000);
  refreshCard(card);
}

function finishUnlock(card, lock) {
  if (!lock || card.unlock !== lock || cards.get(card.item) !== card || rig.pending || card.busy) return false;
  clearTimeout(lock);
  card.unlock = null;
  powerDevice(card,true);
  return true;
}

function unlockDial(card) {
  const {direction} = powerProfile(card.data.device_id);
  const lock = card.unlock;
  return Rotary.dial(["left","right"], "开机解锁", key =>
    (!direction || key === direction) && finishUnlock(card,lock));
}

function connectUnlockSwipe(screen, card, direction) {
  const lock = card.unlock;
  let start;
  screen.classList.add("unlock-touch");
  screen.onpointerdown = event => {
    if (!event.isPrimary || event.button !== 0) return;
    start = {id:event.pointerId, x:event.clientX, y:event.clientY};
    screen.setPointerCapture(event.pointerId);
  };
  screen.onpointercancel = screen.onlostpointercapture = () => { start = null; };
  screen.onpointerup = event => {
    if (event.pointerId !== start?.id) return;
    const up = start.y - event.clientY;
    const right = event.clientX - start.x;
    start = null;
    if (direction === "up" ? up >= 24 && up > Math.abs(right) : right >= 24 && right > Math.abs(up))
      finishUnlock(card,lock);
  };
}

// The firmware surfaces expose only a subset of the panel. Keep settings
// separate from the framebuffer and commit them through the live simulator.
function headFields(d, page) {
  if (page === "light") {
    const color = d.modelingCctRanges?.direct;
    return [
      ["modeling_lamp","造型灯",[false,true]],
      ...(d.actions.includes("led_control") ? [["led_dim","亮度 %",null,10,100]] : []),
      ...(color ? [["led_cct","色温 K",null,color.min,color.max,color.step]] : [])
    ];
  }
  if (page === "menu") return [
    ["channel","频道",null,1,32],["group","组别",Array.from("ABCDEF0123456789")],
    ["rf_id","无线 ID",null,0,99],["beeper","蜂鸣",[false,true]]
  ];
  return [["multi_times","次数"],["multi_hz","频率 Hz"]].map(([name,label]) => {
    const {min,max,step} = d.multiSettings[name];
    return [name,label,null,min,max,step];
  });
}

function headStatus(card) {
  const d = card.data, edit = card.edit;
  if (!edit) return d.mode === "MULTI" ? "Multi · " + d.power + " · " + d.multi_times + " 次 · " + d.multi_hz + " Hz" :
    d.mode + (d.mode === "M" ? " · " + d.power : "") + " · " + d.group + " 组";
  if (d.device_id === "ad100proii" && edit.page === "light")
    return d.modeling_lamp ? "亮度 " + d.led_dim + "% · SET 关闭" : "造型灯 · SET 开启";
  const [name,label] = headFields(d,edit.page)[edit.index];
  const v = edit.value ?? d[name];
  return (edit.value == null ? "选择" : "调整") + " · " + label + "  " +
    (typeof v === "boolean" ? (v ? "开" : "关") : v) + " · SET 确认";
}

async function headInput(card, key, count = 1) {
  if (rig.pending || card.busy || !card.data?.powered) return false;
  const d = card.data;
  const edit = card.edit;
  const set = params => dispatch(card,"configure",{params});
  if (key === "mode") {
    card.edit = null;
    const modes = d.device_id === "ad600bmii" ? ["M","MULTI"] : ["M","MULTI","TTL"];
    const mode = modes[(modes.indexOf(d.mode)+1)%modes.length];
    // Multi tops out at 1/4 (70 tenths above the 1/512 reference).
    return set({mode, ...(mode === "MULTI" && d.power_tenths > 70 ? {power:"1/4"} : {})});
  }
  if (key === "menu" || key === "light") {
    if (edit?.page === key) {
      if (key === "menu" && edit.value != null) delete edit.value;
      else card.edit = null;
    } else card.edit = {page:key,index:0};
  } else if (edit?.page === "light" && d.device_id === "ad100proii") {
    if (key === "press") return dispatch(card,"action",{action:"toggle_modeling"});
    if (!d.modeling_lamp) return false;
    return set({led_dim:Math.max(10, Math.min(100, d.led_dim + (key === "right" ? 10 : -10) * count))});
  } else if (edit) {
    const fields = headFields(d,edit.page);
    const [name,,choices,min,max,step = 1] = fields[edit.index];
    const delta = key === "right" ? count : -count;
    if (key === "press") {
      if (edit.value == null) edit.value = d[name];
      else {
        if (!await set({[name]:edit.value}) || card.edit !== edit) return false;
        if (edit.page === "multi") {
          card.edit = edit.index ? null : {page:"multi",index:1,value:card.data.multi_hz};
        } else delete edit.value;
      }
    } else if (edit.value == null) {
      edit.index = (edit.index + delta % fields.length + fields.length) % fields.length;
    } else {
      edit.value = choices ? choices[(choices.indexOf(edit.value)+delta%choices.length+choices.length)%choices.length] :
        Math.min(max,Math.max(min,edit.value+delta*step));
    }
  } else if (key === "press" && d.mode === "MULTI") {
    card.edit = {page:"multi",index:0,value:d.multi_times};
  } else if (d.screen && d.controls.includes(key) && d.mode === "M") {
    return panelKey(card,key,count > 1 ? {repeat:count} : {});
  } else if (d.mode === "M" || d.mode === "MULTI") {
    if (d.mode === "MULTI") return set({power:Math.min(70,d.power_tenths + (key === "right" ? count : -count))});
    const action = key === "right" ? "power_up" : "power_down";
    if (!d.actions.includes(action)) return false;
    return dispatch(card,"action",{action,params:{step:count}});
  } else return false;
  refreshCard(card);
  return true;
}

// Keep turns, taps and presses in order even while an emulated display is redrawing.
// An input queue belongs to exactly one firmware generation of exactly one device.
function deviceDial(card, keys = card.data.controls) {
  const combined = combinedHeads.has(card.data.device_id);
  const version = card.version;
  const generation = card.data.generation;
  const valid = () => cards.get(card.item) === card && card.version === version &&
    card.data?.generation === generation && (combined || card.data?.screen) && !$("practice").hidden;
  if (!card.turns) {
    card.turns = new Rotary.Sequence(valid, async (key,count) => {
      if (card.busy) await (card.dispatchDone || card.wait);
      if (combined) return valid() && Boolean(await headInput(card,key,count));
      return valid() && Boolean(await panelKey(card, key, count > 1 ? {repeat:count} : {}));
    }, () => {
      if (valid()) { updateReadouts(card); ready(); }
    }, 6);
  }
  const turns = card.turns;
  return Rotary.dial(keys, modelFor(card.item).name,
    key => !rig.pending && turns.enqueue(key), active => { card.dragging = active; });
}

function connectTouch(img, card) {
  const point = e => {
    const {left, top, width, height} = img.getBoundingClientRect();
    const axis = (value, start, size, n) => Math.max(0, Math.min(n - 1, Math.floor((value - start) * n / size)));
    return {x: axis(e.clientX, left, width, img.naturalWidth), y: axis(e.clientY, top, height, img.naturalHeight)};
  };
  img.classList.add("touch");
  img.onpointerdown = e => {
    if (!e.isPrimary || e.button !== 0 || card.busy || !img.naturalWidth) return;
    e.preventDefault();
    img.setPointerCapture(e.pointerId);
    card.pointer = {id: e.pointerId, time: performance.now(), ...point(e)};
  };
  img.onpointercancel = () => { card.pointer = null; };
  img.onpointerup = e => {
    const p = card.pointer;
    if (!p || p.id !== e.pointerId) return;
    card.pointer = null;
    const last = point(e);
    const move = Math.hypot(last.x - p.x, last.y - p.y);
    const key = move > 6 ? "swipe" : performance.now() - p.time > 580 ? "hold" : "tap";
    panelKey(card, key, {x: p.x, y: p.y, x2: last.x, y2: last.y});
  };
}

function display(card, large = false) {
  const root = element("div", undefined, "live-display");
  root.dataset.panel = card.id;
  if (large) root.dataset.large = "true";
  drawDisplay(root, card);
  return root;
}

function drawDisplay(root, card) {
  const d = card.data;
  const large = root.dataset.large === "true";
  const off = d?.powered === false;
  const model = modelFor(card.item);
  const combined = d && combinedHeads.has(d.device_id);
  const profile = powerProfile(d?.device_id);
  const editor = combined && !off && (card.edit || d.mode !== "M");
  const native = !editor && d?.screen && d.displayExecution === "firmware";
  const key = d && JSON.stringify([card.version,d.generation,d.width,d.height,d.controls,large && zoom,
    d.displayExecution,d.reason,card.downloading,!!card.unlock,combined && d.mode,combined && !!card.edit]);
  if (combined && !off) {
    const status = root.querySelector(".head-status");
    if (status) status.textContent = headStatus(card);
    root.querySelector('[data-key=light]')?.setAttribute("aria-pressed",String(d.modeling_lamp));
  }
  const mounted = root.querySelector(".glass img");
  // Replacing the dial on every frame breaks pointer capture, focus and two-finger scrolling.
  if ((mounted || combined && !off) && key && root.dataset.layout === key) {
    if (mounted && mounted.dataset.hash !== d.pixelHash) {
      mounted.src = "data:image/png;base64," + d.screen;
      mounted.dataset.hash = d.pixelHash;
    }
    return;
  }
  root.dataset.layout = key || "";
  const parts = [];
  root.classList.toggle("vertical-head", !off && verticalHeads.has(d?.device_id));
  if (editor) {
    const summary = element("div",undefined,"empty-display head-editor");
    summary.append(element("span","协议模拟"),element("output",headStatus(card),"head-status"));
    parts.push(summary);
  } else if (native) {
    const viewport = element("div", undefined, "glass");
    const img = element("img");
    img.src = "data:image/png;base64," + d.screen;
    img.alt = modelFor(card.item).name + " · " + d.source;
    img.draggable = false;
    img.dataset.hash = d.pixelHash;
    img.style.setProperty("--lcd-ratio", String(d.width / d.height));
    img.width = d.width;
    img.height = d.height;
    if (d.controls.includes("tap")) connectTouch(img, card);
    if (d.format !== "RGB565") img.classList.add("bitmap");
    if (large && zoom) {
      img.style.width = (d.width * zoom) + "px";
      img.style.height = (d.height * zoom) + "px";
    }
    else viewport.classList.add("fit");
    if (!large && !d.controls.includes("tap")) {
      img.classList.add("zoomable");
      img.onclick = () => inspect(card);
    }
    viewport.append(img);
    parts.push(viewport);
  } else if (off) {
    const dark = element("div", undefined, "empty-display power-state");
    const oldHeight = root.querySelector(".glass")?.offsetHeight;
    if (oldHeight) root.style.setProperty("--off-height", oldHeight + "px");
    dark.append(Luma.icon("power"), element("strong",card.unlock ? "等待解锁" : "已关机"),
      element("span",card.unlock ? profile.unlock : "长按电源键开机"));
    if (card.unlock && profile.swipe) connectUnlockSwipe(dark,card,profile.swipe);
    parts.push(dark);
  } else if (d?.display_limit) {
    const placeholder = element("div",undefined,"empty-display limited-display");
    placeholder.append(element("strong",d.display_limit),
      element("span", (d.digest ? "固件已校验" : "无线模拟") + " · 仍可分组与试闪"),
      element("span", "接收 " + d.rx_count + " 次 · 闪光 " + d.flash_count + " 次"));
    parts.push(placeholder);
  } else {
    const msg = card.downloading ? "正在联网获取并校验固件…" :
      d?.reason ? "暂无设备画面，可直接练习分组与试闪。" : card.error || "正在准备设备画面…";
    const placeholder = element("div", msg, "empty-display");
    if (!card.downloading && !profiles.has(card.item) && d?.execution === "model") {
      const load = control("联网加载画面", () => {
        if (!card.busy && !rig.pending && !identifying.has(card.item)) prepareCard(card,"download");
      }, "load-screen");
      load.title = "仅为 " + model.name + " 获取并校验固件，成功后重启这台模拟设备";
      load.setAttribute("aria-label",model.name + " · 联网加载画面");
      placeholder.append(load);
    }
    parts.push(placeholder);
  }
  const physical = element("div", undefined, "physical");
  let keys = native ? d.controls : [];
  if (combined && !off) {
    if (card.edit || d.mode === "MULTI") keys = ["left","press","right"];
    else if (d.mode === "M" && !native) keys = ["left","right"];
  }
  if (card.unlock) physical.append(unlockDial(card));
  if (combined && !off) {
    const top = element("div",undefined,"head-keys");
    for (const name of (verticalHeads.has(d.device_id) ? ["mode","menu"] : ["menu","mode"])) top.append(Rotary.face(name,model.name,() => headInput(card,name)));
    physical.append(top);
  }
  const hasDial = Rotary.supported(keys);
  if (hasDial) {
    const dial = deviceDial(card,keys);
    if (combined && keys.includes("press")) {
      const center = dial.querySelector(".dial-center");
      dial.title = dial.title.replaceAll("OK", "SET");
      center.textContent = "SET";
      center.setAttribute("aria-label",model.name + " 确认 · SET");
    }
    physical.append(dial);
  }
  const switches = element("div", undefined, "device-keys");
  for (const key of keys) {
    if (["tap","hold","swipe"].includes(key) || hasDial && ["left","right","press","long_press"].includes(key)) continue;
    switches.append(Rotary.face(key, model.name, () => panelKey(card, key)));
  }
  if (switches.childElementCount) physical.append(switches);

  const tools = element("div", undefined, "panel-tools");
  if (!editor && !d?.screen && !off && !d?.display_limit && (card.error || d?.reason)) {
    tools.append(control(d?.execution === "firmware" ? "重试画面" : "本机重试", () => prepareCard(card,"retry")));
  }
  if (!large && d && !off) {
    const inspectButton = control(native ? "放大" : "详情", () => inspect(card), "inspect");
    inspectButton.title = native ? "放大画面" : "设备详情";
    inspectButton.setAttribute("aria-label", model.name + " · " + inspectButton.title);
    if (native) inspectButton.prepend(Luma.icon("expand"));
    tools.append(inspectButton);
  }
  const face = element("div", undefined, "face-controls");
  if (d) {
    const remote = !card.item.group;
    const canTest = !off && !model.relay && d.actions.includes(remote ? "test_fire" : "test_flash");
    if (!profile.shared && canTest) {
      face.append(Rotary.face(remote ? "test" : "test_flash",model.name,() => testDevice(card)));
    }
    if (combined && !off && d.actions.includes("toggle_modeling")) {
      const light = Rotary.face("light",model.name);
      light.replaceChildren(Luma.icon("bulb"));
      light.classList.add("power-button");
      light.title = model.name + " · 单击设置造型灯，长按开关造型灯";
      light.setAttribute("aria-label",light.title);
      light.setAttribute("aria-pressed",String(d.modeling_lamp));
      light.dataset.hint = "长按切换造型灯";
      face.append(Rotary.holdButton(light,() => headInput(card,"light"),() => {
        card.edit = null;
        dispatch(card,"action",{action:"toggle_modeling"});
      }));
    }
    face.append(Rotary.power(!off,model.name,on => on && profile.unlock ? beginUnlock(card) : powerDevice(card,on),
      profile.shared && canTest ? () => testDevice(card) : null));
  }
  if (combined && !off) {
    physical.append(face);
    if (!editor) tools.append(element("output",headStatus(card),"head-status"));
  } else tools.append(face);
  if (physical.childElementCount) parts.push(physical);
  if (tools.childElementCount) parts.push(tools);
  if (native && d.displayNote) parts.push(element("p",d.displayNote,"screen-note"));
  const error = element("p", card.error, "panel-error");
  error.hidden = !card.error || !d;
  parts.push(error);
  root.replaceChildren(...parts);
  root.dataset.execution = d?.execution || "pending";
  root.dataset.source = editor ? "model" : d?.displayExecution || "pending";
}

function roots(card) {
  return document.querySelectorAll('[data-panel="' + card.id + '"]');
}

function updateReadouts(card) {
  for (const root of roots(card)) {
    root.setAttribute("aria-busy", String(!!card.busy));
    const failure = root.querySelector(".panel-error");
    failure.textContent = card.error || "";
    failure.hidden = !card.error || !card.data;
    if (card.data?.display_limit) {
      const help = root.closest(".head-unit")?.querySelector(".file-help");
      if (help) help.textContent = limitedFileHint;
    }
    root.querySelectorAll("button:not(.dial-center)").forEach(b => { b.disabled = !!card.busy || !!card.turns?.pending; });
  }
  if (inspected !== card || !card.data) return;
  const d = card.data;
  $("deviceView").querySelector("[data-scale]").parentElement.hidden = !$("zoomDisplay").querySelector(".glass img");
  text("pixelInfo", d.powered === false ? "已关机" : d.screen ? ["模拟层级 " + d.tier, d.source, d.width + "×" + d.height, d.scope, d.address || "", "第 " + d.revision + " 帧",
    "显存 SHA-256 " + d.pixelHash, "固件 SHA-256 " + d.digest].filter(Boolean).join("\n") :
    [d.reason, d.digest && "固件 SHA-256 " + d.digest].filter(Boolean).join("\n"));
  const mode = d.anti_replay_active ? "KEY ON · AR" : d.key_enabled ? "KEY ON" : "KEY OFF";
  const stats = [mode, "CH " + d.channel, "ID " + (d.rf_id || "关"), d.sync_hex,
    "ATK " + d.atk_count, "计数 " + d.ar_ctr, "发射 " + d.tx_count, "接收 " + d.rx_count];
  $("radioInfo").replaceChildren(...stats.map(s => element("span", s)));
  $("radioInfo").classList.toggle("alarm", !!d.atk_alarm);
}

function refreshCard(card) {
  for (const root of roots(card)) drawDisplay(root, card);
  updateReadouts(card);
}

function mismatchedRadios() {
  const sender = current();
  if (cards.get(sender)?.data?.powered === false) return [];
  return rig.lamps.filter(item => cards.get(item)?.data?.powered !== false &&
    (item.channel !== sender.channel || item.radioId !== sender.radioId));
}

function ready() {
  const active = [current(), ...rig.lamps];
  const count = mismatchedRadios().length;
  $("alignment").hidden = !count;
  text("differentRadios", count + " 台接收设备的频道或 ID 与当前主控不同。");
  const loading = active.some(item => cards.get(item)?.busy || cards.get(item)?.turns?.pending);
  const master = cards.get(current())?.data;
  document.querySelectorAll("#levels select").forEach(el => { el.disabled = loading || !master || master.powered === false; });
  for (const item of active) {
    const card = cards.get(item);
    if (!card) continue;
    const off = card.data?.powered === false;
    const container = item.group ? $("heads").querySelector('[data-unit="' + card.id + '"]') : $("senderSettings");
    for (const field of container?.querySelectorAll("[data-field], .file-profile button, .align") || []) {
      if (!identifying.has(item)) field.disabled = off ||
        (field.dataset.field === "localPower" && (!card.data || card.busy));
    }
    for (const button of document.querySelectorAll('[data-panel="' + card.id + '"] :is(.face-controls button,.head-keys button,.load-screen)'))
      button.disabled = rig.pending || !!card.busy || !!card.turns?.pending || identifying.has(item);
  }
  $("alignAll").disabled = loading || rig.pending || checkingFiles();
  $("fire").disabled = rig.pending || loading || checkingFiles() || master?.powered === false || !Object.keys(current().powers).length ||
    active.some(item => !cards.get(item)?.data || cards.get(item).busy);
}

function removeCard(item) {
  const card = cards.get(item);
  if (!card) return;
  ++card.version;
  cards.delete(item);
  if (studio) Promise.all([studio, card.wait]).then(([session]) => card.bound &&
    request(endpoint, {op:"remove", session, node:card.id, generation:card.bound})).catch(() => {});
}

function senderCard(item, i) {
  const root = element("article", undefined, "sender-unit");
  const card = cardFor(item);
  root.dataset.unit = card.id;
  const title = control("", event => {
    const keepFocus = event.detail === 0 && document.activeElement === title;
    rig.active = i;
    expandedGroups = false;
    renderScene();
    if (keepFocus && current() === item) {
      const next = $("positions").querySelector('[data-unit="' + card.id + '"] .select-sender');
      if (!next) return;
      next.focus({preventScroll: true});
      const rect = next.getBoundingClientRect();
      const toolbarBottom = $("practice").querySelector(".page-title").getBoundingClientRect().bottom;
      // The active master moves to the first row and can be under the sticky toolbar.
      if (rect.top < Math.max(0, toolbarBottom) + 4 || rect.bottom > innerHeight - 4)
        next.scrollIntoView({block: "center", behavior: "instant"});
    }
  }, "caption select-sender");
  title.setAttribute("aria-pressed", String(i === rig.active));
  title.append(element("b", (i + 1) + " · " + modelFor(item).name),
    element("span",card.data?.powered === false ? "已关机" : i === rig.active ? "当前主控" : "待机","tx-state"));
  root.append(title, display(card));
  return root;
}

function lampCard(item, i, open) {
  const row = modelFor(item), card = cardFor(item);
  const shell = element("article", undefined, "head-unit");
  shell.dataset.unit = card.id;
  const line = element("div", undefined, "caption lamp-title");
  const title = element("b", (i + 1) + " · " + row.name);
  if (row.board) title.title = row.board;
  line.append(title,
    element("strong", item.group + (card.data?.powered === false ? " 组 · 已关机" : " 组 · 待试闪")));
  const panel = element("details", undefined, "device-config");
  panel.open = open;
  panel.append(element("summary", "型号与无线设置"), settings(item, rig.lamps.length > 1 ? () => {
    removeCard(item);
    rig.lamps.splice(i, 1);
    renderScene();
  } : null));
  const {channel, radioId} = current();
  if (item.channel !== channel || item.radioId !== radioId) {
    panel.append(control("跟随当前机位的频道和 ID", () => {
      Object.assign(item, {channel, radioId});
      renderScene();
    }, "align"));
  }
  shell.append(line, display(card), panel);
  return shell;
}

function renderLevels() {
  const sender = current(), card = cardFor(sender), n = card.data;
  const all = modelFor(sender).panelGroups;
  const groups = expandedGroups ? all : Array.from(all).filter((g, i) => i < 5 || sender.powers[g]);
  $("moreGroups").hidden = all.length <= 5;
  text("moreGroups", expandedGroups ? "收起分组" : "展开全部 " + all.length + " 组");
  text("powerRange", n ? n.min_power + " – " + n.max_power : "");
  $("levels").replaceChildren(...Array.from(groups, g => {
    const row = n?.groups?.[g];
    const label = element("label", g);
    const level = element("select");
    level.dataset.level = g;
    level.add(new Option("关闭", ""));
    const options = [8192,4096,2048,1024,512,256,128,64,32,16,8,4,2,1];
    const lowest = Number(n?.min_power?.split("/")[1]) || 128;
    for (const p of options) if (p <= lowest) {
      const choice = new Option("1/" + p, "1/" + p);
      if (p > 512) choice.title = "微功率";
      level.add(choice);
    }
    if (n && n.max_power !== "1/1") {
      const highest = new Option(n.max_power, n.max_power);
      highest.title = "实验功率";
      level.add(highest);
    }
    const selected = row ? row.mode === "OFF" ? "" : row.mode === "M" ? row.power : row.mode : sender.powers[g] || "";
    if (selected && !Array.from(level.options).some(o => o.value === selected)) level.add(new Option(selected, selected));
    level.value = selected;
    level.dataset.long = String(selected.length > 4);
    level.disabled = !n;
    level.onchange = async () => {
      const group = level.value ? {mode: "M", power: level.value} : {mode: "OFF"};
      if (["TTL", "MULTI"].includes(level.value)) return;
      const config = {groups_state:{[g]: group}};
      const result = await dispatch(card, "configure", {params: config});
      if (!result) renderLevels();
    };
    label.append(level);
    return label;
  }));
  const outside = [...new Set(rig.lamps.map(l => l.group).filter(g => !all.includes(g)))];
  $("outside").hidden = !outside.length;
  text("outside", "当前主控没有 " + outside.join("、") + " 组。");
}

function renderScene(expand = -1) {
  if (!studio) return;
  ++state.sceneRevision;
  const expanded = new Set(Array.from($("heads").children).filter(el => el.querySelector("details")?.open)
    .map(el => el.dataset.unit));
  $("positions").replaceChildren(...rig.senders.map(senderCard));
  const sender = current();
  $("senderSettings").replaceChildren(settings(sender, rig.senders.length > 1 ? () => {
    removeCard(sender);
    rig.senders.splice(rig.active, 1);
    rig.active = Math.max(0, rig.active - 1);
    renderScene();
  } : null));
  $("heads").replaceChildren(...rig.lamps.map((item, i) => lampCard(item, i,
    i === expand || expanded.has(cardFor(item).id))));
  $("addLamp").disabled = rig.lamps.length >= 32;
  $("addSender").disabled = rig.senders.length >= 8;
  text("shotResult", rig.lamps.length + " 台接收设备 · CH " + sender.channel + " · ID " + (sender.radioId || "关"));
  for (const item of allCards()) prepareCard(cardFor(item));
  renderLevels();
  ready();
}

async function powerDevice(card,on) {
  if (card.busy || card.turns?.pending || rig.pending || !card.data || card.data.powered === on) return;
  const revision = state.sceneRevision;
  rig.pending = true;
  ready();
  const name = modelFor(card.item).name;
  text("shotResult", name + (on ? " 正在开机…" : " 正在关机…"));
  try {
    const reply = await dispatch(card,"power",{on});
    if (!reply || revision !== state.sceneRevision) {
      if (revision === state.sceneRevision) text("shotResult",card.error || "未能更改电源状态，请重试。");
      return;
    }
    clearShot();
    const message = name + (on ? " 已开机" : " 已关机");
    text("shotResult", message);
    if (inspected === card) text("deviceMessage",message);
    if (card.item === current()) {
      $("positions").children[rig.active].querySelector(".tx-state").textContent = on ? "当前主控" : "已关机";
    }
  } finally {
    rig.pending = false;
    ready();
  }
}

async function testDevice(card) {
  if (rig.pending || card.busy || card.turns?.pending || card.data?.powered === false) return;
  const local = !!card.item.group;
  if (local ? modelFor(card.item).relay : card.item !== current()) return;
  if (!local && $("fire").disabled) return;
  rig.pending = true;
  ready();
  if (local) clearShot();
  const revision = state.sceneRevision;
  try {
    const reply = await dispatch(card,"action",{action:local ? "test_flash" : "test_fire"});
    if (!reply && revision === state.sceneRevision) text("shotResult",card.error || "试闪未完成，请检查设备状态。");
  } finally {
    rig.pending = false;
    ready();
  }
}

function showLocalTest(card,reply) {
  const unit = $("heads").querySelector('[data-unit="' + card.id + '"]');
  if (!unit || card.data.powered === false) return;
  const hit = reply.result?.flashes?.[card.id] > 0;
  const message = hit ? "本机闪光 " + card.data.power : "本机未闪光";
  unit.className = "head-unit " + (hit ? "lit" : "miss");
  unit.querySelector("strong").textContent = card.item.group + " 组 · " + message;
  if (hit) {
    unit.dataset.flash = "local-" + card.data.flash_count;
    Luma.pulse(unit);
    if (inspected === card) Luma.pulse($("zoomDisplay").querySelector(".live-display"));
  }
  text("shotResult", unit.querySelector("b").textContent + " · " + message);
  if (inspected === card) text("deviceMessage", message);
}

function clearShot() {
  for (const [i, unit] of Array.from($("heads").children).entries()) {
    unit.querySelector(".light-pulse")?.remove();
    unit.classList.remove("lit", "received", "miss");
    delete unit.dataset.flash;
    const item = rig.lamps[i];
    unit.querySelector("strong").textContent = item.group +
      (cards.get(item)?.data?.powered === false ? " 组 · 已关机" : " 组 · 待试闪");
  }
  text("shotResult", "正在等待设备响应…");
}

function showShot(tx, reply) {
  let fired = 0, relays = 0;
  const hits = [];
  const attempt = ++state.attempts;
  rig.lamps.forEach((item, i) => {
    const unit = $("heads").children[i], card = cardFor(item);
    const n = card.data;
    if (!n || n.powered === false || reply.nodes?.[card.id]?.generation !== n.generation) return;
    // A matched radio frame may be a power update, a disabled group or a relay.
    // Only the simulator's flash delta for this exact receiver counts as light.
    const hit = reply.result.flashes[card.id] > 0;
    const relay = modelFor(item).relay;
    const accepted = reply.frames.some(frame =>
      frame.deliveries.some(r => r.node_id === card.id && r.status === "accepted"));
    if (hit && relay) relays++;
    else if (hit) { fired++; hits.push(i+1); }
    unit.className = "head-unit " + (hit ? (relay ? "received" : "lit") : "miss");
    if (hit && !relay) {
      unit.dataset.flash = String(attempt);
      Luma.pulse(unit);
    }
    unit.querySelector("strong").textContent = item.group + " 组 · " +
      (hit ? (relay ? "已收信" : "闪光 " + n.power) :
        n.channel !== tx.data.channel ? "频道不同" : n.rf_id !== tx.data.rf_id ? "ID 不同" :
        n.atk_alarm ? "ATK 告警" : n.muted ? "已静默" : n.protected ? "过热保护" : !n.head_ready ? "回电中" :
        n.mode === "OFF" && accepted ? "已关组" : "未响应");
  });
  const missed = rig.lamps.length - fired - relays;
  const result = ["第 " + attempt + " 次", fired + " 盏闪光", relays && relays + " 台收信",
    missed && missed + " 台未响应"].filter(Boolean).join(" · ");
  text("shotResult", result);
  if (hits.length && hits.length < rig.lamps.length) {
    $("shotResult").append(element("span", "亮灯编号 " + hits.slice(0,4).join("、") +
      (hits.length > 4 ? " 等" : ""), "hit-list"));
  }
  if (inspected === tx) text("deviceMessage", result);
  $("positions").children[rig.active].querySelector(".tx-state").textContent = "已发出 · " + attempt;
}

async function shoot() {
  const revision = state.sceneRevision;
  const tx = cardFor(current());
  rig.pending = true;
  ready();
  try {
    const reply = await dispatch(tx, "action", {action: "shutter_fire"});
    if (!reply && revision === state.sceneRevision)
      text("shotResult", tx.error || "试闪未完成，请检查设备状态。");
  } finally {
    rig.pending = false;
    ready();
  }
}

function setupStudio() {
  $("resetScene").onclick = resetScene;
  $("showLamps").onclick = () => {
    const bar = $("practice").querySelector(".page-title").getBoundingClientRect();
    const scene = $("scene");
    window.scrollBy(0, scene.getBoundingClientRect().top - bar.height - 6);
    scene.focus({preventScroll:true});
  };
  $("alignAll").onclick = () => {
    const {channel, radioId} = current();
    for (const item of mismatchedRadios()) Object.assign(item, {channel, radioId});
    renderScene();
  };
  $("fire").onclick = shoot;
  $("moreGroups").onclick = () => { expandedGroups = !expandedGroups; renderLevels(); };
  $("addSender").onclick = () => {
    rig.active = rig.senders.push(position("x2ts")) - 1;
    $("senderConfig").open = true;
    renderScene();
    $("senderSettings").querySelector("select").focus();
  };
  $("addLamp").onclick = () => {
    const {channel, radioId, firmware, powers, ar} = current();
    // Reuse a model from the starter rig so adding a lamp also works with
    // just the two cached receiver images, including when fully offline.
    rig.lamps.push({model: "ad100", channel, radioId, firmware, ar, group: Object.keys(powers)[0] || "A"});
    renderScene(rig.lamps.length - 1);
    $("heads").lastElementChild.querySelector("select").focus();
  };
  $("closeDevice").onclick = () => $("deviceView").close();
  $("deviceView").onclose = () => {
    // A previously queued close event must not clear a newly opened inspector.
    if ($("deviceView").open) return;
    inspected = null;
    $("zoomDisplay").replaceChildren();
  };
  for (const btn of document.querySelectorAll("[data-scale]")) {
    btn.onclick = () => {
      zoom = Number(btn.dataset.scale);
      for (const other of document.querySelectorAll("[data-scale]"))
        other.setAttribute("aria-pressed", String(btn === other));
      if (inspected) refreshCard(inspected);
    };
  }
  setInterval(() => {
    if (document.hidden || $("practice").hidden || rig.pending) return;
    for (const card of cards.values()) if (card.data?.screen && !card.pointer && !card.busy && !card.edit && !card.error &&
        (!combinedHeads.has(card.data.device_id) || card.data.mode === "M") &&
        !card.dragging && !card.turns?.pending &&
        (!inspected || inspected === card)) refreshScreen(card);
  }, 1500);
  window.addEventListener("pagehide", event => {
    if (!event.persisted && studio) studio.then(session => fetch(endpoint, {
      method: "POST", headers: {"Content-Type":"application/json"}, keepalive: true,
      body: JSON.stringify({op:"end", session})
    })).catch(() => {});
  });
}
document.addEventListener("DOMContentLoaded", setupStudio);

// An idle frame must never disable a key or replace a newer action response.
async function refreshScreen(card) {
  const data = card.data;
  if (card.refreshing || !studio || !Array.from(roots(card)).some(root => {
    const rect = root.getBoundingClientRect();
    return rect.height && rect.bottom > 0 && rect.top < innerHeight;
  })) return;
  const currentFrame = () => cards.get(card.item) === card && card.data === data && !card.busy &&
    !rig.pending && !card.dragging && !card.pointer && !card.edit && !card.turns?.pending;
  card.refreshing = true;
  try {
    const reply = await request(endpoint,{session:await studio,node:card.id,generation:data.generation,
      known:data.pixelHash,op:"frame"});
    if (currentFrame()) updateNode(card,reply.node);
  } catch (error) {
    if (currentFrame()) report(card,error);
  } finally {
    card.refreshing = false;
  }
}

function inspect(card) {
  inspected = card;
  zoom = 0;
  text("deviceTitle", [modelFor(card.item).name, modelFor(card.item).board].filter(Boolean).join(" · "));
  text("deviceMessage", "");
  $("deviceMessage").classList.remove("failure");
  $("zoomDisplay").replaceChildren(display(card, true));
  $("capControls").replaceChildren();
  for (const button of document.querySelectorAll("[data-scale]"))
    button.setAttribute("aria-pressed", String(button.dataset.scale === "0"));
  inspector(card);
  updateReadouts(card);
  frameList(card);
  $("deviceView").querySelector(".diagnostics").open = false;
  $("deviceView").showModal();
}

function frameList(card) {
  const list = $("frameList");
  if (!card.log.length && !card.packets.length) {
    list.replaceChildren(element("p", "等待同步帧"));
    return;
  }
  const rows = card.log.map(frame => {
    const row = element("div", undefined, "event");
    const title = element("div", undefined, "caption");
    const tx = frame.tx_node_id === card.id;
    const received = frame.deliveries.find(d => d.node_id === card.id);
    const info = ["#" + frame.seq, tx ? "发射" : "接收", frame.sync_hex, frame.pktlen + " B",
      frame.anti_replay ? "AR " + frame.ar_ctr : "", frame.is_replay_attack ? "重放" : ""];
    title.append(element("b", info.filter(Boolean).join(" · ")));
    if (!frame.is_replay_attack) title.append(control("重放", () => dispatch(card, "replay", {params:{seq:frame.seq}})));
    row.append(title, element("code", frame.payload_hex), element("p", Luma.radioFrameText(frame.summary)));
    if (received) row.append(element("p", Luma.radioFrameText(received.reason || received.effect)));
    if (tx) {
      const hits = frame.deliveries.filter(d => d.status === "accepted");
      row.append(element("p", hits.length + " 台接收 · " + frame.burst_tag));
    }
    return row;
  });
  const captured = card.packets.map(bytes => element("code", "设备 FIFO · " + bytes));
  list.replaceChildren(...rows, ...captured);
}

function section(title, open = false) {
  const details = element("details", undefined, "section");
  details.open = open;
  details.append(element("summary", title));
  return details;
}

function field(box, label, options, value, event) {
  const wrap = element("label", label);
  const sel = element("select");
  for (const opt of options) {
    const [v, caption] = Array.isArray(opt) ? opt : [opt, opt];
    sel.add(new Option(caption, v));
  }
  sel.value = String(value);
  if (event) sel.onchange = () => event(sel.value);
  wrap.append(sel);
  box.append(wrap);
  return sel;
}

function inputField(box, label, type, value, attrs = {}) {
  const wrap = element("label", label);
  const el = element("input");
  Object.assign(el, {type, value, autocomplete: "off"}, attrs);
  wrap.append(el);
  box.append(wrap);
  return el;
}

function fieldGroup(parent) {
  const box = element("div", undefined, "fields");
  parent.append(box);
  return box;
}

function shortcuts(parent, entries) {
  const row = element("div", undefined, "action-row");
  for (const option of entries) if (option) row.append(control(...option));
  if (row.childElementCount) parent.append(row);
}

function inspector(card) {
  const d = card.data;
  if (!d) return;
  if (d.powered === false) {
    $("capControls").replaceChildren();
    return;
  }
  const caps = d.capabilities, tx = !card.item.group;
  const can = name => d.actions.includes(name);
  const action = (name, params = {}) => ["test_flash","test_fire"].includes(name) ?
    testDevice(card) : dispatch(card, "action", {action:name, params});
  const command = (name, label, params = {}) => can(name) && [label, () => action(name, params)];
  const set = params => dispatch(card, "configure", {params});
  const open = new Set(Array.from($("capControls").querySelectorAll("details[open] summary")).map(e => e.textContent));
  const rows = [];
  const radio = section("无线与配对", true);
  const fields = fieldGroup(radio);
  if (can("set_mode_link")) {
    field(fields, "模式联动", [["0","关"],["1","开"]], +d.mode_link,
      v => action("set_mode_link", {enabled:v === "1"}));
  }
  if (can("set_pairing_mode")) {
    const selected = d.anti_replay_active ? "AR" : d.key_enabled ? "KEY" : "OFF";
    const choices = d.radioPolicy.ar_selectable ? ["OFF","KEY","AR"] : ["OFF","KEY"];
    const buttons = element("div", undefined, "action-row");
    for (const mode of choices) {
      const option = control(mode, () => action("set_pairing_mode", {mode}));
      option.setAttribute("aria-pressed",String(selected === mode));
      buttons.append(option);
    }
    radio.append(buttons);
  }
  const range = (len, first=0) => Array.from({length:len}, (_, i) => first + i);
  field(fields, "频道", range(32,1), d.channel, v => set({channel:Number(v)}));
  field(fields, "无线 ID", [[0,"关"], ...range(99,1)], d.rf_id, v => set({rf_id:Number(v)}));
  if (can("set_tx_id")) field(fields, "机位编号", range(4), d.tx_id, v => action("set_tx_id", {tx_id:Number(v)}));
  if (!tx) field(fields, "接收组", "ABCDEF0123456789", d.group, group => set({group}));
  if (d.mount) field(fields, "模拟 X5 卡口", "CNSFOL", d.mount, mount => set({mount}));
  if (d.radioPolicy.ar_limit) radio.append(element("p", d.radioPolicy.ar_limit));
  shortcuts(radio, [command("long_press_wheel", "长按切换 KEY"), command("clear_atk_alarm", "清除 ATK"),
    command("advance_ar_counter", "推进计数器", {steps:1}), command("reboot_node", "重启")]);
  rows.push(radio);

  const shooting = section(tx ? "分组与拍摄" : "灯头状态", true);
  const exposure = fieldGroup(shooting);
  const groups = Array.from("ABCDEF0123456789").filter(g => d.groups?.[g]);
  if (tx && groups.length) {
    const g = groups.includes(card.group) ? card.group : groups[0];
    const row = d.groups[g];
    field(exposure, "分组", groups, g, value => { card.group = value; inspector(card); });
    const modes = ["M","OFF"];
    if (d.ttl_limits?.selectable?.includes(g)) modes.push("TTL");
    if (can("multi_fire")) modes.push("MULTI");
    if (can("set_group_mode")) field(exposure,"模式",modes,row.mode,mode => action("set_group_mode", {group:g,mode}));
    if (row.mode === "TTL" && can("set_group_ev")) {
      const ev = inputField(exposure,"TTL 补偿","number",row.ttl_comp,{min:-3,max:3,step:0.1});
      ev.onchange = () => action("set_group_ev",{group:g,value:Number(ev.value)});
    }
    const zoomControl = d.zoomControls;
    if (zoomControl?.groups.includes(g)) {
      const single = zoomControl.mode === "single";
      const auto = !single && zoomControl.lens ? "自动 · 跟随 " + zoomControl.lens + " mm" : "自动";
      const stops = zoomControl.stops.map(mm => [mm, mm ? mm + " mm" : auto]);
      if (single) stops.unshift(["","选择档位"]);
      const zoom = field(exposure, "变焦 · mm", stops, single ? "" : zoomControl.values[g],
        mm => action("set_zoom", {group:g,zoom_mm:Number(mm)}));
      if (single) {
        zoom.options[0].disabled = true;
        zoom.parentElement.append(element("small", "单次发送，当前焦距以灯端为准。"));
      } else if (zoomControl.mode === "temporary") {
        zoom.parentElement.append(element("small", "临时设定，用于后续拍摄。"));
      }
    }
    if (row.mode === "M" && can("set_group_power")) shortcuts(shooting, [
      [g + " 组 −0.1", () => action("set_group_power",{group:g,delta:-1})],
      [g + " 组 +0.1", () => action("set_group_power",{group:g,delta:1})]]);
    if (d.shoot_modes.length > 1)
      field(exposure,"拍摄",d.shoot_modes.map(k => [k,({ONE:"单拍",ALL:"群拍",APP:"应用联控"})[k] || k]),d.shoot_mode,
        shoot_mode => set({shoot_mode}));
    if (can("set_sync_mode")) field(exposure,"同步",[["FRONT","前帘"],["REAR","后帘"],["HSS","高速同步"]],d.sync_mode,
      sync_mode => action("set_sync_mode",{sync_mode}));
    if (d.firmware_mode === "patched" && caps.ttl_menu.tx?.enabled) field(exposure,"TTL 发射",
      [["standard","原版协议"],["linear","增强协议"]],d.ttl_protocol,ttl_protocol => set({ttl_protocol}));
    if (can("multi_fire")) {
      for (const [name,label] of [["multi_times","频闪次数"],["multi_hz","频率 · Hz"]]) {
        const input = inputField(exposure, label, "number", d[name], {...d.multiSettings[name],required:true});
        input.onchange = () => {
          if (input.reportValidity()) return set({[name]:input.valueAsNumber});
        };
      }
    }
    if (caps.center_input) field(exposure, "单触点", [["0","关"],["1","开"]], +d.single_contact,
      v => set({single_contact:v === "1"}));
    shortcuts(shooting, [command("shutter_fire","快门"),
      command("sync_all_groups","同步所有组"),command("hss_fire","高速拍摄"),
      command("preflash","预闪"),command("multi_fire","频闪"),command("tcm_convert","TCM 转换")]);
    const preset = caps.controls.B06;
    if (d.firmware_mode === "patched" && d.wireless_mode === "TX" && preset) {
      const slots = caps.preset_slots;
      if (slots.length && can("save_scene")) {
        if (!slots.includes(card.slot)) card.slot = slots[0];
        const slot = field(exposure, "预设槽", slots.map(i => [i,"P" + i + (d.scene_slots_used.includes(i) ? " · 已存" : "")]),
          card.slot, v => { card.slot = Number(v); });
        shortcuts(shooting, [["保存分组", () => action("save_scene", {slot:Number(slot.value)})],
          ["调用分组", () => action("load_scene", {slot:Number(slot.value)})]]);
      } else if (slots.length) {
        shooting.append(element("p", preset.label + " · " + slots.length + " 槽 · 在设备菜单中操作"));
      } else {
        shooting.append(element("p", preset.label + " · 当前构建未启用"));
      }
    }
  }
  if (!tx && !caps.relay) {
    field(exposure, "灯头", [["ready","就绪"],["charging","回电中"],["hot","过热保护"],["mute","静音"]],
      d.protected ? "hot" : !d.head_ready ? "charging" : d.muted ? "mute" : "ready",
      v => set({head_ready:v !== "charging",protected:v === "hot",muted:v === "mute"}));
    if (d.firmware_mode === "patched" && caps.ttl_menu.rx?.enabled) field(exposure,"TTL 接收",
      [["auto","增强"],["standard","标准"]],d.ttl_receive,ttl_receive => set({ttl_receive}));
    shortcuts(shooting,[command("power_down","功率 −"),command("power_up","功率 +")]);
    shooting.append(element("p", d.group + " 组 · " + d.mode + " · " + d.power + " · 累计 " + d.flash_count + " 次"));
  }
  shortcuts(shooting,[command("toggle_beeper",d.beeper ? "关闭蜂鸣" : "开启蜂鸣"),
    command("toggle_hide_optical", d.hide_optical ? "恢复光控" : "隐藏光控")]);
  if (shooting.childElementCount > 2 || exposure.childElementCount) rows.push(shooting);

  if (can("led_control") || can("toggle_modeling") || can("preview_light") || can("preview_head")) {
    const lamp = section("造型灯与常亮灯");
    const ui = fieldGroup(lamp);
    const headGroups = d.modelingHeadGroups;
    const separate = headGroups?.length > 0;
    const valid = (choices, preferred) => choices.includes(preferred) ? preferred : choices[0];
    const headTarget = separate ? field(ui, "造型灯组", headGroups,
      valid(headGroups, card.headGroup ?? card.group), group => { card.headGroup = group; }) : null;
    const shared = !separate || can("led_control") || can("preview_light");
    const target = shared && tx && groups.length ? field(ui, separate ? "独立灯具组" : "灯组", groups,
      separate ? valid(groups, card.lightGroup ?? card.group) : card.group || groups[0],
      separate ? group => { card.lightGroup = group; } : null) : null;
    const numberEditor = (ranges, label, unit, value) => {
      const signature = ({min,max,step}) => [min,max,step].join("/");
      const separate = new Set(Object.values(ranges).map(signature)).size > 1;
      const inputs = new Map();
      return (kind, title) => {
        const spec = ranges[kind];
        if (!spec) return null;
        const id = signature(spec);
        if (!inputs.has(id)) {
          const {min,max,step} = spec;
          const current = Math.max(min, Math.min(max, min + step * Math.round((value - min) / step)));
          const input = inputField(ui, (separate ? title + label : label) + " · " + unit, "number", current,
            {min,max,step,required:true});
          input.parentElement.append(element("small", min + "–" + max + " " + unit + " · 每档 " + step + " " + unit));
          inputs.set(id, input);
        }
        return inputs.get(id);
      };
    };
    const colorEditor = numberEditor(d.modelingCctRanges || {}, "色温", "K", d.led_cct);
    const dimEditor = numberEditor(d.modelingDimRanges || {}, "亮度", "%", d.led_dim);
    const applyNumber = (input, commit) => () => {
      if (input.reportValidity()) return commit(input.valueAsNumber);
    };
    const directDim = dimEditor("direct", "直接设置");
    const directCct = colorEditor("direct", "直接设置");
    const group = () => target?.value || d.group;
    const send = (field, value) => action("led_control", {group:group(), [field]:value});
    shortcuts(lamp,[command("toggle_modeling",d.modeling_lamp ? "关闭造型灯" : "开启造型灯"),
      command("toggle_led_flash_mode",d.led_flash_mode ? "关闭造型灯闪光模式" : "开启造型灯闪光模式"),
      command("cycle_modeling_step","切换亮度档"),
      directDim && ["设亮度", applyNumber(directDim, value => send("dim", value))],
      directCct && ["设色温", applyNumber(directCct, value => send("cct", value))]]);
    for (const [name, title] of [["head","造型灯"],["light","独立灯具"]]) {
      if (!can("preview_" + name)) continue;
      const preview = (field,value) => action("preview_" + name, {
        group:name === "head" && headTarget ? headTarget.value : group(), field, value,
      });
      const dim = dimEditor(name, title), cct = colorEditor(name, title);
      shortcuts(lamp,[dim && [title + "亮度", applyNumber(dim, value => preview("dim", value))],
        cct && [title + "色温", applyNumber(cct, value => preview("cct", value))],
        command("confirm_" + name,"确认"),command("cancel_" + name,"取消")]);
    }
    if (can("store_light_step")) {
      const step = field(ui,"步骤",[1,2,3,4],card.step || 1,val => { card.step = Number(val); });
      const gap = inputField(ui,"间隔","number",1,{min:1,max:99});
      shortcuts(lamp,[["记录步骤",() => action("store_light_step",{slot:Number(step.value),gap:Number(gap.value)})],
        ["清空本步",() => action("clear_light_step",{slot:Number(step.value)})],
        command("run_lights","运行"),command("step_lights","下一步"),command("stop_lights","停止")]);
    }
    rows.push(lamp);
  }
  if (can("battery_sample") || can("channel_scan")) {
    const sectionUI = section("电池与频道诊断");
    const form = fieldGroup(sectionUI);
    if (can("battery_sample")) {
      const adc = inputField(form,"电池 ADC 采样", "number",card.adc ?? 3000, {min:0,max:4095});
      shortcuts(sectionUI,[["送入采样", () => {
        card.adc = Number(adc.value);
        return action("battery_sample",{adc:card.adc,periods:201});
      }]]);
    }
    if (can("channel_scan")) {
      const input = inputField(form, "RSSI 采样文件", "file", "");
      input.onchange = async () => {
        if (!input.files[0] || input.files[0].size > 250000) return text("deviceMessage", "采样文件大小不符。");
        const data = new Uint8Array(await input.files[0].arrayBuffer());
        await action("channel_scan",{rssi_hex:Array.from(data, n => n.toString(16).padStart(2,"0")).join("")});
      };
    }
    rows.push(sectionUI);
  }
  if (d.firmware_mode === "patched" && !profiles.get(card.item)?.imageToken) {
    const build = section("模拟固件选项");
    const opts = fieldGroup(build);
    const key = inputField(opts,"配对密钥","password","",{placeholder:"4 位十六进制",maxLength:4});
    const secret = inputField(opts,"AR 安全密钥","password","",{placeholder:"使用默认配置",maxLength:128});
    const fields = [];
    const remembered = credentials.get(card.item);
    for (const spec of d.buildOptions || []) {
      const values = spec.type === "enum" ? spec.choices.map(c => [c.value,c.label]) : [[false,"关"],[true,"开"]];
      const existing = remembered?.presentation?.[spec.id] ?? remembered?.options?.[spec.id] ?? spec.default ?? false;
      const sel = field(opts,spec.label,values,existing);
      fields.push([sel,spec]);
    }
    const mode = fields.find(([, spec]) => spec.id === "mode")?.[0];
    const legacyTtl = fields.find(([, spec]) => spec.id === "id99_ttl")?.[0];
    const touch = fields.find(([, spec]) => spec.id === "touch_ui")?.[0];
    const warning = element("p", "当前模拟设备启用了抗重放。先在「无线与配对」选择 KEY 或 OFF，再选 ID=99 兼容构建。");
    warning.role = "status";
    warning.hidden = true;
    const chooseBuild = () => {
      const legacy = mode?.value === "id99";
      const blocked = legacy && (card.data?.anti_replay_active || card.item.ar);
      if (legacyTtl) legacyTtl.disabled = !legacy;
      if (mode && touch) touch.disabled = legacy;
      secret.disabled = legacy;
      warning.hidden = !blocked;
      apply.disabled = !!blocked;
      return !blocked;
    };
    if (mode && legacyTtl) {
      build.append(element("p", "旧设备选 ID=99 兼容；独立 KEY 与抗重放使用独立 KEY 构建。ID=99 默认编入线性 TTL，初始使用原版发射；在 STEP 页切换。"), warning);
    }
    const rebuild = reset => {
      if (card.busy || card.turns?.pending || rig.pending || (!reset && !chooseBuild())) return;
      let draft;
      if (!reset) {
        const options = {};
        for (const [sel,spec] of fields) {
          if (sel.disabled) continue;
          const value = spec.type === "enum" ? sel.value : sel.value === "true";
          // An explicit mode selection builds the chosen current binary rather
          // than reusing an older bundled default.
          if (spec.id === "mode" || value !== (spec.default ?? false)) options[spec.id] = value;
        }
        const prior = credentials.get(card.item);
        const presentation = mode ? Object.fromEntries(fields
          .filter(([, spec]) => spec.id === "touch_ui" || spec.id === "id99_ttl")
          .map(([input, spec]) => [spec.id, input.value === "true"])) : undefined;
        draft = {pairKey:key.value || prior?.pairKey || "",
          arSecret:(!secret.disabled && secret.value) || prior?.arSecret || "", options, presentation};
      }
      key.value = secret.value = "";
      text("deviceMessage","正在准备模拟镜像…");
      prepareCard(card, "rebuild", draft);
    };
    build.append(element("p","密钥仅用于本次模拟。切换构建会重启这台设备。"));
    const apply = control("应用并重启", () => rebuild(false));
    const buttons = element("div", undefined, "action-row");
    buttons.append(apply, control("恢复默认", () => rebuild(true)));
    build.append(buttons);
    if (mode) mode.onchange = chooseBuild;
    chooseBuild();
    rows.push(build);
  }
  const features = section("型号能力与限制");
  const table = element("div",undefined,"features");
  for (const [id, item] of Object.entries(caps.controls)) {
    const line = element("div");
    line.append(element("b",id + " · " + item.label), element("span",
      ({enabled:"已启用",built_in:"内置",disabled:"构建关闭",unavailable:"未提供"})[item.state] || item.state));
    table.append(line);
    if (item.limitation) table.append(element("p",item.limitation));
  }
  for (const [code, note] of Object.entries(caps.unverified)) table.append(element("p",code + " · " + note));
  features.append(table);
  rows.push(features);
  for (const item of rows) if ($("capControls").childElementCount) item.open = open.has(item.querySelector("summary").textContent);
  $("capControls").replaceChildren(...rows);
}
