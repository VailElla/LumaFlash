/* Browser-only tests with deterministic catalog responses. No USB enumeration or real writing. */
export async function advancedChecks({evalJs, check, waitFor, cdp, opts}) {
  const click = selector => evalJs('document.querySelector(' + JSON.stringify(selector) + ').click()');
  const change = (selector, value) => evalJs(`(() => {
    const field=document.querySelector(${JSON.stringify(selector)});
    field.value=${JSON.stringify(value)};
    field.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  const viewport = async (width, height=880) => {
    await cdp("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
    await evalJs("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))");
  };
  await waitFor("高级工具载入设备目录","typeof Bench !== 'undefined' && Bench.state.loaded");
  check("页面标题为 LumaFlash",await evalJs("document.title.includes('LumaFlash')"));
  const keypress = async (key, code, windowsVirtualKeyCode) => {
    const event = {key, code, windowsVirtualKeyCode};
    await cdp("Input.dispatchKeyEvent", {type:"rawKeyDown", ...event});
    await cdp("Input.dispatchKeyEvent", {type:"keyUp", ...event});
  };
  for (const width of [390, 1280]) {
    await viewport(width);
    await click('#tools a[href="#catalog"]');
    await waitFor(width + "px 已进入功能与影响", 'Bench.state.room === "catalog"');
    const depth = await evalJs('history.length');
    await evalJs('document.querySelector("a.skip").focus()');
    await keypress("Enter", "Enter", 13);
    await evalJs("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))");
    const actual = await evalJs(`({
      hash: location.hash, room: Bench.state.room, depth: history.length,
      targetVisible: !Bench.$("catalog").hidden && Bench.$("workshop").hidden,
      current: Bench.$("tools").querySelector('[aria-current=page]')?.hash,
      focus: document.activeElement.id
    })`);
    check(width + "px 跳到工作区保留当前高级工具",
      actual.hash === "#catalog" && actual.room === "catalog" && actual.depth === depth &&
      actual.targetVisible && actual.current === "#catalog" && actual.focus === "main",
      JSON.stringify(actual));
    await keypress("Tab", "Tab", 9);
    check(width + "px 跳转后 Tab 进入工作区内容",
      await evalJs('Bench.$("main").contains(document.activeElement) && document.activeElement !== Bench.$("main")'));
  }
  await cdp("Emulation.clearDeviceMetricsOverride");
  await click('#tools a[href="#workshop"]');
  await waitFor("返回固件定制再验证其配置", 'Bench.state.room === "workshop"');
  // An instant dry run can finish before the first response. Exercise a real
  // browser timer as well, including its Window receiver requirement.
  await evalJs(`(() => {
    window.pollStates = [];
    const monitor = new BenchModel.JobMonitor(async id => ({job_id:id, status:"done"}),
      job => pollStates.push(job.status));
    monitor.follow({job_id:"fixture", status:"running"});
  })()`);
  await waitFor("进行中的刷写任务可轮询至完成", "pollStates.join(',') === 'running,done'", 5000);
  check("全部机型由本地目录提供",await evalJs(`
    document.querySelectorAll('#registry [data-device]').length === Bench.state.rows.length &&
    new Set([...document.querySelectorAll('#registry [data-device]')].map(e=>e.dataset.device)).size === Bench.state.rows.length &&
    ['v1midc', 'v1midn', 'v1mids', 'v1midf', 'v1mido'].every(id => Bench.row(id)?.id === id)`));
  check("高级工坊按候选编号和协议显示版本", await evalJs(`(() => {
    const labels = ["ad200a", "x2tc", "x2ts"].map(id => Bench.workshop.labelFor(Bench.row(id)));
    return labels[0].includes("候选 2") && labels[1].includes("G3 V2.0") &&
      labels.every(label => !/VerA|Z0[12]|贴纸/.test(label)) &&
      Bench.state.rows.filter(r => BenchModel.matches(r, "X2T S 候选 2")).map(r => r.id).join() === "x2ts";
  })()`));
  for (const id of ["it32", "it32r", "it32_wz"]) {
    await evalJs(`void Bench.workshop.showDevice(Bench.row(${JSON.stringify(id)}))`);
    await waitFor("打开当前构建的联动说明", 'Bench.$("sheet").open');
    const labels = await evalJs(`[
      Bench.$("sheetBody").textContent.includes("本次构建：TTL 页第二行，中文机身显示「同步」"),
      !Bench.$("sheetBody").textContent.includes("TX Link"),
      Bench.row(${JSON.stringify(id)}).capabilities.radio.mode_link_entry === "TTL 页 / TX Link"]`);
    check("构建详情使用中文联动提示：" + id, labels.every(Boolean), JSON.stringify(labels));
    await click("#dismiss");
    await waitFor("关闭并清理当前详情", '!Bench.$("sheet").open && Bench.$("sheet").onclose === null');
  }
  for (const [id, label, raw] of [
    ["x2tc", "C.Fn → TTL TX（机身字样）", "C.Fn / TTL TX"],
    ["xpro2c", "KEY → TTL TX（机身字样）", "按 MENU，在 C.Fn 中转过 KEY → TTL TX"],
  ]) {
    await evalJs(`void Bench.workshop.showDevice(Bench.row(${JSON.stringify(id)}))`);
    await waitFor("打开机身操作说明", 'Bench.$("sheet").open');
    const labels = await evalJs(`(() => {
      const fold = [...Bench.$("sheetBody").querySelectorAll("details")]
        .find(d => d.querySelector("summary")?.textContent === "机内操作与保存方式");
      fold.querySelector("summary").click();
      const tip = [...fold.querySelectorAll("dd")].find(d=>d.textContent.includes(${JSON.stringify(label)}));
      return [
        fold.open && tip && tip.getClientRects().length > 0,
        Bench.row(${JSON.stringify(id)}).options.find(o=>o.id==="native_ttl").label === "TTL 发射",
        Bench.row(${JSON.stringify(id)}).capabilities.radio.preference_path === ${JSON.stringify(raw)},
      ];
    })()`);
    check("机身操作说明使用实际按键字样：" + id, labels.every(Boolean), JSON.stringify(labels));
    await click("#dismiss");
    await waitFor("关闭并清理当前详情", '!Bench.$("sheet").open && Bench.$("sheet").onclose === null');
  }
  // Intercept all live endpoints before entering any tool. Only the synthetic dry-run job reaches the server.
  await evalJs(`(() => {
    const fetchLocal=window.fetch;
    const api=data=>Promise.resolve(new Response(JSON.stringify({ok:true,...data}),{headers:{"Content-Type":"application/json"}}));
    window.requests=[];
    window.deliverFile = bytes => {
      const transfer = new DataTransfer();
      transfer.items.add(new File([new Uint8Array(bytes)],'example.bin'));
      window.chooser.files=transfer.files;
      window.chooser.dispatchEvent(new Event('change'));
    };
    const open=HTMLInputElement.prototype.click;
    HTMLInputElement.prototype.click=function() {
      if(this.type==='file') window.chooser=this;
      else open.call(this);
    };
    window.byText=(label,scope='#station') => [...document.querySelectorAll(scope+' button')].find(b=>b.textContent.trim()===label);
    window.fetch=(url,init={})=>{
      const path=String(url);
      if (!path.startsWith('/api/flasher/') && path !== '/api/generate') return fetchLocal(url,init);
      const body=init.headers?.['Content-Type']==='application/json' ? JSON.parse(init.body) : {};
      window.requests.push({path,body});
      if(path==='/api/generate') {
        if (${Boolean(opts.all || opts.only)}) return fetchLocal(url,init);
        const files=body.devices.map(id=>({device:id,name:id,filename:id+'_keyD789.bin',patch_count:4,
          size:1024,sha256:'b'.repeat(64),verify_results:[{ok:true,msg:'TTL RX：AUTO / TTL TX：STD + TTL Proto (fmt_RX / TTL_TX)'}]}));
        return api({build:{id:'fixture',created:'2026-01-01',key:{hex:'0xD789'},verify:true,files}});
      }
      if(path==='/api/flasher/scan-match') return api({devices:[1,2].map(n=>({id:'item'+n,hardware_key:'v'+n,
        protocol:'G3',driver_status:'ready',description:'虚拟设备 '+n,match:{confidence:'protocol_only'}}))});
      if(path==='/api/flasher/catalog') return api({source:'https://example.invalid/catalog',version:'test',targets:[
        {id:'ad200a',model:'AD200 Pro',filename:'AD200A.dfu',sha256:'a'},
        {id:'x2ts',model:'X2T-S',mount:'S',board:'Z01',filename:'X2T-Z01.bin',sha256:'b'}
      ]});
      if(path==='/api/flasher/download') {
        if(!body.base) return api({base_required:{base_name:'X2T.bin',base_size:4,base_sha256:'abc'}});
        return api({token:'assembled',firmware:{valid:true,protocol:'G3',filename:'assembled.bin',sha256:'b'}});
      }
      if(path==='/api/flasher/inspect' || path.startsWith('/api/flasher/status/') ||
          path==='/api/flasher/start' && body.dry_run===true) return fetchLocal(url,init);
      throw Error('Blocked a non-simulated operation: '+path);
    };
    return true;
  })()`);
  const demo = await evalJs("Bench.demo");
  await click('[data-device="x3s"]');
  await click('[data-device="x3pros"]');
  await click('#nextStage');
  check("进入配置后只显示当前步骤",await evalJs('Bench.$("select").hidden && !Bench.$("configure").hidden && Bench.$("export").hidden'));
  await change('[data-batch="touch_ui"]',"off");
  await click('#tools a[href="#catalog"]');
  await waitFor("打开功能说明而不提交批量调整", '!Bench.$("catalog").hidden');
  await click('#tools a[href="#workshop"]');
  await waitFor("返回相同选择时保留未提交的批量草稿",
    'Bench.state.stage==="configure" && !Bench.$("workshop").hidden && document.querySelector("[data-batch=touch_ui]").value==="off" && !Bench.$("applyBatch").disabled');
  check("批量草稿没有直接应用", await evalJs('!Object.hasOwn(Bench.workshop.settings("x3pros"),"touch_ui")'));
  await change('[data-batch="touch_ui"]',"");
  check("X3 有默认开启的预设开关",await evalJs('document.querySelector("[data-option=preset]").checked'));
  await click('[data-option=preset]');
  await waitFor("关闭预设后构建和功能摘要同步",
    `!Bench.state.busy && Bench.workshop.settings("x3s").preset === false && !document.querySelector("[data-option=preset]").checked &&
      Bench.$("effect").textContent.includes("需开启")`);
  await click('[data-option=preset]');
  await waitFor("恢复预设后重新显示槽位",`!Bench.state.busy && /P1.*P4/.test(Bench.$("effect").textContent)`);
  await change("#activeModel","x3pros");
  check("X3 Pro 使用内置预设，无无效开关",await evalJs(`
    !document.querySelector('[data-option=preset]') && /P1.*P8/.test(Bench.$("effect").textContent)`));
  for (const mode of ["id99","keybtn"]) {
    await change("[data-option=mode]", mode);
    await waitFor("切换 X3 Pro S 构建模式 " + mode,
      `!Bench.state.busy && Bench.workshop.effective(Bench.row("x3pros")).after?.mode === ${JSON.stringify(mode)}`);
    await evalJs('void Bench.workshop.showDevice(Bench.row("x3pros"))');
    await waitFor("打开当前构建的操作说明", 'Bench.$("sheet").open');
    const text = await evalJs(`[...Bench.$("sheetBody").querySelectorAll("details")]
      .find(d=>d.querySelector("summary")?.textContent==="机内操作与保存方式")?.textContent || ""`);
    check("操作说明跟随当前构建 " + mode, mode === "id99" ?
      text.includes("无线 ID 99") && text.includes("原版 TTL") && text.includes("抗重放") :
      text.includes("KEY Mode") && !text.includes("无线 ID 99 启用配对"));
    await click("#dismiss");
    if (mode === "id99") {
      check("ID=99 默认提供 STEP 入口", await evalJs(`(() => {
        const opt = document.querySelector('[data-option="native_ttl"]');
        const cfg = Bench.workshop.effective(Bench.row("x3pros"));
        return !document.querySelector('[data-option="id99_ttl"]') && opt && opt.checked && cfg.capabilities.ttl_menu.tx.enabled === true;
      })()`));
      await evalJs('void Bench.workshop.showDevice(Bench.row("x3pros"))');
      await waitFor("ID=99 TTL 说明提供 STEP 入口", `Bench.$("sheet").open &&
        Bench.$("sheetBody").textContent.includes("在 STEP 页点按 TTL")`);
      await click("#dismiss");
      await click('[data-option="native_ttl"]');
      await waitFor("关闭后恢复 ID=99 原版 TTL", `!Bench.state.busy &&
        Bench.workshop.effective(Bench.row("x3pros")).capabilities.ttl_menu.tx.enabled === false`);
      await click('[data-option="native_ttl"]');
      await waitFor("恢复后重新开放 ID=99 TTL 入口", `!Bench.state.busy &&
        Bench.workshop.effective(Bench.row("x3pros")).capabilities.ttl_menu.tx.enabled === true`);
    }
  }
  await click('[data-option=touch_ui]');
  await waitFor("关闭增强触屏入口后 STEP 的 TTL 仍可用",`!Bench.state.busy &&
    Bench.workshop.settings('x3pros').touch_ui === false &&
    Bench.workshop.effective(Bench.row("x3pros")).capabilities.ttl_menu.tx.enabled === true &&
    Bench.workshop.effective(Bench.row("x3pros")).capabilities.radio.preference_path === "STEP 页 / TTL"`);
  await change("[data-batch=touch_ui]","on");
  await click("#applyBatch");
  await waitFor("批量更改需先预览","Bench.$('sheet').open");
  await click("#sheetActions .primary");
  await waitFor("批量操作保留单机明确关闭项",`!Bench.$("sheet").open && !document.querySelector('[data-option=touch_ui]').checked`);
  await click("#ttl-switch-hint summary");
  check("TTL 发射与接收帮助覆盖默认值、混用和机型入口",await evalJs(`(() => {
    const box=Bench.$('ttl-switch-hint');
    return box.open && ["TTL 发射 → 原版协议","TTL 发射 → 增强协议","TTL 接收 → 增强",
      "选「标准」只接收标准指令","关闭抗重放","KEY OFF","X3 Pro","iT30 Pro","V100","V480","TTL / POWER"]
      .every(label=>box.innerText.includes(label));
  })()`));
  for (const width of [320,390,768,1200]) {
    await viewport(width);
    check(width + "px 下选项与帮助不横向溢出",await evalJs("document.documentElement.scrollWidth<=innerWidth"));
  }
  await viewport(390);
  check("窄屏高级工具仍有 GitHub 项目入口，无强制提示",await evalJs(`(() => {
    const link = document.querySelector(".compact-project");
    return link.offsetWidth > 0 && !document.querySelector(".project-link").offsetWidth &&
      link.href === "https://github.com/VailElla/LumaFlash" && link.target === "_blank" &&
      link.relList.contains("noopener") && link.relList.contains("noreferrer") &&
      !document.querySelector("dialog[open]");
  })()`));
  await viewport(1440,1050);
  check("宽屏高级工具使用常驻侧栏链接",await evalJs(`
    document.querySelector(".project-link").offsetWidth > 0 &&
    !document.querySelector(".compact-project").offsetWidth`));
  for (const [width, visible, hidden] of [[320, ".compact-feedback", ".feedback-link"],
      [1440, ".feedback-link", ".compact-feedback"]]) {
    await viewport(width);
    check(width + "px 高级工具的反馈入口直达 Issues 列表",await evalJs(`(() => {
      const link = document.querySelector(${JSON.stringify(visible)});
      let picked = null;
      link.addEventListener("click", event => {
        event.preventDefault();
        picked = event.currentTarget.href;
      }, {once:true});
      link.click();
      return link.offsetWidth > 0 && !document.querySelector(${JSON.stringify(hidden)}).offsetWidth &&
        picked === "https://github.com/VailElla/LumaFlash/issues" &&
        link.target === "_blank" && link.relList.contains("noopener") && link.relList.contains("noreferrer") &&
        !document.querySelector("dialog[open]") && document.documentElement.scrollWidth <= innerWidth;
    })()`));
  }
  await click("#ttl-switch-hint summary");
  await waitFor("配对值验证与同步字",`Bench.$('keyText').value === 'D789' && Bench.$('validation').textContent.includes('SYNC1 0xD7')`);
  if (opts.only || opts.all) {
    if (demo) throw Error("演示模式不能验证实际固件生成。");
    if (opts.only && !/^[a-zA-Z0-9_-]+$/.test(opts.only)) throw Error("无效的设备 ID");
    await click("#clear");
    if (opts.only) await click('[data-device="' + opts.only + '"]');
    else await click("#selectAll");
    const unavailable = await evalJs("Bench.selected().filter(d=>!d.firmware.matches).map(d=>d.id)");
    if (unavailable.length) throw Error("实际生成需要已核对的本机底包，缺少 " + unavailable.join("、"));
    await evalJs('Bench.$("autoFetch").checked=false');
  }
  await click('[data-stage=export]');
  check("输出清单与所选数量一致", await evalJs("Bench.$('plan').querySelectorAll('details').length === Bench.selected().length"));
  if (!demo && !opts.only && !opts.all) {
    // The mock generation endpoint does not require private inputs. Exercise
    // the missing-input path first, then model the matching local files.
    await evalJs(`(() => {
      window.originalInputs = Bench.selected().map(d => [d, d.firmware]);
      for (const [d] of window.originalInputs)
        d.firmware = {...d.firmware, matches:false, fetchable:false};
    })()`);
    await click("#generate");
    await waitFor("缺底包时不提交生成请求", `!Bench.$("fault").hidden &&
      Bench.$("fault").textContent.includes("请先导入匹配底包") &&
      !window.requests.some(r=>r.path==="/api/generate")`);
    await evalJs(`(() => {
      for (const [d] of window.originalInputs) d.firmware = {...d.firmware, matches:true};
    })()`);
  }
  await click("#generate");
  await evalJs("new Promise(r=>setTimeout(r,200))");
  if (await evalJs("Bench.$('sheet').open")) await click("#sheetActions .danger");
  await waitFor("生成结果可查看","!Bench.state.busy && !!Bench.$('output').children.length");
  if (!demo && !opts.only && !opts.all) {
    await evalJs(`(() => {
      for (const [d, original] of window.originalInputs) d.firmware = original;
      delete window.originalInputs;
    })()`);
  }
  if (demo) {
    check("演示不伪造可下载固件",await evalJs(`Bench.$('output').innerText.includes('未生成固件') &&
      !Bench.$('output').querySelector('a') && !window.requests.length`));
    return;
  }
  check("所有文件默认收起，整包下载入口突出",await evalJs(`document.querySelectorAll('.build-file').length===Bench.selected().length &&
    [...document.querySelectorAll('.build-file')].every(n=>!n.open && n.textContent.includes('.')) &&
    document.querySelector('#output a.all-files').offsetHeight >= 56`));
  await click('.build-file>summary');
  check("可查看摘要、补丁点、离线验证、下载路径",await evalJs(`(() => {
    const card=document.querySelector('.build-file');
    return card.open && /[0-9a-f]{64}/.test(card.innerText) && /补丁点/.test(card.innerText) &&
      /离线验证/.test(card.innerText) && !!card.querySelector('a[download]');
  })()`));
  if (!opts.only && !opts.all) {
    check("普通离线结果中文化并保留可展开的原始验证文本", await evalJs(`(() => {
      const checks=[...document.querySelector('.build-file').querySelectorAll('details')]
        .find(d=>d.firstElementChild.textContent.startsWith('离线验证'));
      checks.firstElementChild.click();
      const raw=checks.querySelector('details');
      const text=checks.querySelector('p').innerText;
      if (!raw || raw.open || !text.includes('TTL 接收：AUTO / TTL 发射：STD + TTL 协议 (fmt_RX / TTL_TX)')) return false;
      raw.firstElementChild.click();
      return raw.open && raw.querySelector('pre').innerText ===
        '通过 · TTL RX：AUTO / TTL TX：STD + TTL Proto (fmt_RX / TTL_TX)';
    })()`));
  }
  check("本次制作的文件集与目标一致",await evalJs(`(() => {
    const sent=window.requests.find(r=>r.path==='/api/generate').body;
    return sent.key==='0xD789' && sent.devices.join()===Bench.selected().map(d=>d.id).join() &&
      (!sent.devices.includes('x3pros') || sent.options.x3pros?.touch_ui===false);
  })()`));
  await click("#sendQueue");
  await waitFor("队列导入不会触发 USB 扫描或写入",`Bench.state.room==='station' &&
    document.querySelectorAll('.queue-row').length===Bench.selected().length &&
    !window.requests.some(r=>r.path.startsWith('/api/flasher/'))`);
  await evalJs('byText("在线清单").click();byText("读取清单").click()');
  await waitFor("读取在线清单",`document.querySelector('[aria-label="选择在线固件"]')?.options.length===2`);
  await evalJs(`(()=>{const q=document.querySelector('#station input[type=search]');q.value='X2T S Z01';q.oninput();byText('下载并校验').click()})()`);
  await waitFor("在线筛选后仅提示底包长度",`!!byText("选择匹配的文件") && Bench.$("station").textContent.includes("4 字节")
    && !Bench.$("station").textContent.includes("X2T.bin")`);
  await evalJs('byText("选择匹配的文件").click();deliverFile([1,2,3])');
  check("错误长度不上传底包",await evalJs("window.requests.filter(r=>r.path.endsWith('/download')).length===1"));
  await evalJs(`byText('选择匹配的文件').click();document.querySelector('#station input[type=search]').oninput();deliverFile([1,2,3,4])`);
  check("更改筛选后旧选择回调失效",await evalJs("window.requests.filter(r=>r.path.endsWith('/download')).length===1"));
  await evalJs('byText("下载并校验").click()');
  await waitFor("可重新选择底包",'!!byText("选择匹配的文件")');
  await evalJs('byText("选择匹配的文件").click();deliverFile([1,2,3,4])');
  await waitFor("底包合成绑定原清单条目",`Bench.$("station").textContent.includes("assembled.bin") &&
    window.requests.some(r=>r.body.base==="AQIDBA==" && r.body.id==="x2ts" && r.body.sha256==="b")`);
  await evalJs(`(() => {
    byText('选择本机固件').click();
    const file=new Uint8Array(8192),view=new DataView(file.buffer);
    view.setUint32(0,0x20004000,true);view.setUint32(4,0x08004101,true);
    deliverFile(file);
  })()`);
  await waitFor("合成固件通过真实解析",`Bench.$("station").innerText.includes("example.bin")`);
  await evalJs('byText("模拟演练").click()');
  await waitFor("G3 虚拟设备刷写完成",`Bench.$("station").innerText.includes("演练完成，未写入真机")`);
  await evalJs('byText("扫描 USB").click()');
  await waitFor("模拟两台设备，不预选真机",`document.querySelector('[aria-label="USB 设备"]')?.value==='' && byText("核对并写入真机").disabled`);
  await change('[aria-label="USB 设备"]',"item1");
  await evalJs('byText("核对并写入真机").click()');
  await waitFor("必须确认文件和机身","Bench.$('sheet').open");
  await click("#sheetActions .danger");
  check("未勾选确认时保留对话框",await evalJs("Bench.$('sheet').open"));
  await click('#sheetBody input[type=checkbox]');
  await change('[aria-label="USB 设备"]',"item2");
  await click("#sheetActions .danger");
  await waitFor("切换设备后原确认无效",`!Bench.$('sheet').open && Bench.$('fault').textContent.includes('改变')`);
  check("全程没有真机请求",await evalJs(`window.requests.filter(r=>r.path.endsWith('/start') ||
    r.path.endsWith('/direct-flash')).every(r=>r.body.dry_run===true)`));

  // Use the local simulator for radio controls, including an inactive AR preference
  // and a build with the AR receive route omitted.
  await evalJs(`(async () => {
    for(const [id,device,role,initial,opts] of [
      ["link-tx","x3pros","TX",false,{}],
      ["link-rx","it30pros","RX",true,{}],
      ["link-pair","ad100proii","RX",false,{anti_replay:false}]]) {
      await Bench.api("/api/sim/nodes",{node_id:id,device_id:device,wireless_mode:role,group:"B",
        channel:18,rf_id:5,firmware_mode:"patched",key_enabled:initial,options:opts,
        anti_replay:id!=="link-pair"});
    }
    window.linkToggle=()=>[...document.querySelectorAll("#sim label.check-line")]
      .find(n=>n.textContent==="模式联动")?.querySelector("input");
    window.linkMode=id=>document.querySelector('#sim [data-unit="'+id+'"] small')?.textContent.split(" · ").at(-1);
    location.hash="sim";
  })()`);
  await waitFor("实验页载入模式联动场景", '!!document.querySelector("#sim [data-unit=link-tx]")');
  await click('#sim [data-unit=link-tx]');
  check("保留的抗重放偏好不冒充当前 AR", await evalJs(`linkToggle() && !linkToggle().checked &&
    linkMode("link-tx")==="OFF" && linkMode("link-rx")==="AR" &&
    byText("OFF","#sim").getAttribute("aria-pressed")==="true"`));
  await evalJs("linkToggle().click()");
  await waitFor("开启时接收设备跟随当前有效档", 'linkToggle()?.checked && linkMode("link-rx")==="OFF"');
  await evalJs('byText("AR","#sim").click()');
  await waitFor("仅支持相应档位的设备切为 AR", `linkMode("link-rx")==="AR" &&
    linkMode("link-pair")==="OFF" && linkMode("link-tx")==="AR"`);
  check("实验页不呈现联动帧、成功消息或操作结果", await evalJs(`!Bench.$("toast").textContent.includes("发送完成") &&
    !Bench.$("sim").innerText.includes("上次操作结果") && !Bench.$("sim").innerText.includes("mode_link_")`));
  await click("#sim [data-unit=link-pair]");
  check("关闭 AR 的接收设备没有无效控件",await evalJs(`!linkToggle() && !byText("AR","#sim") &&
    !!byText("KEY","#sim") && !!byText("OFF","#sim")`));
  await evalJs(`(() => {
    const fetchLocal = window.fetch;
    const frames = [{seq:99, tx_label:"测试机位", channel:1, sync_hex:"0x1234", burst_tag:"fixture",
      deliveries:[{label:"测试灯", status:"accepted", reason:"记录 TX_ID=2"}]}];
    window.fetch = (url, init) => url !== "/api/sim/rf/log?limit=200" ? fetchLocal(url, init) :
      Promise.resolve(new Response(JSON.stringify({ok:true,frames}),{headers:{"Content-Type":"application/json"}}));
    byText("刷新","#actions").click();
  })()`);
  await waitFor("实验页载入诊断文字样本", `[...document.querySelectorAll("#sim summary")]
    .some(n => n.textContent.startsWith("#99 ·"))`);
  await evalJs(`(() => {
    const label = [...document.querySelectorAll("#sim summary")].find(n => n.textContent.startsWith("#99 ·"));
    label.parentElement.closest("details").open = true;
    label.parentElement.parentElement.closest("details").open = true;
  })()`);
  await waitFor("实验页显示中文机位但原始 JSON 未变", `[...document.querySelectorAll("#sim details")]
    .some(n => n.querySelector("summary")?.textContent.startsWith("#99 ·") &&
      n.querySelector(".hint")?.textContent.includes("记录 发射机位 2") &&
      n.querySelector("pre")?.textContent.includes("记录 TX_ID=2"))`);

  if (!await evalJs("Bench.demo")) {
    // Hold a local history response to exercise repeated clicks before it returns.
    await evalJs(`(() => {
      const fetchLocal=window.fetch;
      const reply=data=>new Response(JSON.stringify({ok:true,...data}),{headers:{"Content-Type":"application/json"}});
      const file={device:"ad100",filename:"local-fixture.bin",sha256:"a".repeat(64),size:2};
      const build={id:"history-fixture",created:"本地生成样本",files:[file]};
      window.historyProbe={count:0,unblock:null,restore:()=>{window.fetch=fetchLocal;}};
      window.fetch=(url,init)=>{
        if (url==="/api/builds") return Promise.resolve(reply({builds:[build]}));
        if (url==="/api/builds/history-fixture") {
          historyProbe.count++;
          return new Promise(resolve=>{historyProbe.unblock=()=>resolve(reply(build));});
        }
        return fetchLocal(url,init);
      };
    })()`);
    try {
      await click('#tools a[href="#history"]');
      await waitFor("可打开本地生成记录清单",
        'document.querySelector("#history section button")?.textContent === "查看清单"');
      await click("#history section button");
      await waitFor("清单加载中提示清晰",
        'document.querySelector("#history section button").getAttribute("aria-busy") === "true"');
      await click("#history section button");
      check("同一清单加载时只发一次请求", await evalJs("historyProbe.count === 1"));
      await evalJs("historyProbe.unblock()");
      await waitFor("一份清单加载完成并保持展开",
        'document.querySelector("#history section button").getAttribute("aria-expanded") === "true" && !document.querySelector("#history section .stack").hidden');
      check("下载入口仍指向相同记录",
        await evalJs('[...document.querySelectorAll("#history section a")].some(a => new URL(a.href).pathname === "/api/builds/history-fixture/local-fixture.bin")'));
      await click("#history section button");
      await waitFor("收起生成清单",
        'document.querySelector("#history section button").getAttribute("aria-expanded") === "false"');
      await click("#history section button");
      await waitFor("重新展开已读取的同一清单",
        'document.querySelector("#history section button").getAttribute("aria-expanded") === "true" && historyProbe.count === 1');
    } finally {
      await evalJs("historyProbe.restore()");
      await click('#tools a[href="#sim"]');
      await waitFor("回到原工具页", '!Bench.$("sim").hidden');
    }
  }
}
