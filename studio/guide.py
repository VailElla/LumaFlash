"""Guided device selection, local preparation and isolated lighting practice.

A prepared file stays bound to a registry target. No function in this module
opens a physical connection or writes to a device.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import os
import re
import sys
import tempfile
import threading
import zipfile
from dataclasses import replace
from functools import lru_cache
from http.client import HTTPException
from pathlib import Path

import common
import antireplay
import devices
import feature_catalog as features
import target_identity
from flasher import local_patch, online, v100_catalog
from flasher.v100_catalog import image as v100_image
from flasher.firmware_probe import check_compatibility, inspect_firmware
from flasher.usb_transport import DeviceInfo

# The local assembly workflow accepts only the pinned public change package.
# The separate, complete D789 library is handled in fw_official_feed.
PACK = "LumaFlash-26.12.29.4.zip"
PACK_SHA = "2dbed3d6fc6c8360928dc16112025599cef305b29428ac129f7b7e36c9289e44"
PROFILE = 0xD789  # Public regression profile.
POWERS = ("1/128", "1/64", "1/32", "1/16", "1/8", "1/4", "1/2", "1/1")
_BUILD_LOCK = threading.Lock()
_LABELS = {"local": "本机制作的增强固件", "panel": "标准版 · LumaSync", "online": "已下载的增强固件"}


def _picker(name, title, role, mount):
    # Strip only the registered suffix. Preserve model generations (II, Pro, R).
    family = title
    if name in features.X2T:
        family = "X2T"
    elif name in {"it32", "it32_wz"}:
        family = "iT32"
    elif name in {"ad600m", "ad600bm_g3"}:
        family = "AD600M / AD600BM"
    elif len(mount) == 1:
        family = title.removesuffix(mount).rstrip(" -")
    category = role
    if role == "闪光灯":
        standalone = name in features.MANUAL or (name in features.STUDIO and name != "luxmaster")
        category = "独立闪光灯" if standalone else "机顶闪"
    return {"family": family, "category": category}


@lru_cache(maxsize=1)
def models():
    import fw_fetcher
    from sim.firmware_store import infer_panel_style
    from sim.shooting import manual_layout

    rows = {}
    for name in devices.DEVICE_IDS:
        info = devices.load(name).DEVICE
        target = target_identity.identify(info)
        if not target["matched"] or target["target_id"] != name:
            raise ValueError("设备目录需要更新。请重新安装完整的 LumaFlash。")
        role = "接收器" if name in features.RELAY else "引闪器" if name in features.TRIGGERS else "闪光灯"
        # Preserve the ID and original input path independently of the display name.
        title = target_identity.display_model(info["model"]).removesuffix(" (" + target["generation"] + ")")
        title = title.removesuffix(" (VerA)").replace("AD100Pro II", "AD100 Pro II")
        rows[name] = {
            "id": name, "name": title, "role": role,
            **_picker(name, title, role, target["mount"]),
            "version": target["input_version"], "board": target["board"],
            "mount": target["mount"], "generation": target["generation"],
            "base": Path(info["image"]).name,
            "shared_input": fw_fetcher.has_public_input(name),
            "panel": name in features.X3_PRO,  # Legacy split package / optional local panel only.
            "dualTtlDefault": name == "x3pron" and common.normalize_options(info)["native_ttl"],
            "supportsContinuous": bool(features.continuous_help(name)),
            "continuous": features.continuous_help(name),
            "standardHelp": features.standard_help(name),
            "display": infer_panel_style(name, info),
            "panelGroups": "".join(manual_layout(name, "S")) if name in features.TX else "",
            "execution": "pending",
            "local": name != "it32" and name not in features.V100,
            "transmitter": name in features.TX,
            "receiver": name in features.RX or name in features.MANUAL,
            "relay": name in features.RELAY,
            "attachment": name in features.X5,
            "groups": "".join(g for g in "ABCDE" if g in manual_layout(name, "S"))
                      if name in features.TX else "",
            "container": target["generation"] == "G3" and bool(info.get("container_builtin")),
        }
    return rows


def _single():
    # A selectable edition, not a new device, input, or practice profile.
    return dict(id=v100_image.TARGET, name=v100_image.TITLE, role="闪光灯", family="V100",
                category="机顶闪", generation="G3", version="M", board="", mount="", base="",
                container=False, local=False, panel=False, supportsContinuous=False, continuous="",
                standardHelp=v100_catalog.HELP, singleContact=True,
                descriptor=dict(size=v100_image.SIZE, offset=v100_image.OFFSET,
                                header=v100_image.HEADER.hex(), end=v100_image.END.hex()))


def target(name):
    if name == v100_image.TARGET:
        return _single()
    if not isinstance(name, str) or name not in models():
        raise ValueError("请先选择设备型号和版本。")
    return models()[name]


def identify_original(body):
    """Return registry matches for a locally hashed file, not for any connected hardware."""
    digest = body.get("sha256")
    if body.keys() != {"sha256"} or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("请选择可核对的固件文件。")
    fields = ("id", "name", "mount", "board", "version")
    matches = [{key: row[key] for key in fields} for name, row in models().items()
               if devices.load(name).DEVICE["sha256"] == digest]
    return {"matches": matches}


def _input(data):
    if not isinstance(data, str) or not 0 < len(data) <= 4 * ((local_patch.LIMIT + 2) // 3):
        raise ValueError("请选择不超过 16 MB 的固件文件。")
    try:
        raw = base64.b64decode(data, validate=True)
    except binascii.Error as exc:
        raise ValueError("无法读取这个文件。请重新选择。") from exc
    if len(raw) > local_patch.LIMIT:
        raise ValueError("文件超过 16 MB。")
    return raw


def cache_dir():
    return Path(os.environ.get("LUMAFLASH_CACHE_DIR") or Path.home() / ".lumaflash" / "firmware")


def pack_path():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return root / "changes" / PACK


@lru_cache(maxsize=1)
def _bundle(path):
    if not path.is_file():
        raise ValueError("这里没有离线更新包。请先联网获取固件，或选择已有的完整文件。")
    if path.stat().st_size > 32 * online.MIB:
        raise ValueError("离线更新包大小不符，请重新安装。")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PACK_SHA:
        raise ValueError("离线更新包校验未通过，请重新安装。")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        doc = online._parse(z.read("manifest.json"))
    return raw, doc


def _release_entry(doc, row):
    entry = next((t for t in doc["targets"] if t["id"] == row["id"]), None)
    if (not entry or entry["generation"] != row["generation"]
            or entry.get("input_version") != row["version"]
            or entry.get("mount", "") != row["mount"]):
        raise ValueError("更新包没有对应的硬件版本。请核对型号或使用匹配的完整文件。")
    if (entry.get("patch") or {}).get("base_kind") == "device":
        if entry["patch"]["base_sha256"] != devices.load(row["id"]).DEVICE["sha256"]:
            raise ValueError("更新包对应另一版固件。请更新应用后再试。")
    return entry


def bundled_targets():
    path = pack_path()
    if not path.is_file():
        return set()
    doc = _bundle(path)[1]
    return {entry["id"] for entry in doc["targets"]} | ({v100_image.TARGET} if v100_catalog.FIELD in doc else set())


def model_catalog():
    """Keep local builds available when a bundled release predates a board."""
    import fw_official_feed

    try:
        library = fw_official_feed.library()
        catalog = library.active.catalog if library else None
        full = set(catalog.targets) if catalog else None
        if catalog and isinstance(catalog.single, dict):
            full.add(v100_image.TARGET)
    except (OSError, ValueError, zipfile.BadZipFile):
        # A broken installation must not enable a silent online fallback.
        full = {}
    try:
        bundled = bundled_targets()
    except (OSError, ValueError, zipfile.BadZipFile):
        bundled = set()
    return dict(models=list(models().values()), v100Single=_single(), offline=bool(bundled),
                bundledTargets=sorted(bundled), libraryTargets=sorted(full) if full is not None else None)


def _offline(row, source, *, panel=False):
    raw, doc = _bundle(pack_path())
    if row["id"] == v100_image.TARGET:
        entry = doc.get(v100_catalog.FIELD)
        if not entry or panel:
            raise ValueError("当前更新包没有 V100 单触点，请直接导入完整文件。")
        reference, version = _offline(target(v100_catalog.REFERENCE), source)
        return v100_catalog.materialize(entry, reference.raw_bytes), version
    entry = _release_entry(doc, row)
    panel = panel and "lumasync" in entry  # Archived split package only.
    if panel:
        entry, changes = local_patch.panel_variant(entry)
    if source is None:
        raise local_patch.LocalBaseRequired(entry["patch"])
    if not panel:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            changes = z.read("patches/" + entry["patch"]["filename"])
    data = local_patch.apply(entry, changes, source)
    return inspect_firmware(data, filename=entry["filename"]), doc["version"]


def _online(row, source, pinned, *, panel=False):
    client = online.OnlineFirmware(cache_dir())
    catalog = client.patch_catalog()
    if row["id"] == v100_image.TARGET:
        entry = next((r for r in catalog["targets"] if r["id"] == row["id"]), None)
        if not entry:
            raise ValueError("当前更新包没有 V100 单触点，请直接导入完整文件。")
    else:
        entry = _release_entry(catalog, row)
    panel = panel and "lumasync" in entry
    digest = (entry["lumasync"] if panel else entry)["sha256"]
    if pinned and pinned != digest:
        raise ValueError("刚刚有新版本发布。为免用错文件，请重新获取固件。")
    try:
        fw = client.load(catalog["source"], row["id"], digest, base=source, panel=panel)
    except local_patch.LocalBaseRequired as exc:
        exc.expected["revision"] = digest
        raise
    return fw, catalog["version"], catalog["offline"]


# Both V1.14 releases have the same main controller bytes. The embedded
# shoe controller differs, so never apply the legacy dual-MCU delta to it.
_N_SHOE = 0x1D4000
_N_CURRENT = "33b4c23add2be953e98f543a408ea182daea10bbc25ba57acd4964c6f66d0e56"
_N_INPUTS = {
    _N_CURRENT: 1938720,
    local_patch.X3_PRO_SOURCES["x3pron"].digest: 1939048,
}


# Outputs verified with the family verifier and simulated G3 transport.
# Keep the one-click flow deterministic without invoking a native emulator
# inside the desktop HTTP worker. The fixed release field is verified separately below.
_N_OUTPUTS = {
    _N_CURRENT: (
        "5b3227cd3daf1e2d753397020fb91ff9f85bb8f2117a25dffafe31507fb188d1",
        "c67a982403a027d1cdab23cf686946b9ceacf7ebbf66f1943dad3a4ef6886530",
    ),
    local_patch.X3_PRO_SOURCES["x3pron"].digest: (
        "10a026b6401af03dcd6a7c8c36d045e3c4784bf5d0fc9c789f2fe520fb27b440",
        "c6bfb44128bd7e1b9525f1b0a9b9de6ae92971c9c3a13745e6d2d8694d21a3a9",
    ),
}


_N_TTL_OUTPUTS = {
    _N_CURRENT: (
        "f1ef90415d312d4ca4fc4d2327cfeafecc5597827c90f1b16ae88bd7ed7d81e1",
        "3f5effeeb91a9b45c2fbae1cc8aaa8c194751a5cf2b4d7337bb9eefe29d009c0",
    ),
    local_patch.X3_PRO_SOURCES["x3pron"].digest: (
        "e720564a2f1716c6d2fb24405fc0838dba38f58c19e7cb840ca69c43fd1501e9",
        "a707049e0e31723ca9acd8604d50a4da6873a98b1dd7dc670d581da6a3ac1e95",
    ),
}


# Historical, already accepted exact images remain recognizable by their
# whole-file digest. These records are never consulted when building.
_N_HISTORICAL_OUTPUTS = {
    # Before the shared X3 scene capture and LED drawer handoff.
    "cfb7ee449fa23ca3473b21def9f6f9285f91ece21a5adc7bb9996c9ecd2517a3": (False, False),
    "4d93968a33f696f870dd2b07ae456712c017afde8303107361b09c992a000d38": (False, True),
    "c5ce1e4b4cf0d1040f7d729670a523f5b0d684a228dc80b5ec7aa7d43afa76e7": (False, False),
    "98bb5705a7ba6c0420a1825d805684d7e4a7cab691ce73ae9f26b1d526ca1e64": (False, True),
    "92383aec7d6c8c49a245e6c4b28e499ddce2de957c5915125b7bc37ed9cd9048": (True, False),
    "9fbfe68faddc65a341a25ca45411ad638283ba23a3bb99982d13deed73bec630": (True, True),
    "d4f97f5b8bd672f6c7af4e8d8cb4baf9c6bc49c7bde05799b5fbafbfb13691c0": (True, False),
    # Before integrating six LED slots into the native group list.
    "0986d9bffb520bd3c90342cc3d3e98075ee423afdf5ddd21a0171b7e15ae8f38": (False, True),
    "6900239bcb8ef3e80bacfdeee466cab9d99aabb8c26368228fee1030b0aba516": (False, True),
    "58e3c108ea2a0685b6ceafc5a34061979c98e4ec68855b5997d892d5e92863b4": (True, True),
    "7f0aa91d5882dfdb96b927b5eea89bb19eea1db64da3f314f7e4ede19c271de2": (True, True),
    # Before moving the independent LED controls to the quick menu.
    "4d93968a33f696f870dd2b07ae456712c017afde8303107361b09c992a000d38": (False, True),
    "98bb5705a7ba6c0420a1825d805684d7e4a7cab691ce73ae9f26b1d526ca1e64": (False, True),
    "9fbfe68faddc65a341a25ca45411ad638283ba23a3bb99982d13deed73bec630": (True, True),
    "99de14c6c23b263c130ce0b47ea8267ded63cf0dfa88bf6b9b87147ecf1e4bc7": (True, True),
    # Before the shared on-device TCM projection.
    "66d2820a8a43701a5996ce5aa19f8b1c1c03c4c81ef74e017ee3c2e05bdafc4d": (False, False),
    "97d9033167c33f3e97a80b4bc9994382faf42c2374738c16efc68bf8d1e9f0bf": (False, True),
    "13e8376efc99de366c13bf504ae84d80fd914011ce8eae882ed01de597885b9b": (True, False),
    "d39b75d0906bc8964412daef575092d906cb6d67cb41995c0e20e2d44e489eae": (True, True),
    "568fabcf2521952762d9be469469b55ca887007495a2c80434d761140182cd81": (False, False),
    "6a5456293645128e201abe8baf61c8368a05e68d6a1ffa94a7ac1131494dcbe2": (False, True),
    "b6104de1483fa46cb2e50e31c436c3e2ad0ea134a7054c0f5e7f0b7f4990e221": (True, False),
    "1217057afc14b54515b027ad7091ddd982dd48a26926ef91d4407c7df82471b7": (True, True),
    # Before single-contact validation on preset recall.
    "8e68aaef3974c56f2e8dc098bcb6c14badc6d3b83634f232c7c076e65f32027b": (False, False),
    "db349b231a04bdea2ebb7fda44241282c1f2de59108123c3abfbaeb28dd57daa": (False, True),
    "13b42e78e3c1f8e79f6669784cb191b4539c51c2669274e0b19cc11470fd8699": (False, False),
    "4ff332f068129effbf59eebf5bb74506f7037d29bc62609add12ea350c4a1edb": (False, True),
    "fcf5104a8871c228572f0d9096862054095012d75fa094fcd37dbb844449ddfc": (True, False),
    "88870e17caa7e3cc5a9609f894518d898e7a9dd42886f3699a74cba7adef38f3": (True, True),
    "b18ae976ac8ec8864858bc48a15dd43e3d241c52a23223484e92572950b849e4": (True, False),
    "b5e05307b87f41ffdac6e7a81499f552d77bf0bd51df0a6e32d85ef8dfde302d": (True, True),
    # Previous linked builds from both branches, for import only.
    "dfa85c9c0572c3e012bdf88c4dee6741d4e2b9f61a12267a2672b93fc57bc135": (False, True),
    "df92f1455708469f85ee9f232bef813132267127428b91d861cf4601f5a0f114": (False, True),
    "48743fb00e93c762e93d7b65830287b18c9c91e4786beccc73112a68bb1042e6": (False, True),
    "30c3e7291fe1e6cd29477344db6f172405a61da6688d365b8116a65899908105": (False, True),
    "5ac273efb68dcad2a7cf2ce9a41c8b5378cae1b3d54f0f5e90bbb5cd098a3683": (True, True),
    "0b65f129ecae98c3d929dd8d0802d5fb1a2feb8f28e0e480a21b33e4b6cf78b9": (True, True),
    "095b3f5fded6861057127b7bfe3bce4e2362feb83a9b59fb9888760edb673742": (True, True),
    "6f80d9158418badb0deaffc97c78ea5bebc2cf6af3c19bec0901257b2dd1ed47": (True, True),
    "1f7f70d3a8505b1bd9a7623420d313f74b03f20305746063efef1d94451150fa": (True, True),
    "0158125d2a5ede0dec9dbb448afb31fd067dd524af23b704e1efde5299e37c25": (True, False),
    "56e983254ed0234a19a9ec8ca0f9d5a54b11710b0639d31ea93869d210eef956": (False, True),
    "67398a3e324cc63536f9b37c7bdce3573d5ca384b48879af484329f1bdbef119": (False, False),
    "c990e9d93c3ef734f3c1e32e280a92bb66d38ac5bad670d3c5c578dcdb689c11": (True, True),
    "e441778224b8f3fd8c8ab4f52d31e8415a283593c6c0a05fde0b191ed389bb47": (True, False),
    "28895897b1fa27314660f87a39db7251f81d92b20db1d8da981fda6d65f016e1": (False, True),
    "be51c1e25b94044cdd943a93abf812e22e612da7a5fbad018b4e89f54c69d540": (False, False),
    # Shorter V1.14 input: standard/linked, then TTL/TTL linked.
    "29c1a37679e6fbfac2abb111431efa3503e4f085c801b81a2a049460d3b5f6cf": (False, False),
    "22c0664d7d25b6df15b4b4482b1eef55b6ec03183c658dd05b39af2bb5838833": (False, True),
    "82c0846e95d5b6c8661fa4add6b487ea36fda634e950cb743b16668e569cea77": (True, False),
    "bbdd1257d2ce9be3fbbc029195f36c37b9a5343fae90bef693b505e16c6c4bb8": (True, True),
    # Larger V1.14 input: standard/linked, then TTL/TTL linked.
    "586b87e4c28f4a7660be48b1234e46cd5b8be94582854068ef1e8d1c747b8af8": (False, False),
    "7bdddf89c7c6da24fe32461db6fba129cb15275b11b5a645659a99a55ef5e9d5": (False, True),
    "6ba7c6dc6dec7e2f981eebf698662a016e3964eb27ed428b327e86e919b4d00a": (True, False),
    "05157d7d88ec39298d68d5453610ec91fa3a047e74fce1953df1b4486e366d39": (True, True),
}


# Only the 28-byte UTF-16 field varies by release. Check every byte in
# that field against the release and the rest against the reviewed pins.
_N_VERSION_OFFSETS = {(False, False): 1711996, (False, True): 1717232,
                      (True, False): 1717148, (True, True): 1722384}


def _n_digest(raw, ttl, panel):
    mod = devices.load("x3pron")
    start = _N_VERSION_OFFSETS[ttl, panel]
    version = mod.x3pro_family.version_text()
    if raw[start:start + len(version)] != version:
        return None
    return local_patch.sha(raw[:start] + bytes(len(version)) + raw[start + len(version):])


def _n_saved_output(digest, raw):
    for ttl, outputs in ((False, _N_OUTPUTS), (True, _N_TTL_OUTPUTS)):
        for panel in (False, True):
            normalized = _n_digest(raw, ttl, panel)
            if normalized and any(normalized == pair[panel] for pair in outputs.values()):
                return ttl, panel, False
    saved = _N_HISTORICAL_OUTPUTS.get(digest)
    return (*saved, True) if saved is not None else None

def _n_label(ttl):
    return " · 双芯片 TTL 试用（含热靴改动）" if ttl else " · 保留原热靴"


def _n_image(mod, source, panel, ttl=False):
    # The caller has checked the entire input against the two registered digests.
    # The layout validators require a fixed-length working buffer. Only
    # the verified input is extended, and the extension must remain untouched.
    working = source.ljust(mod.SPEC.image_size, b"\xff")
    spec = replace(mod.SPEC, sha256=local_patch.sha(working))
    options = {"native_ttl": ttl, "led_mgr": panel}
    image, _ = mod.x3pros_group.apply_device(spec, mod.DEVICE, working, PROFILE, options)
    if image[len(source):] != working[len(source):] or (not ttl and image[_N_SHOE:] != working[_N_SHOE:]):
        raise ValueError("X3 Pro N 热靴内容发生变化，已停止制作。")
    result = image[:len(source)]
    expected = (_N_TTL_OUTPUTS if ttl else _N_OUTPUTS)[local_patch.sha(source)][panel]
    return result, [(_n_digest(result, ttl, panel) == expected, "X3 Pro N 输出 SHA-256")]


def _build(row, source, *, panel, ttl=False):
    if panel and not row["panel"]:
        raise ValueError("面板联动仅适用于 X3 Pro。")
    if not row["local"]:
        raise ValueError("此型号还需要指定的增强版本，请使用更新包。")
    if antireplay.get_ar_secret():
        raise ValueError("检测到自定义配对设置。请使用高级工具，避免不同设备无法配对。")
    mod = devices.load(row["id"])
    info = mod.DEVICE
    nikon_pro = row["id"] == "x3pron"
    if nikon_pro:
        if _N_INPUTS.get(local_patch.sha(source)) != len(source):
            raise ValueError("X3 Pro N 仅支持两份已登记的 V1.14 设备固件。")
        base = source
    else:
        base = common.checked_source(info, source)
    options = common.normalize_options(info, {"led_mgr": True} if panel else {})
    # Some legacy validators reopen the original to check untouched bytes.
    # Scope it to this request. Never overwrite the user's registered inputs.
    with _BUILD_LOCK, tempfile.TemporaryDirectory(prefix="lumaflash-") as temp, common.local_input_dir(temp):
        path = Path(temp) / info["image"]
        path.parent.mkdir(parents=True)
        path.write_bytes(base)
        if nikon_pro:
            image, checks = _n_image(mod, base, panel, ttl)
        else:
            image, _ = common.call_with_options(mod.apply, base, PROFILE, options=options or None)
            checks = list(common.call_with_options(mod.verify, image, PROFILE, options=options or None))
        common.validate_patch_output(info, base, image, options=options)
    if not checks or not all(ok for ok, _ in checks):
        raise ValueError("制作结果未通过校验，已停止。请重新选择对应版本的文件。")
    original = Path(row["base"])
    suffix = "LumaFlash"
    if nikon_pro:
        suffix += ("_ttl_" if ttl else "_shoe_") + str(len(source))
    filename = f"{original.stem}_{suffix}_{row['id']}{original.suffix}"
    return inspect_firmware(image, filename=filename)


def _receipt(row, digest):
    # This mapping records provenance on this computer only. Never accept an
    # image by its name, a partial signature or just a valid vector table.
    return cache_dir() / "prepared" / (row["id"] + "-" + digest + ".txt")


def _existing(row, source, filename, *, details=None):
    # A filename alone cannot distinguish AD200 Pro revisions or X2T boards.
    # Accept only an exact registered original or a verified prepared output.
    fw = inspect_firmware(source, filename=Path(str(filename)).name or row["base"])
    if fw.v100_single and (row["id"] in v100_image.MODELS or row["id"] == v100_image.TARGET):
        fw.flash_segments("G3")
        if details is not None:
            details["standardHelp"] = v100_catalog.HELP
        return fw, "V100 单触点 · 本机文件 · 已核对完整性"
    if row["id"] == v100_image.TARGET:
        # The user can also import a known recovery image here. Identify the
        # file by its complete digest, never infer a mount from USB strings.
        import fw_official_feed
        from devices.v100_thiery_delta import V100_DELTAS
        for did in v100_image.MODELS:
            original = V100_DELTAS[did]["stock_sha256"]
            if fw.sha256 == original:
                label = "已核对恢复文件"
            elif fw.sha256 == V100_DELTAS[did]["target_sha256"]:
                label = "RC9"
            elif fw.sha256 == v100_image.PREVIOUS[did]:
                label = "标准版 26.12.30.1"
            else:
                label = fw_official_feed.downloaded_label(target(did), fw, original)
            if label:
                title = target(did)["name"]
                if details is not None:
                    details["standardHelp"] = f"这是 {title} 专用的恢复文件。仅适用于对应的原设备。"
                # Keep the verified source explicit through both USB scans.
                # This authorization can never come from a request flag.
                recovery = replace(fw, v100_recovery=did)
                recovery.flash_segments("G3")
                return recovery, f"{title} · 恢复 · {label}"
        raise ValueError("需要含完整性校验的 V100 单触点文件或已登记的 V100 恢复文件。")
    mod = devices.load(row["id"])
    digest = hashlib.sha256(fw.raw_bytes).hexdigest()
    if digest == mod.DEVICE["sha256"] or (row["id"] == "x3pron" and digest == _N_CURRENT):
        return fw, "设备原版"
    import fw_official_feed
    label = fw_official_feed.downloaded_label(row, fw, mod.DEVICE["sha256"], details=details)
    if label:
        return fw, label
    if row["id"] == "x3pron" and (saved := _n_saved_output(digest, fw.raw_bytes)) is not None:
        ttl, panel, historical = saved
        label = _LABELS["panel" if panel else "local"] + _n_label(ttl)
        return fw, label + (" · 历史构建" if historical else "")
    # A verified download can be newer than the embedded release. Check its
    # exact target + digest receipt before consulting that unrelated bundle.
    record = _receipt(row, digest)
    if record.is_file() and record.stat().st_size <= 12:
        mode = record.read_text(encoding="ascii")
        if mode in _LABELS and (mode != "panel" or row["continuous"]):
            if mode == "panel" and row["id"] in features.BUTTON_MODULE and details is not None:
                details["standardHelp"] = row["continuous"]
            return fw, _LABELS[mode]
    if pack_path().is_file():
        _, doc = _bundle(pack_path())
        entry = _release_entry(doc, row)
        if digest == entry["sha256"]:
            return fw, "增强固件"
        if row["panel"] and digest == entry.get("lumasync", {}).get("sha256"):
            return fw, _LABELS["panel"]
    raise ValueError("无法确认这个文件属于所选版本。请核对型号和固件版本，自定义文件请使用高级工具。")


# External baselines are the authors' original release assets. Their hashes
# and the resulting image hashes come exclusively from the pinned change pack.
def _automatic_input(row, spec, *, download=True):
    import fw_fetcher

    name = row["id"]
    digest = spec["base_sha256"]
    size = spec["base_size"]
    baseline = spec["base_kind"] == "baseline"
    inputs = _N_INPUTS if name == "x3pron" else {digest: size}
    folder = cache_dir() / "inputs"
    if baseline:
        root = Path(os.environ.get("LUMAFLASH_BASELINES") or Path(fw_fetcher.REPO) / "baselines")
        local = root / spec["base_name"]
    else:
        local = Path(fw_fetcher._safe_target_path(devices.load(name).DEVICE["image"]))
    # A private offline installation may supply inputs outside the writable cache.
    paths = [folder / sha for sha in inputs] + [local]
    if getattr(sys, "frozen", False):
        paths.extend(Path(sys._MEIPASS) / "inputs" / sha for sha in inputs)
        # Licensed offline deployments can accompany a signed desktop build
        # with a digest-named sidecar, without rebuilding or modifying it.
        exe = Path(sys.executable).resolve()
        home = exe.parents[3] if sys.platform == "darwin" and exe.parent.name == "MacOS" else exe.parent
        paths.extend(home / "LumaFlash-Inputs" / sha for sha in inputs)
    for path in paths:
        if path.is_file() and path.stat().st_size in inputs.values():
            raw = path.read_bytes()
            if inputs.get(local_patch.sha(raw)) == len(raw):
                return raw, True
    if not download:
        raise ValueError("本机缺少与更新包匹配的已核验输入。")
    if name == "x3pron":
        digest, size = _N_CURRENT, inputs[_N_CURRENT]
    cache = folder / digest
    if baseline and name in fw_fetcher.BASELINES:
        try:
            raw = online.download(fw_fetcher.BASELINES[name], size)
        except (HTTPException, OSError, ValueError, RuntimeError) as exc:
            raise ValueError("暂时无法下载该版本的增强基线，请检查网络后重试。") from exc
    elif not baseline and fw_fetcher.has_public_input(name):
        raw = fw_fetcher.download_public_input(name, digest, size)
    elif not baseline:
        urls = fw_fetcher.get_sources().get(name, {}).get("urls", [])
        if not urls:
            raise ValueError("此硬件版本暂无已验证的公开下载源，本机也缺少配套离线资源。请勿使用相近型号或其他主板的文件。")
        # Download to scratch space so an existing, different revision is never overwritten.
        for url in urls:
            try:
                with tempfile.TemporaryDirectory(prefix="lumaflash-source-") as temp:
                    path, _ = fw_fetcher._download_to_temp(url, temp, timeout=15)
                    raw, _ = fw_fetcher._extract_matching_payload(path, url.rsplit("/", 1)[-1],
                                                                  digest, row["base"], temp)
                break
            except (HTTPException, OSError, ValueError, RuntimeError, zipfile.BadZipFile):
                continue
        else:
            raise ValueError("官网暂未返回匹配的固件。请检查网络后重试，或使用离线安装包。")
    else:
        raise ValueError("此版本尚无可验证的增强基线来源。")
    if len(raw) != size or local_patch.sha(raw) != digest:
        raise ValueError("下载内容与登记版本不符，已停止准备。")
    cache.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    online._save(cache, raw)
    return raw, False


def _check_pairing_source(body):
    mode = body.get("mode")
    has_key = "pairingKey" in body
    if "pairingProfile" not in body:
        # Compatibility for callers of the original API: only the full-image
        # source has ever applied an explicitly supplied key.
        if mode != "full" and has_key:
            raise ValueError("此固件来源使用已有配对配置，请在准备前核对。")
        return
    profile = body["pairingProfile"]
    if mode == "full":
        if ((profile == "full-default" and not has_key)
                or (profile == "custom" and has_key)):
            return  # The existing complete image path validates the custom value.
        raise ValueError("完整固件需要选择完整固件默认配置或自定义配对 KEY。")
    if mode == "file":
        if profile == "file-as-is" and not has_key:
            return
        raise ValueError("导入完整固件会保留文件原有的配对配置，请选择按文件原样导入。")
    if mode in ("auto", "local", "panel", "online", "offline"):
        if profile == "local-package" and not has_key:
            return
        raise ValueError("本机制作和随附更新包默认配对值为 D789，请选择本机制作 / 更新包配置。")
    raise ValueError("请选择固件来源。")


def prepare(body, *, details=None):
    import fw_official_feed

    _check_pairing_source(body)
    if body.get("mode") == "full":
        prepared = fw_official_feed.prepare(body)
        if details is not None:
            details["standardHelp"] = target(body["id"])["standardHelp"]
        return prepared
    row = target(body.get("id"))
    mode = body.get("mode")
    dual_build = row["id"] == "x3pron" and mode in ("local", "panel", "auto")
    ttl = body.get("nativeTtl", dual_build and row["dualTtlDefault"])
    if type(ttl) is not bool or (ttl and not dual_build):
        raise ValueError("双芯片 TTL 试用仅适用于 X3 Pro N 自动准备或本机制作。")
    panel = body.get("panel", False)
    if type(panel) is not bool or (panel and (not row["panel"] or mode not in ("auto", "local", "online", "offline", "panel"))):
        raise ValueError("请核对 X3 Pro 型号和制作方式。")
    if row["panel"] and mode != "file" and (mode == "local" or "panel" not in body):
        panel = True
    if panel and mode == "local":
        mode = "panel"
    source = _input(body["data"]) if "data" in body else None
    offline = False
    if row["id"] == "x3pron" and mode in ("online", "offline"):
        raise ValueError("此更新包会修改旧版热靴。要保留热靴固件，请用本机制作并关闭双芯片 TTL。")
    if row["id"] == v100_image.TARGET and mode in ("local", "panel"):
        raise ValueError("请选择完整单触点文件，或从完整固件库获取。")
    if mode == "auto":
        if source is not None:
            raise ValueError("自动准备不接受上传文件。")
        if not pack_path().is_file():
            raise ValueError("缺少随附更新包，请安装完整桌面版。")
        _, doc = _bundle(pack_path())
        base_row = target(v100_catalog.REFERENCE) if row["id"] == v100_image.TARGET else row
        entry = _release_entry(doc, base_row)
        source, offline = _automatic_input(base_row, entry["patch"])
        if row["id"] == "x3pron":
            mode = "panel" if panel else "local"
            fw, label = _build(row, source, panel=panel, ttl=ttl), _LABELS[mode]
        else:
            fw, version = _offline(row, source, panel=panel)
            label = (_LABELS["panel"] if panel else "增强固件") + " " + version
            mode = "offline"
    elif mode == "online":
        fw, version, offline = _online(row, source, body.get("revision"), panel=panel)
        label = (_LABELS["panel"] if panel else "增强固件") + " " + version
    elif mode == "offline":
        fw, version = _offline(row, source, panel=panel)
        label = (_LABELS["panel"] if panel else "增强固件") + " " + version
        offline = True
    elif mode in ("panel", "local", "file"):
        if not source:
            raise ValueError("请先选择文件。")
        if mode != "file":
            if row["id"] != "x3pron" and local_patch.sha(source) != devices.load(row["id"]).DEVICE["sha256"]:
                raise ValueError("文件和所选版本不符。请选用 " + row["base"] + "。")
            fw, label = _build(row, source, panel=mode == "panel", ttl=ttl), _LABELS[mode]
        else:
            fw, label = _existing(row, source, body.get("filename", ""), details=details)
    else:
        raise ValueError("请选择固件来源。")
    if (not fw.valid or fw.protocol != row["generation"]
            or (fw.protocol == "G3" and (not fw.arm_vector_ok or fw.g3_is_v2_container != row["container"]))):
        raise ValueError("固件和所选设备的升级方式不一致，已停止。")
    fw.flash_segments(fw.protocol)
    if row["id"] == "x3pron" and mode in ("local", "panel"):
        label += _n_label(ttl)
    if row["panel"] and label != "设备原版" and not label.startswith((_LABELS["panel"], "普通版 · ", "标准版 · ")):
        label = "普通版 · " + label
    # An old split package may omit the feature. Current button firmware
    # includes it even when the independent RF programming page is off.
    linked = panel
    if row["id"] in features.BUTTON_MODULE:
        linked = mode == "local"
        if mode in ("online", "offline"):
            linked = fw_official_feed.unified_version(version)
        if linked:
            label = _LABELS["panel"] + " · " + ("本机制作" if mode == "local" else version)
    if linked and details is not None and (
            mode not in ("online", "offline") or fw_official_feed.unified_version(version)):
        details["standardHelp"] = row["continuous"]
    if linked or mode in _LABELS:
        record = _receipt(row, fw.sha256)
        record.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        online._save(record, b"panel" if linked else mode.encode("ascii"))
    return fw, label, offline


def rehearsal(fw):
    return DeviceInfo(
        id="practice", path="virtual", backend="dry_run", description="模拟设备",
        protocol=fw.protocol, vid=fw.expected_vid, pid=fw.expected_pid,
        driver_status="ready", driver_message="仅演练",
        g3_v2=fw.g3_is_v2_container,
        g3_device_id=fw.model_hint if fw.g3_is_v2_container else "",
    )


def validate_device(row, fw, dev):
    if dev.driver_status != "ready":
        raise ValueError("电脑暂时无法使用这个设备。请检查连接、驱动和访问权限。")
    if row["generation"] != fw.protocol or dev.protocol != fw.protocol:
        raise ValueError("设备和固件的升级方式不一致。请核对型号、固件版本和设备说明中的升级方式。")
    if fw.protocol == "G3" and row["container"] != bool(dev.g3_v2):
        raise ValueError("这台设备返回的硬件版本不符。请核对设备说明或本机升级记录中的 G3 版本，再重新连接。")
    result = check_compatibility(fw, dev, expected_g3_v2=row["container"])
    if not result["compatible"]:
        raise ValueError("设备和固件不匹配，已停止。请核对完整型号、卡口和版本。")


def practice_profile(body, selections=None):
    """Identify a local file without creating a flashable session or loading code."""
    if body.get("id") == v100_image.TARGET:
        raise ValueError("单触点版使用独立的离线回放，不支持品牌模拟面板。")
    row = target(body.get("id"))
    fw, label, _ = prepare(dict(id=row["id"], mode="file", data=body.get("data"),
                                filename=body.get("filename", "")))
    if fw.v100_single:
        raise ValueError("单触点版不使用品牌模拟面板。")
    original = fw.sha256 == devices.load(row["id"]).DEVICE["sha256"] or (row["id"] == "x3pron" and fw.sha256 == _N_CURRENT)
    result = dict(firmware="original" if original else "patched", label=label, digest=fw.sha256)
    # A local receipt is sufficient for identification, never for emulation.
    trusted = original or (row["id"] == "x3pron" and _n_saved_output(fw.sha256, fw.raw_bytes) is not None)
    release = None
    if not trusted and row["id"] in bundled_targets():
        manifest = _bundle(pack_path())[1]
        entry = _release_entry(manifest, row)
        release = manifest.get("version")
        trusted = fw.sha256 in (entry["sha256"], entry.get("lumasync", {}).get("sha256"))
    if trusted and selections is not None:
        from sim.practice import Selection
        result["imageToken"] = selections.remember(Selection(
            row["id"], result["firmware"], fw.raw_bytes, fw.sha256, release))
    return result


def _practice_original(row, *, download):
    """Resolve only a registry-pinned input. Some change sets use a different baseline."""
    import fw_fetcher

    name = row["id"]
    mod = devices.load(name)
    info = mod.DEVICE
    digest = info["sha256"]
    candidates = [cache_dir() / "inputs" / digest, Path(fw_fetcher._safe_target_path(info["image"]))]
    if name == "x3pron":
        candidates.append(cache_dir() / "inputs" / _N_CURRENT)
    for path in candidates:
        if path.is_file() and 0 < path.stat().st_size <= local_patch.LIMIT:
            data = path.read_bytes()
            sha = local_patch.sha(data)
            if sha == digest or name == "x3pron" and sha == _N_CURRENT:
                return data
    if not download:
        raise ValueError("本机缺少已核验的设备固件。")
    if name in bundled_targets():
        spec = _release_entry(_bundle(pack_path())[1], row)["patch"]
        if spec["base_kind"] == "device":
            return _automatic_input(row, spec)[0]
    # A community baseline must never be executed as the original image.
    size = getattr(getattr(mod, "SPEC", None), "file_size", None)
    if not size and name in features.V100:
        size = mod.SPEC.image_size
    if not size:
        raise ValueError("请提供与所选机型一致的设备固件。")
    return _automatic_input(row, dict(base_kind="device", base_size=size, base_sha256=digest))[0]


def practice_selection(name, mode, *, download=True, key=PROFILE, options=None, private=False):
    """Prepare in memory. No flash job, local authorization receipt or caller path."""
    from sim.practice import Selection

    row = target(name)
    release = None
    x3pro_legacy_compat = None
    x3_key_isolation = False
    if mode not in ("original", "patched"):
        raise ValueError("无效的模拟固件版本。")
    if mode == "original":
        image = _practice_original(row, download=download)
    elif name == "x3pron" and key == PROFILE and not options and not private:
        # Both supported layouts use the same default builder as the desktop wizard.
        base = _practice_original(row, download=download)
        image = _build(row, base, panel=True, ttl=row["dualTtlDefault"]).raw_bytes
        x3pro_legacy_compat = devices.load(name).SPEC.dual_send
    elif (key == PROFILE and not options and not private
          and name not in features.X3 | features.X3_PRO | features.RELAY
          and name in bundled_targets()):
        manifest = _bundle(pack_path())[1]
        entry = _release_entry(manifest, row)
        release = manifest.get("version")
        digest = entry["sha256"]
        cached = cache_dir() / (digest + ".fw")
        if cached.is_file() and cached.stat().st_size == entry["size"]:
            data = cached.read_bytes()
            if local_patch.sha(data) == digest:
                return Selection(name, mode, data, digest, release)
        base = _automatic_input(row, entry["patch"], download=download)[0]
        image = _offline(row, base)[0].raw_bytes
        if local_patch.sha(image) != digest:
            raise ValueError("模拟镜像摘要不符。")
    else:
        mod = devices.load(name)
        info = mod.DEVICE
        original = common.checked_source(info, _practice_original(row, download=download))
        _, saved, normalized = common.resolve_options(info, options)
        with _BUILD_LOCK, tempfile.TemporaryDirectory(prefix="lumaflash-panel-") as tmp, common.local_input_dir(tmp):
            path = Path(tmp) / info["image"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
            image, _ = common.call_with_options(mod.apply, original, key, options=saved or None)
            common.validate_patch_output(info, original, image, options=normalized)
            if name in features.X3_PRO:
                x3pro_legacy_compat = (name == "x3pros" and normalized.get("mode") == "id99"
                                       or mod.SPEC.dual_send)
            x3_key_isolation = name in features.X3
    return Selection(name, mode, image, local_patch.sha(image), release,
                     x3pro_legacy_compat=x3pro_legacy_compat, x3_key_isolation=x3_key_isolation)


def _practice_node(config, role):
    if not isinstance(config, dict):
        raise ValueError("请选择设备。")
    row = target(config.get("model"))
    channel, ident = config.get("channel"), config.get("radioId")
    firmware = config.get("firmware")
    if (not row[role] or type(channel) is not int or not 1 <= channel <= 32
            or type(ident) is not int or not 0 <= ident <= 99
            or firmware not in ("original", "patched", "paired")):
        raise ValueError("请核对设备角色、固件、频道和无线 ID。")
    return row, dict(device_id=row["id"], channel=channel, rf_id=ident,
                     firmware_mode="original" if firmware == "original" else "patched",
                     key_enabled=firmware == "paired")


def _simulate_rig(body, selections=None):
    """One camera position fires into a shared virtual airspace."""
    from sim.practice import Practice, Selections

    sender, tx = _practice_node(body.get("sender"), "transmitter")
    bank, lamps = body.get("powers"), body.get("lamps")
    if (not isinstance(bank, dict) or not bank or not set(bank) <= set(sender["groups"])
            or any(p not in POWERS for p in bank.values())
            or not isinstance(lamps, list) or not 1 <= len(lamps) <= 32):
        raise ValueError("请选择可用的组别和功率，并添加 1 到 32 台接收设备。")
    groups = {g: dict(mode="M", power=bank[g]) if g in bank else dict(mode="OFF")
              for g in sender["groups"]}
    sim = Practice(selections or Selections(), PROFILE)
    try:
        sim.bind("trigger", body["sender"], tx)
        sim.add_node(dict(tx, node_id="trigger", wireless_mode="TX", shoot_mode="ALL",
                          selected_groups=list(groups), groups_state=groups,
                          **({"mount": "S"} if sender["attachment"] else {})))
        receivers = {}
        for i, config in enumerate(lamps):
            row, rx = _practice_node(config, "receiver")
            group = config.get("group")
            if group not in tuple("ABCDE"):
                raise ValueError("接收组请选择 A 到 E。")
            name = f"lamp{i}"
            sim.bind(name, config, rx)
            receivers[name] = row
            # Only a received mode frame may silence a ready manual head.
            power = config.get("localPower", "1/16")
            if power not in POWERS:
                raise ValueError("请选择有效的灯端初始功率。")
            sim.add_node(dict(rx, node_id=name, group=group, mode="M", power=power))
        snapshot = sim.node_action("trigger", "shutter_fire")
        nodes = {n["node_id"]: n for n in snapshot["nodes"]}
        results = []
        for name, row in receivers.items():
            node = nodes[name]
            received = bool(node["flash_count"])
            reason = ""
            if not received:
                if node["channel"] != tx["channel"]:
                    reason = "频道不同"
                elif node["rf_id"] != tx["rf_id"]:
                    reason = "无线 ID 不同"
                elif node["mode"] == "OFF":
                    reason = "已收到关组指令"
                else:
                    reason = "未响应，请检查固件配对"
            results.append(dict(received=received, fired=received and not row["relay"],
                                **sim.evidence(name),
                                controlled=node["group"] in groups,
                                mode=node["mode"], displayPower=node["power"],
                                relay=row["relay"], group=node["group"], reason=reason,
                                power=node["power"] if received else None))
        return dict(simulated=True, lamps=results, sender=sim.evidence("trigger"))
    finally:
        sim.close()


def simulate(body, selections=None):
    """One isolated exposure on the existing in-memory bus, no physical I/O."""
    from sim.manager import StudioSimManager

    if "lamps" in body:
        if selections is not None:
            if not selections.running.acquire(blocking=False):
                raise ValueError("另一次试闪尚未完成，请稍后再试。")
            try:
                if sys.platform == "win32" and getattr(sys, "frozen", False):
                    from practice_worker import simulate_isolated
                    return simulate_isolated(body, selections, Path(sys._MEIPASS))
                return _simulate_rig(body, selections)
            finally:
                selections.running.release()
        return _simulate_rig(body, selections)
    sender, lamp = target(body.get("trigger")), target(body.get("lamp"))
    if not sender["transmitter"] or not lamp["receiver"]:
        raise ValueError("请选择可发送和接收引闪信号的设备。")
    group, power = body.get("group"), body.get("power")
    channels = (body.get("sendChannel"), body.get("receiveChannel"))
    if (group not in tuple(sender["groups"]) or power not in POWERS
            or not all(type(ch) is int and 1 <= ch <= 32 for ch in channels)):
        raise ValueError("请选用这台设备支持的组别、功率和 1 到 32 之间的频道。")
    sim = StudioSimManager(protocol_only=True)
    try:
        sim.add_node(dict(device_id=sender["id"], node_id="trigger", key_enabled=False,
                          channel=channels[0], wireless_mode="TX", shoot_mode="ALL",
                          selected_groups=[group], groups_state={group: {"mode": "M", "power": power}},
                          **({"mount": "S"} if sender["attachment"] else {})))
        sim.add_node(dict(device_id=lamp["id"], node_id="lamp", key_enabled=False,
                          group=group, channel=channels[1]))
        result = sim.node_action("trigger", "shutter_fire")
        head = next(n for n in result["nodes"] if n["node_id"] == "lamp")
        received = bool(head["flash_count"])
        return {
            "fired": received and not lamp["relay"], "received": received, "relay": lamp["relay"],
            "power": head["power"], "group": head["group"],
            "channel": head["channel"], "simulated": True,
        }
    finally:
        sim.close()
