// Load before the stylesheets. Desktop launches on a different loopback port
// each time, so keep this non-sensitive preference in a host-only cookie.
(() => {
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const monochrome = matchMedia("(forced-colors: active)");
  const key = "lumaflash-appearance";
  let choice = "auto";
  function restore() {
    try {
      const saved = document.cookie.split("; ").find(item => item.startsWith(key + "="));
      choice = saved?.split("=")[1] || localStorage.getItem(key);
    } catch { /* Private browsing can disable storage. */ }
    if (!["light", "dark"].includes(choice)) choice = "auto";
    apply();
  }
  function apply() {
    root.dataset.theme = choice === "auto" ? (system.matches ? "dark" : "light") : choice;
    const icon = monochrome.matches ? "/static/favicon-mono.svg"
      : root.dataset.theme === "dark" ? "/static/favicon-dark.svg" : "/favicon.svg";
    document.querySelector('link[rel="icon"][type="image/svg+xml"]')?.setAttribute("href", icon);
    document.querySelector(".brand .logo")?.setAttribute("src", icon);
    for (const picker of document.querySelectorAll("[data-appearance]")) picker.value = choice;
  }
  restore();
  monochrome.addEventListener("change", apply);
  system.addEventListener("change", apply);
  window.addEventListener("pageshow", restore);
  window.addEventListener("storage", event => { if (event.key === key) restore(); });
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelector("[data-appearance-slot]")?.replaceWith(document.querySelector(".appearance").cloneNode(true));
    apply();
    document.addEventListener("change", event => {
      if (!event.target.matches("[data-appearance]")) return;
      choice = event.target.value;
      apply();
      try { document.cookie = key + "=" + choice + "; Path=/; Max-Age=31536000; SameSite=Strict"; }
      catch { /* Fall back to this origin. */ }
      try { localStorage.setItem(key, choice); } catch { /* Session only. */ }
    });
  });
})();
