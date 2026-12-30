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
  $("nativeTtl").disabled = $("pairingPreset").disabled = $("privateKey").disabled = $("query").disabled = active;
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
  text("spaceName", practice ? "模拟引闪" : "刷写固件");
  $("writeStatus").hidden = practice || !$("writeStatus").textContent;
  text("pathName", practice ? "分组测试" : !$("step3").hidden ? "连接与刷写" :
    !$("step2").hidden ? "准备固件" : state.family || "设备目录");
  if (practice) showStudio();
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
    ["选择要刷写的设备", "按型号或卡口查找，选择要制作或刷写的固件。"],
    ["准备固件", "获取完整固件，或从本机导入或制作。"],
    ["连接与刷写", "连接设备并检查型号，确认后写入。"]
  ];
  text("heading", headings[index - 1][0]);
  text("subheading", headings[index - 1][1]);
  presentTarget(index);
  if (index === 1) decorateList();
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
    writeStatus("");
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
  $("writeStatus").hidden = !label || $("update").hidden;
  $("writeStatus").classList.toggle("real", real);
}

function icon(name) { return Luma.icon(name); }

function pressOne(items, selected) {
  for (const item of items) item.setAttribute("aria-pressed", String(item === selected));
}

function compact(value) {
  return value.normalize("NFKC").toLowerCase().replace(/[\s._()\-\/]+/g, "");
}

function describe(row) {
  if (row.singleContact) return "C / N / S / F / O 共用 · 手动同步 · G3 Legacy";
  const marker = row.board && !row.name.includes(row.board) ? row.board.replace(" " + row.version, "") : "";
  return [row.category, row.mount && row.mount + " 卡口", marker, row.generation, "版本 " + row.version].filter(Boolean).join(" · ");
}

let originalLookup = 0;

async function identifyOriginal(file) {
  const box = $("originalEvidence");
  const lookup = ++originalLookup;
  const report = (value, families = []) => {
    if (lookup !== originalLookup) return;
    box.textContent = value;
    box.hidden = false;
    const links = $("originalFamilies");
    links.replaceChildren();
    links.hidden = families.length === 0;
    for (const family of families) {
      const button = element("button", `查看 ${family} 的版本`, "small ghost");
      button.type = "button";
      button.onclick = () => {
        if (state.busy || $("step1").hidden || lookup !== originalLookup) return;
        $("query").value = "";
        state.role = "全部";
        pressOne(buttons("categories"), buttons("categories")[0]);
        state.family = family;
        list();
        $("results").firstElementChild?.focus();
      };
      links.append(button);
    }
  };
  if (file.size <= 0 || file.size > 16 * 1024 * 1024) {
    report("请选择不超过 16 MB 的固件文件。");
    return;
  }
  if (!globalThis.crypto?.subtle) {
    report("请在本机 LumaFlash 界面打开此功能。");
    return;
  }
  report("正在核对 LumaFlash 固件目录…");
  try {
    const data = await file.arrayBuffer();
    // Version lookup never uploads the file. This local hint cannot authorize
    // a write. The preparation and transfer paths check the entire image.
    const single = state.models.find(row => row.singleContact);
    const marker = single?.descriptor;
    if (marker && data.byteLength === marker.size) {
      const bytes = new Uint8Array(data);
      const hex = (pos, size) => Array.from(bytes.subarray(pos, pos + size),
        b => b.toString(16).padStart(2, "0")).join("");
      const pos = marker.offset + marker.header.length / 2;
      if (hex(marker.offset, pos - marker.offset) === marker.header ||
          hex(pos + 32, marker.end.length / 2) === marker.end) {
        const expected = bytes.slice(pos, pos + 32);
        bytes.fill(255, pos, pos + 32);
        const calculated = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
        if (!calculated.every((value, index) => value === expected[index])) {
          report("V100 单触点文件损坏，请重新获取完整文件。");
          return;
        }
        report("识别到 V100 单触点成品。请选择 V100 单触点，导入完整文件并校验。", [single.family]);
        return;
      }
    }
    const digest = await crypto.subtle.digest("SHA-256", data);
    const sha256 = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
    const result = await request("/api/guide/identify-original", {sha256});
    if (!result.matches.length) {
      report("该文件未匹配 LumaFlash 固件目录。可查本机以前的升级记录，或请设备售后确认版本。");
      return;
    }
    const boards = result.matches.map(row => [row.name, row.mount && row.mount + " 卡口", Luma.boardName(row),
      row.version, "(" + row.id + ")"].filter(Boolean).join(" · "));
    const title = boards.length === 1 ? "匹配 LumaFlash 目录登记项：" : "同一文件匹配多个 LumaFlash 目录登记项：";
    const families = [...new Set(result.matches.map(match =>
      state.models.find(row => row.id === match.id)?.family).filter(Boolean))];
    report(title + boards.join("；") + "。请对照机身核对型号和版本。", families);
  } catch (e) {
    report(e.message);
  }
}

