"use strict";

const $ = id => document.getElementById(id);
const buttons = id => Array.from($(id).querySelectorAll("button"));
const text = (id, value) => { $(id).textContent = value; };
const params = new URLSearchParams(location.search);
const state = { models: [], family: "", role: "全部", target: null, file: null, mode: "", revision: "",
  connection: null, busy: false, writing: false, lastWrite: null, attempts: 0, sceneRevision: 0 };
const powers = ["1/128", "1/64", "1/32", "1/16", "1/8", "1/4", "1/2", "1/1"];
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const preferred = ["ad100", "ad200", "ad200a", "x3pros", "x3pro", "x2ts", "x2ts_v1", "it30pros"];

async function request(path, body, file = false) {
  let response;
  try {
    response = await fetch(path, body === undefined ? { cache: "no-store" } : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    });
  } catch {
    throw new Error("与本机程序的连接已断开。请确认 LumaFlash 仍在运行。");
  }
  if (response.ok && file) return response.blob();
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.ok) {
    const error = new Error(data.error || "操作没有完成，请重试。");
    error.detail = data.detail;
    throw error;
  }
  return data;
}

function show(message, advice = "", detail = "", error = false) {
  text("message", message);
  text("advice", advice);
  if (detail === message) detail = "";
  text("detail", detail);
  $("advice").hidden = !advice;
  $("details").hidden = !detail;
  $("details").open = false;
  $("progress").hidden = true;
  $("feedback").hidden = !message;
  $("feedback").classList.toggle("error", error);
  if (message) $("feedback").scrollIntoView({block: "nearest"});
}

function lock(active) {
  state.busy = active;
  document.querySelectorAll("#update button,nav button").forEach(b => { b.disabled = active; });
  $("pairingPreset").disabled = $("privateKey").disabled = $("query").disabled = active;
  $("advanced").setAttribute("aria-disabled", String(active));
  $("update").setAttribute("aria-busy", String(active));
}

async function perform(task) {
  if (state.busy) return;
  lock(true);
  try {
    await task();
  } catch (error) {
    show(error.message, "", error.detail, true);
    $("feedback").focus({preventScroll: true});
  } finally {
    lock(false);
  }
}

