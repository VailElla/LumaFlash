"use strict";

const officialFirmware = (() => {
  const preset = document.getElementById("pairingPreset");
  const key = document.getElementById("privateKey");
  preset.onchange = () => {
    key.hidden = preset.value !== "custom";
    if (key.hidden) key.value = "";
  };

  function request(body) {
    if (body.mode !== "auto" && body.mode !== "online") return body;
    const pairingKey = preset.value === "custom" ? key.value.trim().toUpperCase() : preset.value;
    if (!/^[0-9A-F]{4}$/.test(pairingKey)) throw new Error("请输入 4 位十六进制配对 KEY。");
    return {id: body.id, mode: "full", panel: body.panel, pairingKey};
  }

  function choices(rows, add, select) {
    const mounts = new Set(rows.map(r => r.mount));
    const score = r => /新板|Z02|有 Version A/.test(r.board) ? 0 : /旧板|早期|无 /.test(r.board) ? 2 : 1;
    for (const mount of mounts) {
      const matching = rows.filter(r => r.mount === mount);
      if (matching.length < 2 || matching.some(r => ["it32", "it32_wz", "ad600m", "ad600bm_g3"].includes(r.id))) continue;
      const row = matching.sort((a,b) => score(a) - score(b))[0];
      const quick = add(row, [row.family, mount, "自动选版"].filter(Boolean).join(" · "),
        "优先 " + (row.board || row.version) + "。若刷后无法正常使用，请换同型号同卡口的另一硬件版本再刷一次。");
      quick.onclick = () => select(row);
    }
  }

  return {request, choices};
})();