const isMount = token => /^[cnsfolp]$/i.test(token);

function matches(row, query) {
  const term = compact(query);
  if (!term) return true;
  if (!Luma.matchesBoard(row, term)) return false;
  if (term.includes("z01") && !term.includes("无z01") && row.board === "候选 1") return false;
  const mounts = row.mount.split("/");
  const fields = [row.id, row.family, row.name, row.board, row.searchBoard, row.role, describe(row), LumaLanguage.english(describe(row))].map(compact);
  if (isMount(term)) return mounts.includes(term.toUpperCase());
  return fields.some(value => value.includes(term)) ||
    query.trim().replace(/候选\s+(?=\d)/g, "候选").split(/\s+/).every(word => {
      const token = compact(word);
      if (isMount(token)) return mounts.includes(token.toUpperCase());
      return fields.some(value => value.includes(token));
    });
}

const versionEvidenceHint = "可查本机以前的升级记录，也可请设备售后确认版本。";

const trialHint = "先按原文件摘要选择。若不匹配，重新进入升级模式，换用同型号、同协议、同卡口、同基版的另一候选，或恢复原固件。";

function versionHint(family, row) {
  let note = "";
  if (row?.singleContact) {
    note = row.standardHelp;
  } else if (family === "AD200 Pro") {
    const version = row ? `当前选项：${row.board}。` : "";
    note = version + "AD200 Pro 一代 G3 V1.60 有候选 1、候选 2。" + trialHint;
  } else if (family === "X2T") {
    note = "X2T-C 和 S 的 G3 Legacy V1.4 各有两个候选。C 口 G3 V2.0 和 N 口不同基版不可混用。" + trialHint;
  } else if (row?.id === "x3pron") {
    note = "完整固件会改写热靴。如需保留热靴，请在本机制作时关闭双芯片 TTL。";
  } else if (row?.board) {
    note = "请核对型号、卡口和升级协议，可按已有固件文件查版本。";
  }
  $("modelWarning").classList.toggle("warn", row?.id === "x3pron" || !!row?.singleContact);
  text("modelWarning", note);
  $("modelWarning").hidden = !note;
}

