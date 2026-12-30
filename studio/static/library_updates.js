/* Firmware stays selected by version. A new library only affects future selections. */
"use strict";

(() => {
  const toggle = $("libraryToggle"), panel = $("libraryPanel"), action = $("libraryAction");
  let ready = false, working = false, timer;
  function open(value) {
    panel.hidden = !value;
    toggle.setAttribute("aria-expanded", String(value));
  }
  toggle.onclick = () => open(panel.hidden);

  function render(data) {
    if (!data.enabled) return;
    toggle.hidden = false;
    working = ["checking", "downloading", "verifying"].includes(data.state);
    ready = data.state === "ready";
    const size = (data.size / 1048576).toFixed(2) + " MB";
    text("libraryToggle", ready ? "固件更新已就绪" : "离线固件库 · " + Luma.displayVersion(data.current));
    text("libraryTitle", data.images + " 份完整固件 · " + Luma.displayVersion(data.current) + (ready ? " → " + Luma.displayVersion(data.version) : ""));
    text("fullTitle", "使用离线固件");
    text("autoTip", "固件库 " + Luma.displayVersion(data.current) + " · 无需联网或提供底包。自定义配对值只在本机处理。");
    text("libraryMessage", ({
      checking: "正在检查新版固件库…",
      downloading: "正在下载增量包 · " + size,
      verifying: "正在校验固件和配对数据…",
      ready: "更新已验证。切换仅影响之后准备的固件，已选文件保持不变。",
      current: "可离线选机、设置 KEY 和模拟刷写。",
      upgrade: "新固件需要新版应用，请先检查应用更新。",
      failed: data.retrySeconds > 0 ? "检查次数已达上限，请稍后再试。" :
        "无法获取或验证更新。当前固件库仍可离线使用。"
    })[data.state] || "可离线使用。联网后可检查并下载增量更新。");
    action.disabled = working || data.retrySeconds > 0;
    action.textContent = ready ? "启用新固件库" : "检查更新";
    if (working || data.retrySeconds > 0) timer = setTimeout(() => update(), working ? 1200 : 60000);
  }

  async function update(op = "") {
    clearTimeout(timer);
    try {
      const response = await fetch("/api/library" + op, op ? {
        method: "POST", headers: {"X-LumaFlash-App": "update"}
      } : {cache: "no-store"});
      const data = await response.json();
      if (!response.ok || !data.ok) throw Error(data.error || "固件库暂不可用。");
      render(data);
    } catch (error) {
      toggle.hidden = false;
      text("libraryMessage", error.message);
      working = false;
      action.disabled = false;
      if (op) timer = setTimeout(() => update(), 3000);
    }
  }
  action.onclick = () => {
    if (working || state.busy || state.writing) return;
    working = true;
    action.disabled = true;
    update(ready ? "/activate" : "/check");
  };
  update();
})();
