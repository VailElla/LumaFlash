"use strict";

const officialFirmware = (() => {
  const preset = document.getElementById("pairingPreset");
  const key = document.getElementById("privateKey");
  preset.onchange = () => {
    key.hidden = preset.value !== "custom";
    if (key.hidden) key.value = "";
  };

  function request(body) {
    // Only the complete image workflow accepts an online pairing override.
    // A patch request carries its own pinned revision and optional local input.
    if (body.mode !== "auto") return body;
    const pairingKey = preset.value === "custom" ? key.value.trim().toUpperCase() : preset.value;
    if (!/^[0-9A-F]{4}$/.test(pairingKey)) throw new Error("请输入 4 位十六进制配对 KEY。");
    return {id: body.id, mode: "full", panel: body.panel, pairingKey};
  }

  const reminder = "自动优选仅供参考，不能识别所有板型。以设备上报和机身标记为准。若刷后异常，请先核对板号，仅在确认匹配后换同型号、同卡口的另一版本重刷。";

  function preferred(rows, scan) {
    if (scan.busy || scan.devices.length > 1) throw new Error("请等待当前任务完成，只连接一台设备后再试。");
    const device = scan.devices[0];
    let candidates = rows;
    if (device) {
      const match = device.match;
      candidates = rows.filter(r => r.generation === device.protocol &&
        (device.protocol !== "G3" || r.container === device.g3_v2));
      if (match?.blocked || device.driver_status !== "ready") candidates = [];
      else if (match?.confidence === "hardware_exact") {
        candidates = candidates.filter(r => r.id === match.matched_device_id);
      } else if (match?.confidence === "hardware_ambiguous") {
        candidates = candidates.filter(r => match.candidates.includes(r.id));
      } else if (device.g3_v2 || device.g3_device_id) candidates = [];
      if (!candidates.length) throw new Error("设备信息与所选版本不符或无法确认，请核对型号、卡口和板号。");
    } else if (scan.scan_warnings?.length) {
      throw new Error("设备检查未完成，请核对连接或手动选择版本。");
    }
    const score = r => /新板|Z02|有 Version A/.test(r.board) ? 0 : /旧板|早期|无 /.test(r.board) ? 2 : 1;
    return [...candidates].sort((a,b) => score(a) - score(b))[0];
  }

  function choices(rows, add, choose, region) {
    const mounts = new Set(rows.map(r => r.mount));
    for (const mount of mounts) {
      const matching = rows.filter(r => r.mount === mount);
      if (matching.length < 2 || matching.some(r => ["it32", "it32_wz", "ad600m", "ad600bm_g3"].includes(r.id))) continue;
      const row = matching[0];
      const quick = add(row, [row.family, mount, "自动优选"].filter(Boolean).join(" · "),
        "检查已连接设备。未连接时仅建议版本，请核对机身标记。");
      quick.onclick = () => choose(matching);
      region.append(quick);
    }
  }

  return {request, choices, preferred, reminder};
})();
