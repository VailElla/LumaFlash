"use strict";

const $ = id => document.getElementById(id);
const buttons = id => Array.from($(id).querySelectorAll("button"));
const text = (id, value) => { $(id).textContent = value; };
const params = new URLSearchParams(location.search);
const state = { models: [], role: "全部", target: null, file: null, mode: "", revision: "",
  connection: null, busy: false, writing: false, lastWrite: null, group: "A", attempts: 0, sceneRevision: 0 };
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
    text("selectedName", "同名设备也可能有不同版本");
    text("selectedInfo", "例如 AD200 Pro 要看机身上有没有 Version A 贴纸，X2T 要核对 Z01 标记。");
    $("modelWarning").hidden = true;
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
  return [row.role, row.mount && row.mount + " 卡口", marker, "版本 " + row.version].filter(Boolean).join(" · ");
}

function list() {
  const needle = compact($("query").value);
  const found = state.models.filter(row => {
    if (state.role !== "全部" && row.role !== state.role) return false;
    return !needle || compact(row.name + " " + describe(row)).includes(needle) || compact(row.id).includes(needle);
  });
  const results = document.createDocumentFragment();
  for (const row of found) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "result";
    item.dataset.device = row.id;
    const badge = document.createElement("span");
    const lamp = row.role === "闪光灯";
    const rx = row.role === "接收器";
    badge.className = "item-icon" + (lamp ? " light" : rx ? " receive" : "");
    badge.append(icon(lamp ? "bulb" : rx ? "radio" : "device"));
    const copy = document.createElement("span");
    const model = document.createElement("b");
    model.textContent = row.name;
    const notes = document.createElement("small");
    notes.textContent = describe(row);
    copy.append(model, notes);
    item.append(badge, copy, icon("arrow"));
    item.onclick = () => selectDevice(row);
    results.append(item);
  }
  if (!found.length) {
    const note = document.createElement("p");
    note.className = "no-results";
    note.textContent = "没有匹配的型号。请试试较短的型号或切换设备类型，切勿用相似型号代替。";
    results.append(note);
  }
  $("results").replaceChildren(results);
  $("results").scrollTop = 0;
  text("count", found.length + " 个设备版本" + (needle || state.role !== "全部" ? "" : " · 可向下滚动查看"));
}

