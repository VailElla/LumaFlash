/* Coverage without a local firmware requirement. The real scene still handles every flash. */
// Render actual server-projected builds in the same inspector used on the practice desk.
// The two desk cards supply the TX/RX layout; no device or firmware image is needed.
export async function ttlSelectorChecks({evalJs, check}) {
  const result = await evalJs(`(async () => {
    const inspectRole = (card, caps, mode, label) => {
      inspector({...card, data:{...card.data, capabilities:caps, firmware_mode:mode}});
      return [...$("capControls").querySelectorAll("label")].some(l =>
        l.firstChild.textContent === label && l.querySelector("select"));
    };
    const tx = cards.get(current()), rx = cards.get(rig.lamps[0]);
    const cases = [
      ["x3pros",{native_ttl:true,touch_ui:false},true,false],
      ["x3pros",{native_ttl:true,touch_ui:true},true,false],
      ["it30pros",{native_ttl:true,tx_gr_scroll:false},true,true],
      ["it30pros",{native_ttl:false,tx_gr_scroll:false},false,true],
      ["it30pros",{native_ttl:false,tx_gr_scroll:true},false,true],
      ["it30pros",{native_ttl:true,tx_gr_scroll:true},true,true],
      ["x3c",{canon_ttl:false},false,false],
      ["x3c",{canon_ttl:true},true,false],
      ["xprop",{native_ttl:false},false,false],
      ["xprop",{native_ttl:true},true,false],
      ["tt350p",{native_ttl:false},false,false],
      ["tt350p",{native_ttl:true},true,true],
      ["v350s",{native_ttl:true},true,true],
      ["v350s",{native_ttl:false},false,false],
      ["x1rs",{},false,false],
      ["p2400",{},false,false]
    ];
    try {
      for (const [device,edits,txOn,rxOn] of cases) {
        const {capabilities:caps} = await request("/api/options/preview",{device,edits});
        const hasHead = ["it30pros", "tt350p", "v350s"].includes(device);
        if (caps.linear_head !== (txOn && hasHead)) return device + " linear_head";
        const txLabel = hasHead && !tx.data.x5_sha256 ? "TTL 发射与本灯" : "TTL 发射";
        for (const mode of ["patched","original"]) {
          if (inspectRole(tx,caps,mode,txLabel) !== (mode === "patched" && txOn) ||
              inspectRole(tx,caps,mode,txLabel === "TTL 发射" ? "TTL 发射与本灯" : "TTL 发射") ||
              inspectRole(rx,caps,mode,"TTL 接收") !== (mode === "patched" && rxOn))
            return device + " " + JSON.stringify(edits) + " " + mode;
        }
      }
      return "ok";
    } finally { $("capControls").replaceChildren(); }
  })()`);
  check("TTL 收发选择器遵循面板入口与当前构建", result === "ok", result);
  const readout = await evalJs(`(() => {
    const card = cards.get(current());
    const frame = {seq:1, tx_node_id:card.id, deliveries:[{
      node_id:card.id, status:"accepted", reason:"验签通过 (CTR=1 TX_ID=2)"
    }], sync_hex:"0x1234", pktlen:12, payload_hex:"AABB",
      summary:"记录 TX2", burst_tag:"flash"};
    try {
      inspect({...card, log:[frame], packets:[]});
      const history = $("frameList").textContent;
      const stats = $("radioInfo").textContent;
      return [history.includes("记录 发射机位 2"), history.includes("CTR=1 发射机位 2"),
        !history.includes("TX"), history.includes("AABB"), stats.includes("发射 "),
        !stats.includes("发送 "), frame.summary === "记录 TX2"];
    } finally {
      $("deviceView").close();
      $("frameList").replaceChildren();
    }
  })()`);
  check("诊断文字用中文区分发射和接收，原始帧保留", readout.every(Boolean), JSON.stringify(readout));
}

export async function lightingAndPresetChecks({evalJs, check}) {
  const result = await evalJs(`(async () => {
    const {session} = await request(endpoint,{op:"begin"});
    const root = $("capControls");
    const findInput = name => [...root.querySelectorAll("label")]
      .find(l => l.firstChild.textContent === name)?.querySelector("input");
    const hasInput = name => Boolean(findInput(name));
    const colorRange = (min,max,step,invalid) => {
      const input = findInput("色温 · K");
      if (!input || input.min !== String(min) || input.max !== String(max) ||
          input.step !== String(step) || !input.parentElement.textContent.includes(min + "–" + max + " K · 每档 " + step + " K"))
        return false;
      input.value = invalid;
      if (input.checkValidity()) return false;
      for (const value of [min, min + step, max]) {
        input.value = value;
        if (!input.checkValidity()) return false;
      }
      input.value = min + step / 2;
      return !input.checkValidity();
    };
    const button = name => [...root.querySelectorAll("button")].some(b => b.textContent === name);
    const attach = async (model,firmware,role,card = {}) => {
      const item = {model,firmware,channel:1,radioId:0,powers:{A:"1/16"},...(role === "rx" ? {group:"A"} : {})};
      const {node} = await request(endpoint,{op:"attach",session,node:role+"1",config:item});
      Object.assign(card,{item,data:node});
      inspector(card);
      return card;
    };
    try {
      await attach("ad100proii","patched","rx");
      if (hasInput("色温 · K") || button("设色温") || !button("开启造型灯闪光模式")) return "AD100 Pro II";
      await attach("v100s","original","rx");
      if (hasInput("色温 · K") || button("设色温")) return "V100-S RX";
      await attach("ad300","patched","rx");
      if (!colorRange(3000,6000,500,5700) || !button("设色温")) return "AD300 色温";
      await attach("ad200proii_mask","patched","rx");
      if (!colorRange(2800,6000,100,8500) || !button("设色温")) return "AD200 Pro II 色温";
      await attach("v100s","patched","tx");
      if (!colorRange(1800,10000,100,10100) || !button("设色温")) return "V100-S Gr 色温";
      await attach("x2ts","patched","tx");
      if (!colorRange(1800,10000,100,1700) || button("设色温") || !button("造型灯色温")) return "X2T-S 菜单预览";
      const lampSelect = label => [...root.querySelectorAll("label")]
        .find(l => l.firstChild.textContent === label)?.querySelector("select");
      const head = lampSelect("造型灯组");
      if (!head || [...head.options].map(o => o.value).join("") !== "ABCDEF" || lampSelect("灯组"))
        return "X2T-S 默认造型灯组选错：" +
          [...(lampSelect("灯组")?.options || [])].map(o => o.value).join("");
      const presetSlot = () => [...root.querySelectorAll("label")]
        .find(l => l.firstChild.textContent === "预设槽")?.querySelector("select");
      const four = await attach("x1tc","patched","tx");
      if (presetSlot()?.options.length !== 4) return "X1T-C 四槽预设";
      presetSlot().value = "4";
      presetSlot().dispatchEvent(new Event("change"));
      inspector(four);
      if (presetSlot()?.value !== "4") return "同一机型应保持 P4";
      const three = await attach("tt350s","patched","tx",four);
      if (presetSlot()?.options.length !== 3 || presetSlot().value !== "1") return "从四槽切换到三槽后应选可用 P1";
      if (!button("保存分组") || !button("调用分组")) return "TT350-S 预设";
      const action = {op:"action", session, node:"tx1", generation:three.data.generation,
        params:{slot:Number(presetSlot().value)}};
      const saved = await request(endpoint,{...action,action:"save_scene"});
      if (!saved.node.scene_slots_used.includes(1)) return "切换后 P1 未能保存";
      await request(endpoint,{...action,action:"load_scene"});
      const enhanced = await attach("x3c","patched","tx");
      const shooting = () => [...root.querySelectorAll("details")].find(d => d.firstChild.textContent === "分组与拍摄").textContent;
      if (!shooting().includes("布光预设 · 4 槽")) return "X3-C 增强预设";
      await attach("x3c","original","tx");
      if (shooting().includes("预设")) return "X3-C 原版误报预设";
      const {capabilities} = await request("/api/options/preview",{device:"x3c",edits:{preset:false}});
      inspector({...enhanced,data:{...enhanced.data,capabilities}});
      if (!shooting().includes("当前构建未启用") || shooting().includes("4 槽")) return "X3-C 关闭预设";
      return "ok";
    } finally {
      root.replaceChildren();
      await request(endpoint,{op:"end",session});
    }
  })()`);
  check("造型灯色温与预设遵循设备角色和构建", result === "ok", result);
}

