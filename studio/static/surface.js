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
    device: 'M7 3h10q2 0 2 2v5H5V5q0-2 2-2Z M8 10v6q0 2 2 2h4q2 0 2-2v-6 M10 21h4 M11 14h2',
    bulb: 'M7 4h10l3 8H4l3-8zM8 15l-2 4m10-4 2 4M12 16v5',
    radio: 'M8 8a6 6 0 0 0 0 8m8 0a6 6 0 0 0 0-8M5 5a10 10 0 0 0 0 14m14 0a10 10 0 0 0 0-14M14 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z',
    search: 'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6',
    arrow: 'M4 12h16m-7-7 7 7-7 7', chevron: 'm9 6 6 6-6 6', down: 'm6 9 6 6 6-6',
    back: 'M20 12H4m7-7-7 7 7 7', check: 'm4 12 5 5L20 6', close: 'm6 6 12 12M18 6 6 18',
    tools: 'M3 8h3m5 0h10M3 16h10m5 0h3M11 8a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M18 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
    usb: 'M12 21V3m-3 3 3-3 3 3m-3 9-6-3V9m6 9 6-3v-3m-1-2h2v2h-2zM7 8a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z',
    box: 'm3 7 9-5 9 5v10l-9 5-9-5zm0 0 9 5 9-5m-9 5v10m-4-17 9 5',
    book: 'M12 6c-2-2-6-2-10-2v15c4 0 8 0 10 2 2-2 6-2 10-2V4c-4 0-8 0-10 2Zm0 0v15',
    history: 'M3 12a9 9 0 1 0 3-7L3 8m0-5v5h5m4-1v6l4 2',
    download: 'M12 3v12m-5-5 5 5 5-5M4 16v2q0 2 2 2h12q2 0 2-2v-2',
    folder: 'M2 19V5h7l2 3h11v11H2Zm1-8h18',
    file: 'M5 2h9l5 5v15H5ZM14 2v6h5M9 12h6m-6 4h4',
    plus: 'M4 12h16M12 4v16', remove: 'M4 12h16', menu: 'M3 6h18M3 12h18M3 18h18',
    play: 'M6 4v16l14-8z', stop: 'M5 5h14v14H5z', target: 'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6m13-3a4 4 0 1 0-8 0 4 4 0 0 0 8 0Z',
    refresh: 'M4 9a8 8 0 0 1 14-3l2 3m0-6v6h-6m6 6a8 8 0 0 1-14 3l-2-3m0 6v-6h6',
    help: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM9 9a3 3 0 1 1 5 2c-1 1-2 1-2 3m0 3v.1',
    copy: 'M9 8h11v13H9zM5 16H3V3h12v2', info: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM12 11v6m0-10v.3',
    stack: 'M3 7l9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4',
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

  // Shared materials for the small model-picker illustrations, independent of simulated LCDs.
  const finishes = {
    alloy:['#c5d3e5','#637896','#32435f','#96a9c4'],
    shell:['#516481','#303f5b','#131e33'],
    screen:['#40526e','#1c2e48','#0e1627'],
    glass:['#fffdf3','#ffe2ad','#ffa04c'],
    copper:['#ff6540','#ff9548','#ffce77']
  };
  for (const [name, colors] of Object.entries(finishes)) {
    const gradient = svg('linearGradient', {id:'lf-' + name, x1:'.2', y1:0, x2:'.55', y2:1});
    colors.forEach((color,i) => gradient.append(svg('stop', {offset:i/(colors.length-1), 'stop-color':color})));
    symbols.append(gradient);
  }

  function instrument(family, category) {
    const el = svg('svg', { 'aria-hidden':'true', viewBox:'0 0 64 64', class:'instrument' });
    const shell = 'url(#lf-shell)', metal = 'url(#lf-alloy)', display = 'url(#lf-screen)';
    const lit = 'url(#lf-glass)', trim = 'url(#lf-copper)', led = '#ffad55', ink = '#111a2d', edge = '#869bb9';
    const box = (x,y,width,height,rx,fill=shell,stroke='none') =>
      el.append(svg('rect', {x,y,width,height,rx,fill,stroke,'stroke-width':1.15}));
    const dot = (cx,cy,r,fill,stroke='none') => el.append(svg('circle', {cx,cy,r,fill,stroke}));
    const path = (d,fill,stroke='none') => el.append(svg('path', {d,fill,stroke,'stroke-linejoin':'round'}));
    const glint = (x,y) => path(`M${x} ${y-6}q.8 5.2 6 6q-5.2.8-6 6q-.8-5.2-6-6q5.2-.8 6-6Z`,'#fffef6');
    const dial = (x,y,r=5) => {
      dot(x,y,r,metal,'#9bafc6');
      dot(x,y,r*.61,ink);
      box(x-.8,y-r,1.6,2.6,.7,led);
    };
    const vents = (x,y,n,h) => {
      for (let i=0; i<n; ++i) box(x+i*3,y,1.5,h,.75,ink);
    };
    const foot = () => {
      box(24,48,16,8,2,metal);
      box(21,54,22,3,1.5,metal);
    };
    const screen = (x,y,w,h) => {
      box(x,y,w,h,2.5,display,ink);
      for (let i=0; i<3; ++i) {
        const line = y + h*(i+1)/4 - .8;
        box(x+3,line,2.6,1.7,.8,led);
        box(x+8,line,(w-11)*[.85,.58,1][i],1.7,.8,'#d7edff');
      }
    };
    const fresnel = (x,y,w,h) => {
      box(x,y,w,h,2.5,lit);
      for (let i=3; i<w-2; i+=3) box(x+i,y+1.5,1,h-3,.5,'#fff6d8');
      glint(x+w-5,y+3);
    };

    if (/^X/.test(family)) {
      foot();
      if (/^X3|^XPro/.test(family)) {
        const pro = /^XPro/.test(family);
        box(49,24,5,14,2,metal);
        box(pro?9:13,pro?7:12,pro?46:38,40+(pro?5:0),pro?7:10,shell,edge);
        screen(18,pro?11:17,28,pro?24:20);
        if (pro) for (const x of [14,50]) for (let i=0;i<4;i++) dot(x,14+i*6,1.5,metal);
        dial(33,44,5.5);
        box(18,42,7,3,1.5,trim); box(41,42,5,3,1.5,metal);
      } else {
        box(21,11,22,8,2,metal); box(17,12,30,3,1,shell,edge);
        box(5,18,54,32,7,shell,edge);
        box(11,21,42,2,1,metal);
        if (/^XR|X1R/.test(family)) {
          vents(12,28,6,15); box(34,30,17,12,3,ink);
          box(37,33,11,2,1,edge); dot(51,26,2,led);
        } else {
          screen(10,26,25,18); dial(46,35,7);
        }
      }
    } else if (category === '独立闪光灯' || /^AD(?!360)|^P2400/.test(family)) {
      if (/^AD200/.test(family)) {
        box(17,5,30,54,6,shell,edge);
        box(20,8,24,17,3,ink);
        box(22,10,20,13,2,metal); vents(24,12,6,9);
        box(17,26,30,3,1,trim); screen(21,32,22,13);
        dial(37,51,4); box(22,49,7,3,1.5,metal);
      } else if (/^P2400|^AD1200/.test(family)) {
        box(19,6,26,12,4,metal); box(23,10,18,8,2,'var(--tile)');
        box(11,14,42,43,7,shell,edge); box(11,19,42,3,1,trim);
        screen(16,26,20,16); dial(44,33); vents(17,46,11,6);
      } else {
        const long = /^AD(4|6)/.test(family);
        box(25,40,15,10,3,metal); box(29,47,7,9,1,shell,edge); dial(40,48,3.5);
        box(9,15,48,29,6,shell,edge);
        box(5,13,10,33,4,metal,edge); box(5,16,4,27,2,lit);
        box(15,15,3,29,1,trim); box(20,18,31,2,1,edge);
        vents(22,24,long?5:4,14);
        if (long) box(34,9,18,8,3,metal,edge);
        box(39,22,14,18,3,ink); box(41,24,10,7,1,metal);
        dial(46,35,3); box(55,19,4,21,2,metal);
      }
    } else if (/^Lux/.test(family)) {
      foot(); box(24,27,16,24,3,shell,edge);
      dot(32,26,21,metal,edge); dot(32,26,18,lit); dot(32,26,13,'#ffefc5');
      dot(32,26,7,ink); dot(32,26,4,'#fff'); glint(44,14);
    } else if (/^iT/.test(family)) {
      foot(); box(13,12,38,39,7,shell,edge); box(15,15,34,16,4,ink);
      fresnel(18,17,28,11); box(14,32,36,2,1,trim);
      box(20,37,24,10,3,ink); dial(32,42,4);
    } else {
      foot(); box(19,23,26,29,5,shell,edge); box(21,32,22,2,1,trim);
      box(23,38,18,10,2,ink); box(26,41,6,2,1,edge); dot(37,43,2.5,metal);
      if (/^V1/.test(family)) {
        dot(32,20,16,shell,edge); dot(32,20,13,metal); dot(32,20,11,lit);
        dot(32,20,7,'#fff5da'); glint(40,12);
      } else if (/^AD360/.test(family)) {
        box(24,3,16,19,6,lit,edge); box(20,19,24,11,3,metal,edge); glint(37,9);
      } else {
        box(11,7,42,23,6,shell,edge); fresnel(15,10,34,14); box(16,26,32,1.5,.7,metal);
      }
    }
    return el;
  }

  function decorate(root = document) {
    for (const el of root.querySelectorAll('[data-glyph]')) {
      if (!el.querySelector(':scope > svg')) el.prepend(icon(el.dataset.glyph));
    }
  }
  for (const button of document.querySelectorAll('[data-help]')) {
    button.addEventListener('click', () => document.getElementById(button.dataset.help).showModal());
  }
  // WKWebView refuses remote navigation and Chromium app windows have a private profile.
  // Keep ordinary browser tabs and local downloads on their native link path.
  if (new URLSearchParams(location.search).get('desktop') === '1') {
    async function openExternal(event) {
      if (event.defaultPrevented || (event.type === 'auxclick' && event.button !== 1)) return;
      const link = event.target.closest('a[target="_blank"][href^="https://"]');
      if (!link) return;
      event.preventDefault();
      try {
        const response = await fetch('/api/app/open-external', {
          method: 'POST',
          headers: {'Content-Type': 'application/json', 'X-LumaFlash-App': 'open-external'},
          body: JSON.stringify({url: link.href})
        });
        if (response.ok) return;
      } catch { /* Show the address even if the local service is unavailable. */ }
      const dialog = document.createElement('dialog');
      const address = document.createElement('input');
      address.readOnly = true;
      address.value = link.href;
      const close = document.createElement('button');
      close.textContent = '关闭';
      close.onclick = () => dialog.close();
      dialog.append('无法打开默认浏览器，请复制链接后手动访问。', address, close);
      dialog.onclose = () => dialog.remove();
      document.body.append(dialog);
      dialog.showModal();
      address.select();
    }
    document.addEventListener('click', openExternal);
    document.addEventListener('auxclick', openExternal);
  }
  decorate();
  // Keep the signed catalog identity intact. These are names for display only.
  function boardName(row) {
    if (["ad200", "x2tc_v1", "x2ts_v1"].includes(row.id)) return "候选 1";
    if (["ad200a", "x2tc_z01", "x2ts"].includes(row.id)) return "候选 2";
    if (row.id === "x2tc") return "G3 V2.0";
    if (["x2tn", "x2tn_z01"].includes(row.id)) return "";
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
    return ["ad200", "ad200a", "x2ts", "x2ts_v1", "x2tc_v1", "x2tc_z01"].includes(id);
  }

  const displayVersion = value => String(value || "").replace(/^20(?=\d{2}\.)/, "");
  window.Luma = {displayVersion, icon, instrument, decorate, boardName, matchesBoard, hasAlternate};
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