function selectDevice(row) {
  state.target = row;
  text("selectedName", row.name);
  text("selectedInfo", describe(row));
  let note = row.board ? "请核对机身标记是否与所选版本一致。不要仅凭文件名判断。" : "";
  if (["ad200", "ad200a"].includes(row.id)) {
    note = row.id === "ad200a" ? "仅用于带 Version A 贴纸的 AD200 Pro。"
      : "仅用于没有 Version A 贴纸的 AD200 Pro。";
  } else if (row.id.startsWith("x2t")) {
    note = "请按机身卡口和 Z01 等标记选择。部分版本的文件名相同，不能混用。";
  }
  text("modelWarning", note);
  $("modelWarning").hidden = !note;
  $("local").hidden = !row.local;
  chooseEdition(false);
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
  text("fileHeading", complete ? "选择完整固件" : alternate ? "选择对应的增强版文件" : "选择对应版本的设备固件");
  text("fileTip", complete ? "请选择与机身匹配的设备原版或已制作好的完整固件。导入只校验已有文件，不会改变版本。" +
    (state.target.panel ? "要制作联动版，请先点「制作固件」，再选「LumaSync 联动试用版」。" : "") :
    panel ? "请用 LumaSync 连接引闪器和灯具。实际连接和灯光响应仍待验证，请勿用于正式拍摄。" :
    mode === "local" ? "请选择你有权使用的下列设备固件。制作时会使用这版程序里的改动，可能与已发布的更新包不同。" :
    alternate ? "这个型号需要指定的增强版本作为输入，普通设备固件不能代替。" :
    "更新包只包含改动部分。请从设备支持页面取得你有权使用的下列文件，解压后选择。");
  const name = complete ? "" : (required?.base_name || state.target.base);
  text("fileName", name);
  $("fileName").hidden = !name;
  $("fileBox").hidden = false;
  $("fileBox").scrollIntoView({block: "nearest"});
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
  show(file ? "正在本机校验和准备固件…" : state.mode === "online" ? "正在获取更新…" : "正在检查离线更新包…");
  if (file) {
    body.data = await binary(file);
    body.filename = file.name;
  }
  const data = await request("/api/guide/prepare", body);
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

function sceneSettings() {
  return { trigger: $("sender").value, lamp: $("lamp").value, group: state.group,
    power: powers[Number($("power").value)], sendChannel: Number($("sendChannel").value),
    receiveChannel: Number($("receiveChannel").value) };
}

function renderScene() {
  state.sceneRevision++;
  const sender = state.models.find(m => m.id === $("sender").value);
  const groups = buttons("groups");
  for (const item of groups) item.hidden = !sender.groups.includes(item.textContent);
  if (!sender.groups.includes(state.group)) {
    state.group = sender.groups[0];
    pressOne(groups, groups.find(item => item.textContent === state.group));
  }
  const s = sceneSettings();
  const mismatch = s.sendChannel !== s.receiveChannel;
  $("scene").classList.remove("lit");
  $("scene").classList.toggle("mismatch", mismatch);
  $("align").hidden = !mismatch;
  const lamp = state.models.find(m => m.id === s.lamp);
  text("senderName", sender.name);
  text("senderRole", sender.attachment ? "配模拟 S 卡口模块" : sender.role === "闪光灯" ? "主控闪光灯" : sender.role);
  text("lampName", lamp.name);
  text("lampRole", lamp.role);
  text("align", lamp.relay ? "把接收器调到同一频道" : "把闪光灯调到同一频道");
  text("senderChannel", "频道 " + s.sendChannel + " · " + s.group + " 组");
  text("lampChannel", "频道 " + s.receiveChannel + " · " + s.group + " 组");
  text("displayTrigger", s.group + " 组");
  text("displayPower", s.power);
  text("displayChannel", "频道 " + s.sendChannel);
  text("powerText", s.power);
  $("power").setAttribute("aria-valuetext", s.power);
  text("groupInfo", "调整 " + s.group + " 组" +
    (sender.groups.length < 5 ? " · 支持 A–" + sender.groups.at(-1) : ""));
  text("shotResult", mismatch ? "两边频道不同。可以先试闪，再把两边调到同一频道。" : "已在同一频道。按下「模拟试闪」查看结果。");
}

function resetScene() {
  $("sender").value = "x3pros";
  $("lamp").value = "ad200";
  $("power").value = "3";
  $("sendChannel").value = $("receiveChannel").value = "1";
  state.attempts = 0;
  state.group = "A";
  pressOne(buttons("groups"), buttons("groups")[0]);
  text("shots", "试闪 0 次");
  renderScene();
}

async function shoot() {
  const s = sceneSettings();
  const revision = state.sceneRevision;
  $("fire").disabled = true;
  $("scene").classList.remove("lit");
  text("shotResult", "正在模拟这一组的闪光…");
  try {
    const result = await request("/api/guide/simulate", s);
    if (revision !== state.sceneRevision) return;
    if (!result.simulated) throw new Error("未能确认模拟结果。");
    text("shots", "试闪 " + (++state.attempts) + " 次");
    if (result.relay) {
      text("shotResult", result.received ?
        s.group + " 组接收器已模拟收到信号。外接灯是否闪光需另行确认。" :
        "接收器没有收到信号。请把接收频道调到 " + s.sendChannel + "，再试一次。");
    } else if (result.fired) {
      $("scene").style.setProperty("--intensity", 0.35 + Number($("power").value) * 0.09);
      $("scene").classList.add("lit");
      text("shotResult", result.group + " 组已模拟闪光 · 功率 " + result.power + " · 频道 " + result.channel);
    } else {
      text("shotResult", s.sendChannel !== s.receiveChannel ? "灯没有闪。请把闪光灯调到频道 " + s.sendChannel + "，再试一次。" :
        "灯没有闪。请核对这组设备的设置。");
    }
  } catch (err) {
    if (revision === state.sceneRevision) text("shotResult", err.message);
  } finally {
    await wait(550);
    $("fire").disabled = false;
  }
}

async function init() {
  $("retryLoad").hidden = true;
  $("simTab").disabled = $("try").disabled = true;
  try {
    const result = await request("/api/guide/models");
    const sorted = result.models.sort((a, b) => a.name.localeCompare(b.name, "zh-CN", {numeric: true}));
    fillSelect($("sender"), sorted.filter(r => r.transmitter));
    fillSelect($("lamp"), sorted.filter(r => r.receiver));
    const rank = m => preferred.includes(m.id) ? preferred.indexOf(m.id) : preferred.length;
    state.models = sorted.sort((a, b) => rank(a) - rank(b));
    $("offline").hidden = !result.offline;
    for (const id of ["sendChannel", "receiveChannel"]) {
      $(id).replaceChildren(...Array.from({length: 32}, (_, i) => new Option("频道 " + (i + 1), i + 1)));
    }
    list();
    resetScene();
    $("simTab").disabled = $("try").disabled = false;
    chooseTab(params.get("view") === "practice", false);
  } catch (e) {
    text("count", "设备目录未能载入。请确认本机程序正在运行。");
    $("retryLoad").hidden = false;
  }
}

$("firmwareTab").onclick = () => chooseTab(false);
$("simTab").onclick = $("try").onclick = () => chooseTab(true);
$("advanced").onclick = event => { if (state.busy) event.preventDefault(); };
document.querySelector(".brand").onclick = event => { if (state.busy) event.preventDefault(); };
$("retryLoad").onclick = init;
$("query").oninput = list;
for (const button of buttons("categories")) {
  button.onclick = () => { pressOne(buttons("categories"), button); state.role = button.textContent; list(); };
}
$("changeDevice").onclick = () => step(1);
$("changeFile").onclick = () => prepareFromFile(state.mode === "file");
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
for (const id of ["sender", "lamp", "sendChannel", "receiveChannel"]) $(id).onchange = renderScene;
$("power").oninput = renderScene;
for (const button of buttons("groups")) button.onclick = () => {
  pressOne(buttons("groups"), button); state.group = button.textContent; renderScene();
};
$("align").onclick = () => { $("receiveChannel").value = $("sendChannel").value; renderScene(); };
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