function chooseTab(practice, focus = true) {
  if (state.busy) return;
  $("update").hidden = practice;
  $("practice").hidden = !practice;
  $("simTab").setAttribute("aria-pressed", String(practice));
  $("firmwareTab").setAttribute("aria-pressed", String(!practice));
  if (focus) {
    const url = new URL(location.href);
    if (practice) url.searchParams.set("view", "practice");
    else url.searchParams.delete("view");
    history.replaceState(null, "", url);
    $(practice ? "practiceTitle" : "heading").focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
}

function step(index) {
  const headings = [
    ["选择要刷写的设备", "查看机身上的完整型号和版本标记，确认后再选择。"],
    ["准备固件", "选择一种方式准备文件。这一步不会改动设备。"],
    ["连接与刷写", "可以先用虚拟设备演练，或连接真机并核对信息。"]
  ];
  text("heading", headings[index - 1][0]);
  text("subheading", index === 1 ? headings[0][1] : state.target.name + " · " + describe(state.target));
  document.querySelectorAll(".steps li").forEach((li, i) => {
    li.classList.toggle("complete", i + 1 < index);
    if (index === i + 1) li.setAttribute("aria-current", "step");
    else li.removeAttribute("aria-current");
    $("step" + (i + 1)).hidden = index !== i + 1;
  });
  state.connection = null;
  $("connected").hidden = true;
  $("fileBox").hidden = true;
  $("fileName").hidden = true;
  show("");
  if (index <= 2) {
    state.file = null;
    state.mode = state.revision = "";
    document.querySelectorAll(".pick").forEach(b => b.removeAttribute("aria-pressed"));
    writeStatus("尚未写入设备");
  }
  if (index === 1) {
    state.target = null;
    versionHint(state.family);
  }
  $("heading").focus({preventScroll: true});
  window.scrollTo(0, 0);
}

function writeStatus(label, real = false) {
  if (real) state.lastWrite = label;
  else if (state.lastWrite) { label = state.lastWrite; real = true; }
  text("writeStatus", label);
  $("writeStatus").classList.toggle("real", real);
}

function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", "#" + name);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

function pressOne(items, selected) {
  for (const item of items) item.setAttribute("aria-pressed", String(item === selected));
}

function compact(value) {
  return value.normalize("NFKC").toLowerCase().replace(/[\s._()\-\/]+/g, "");
}

function describe(row) {
  const marker = row.board && !row.name.includes(row.board) ? row.board.replace(" " + row.version, "") : "";
  return [row.category, row.mount && row.mount + " 卡口", marker, row.generation, "版本 " + row.version].filter(Boolean).join(" · ");
}

const isMount = token => /^[cnsfolp]$/i.test(token);

function matches(row, query) {
  const term = compact(query);
  if (!term) return true;
  if (term.includes("z01") && !term.includes("无z01") && row.board === "无 Z01") return false;
  const mounts = row.mount.split("/");
  const fields = [row.id, row.family, row.name, row.board, row.role, describe(row)].map(compact);
  if (isMount(term)) return mounts.includes(term.toUpperCase());
  return fields.some(value => value.includes(term)) ||
    query.trim().split(/\s+/).every(word => {
      const token = compact(word);
      if (isMount(token)) return mounts.includes(token.toUpperCase());
      return fields.some(value => value.includes(token));
    });
}

function versionHint(family, row) {
  let note = "";
  if (family === "AD200 Pro") {
    note = !row ? "请查看机身是否带有 Version A 贴纸。" :
      row.id === "ad200a" ? "仅用于带 Version A 贴纸的 AD200 Pro。" : "仅用于没有 Version A 贴纸的 AD200 Pro。";
  } else if (family === "X2T") {
    note = "请核对卡口和机身上的 Z01、Z02 或无标记版本。同名文件不能混用。";
  } else if (row?.id === "x3pron") {
    note = "下载版将改写热靴。如需保留热靴，请用本机制作。";
  } else if (row?.board) {
    note = "请核对机身标记是否与所选版本一致。不要仅凭文件名判断。";
  }
  text("modelWarning", note);
  $("modelWarning").hidden = !note;
}

function list() {
  versionHint(state.family);
  $("boardChoices").replaceChildren();
  const query = $("query").value;
  const groups = new Map();
  for (const row of state.models) {
    if (state.role !== "全部" && row.category !== state.role) continue;
    if (state.family && row.family !== state.family) continue;
    if (!matches(row, query)) continue;
    if (!groups.has(row.family)) groups.set(row.family, []);
    groups.get(row.family).push(row);
  }
  const results = document.createDocumentFragment();
  function add(row, title, note) {
    const item = element("button", undefined, "result");
    item.type = "button";
    const lamp = row.role === "闪光灯";
    const rx = row.role === "接收器";
    const badge = element("span", undefined, "item-icon" + (lamp ? " light" : rx ? " receive" : ""));
    badge.append(icon(lamp ? "bulb" : rx ? "radio" : "device"));
    const copy = element("span");
    copy.append(element("b", title), element("small", note));
    item.append(badge, copy, icon("arrow"));
    results.append(item);
    return item;
  }
  let count = 0;
  for (const [family, rows] of groups) {
    count += rows.length;
    if (state.family) {
      officialFirmware.choices(rows, add, chooseBoard, $("boardChoices"));
      rows.sort((a,b) => a.mount.localeCompare(b.mount) || a.board.localeCompare(b.board));
      for (const row of rows) {
        const item = add(row, row.name, describe(row));
        item.dataset.device = row.id;
        item.onclick = () => selectDevice(row);
      }
    } else {
      const mounts = [...new Set(rows.map(row => row.mount).filter(Boolean))].join(" / ");
      const item = add(rows[0], family, [rows[0].category, mounts, rows.length + " 个版本"].filter(Boolean).join(" · "));
      item.dataset.family = family;
      item.onclick = () => {
        state.family = family;
        list();
        $("results").firstElementChild.focus();
      };
    }
  }
  if (!count) results.append(element("p", "没有匹配的型号。请缩短关键词或切换设备类型，切勿用相似型号代替。", "no-results"));
  $("families").hidden = !state.family;
  $("results").setAttribute("aria-label", state.family ? "选择卡口和版本" : "选择型号");
  $("results").replaceChildren(results);
  $("results").scrollTop = 0;
  text("count", (state.family ? state.family + " · 核对卡口和机身标记" : groups.size + " 个型号") + " · " + count + " 个版本");
}

function showPreparation() {
  prepareFromFile(true);
  $("autoPanel").hidden = !state.target.panel;
  if (!$("automatic").hidden) {
    pressOne(buttons("sourceKind"), null);
    $("fileBox").hidden = true;
    state.mode = "auto";
  }
}

async function chooseBoard(rows) {
  let suggestion;
  await perform(async () => {
    show("正在检查设备信息…");
    const scan = await request("/api/flasher/scan-match", {probe: true, force_probe: true});
    suggestion = officialFirmware.preferred(rows, scan);
  });
  if (suggestion) selectDevice(suggestion, true);
}

function selectDevice(row, suggested = false) {
  state.target = row;
  $("ttlChoice").hidden = row.id !== "x3pron";
  $("nativeTtl").checked = false;
  versionHint(row.family, row);
  if (suggested) {
    text("modelWarning", [officialFirmware.reminder, $("modelWarning").textContent].filter(Boolean).join(" "));
    $("modelWarning").hidden = false;
  }
  $("local").hidden = !row.local;
  $("online").hidden = row.id === "x3pron";
  $("offline").hidden = !state.bundled || row.id === "x3pron";
  showPreparation();
}

function prepareFromFile(importing) {
  if (state.busy) return;
  step(2);
  pressOne(buttons("sourceKind"), $(importing ? "file" : "make"));
  $("makeActions").hidden = importing;
  $("panelChoice").hidden = importing || !state.target.panel;
  if (importing) {
    state.panel = false;
    state.mode = "file";
    filePrompt("file");
  }
}

function chooseEdition(linked) {
  if (state.busy) return;
  prepareFromFile(false);
  state.panel = !!state.target?.panel && linked;
  pressOne(buttons("edition"), $(state.panel ? "panel" : "standard"));
  text("editionTip", state.panel ?
    "请用 LumaSync 连接引闪器和灯具，试用面板调光、调色和开关。实际连接和灯光响应仍待验证。" :
    "普通版不发送联动操作。要配合 LumaSync 试用常亮灯控制，请先选择联动试用版。");
}

function filePrompt(mode, required) {
  const panel = state.panel;
  const complete = mode === "file";
  const alternate = required && required.base_kind === "baseline";
  text("choose", complete ? "选择完整固件并校验" : "选择文件并制作固件");
  text("fileHeading", complete ? "导入 " + state.target.name + " 完整固件" : alternate ? "选择对应的增强版文件" : "选择对应版本的设备固件");
  text("fileTip", complete ? "请选择与机身匹配的设备原版或已制作好的完整固件。导入只校验已有文件，不会改变版本。" +
    (state.target.panel ? "要制作联动版，请先点「制作增强固件」，再选「LumaSync 联动试用版」。" : "") :
    panel ? "请用 LumaSync 连接引闪器和灯具。实际连接和灯光响应仍待验证，请勿用于正式拍摄。" :
    mode === "local" ? "请选择你有权使用的下列设备固件。制作时会使用这版程序里的改动，可能与已发布的更新包不同。" :
    alternate ? "这个型号需要指定的增强版本作为输入，普通设备固件不能代替。" :
    "更新包只包含改动部分。请从设备支持页面取得你有权使用的下列文件，解压后选择。");
  const name = complete ? "对应设备原版文件名 · " + state.target.base : (required?.base_name || state.target.base);
  text("fileName", name);
  $("fileName").hidden = !name;
  $("fileBox").hidden = false;
  if (!complete) $("fileBox").scrollIntoView({block: "nearest"});
}

function setMode(button) {
  if (state.busy) return;
  state.mode = button.id;
  state.revision = "";
  pressOne(document.querySelectorAll(".pick"), button);
  show("");
  $("fileBox").hidden = true;
  if (state.mode === "offline" || state.mode === "online") perform(() => prepare(null));
  else filePrompt(state.mode);
}

async function binary(file) {
  if (file.size <= 0 || file.size > 16 * 1024 * 1024) throw new Error("请选择不超过 16 MB 的固件文件。");
  const bytes = new Uint8Array(await file.arrayBuffer());
  const blocks = [];
  for (let i = 0; i < bytes.length; i += 32768) {
    blocks.push(String.fromCharCode(...bytes.subarray(i, i + 32768)));
  }
  return btoa(blocks.join(""));
}

async function prepare(file) {
  const body = { id: state.target.id, mode: state.mode, revision: state.revision, panel: state.panel };
  if (state.target.id === "x3pron" && state.mode !== "file") body.nativeTtl = $("nativeTtl").checked;
  show(file ? "正在本机校验和准备固件…" : state.mode === "auto" ? "正在获取并校验对应版本，请稍候…" : state.mode === "online" ? "正在获取更新…" : "正在检查离线更新包…");
  if (file) {
    body.data = await binary(file);
    body.filename = file.name;
  }
  const data = await request("/api/guide/prepare", officialFirmware.request(body));
  show("");
  if (data.required) {
    state.revision = data.required.revision || "";
    filePrompt(state.mode, data.required);
    return;
  }
  state.file = data;
  text("firmwareName", data.name);
  text("fileStatus", "文件校验通过 · " + (data.size / 1048576).toFixed(2) + " MB" + (data.offline ? " · 离线" : ""));
  $("panelInfo").hidden = data.name.includes("LumaSync") === false;
  step(3);
}

function selection() {
  return { id: state.target.id, token: state.file.token };
}

async function save() {
  const blob = await request("/api/guide/save", selection(), true);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = state.file.filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  show("已交给浏览器保存。", "请在下载列表中查看 " + state.file.filename);
}

async function connect() {
  state.connection = null;
  $("connected").hidden = true;
  show("正在读取设备信息…", "请暂时不要插拔连接线。");
  const data = await request("/api/guide/connect", selection());
  state.connection = data;
  show("");
  text("connectionTitle", data.manual ? "已连接，请手动核对机身" : "设备型号已匹配");
  text("connectionTip", data.manual ? "这台设备无法完整报告型号。请逐项对照机身、卡口和贴纸，无法确认时请不要写入。" :
    "请再次核对机身型号和版本。两分钟内未确认，需要重新检查连接。");
  $("connected").hidden = false;
  $("connected").scrollIntoView({block: "nearest"});
}

function review() {
  if (!state.connection || state.busy) return;
  $("agreement").checked = false;
  $("commit").disabled = true;
  text("confirmName", state.target.name + " · " + describe(state.target));
  text("confirmFirmware", state.file.name + " · " + state.file.filename);
  text("confirmCopy", state.connection.manual ?
    "设备未完整报告型号。我已亲自核对机身、卡口和版本标记，确认文件匹配。" :
    "我已核对机身型号与版本，确认要写入这台设备。");
  $("confirm").showModal();
}

async function runJob(rehearsal) {
  const operation = rehearsal ? "rehearse" : "flash";
  const body = selection();
  if (!rehearsal) {
    if (!state.connection || !$("agreement").checked) return;
    Object.assign(body, { confirmation: state.connection.confirmation, model: state.target.name, confirmed: true });
  }
  state.connection = null;
  $("connected").hidden = true;
  state.writing = !rehearsal;
  show(rehearsal ? "正在模拟刷写…" : "正在重新检查真机…", rehearsal ? "使用虚拟设备，不会写入真机。" : "请勿拔线或关闭程序。");
  try {
    const data = await request("/api/guide/" + operation, body);
    if (data.simulated !== rehearsal) throw new Error("无法确认任务类型。请保持设备连接。");
    const names = { open: "正在打开设备", init: "正在准备", erase: "正在清除旧固件",
      write: "正在写入", verify: "正在核对", reset: "正在重新启动", done: "完成" };
    if (!rehearsal) writeStatus("正在写入真机", true);
    let retries = 0;
    for (;;) {
      let response;
      try {
        response = await request("/api/flasher/status/" + encodeURIComponent(data.job));
        retries = 0;
      } catch (error) {
        if (++retries > 4 || rehearsal) {
          if (!rehearsal) writeStatus("写入状态未知", true);
          throw new Error("未能读取刷写状态。请保留连接，确认设备状态后再操作。");
        }
        await wait(1000);
        continue;
      }
      const job = response.job;
      if (job.status === "done") {
        if (rehearsal) {
          show("模拟刷写通过，真机没有被改动。", "文件和写入步骤检查通过。准备好真机后，可检查设备连接。");
          writeStatus("仅完成模拟刷写");
        } else {
          show("固件写入已完成。", "等待设备重启，再检查设备上的版本和功能。");
          writeStatus("上次写入已完成", true);
        }
        break;
      }
      if (["error", "cancelled"].includes(job.status)) {
        if (!rehearsal) writeStatus("写入未完成", true);
        show(rehearsal ? "模拟刷写未通过。" : "真机写入没有完成。",
          rehearsal ? "请重新选择匹配的固件文件。" : "暂时不要使用设备。请查看详细信息并按设备说明恢复。",
          job.error || job.progress.message, true);
        break;
      }
      text("message", (rehearsal ? "模拟 · " : "真机 · ") + (names[job.progress.stage] || "正在准备"));
      $("progress").value = Number(job.progress.percent || 0);
      $("progress").hidden = false;
      await wait(350);
    }
  } catch (error) {
    if (!rehearsal && state.lastWrite === "正在写入真机") writeStatus("写入状态未知", true);
    throw error;
  } finally {
    state.writing = false;
  }
}

function fillSelect(select, rows) {
  select.replaceChildren(...rows.map(row => {
    const duplicate = rows.some(other => other.name === row.name && other.id !== row.id);
    return new Option(row.name + (duplicate ? " · " + (row.board || row.version) : ""), row.id);
  }));
}

const rig = {senders: [], lamps: [], active: 0};
// Keep local file metadata and UI state out of the simulation request.
const profiles = new WeakMap();
const identifying = new WeakMap();
const profileErrors = new WeakMap();
const checkingFiles = () => [current(), ...rig.lamps].some(item => identifying.has(item));
const cardItems = new WeakMap();
const current = () => rig.senders[rig.active];
const modelFor = item => state.models.find(m => m.id === item.model);
const radio = model => ({model, firmware: "original", channel: 1, radioId: 0});
const position = model => ({...radio(model), powers: {A: "1/16", B: "1/32"}});

function resetScene() {
  rig.senders = [position("x3pros")];
  rig.active = state.attempts = 0;
  rig.lamps = [{...radio("ad200"), group: "A"}, {...radio("ad100"), group: "B"}];
  renderScene();
}

function element(tag, content, className) {
  const el = document.createElement(tag);
  if (content !== undefined) el.textContent = content;
  if (className) el.className = className;
  return el;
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
  status.textContent = identify.disabled ? "正在本机核对型号和文件…" :
    (profileErrors.get(item) || "") + (profile?.description || "可选 · 不选文件时按协议模拟");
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
      item.firmware = result.firmware;
      profiles.set(item, {imageToken: result.imageToken, description: file.name + " · " + result.label + " · " +
        result.digest.slice(0, 12) + (result.imageToken ? " · 试闪时执行固件函数" : " · 仅模拟配置")});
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
      for (const p of powers) field.add(new Option(p, p));
    } else if (key === "group") {
      if (sender) { field.parentElement.remove(); continue; }
      for (const g of "ABCDE") field.add(new Option(g, g));
    } else if (key === "channel" || key === "radioId") {
      const ch = key === "channel";
      for (let i = ch ? 1 : 0; i <= (ch ? 32 : 99); i++) field.add(new Option(i || "关闭", i));
    }
    field.value = item[key] ?? "1/16";
    field.onchange = () => {
      if (key === "model" || key === "firmware") {
        identifying.delete(item);
        profileErrors.delete(item);
      }
      if (key === "model" || (key === "firmware" &&
          (item.firmware === "original" || field.value === "original"))) profiles.delete(item);
      item[key] = typeof item[key] === "number" ? Number(field.value) : field.value;
      if (sender && key === "model") {
        for (const g of Object.keys(item.powers)) if (!modelFor(item).groups.includes(g)) delete item.powers[g];
      }
      renderScene();
    };
  }
  return form;
}