export async function x3proBuildChecks({evalJs, check}) {
  const result = await evalJs(`(async () => {
    const target = document.querySelector("#senderSettings [data-field=model]");
    const saved = target.value;
    const choose = (element, value) => {
      element.value = value;
      element.dispatchEvent(new Event("change", {bubbles:true}));
    };
    const select = title => [...$("capControls").querySelectorAll("label")]
      .find(l => l.firstChild.textContent === title)?.querySelector("select");
    const button = title => [...$("capControls").querySelectorAll("button")]
      .find(b => b.textContent === title);
    const apply = () => button("应用并重启").click();
    const pair = async (card, selection) => {
      button(selection).click();
      await card.dispatchDone;
      inspector(card);
    };
    try {
      choose(target, "x3pros");
      const card = cards.get(current());
      await card.wait;
      inspector(card);
      const mode = () => select("密钥开关方式");
      const buildTtl = () => $("capControls").querySelector("[data-build-option=native_ttl]");
      const buildSecret = () => [...$("capControls").querySelectorAll("label")]
        .find(l => l.firstChild.textContent === "AR 安全密钥")?.querySelector("input");
      const enhancedTouch = () => select("独立触摸屏 KEY Mode 入口 + 主屏金黄 KEY 徽标");
      if (!mode() || select("ID=99 线性 TTL") || buildTtl()?.value !== "true" || buildSecret()?.disabled) return "默认配置";
      if (card.data.displayExecution !== "firmware") return "缺少本地底包";
      choose(enhancedTouch(), "false");
      apply();
      await card.wait;
      if (card.data.capabilities.radio.touch_key) return "独立 KEY 简洁界面未应用";
      inspector(card);
      await pair(card, "AR");
      if (!card.data.anti_replay_active) return "保护模式没有激活";
      const generation = card.data.generation;
      choose(mode(), "id99");
      if (buildTtl().disabled || buildTtl().value !== "true" || buildSecret().disabled ||
          button("应用并重启").disabled || enhancedTouch().disabled || enhancedTouch().value !== "false" ||
          !$("capControls").textContent.includes("仅关闭 KEY 并将无线 ID 设为 99 时兼容双发"))
        return "兼容构建未保留保护、简洁界面或默认 TTL 选项";
      if (card.data.generation !== generation || !card.data.anti_replay_active || card.busy)
        return "仅选择兼容构建就修改了原设备";
      apply();
      await card.wait;
      inspector(card);
      if (card.data.displayExecution !== "firmware" || card.data.radioPolicy.pairing !== "id99"
          || !card.data.radioPolicy.ar_selectable || !card.data.anti_replay_active || card.data.dual_send)
        return "兼容镜像未保留抗重放或误启双发";
      if (!select("TTL 发射") || card.data.ttl_protocol !== "standard" ||
          card.data.capabilities.radio.touch_key || credentials.get(card.item).options.touch_ui !== false)
        return "兼容镜像未保留简洁界面、原版 TTL 或切换入口";
      if (!select("模式联动") || button("AR")?.getAttribute("aria-pressed") !== "true" ||
          !button("KEY") || !button("OFF")) return "兼容镜像缺少模式联动或配对菜单";
      choose(select("无线 ID"), "99");
      await card.dispatchDone;
      inspector(card);
      if (card.data.rf_id !== 99 || card.data.dual_send) return "仅切换无线 ID 就启用了双发";
      await pair(card, "OFF");
      if (card.data.anti_replay_active || !card.data.dual_send) return "关闭 KEY 后未按无线 ID 99 双发";
      choose(select("无线 ID"), "0");
      await card.dispatchDone;
      inspector(card);
      if (card.data.dual_send) return "离开无线 ID 99 后仍然双发";
      choose(buildTtl(), "false");
      choose(mode(),"keybtn");
      if (buildTtl().disabled || buildTtl().value !== "false") return "切换模式改变了 TTL 发射选择";
      if (enhancedTouch()?.disabled || enhancedTouch()?.value !== "false")
        return "经过兼容构建后丢失独立 KEY 的简洁界面选择";
      apply();
      await card.wait;
      if (card.data.displayExecution !== "firmware" || card.data.radioPolicy.pairing !== "key"
          || !card.data.radioPolicy.ar_selectable || card.data.dual_send) return "独立 KEY 镜像未启用";
      if (card.data.capabilities.radio.touch_key) return "独立 KEY 简洁界面未恢复";
      if (card.data.capabilities.ttl_menu.tx.enabled) return "关闭后仍编入 TTL 发射";
      return "ok";
    } finally {
      $("capControls").replaceChildren();
      const card = cards.get(current());
      credentials.delete(card.item);
      choose(document.querySelector("#senderSettings [data-field=model]"), saved);
      await cards.get(current()).wait;
    }
  })()`);
  if (result === "缺少本地底包") check("X3 Pro S 可选模拟镜像（当前缺少原版底包）", true);
  else check("X3 Pro S 能重建不同的兼容和独立 KEY 模拟镜像", result === "ok", result);
}

