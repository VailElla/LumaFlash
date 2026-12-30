"""Version-specific WZ settings overlay. No X5 or native sector changes."""

from __future__ import annotations

import hashlib
import struct

import common
import container

from . import boot_screen, it32_lights, lamp_blanking
from .cm4_proii import BASE, t32_bl, t32_bw
from .it32_direct import _CALLS, _MAIN
from .it32_wz_code import CODE, ENTRIES, MENU_FONT, SHA256, START
from .lvgl_menu_font import build_menu_font
from .touch_glyphs import WZ_TTL_VALUES

F = 0x08000000
PROFILE = 0x080A6700
END = 0x080AC000
STATE = 0x2001FD00
PANEL = (
    (0x5D940, "create", True),
    (0x5DA9E, "layout", True),
    (0x2BC70, "miss", False),
    (0x2BC74, "same", False),
    (0x605B8, "title", False),
    (0x2699E, "dispatch", False),
)


def _forward(payload, site, link):
    actual = payload[site - BASE : site - BASE + 4]
    a, b = struct.unpack("<HH", actual)
    dst = site + 4 + ((a & 1023) << 12) + ((b & 2047) << 1)
    if (
        not F + 0x9DA00 <= dst < F + 0x9F000
        or (t32_bl if link else t32_bw)(site, dst) != actual
    ):
        raise ValueError(f"WZ prior handler at {site:08x}")
    return dst | 1


POWER = (
    (0x26E3E, "0a541b78", "take"),
    (0x200A8, "c0f15a00", "display"),
    (0x22E50, "4ff0a90c", "encode"),
    (0x22E90, "4ff0a90c", "again"),
)
STEPS = (
    0x14A3A,
    0x14A58,
    0x1D964,
    0x1D982,
    0x24FCC,
    0x24FDA,
    0x25010,
    0x25032,
    0x14B30,
    0x14B48,
    0x14C34,
    0x14C4C,
    0x1DB9A,
    0x1DBB8,
    0x26F00,
    0x26F1E,
    0x2A8F8,
    0x2A906,
    0x2A976,
    0x2A984,
    0x2CF34,
    0x2CF42,
    0x2CFB2,
    0x2CFC0,
    0x2E3E2,
    0x2E45E,
)


def _table(payload, opts):
    old = [_forward(payload, F + a, k) for a, _, k in PANEL]
    linear, low, od = (
        int(opts[k]) for k in ("native_ttl", "unlock_1024", "overdrive_11")
    )
    active = (low or od, low or od, od, od)
    earlier = tuple(
        _forward(payload, F + a, False) if on else 0
        for (a, _, _), on in zip(POWER, active, strict=True)
    )
    return (*old, linear, low, od, *earlier, int(opts["led_mgr"]), int(opts["led_flash_mode"]))