// The screen is a projection of settings before a shot and the receiver
// snapshot afterwards. It never reads a hardware framebuffer.
function deviceScreen(item, result) {
  const row = modelFor(item);
  const screen = element("span", undefined, "device-screen");
  screen.dataset.display = row.display;
  const top = element("span", undefined, "screen-top");
  const profile = {original:"原版", patched:"增强公开", paired:"增强配对"}[item.firmware];
  top.append(element("span", item.group ? "RX" : "TX · M"),
    element("span", "CH " + item.channel + "   ID " + (item.radioId || "关")),
    element("span", profile));
  const values = element("span", undefined, "screen-values");
  if (item.group) {
    const mode = result?.mode || "M";
    const power = result?.displayPower || item.localPower || "1/16";
    const relay = !result ? "监听" : mode === "OFF" ? "OFF" : result.received ? "已收信" : "未收信";
    values.append(element("span", item.group + " 组"),
      element("b", row.relay ? relay : mode === "OFF" ? "OFF" : mode + "  " + power),
      element("span", !result ? "待机" : mode === "OFF" ? "已关组" :
        row.relay ? (result.received ? "触发信号" : "无触发信号") : result.fired ? "● 触发" : "未触发"));
  } else {
    for (const g of row.groups) {
      const group = element("span", g);
      group.append(element("b", item.powers[g] || "OFF"));
      if (!item.powers[g]) group.className = "off";
      values.append(group);
    }
  }
  screen.append(top, values);
  const source = {model:"协议模拟", fallback:"固件未返回结果 · 已用协议模拟",
    radio:"已执行固件无线函数", tx:"已执行固件发射函数"};
  const bound = profiles.get(item)?.imageToken;
  screen.append(element("span", source[result?.execution] ||
    (bound ? "已绑定固件 · 待试闪" : "协议模拟"), "execution"));
  if (result?.screen) {
    const preview = element("img");
    preview.alt = result.source;
    preview.src = "data:image/png;base64," + result.screen;
    screen.append(preview, element("span", result.source + " · 仿真快照，可能与上方设置不同", "execution"));
  }
  return screen;
}

