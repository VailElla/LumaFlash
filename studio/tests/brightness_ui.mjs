/* Real simulated action ranges, without a local image or a connected device. */
export async function brightnessChecks({evalJs, check}) {
  const result = await evalJs(`(async () => {
    const {session} = await request(endpoint,{op:"begin"});
    const root = $("capControls");
    const attach = async (model,role) => {
      const item = {model,firmware:"patched",channel:1,radioId:0,powers:{A:"1/16"},
        ...(role === "rx" ? {group:"A"} : {})};
      const {node} = await request(endpoint,{op:"attach",session,node:role+"1",config:item});
      inspector({item,data:node});
    };
    const dim = () => [...root.querySelectorAll("label")]
      .find(l => ["亮度", "亮度 · %"].includes(l.firstChild.textContent))?.querySelector("input");
    try {
      await attach("ad300","rx");
      if (!dim() || dim().min !== "0" || dim().max !== "100") return "AD300 直接亮度接受 0";
      dim().value = 0;
      if (!dim().checkValidity()) return "直接设置的 0 不能变成错误";
      await attach("x2ts","tx");
      if (!dim() || dim().min !== "10" || dim().max !== "100") return "X2T-S 单组造型灯预览为 10–100%";
      dim().value = 9;
      if (dim().checkValidity()) return "不应提供无效的造型灯亮度 9%";
      dim().value = 10;
      return dim().checkValidity() ? "ok" : "造型灯亮度下限 10% 应可用";
    } finally {
      root.replaceChildren();
      await request(endpoint,{op:"end",session});
    }
  })()`);
  check("亮度输入遵循当前模拟操作范围", result === "ok", result);
}
