/* Shared by the guide, the practice room and the advanced workbench. No network assets. */
(() => {
  'use strict';
  const NS = 'http://www.w3.org/2000/svg';
  const strokes = {
    star: 'M12 3l2.8 5.8 6.4.9-4.6 4.5 1.1 6.3-5.7-3-5.7 3 1.1-6.3-4.6-4.5 6.4-.9z',
    expand: 'M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5',
    power: 'M12 2v10M6 5.7a9 9 0 1 0 12 0',
    home: 'M3 10.5 12 3l9 7.5V21h-6v-7H9v7H3z',
    battery: 'M2 6h17v12H2zM22 10v4M6 10v4m4-4v4m4-4v4',
    settings: 'M10 3h4l1 3 2 1 3-1 2 4-2 2v1l2 2-2 4-3-1-2 1-1 3h-4l-1-3-2-1-3 1-2-4 2-2v-1l-2-2 2-4 3 1 2-1ZM15 12.5a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
    bolt: 'M14 2 4 14h7l-1 8 10-12h-7z',
    device: 'M6 9V4h12v5H6Zm2 0v9h8V9M10 21h4m-3-8h2',
    bulb: 'M8 16c0-3-3-3-3-8a7 7 0 0 1 14 0c0 5-3 5-3 8zM9 19h6m-5 3h4',
    radio: 'M8 8a6 6 0 0 0 0 8m8 0a6 6 0 0 0 0-8M5 5a10 10 0 0 0 0 14m14 0a10 10 0 0 0 0-14M14 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z',
    search: 'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6',
    arrow: 'M4 12h16m-7-7 7 7-7 7', chevron: 'm9 6 6 6-6 6', down: 'm6 9 6 6 6-6',
    back: 'M20 12H4m7-7-7 7 7 7', check: 'm4 12 5 5L20 6', close: 'm6 6 12 12M18 6 6 18',
    tools: 'M3 7h4m4 0h10M3 17h10m4 0h4M7 4h4v6H7zm6 10h4v6h-4z',
    usb: 'M12 21V3m-3 3 3-3 3 3m-3 9-6-3V9m6 9 6-3v-3m-1-2h2v2h-2zM7 8a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z',
    box: 'm3 7 9-5 9 5v10l-9 5-9-5zm0 0 9 5 9-5m-9 5v10m-4-17 9 5',
    book: 'M12 6c-2-2-6-2-10-2v15c4 0 8 0 10 2 2-2 6-2 10-2V4c-4 0-8 0-10 2Zm0 0v15',
    history: 'M3 12a9 9 0 1 0 3-7L3 8m0-5v5h5m4-1v6l4 2',
    download: 'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
    folder: 'M2 19V5h7l2 3h11v11H2Zm1-8h18',
    file: 'M5 2h9l5 5v15H5ZM14 2v6h5M9 12h6m-6 4h4',
    plus: 'M4 12h16M12 4v16', remove: 'M4 12h16', menu: 'M3 6h18M3 12h18M3 18h18',
    play: 'M6 4v16l14-8z', stop: 'M5 5h14v14H5z', target: 'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6m13-3a4 4 0 1 0-8 0 4 4 0 0 0 8 0Z',
    refresh: 'M4 9a8 8 0 0 1 14-3l2 3m0-6v6h-6m6 6a8 8 0 0 1-14 3l-2-3m0 6v-6h6',
    help: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM9 9a3 3 0 1 1 5 2c-1 1-2 1-2 3m0 3v.1',
    copy: 'M9 8h11v13H9zM5 16H3V3h12v2', info: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM12 11v6m0-10v.3',
    stack: 'm2 7 10-5 10 5-10 5zm0 5 10 5 10-5M2 17l10 5 10-5',
    key: 'M20 9a6 6 0 1 0-11 3L3 18v3h4v-3h3l3-3a6 6 0 0 0 7-6Zm-4-2v1'
  };

  function svg(name, attrs) {
    const el = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    return el;
  }

  const symbols = svg('svg', { 'aria-hidden': 'true', width: 0, height: 0, class: 'symbols' });
  for (const [id, d] of Object.entries(strokes)) {
    const symbol = svg('symbol', { id: 'lf-' + id, viewBox: '0 0 24 24' });
    symbol.append(svg('path', { d, fill: 'none', stroke: 'currentColor',
      'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'stroke-width': '1.8' }));
    symbols.append(symbol);
  }
  document.body.prepend(symbols);

  function icon(name) {
    const el = svg('svg', { 'aria-hidden': 'true', viewBox: '0 0 24 24', class: 'ico' });
    el.append(svg('use', { href: '#lf-' + name }));
    return el;
  }

  // Original equipment pictograms. Group silhouettes distinguish the bodies before choosing a mount.
  function instrument(family, category) {
    const el = svg('svg', { 'aria-hidden': 'true', viewBox: '0 0 64 64', class: 'instrument' });
    const dark = '#202a35', mid = '#425060', edge = '#75808a', glass = '#d1e4e3', light = '#f8faf8', lamp = '#ff7445';
    const rect = (x,y,width,height,fill=dark,rx=2) => el.append(svg('rect', { x,y,width,height,rx,fill }));
    const dot = (cx,cy,r,fill=dark) => el.append(svg('circle', { cx,cy,r,fill }));
    const grille = (x,y,n,h) => { for(let i=0;i<n;i++) rect(x+i*3,y,1,h,edge,0.5); };
    const foot = () => { rect(25,49,14,7,mid); rect(22,54,20,3,dark,1); };
    const screen = (x,y,w,h) => {
      rect(x,y,w,h,glass,1);
      rect(x+2,y+2,w-5,2,mid,0.5);
      rect(x+2,y+6,w/2,1,edge,0.5);
      rect(x+2,y+9,w-6,1,edge,0.5);
    };
    if (/^X/.test(family)) {
      foot();
      if (/^X3|^XPro/.test(family)) {
        const pro = /^XPro/.test(family);
        rect(pro?10:14,pro?9:14,pro?44:36,pro?43:38,dark,6);
        rect(49,23,4,12,mid);
        screen(18,pro?13:18,28,21);
        for(let i=0;i<4;i++) rect(20+i*6,pro?31:36,4,1,mid,0.5);
        dot(33,45,5,edge); dot(33,45,3,dark);
        rect(19,43,5,3,lamp); rect(41,43,5,3,edge);
        if (pro) for(let i=0;i<5;i++) dot(14,15+i*5,1.5,edge);
      } else {
        rect(21,12,22,8,mid); rect(18,13,28,3,dark);
        rect(6,19,52,31,dark,5); rect(8,21,48,3,mid,1);
        if (/^XR|X1R/.test(family)) {
          grille(13,28,6,15); rect(36,31,14,9,mid); dot(47,27,1.5,lamp);
        } else {
          screen(12,29,24,15); dot(46,36,7,edge); dot(46,36,5,mid); dot(46,36,2,dark);
          rect(13,23,6,2,lamp);
        }
      }
    } else if (category === '独立闪光灯' || /^AD(?!360)|^P2400/.test(family)) {
      if (/^AD200|P2400|AD1200/.test(family)) {
        rect(18,6,28,52,dark,4); rect(20,8,24,15,mid); grille(23,11,7,9);
        rect(18,25,28,2,lamp,0); screen(23,33,18,12); dot(36,51,4,edge); dot(36,51,2,dark);
        rect(23,49,6,3,mid);
      } else {
        rect(24,40,17,11,mid); rect(28,47,9,10,dark); dot(40,49,4,dark);
        rect(5,14,13,32,mid,3); rect(8,12,5,36,dark); rect(13,15,43,30,dark,5);
        rect(15,16,39,4,mid); grille(20,24,5,15); rect(16,15,2,30,lamp,0);
        rect(39,23,14,17,mid); rect(42,25,8,6,glass,1); dot(46,36,2,edge); rect(56,21,3,18,mid);
      }
    } else if (/^Lux/.test(family)) {
      foot();rect(24,22,16,30,dark);dot(32,25,21,mid);dot(32,25,18,glass);dot(32,25,13,light);
      dot(32,25,7,dark);dot(32,25,4,lamp);
    } else if (/^iT/.test(family)) {
      foot();rect(14,13,36,38,dark,6);rect(16,14,32,14,mid);rect(19,16,26,9,glass);
      grille(22,17,7,7);rect(14,30,36,2,lamp,0);rect(20,35,24,10,mid);dot(32,40,3,edge);
    } else {
      foot();rect(20,24,24,28,dark,4);rect(23,37,18,10,mid);rect(24,32,16,2,lamp);
      if (/^V1/.test(family)) {
        dot(32,19,16,dark);dot(32,19,13,edge);dot(32,19,11,glass);dot(32,19,7,light);
      } else {
        rect(12,7,40,22,dark,4);rect(15,10,34,14,glass);grille(18,12,10,10);
        rect(15,25,34,2,mid,1);
      }
    }
    return el;
  }

  function decorate(root = document) {
    for (const el of root.querySelectorAll('[data-glyph]')) {
      if (!el.querySelector(':scope > svg')) el.prepend(icon(el.dataset.glyph));
    }
  }
  for (const link of document.querySelectorAll('.brand')) {
    const mark = svg('svg', { viewBox: '0 0 40 40', 'aria-hidden': 'true', class:'logo' });
    mark.append(svg('path', { d:'M15 3H26L14 24H3ZM26 15H37L25 36H14Z', fill:'#ff7546' }),
      svg('path', { d:'M3 28H12L7 36H0Z', fill:'#ffb690' }));
    link.prepend(mark);
  }
  for (const button of document.querySelectorAll('[data-help]')) {
    button.addEventListener('click', () => document.getElementById(button.dataset.help).showModal());
  }
  decorate();
  // Keep the signed catalog identity intact. These are names for display only.
  function boardName(row) {
    if (row.id === "ad200") return "普通版";
    if (row.id === "ad200a") return "Version A 版";
    if (["x2tc_v1", "x2ts_v1", "x2tn"].includes(row.id)) return "标准版";
    return row.identity?.board ?? row.board;
  }

  function matchesBoard(row, query) {
    // The old "无 Version A 贴纸" alias must not match a search for Version A.
    if (row.id !== "ad200" && row.id !== "ad200a") return true;
    const term = query.toLowerCase().replace(/[\s._-]+/g, "");
    if (!term.includes("versiona")) return true;
    return (row.id === "ad200") === /(?:无|没有)versiona/.test(term);
  }

  function hasAlternate(id) {
    return ["ad200", "ad200a", "x2ts", "x2ts_v1", "x2tc_v1", "x2tc_z01", "x2tn", "x2tn_z01"].includes(id);
  }

  window.Luma = {icon, instrument, decorate, boardName, matchesBoard, hasAlternate};
})();

// A single interface preference follows the user between guide, practice and advanced pages.
// Preview size is separate, so a large LCD never forces a smaller text size.
(() => {
  "use strict";
  const root = document.documentElement;
  const percentages = [75,80,85,90,95,100,105,110,115,120,125,135,150];
  const menus = document.querySelectorAll("[data-ui-scale]");
  const preview = document.getElementById("previewSize");
  const read = (key, fallback) => {
    try { return localStorage.getItem("lumaflash:" + key) || fallback; }
    catch { return fallback; }
  };
  const save = (key, value) => {
    try { localStorage.setItem("lumaflash:" + key, value); } catch { /* Session only. */ }
  };
  let zoom = 1;
  function resize() {
    const width = window.innerWidth / zoom;
    root.style.setProperty("--work-height",window.innerHeight / zoom + "px");
    root.style.setProperty("--work-width",width + "px");
    root.classList.toggle("narrow-ui", width < 880);
    root.classList.toggle("small-ui", width < 585);
    root.classList.toggle("tiny-ui", width < 365);
    root.classList.toggle("low-ui", window.innerHeight / zoom < 660);
  }
  function scale(value) {
    const n = percentages.includes(Number(value)) ? Number(value) : 100;
    zoom = n / 100;
    document.body.style.zoom = String(zoom);
    for (const menu of menus) menu.value = String(n);
    resize();
  }
  for (const menu of menus) {
    for (const n of percentages) menu.add(new Option(n + "%",n));
    menu.onchange = () => {
      // At a fixed physical width some engines keep the old container
      // breakpoints after CSS zoom changes. Re-measure at the new scale once
      // per user selection, without replacing controls or dropping focus.
      root.classList.add("changing-scale");
      scale(menu.value);
      void document.body.offsetWidth;
      root.classList.remove("changing-scale");
      save("ui-scale",menu.value);
    };
  }
  scale(read("ui-scale","100"));
  if (preview) {
    const value = read("preview","auto");
    preview.value = ["small","auto","large"].includes(value) ? value : "auto";
    root.dataset.preview = preview.value;
    preview.onchange = () => {
      root.dataset.preview = preview.value;
      save("preview",preview.value);
    };
  }
  window.addEventListener("resize",resize,{passive:true});
})();

Luma.pulse = function pulse(target) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const light = document.createElement("span");
  light.className = "light-pulse";
  light.setAttribute("aria-hidden","true");
  light.addEventListener("animationend", () => light.remove(), {once:true});
  target.querySelector(".light-pulse")?.remove();
  target.append(light);
};


// Localized summaries do not change the raw frame details or exports.
Luma.radioFrameText = value => String(value || "").replace(/\bTX(?:_ID=)?(\d+)\b/g, "发射机位 $1");