function lampCard(item, i, open) {
  const row = modelFor(item);
  const card = element("details");
  cardItems.set(card, item);
  card.open = open;
  const line = element("summary");
  const info = element("span");
  info.append(element("b", [i + 1, row.name, row.board].filter(Boolean).join(" · ")));
  line.append(icon(row.relay ? "radio" : "bulb"), info, element("strong", "待试闪"),
    icon("down"), deviceScreen(item));
  card.append(line, settings(item, rig.lamps.length > 1 ? () => {
    rig.lamps.splice(i, 1);
    renderScene();
  } : null));
  const {channel, radioId} = current();
  if (item.channel !== channel || item.radioId !== radioId) {
    const align = element("button", "跟随当前机位的频道和 ID", "align");
    align.onclick = () => {
      Object.assign(item, {channel, radioId});
      renderScene();
      $("heads").children[i].querySelector("summary").focus();
    };
    card.append(align);
  }
  return card;
}

function renderScene(expand = -1) {
  state.sceneRevision++;
  const focus = document.activeElement;
  const selector = focus.dataset.field ? '[data-field="' + focus.dataset.field + '"]' :
    focus.dataset.level ? '[data-level="' + focus.dataset.level + '"]' : null;
  const previous = Array.from($("heads").children);
  const index = previous.indexOf(focus.closest("details"));
  const sender = current();
  $("positions").replaceChildren(...rig.senders.map((item, i) => {
    const b = element("button");
    const title = element("span", undefined, "caption");
    title.append(element("b", (i + 1) + " · " + modelFor(item).name),
      element("span", i === rig.active ? "当前主控" : "待机", "tx-state"));
    b.append(title, deviceScreen(item));
    b.setAttribute("aria-pressed", String(i === rig.active));
    b.onclick = () => { rig.active = i; renderScene(); $("positions").children[i].focus(); };
    return b;
  }));
  $("senderSettings").replaceChildren(settings(sender, rig.senders.length > 1 ? () => {
    rig.senders.splice(rig.active, 1);
    rig.active = Math.max(0, rig.active - 1);
    renderScene();
  } : null));
  $("levels").replaceChildren(...Array.from(modelFor(sender).groups, g => {
    const label = element("label", g);
    const level = element("select");
    level.dataset.level = g;
    level.add(new Option("关闭", ""));
    for (const power of powers) level.add(new Option(power, power));
    level.value = sender.powers[g] || "";
    level.onchange = () => {
      if (level.value) sender.powers[g] = level.value;
      else delete sender.powers[g];
      renderScene();
    };
    label.append(level);
    return label;
  }));
  const expanded = new Set(previous.filter(card => card.open).map(card => cardItems.get(card)));
  $("heads").replaceChildren(...rig.lamps.map((lamp, i) => lampCard(lamp, i,
    i === expand || expanded.has(lamp))));
  const outside = [...new Set(rig.lamps.map(l => l.group).filter(g => !modelFor(sender).groups.includes(g)))];
  $("outside").hidden = !outside.length;
  text("outside", "此机位无法控制 " + outside.join("、") + " 组。组外灯仍可能按灯端初始功率闪光。");
  $("addLamp").disabled = rig.lamps.length >= 32;
  const off = !Object.keys(sender.powers).length;
  $("fire").disabled = off || !!rig.pending || checkingFiles();
  text("shotResult", checkingFiles() ? "正在本机核对固件，请稍候…" : off ? "请先开启至少一个组。" :
    rig.lamps.length + " 台设备 · 展开设备可调整型号、固件和接收设置");
  if (selector) (index < 0 ? $("practice") : $("heads").children[index])?.querySelector(selector)?.focus({preventScroll:true});
}

