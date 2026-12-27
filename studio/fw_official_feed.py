"""Studio's ready-to-flash source. Legacy local and offline preparation stays separate."""
from flasher import online, pairing


def prepare(body):
    import guide

    row = guide.target(body.get("id"))
    panel = body.get("panel", False)
    key = body.get("pairingKey", "D798")
    pairing.parse(key)
    if (type(panel) is not bool or (panel and not row["panel"]) or "data" in body or body.get("nativeTtl")):
        raise ValueError("请选择对应的完整增强固件。")
    client = online.OnlineFirmware(guide.cache_dir())
    catalog = client.catalog(online.DEFAULT_SOURCE)
    entry = next((t for t in catalog["targets"] if t["id"] == row["id"]), None)
    if (not entry or entry.get("patch") or entry["input_sha256"] != guide.devices.load(row["id"]).DEVICE["sha256"]
            or entry["input_version"] != row["version"] or (panel and not entry.get("linked"))
            or any(entry[k] != row[k] for k in ("mount", "board", "generation"))):
        raise ValueError("完整固件与当前硬件版本不符。")
    digest = (entry["linked"] if panel else entry)["sha256"]
    fw = client.load(catalog["source"], row["id"], digest, panel=panel, pairing_key=key)
    if fw.g3_is_v2_container != row["container"] or not fw.flash_segments(row["generation"]):
        raise ValueError("固件与设备升级方式不匹配。")
    receipt = guide._receipt(row, fw.sha256)
    receipt.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    online._save(receipt, b"panel" if panel else b"online")
    label = "LumaSync 联动试用版" if panel else "普通版"
    label += " · " + catalog["version"] + (" · 默认配置" if key.upper() == "D798" else " · 自定义 KEY")
    if row["id"] == "x3pron":
        label += guide._n_label(True)
    return fw, label, catalog["offline"]
