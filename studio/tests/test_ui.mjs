#!/usr/bin/env node
/**
 * studio/tests/test_ui.mjs — 可视化密钥工坊的 UI 回归（无头浏览器 + CDP）。
 *
 * 用法：
 *   node studio/tests/test_ui.mjs --url http://127.0.0.1:18780/?view=practice
 *   node studio/tests/test_ui.mjs --url http://127.0.0.1:18780/
 *   node studio/tests/test_ui.mjs --url http://127.0.0.1:18903/?mock=1 --out %TEMP%\studio.png
 *
 * 说明：
 *  - 自己拉起 headless 浏览器（唯一 --user-data-dir / 唯一调试端口），结束只清理自己的进程树；
 *  - 通过 CDP 断言：页面标题、设备卡片、密钥校验、生成结果、下载链接、控制台无错误；
 *  - 截图保存到 --out（默认 %TEMP%/studio_ui_e2e.png）。
 */
import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';

// Windows 默认路径保持不变；macOS 没有 msedge.exe，按 Chrome/Edge/Chromium 顺序找。
// 仍可用 EDGE_PATH 环境变量覆盖（两端都生效）。
const WINDOWS_BROWSER_DEFAULT = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const MACOS_BROWSER_CANDIDATES = [
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
];

function resolveBrowser() {
  if (process.env.EDGE_PATH) return process.env.EDGE_PATH;
  if (process.platform === 'darwin') {
    const found = MACOS_BROWSER_CANDIDATES.find((p) => fs.existsSync(p));
    return found || MACOS_BROWSER_CANDIDATES[0];
  }
  return WINDOWS_BROWSER_DEFAULT;
}

const EDGE = resolveBrowser();

function parseArgs(argv) {
  const out = { url: 'http://127.0.0.1:18780/', out: path.join(os.tmpdir(), 'studio_ui_e2e.png'), timeout: 90000, all: false, only: '' };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '--url') out.url = argv[++i];
    else if (a === '--out') out.out = argv[++i];
    else if (a === '--timeout') out.timeout = Number(argv[++i]);
    else if (a === '--all') out.all = true;
    else if (a === '--only') out.only = String(argv[++i] || '');
  }
  return out;
}

const opts = parseArgs(process.argv.slice(2));
const checks = [];
const consoleErrors = [];
let ws = null;
let edge = null;
let userDataDir = null;
let msgId = 0;
const pending = new Map();

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function cleanup() {
  try { if (ws && ws.readyState === 1) ws.close(); } catch { /* ignore */ }
  if (edge && edge.pid) {
    try {
      if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(edge.pid), '/T', '/F'], { stdio: 'ignore' });
      else edge.kill('SIGTERM');
    } catch { /* ignore */ }
  }
  if (userDataDir) {
    try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch { /* ignore */ }
  }
}

function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  if (!ok) console.error(`[FAIL] ${name}${detail ? ' — ' + detail : ''}`);
  else console.log(`[PASS] ${name}`);
  return !!ok;
}

