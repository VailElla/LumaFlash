"""Extra C.Fn pages on the first-generation dot-matrix radio controllers."""
import hashlib
import struct

from . import lighting, xpro_pages_code as image
from .panel_image import BASE, LIMIT

F, R = 0x08000000, 0x20000000
WORK = R + 0x1C00
# Foreground BL and target, native EEPROM/flash writer, dirty countdown
# and current channel. The P journal has two erase and two append sites.
BOARDS = {
    "xprof": (0xD9DE, 0xB450, 0x7070, 0x70, 0x23),
    "xpron": (0xD3BE, 0xB284, 0x717C, 0x66, 0x1D),
    "xproo": (0xD546, 0xB204, 0x74A4, 0x66, 0x1B),
    "xprop": (0xD97A, 0xA87C, 0x7D74, 0x1C8, 0x11F),
    "xpros": (0xD49C, 0xB3D8, 0x725C, 0x72, 0x1F),
}
HIGHLIGHT = "2ba4b8a93c9de3e87c4bc91e1a127f91a7c7f4502762671e0e23b7ddd7ac52d9"
LABELS = ("HEAD", "MODE", "VAL", "SEND", "LED", "MODE", "VAL", "SEND",
          "STEP", "GAP", "SAVE", "RUN", "BANK", "KEEP", "LOAD", "SCAN",
          "BEST", "LAMP", "DIM", "CCT", "ON", "OFF", "PLAY", "STOP", "DONE",
          "ERR", "SET", "OK")


def size(did):
    if did not in BOARDS:
        return 0
    return len(image.P if did == "xprop" else image.EEPROM)


def add(device, original):
    did = device["id"]
    if did in BOARDS:
        device["out_size"] = original + size(did)
        device["options"] = list(device["options"]) + [lighting.option("control", "program")]
        device["notes"] += (
            " 在 C.Fn 的 PIN 后调灯、选用四个预设或扫描频道。预设分别记录五组或十六组，"
            "请在相同组数下读取。扫描只显示推荐频道，保留手选值。"
        )


def enabled(draw, payload):
    return payload[draw - 0x71C - BASE + image.PANEL_OFFSETS["profile"] + 73] == 134


def install(spec, did, mask, first, program, loc, cfg, key, expect, data, patches, bl, checking):
    p = did == "xprop"
    site, tick, write, timer, channel = BOARDS[did]
    draw = cfg["draw"] - 1
    start = draw - 0x71C
    tail = BASE + (spec.image_size if p else spec.payload_size)
    code, offsets = (image.P, image.P_OFFSETS) if p else (image.EEPROM, image.EEPROM_OFFSETS)
    if tail + len(code) > LIMIT or tail % 4:
        raise ValueError("XPro control overlay exceeds the program window")
    # Leave the native pointers at the end of the old highlight routine
    # untouched. Every variant reads the same 4x5 selection dimensions.
    column_data = struct.pack(
        "<6I", cfg["fb"], R+channel+1, R+channel+2, cfg["modes"],
        R+channel+(11 if did in ("xprof", "xprop") else 10), R+channel-9,
    )
    old = data(start, 624)
    if data(start+624, 24) != column_data or (not checking and hashlib.sha256(old).hexdigest() != HIGHLIGHT):
        raise ValueError("Unexpected XPro highlight routine")
    head, pos = bytearray(image.PANEL), image.PANEL_OFFSETS
    head[pos["columns"]:pos["columns"]+24] = column_data
    for label, previous, target in (
        ("old_up", "toggle_up", "edit_up"),
        ("old_down", "toggle_down", "edit_down"),
        ("old_menu", "menu", "render"),
        ("old_reset", "reset", "reset"),
        ("old_factory", "factory", "factory"),
        ("old_session", "flash_read" if p else "ee_read", "session"),
    ):
        struct.pack_into("<I", head, pos[label], loc[previous]+1)
        loc[previous] = start + pos[target]
    struct.pack_into("<II", head, pos["old_tick"], F+tick+1, tail+offsets["pages"]+1)
    tune = spec.xpro_rf_ch_fn if p else spec.ar_spec.set_ch_va
    read = spec.write_reg - 0x82
    if data(read, 10) != bytes.fromhex("08b58021084301226946"):
        raise ValueError("XPro radio status reader changed")
    settings = cfg["settings"]
    labels = b"".join(bytes(ord(c)-55 for c in name).ljust(4, b"\xff") for name in LABELS)
    from cm0_dfuse_native_ttl import _MODEL_SPECS
    struct.pack_into(
        "<18I4B112s", head, pos["profile"], WORK, cfg["index"], settings, cfg["user"], cfg["cache"],
        R+channel, key, cfg["sync"], cfg["countdown"], cfg["multi"], R+timer, cfg["draw"],
        _MODEL_SPECS[did]["send_prop"]+1, F+write+1, tune+1, (spec.strobe if p else spec.write_cmd)+1,
        spec.delay_us+1, read+1, first, 134 if program else 6, mask, 8 if did == "xproc" else 6, labels,
    )
    expect(start, old, head.ljust(624, b"\xff"), "XPro highlight and dial routing")
    expect(F+site, bl(F+site,F+tick), bl(F+site,start+pos["poll"]), "XPro foreground pages")
    if p:
        for at, target, handler in (
            (0xA8B8, 0x7220, "preserve_page"), (0xAD28, 0x7220, "preserve_page"),
            (0xA8C0, 0xB8A4, "save_page"), (0xAD30, 0xB8A4, "save_page"),
        ):
            expect(F+at, bl(F+at,F+target), bl(F+at,tail+offsets[handler]), "XPro settings journal")
    patches.append((tail, b"\xff"*len(code), code, "XPro scenes, lamp and survey"))
