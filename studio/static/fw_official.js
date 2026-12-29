"use strict";

const officialFirmware = (() => {
  const preset = document.getElementById("pairingPreset");
  const key = document.getElementById("privateKey");
  preset.onchange = () => {
    key.hidden = preset.value !== "custom";
    if (key.hidden) key.value = "";
  };

  const profileLabels = {
    "full-default": "完整固件默认配置",
    "local-package": "本机制作 / 更新包配置",
    "custom": "自定义配对配置",
    "file-as-is": "保留导入文件的配对配置"
  };

  function request(body) {
    const pairingProfile = preset.value;
    if (body.mode === "auto") {
      const full = {id: body.id, mode: "full", panel: body.panel, pairingProfile};
      if (pairingProfile === "full-default") return full;
      if (pairingProfile !== "custom") throw new Error("获取完整固件时，请选择完整固件默认配置或自定义配对 KEY。");
      const pairingKey = key.value.trim().toUpperCase();
      if (!/^[0-9A-F]{4}$/.test(pairingKey)) throw new Error("请输入 4 位十六进制配对 KEY。");
      return {...full, pairingKey};
    }
    if (body.mode === "file") {
      if (pairingProfile !== "file-as-is") throw new Error("导入会保留文件原有的配对配置。请先选择「按文件原样导入」。");
    } else if (pairingProfile !== "local-package") {
      throw new Error("请先选择「本机制作 / 更新包配置」，再用此来源准备固件。");
    }
    return {...body, pairingProfile};
  }

  function profileLabel(profile) {
    return Object.hasOwn(profileLabels, profile) ? profileLabels[profile] : "";
  }

  const reminder = "自动优选会参考设备上报的信息，未识别板型时只提供建议。";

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
      if (!candidates.length) throw new Error("设备信息与所选版本不符或无法确认，请核对型号、卡口、协议和基版。");
    } else if (scan.scan_warnings?.length) {
      throw new Error("设备检查未完成，请核对连接或手动选择版本。");
    }
    const score = r => {
      const marker = r.searchBoard ?? r.board;
      return ["ad200a", "x2tc"].includes(r.id) || /新板/.test(marker) ? 0 : r.id === "ad200" || /旧板|早期|无 /.test(marker) ? 2 : 1;
    };
    return [...candidates].sort((a,b) => score(a) - score(b))[0];
  }

  function choices(rows, add, choose, region) {
    const mounts = new Set(rows.map(r => r.mount));
    for (const mount of mounts) {
      const matching = rows.filter(r => r.mount === mount);
      if (matching.length < 2 || matching.some(r => ["it32", "it32_wz", "ad600m", "ad600bm_g3"].includes(r.id))) continue;
      const row = matching[0];
      const quick = add(row, [row.family, mount, "自动优选"].filter(Boolean).join(" · "),
        "检查已连接设备，未连接时提供版本建议。");
      quick.onclick = () => choose(matching);
      region.append(quick);
    }
  }

  return {request, profileLabel, choices, preferred, reminder};
})();
