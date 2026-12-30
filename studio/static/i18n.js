// Chinese source messages are the stable keys for WebUI, desktop and Android.
// Translation is restricted to presentation. Device IDs, option values, commands,
// imported profiles and session state always stay in their original form.
(() => {
  "use strict";
  const key = "lumaflash-language";
  const root = document.documentElement;
  const catalog = window.LumaMessages;
  const desktop = window.LumaDesktop;
  const attributes = ["title", "aria-label", "aria-description", "aria-valuetext", "placeholder", "alt", "label"];
  const originals = new WeakMap();
  const han = /[\u3400-\u9fff]/;
  const valid = value => value === "en" || value === "zh";

  function resolve(saved, system) {
    if (valid(saved)) return saved;
    const tag = (system || "").trim();
    return !tag || /^zh(?:[-_]|$)/i.test(tag) ? "zh" : "en";
  }
  function savedChoice() {
    if (desktop) {
      // A restored page may predate a switch on a different Studio page.
      try { return sessionStorage.getItem(key) || desktop.saved; } catch { return desktop.saved; }
    }
    try {
      const choice = document.cookie.split(/;\s*/).find(c => c.startsWith(key + "="))?.split("=")[1];
      if (valid(choice)) return choice;
    } catch { /* Some WebViews disable cookies. */ }
    try { return localStorage.getItem(key); } catch { return null; }
  }
  function systemLanguage() {
    try { return desktop ? desktop.system : navigator.language; } catch { return ""; }
  }

  // A status often joins a model, count or hash to one or more translated labels.
  // Match the longest complete catalog entry first, including punctuation.
  const phrases = new Map();
  for (const source of Object.keys(catalog).sort((a, b) => b.length - a.length)) {
    if (!phrases.has(source[0])) phrases.set(source[0], []);
    phrases.get(source[0]).push(source);
  }
  function english(source) {
    if (Object.prototype.hasOwnProperty.call(catalog, source)) return catalog[source];
    if (!han.test(source)) return source;
    // User-supplied file names are data, even when they contain UI labels.
    if (/^[^\s·]+\.(bin|dfu|fri|zip|json|hex|fw)$/i.test(source)) return source;
    let result = "";
    for (let i = 0; i < source.length;) {
      const part = phrases.get(source[i])?.find(word => source.startsWith(word, i));
      if (!part) {
        result += source[i++];
        continue;
      }
      const label = catalog[part];
      if (/[\w)]$/.test(result) && /^\w/.test(label)) result += " ";
      result += label;
      i += part.length;
      if (/\w$/.test(label) && /\w/.test(source[i] || "")) result += " ";
    }
    return result.replace(/\b1 ((?:hardware )?(?:version|variant)|model|device|file|item|light)s\b/g, "1 $1");
  }

  let language = resolve(savedChoice(), systemLanguage());
  function render(node, attr = "") {
    const current = attr ? node.getAttribute(attr) : node.data;
    if (current == null) return;
    const fields = originals.get(node);
    const last = fields?.get(attr);
    const raw = last && last.output === current ? last.raw : current;
    if (!han.test(raw) && !Object.prototype.hasOwnProperty.call(catalog, raw)) {
      fields?.delete(attr);
      return;
    }
    const output = language === "en" ? english(raw) : raw;
    if (current === output) return;
    if (!fields) originals.set(node, new Map());
    originals.get(node).set(attr, {raw, output});
    if (attr) node.setAttribute(attr, output);
    else {
      const parent = node.parentElement;
      if (parent?.tagName === "OPTION" && !parent.hasAttribute("value")) parent.value = parent.value;
      node.data = output;
    }
  }
  function visit(node) {
    if (node.nodeType === Node.TEXT_NODE) {
      render(node);
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      if (node.matches('script,style,textarea,[translate="no"]')) return;
      for (const attr of attributes) if (node.hasAttribute(attr)) render(node, attr);
      for (let child = node.firstChild; child; child = child.nextSibling) visit(child);
    }
  }
  // Update in place, even during a flash or a simulation. Keep the source for
  // each individual text/attribute so switching back never needs a reverse map.
  const changes = new MutationObserver(records => {
    if (language !== "en") return;
    for (const record of records) {
      const target = record.target;
      if ((target.parentElement?.closest('[translate="no"],script,style,textarea')) ||
          target.matches?.('[translate="no"],script,style,textarea')) continue;
      if (record.type === "attributes") render(target, record.attributeName);
      else if (record.type === "characterData") render(target);
      else for (const node of record.addedNodes) visit(node);
    }
  });
  function apply(choice) {
    language = choice;
    root.lang = language === "zh" ? "zh-CN" : "en";
    changes.disconnect();
    visit(root);
    for (const button of document.querySelectorAll("[data-language]")) {
      button.textContent = language === "zh" ? "EN" : "中文";
      button.lang = language === "zh" ? "en" : "zh-CN";
      button.setAttribute("aria-label", language === "zh" ? "切换到英文" : catalog["切换到中文"]);
    }
    if (language === "en") changes.observe(root, {
      subtree:true, childList:true, characterData:true, attributeFilter:attributes
    });
  }
  let pending = Promise.resolve();
  document.addEventListener("click", event => {
    if (!event.target.closest("[data-language]")) return;
    const choice = language === "zh" ? "en" : "zh";
    if (desktop) {
      desktop.saved = choice;
      try { sessionStorage.setItem(key, choice); } catch {}
      pending = pending.then(() => fetch("/api/app/language", {
        method:"POST", keepalive:true, headers:{"Content-Type":"application/json", "X-LumaFlash-App":"language"},
        body:JSON.stringify({language:choice})
      })).catch(() => {});
    } else {
      try { document.cookie = key + "=" + choice + "; Path=/; Max-Age=31536000; SameSite=Strict"; } catch {}
    }
    try { localStorage.setItem(key, choice); } catch {}
    apply(choice);
  });
  root.lang = language === "en" ? "en" : "zh-CN";
  document.addEventListener("DOMContentLoaded", () => apply(language));
  window.addEventListener("pageshow", event => {
    if (event.persisted) apply(resolve(savedChoice(), systemLanguage()));
  });
  window.addEventListener("storage", event => {
    if (event.key !== key || !valid(event.newValue)) return;
    if (desktop) {
      desktop.saved = event.newValue;
      try { sessionStorage.setItem(key, event.newValue); } catch {}
    }
    apply(event.newValue);
  });
  window.LumaLanguage = {
    resolve, english,
    source: el => Array.from(el.childNodes, child => {
      const last = originals.get(child)?.get("");
      return last && last.output === child.textContent ? last.raw : child.textContent;
    }).join("")
  };
})();
