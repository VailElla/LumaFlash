/* LumaFlash advanced workspace. Its pages talk only to the local Studio API. */
const Bench = (() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const demo = params.get("mock") === "1";
  const desktop = params.has("desktop");
  const state = {rows:[], models:new Map(), chosen:new Set(), edits:new Map(), previews:new Map(),
    room:"workshop", stage:"select", busy:false, loaded:false};
  const pages = new Map();
  const subtitles = {
    workshop:"选择同一套设备，统一设置配对和增强选项。",
    catalog:"按当前设置核对机内入口、使用条件和原有功能的变化。",
    station:"导入文件或发送定制队列。先在虚拟设备演练，再单独确认真机写入。",
    sim:"搭建虚拟机位和灯组，检查屏幕、按键和无线帧。",
    lights:"管理常亮灯和 Type-C 引闪器。只有主动连接后才向设备发送操作。",
    history:"最近 20 次本机生成记录，可重新下载或加载到 USB 刷写台。",
    downloads:"查看本机已有的手机协同应用和 X3 USB 引闪固件。"
  };

  function el(tag, className = "", ...children) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.append(...children.filter(item => item !== null && item !== undefined));
    return node;
  }

  function button(title, fn, classes = "", glyph = "") {
    const b = el("button", classes, glyph ? Luma.icon(glyph) : null, title);
    b.type = "button";
    b.addEventListener("click", () => attempt(() => fn(b)));
    return b;
  }

  function link(title, path, classes = "action small") {
    const url = new URL(path, location.origin);
    if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) throw Error("无效的本机下载地址。");
    const a = el("a", classes, Luma.icon("download"), title);
    a.href = url.href;
    a.download = "";
    return a;
  }

  function input(type, value = "", label = "") {
    const field = el("input");
    field.type = type;
    field.value = value;
    field.autocomplete = "off";
    if (label) field.setAttribute("aria-label", label);
    return field;
  }

  function select(pairs, value, name) {
    const field = el("select");
    if (name) field.setAttribute("aria-label", name);
    for (const [id, label] of pairs) field.add(new Option(label, id));
    if (value != null) field.value = String(value);
    return field;
  }

  function checkbox(title, checked, onChange) {
    const field = input("checkbox");
    field.checked = checked;
    field.onchange = () => attempt(() => onChange(field.checked, field));
    return el("label", "check-line", field, title);
  }

  function fold(title, ...children) {
    return el("details", "fold", el("summary", "", title), ...children);
  }

  function stamp(text, style = "") { return el("span", "tag " + style, text); }
  function note(text, style = "") { return el("p", "notice " + style, text); }
  function hint(text) { return el("p", "hint", text); }
  function field(title, control) { return el("label", "field", title, control); }
  function row(id) { return state.rows.find(device => device.id === id); }
  function selected() { return [...state.chosen].map(row).filter(Boolean); }
  function bytes(count) {
    return count >= 1048576 ? (count / 1048576).toFixed(2) + " MiB" :
      count >= 1024 ? (count / 1024).toFixed(1) + " KiB" : (count || 0) + " B";
  }

  function saveFile(name, blob) {
    const url = URL.createObjectURL(blob);
    const a = el("a");
    a.href = url; a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  function pick(accept, fn) {
    const loader = input("file");
    loader.accept = accept;
    loader.onchange = () => {
      const file = loader.files?.[0];
      if (file) attempt(() => fn(file));
    };
    loader.click();
  }

  function dropping(node, fn) {
    node.ondragover = event => { event.preventDefault(); node.classList.add("drag"); };
    node.ondragleave = event => { if (!node.contains(event.relatedTarget)) node.classList.remove("drag"); };
    node.ondrop = event => {
      event.preventDefault();
      node.classList.remove("drag");
      if (event.dataTransfer.files.length !== 1) return fault("请一次选择一个文件。");
      attempt(() => fn(event.dataTransfer.files[0]));
    };
  }

  let toastTimer;
  function toast(message, hold = false) {
    clearTimeout(toastTimer);
    $("toast").hidden = !message;
    $("toast").textContent = message;
    if (!hold) toastTimer = setTimeout(() => { $("toast").hidden = true; }, 3600);
  }

  function fault(message) {
    const target = $("sheet").open ? $("sheetError") : $("fault");
    target.hidden = !message;
    if (!message) return;
    const close = button("", () => { target.hidden = true; }, "ghost icon-btn", "close");
    close.setAttribute("aria-label", "关闭提示");
    target.replaceChildren(el("span", "", message), close);
    target.scrollIntoView({block:"nearest"});
  }

  async function attempt(fn) {
    try { return await fn(); }
    catch (err) { fault(err.message || String(err)); }
  }

  // Lock both navigation and form controls while assembling a snapshot for a real operation.
  async function locked(label, fn) {
    if (state.busy) throw Error("请等上一次操作完成。");
    state.busy = true;
    const parts = [$("main"), document.querySelector(".rail")];
    for (const node of parts) node.inert = true;
    document.body.setAttribute("aria-busy", "true");
    fault("");
    toast(label, true);
    try { return await fn(); }
    finally {
      state.busy = false;
      for (const node of parts) node.inert = false;
      document.body.removeAttribute("aria-busy");
      if ($("toast").textContent === label) toast("");
    }
  }

  async function api(path, body, {method, file, binary} = {}) {
    if (!path.startsWith("/api/")) throw Error("需要本机 Studio 地址。");
    if (demo && !path.startsWith("/api/sim/") && !/^\/api\/(?:health|guide\/models|devices|key\/(?:validate|derive|random|random-ar)|options\/preview|app\/(?:ping|bye))$/.test(path)) {
      throw Error("演示模式不会执行此操作。请退出演示后重试。");
    }
    const init = {method:method || (body === undefined && !file ? "GET" : "POST"), cache:"no-store"};
    if (file) {
      init.headers = {"Content-Type":"application/octet-stream", "X-Filename":encodeURIComponent(file.name)};
      init.body = file;
    } else if (body !== undefined) {
      init.headers = {"Content-Type":"application/json"};
      init.body = JSON.stringify(body);
    }
    let res;
    try { res = await fetch(path, init); }
    catch { throw Error("与本机 Studio 的连接已断开，请检查程序是否正在运行。"); }
    if (binary && res.ok) return res.blob();
    let data;
    try { data = await res.json(); }
    catch { data = {ok:false, error:"服务返回的内容不完整，请重试。"}; }
    if (!res.ok || data.ok === false) {
      const err = Error(data.error || data.message || "本机操作未完成。");
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  // Each dialog has its own promise. Escape, close and cancel never count as consent.
  function modal(title, content, {accept, danger = false, check, wide = false, cancel = "取消"} = {}) {
    const dialog = $("sheet");
    if (dialog.open) throw Error("请先完成当前对话框。");
    $("sheetTitle").textContent = title;
    $("sheetBody").replaceChildren(...(Array.isArray(content) ? content : [content]));
    $("sheetActions").replaceChildren();
    $("sheetError").hidden = true;
    dialog.classList.toggle("wide", wide);
    const stop = () => dialog.close("dismiss");
    $("dismiss").onclick = stop;
    if (accept) {
      const okay = button(accept, () => {
        if (check && !check()) return;
        dialog.close("accept");
      }, danger ? "danger" : "primary");
      $("sheetActions").append(button(cancel, stop), okay);
    }
    dialog.returnValue = "";
    dialog.showModal();
    return new Promise(resolve => {
      dialog.onclose = () => {
        dialog.onclose = null;
        $("sheetBody").replaceChildren();
        $("sheetActions").replaceChildren();
        resolve(dialog.returnValue === "accept");
      };
    });
  }

  async function readRegistry() {
    const [registry, list] = await Promise.all([api("/api/devices"), api("/api/guide/models")]);
    state.models = new Map(list.models.map(model => [model.id, model]));
    state.rows = registry.devices.map(device => {
      const model = state.models.get(device.id);
      return {...device, family:model?.family || device.model, category:model?.category || device.kind};
    }).sort((a,b) => a.family.localeCompare(b.family, "zh-CN", {numeric:true}) || a.id.localeCompare(b.id));
    for (const id of state.chosen) if (!row(id)) state.chosen.delete(id);
  }

  function go(where) {
    if (!pages.has(where)) where = "workshop";
    if (state.busy || !state.loaded) return;
    if (location.hash.slice(1) === where) route();
    else location.hash = where;
  }

  let renderNumber = 0;
  async function route() {
    if (!state.loaded || state.busy) return;
    const requested = location.hash.slice(1) || params.get("view");
    const aliases = {flasher:"station", simulator:"sim", ble:"lights", features:"catalog", builds:"history"};
    const name = pages.has(requested) ? requested : aliases[requested] || "workshop";
    const current = ++renderNumber;
    if (state.room !== name) pages.get(state.room)?.leave?.();
    state.room = name;
    for (const node of document.querySelectorAll("[data-room]")) node.hidden = node.id !== name;
    for (const tab of $("tools").querySelectorAll("a")) {
      const active = tab.hash.slice(1) === name;
      if (active) {
        tab.setAttribute("aria-current", "page");
        $("place").textContent = $("title").textContent = LumaLanguage.source(tab);
        if (window.innerWidth <= 860) tab.scrollIntoView({block:"nearest", inline:"nearest"});
      } else tab.removeAttribute("aria-current");
    }
    $("intro").textContent = subtitles[name];
    $("actions").replaceChildren();
    fault("");
    window.scrollTo(0, 0);
    $("title").focus({preventScroll:true});
    try { await pages.get(name).show(() => current === renderNumber); }
    catch (err) { if (current === renderNumber) fault(err.message); }
  }

  async function boot() {
    $("demo").hidden = !demo;
    if (desktop) {
      for (const a of document.querySelectorAll('a[href^="/"]')) {
        const url = new URL(a.href);
        url.searchParams.set("desktop", "1"); a.href = url.href;
      }
      const ping = () => api("/api/app/ping").catch(() => {});
      ping();
      const timer = setInterval(ping, 5000);
      window.addEventListener("pagehide", () => { clearInterval(timer); navigator.sendBeacon("/api/app/bye"); });
    }
    try {
      const [health] = await Promise.all([api("/api/health"), readRegistry()]);
      $("connectionState").textContent = demo ? "离线演示" : state.rows.length + " 个硬件版本";
      $("version").textContent = "Studio " + health.version;
      for (const page of pages.values()) page.init?.();
      state.loaded = true;
      await route();
    } catch (err) {
      $("connectionState").textContent = "未就绪";
      fault(err.message);
      $("actions").replaceChildren(button("重新载入", () => location.reload(), "", "refresh"));
    }
  }

  document.querySelector('a.skip[href="#main"]').addEventListener("click", event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    // The hash names the current tool; a skip link must not change that route.
    event.preventDefault();
    $("main").focus();
  });
  window.addEventListener("hashchange", route);
  window.addEventListener("beforeunload", event => {
    if (!state.busy && !state.writing) return;
    event.preventDefault(); event.returnValue = "";
  });
  for (const type of ["drop","dragover"]) document.addEventListener(type, event => event.preventDefault());
  document.addEventListener("keydown", event => {
    if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey || state.busy ||
        document.querySelector("dialog[open]") || event.target.matches("input,textarea,select")) return;
    const found = [...$(state.room).querySelectorAll('input[type="search"]')].find(node => node.offsetWidth);
    if (found) { event.preventDefault(); found.focus(); }
  });
  document.addEventListener("DOMContentLoaded", boot, {once:true});

  return {$, state, demo, pages, el, button, link, input, select, checkbox, fold, stamp, note, hint, field,
    row, selected, bytes, saveFile, pick, dropping, toast, fault, attempt, locked, api, modal, readRegistry, go};
})();