export async function multiEditorChecks({evalJs, check}) {
  const result = await evalJs(`(async () => {
    const card = cards.get(current());
    const input = title => [...$("capControls").querySelectorAll("label")]
      .find(l => l.firstChild.textContent === title)?.querySelector("input");
    const change = (field, value) => {
      field.value = value;
      field.dispatchEvent(new Event("change",{bubbles:true}));
    };
    try {
      inspect(card);
      for (const [title, field, max, wrong] of [
        ["频闪次数","multi_times",40,41], ["频率 · Hz","multi_hz",100,101]
      ]) {
        const el = input(title);
        if (!el || el.min !== "1" || el.max !== String(max) || el.step !== "1") return title + " 范围";
        const before = card.data[field], previous = card.dispatchDone;
        change(el, wrong);
        if (el.checkValidity() || card.dispatchDone !== previous || card.data[field] !== before) return title + " 越界";
        change(el, max);
        await card.dispatchDone;
        if (card.data[field] !== max) return title + " 应用";
      }
      const sent = await dispatch(card, "action", {action:"multi_fire", params:{}});
      const pulses = sent?.result?.remote_pulses_us;
      if (pulses?.length !== 40 || pulses[39] !== 390000) return "40 次 / 100 Hz";
      return "ok";
    } finally {
      $("deviceView").close();
      resetScene();
      await Promise.all(allCards().map(item => cards.get(item).wait));
    }
  })()`);
  check("频闪编辑器按 40 次 / 100 Hz 边界设置，并执行模拟频闪", result === "ok", result);
}

export async function zoomEditorChecks({evalJs, check}) {
  const result = await evalJs(`(async () => {
    const choose = (field,value) => {
      field.value = value;
      field.dispatchEvent(new Event("change",{bubbles:true}));
    };
    const pick = name => [...$("capControls").querySelectorAll("label")]
      .find(l => l.firstChild.textContent === name)?.querySelector("select,input");
    const model = value => choose(document.querySelector('#senderSettings [data-field="model"]'),value);
    try {
      model("v480s");
      const card = cards.get(current());
      await card.wait;
      inspect(card);
      const steps = pick("变焦 · mm");
      if (steps?.tagName !== "SELECT" || steps.value !== "0" || steps.selectedOptions[0].textContent !== "自动") return "自动焦距";
      if ([...steps.options].map(o=>o.value).join() !== "0,24,28,35,50,70,80,105,135,200") return "焦距档位";
      choose(steps, "105");
      await card.dispatchDone;
      if (card.data.groups.A.zoom !== 105 || pick("变焦 · mm").value !== "105") return "A 组 105 mm";
      choose(pick("分组"), "E");
      if (pick("变焦 · mm")) return "V480-S 不支持 E 组变焦";
      model("tt350s");
      await card.wait;
      inspector(card);
      choose(pick("分组"),"A");
      const request = pick("变焦 · mm");
      if (request?.tagName !== "SELECT" || request.value !== "" ||
          !request.parentElement.textContent.includes("单次发送")) return "灯端菜单变焦";
      const dialog = $("deviceView");
      // The browser queues close; reopen before that old event is delivered.
      const previousClose = new Promise(resolve => dialog.addEventListener("close", resolve, {once:true}));
      dialog.close();
      inspect(card);
      await previousClose;
      const before = card.data.groups.A.zoom;
      const lastSequence = card.log[0]?.seq ?? -1;
      choose(pick("变焦 · mm"),"70");
      const completed = card.dispatchDone;
      if (!completed) return "本次变焦未发送";
      await completed;
      const sent = card.log.filter(f => f.seq > lastSequence && f.tx_node_id === card.id &&
        f.payload_hex === "A90AB246");
      if (card.error || sent.length !== 1 || before !== 0 || card.data.groups.A.zoom !== before ||
          pick("变焦 · mm").value !== "") return "单次发送不是已保存焦距";
      choose(pick("分组"),"D");
      if (pick("分组").value !== "D" || pick("变焦 · mm")) return "灯端菜单只支持 A–C";
      model("it32_wz");
      await card.wait;
      await dispatch(card,"configure",{params:{zoom_mm:35}});
      choose(pick("分组"),"A");
      const temporary = pick("变焦 · mm");
      if (temporary?.value !== "0" || !temporary.selectedOptions[0].textContent.includes("跟随 35 mm")
          || !temporary.parentElement.textContent.includes("用于后续拍摄")) return "WZ 临时档缺少跟随说明";
      choose(temporary,"105");
      await card.dispatchDone;
      const fired = await dispatch(card,"action",{action:"shutter_fire",params:{}});
      if (card.data.zoomControls.values.A !== 105 || pick("变焦 · mm").value !== "105" ||
          !fired?.frames.some(f => f.payload_hex === "A90AB269")) return "WZ 临时覆盖没有如实显示";
      choose(pick("变焦 · mm"),"0");
      await card.dispatchDone;
      if (pick("变焦 · mm").value !== "0" || card.data.zoomControls.lens !== 35) return "WZ 还原镜头";
      return "ok";
    } finally {
      $("deviceView").close();
      resetScene();
      await Promise.all(allCards().map(item => cards.get(item).wait));
    }
  })()`);
  check("分组变焦显示真实自动值、固定档位及可用分组", result === "ok", result);
}