async function shoot() {
  const revision = state.sceneRevision;
  const device = item => ({...item, imageToken: profiles.get(item)?.imageToken});
  const {powers: bank, ...sender} = device(current());
  rig.pending = $("fire").disabled = true;
  const txState = $("positions").children[rig.active].querySelector(".tx-state");
  txState.textContent = "发送中";
  const active = $("positions").children[rig.active];
  active.querySelector(".device-screen").replaceWith(deviceScreen(current()));
  text("shotResult", "正在模拟引闪…");
  for (const head of $("heads").children) {
    head.className = "";
    head.querySelector(".device-screen").replaceWith(deviceScreen(cardItems.get(head)));
    head.querySelector("strong").textContent = "等待";
  }
  try {
    const result = await request("/api/guide/simulate", {sender, powers: bank, lamps: rig.lamps.map(device)});
    if (revision !== state.sceneRevision) return;
    if (!result.simulated || result.lamps?.length !== rig.lamps.length) throw new Error("未能确认模拟结果。");
    txState.textContent = "已发出 · " + (state.attempts + 1);
    active.querySelector(".device-screen").replaceWith(deviceScreen(current(), result.sender));
    let fired = 0, relays = 0, disabled = 0;
    result.lamps.forEach((r, i) => {
      const head = $("heads").children[i];
      head.querySelector(".device-screen").replaceWith(deviceScreen(rig.lamps[i], r));
      head.className = r.fired ? "lit" : r.received ? "received" : "miss";
      head.style.setProperty("--intensity", 0.35 + powers.indexOf(r.power) * 0.09);
      const outcome = r.fired ? "闪光 " + r.power : r.received ? "已收信" : r.reason;
      head.querySelector("strong").textContent = r.controlled ? outcome : "组外 · " + outcome;
      if (r.fired) fired++;
      else if (r.received) relays++;
      else if (r.mode === "OFF") disabled++;
    });
    text("shotResult", "第 " + (++state.attempts) + " 次 · " + fired + " 盏闪光 · " + relays +
      " 台接收器收信 · " + disabled + " 台关组 · " + (rig.lamps.length - fired - relays - disabled) + " 台未响应");
    if (matchMedia("(max-width: 860px)").matches) $("scene").scrollIntoView({block:"start"});
  } catch (err) {
    if (revision === state.sceneRevision) { renderScene(); text("shotResult", err.message); }
  } finally {
    rig.pending = false;
    $("fire").disabled = !Object.keys(current().powers).length || checkingFiles();
  }
}