function list(mount = "") {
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
  // Like the Android picker, narrow a family without discarding the search
  // or automatically selecting a hardware revision.
  const filters = $("mountChoices");
  const versions = groups.get(state.family) || [];
  const mounts = [...new Set(versions.filter(row => !row.singleContact).map(row => row.mount))].sort();
  filters.hidden = mounts.length < 2 || mounts.includes("");
  filters.replaceChildren();
  if (!filters.hidden) {
    for (const name of ["", ...mounts]) {
      const button = element("button", name || "全部卡口");
      button.type = "button";
      button.dataset.mount = name;
      button.setAttribute("aria-pressed", String(name === mount));
      button.onclick = () => {
        list(name);
        filters.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
      };
      filters.append(button);
    }
    if (mount) groups.set(state.family, versions.filter(row => row.singleContact || row.mount === mount));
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
      const item = add(rows[0], family, rows[0].category);
      const note = item.querySelector("small");
      note.append(element("span", " · " + rows.length + " 个版本", "version-count"));
      if (mounts) note.append(element("span", mounts, "mount-list"));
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
  const choose = state.family === "V100" ? "选择单触点或品牌版" : "选择卡口和版本";
  $("results").setAttribute("aria-label", state.family ? choose : "选择型号");
  $("results").replaceChildren(results);
  decorateList();
  $("results").scrollTop = 0;
  text("count", (state.family ? state.family + " · " + choose : groups.size + " 个型号") + " · " + count + " 个版本");
}

function showPreparation() {
  prepareFromFile(true);
  $("automatic").hidden = state.libraryTargets != null && !state.libraryTargets.has(state.target.id);
  if (!$("automatic").hidden) {
    pressOne(buttons("sourceKind"), null);
    $("fileBox").hidden = true;
    state.mode = "auto";
  } else if (state.target.singleContact) {
    importProfile();
  }
}

function importProfile() {
  $("pairingPreset").value = "file-as-is";
  $("pairingPreset").onchange();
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
  text("standardHelp", row.standardHelp && !row.singleContact ? "标准固件 · " + row.standardHelp : "");
  $("standardHelp").hidden = !row.standardHelp || !!row.singleContact;
  $("make").hidden = !!row.singleContact;
  text("autoTip", row.singleContact ? "五款共用同一份完整固件。自定义配对值只在本机处理。" :
    "将按当前硬件版本获取固件。自定义配对值只在本机处理。");
  rememberTarget(row);
  $("ttlChoice").hidden = true;
  $("nativeTtl").checked = false;
  versionHint(row.family, row);
  if (suggested) {
    text("modelWarning", [officialFirmware.reminder, LumaLanguage.source($("modelWarning"))].filter(Boolean).join(" "));
    $("modelWarning").hidden = false;
  }
  $("local").hidden = !row.local;
  $("online").hidden = row.id === "x3pron";
  $("offline").hidden = !state.bundledTargets.has(row.id) || row.id === "x3pron";
  showPreparation();
}

function prepareFromFile(importing) {
  if (state.busy) return;
  const dual = state.mode === "local" ? $("nativeTtl").checked : state.target.dualTtlDefault;
  step(2);
  pressOne(buttons("sourceKind"), $(importing ? "file" : "make"));
  $("makeActions").hidden = importing;
  $("buildKeyHint").hidden = importing;
  state.panel = !importing && !!state.target.panel;
  $("ttlChoice").hidden = importing || state.target.id !== "x3pron";
  if (importing) {
    $("nativeTtl").checked = false;
    state.mode = "file";
    filePrompt("file");
  } else if (state.target.id === "x3pron") {
    $("nativeTtl").checked = dual;
    setMode($("local"));
  }
}

function filePrompt(mode, required) {
  const complete = mode === "file";
  const alternate = required && required.base_kind === "baseline";
  text("choose", complete ? "选择完整固件并校验" : "选择文件并制作固件");
  text("fileHeading", complete ? "导入 " + state.target.name + " 完整固件" : alternate ? "选择对应的增强版文件" : "选择对应版本的设备固件");
  text("fileTip", complete && state.target.singleContact ?
    "可直接导入单触点 .bin，无需在线目录。校验仅确认文件完整，请使用可信来源。要恢复，请导入这台灯之前可用的完整文件。" :
    complete ? "请选择与设备匹配的完整固件。导入只校验已有文件，不会改变版本。" :
    mode === "local" && state.target.continuous ? state.target.continuous :
    mode === "local" ? "请选择你有权使用的对应版本固件，下方为本机存储名，无需改名。制作时会使用这版程序里的改动，可能与已发布的更新包不同。" :
    alternate ? "这个型号需要指定的增强版本作为输入，普通设备固件不能代替。" :
    "更新包只包含改动部分。请选择你有权使用的对应版本固件，解压后按内容核验，无需改为下方存储名。");
  const name = complete ? "" : (alternate ? required.base_size + " 字节" : state.target.base);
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
  if (state.target.id === "x3pron" && state.mode === "local") body.nativeTtl = $("nativeTtl").checked;
  const payload = officialFirmware.request(body);
  show(file ? "正在本机校验和准备固件…" : state.mode === "auto" ? "正在获取并校验对应版本，请稍候…" : state.mode === "online" ? "正在获取更新…" : "正在检查离线更新包…");
  if (file) {
    payload.data = await binary(file);
    payload.filename = file.name;
  }
  const data = await request("/api/guide/prepare", payload);
  show("");
  if (data.required) {
    state.revision = data.required.revision || "";
    filePrompt(state.mode, data.required);
    return;
  }
  if (data.pairingProfile !== payload.pairingProfile) throw new Error("准备结果的配对配置不符，请重新准备固件。");
  state.file = data;
  text("firmwareName", data.name);
  text("fileStatus", ["文件校验通过", officialFirmware.profileLabel(data.pairingProfile),
    (data.size / 1048576).toFixed(2) + " MB", data.offline && "离线"].filter(Boolean).join(" · "));
  text("panelInfo", data.standardHelp || "");
  $("panelInfo").hidden = !data.standardHelp;
  step(3);
}

function selection() {
  return { id: state.target.id, token: state.file.token, pairingProfile: state.file.pairingProfile };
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
  const started = performance.now();
  const data = await request("/api/guide/connect", selection());
  state.connection = data;
  show("");
  const family = state.file.singleContact || state.target.singleContact;
  text("connectionTitle", family ? "已连接 G3 Legacy" : data.manual ? "已连接，请手动核对机身" : "设备型号已匹配");
  text("connectionTip", family ? "连接信息仅供参考。请确认文件来源并准备好恢复文件，是否写入由你决定。" :
    data.manual && Luma.hasAlternate(state.target.id) ?
    "请核对型号、卡口和升级协议。" + trialHint :
    data.manual ? ("这台设备未报告完整的型号或硬件版本，请核对型号、卡口和本机适用的固件版本。" + versionEvidenceHint) :
    "请再次核对机身型号和版本。两分钟内未确认，需要重新检查连接。");
  $("connected").hidden = false;
  startProofClock(data, started);
  $("connected").scrollIntoView({block: "nearest"});
}

function review() {
  if (!state.connection || state.busy) return;
  $("agreement").checked = false;
  $("commit").disabled = true;
  text("confirmName", state.target.name + " · " + describe(state.target));
  const filename = element("span", state.file.filename);
  filename.translate = false;
  const label = [state.file.name, officialFirmware.profileLabel(state.file.pairingProfile)].filter(Boolean).join(" · ");
  $("confirmFirmware").replaceChildren(label, label ? " · " : "", filename);
  text("confirmCopy", state.file.singleContact || state.target.singleContact ?
    "我已了解离线验证范围和恢复方式，确认把所选文件写入当前设备。" :
    state.connection.manual && Luma.hasAlternate(state.target.id) ?
    "我已核对型号、卡口和升级协议，确认写入上方所选版本。" :
    state.connection.manual ?
    "我已核对机身型号、卡口及硬件版本，确认文件匹配。" :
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
          show("模拟刷写通过，未写入设备。", "要写入固件，请连接设备并点「检查设备连接」。");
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

// Only registry IDs are remembered. Picking a recent item always goes through the board chooser.
const recentKey = 'lumaflash:recent-models';
function recentModels() {
  try {
    const ids = JSON.parse(localStorage.getItem(recentKey));
    return Array.isArray(ids) ? ids.map(id => state.models.find(m => m.id === id)).filter(Boolean).slice(0, 4) : [];
  } catch { return []; }
}

function rememberTarget(row) {
  try {
    const ids = [row.id, ...recentModels().filter(m => m.family !== row.family).map(m => m.id)];
    localStorage.setItem(recentKey, JSON.stringify(ids.slice(0, 4)));
  } catch { /* Recent models are optional in a private window. */ }
}

function decorateList() {
  const filtered = Boolean($("query").value.trim()) || state.role !== "全部";
  $("resetFilters").hidden = !filtered;
  const strip = $("recents");
  const recent = recentModels();
  strip.hidden = Boolean(filtered || state.family || !recent.length);
  if (!strip.hidden) {
    strip.replaceChildren();
    const label = document.createElement("span");
    label.textContent = "最近选择";
    strip.append(label);
    for (const row of recent) {
      const button = document.createElement("button");
      button.className = "small";
      button.textContent = row.family;
      button.onclick = () => buttons("results").find(item => item.dataset.family === row.family)?.click();
      strip.append(button);
    }
    const clear = document.createElement("button");
    clear.className = "ghost small";
    clear.textContent = "清除记录";
    clear.onclick = () => {
      try { localStorage.removeItem(recentKey); } catch { /* Optional. */ }
      strip.hidden = true;
    };
    strip.append(clear);
  }
  $("results").classList.toggle("versions", Boolean(state.family));
  for (const button of buttons("results")) {
    const row = state.models.find(m => button.dataset.device ? m.id === button.dataset.device : m.family === button.dataset.family);
    if (!row) continue;
    if (button.querySelector(".instrument")) continue;
    const picture = Luma.instrument(row.family, row.category);
    const former = button.querySelector(".item-icon");
    if (former) former.replaceWith(picture);
    else button.prepend(picture);
    if (!button.querySelector("svg:not(.instrument)")) button.append(Luma.icon("chevron"));
  }
  text("pathName", state.family || "设备目录");
}

function presentTarget(index) {
  text("pathName", index === 1 ? (state.family || "设备目录") : index === 2 ? "准备固件" : "连接与刷写");
  if (index === 1) return;
  const row = state.target;
  const box = $(index === 2 ? "chosen" : "checkedTarget");
  const model = document.createElement("strong");
  model.textContent = row.name;
  const version = document.createElement("span");
  version.textContent = [row.mount && row.mount + " 卡口", row.board, row.version].filter(Boolean).join(" · ");
  const format = document.createElement("code");
  format.textContent = row.generation;
  box.replaceChildren(Luma.instrument(row.family, row.category), model, version, format);
  if (index === 3) {
    text("checkedName", state.file.filename);
    text("checkedDigest", state.file.digest);
    text("confirmDigest", state.file.digest);
  }
}

// The server also expires this one-time proof in two minutes. Don't let a stale review look usable.
let proofTimer;
function startProofClock(result, started) {
  clearInterval(proofTimer);
  const update = () => {
    if (state.connection !== result) {
      clearInterval(proofTimer);
      return;
    }
    const seconds = Math.max(0, Math.ceil(120 - (performance.now() - started) / 1000));
    text("confirmClock", "连接确认还剩 " + seconds + " 秒");
    if (!seconds) {
      clearInterval(proofTimer);
      state.connection = null;
      $("connected").hidden = true;
      $("agreement").checked = false;
      $("confirm").close();
      show("连接检查已过期，请重新检查设备。");
    }
  };
  proofTimer = setInterval(update, 1000);
  update();
}

$("resetFilters").onclick = () => {
  $("query").value = "";
  buttons("categories")[0].click();
  $("query").focus();
};
document.addEventListener("keydown", event => {
  if (state.busy || $("step1").hidden || $("update").hidden || document.querySelector("dialog[open]") ||
      event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.key === "/" && !event.target.matches("input,textarea,select")) {
    event.preventDefault();
    $("query").focus();
  }
  if (event.key === "Enter" && event.target === $("query") && buttons("results").length === 1) {
    event.preventDefault();
    buttons("results")[0].click();
  }
  if (event.key === "Escape" && state.family) $("families").click();
});


async function init() {
  $("retryLoad").hidden = true;
  $("simTab").disabled = true;
  try {
    const result = await request("/api/guide/models");
    const sorted = result.models.map(row => ({...row, searchBoard: row.board, board: Luma.boardName(row)})).sort((a, b) => a.name.localeCompare(b.name, "zh-CN", {numeric: true}));
    rig.catalog = sorted.slice();
    if (result.v100Single) sorted.push({...result.v100Single, searchBoard: ""});
    const rank = m => preferred.includes(m.id) ? preferred.indexOf(m.id) : preferred.length;
    state.models = sorted.sort((a, b) => rank(a) - rank(b));
    state.bundledTargets = new Set(result.bundledTargets);
    state.libraryTargets = result.libraryTargets == null ? null : new Set(result.libraryTargets);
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
$("identifyOriginal").onclick = () => { if (!state.busy) $("originalReference").click(); };
$("originalReference").onchange = () => {
  const file = $("originalReference").files[0];
  $("originalReference").value = "";
  if (file && !state.busy) identifyOriginal(file);
};
$("families").onclick = () => {
  const last = state.family;
  state.family = "";
  list();
  buttons("results").find(b => b.dataset.family === last)?.focus();
};
$("auto").onclick = () => {
    if (state.busy) return;
    step(2);
    pressOne(buttons("sourceKind"), null);
    $("buildKeyHint").hidden = $("ttlChoice").hidden = $("makeActions").hidden = true;
    state.mode = "auto";
    state.panel = !!state.target.panel;
    perform(() => prepare(null));
};
for (const button of buttons("categories")) {
  button.onclick = () => { pressOne(buttons("categories"), button); state.role = LumaLanguage.source(button); state.family = ""; list(); };
}
$("changeDevice").onclick = () => {
  const previous = state.target?.id;
  step(1);
  buttons("results").find(button => button.dataset.device === previous)?.focus();
};
$("changeFile").onclick = () => {
  if (state.busy) return;
  const mode = state.mode;
  if (mode === "auto") return showPreparation();
  prepareFromFile(mode === "file");
  if (mode === "local" && !$("local").hidden) {
    // Keep the chosen local path, but require a fresh file and full validation.
    if (state.mode !== "local") setMode($("local"));
    $("choose").focus({preventScroll: true});
  }
};
$("make").onclick = () => prepareFromFile(false);
$("file").onclick = () => {
  if (state.target.singleContact) importProfile();
  prepareFromFile(true);
};
for (const button of document.querySelectorAll(".pick")) button.onclick = () => setMode(button);
$("choose").onclick = () => {
  if (state.busy || !state.target || $("fileBox").hidden) return;
  try {
    officialFirmware.request({mode: state.mode});
  } catch (error) {
    show(error.message, "", error.detail, true);
    $("pairingPreset").focus();
    return;
  }
  show("");
  $("localFile").click();
};
for (const eventName of ["dragover", "drop"]) {
  document.addEventListener(eventName, event => {
    if (!event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault(); // Never navigate the desktop app away from an active operation.
    if (state.busy || $("step2").hidden || $("update").hidden || $("fileBox").hidden ||
        !$("fileBox").contains(event.target) || document.querySelector("dialog[open]")) return;
    $("fileBox").classList.toggle("drag", eventName === "dragover");
    if (eventName === "drop") {
      const files = event.dataTransfer.files;
      if (files.length !== 1) return show("请一次拖入一个固件文件。", "", "", true);
      perform(() => prepare(files[0]));
    }
  });
}
$("fileBox").ondragleave = event => {
  if (!$("fileBox").contains(event.relatedTarget)) $("fileBox").classList.remove("drag");
};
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
// The local catalog can finish before practice.js has defined the shared rig.
document.addEventListener("DOMContentLoaded", init, {once:true});
