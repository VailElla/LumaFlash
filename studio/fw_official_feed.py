"""Studio's ready-to-flash source. Legacy local and offline preparation stays separate."""
import json
from pathlib import Path
import sys
import threading

from flasher import firmware_library, online, pairing, release_contract

_library_lock = threading.Lock()
_libraries = {}


def library():
    """Use exactly one snapshot manager for the launcher, Studio routes and guide."""
    import guide
    from flasher import firmware_library as lib, library_updates

    path = lib.embedded_path()
    if not path.exists() and not getattr(sys, "frozen", False):
        return None
    if not path.exists() and not lib.source_path().exists():
        return None  # Lightweight build without a staged library.
    # A new data engine must never overwrite an older app's signed pointers,
    # even when its first release still includes the same device roster.
    cache = guide.cache_dir() / f"libraries-v{lib.ENGINE}"
    with _library_lock:
        if (path, cache) not in _libraries:
            embedded = lib.Embedded(path)
            # A delta can omit any image supplied by its exact seed. An older
            # desktop cannot validate those snapshots and may replace or prune
            # them if it shares the same active/ready pointers and blob store.
            _libraries[path, cache] = library_updates.Updates(cache / embedded.catalog.digest, embedded)
        return _libraries[path, cache]


def _label(row, panel, version, default):
    import guide

    label = "标准版 · LumaSync" if panel else "标准版"
    if row.get("singleContact"):
        label = "V100 单触点"
    if unified_version(version):
        version = release_contract.normalized(version)
    label += " · " + version + (" · 默认配置 D789" if default else " · 自定义 KEY")
    if row["id"] == "x3pron":
        label += guide._n_label(True)
    return label


def unified_version(version):
    try:
        return release_contract.version_key(version) >= release_contract.version_key(release_contract.FIRST_UNIFIED)
    except ValueError:
        return False


def downloaded_label(row, fw, input_digest, *, details=None):
    """Only the app's own release record can identify a fresh offline download."""
    root = getattr(sys, "_MEIPASS", None)
    path = (Path(root) / "studio/firmware_release.json" if root else
            Path(__file__).resolve().parents[1] / "scripts/firmware/release.json")
    try:
        record = json.loads(path.read_bytes())
        target = record["targets"][row["id"]]
        version = record["version"]
        if (record["pairing"] != "D789" or not isinstance(version, str) or not version
                or target["input_sha256"] != input_digest or target["format"] != fw.format_id
                or target["size"] != fw.file_size):
            return None
        if fw.sha256 == target["sha256"]:
            unified = "linked" not in target and unified_version(version)
            if unified and details is not None:
                details["standardHelp"] = row["standardHelp"]
            return _label(row, unified and row["supportsContinuous"], version, True)
        if row["panel"] and fw.sha256 == target.get("linked"):
            return _label(row, True, version, True)
    except (OSError, ValueError, KeyError, TypeError):
        # Missing records must not block separately verified legacy inputs.
        return None
    return None


def prepare(body):
    import guide

    row = guide.target(body.get("id"))
    panel = body.get("panel", False)
    key = body.get("pairingKey", f"{pairing.PUBLIC:04X}")
    pairing.parse(key)
    if (type(panel) is not bool or (panel and not row["panel"]) or "data" in body or body.get("nativeTtl")):
        raise ValueError("请选择对应的完整增强固件。")
    updates = library()
    if updates:
        # Keep this immutable snapshot through selection, personalization and rehearsal.
        snapshot = updates.active
        entry = snapshot.catalog.targets.get(row["id"])
        if row.get("singleContact"):
            entry = snapshot.catalog.single
        version, offline = snapshot.catalog.version, True
    else:
        client = online.OnlineFirmware(guide.cache_dir())
        catalog = client.official_catalog()
        entry = next((t for t in catalog["targets"] if t["id"] == row["id"]), None)
        version, offline = catalog["version"], catalog["offline"]
    if entry:
        entry = firmware_library.current_labels(entry)
    if entry and ("linked" in entry or "lumasync" in entry):
        raise ValueError("请使用统一发布的标准固件库。")
    panel = False
    if row.get("singleContact"):
        if not entry:
            raise ValueError("当前库还没有 V100 单触点。可直接导入已有单触点文件。")
    elif (not entry or entry.get("patch") or entry["input_sha256"] != guide.devices.load(row["id"]).DEVICE["sha256"]
            or entry["input_version"] != row["version"]
            or any(entry[k] != row[k] for k in ("mount", "board", "generation"))):
        raise ValueError("完整固件与当前硬件版本不符。")
    if updates:
        fw = snapshot.select(row["id"], panel, key)
    else:
        digest = entry["sha256"]
        fw = client.load(catalog["source"], row["id"], digest, panel=panel, pairing_key=key, official=True)
    if row.get("singleContact") and not fw.v100_single:
        raise ValueError("完整固件缺少 V100 单触点校验信息。")
    if fw.g3_is_v2_container != row["container"] or not fw.flash_segments(row["generation"]):
        raise ValueError("固件与设备升级方式不匹配。")
    receipt = guide._receipt(row, fw.sha256)
    receipt.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    has_link = row["supportsContinuous"]
    online._save(receipt, b"panel" if has_link else b"online")
    return fw, _label(row, has_link, version, key.upper() == "D789"), offline