$("addSender").onclick = () => {
  rig.active = rig.senders.push(position("x2ts")) - 1;
  renderScene();
  $("senderSettings").querySelector("select").focus();
};
$("addLamp").onclick = () => {
  const {channel, radioId, firmware, powers} = current();
  rig.lamps.push({model: "ad200", channel, radioId, firmware, group: Object.keys(powers)[0] || "A"});
  renderScene(rig.lamps.length - 1);
  $("heads").lastElementChild.querySelector("select").focus();
};

async function init() {
  $("retryLoad").hidden = true;
  $("simTab").disabled = true;
  try {
    const result = await request("/api/guide/models");
    const sorted = result.models.sort((a, b) => a.name.localeCompare(b.name, "zh-CN", {numeric: true}));
    rig.catalog = sorted.slice();
    const rank = m => preferred.includes(m.id) ? preferred.indexOf(m.id) : preferred.length;
    state.models = sorted.sort((a, b) => rank(a) - rank(b));
    state.bundled = result.offline;
    $("automatic").hidden = false;
    list();
    resetScene();
    $("simTab").disabled = false;
    chooseTab(params.get("view") === "practice", false);
  } catch (e) {
    text("count", "设备目录未能载入。请确认本机程序正在运行。");
    $("retryLoad").hidden = false;
  }
}

