"use strict";

(() => {
  if (new URLSearchParams(location.search).get("desktop") !== "1") return;
  const el = id => document.getElementById(id);
  const toggle = el("appVersion"), panel = el("appUpdate"), action = el("appUpdateAction");
  let shown = "", refresh = false, timer, retried = false;
  const open = value => {
    panel.hidden = !value;
    toggle.setAttribute("aria-expanded", String(value));
  };
  toggle.onclick = () => {
    open(panel.hidden);
    if (!panel.hidden) panel.scrollIntoView({block:"nearest"});
  };
  el("appUpdateHide").onclick = () => { open(false); toggle.focus(); };

  function render(data) {
    if (!data.enabled) return;
    const ready = data.state === "ready";
    const working = ["checking", "downloading"].includes(data.state);
    const limited = data.state === "limited" && data.retrySeconds > 0;
    toggle.hidden = false;
    toggle.toggleAttribute("data-ready", ready);
    toggle.textContent = ready ? "新版已就绪" : "应用更新";
    el("clientVersion").textContent = Luma.displayVersion(data.current);
    el("appUpdateTitle").textContent = "LumaFlash " + Luma.displayVersion(data.current) + (ready ? " → " + Luma.displayVersion(data.version) : "");
    el("appUpdateMessage").textContent = ready
      ? (data.hot ? "界面包已验证。刷新会清除本页未保存的选择，也可以下次打开时生效。"
        : "新版已验证，下次打开应用时自动使用。请等刷写完成后再退出。")
      : ({checking: "正在检查应用版本…", downloading: "正在后台下载并验证新版…",
          limited: limited ? "GitHub 暂时限制了检查次数，请稍后再试。" : "可以重新检查应用更新。",
          failed: "暂时无法获取或验证更新，当前版本可继续使用。",
          current: "当前没有适用的新版本。"}[data.state] || "启动时自动检查并下载已签名的新版。");
    refresh = ready && data.hot;
    action.hidden = ready && !data.hot;
    action.disabled = working || limited;
    action.textContent = refresh ? "刷新界面" : "检查更新";
    if (ready && shown !== data.version) {
      shown = data.version;
      open(true);
    }
    if (working) timer = setTimeout(() => update(), 1500);
    if (limited) {
      const delay = Math.min(data.retrySeconds, 86400);
      timer = setTimeout(() => {
        if (retried || delay < data.retrySeconds) update();
        else { retried = true; update("/check"); }
      }, delay * 1000);
    }
  }

  async function update(operation = "") {
    clearTimeout(timer);
    try {
      const response = await fetch("/api/app/update" + operation, !operation ? {cache: "no-store"} : {
        method: "POST", headers: {"X-LumaFlash-App": "update"}
      });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || "更新暂不可用。");
      if (operation === "/refresh") location.reload();
      else render(data);
    } catch (error) {
      el("appUpdateMessage").textContent = error.message;
      action.disabled = false;
      refresh = false;
      action.textContent = "重新检查";
    }
  }
  action.onclick = () => {
    if (refresh && (state.busy || state.writing)) {
      el("appUpdateMessage").textContent = "请等当前操作完成后再刷新界面。";
      return;
    }
    action.disabled = true;
    update(refresh ? "/refresh" : "/check");
  };
  update();
})();