def _parts(table, payload):
    if (
        not CODE
        or START != PROFILE + 256
        or START + len(CODE) > MENU_FONT
        or hashlib.sha256(CODE).hexdigest() != SHA256
    ):
        raise ValueError("Invalid WZ program")
    if any(not START <= v < START + len(CODE) or v & 1 for v in ENTRIES.values()):
        raise ValueError("WZ entry out of bounds")
    if any(x not in (0, 1) for x in (*table[6:9], *table[13:])):
        raise ValueError("Invalid WZ flags")
    face, height, baseline = 0x080655D4, 17, 3
    dsc, bitmap = 0x08047C59, 0x08047B5D
    if payload[face - BASE : face - BASE + 12] != struct.pack("<IIHH", dsc, bitmap, height, baseline):
        raise ValueError("Unexpected WZ TTL font")
    font = build_menu_font(MENU_FONT, dsc, bitmap, height, baseline, 4, WZ_TTL_VALUES, large_glyphs=True)
    lamp = END - lamp_blanking.SPACE
    if MENU_FONT + len(font) > lamp:
        raise ValueError("WZ TTL menu glyphs exceed reserved space")
    header = struct.pack("<15I", *table)
    parts = [
        (PROFILE, b"\xff" * len(header), header, "profile"),
        (START, b"\xff" * len(CODE), CODE, "panel"),
        (MENU_FONT, b"\xff" * len(font), font, "TTL 协议中文选项"),
    ]
    code, hooks = lamp_blanking.dock("it32_wz", lamp)
    parts.append((lamp, b"\xff" * len(code), code, "Lamp hold"))
    parts.extend(hooks)
    if table[14]:
        parts.extend(it32_lights.pulse_parts("it32_wz", ENTRIES))

    def change(where, old, new, key):
        addr = F + where
        if len(old) != len(new) or not BASE <= addr < PROFILE - len(new):
            raise ValueError("WZ instruction size")
        parts.append((addr, old, new, key))

    for i, (site, key, link) in enumerate(PANEL):
        branch = t32_bl if link else t32_bw
        addr = F + site
        fn = table[i]
        if not fn & 1 or not F + 0x9DA00 <= fn < F + 0x9F000:
            raise ValueError("WZ handler range")
        change(site, branch(addr, fn - 1), branch(addr, ENTRIES["wz_" + key]), key)
    # The previous build's group routine moves with its selected options.
    # Check both the setup instructions and its sole call to the B2 writer.
    begin, end = F + 0x9DA00 - BASE, F + 0x9F000 - BASE
    setup = bytes.fromhex("5020b221")
    if payload.count(setup, begin, end) != 1:
        raise ValueError("WZ digital zoom site")
    pc = BASE + payload.index(setup, begin, end) + 4
    change(pc - F, t32_bl(pc, F + 0x22E44), t32_bl(pc, ENTRIES["wz_zoom"]), "digital zoom")
    for site, old, key, link in (
        (0x23A38, "2de9f04f", "start", False),
        (0x55FA0, "c9f7a6ff", "service", True),
        (0x1903C, "09f002ff", "zoom", True),
        (0x5464E, "7149ba7e", "watch", False),
        (0x26232, "51480078", "visibility", False),
        (0x3034E, "90480078", "number", False),
        (0x30D80, "70b58c20", "repeat", False),
        (0x2005C, "642804d9" if table[7] else "462804d9", "clamp", False),
        (0x1FE28, "05f800e0", "periodic", False),
        (0x59926, "19f80600", "range", False),
        (0x258EC, "a74a0724", "touch", False),
        (0x4979C, "e9f73af8", "input", True),
        (0x1486A, "80f84d20", "x5_save", False),
        (0x14874, "80f84e20", "pack_right", False),
        (0x1FF5E, "a078401c", "next", True),
        (0x40BCA, "94f84d10", "x5_load", False),
        (0x40BD4, "94f84e10", "read_right", False),
        (0x16880, "01f046fb", "shot_contact", True),
        (0x2FC5A, "002808bf", "shot_tcm", False),
        (0x13AAC, "cc480068", "shot_pin", True),
        (0x29EF6, "26484576", "shot_done", False),
        (0x2869E, "00f0fc00", "x5_f_mount", True),
        (0x28890, "9df81710", "x5_frame", False),
        (0x28B2E, "20707776", "x5_begin", False),
        (0x28E3C, "207800f0", "x5_reply", False),
        (0x17F34, "b079dff8", "x5_input", False),
        (0x15344, "89f81900", "reset", False),
    ):
        change(
            site,
            bytes.fromhex(old),
            (t32_bl if link else t32_bw)(F + site, ENTRIES["wz_" + key]),
            key,
        )
    for addr, raw, k in (
        (0x596E6, "7b48dbf81850", "slider"),
        (0x23BD6, "462984bf46210ef80410", "restore"),
    ):
        change(
            addr,
            bytes.fromhex(raw),
            t32_bw(F + addr, ENTRIES["wz_" + k])
            + bytes.fromhex("00bf") * ((len(raw) - 8) // 4),
            k,
        )
    change(
        0x30D0C,
        bytes.fromhex("70b5f1f7e5fb"),
        t32_bw(F + 0x30D0C, ENTRIES["wz_send"]) + bytes.fromhex("00bf"),
        "send",
    )
    # Replace just the record program loop between unlock and lock.
    change(
        0x2A2DC,
        bytes.fromhex("c6f8008057f82420"),
        t32_bl(F + 0x2A2DC, ENTRIES["wz_commit"])
        + t32_bw(F + 0x2A2E0, F + 0x2A2FC),
        "commit",
    )
    for index, (site, raw, key) in enumerate(POWER):
        fn = table[9 + index]
        if bool(fn) != bool(table[8] or (index < 2 and table[7])) or (
            fn and (not fn & 1 or not F + 0x9DA00 <= fn < F + 0x9F000)
        ):
            raise ValueError("WZ power handler range")
        addr = F + site
        change(
            site,
            t32_bw(addr, fn - 1) if fn else bytes.fromhex(raw),
            t32_bw(addr, ENTRIES["wz_" + key]),
            key,
        )
    for site in STEPS:
        addr = F + site
        change(
            site, t32_bl(addr, F + 0x2E6C8), t32_bl(addr, ENTRIES["wz_step"]), "step"
        )
    for site in (0x5DAAC, 0x2BD62):
        change(site, b"\x80\x1c", b"\xc0\x1c", "tile limit")
    if table[6]:
        for addr in _CALLS:
            change(
                addr - F, t32_bl(addr, _MAIN[0]), t32_bl(addr, ENTRIES["wz_emit"]), "TX"
            )
    return parts


def transform(spec, device, image, opts=None, reading=False):
    info = container.verify(image)
    if (
        not info["ok"]
        or info["payload"] != spec.payload_size
        or len(image) != spec.file_size
        or info["name"] != spec.embedded_name
        or spec.device_id != "it32_wz"
    ):
        raise ValueError("Wrong iT32 WZ image")
    payload = image[: spec.payload_size]
    config = common.normalize_options(device, opts)
    table = (
        struct.unpack_from("<15I", payload, PROFILE - BASE)
        if reading
        else _table(payload, config)
    )
    out = bytearray(payload)
    log = []
    for addr, a, b, key in _parts(table, payload):
        off = addr - BASE
        if reading:
            a, b = b, a
        if out[off : off + len(a)] != a:
            raise ValueError(f"iT32 WZ controls mismatch {addr:08x} {key}")
        out[off : off + len(b)] = b
        log.append(
            {
                "addr": addr,
                "offset": off,
                "before": a[:4].hex(),
                "after": b[:4].hex(),
                "desc": "iT32 WZ " + key,
            }
        )
    if not table[6]:
        for addr in _CALLS:
            if out[addr - BASE : addr - BASE + 4] != t32_bl(addr, _MAIN[1]):
                raise ValueError("WZ unexpected TX route")
    if reading:
        if opts is None:
            config = {
                key: bool(table[6 + i])
                for i, key in enumerate(("native_ttl", "unlock_1024", "overdrive_11"))
            }
            config["led_mgr"] = bool(table[13])
            config["led_flash_mode"] = bool(table[14])
        if _table(out, config) != table:
            raise ValueError("WZ settings mismatch")
    payload = boot_screen.transform(spec.device_id, BASE, bytes(out), None if reading else log)
    return container.build(payload, spec.embedded_name), log


def restore(spec, device, image, opts):
    try:
        before, log = transform(spec, device, image, opts, True)
    except (ValueError, struct.error, AssertionError) as exc:
        return image, [(False, f"WZ controls {exc}")]
    return before, [(True, entry["desc"] + f" 0x{entry['addr']:08x}") for entry in log]