export async function interactionChecks({evalJs, cdp, waitFor, check, click, select, ready}) {
  const viewport = async (width, height) => {
    await cdp("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
    await evalJs("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done(true))))");
  };
  const size = "#practice [data-ui-scale]";
  for (const [width,height,scale,preview] of [
    [1134,700,100,"auto"],[960,630,100,"auto"],[1280,720,110,"auto"],[1134,700,125,"small"],
    [768,900,90,"large"],[390,844,125,"auto"],[320,720,150,"auto"]
  ]) {
    await select(size,scale);
    await select("#previewSize",preview);
    await viewport(width,height);
    const common = width >= 960 && scale <= 110;
    const result = await evalJs(`(() => {
      const box=n=>n.getBoundingClientRect();
      const fit=[...document.querySelectorAll("#practice .glass.fit img")].every(img=>{
        const b=box(img),p=box(img.parentElement);
        return b.width>0 && b.height>0 && b.width<=p.width+1 && b.height<=p.height+1 &&
          Math.abs(b.width*img.height/img.width-b.height)<2;
      });
      const visible=["#positions","#heads","#levels","#fire"].every(q=>box(document.querySelector(q)).bottom<=innerHeight+1);
      return document.documentElement.scrollWidth<=innerWidth+1 && fit && (!${common} || visible) &&
        localStorage.getItem("lumaflash:ui-scale")==="${scale}" && localStorage.getItem("lumaflash:preview")==="${preview}";
    })()`);
    check(width+"×"+height+" 整体比例 "+scale+"% · "+preview,result);
  }
  await select(size,100);
  await select("#previewSize","auto");
  await viewport(1134,700);
  check("屏幕与无线诊断默认收起",await evalJs(`
    !/OLED|RGB565|SH1106|显存|分辨率|Tier [123]|ATK [0-9]/i.test(document.querySelector("#practice").innerText) &&
    !document.querySelector("#deviceView .diagnostics").open &&
    !document.querySelector("#practice [data-key=left],#practice [data-key=right]")`));

  // Exercise both the protocol-only desk on CI and the local image-backed desk.
  await click("#positions .inspect");
  await waitFor("主控可切换本机模式", `$("deviceView").open &&
    [...$("capControls").querySelectorAll("button")].some(n => n.textContent === "OFF")`);
  check("只有新版主控显示联动开关，初始关闭，切档保留地址和功率", await evalJs(`(async () => {
    const card=cards.get(current());
    const linked=card.data.firmwareRelease!=="26.12.28.5";
    const toggle=()=>[...$("capControls").querySelectorAll("label")]
      .find(n=>n.firstChild.textContent==="模式联动")?.querySelector("select");
    const option=mode=>[...$("capControls").querySelectorAll("button")]
      .find(n=>n.textContent===mode);
    const before=rig.lamps.map(item=>{
      const {channel,rf_id,group,power}=cards.get(item).data;
      return [channel,rf_id,group,power];
    });
    if(Boolean(toggle())!==linked || card.data.mode_link ||
        option("OFF").getAttribute("aria-pressed")!=="true") return false;
    if(linked) {
      if(toggle().value!=="0") return false;
      toggle().value="1";
      await toggle().onchange();
      if(!card.data.mode_link || toggle().value!=="1") return false;
    }
    for(const mode of ["KEY","AR","OFF","OFF"]) {
      await option(mode).onclick();
      const selected=option(mode);
      if(selected.getAttribute("aria-pressed")!=="true" ||
          getComputedStyle(selected).backgroundColor===getComputedStyle(option(mode==="KEY"?"AR":"KEY")).backgroundColor)
        return false;
      if($("deviceMessage").textContent || !rig.lamps.every((item,i)=>{
        const node=cards.get(item).data;
        const actual=node.anti_replay_active?"AR":node.key_enabled?"KEY":"OFF";
        const expected=linked && node.firmwareRelease!=="26.12.28.5" ? mode : "OFF";
        return actual===expected && node.channel===before[i][0] && node.rf_id===before[i][1] &&
          node.group===before[i][2] && node.power===before[i][3] && !node.flash_count;
      })) return false;
    }
    return [...cards.values()].every(c=>c.log.every(f=>!f.burst_tag?.startsWith("mode_link_")));
  })()`));
  await click("#closeDevice");
  await click("#heads .head-unit:first-child .inspect");
  check("接收端可看本机档位，没有发送开关",await evalJs(`(() => {
    const section=$("capControls");
    return !section.innerText.includes("模式联动") &&
      [...section.querySelectorAll("button")].some(n=>n.textContent==="OFF" && n.getAttribute("aria-pressed")==="true");
  })()`));
  await click("#closeDevice");
  await click("#resetScene");
  await ready();

  const sender = "#positions .select-sender";
  const beforeSenderFocus = await evalJs('({open: $("senderConfig").open, x: scrollX, y: scrollY})');
  const keypress = async (key, code, windowsVirtualKeyCode) => {
    const event = {key, code, windowsVirtualKeyCode};
    await cdp("Input.dispatchKeyEvent", {type:"rawKeyDown", ...event});
    await cdp("Input.dispatchKeyEvent", {type:"keyUp", ...event});
  };
  for (const [width,height] of [[390,844],[960,630]]) {
    await viewport(width,height);
    await click("#addSender");
    await ready();
    const unit = await evalJs(`(() => {
      const title = document.querySelector("${sender}");
      title.focus();
      return title.parentElement.dataset.unit;
    })()`);
    await keypress(" ", "Space", 32);
    await waitFor("键盘已选择第一个主控", `document.querySelector("${sender}").getAttribute("aria-pressed") === "true"`);
    check(width + "px 键盘选择主控后保留可见焦点", await evalJs(`(() => {
      const focused = document.activeElement;
      const bounds = focused.getBoundingClientRect();
      const toolbar = $("practice").querySelector(".page-title").getBoundingClientRect();
      return focused === document.querySelector("${sender}") &&
        focused.parentElement.dataset.unit === ${JSON.stringify(unit)} &&
        bounds.top >= Math.max(0,toolbar.bottom) && bounds.bottom <= innerHeight;
    })()`));
    await keypress("Tab", "Tab", 9);
    check(width + "px 下一次 Tab 继续前进", await evalJs(`
      document.activeElement !== document.body &&
      document.activeElement !== document.querySelector("${sender}")
    `));
    await click("#resetScene");
    await ready();
  }
  await viewport(1134,700);
  await evalJs(`$("senderConfig").open = ${beforeSenderFocus.open};
    window.scrollTo({left:${beforeSenderFocus.x}, top:${beforeSenderFocus.y}, behavior:"instant"});`);

  // A local dial fixture exercises pointer capture without pretending to provide firmware pixels.
  const point = await evalJs(`(() => {
    window.turns=[];
    const knob=Rotary.dial(["left","press","right"],"输入测试",k=>turns.push(k));
    knob.id="rotary-probe";
    Object.assign(knob.style,{position:"fixed",left:"90px",top:"90px",zIndex:99});
    document.body.append(knob);
    const b=knob.getBoundingClientRect();
    return {x:b.x+b.width/2,y:b.y+b.height/2};
  })()`);
  await cdp("Input.dispatchMouseEvent",{type:"mouseWheel",...point,deltaX:0,deltaY:-100});
  await waitFor("滚动转盘前进一步",'turns.join() === "right"');
  await evalJs(`(() => {
    const dial=document.querySelector("#rotary-probe");
    for(let i=0;i<8;i++) dial.dispatchEvent(new WheelEvent("wheel",{deltaY:7,cancelable:true}));
    dial.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",cancelable:true}));
    dial.dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowRight",cancelable:true}));
  })()`);
  check("触控板累计步进与键盘确认",await evalJs('turns.join()==="right,left,left,press,right"'));
  const mouse = (type,x,y,buttons) => cdp("Input.dispatchMouseEvent",{type,x,y,button:"left",buttons,clickCount:1});
  await mouse("mousePressed",point.x,point.y,1);
  await mouse("mouseReleased",point.x,point.y,0);
  check("中心轻点只执行一次按下",await evalJs('turns.splice(5).join()==="press"'));
  await mouse("mousePressed",point.x,point.y,1);
  await mouse("mouseReleased",point.x+22,point.y,0);
  check("快速拖动在松开时落档，不会触发 OK",await evalJs('turns.splice(5).join()==="right,right"'));
  await mouse("mousePressed",point.x,point.y-32,1);
  for(let i=1;i<=8;i++){
    const theta=Math.PI*i/16;
    await mouse("mouseMoved",point.x+32*Math.sin(theta),point.y-32*Math.cos(theta),1);
  }
  await mouse("mouseReleased",point.x+32,point.y,0);
  check("顺时针四分之一圈六格，不含按下",await evalJs('turns.splice(5).join()==="right,right,right,right,right,right"'));
  const touch = (type,x,y) => cdp("Input.dispatchTouchEvent",{type,touchPoints:type==="touchEnd"?[]:[{x,y,id:1}]});
  await touch("touchStart",point.x+32,point.y);
  for(let i=1;i<=8;i++){
    const theta=Math.PI*i/16;
    await touch("touchMove",point.x+32*Math.cos(theta),point.y-32*Math.sin(theta));
  }
  await touch("touchEnd");
  check("触摸逆转六格，不含按下",await evalJs('turns.splice(5).join()==="left,left,left,left,left,left"'));
  check("中心键使用 OK 标识",await evalJs('document.querySelector("#rotary-probe button").textContent==="OK"'));
  await mouse("mousePressed",point.x,point.y-32,1);
  for (const dx of [6,15,30,43,55,70]) await mouse("mouseMoved",point.x+dx,point.y-32,1);
  const before = await evalJs('turns.length');
  await mouse("mouseMoved",point.x+140,point.y-32,1);
  const outside = await evalJs('turns.length');
  await mouse("mouseMoved",point.x+118,point.y-32,1);
  await mouse("mouseReleased",point.x+118,point.y-32,0);
  check("拖出外圈后仍连续跟随，反向两格即停",outside-before>=5 &&
    await evalJs('turns.slice('+outside+').join()==="left,left"&&!document.documentElement.classList.contains("dial-dragging")'));
  check("只支持旋转时没有按压按钮",await evalJs(`(() => {
    document.querySelector("#rotary-probe").remove();
    return !Rotary.dial(["left","right"],"灯",()=>{}).querySelector("button");
  })()`));

  check("桌面 GitHub 入口只链接项目主页，Star 自愿且不弹窗",await evalJs(`(() => {
    const links = [...document.querySelectorAll(".project-link,.compact-project,#guideHelp a")];
    return links.length === 3 && links[0].offsetWidth > 0 && !links[1].offsetWidth &&
      !document.querySelector("dialog[open]") && links.every(a => a.href === "https://github.com/VailElla/LumaFlash" &&
      a.target === "_blank" && a.relList.contains("noopener") && a.relList.contains("noreferrer"));
  })()`));
  async function feedbackCheck(width, compact, height = 844) {
    await viewport(width, height);
    return evalJs(`(() => {
      const shown = document.querySelector("${compact ? ".compact-feedback" : ".feedback-link"}");
      const hidden = document.querySelector("${compact ? ".feedback-link" : ".compact-feedback"}");
      let picked = null;
      shown.addEventListener("click", event => {
        event.preventDefault(); // Verify the clicked destination without leaving the offline fixture.
        picked = event.currentTarget.href;
      }, {once: true});
      shown.click();
      return shown.offsetWidth > 0 && !hidden.offsetWidth &&
        picked === "https://github.com/VailElla/LumaFlash/issues" &&
        shown.target === "_blank" && shown.relList.contains("noopener") && shown.relList.contains("noreferrer") &&
        !document.querySelector("dialog[open]") && document.documentElement.scrollWidth <= innerWidth;
    })()`);
  }
  check("窄屏和宽屏反馈直达 Issues 列表，无提示弹窗",await feedbackCheck(390, true) && await feedbackCheck(1134, false));
  check("短屏模拟工具栏保留单行反馈、项目和既有操作尺寸",
    await feedbackCheck(960, false, 630) && await evalJs(`(() => {
      const box = selector => document.querySelector(selector).getBoundingClientRect();
      const brand = box(".rail .brand"), project = box(".rail .project-link");
      const feedback = box(".rail .feedback-link"), help = box(".rail [data-help]");
      const centered = rect => Math.abs(rect.top + rect.height / 2 - brand.top - brand.height / 2) < 2;
      return [project, feedback, help].every(rect => rect.height >= 36 && centered(rect)) &&
        project.right <= feedback.left && feedback.right <= help.left && box("#levels").bottom <= innerHeight + 1;
    })()`));
  await viewport(390,844);
  check("窄屏保留 GitHub 页尾入口",await evalJs(`
    document.querySelector(".compact-project").offsetWidth > 0 &&
    !document.querySelector(".project-link").offsetWidth &&
    !document.querySelector("dialog[open]")`));
  await viewport(1134,700);

  const panel = "#heads .head-unit:first-child ";
  const lamp = "cards.get(rig.lamps[0]).data";
  async function keys(...sequence) {
    for (const key of sequence) {
      if (key.startsWith("Arrow")) {
        await evalJs(`document.querySelector("${panel}.dial")
          .dispatchEvent(new KeyboardEvent("keydown",{key:"${key}",cancelable:true}))`);
      } else await click(panel + "[data-key=" + key + "]");
      await ready();
    }
  }
  async function hold(key, label, condition) {
    await evalJs(`document.querySelector("${panel}[data-key=${key}]").focus()`);
    const enter = {key:"Enter",code:"Enter",windowsVirtualKeyCode:13};
    await cdp("Input.dispatchKeyEvent",{type:"rawKeyDown",...enter});
    await waitFor(label,condition);
    await cdp("Input.dispatchKeyEvent",{type:"keyUp",...enter});
    await ready();
  }
  if (await evalJs(`!!document.querySelector("${panel}img")`)) {
    await click(panel+"img");
    check("点按非触控画面放大，主控触控区仍保留触摸",await evalJs(`
      $("deviceView").open && $("zoomDisplay").querySelector("img") &&
      !document.querySelector("#positions img.touch.zoomable")`));
    await click("#closeDevice");
  }
  await keys("menu","press","ArrowRight","press","menu");
  check("MENU 和 SET 修改真实频道并同步无线表单",await evalJs(`
    ${lamp}.channel===2 && rig.lamps[0].channel===2 &&
    document.querySelector("${panel}[data-field=channel]").value==="2" && !$("alignment").hidden`));
  await keys("menu","press","ArrowLeft","press","menu","mode","press","ArrowRight","press","ArrowRight","press");
  check("Multi 使用 SET 依次调整次数和频率",await evalJs(`
    ${lamp}.mode==="MULTI" && ${lamp}.multi_times===6 && ${lamp}.multi_hz===11 &&
    document.querySelector("${panel}.head-editor").innerText.includes("协议模拟")`));
  await keys("ArrowRight");
  check("频闪功率按 0.1 EV 调整",await evalJs(lamp+'.power==="1/16+0.1"'));
  await keys("mode");
  check("TTL 页面没有空转的功率拨轮",await evalJs(`
    ${lamp}.mode==="TTL" && !document.querySelector("${panel}.dial")`));
  await keys("mode","light","ArrowRight","ArrowRight","press","ArrowRight","press","light");
  check("造型灯的色温由模拟设备按 100 K 步进读回",await evalJs(`
    ${lamp}.mode==="M" && ${lamp}.led_cct===5700 && !${lamp}.modeling_lamp`));
  await hold("light","长按造型灯键只切换灯光",lamp+".modeling_lamp");
  const shared = await evalJs(`(() => {
    const b=document.querySelector("${panel}.shared-test").getBoundingClientRect();
    return {x:b.x+b.width/2,y:b.y+b.height/2};
  })()`);
  await mouse("mousePressed",shared.x,shared.y,1);
  await mouse("mouseMoved",shared.x-70,shared.y,1);
  await mouse("mouseReleased",shared.x-70,shared.y,0);
  await ready();
  check("按住移出共键后松手取消操作",await evalJs(lamp+".powered && !"+lamp+".flash_count"));
  await mouse("mousePressed",shared.x,shared.y,1);
  await mouse("mouseReleased",shared.x,shared.y,0);
  await ready();
  check("短按共键只试闪本机一次",await evalJs(`
    ${lamp}.powered && ${lamp}.flash_count===1 && !cards.get(rig.lamps[1]).data.flash_count`));
  await hold("power","长按共键关机", "!"+lamp+".powered");
  check("长按后松手不会再次试闪",await evalJs(`${lamp}.flash_count===1`));
  await hold("power","开机后等待解锁","!!cards.get(rig.lamps[0]).unlock");
  await keys("ArrowLeft");
  check("AD200 Pro II 逆转保持锁定",await evalJs("!"+lamp+".powered"));
  await keys("ArrowRight");
  check("顺时针开机且清除旧面板状态",await evalJs(`
    ${lamp}.powered && !cards.get(rig.lamps[0]).unlock && !cards.get(rig.lamps[0]).edit`));
  await click("#resetScene");
  await ready();

  await evalJs(`(() => {
    window.pulses=[];
    window.flashObserver=new MutationObserver(events=>{
      for(const e of events) for(const n of e.addedNodes) {
        if(n.classList?.contains("light-pulse")) pulses.push(n.parentElement.dataset.unit);
      }
    });
    flashObserver.observe(document.querySelector("#heads"),{childList:true,subtree:true});
  })()`);
  const head = "#heads .head-unit:last-child ";
  async function expose(label,expected,reduced=false) {
    await ready();
    await evalJs("window.pulses=[]");
    await click("#fire");
    await ready();
    const ok = await evalJs(`(() => {
      const units=[...document.querySelectorAll("#heads .head-unit")];
      const lit=units.filter(n=>n.classList.contains("lit")&&n.dataset.flash);
      const expected=${JSON.stringify(expected)}.map(i=>units[i].dataset.unit);
      return lit.map(n=>n.dataset.unit).join()===expected.join() &&
        pulses.join()===(${reduced}?"":expected.join()) &&
        !document.querySelector("#positions .light-pulse");
    })()`);
    check(label,ok);
  }
  await cdp("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"no-preference"}]});
  check("AD200 Pro II 试闪与电源共键，AD100 Pro 保留分离键",await evalJs(`
    document.querySelectorAll('#heads [data-key=test_flash] svg').length===1 &&
    document.querySelector("#heads .head-unit:first-child [data-key=power].shared-test svg") &&
    !document.querySelector('#practice .auto,#practice [title="刷新画面"]') &&
    document.querySelectorAll('#positions [data-key=test] svg').length===1 &&
    document.querySelectorAll('#practice [data-key=power] svg').length===3 &&
    [...document.querySelectorAll('#practice .device-keys .hw-key')].every(b=>!/[\\u4e00-\\u9fff]/.test(b.textContent))
  `));
  await click(head+'[data-key=test_flash]');
  await ready();
  check("被控灯的闪电键只触发本机",await evalJs(`
    pulses.length===1 && pulses[0]===document.querySelector('#heads .head-unit:last-child').dataset.unit &&
    !document.querySelector('#heads .head-unit:first-child.lit') &&
    document.querySelector('#heads .head-unit:last-child.lit strong')?.textContent.includes('本机闪光')
  `));
  const switchButton = head+'[data-key=power]';
  const off = 'document.querySelector("#heads .head-unit:last-child .power-state")';
  const power = async on => {
    await evalJs('document.querySelector('+JSON.stringify(switchButton)+').focus()');
    await cdp('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await waitFor(on ? "长按开机并恢复设备" : "长按关闭单灯", (on?'!':'!!')+off);
    await cdp('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
    await ready();
  };
  const powerPoint = await evalJs('(() => {const b=document.querySelector('+JSON.stringify(switchButton)+').getBoundingClientRect(); return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
  await mouse('mousePressed',powerPoint.x,powerPoint.y,1);
  await mouse('mouseReleased',powerPoint.x,powerPoint.y,0);
  check("电源短按不关机",await evalJs('!'+off));
  await power(false);
  await expose("关机灯具不会响应主控",[0]);
  check("关机时禁用试闪且保留关机状态",await evalJs(`
    !document.querySelector('#heads .head-unit:last-child [data-key=test_flash]') &&
    document.querySelector('#heads .head-unit:last-child strong').textContent.includes('已关机')`));
  await power(true);
  await expose("同频道的 A 和 B 组都产生闪光",[0,1]);
  await select(head+"[data-field=channel]",2);
  await expose("频道不同的设备不亮",[0]);
  await click("#alignAll");
  await ready();
  await select(head+"[data-field=group]","C");
  await expose("未打开的 C 组不亮",[0]);
  await select(head+"[data-field=group]","B");
  await ready();
  await select("[data-level=A]","");
  await expose("关闭 A 组后只有 B 组闪光",[1]);
  await cdp("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
  await expose("减少动态效果时仅标记结果",[1],true);
  await cdp("Emulation.setEmulatedMedia",{features:[]});
  await viewport(320,690);
  await select(size,150);
  await evalJs("window.scrollTo(0,0)");
  const resultVisible = async () => evalJs(`(() => {
    const section=document.querySelector("#shotResult");
    const box=section.getBoundingClientRect();
    return box.top>=0 && box.bottom<=innerHeight && box.left>=0 && box.right<=innerWidth &&
      section.contains(document.elementFromPoint(box.left+4,box.top+4)) &&
      section.textContent.includes('1 盏闪光') && section.querySelector(".hit-list")?.innerText==='亮灯编号 2';
  })()`);
  await expose("窄屏试闪只响应开启的组",[1]);
  check("320×690、150% 仍能在首屏读到响应灯号",await resultVisible());
  await click("#showLamps");
  await waitFor("跳至接收设备时不被固定操作栏遮挡", `(() => {
    const top=document.querySelector('#scene').getBoundingClientRect().top;
    const bar=document.querySelector('#practice .page-title').getBoundingClientRect();
    return top>=bar.bottom-1 && top<innerHeight && bar.top>=-1;
  })()`);
  await expose("滚动后仍可用顶部试闪键",[1]);
  check("查看灯具时试闪结果仍可见",await resultVisible());
  await evalJs("window.scrollTo(0,0)");
  await select(size,100);
  await viewport(1134,700);
  if (await evalJs("!!document.querySelector('#positions .load-screen')")) {
    const optional = await evalJs(`(async () => {
      const original=window.fetch, sent=[];
      const card=cardFor(current());
      const before=card.data.generation;
      try {
        window.fetch=(url,options)=>{
          if (url===endpoint) {
            const body=JSON.parse(options.body);
            if (body.op==="attach" || body.op==="reload") {
              sent.push(body.config.download===true);
              return Promise.resolve(new Response(JSON.stringify({
                ok:false,error:body.config.download ? "本次联网获取未能完成" : "本机没有匹配文件"
              })));
            }
          }
          return original(url,options);
        };
        document.querySelector("#positions .load-screen").click();
        await card.wait;
        const unchanged=card.data?.generation===before && !$("fire").disabled &&
          document.querySelector("#positions .panel-error").textContent.includes("未能完成");
        const retry=[...document.querySelectorAll("#positions button")].find(b=>b.innerText==="本机重试");
        retry.click();
        await card.wait;
        return unchanged && sent.join()==="true,false" && !$("fire").disabled;
      } finally { window.fetch=original; }
    })()`);
    check("联网失败保留场景，本机重试不会沿用联网许可",optional);
  }
  const rejected = await evalJs(`(async () => {
    const original=window.fetch;
    const item=rig.lamps[1], card=cards.get(item);
    const previous=card.data, logged=card.log.length;
    const sent=[];
    try {
      window.fetch=(url,options)=>{
        if (url===endpoint) {
          const body=JSON.parse(options.body);
          if (body.node===card.id && ["attach","configure"].includes(body.op)) {
            sent.push(body.op);
            return Promise.resolve(new Response(JSON.stringify({ok:false,error:"设置未通过校验。"})));
          }
        }
        return original(url,options);
      };
      document.querySelector("#heads .head-unit:last-child .inspect").click();
      const build=[...$("capControls").querySelectorAll("details")].find(n=>n.querySelector("summary").textContent==="模拟固件选项");
      build.querySelector("input").value="0000";
      build.querySelector("button").click();
      await card.wait;
      const retained=!credentials.has(item) && card.data?.generation===previous.generation &&
        card.data.flash_count===previous.flash_count && card.log.length===logged && !$("fire").disabled &&
        $("deviceMessage").textContent.includes("设置未通过校验");
      $("closeDevice").click();
      const select=document.querySelector("#heads .head-unit:last-child [data-field=channel]");
      select.value="9";
      select.dispatchEvent(new Event("change"));
      await card.wait;
      return retained && sent.join()==="attach,configure" && item.channel===previous.channel &&
        document.querySelector("#heads .head-unit:last-child [data-field=channel]").value===String(previous.channel) &&
        card.log.length===logged && !$("fire").disabled;
    } finally { window.fetch=original; }
  })()`);
  check("被拒绝的构建和无线设置保留设备、频道、试闪计数与记录",rejected);
  await expose("修改失败后原灯仍能响应试闪",[1]);
  await evalJs("flashObserver.disconnect()");
  await click("#resetScene");
  await ready();
  await select(head+"[data-field=model]","p2400");
  await ready();
  await select(head+"[data-field=firmware]","original");
  await ready();
  check("缺少独立屏控器图集时不提供无效的加载或重试",await evalJs(`(() => {
    const lamp=document.querySelector("#heads .head-unit:last-child");
    return lamp.querySelector(".limited-display")?.innerText.includes("外部图集") &&
      !lamp.querySelector(".load-screen,img") && !/本机重试|重试画面/.test(lamp.innerText) &&
      lamp.querySelector(".file-help")?.textContent.includes("无线模拟");
  })()`));
  await click(head+"[data-key=test_flash]");
  await ready();
  check("P2400 仍可本机试闪并保留活动计数",await evalJs(`
    document.querySelector("#heads .head-unit:last-child.lit .limited-display")?.innerText.includes("闪光 1 次")
  `));
  await click(head+".inspect");
  check("无画面时保留设备操作，隐藏空白缩放项",await evalJs(`(() => {
    const dialog=document.querySelector("#deviceView");
    return dialog.open && dialog.innerText.includes("外部图集") && dialog.querySelector("[data-key=test_flash]") &&
      !dialog.querySelector("[data-scale]").getClientRects().length;
  })()`));
  await click("#closeDevice");
  const first = "#heads .head-unit:first-child ";
  await select(first+"[data-field=model]","ad600bmii");
  await ready();
  await select(first+"[data-field=firmware]","original");
  await ready();
  check("原版 BM II 有画面时可转动并说明状态限制，缺文件时可选择加载",await evalJs(`(() => {
    const unit=document.querySelector("#heads .head-unit:first-child .live-display");
    return unit.dataset.execution==="firmware"
      ? !!unit.querySelector("img") && !!unit.querySelector(".dial") && unit.innerText.includes("图标不刷新")
      : !unit.querySelector("img") && !!unit.querySelector(".load-screen");
  })()`));
  if (await evalJs('!!document.querySelector("#heads .head-unit:first-child .dial")')) {
    await evalJs(`document.querySelector("#heads .head-unit:first-child .dial")
      .dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowRight",cancelable:true}))`);
    await ready();
    check("物理拨轮的 0.1 EV 微调能在设置中读回",await evalJs(`
      document.querySelector("#heads .head-unit:first-child [data-field=localPower]").value==="1/16+0.1"
    `));
  }
  await keys("mode","mode");
  check("AD600BM II 不提供 TTL",await evalJs(lamp+'.mode==="M"'));
  async function lockLamp() {
    await hold("power","长按关机","!" + lamp + ".powered");
    await hold("power","长按启动并等待解锁","!!cards.get(rig.lamps[0]).unlock");
  }
  async function swipeUnlock(dx, dy) {
    const point = await evalJs(`(() => {
      const screen = document.querySelector("${panel}.power-state.unlock-touch");
      screen.scrollIntoView({block:"center"});
      const rect = screen.getBoundingClientRect();
      return {x:rect.x+rect.width/2, y:rect.y+rect.height/2};
    })()`);
    await touch("touchStart",point.x,point.y);
    await touch("touchMove",point.x+dx,point.y+dy);
    await touch("touchEnd");
    await ready();
  }
  const locked = `${lamp}.powered===false && !!cards.get(rig.lamps[0]).unlock`;
  for (const id of ["ad100proii","ad300proii","ad400proii","ad600proii","it30pros","it32","it32r"]) {
    await select(first+"[data-field=model]",id);
    await ready();
    if (id === "ad100proii") {
      await keys("light","press","ArrowRight");
      check("AD100 Pro II 按下 SET 开灯，转动调一档",await evalJs(lamp+".modeling_lamp && "+lamp+".led_dim===90"));
      await keys("press","light");
      await lockLamp();
      await keys("ArrowUp");
      check("AD100 Pro II 拨轮向上不会解锁",await evalJs(locked));
      await waitFor("AD100 Pro II 超时返回关机",`!${lamp}.powered && !cards.get(rig.lamps[0]).unlock`,8000);
      await hold("power","AD100 Pro II 可重新启动","!!cards.get(rig.lamps[0]).unlock");
      await keys("ArrowDown");
      check("AD100 Pro II 拨轮向下解锁",await evalJs(lamp+".powered"));
    }
    if (id === "it30pros") {
      await lockLamp();
      await swipeUnlock(-45,0);
      check("iT30 Pro 左滑仍锁定",await evalJs(locked));
      await swipeUnlock(45,0);
      check("iT30 Pro 右滑解锁",await evalJs(lamp+".powered"));
    }
    if (id === "it32") {
      await lockLamp();
      await keys("ArrowDown");
      check("iT32 拨轮向下仍锁定",await evalJs(locked));
      await swipeUnlock(0,-45);
      check("iT32 上滑屏幕解锁",await evalJs(lamp+".powered"));
    }
    if (id === "it32r") {
      await lockLamp();
      await keys("ArrowDown");
      check("iT32R 可向下转动拨轮解锁",await evalJs(lamp+".powered"));
    }
    check(id + " 面板使用对应的布局及共键",await evalJs(`(() => {
      const unit=document.querySelector("${panel}.live-display");
      const board = unit.querySelector(".head-keys");
      const power = unit.querySelector(".shared-test");
      const display = unit.querySelector(".glass,.empty-display");
      if (!power || !display || unit.querySelector("[data-key=test_flash]") ||
          !!board !== ${id.startsWith("ad")}) return false;
      if (!board) return !unit.classList.contains("vertical-head");
      const buttons = board.getBoundingClientRect();
      const screen = display.getBoundingClientRect();
      if (${["ad100proii","ad300proii"].includes(id)})
        return unit.classList.contains("vertical-head") && buttons.right <= screen.left + 1 &&
          power.getBoundingClientRect().left >= screen.right - 1;
      return !unit.classList.contains("vertical-head") && buttons.left >= screen.right - 1;
    })()`));
  }
  await click("#resetScene");
  await ready();
  await cdp("Emulation.clearDeviceMetricsOverride");
}