async function cdp(method, params = {}) {
  const id = ++msgId;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error(`CDP timeout: ${method}`));
    }, 30000);
    pending.set(id, { resolve: (v) => { clearTimeout(timer); resolve(v); }, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evalJs(expression) {
  const res = await cdp('Runtime.evaluate', {
    expression,
    returnByValue: true,
    awaitPromise: true,
    userGesture: true,
  });
  if (res.exceptionDetails) {
    throw new Error('JS exception: ' + (res.exceptionDetails.text || JSON.stringify(res.exceptionDetails)));
  }
  return res.result ? res.result.value : undefined;
}

async function waitFor(name, expression, timeoutMs = opts.timeout) {
  const start = Date.now();
  let lastErr = '';
  while (Date.now() - start < timeoutMs) {
    try {
      const v = await evalJs(expression);
      if (v) { check(name, true); return v; }
    } catch (e) { lastErr = String(e); }
    await sleep(250);
  }
  check(name, false, `等待超时: ${expression}${lastErr ? ' / ' + lastErr : ''}`);
  return false;
}

async function httpJson(url, init) {
  const res = await fetch(url, init);
  const text = await res.text();
  try { return { status: res.status, json: JSON.parse(text) }; } catch { return { status: res.status, json: null }; }
}

async function practiceChecks() {
  await waitFor('示例影棚载入', 'document.querySelectorAll("#heads details").length === 2');
  const click = selector => evalJs(`document.querySelector('${selector}').click()`);
  const select = (selector, value) => evalJs(`(() => {
    const field = document.querySelector('${selector}');
    field.value = '${value}';
    if (field.value !== '${value}') throw new Error('missing option');
    field.dispatchEvent(new Event('change', {bubbles: true}));
  })()`);
  const ready = () => waitFor('设备准备完成', '!document.querySelector("#fire").disabled');
  await ready();
  check('每台卡片只显示显存或明确缺少屏幕', await evalJs(`
    document.querySelectorAll('#practice .live-display').length===3 &&
    !document.querySelector('#practice .screen-values') &&
    [...document.querySelectorAll('#practice .live-display')].every(node =>
      node.dataset.source === 'firmware' ? node.querySelector('img')?.src.startsWith('data:image/png;base64,')
        : !node.querySelector('img') && node.querySelector('.empty-display')?.textContent.length)
  `));
  const hasPro = await evalJs('!!document.querySelector("#positions img")');
  if (hasPro) {
    await click('#positions .inspect');
    await click('[data-scale="1"]');
    await waitFor('X3 Pro S 原比例 LCD', `document.querySelector('#zoomDisplay img').naturalWidth === 480 &&
      document.querySelector('#zoomDisplay img').getBoundingClientRect().height === 640`);
    const first = await evalJs("document.querySelector('#zoomDisplay img').dataset.hash");
    await click('#zoomDisplay [data-key=settings]');
    await waitFor('设备菜单修改像素', 'document.querySelector("#zoomDisplay img").dataset.hash !== ' + JSON.stringify(first));
    await click('#zoomDisplay [data-key=home]');
    await ready();
    await click('#closeDevice');
  }
  await click('#addLamp');
  await click('#heads .head-unit:first-child summary');
  await click('#heads .head-unit:first-child .remove');
  check('删除首灯后，仅原第三灯展开', await evalJs(`
    document.querySelectorAll('#heads details').length === 2 &&
    !document.querySelector('#heads .head-unit:first-child details').open &&
    document.querySelector('#heads .head-unit:last-child details').open`));
  await select('#heads .head-unit:last-child [data-field=group]', 'E');
  await select('#heads .head-unit:last-child [data-field=localPower]', '1/4');
  await select('#senderSettings [data-field=model]', 'it32');
  await ready();
  check('受限机位提示组外响应', await evalJs('!document.querySelector("#outside").hidden'));
  await click('#fire');
  await waitFor('组外 E 灯按本机 M 功率响应',
    'document.querySelector("#heads .head-unit:last-child strong").textContent.includes("闪光 1/4")');
  await ready();
  await click('#addSender');
  await ready();
  await select('[data-level=A]', '1/2');
  await ready();
  check('两台主控独立保存功率和机位状态', await evalJs(`
    document.querySelectorAll('#positions .live-display').length === 2 &&
    document.querySelectorAll('#heads .live-display').length === 2 &&
    document.querySelector('#positions .sender-unit:first-child .tx-state').textContent === '待机' &&
    document.querySelector('[data-level=A]').value === '1/2'`));
  await click('#fire');
  await waitFor('第二机位关闭 E 组',
    'document.querySelector("#heads .head-unit:last-child strong").textContent.includes("已关组")');
  await ready();
  await click('#positions .sender-unit:first-child button');
  check('第一机位仍为 1/16', await evalJs("document.querySelector('[data-level=A]').value === '1/16'"));
  await select('#heads .head-unit:last-child [data-field=firmware]', 'paired');
  await ready();
  await click('#fire');
  await waitFor('配对灯不响应公开主控',
    'document.querySelector("#heads .head-unit:last-child.miss strong")?.textContent.includes("未响应")');
  await ready();
  await click('#resetScene');
  await select('#heads .head-unit:first-child [data-field=model]', 'x1rc');
  await ready();
  await click('#fire');
  await waitFor('接收器仅显示收到触发信号',
    'document.querySelector("#heads .head-unit:first-child strong").textContent.includes("已收信")');
  await ready();
  await select('[data-level=A]', '');
  await ready();
  await click('#fire');
  await waitFor('接收器关组后保持静默',
    'document.querySelector("#heads .head-unit:first-child strong").textContent.includes("已关组")');
  await ready();
  await select('#heads .head-unit:first-child [data-field=channel]', '2');
  await ready();
  await click('#fire');
  await waitFor('接收器频道不同时未响应',
    'document.querySelector("#heads .head-unit:first-child strong").textContent.includes("频道不同")');
  await ready();
  await click('#resetScene');
  await ready();
  await select('#heads .head-unit:first-child [data-field=channel]', '2');
  await ready();
  await select('#heads .head-unit:last-child [data-field=radioId]', '7');
  await ready();
  check('频道与 ID 差异计数', await evalJs('!$("alignment").hidden && $("differentRadios").textContent.startsWith("2 台")'));
  await click('#alignAll');
  await ready();
  check('一键对齐仍保留接收组与功率', await evalJs(`$("alignment").hidden &&
    [...document.querySelectorAll('#heads [data-field=channel]')].every(el => el.value === '1') &&
    [...document.querySelectorAll('#heads [data-field=radioId]')].every(el => el.value === '0') &&
    [...document.querySelectorAll('#heads [data-field=group]')].map(el => el.value).join('') === 'AB' &&
    document.querySelector('[data-level=A]').value === '1/16'`));
  // Control completion order without requiring any firmware on disk.
  const results = await evalJs(`(async () => {
    const realFetch = window.fetch;
    const queue = [];
    window.fetch = (url, options) => {
      if (url === '/api/guide/practice-live') {
        const request = JSON.parse(options.body);
        if (request.config?.imageToken === 'test-selection') {
          delete request.config.imageToken;
          return realFetch(url, {...options,body:JSON.stringify(request)});
        }
      }
      return url !== '/api/guide/practice-profile' ?
      realFetch(url, options) : new Promise(resolve => queue.push(() => resolve(new Response(
        JSON.stringify({ok:true, firmware:'patched', label:'增强', digest:'123456789abc',imageToken:'test-selection'})))));
    };
    const pick = (target, name) => {
      const input = document.querySelector(target + ' input');
      const files = new DataTransfer();
      files.items.add(new File(['sample'], name));
      input.files = files.files;
      return input.onchange();
    };
    const lamp = '#heads .head-unit:first-child';
    const tx = '#senderSettings';
    const queued = async count => {
      for (let i = 0; queue.length < count && i < 100; i++) await new Promise(r => setTimeout(r, 10));
      if (queue.length !== count) throw new Error('profile requests not queued');
    };
    try {
      const first = pick(tx, 'sender.bin');
      await queued(1);
      const second = pick(lamp, 'lamp.bin');
      await queued(2);
      queue[1]();
      await second;
      const blocked = document.querySelector('#fire').disabled;
      queue[0]();
      await first;
      const retained = [tx, lamp].every((target, i) =>
        document.querySelector(target + ' .file-profile small').textContent.includes(i ? 'lamp.bin' : 'sender.bin') &&
        document.querySelector(target + ' [data-field=firmware]').value === 'patched');
      const late = pick(lamp, 'late.bin');
      await queued(3);
      const model = document.querySelector(lamp + ' [data-field=model]');
      model.value = 'ad100';
      model.dispatchEvent(new Event('change'));
      queue[2]();
      await late;
      for (let i = 0; document.querySelector('#fire').disabled && i < 150; i++) await new Promise(r => setTimeout(r, 100));
      return [blocked, retained, !document.querySelector('#fire').disabled &&
        !document.querySelector(lamp + ' .file-profile small').textContent.includes('.bin')];
    } finally { window.fetch = realFetch; }
  })()`);
  check('识别未完成时暂停试闪', results[0]);
  check('逆序完成后保留两台设备的固件配置', results[1]);
  check('更换型号后忽略旧识别结果', results[2]);
  check('浏览器无报错', consoleErrors.length === 0, consoleErrors.join(' | '));
}

async function main() {
  if (!fs.existsSync(EDGE)) throw new Error('找不到可用浏览器（Edge/Chrome/Chromium，可用 EDGE_PATH 指定）: ' + EDGE);
  console.log('[info] Browser:', EDGE);
  console.log('[info] URL :', opts.url);

  // 0) 目标可访问性（后端或静态服务）
  try {
    const res = await fetch(opts.url, { method: 'GET' });
    await res.text(); // 必须消费响应体，否则 Node 24/undici 在连接关闭时会断言失败
    if (!res.ok) throw new Error('HTTP ' + res.status);
    console.log('[info] 目标页面可访问');
  } catch (e) {
    throw new Error('目标不可访问: ' + opts.url + ' — ' + e.message);
  }

  // 1) 启动 headless 浏览器（唯一 user-data-dir + 唯一调试端口）
  const debugPort = await freePort();
  userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'studio-e2e-'));
  edge = spawn(EDGE, [
    '--headless=new',
    '--disable-gpu',
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-extensions',
    '--hide-scrollbars',
    '--remote-allow-origins=*',
    '--window-size=1440,1400',
    // 受限环境（root / 沙箱 CI）需要 --no-sandbox 才能建立 CDP；默认不开启
    ...(process.env.E2E_NO_SANDBOX === '1' ? ['--no-sandbox'] : []),
    `--user-data-dir=${userDataDir}`,
    `--remote-debugging-port=${debugPort}`,
    'about:blank',
  ], { stdio: 'ignore', windowsHide: true });
  console.log('[info] Browser PID:', edge.pid, 'debug port:', debugPort);

  // 2) 等调试端点
  let targets = null;
  for (let i = 0; i < 80; i += 1) {
    await sleep(250);
    try {
      const res = await fetch(`http://127.0.0.1:${debugPort}/json/list`);
      targets = await res.json();
      if (Array.isArray(targets) && targets.length) break;
    } catch { /* retry */ }
  }
  if (!targets || !targets.length) throw new Error('浏览器 CDP 未就绪');
  const page = targets.find((t) => t.type === 'page') || targets[0];
  console.log('[info] 页面 target:', page.id);

  // 3) 连接 CDP
  ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', () => reject(new Error('WebSocket 连接失败')), { once: true });
  });
  ws.addEventListener('message', (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error('CDP error: ' + JSON.stringify(msg.error)));
      else resolve(msg.result || {});
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      const d = msg.params.exceptionDetails || {};
      consoleErrors.push('exception: ' + (d.exception && (d.exception.description || d.exception.value) || d.text));
    }
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      consoleErrors.push('console.error: ' + (msg.params.args || []).map((a) => a.value ?? a.description ?? '').join(' '));
    }
    if (msg.method === 'Log.entryAdded' && msg.params.entry && msg.params.entry.level === 'error') {
      consoleErrors.push('log: ' + msg.params.entry.text);
    }
  });

  await cdp('Page.enable');
  await cdp('Runtime.enable');
  await cdp('Log.enable');
  const advanced = new URL(opts.url);
  if (advanced.pathname === '/' && !advanced.search) advanced.pathname = '/advanced';
  await cdp('Page.navigate', { url: advanced.toString() });
  await sleep(1200);

  if (advanced.searchParams.get("view") === "practice") return practiceChecks();

  if (advanced.searchParams.get("view") === "home") {
    await waitFor('设备目录已加载', 'document.querySelector("[data-family]")');
    check('首页无插画或通用版本提示，选中对应型号才显示', await evalJs(`(() => {
      const hint = $("modelWarning");
      if (document.querySelector("#update aside, #update img") || !hint.hidden || hint.textContent) return false;
      for (const [name, marker] of [["AD200 Pro", "Version A"], ["X2T", "Z02"], ["X3", ""]]) {
        buttons("results").find(b => b.dataset.family === name).click();
        if (marker ? hint.hidden || !hint.textContent.includes(marker) : !hint.hidden) return false;
        $("families").click();
        if (!hint.hidden || hint.textContent) return false;
      }
      return true;
    })()`));
    check('一级型号唯一，二级覆盖全部硬件版本', await evalJs(`(() => {
      const families = buttons("results").map(b => b.dataset.family);
      const ids = [];
      for (const family of families) {
        buttons("results").find(b => b.dataset.family === family).click();
        ids.push(...buttons("results").map(b => b.dataset.device));
        $("families").click();
      }
      return families.length === 40 && new Set(families).size === families.length &&
        ids.length === state.models.length && state.models.every(m => ids.includes(m.id)) && !state.target;
    })()`));
    check('类别、卡口、板型联合搜索与返回', await evalJs(`(() => {
      const category = name => buttons("categories").find(b => b.textContent === name).click();
      const search = value => { $("query").value = value; $("query").oninput(); };
      category("机顶闪");
      search("AD200");
      if (buttons("results").length) return false;
      category("独立闪光灯");
      if (!buttons("results").some(b => b.dataset.family === "AD200 Pro")) return false;
      category("引闪器");
      search("X2T S Z01");
      buttons("results")[0].click();
      if (buttons("results").length !== 1 || buttons("results")[0].dataset.device !== "x2ts") return false;
      $("families").click();
      if ($("query").value !== "X2T S Z01" || state.role !== "引闪器") return false;
      category("全部");
      search("iT30 Pro S");
      buttons("results")[0].click();
      return buttons("results").length === 1 && buttons("results")[0].dataset.device === "it30pros";
    })()`));
    await evalJs('document.querySelector("[data-device=it30pros]").click()');
    if (await evalJs('!$("automatic").hidden')) {
      check('默认提供自动准备，不自动写入', await evalJs('state.mode === "auto" && !state.file && $("auto").offsetHeight > 0'));
      if (opts.all) {
        await evalJs('$("auto").click()');
        await waitFor('自动准备完成', '!state.busy && state.file && !$("step3").hidden');
        await evalJs('$("rehearse").click()');
        await waitFor('虚拟设备刷写通过', '!state.busy && $("message").textContent.includes("模拟刷写通过")');
        await evalJs('$("changeFile").click()');
        check('重选固件清除旧令牌', await evalJs('!state.file && !state.connection && !state.target.panel'));
      }
      await evalJs('$("file").click()');
    }
    check('完整固件入口及下一步在首屏', await evalJs(`(() => {
      const button = document.querySelector('#choose');
      const rect = button.getBoundingClientRect();
      return rect.height > 0 && rect.bottom <= innerHeight &&
        button.innerText.includes('选择完整固件') &&
        document.querySelector('#fileBox').innerText.includes('连接与刷写') &&
        document.querySelector('#fileName').innerText.includes('iT30ProS_V1.07.bin');
    })()`));
    await evalJs('document.querySelector("#make").click()');
    check('可切换到增强制作', await evalJs('document.querySelector("#local").offsetHeight > 0'));
    await evalJs('document.querySelector("#file").click()');
    check('切回导入时保持型号', await evalJs('document.querySelector("#choose").offsetHeight > 0 && state.mode === "file" && state.target.id === "it30pros"'));
    check('最近选择只记型号，返回后仍需选择硬件版本', await evalJs(`(() => {
      $('changeDevice').click();
      $('resetFilters').click();
      if ($('recents').hidden || localStorage.getItem(recentKey) !== '["it30pros"]') return false;
      $('recents').querySelector('button').click();
      return !state.target && !state.file && !state.connection && buttons("results").length > 1 &&
        buttons("results").some(button => button.dataset.device === 'it30pros');
    })()`));
    check('向导无脚本报错', consoleErrors.length === 0, consoleErrors.join(' | '));
    return;
  }

  // 4) 断言
  const title = await evalJs('document.title + " | " + (document.querySelector("h1")?.textContent || "")');
  check('页面标题包含品牌名', String(title || '').includes('Godox 密钥工坊'), String(title));

  await waitFor('后端/模拟数据就绪（设备卡片渲染）',
    'document.querySelectorAll("[data-testid=\\"device-card\\"]").length >= 1');
  const cards = await evalJs('document.querySelectorAll("[data-testid=\\"device-card\\"]").length');
  check('设备卡片数量 >= 3', cards >= 3, '实际 ' + cards);

  // 选择设备（默认选第一台；--all 时全选；--only <id> 时只选指定设备）
  if (opts.all) {
    await evalJs(`(() => {
      document.querySelectorAll('[data-testid="device-select"]').forEach((box) => {
        if (!box.checked) box.click();
      });
      return true;
    })()`);
  } else if (opts.only) {
    await evalJs(`(() => {
      const only = ${JSON.stringify(opts.only)};
      document.querySelectorAll('[data-testid="device-card"]').forEach((card) => {
        const box = card.querySelector('[data-testid="device-select"]');
        if (!box) return;
        const isOnly = card.getAttribute('data-device-id') === only;
        if (isOnly && !box.checked) box.click();
        if (!isOnly && box.checked) box.click();
      });
      return true;
    })()`);
  } else {
    await evalJs(`(() => {
      const box = document.querySelector('[data-testid="device-select"]');
      if (box) { if (!box.checked) box.click(); else box.checked = true; }
      return !!(box && box.checked);
    })()`);
  }
  await sleep(300);
  const selected = await evalJs('document.querySelectorAll("[data-testid=\\"device-select\\"]:checked").length');
  check('可以勾选设备', selected >= 1, '已选 ' + selected);

  // 分步向导：勾选设备后进入「02 设置密钥」步骤，密钥区才会显示
  const toStep2 = await evalJs(`(() => {
    const btn = document.querySelector('[data-wiz-next="1"]');
    if (!btn || btn.disabled) return false;
    btn.click();
    return true;
  })()`);
  await sleep(500);
  check('可以进入密钥步骤', toStep2);
  const step2Shown = await evalJs(`(() => {
    const s1 = document.querySelector('[data-wiz-step="1"]');
    const s2 = document.querySelector('[data-wiz-step="2"]');
    return !!s1 && !!s2 && s1.hidden === true && s2.hidden === false;
  })()`);
  check('一次只显示当前步骤', step2Shown);

  if (opts.all) {
    const usbDefaults = await evalJs(`(() => {
      const options = [...document.querySelectorAll('[data-opt-id="usb_trigger"]')];
      const defaultOn = options.filter(x => x.checked).map(x => x.getAttribute('data-opt-dev'));
      const optional = options.filter(x => !x.checked).map(x => x.getAttribute('data-opt-dev'));
      return document.querySelector('#fl-cfg-usbtrig')?.value === 'default'
        && defaultOn.length === 22 && optional.length === 16
        && defaultOn.every(id => /^(x2t|xpro2|x3[cfslno]$)/.test(id))
        && optional.every(id => /^(x1t|xpro[cfnsop]$|x3pro)/.test(id));
    })()`);
    check('批量直刷按机型默认，22 款默认启用和 16 款选配 USB 引闪', usbDefaults);
    const catalog = await evalJs(`(() => {
      function checkToggle(id, key, before, after) {
        const box = document.querySelector('[data-opt-dev="' + id + '"][data-opt-id="' + key + '"]');
        if (!box || !box.checked) return false;
        const info = box.closest('.dev-options-card').querySelector('[data-panel-summary]');
        const initial = info.textContent;
        box.click();
        const disabled = info.textContent;
        box.click();
        return before.every(item => initial.includes(item)) && after.every(item => disabled.includes(item))
          && info.textContent === initial;
      }
      return checkToggle('it32_wz', 'native_ttl', ['TTL 发射已编入', 'TTL 接收已编入'],
                         ['TTL 发射需开启', 'TTL 接收需开启'])
        && checkToggle('v100s', 'tx_gr_scroll', ['P1–P4'], ['布光预设需开启', 'TTL 发射内置', 'TTL 接收内置'])
        && checkToggle('x3s', 'preset', ['P1–P4'], ['布光预设需开启']);
    })()`);
    check('收发与预设入口随构建选项更新，恢复开关时恢复说明', catalog);
  }

  const ttlHelp = await evalJs(`(() => {
    const hint = document.getElementById('ttl-switch-hint');
    const toggle = hint?.querySelector('summary');
    if (!toggle || !hint.getClientRects().length) return false;
    const initial = hint.innerText;
    toggle.click();
    const expanded = hint.innerText;
    toggle.click();
    return initial.includes('TTL 发射 → 原版协议') && initial.includes('KEY OFF')
      && ['X3 Pro', 'iT30 Pro', 'V100', 'TTL 发射 → 增强协议', 'TTL 接收 → 增强', '选「标准」只接收标准指令']
        .every(s => expanded.includes(s))
      && hint.innerText === initial;
  })()`);
  check('TTL 混用提示常显，机型说明可以展开和收起', ttlHelp);
  try {
    for (const width of [320, 390]) {
      await cdp('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: false });
      const fits = await evalJs(`(() => {
        const details = document.querySelector('#ttl-switch-hint details');
        const toggleOptions = () => document.getElementById('dev-opt-mode-toggle')?.click();
        details.open = true;
        const fitsWidth = () => document.documentElement.scrollWidth <= window.innerWidth;
        const initial = fitsWidth();
        toggleOptions();
        const toggled = fitsWidth();
        toggleOptions();
        details.open = false;
        return initial && toggled;
      })()`);
      check(`${width}px 下 TTL 提示和设备选项不产生横向滚动`, fits);
    }
  } finally {
    await cdp('Emulation.clearDeviceMetricsOverride');
  }

  // 输入密钥（走原生 setter + input 事件）
  await evalJs(`(() => {
    const el = document.querySelector('[data-testid="key-input"]');
    if (!el) return false;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(el, 'D798');
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  })()`);
  await sleep(1200);
  const keyValue = await evalJs('document.querySelector("[data-testid=\\"key-input\\"]")?.value');
  check('密钥输入可用', String(keyValue || '').includes('D798'), String(keyValue));
  const syncText = await evalJs('document.body.innerText');
  check('页面显示 SYNC 信息', /D7/.test(syncText) && /SYNC/i.test(syncText));

  // 生成
  const genClicked = await evalJs(`(() => {
    const btn = document.querySelector('[data-testid="generate-btn"]');
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  check('生成按钮存在且可点击', genClicked);
  await waitFor('生成结果出现',
    'document.querySelectorAll("[data-testid=\\"result-file\\"]").length >= 1', opts.timeout);

  const resultInfo = await evalJs(`(() => {
    const nodes = [...document.querySelectorAll('[data-testid="result-file"]')];
    return {
      count: nodes.length,
      text: nodes.map(n => n.innerText).join('\\n').slice(0, 4000),
      links: nodes.map(n => [...n.querySelectorAll('a')].map(a => a.getAttribute('href') || '')),
    };
  })()`);
  if (opts.all) check('全选时逐台生成文件', resultInfo.count === selected, resultInfo.count + '/' + selected);
  check('结果卡片包含文件名/描述', /keyD798|\.bin|固件/i.test(resultInfo.text), (resultInfo.text || '').slice(0, 200));

  // 固件卡片默认缩略，sha256 等详情在展开后显示
  const zipBig = await evalJs(`(() => {
    const a = document.querySelector('.btn-zip-big');
    if (!a) return null;
    const r = a.getBoundingClientRect();
    return { h: Math.round(r.height), fs: getComputedStyle(a).fontSize };
  })()`);
  check('「下载全部 ZIP」按钮已放大', !!zipBig && zipBig.h >= 56, zipBig ? `${zipBig.h}px / ${zipBig.fs}` : '未找到');

  const cardCollapsed = await evalJs(`(() => {
    const c = document.querySelector('.file-card');
    if (!c) return null;
    const body = c.querySelector('.file-body');
    return { open: c.classList.contains('is-open'), bodyHidden: body ? getComputedStyle(body).display === 'none' : null };
  })()`);
  check('固件卡片默认缩略', !!cardCollapsed && cardCollapsed.open === false && cardCollapsed.bodyHidden === true);

  await evalJs(`(() => {
    const head = document.querySelector('.file-card .file-card-head');
    if (head) head.click();
    return true;
  })()`);
  await sleep(400);

  const expandedText = await evalJs(`(() => {
    const c = document.querySelector('.file-card');
    if (!c) return '';
    const body = c.querySelector('.file-body');
    return (body && getComputedStyle(body).display !== 'none') ? body.innerText : '';
  })()`);
  check('展开后显示完整信息', /补丁点|离线验证/.test(expandedText), (expandedText || '').slice(0, 160));
  check('结果卡片包含 sha256', /[0-9a-f]{64}/i.test(expandedText), '');
  const hasDownload = resultInfo.links.flat().some((h) => h && (h.includes('/api/builds/') || h.endsWith('.bin') || h.endsWith('.zip')));
  check('结果包含下载链接', hasDownload || /下载/.test(resultInfo.text));

  if (opts.only) {
    const resultIds = await evalJs(`[...document.querySelectorAll('[data-testid="result-file"]')].map((n) => n.getAttribute('data-device-id'))`);
    check('--only：结果只包含指定设备 ' + opts.only,
      Array.isArray(resultIds) && resultIds.length === 1 && resultIds[0] === opts.only, JSON.stringify(resultIds));
    const oneText = await evalJs(`(document.querySelector('[data-testid="result-file"]') || {}).innerText || ''`);
    check('--only：结果含补丁点/验证信息', /补丁点|验证|PASS/i.test(oneText), String(oneText || '').slice(0, 160));
  }

  // 截图（先回到顶部，避免 sticky header 与内容重叠）
  await evalJs('window.scrollTo(0, 0)');
  await sleep(400);
  const shot = await cdp('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true });
  fs.mkdirSync(path.dirname(opts.out), { recursive: true });
  fs.writeFileSync(opts.out, Buffer.from(shot.data, 'base64'));
  console.log('[info] 截图:', opts.out);

  // 控制台错误（mock 模式允许没有后端，但不应有 JS 异常）
  const relevantErrors = consoleErrors.filter((e) => !/Failed to load resource.*40[0-9]/.test(e));
  check('无 JS 控制台错误', relevantErrors.length === 0, relevantErrors.slice(0, 3).join(' | '));
}

main()
  .then(() => {
    const failed = checks.filter((c) => !c.ok);
    console.log('\n================ UI 回归结果 ================');
    console.log(`通过 ${checks.length - failed.length}/${checks.length}`);
    if (failed.length) {
      failed.forEach((f) => console.log('  FAIL:', f.name, f.detail));
      cleanup();
      process.exit(1);
    }
    cleanup();
    console.log('ALL PASS');
    process.exit(0);
  })
  .catch((err) => {
    console.error('[ERROR]', err.message || err);
    if (process.env.STUDIO_E2E_DEBUG) console.error(err.stack);
    cleanup();
    process.exit(2);
  });
