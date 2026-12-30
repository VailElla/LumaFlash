/* Synthetic responses exercise selection and consent boundaries. No USB or release service calls. */
export async function guideWorkflowChecks({evalJs, cdp, waitFor, check, opts}) {
  check("完整固件、本机制作和随附更新包的默认 KEY 一致，导入保留原设置", await evalJs(`(() => {
    const hints = document.querySelectorAll("#pairingSourceAdvisory");
    return hints.length === 1 && hints[0].textContent.includes("默认使用 D789") &&
      hints[0].textContent.includes("导入已有文件保留原配对设置") &&
      $("pairingPreset").querySelector('[value="full-default"]').textContent.includes("D789") &&
      $("buildKeyHint").textContent.includes("D789");
  })()`));
  check("同型号按卡口筛选保留搜索和焦点，不会自动进入准备步骤", await evalJs(`(() => {
    $("query").value = "X2T";
    $("query").oninput();
    buttons("results")[0].click();
    const filters = () => buttons("mountChoices");
    const count = buttons("results").length;
    filters().find(button => button.dataset.mount === "S").click();
    const narrowed = buttons("results").map(button => button.dataset.device);
    const active = document.activeElement;
    const ok = narrowed.length === 2 && narrowed.includes("x2ts") && narrowed.includes("x2ts_v1") &&
      active.dataset.mount === "S" && active.getAttribute("aria-pressed") === "true" &&
      $("query").value === "X2T" && !state.target && !$("step1").hidden;
    filters()[0].click();
    const restored = buttons("results").length === count;
    $("resetFilters").click();
    return ok && restored && $("mountChoices").hidden;
  })()`));
  const click = id => evalJs('$("'+id+'").click()');
  const idle = () => waitFor("向导已就绪","!state.busy");
  check("旧离线库缺少新卡口时仍可导入和本地制作，切回已收录卡口恢复自动准备", await evalJs(`(() => {
    const {libraryTargets, bundledTargets} = state;
    try {
      state.libraryTargets = state.bundledTargets = new Set(["v1midn"]);
      for (const id of ["v1mids", "v1midf"]) {
        selectDevice(state.models.find(m => m.id === id));
        if (!$("automatic").hidden || !$("offline").hidden || $("local").hidden ||
            state.mode !== "file" || $("fileBox").hidden) return false;
      }
      selectDevice(state.models.find(m => m.id === "v1midn"));
      return !$("automatic").hidden && !$("offline").hidden && state.mode === "auto";
    } finally {
      Object.assign(state, {libraryTargets, bundledTargets});
    }
  })()`));
  check("AD200 Pro 不以贴纸缺失认定板型，识别线索和各版选项均可见", await evalJs(`(() => {
    versionHint("AD200 Pro");
    const family = $("modelWarning").textContent;
    const copy = ["ad200","ad200a"].map(id => {
      selectDevice(state.models.find(model => model.id === id));
      return $("modelWarning").textContent;
    });
    return family.includes("原文件摘要") && family.includes("同基版的另一候选") &&
      state.models.filter(row => matches(row, "AD200 Pro 候选2")).map(row => row.id).join() === "ad200a" &&
      state.models.filter(row => matches(row, "AD200 Pro 候选1")).map(row => row.id).join() === "ad200" &&
      state.models.filter(row => matches(row, "AD200 Pro 候选 2")).map(row => row.id).join() === "ad200a" &&
      Luma.hasAlternate("ad200a") && Luma.hasAlternate("x2tc_z01") && !Luma.hasAlternate("x2tc") &&
      copy[0].includes("当前选项：候选 1") && copy[1].includes("当前选项：候选 2") &&
      copy.every(value => value.includes("恢复原固件") && !value.includes("贴纸")) && !$("modelWarning").hidden;
  })()`));
  check("X2T 可按已知卡口和板型筛选；区分两种升级协议，操作指南说明换版条件", await evalJs(`(() => {
    selectDevice(state.models.find(model => model.id==="x2ts"));
    const blurb = $("modelWarning").textContent;
    const match = ["x2ts","x2tc_z01"].map(id => state.models.find(row => row.id===id));
    return blurb.includes("G3 Legacy") && blurb.includes("G3 V2.0") && !blurb.includes("Z02") &&
      match.every(Boolean) && matches(match[0],"X2T S") && !matches(match[1],"X2T S") &&
      state.models.filter(row => matches(row, "X2T S 候选 2")).map(row => row.id).join() === "x2ts" &&
      $("guideHelp").textContent.includes("同组另一候选");
  })()`));
  check("已有文件只查询线索，点匹配设备进入版本列表而不准备或连接", await evalJs(`(async () => {
    step(1);
    const original = window.fetch;
    const before = [state.target, state.file, state.connection];
    const requests = [];
    window.fetch = (url, init) => {
      requests.push({url, body: JSON.parse(init.body)});
      return Promise.resolve(new Response(JSON.stringify({ok:true,matches:[
        {id:"ad200",name:"AD200 Pro",mount:"",board:"普通版",version:"V1"}
      ]})));
    };
    try {
      await identifyOriginal(new File(["local fixture"],"original.bin"));
      const msg = $("originalEvidence").textContent;
      const matchingFamily = $("originalFamilies")?.querySelector("button");
      if (!matchingFamily || $("originalFamilies").hidden || matchingFamily.textContent !== "查看 AD200 Pro 的版本") return false;
      const prior = {query: $("query").value, role: state.role, family: state.family};
      $("query").value = "X2T";
      state.role = "引闪器";
      matchingFamily.click();
      const opened = state.family === "AD200 Pro" && $("query").value === "" &&
        ["ad200","ad200a"].every(id => Array.from($("results").querySelectorAll("[data-device]")).some(button => button.dataset.device === id)) &&
        $("results").firstElementChild === document.activeElement;
      $("query").value = prior.query;
      state.family = prior.family;
      state.role = prior.role;
      pressOne(buttons("categories"), buttons("categories").find(button => button.textContent === prior.role));
      list();
      return opened && requests.length===1 && requests[0].url==="/api/guide/identify-original" &&
        /^[a-f0-9]{64}$/.test(requests[0].body.sha256) && Object.keys(requests[0].body).length===1 &&
        msg.includes("匹配 LumaFlash 目录登记项") && msg.includes("请对照机身核对型号和版本") &&
        before[0]===state.target && before[1]===state.file && before[2]===state.connection;
    } finally { window.fetch = original; }
  })()`));
  check("先核对来源的配对选项，再打开本机文件选择器", await evalJs(`(() => {
    // Run the real buttons while capturing the native chooser request itself.
    const preset = $("pairingPreset");
    const original = preset.value;
    const requests = [];
    const trap = e => { requests.push(state.mode); e.preventDefault(); };
    $("localFile").addEventListener("click", trap);
    const choose = value => {
      preset.value = value;
      preset.dispatchEvent(new Event("change"));
    };
    const chooseWrong = message => {
      const prior = preset.value;
      $("choose").click();
      return preset.value === prior && document.activeElement === preset && $("message").textContent.includes(message);
    };
    try {
      selectDevice(state.models.find(m => m.id === "x2ts"));
      $("file").click();
      choose("full-default");
      const importBlocked = chooseWrong("按文件原样导入") && requests.length === 0;
      choose("file-as-is");
      $("choose").click();
      $("make").click();
      $("local").click();
      const makeBlocked = chooseWrong("本机制作 / 更新包配置") && requests.length === 1;
      choose("local-package");
      $("choose").click();
      return importBlocked && makeBlocked && requests.join(",") === "file,local" &&
        !state.file && !state.connection;
    } finally {
      $("localFile").removeEventListener("click", trap);
      choose(original);
    }
  })()`));
  await evalJs(`(() => {
    const original=window.fetch;
    const respond=data=>Promise.resolve(new Response(JSON.stringify({ok:true,...data})));
    window.operations=[];
    window.fetch=(url,init={})=>{
      if(!String(url).startsWith("/api/guide/")) return original(url,init);
      const body=JSON.parse(init.body||"{}");
      operations.push({url,body});
      if(url==="/api/guide/prepare") {
        if(body.mode==="online" && !body.data) return respond({required:{revision:"first-revision",base_name:"stock.bin",base_kind:"device"}});
        return respond({token:"fixture",name:"模拟样本",filename:"sample.bin",size:4096,digest:"a".repeat(64),
          pairingProfile:body.pairingProfile});
      }
      if(url==="/api/guide/connect") return respond({confirmation:"one-time",manual:true});
      throw Error("真实刷写未获授权。");
    };
    window.choosePairingProfile=value=>{
      $("pairingPreset").value=value;
      $("pairingPreset").dispatchEvent(new Event("change"));
    };
    window.chooseFixture=name=>{
      const transfer=new DataTransfer();
      transfer.items.add(new File(["fixture"],name));
      $("localFile").files=transfer.files;
      $("localFile").dispatchEvent(new Event("change"));
    };
    selectDevice(state.models.find(m=>m.id==="x3pron"));
  })()`);
  check("下载与完整文件导入不出现双芯片开关",await evalJs(`
    $("ttlChoice").hidden && ($("file").click(), $("ttlChoice").hidden)`));
  await click("make");
  check("X3 Pro N 直接进入本机制作，默认启用双芯片 TTL",await evalJs(`
    !$("ttlChoice").hidden && !$("fileBox").hidden && $("nativeTtl").checked &&
    $("online").hidden && $("offline").hidden && state.mode==="local"`));
  check("X3 Pro N 标准固件默认包含联动，无需另选版本",await evalJs(`
    state.panel && !$("panel") && !$("standard") &&
    $("fileTip").textContent.includes("LumaSync") && operations.length===0`));
  await evalJs("chooseFixture('source.bin')");
  await idle();
  check("完整固件的配对选择与本机制作冲突时不发请求",await evalJs(`
    operations.length===0 && !state.file && $("message").textContent.includes("本机制作 / 更新包配置")`));
  await evalJs("choosePairingProfile('local-package'); chooseFixture('source.bin')");
  await idle();
  check("标准固件保留联动，默认提交双芯片 TTL 选项",await evalJs(`(() => {
    const request=operations.at(-1).body;
    return request.mode==="local" && request.panel && request.nativeTtl && !request.pairingKey &&
      request.pairingProfile==="local-package" && state.file?.digest === $("checkedDigest").textContent;
  })()`));
  await click("connect");
  await idle();
  await click("review");
  check("手动匹配必须独立确认并显示完整摘要",await evalJs(`
    $("confirm").open && !$("agreement").checked && $("commit").disabled &&
    $("confirmCopy").textContent.includes("我已核对机身型号、卡口及硬件版本") &&
    $("connectionTip").textContent.includes("设备售后确认版本") &&
    $("confirmDigest").textContent==="a".repeat(64) &&
    $("confirmFirmware").textContent.includes("本机制作 / 更新包配置") &&
    operations.at(-1).body.pairingProfile==="local-package"`));
  await click("agreement");
  check("到期关闭对话框并撤销设备确认",await evalJs(`(() => {
    if ($("commit").disabled) return false;
    startProofClock(state.connection,performance.now()-121000);
    return !state.connection && !$("agreement").checked && !$("confirm").open && $("connected").hidden;
  })()`));
  await click("changeFile");
  await click("nativeTtl");
  await evalJs("chooseFixture('keep-shoe.bin')");
  await idle();
  check("可明确保留热靴", await evalJs("operations.at(-1).body.nativeTtl === false"));
  await click("changeFile");
  check("更换输入保留关闭选择", await evalJs('!$("nativeTtl").checked'));
  await click("file");
  check("改选完整文件后撤销 TTL 和联动的制作选项",await evalJs(`
    $("ttlChoice").hidden && !$("nativeTtl").checked && !state.panel && !state.file && !state.connection`));
  await evalJs("choosePairingProfile('file-as-is'); chooseFixture('already-built.bin')");
  await idle();
  check("导入按原样处理并在结果显示",await evalJs(`
    operations.at(-1).body.mode==="file" && operations.at(-1).body.pairingProfile==="file-as-is" &&
    $("fileStatus").textContent.includes("保留导入文件的配对配置")`));
  await evalJs("choosePairingProfile('local-package'); selectDevice(state.models.find(m=>m.id==='x2ts'))");
  await click("make");
  await click("local");
  await evalJs("chooseFixture('first-local.bin')");
  await idle();
  check("本机制作准备完成后可以更换固件", await evalJs(`
    !$("step3").hidden && state.mode==="local" &&
    operations.at(-1).body.filename==="first-local.bin"`));
  const beforeReplace = await evalJs("operations.length");
  await click("changeFile");
  check("更换本机制作的固件直接回到原选文件入口，旧结果和连接失效", await evalJs(`
    operations.length===${beforeReplace} && state.mode==="local" && !$("step2").hidden &&
    !$("fileBox").hidden && document.activeElement===$("choose") &&
    $("make").getAttribute("aria-pressed")==="true" &&
    $("local").getAttribute("aria-pressed")==="true" && !state.file &&
    !state.connection && state.revision===""`));
  await evalJs("chooseFixture('second-local.bin')");
  await idle();
  check("替换文件必须重新准备，且不自动联网或检查设备", await evalJs(`
    operations.length===${beforeReplace + 1} && !$("step3").hidden &&
    operations.at(-1).url==="/api/guide/prepare" && operations.at(-1).body.mode==="local" &&
    operations.at(-1).body.filename==="second-local.bin"`));
  await click("changeFile");
  await click("online");
  await idle();
  check("更新包提示匹配的底包",await evalJs(`
    !$("fileName").hidden && $("fileName").textContent==="X2T-S_app.bin" &&
    $("fileName").textContent===state.target.base && state.revision==="first-revision" && !state.file`));
  await evalJs("chooseFixture('stock.bin')");
  await idle();
  check("同一更新版本保留底包，避免误走整包下载",await evalJs(`(() => {
    const body=operations.at(-1).body;
    return body.mode==="online" && !!body.data && !body.pairingKey && body.revision==="first-revision" &&
      body.pairingProfile==="local-package";
  })()`));
  await click("changeFile");
  await evalJs("choosePairingProfile('full-default')");
  await click("auto");
  await idle();
  check("完整固件路径保留独立配对，检查过程从未写入",await evalJs(`
    operations.at(-1).body.mode==="full" && operations.at(-1).body.pairingProfile==="full-default" &&
    !operations.at(-1).body.pairingKey && operations.every(row=>!row.url.endsWith("/flash"))`));

  // Re-open as an isolated desktop window. Stub the lifecycle, updater and reload handoff.
  await cdp("Page.addScriptToEvaluateOnNewDocument",{source:`(() => {
    const original=window.fetch;
    navigator.sendBeacon=()=>true;
    window.updates=[];
    window.fetch=async(url,init={})=>{
      if(!String(url).startsWith("/api/app/")) return original(url,init);
      if(url.includes("update")) updates.push(url);
      return new Response(JSON.stringify({ok:true,enabled:true,current:"1.0",version:"1.1",state:"ready",hot:true}));
    };
  })()`});
  const dest = new URL(opts.url);
  dest.searchParams.set("desktop","1");
  await cdp("Page.navigate",{url:dest.href});
  await waitFor("应用更新入口使用运行版本并显示就绪状态",`
    window.updates?.length && !$("appUpdate").hidden && $("appVersion").hasAttribute("data-ready") &&
    $("clientVersion").textContent==="1.0" && !state.busy`);
  check("正在处理固件时不能触发界面刷新",await evalJs(`(() => {
    lock(true);
    $("appUpdateAction").click();
    lock(false);
    $("appUpdateHide").click();
    return $("appUpdate").hidden && $("appVersion").getAttribute("aria-expanded")==="false" &&
      $("appUpdateMessage").textContent.includes("完成后") && !updates.some(u=>u.endsWith("/refresh"));
  })()`));
}