$("firmwareTab").onclick = () => chooseTab(false);
$("simTab").onclick = () => chooseTab(true);
$("advanced").onclick = event => { if (state.busy) event.preventDefault(); };
document.querySelector(".brand").onclick = event => { if (state.busy) event.preventDefault(); };
$("retryLoad").onclick = init;
$("query").oninput = () => { state.family = ""; list(); };
$("families").onclick = () => {
  const last = state.family;
  state.family = "";
  list();
  buttons("results").find(b => b.dataset.family === last)?.focus();
};
for (const id of ["auto", "autoPanel"]) {
  $(id).onclick = () => {
    if (state.busy) return;
    step(2);
    pressOne(buttons("sourceKind"), null);
    $("panelChoice").hidden = $("makeActions").hidden = true;
    state.mode = "auto";
    state.panel = id === "autoPanel";
    perform(() => prepare(null));
  };
}
for (const button of buttons("categories")) {
  button.onclick = () => { pressOne(buttons("categories"), button); state.role = button.textContent; state.family = ""; list(); };
}
$("changeDevice").onclick = () => step(1);
$("changeFile").onclick = () => state.mode === "auto" ? showPreparation() : prepareFromFile(state.mode === "file");
$("make").onclick = () => chooseEdition(false);
$("file").onclick = () => prepareFromFile(true);
$("standard").onclick = () => chooseEdition(false);
$("panel").onclick = () => chooseEdition(true);
for (const button of document.querySelectorAll(".pick")) button.onclick = () => setMode(button);
$("choose").onclick = () => $("localFile").click();
$("localFile").onchange = () => {
  const file = $("localFile").files[0];
  $("localFile").value = "";
  if (file) perform(() => prepare(file));
};
$("save").onclick = () => perform(save);
$("rehearse").onclick = () => perform(() => runJob(true));
$("connect").onclick = () => perform(connect);
$("review").onclick = review;
$("decline").onclick = () => $("confirm").close();
$("agreement").onchange = () => { $("commit").disabled = !$("agreement").checked; };
$("commit").onclick = () => {
  if (!state.connection || !$("agreement").checked || state.busy) return;
  $("confirm").close();
  perform(() => runJob(false));
};
$("resetScene").onclick = resetScene;
$("fire").onclick = shoot;
window.addEventListener("beforeunload", e => {
  if (state.writing) { e.preventDefault(); e.returnValue = ""; }
});
if (params.get("desktop") === "1") {
  $("advanced").href = "/advanced?desktop=1";
  document.querySelector(".brand").href = "/?desktop=1";
  const ping = () => fetch("/api/app/ping", {cache: "no-store"}).catch(() => {});
  ping();
  setInterval(ping, 2200);
  window.addEventListener("pagehide", () => navigator.sendBeacon("/api/app/bye", ""));
}
init();
