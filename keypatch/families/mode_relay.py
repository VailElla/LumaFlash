"""Hooks into the RF property decoder and original settings tasks of X1R and XR."""
from hashlib import sha256
import struct

import antireplay
import mode_link

from . import legacy_direct, mode_relay_code as radio
from .mode_thumb import STUBS, bind

F, R = 0x08000000, 0x20000000
EXTRA = 1024

# Foreground BL, original save task, shutter gate, HAL tick (X1R) or
# flash request, shadow and open menu (XR). No attached light is addressed.
BOARDS = {
    "x1rc": (0x8BEC, 0x6FF4, 0x14D, 0x19C, 0, 0, 0),
    "x1rn": (0x8FA8, 0x719C, 0x14B, 0x1B8, 0, 0, 0),
    "x1rs": (0x8892, 0x6FD8, 0x14D, 0x1A0, 0, 0, 0),
    "xr":   (0xF384, 0xA820, 0x0D2, 0, 0x0F4, 0x1A8, 0xB7),
    "xrs":  (0xD092, 0x9724, 0x0C6, 0, 0x0E8, 0x184, 0xAD),
}


def layout(s):
    ee = s.profile == "cm0_x1r"
    return ((F + 0x30EC, F + 0x30C1, R + 0x740, F + 0x10000) if ee else
            (F + 0x5280, F + 0x5171, R + 0x900, F + 0x1F800))


def install(s, patches, key, secure):
    from .trigger_cm0_m4 import _Thumb1Asm, _t_bl

    boot, reset, state, limit = layout(s)
    task, original, busy, tick, dirty, shadow, menu = BOARDS[s.device_id]
    rx = legacy_direct.RECEIVERS[s.device_id]
    site = s.base + (s.payload_size if s.container_builtin else s.image_size)
    if (site & 3 or site + EXTRA > limit or
            sha256(radio.CODE).hexdigest() != radio.SHA256):
        raise ValueError("Invalid receiver mode section")
    cipher = site + STUBS + len(radio.CODE)
    block = antireplay.emit_speck64_128_thumb1()
    table = (cipher + len(block) + 3) & -4
    sync = s.xr_gr_str_addr + 0x18 if menu and secure else s.sync_fn
    descriptor = struct.pack(
        "<19I", cipher | 1, *antireplay.derive_master_key_128(key, salt=mode_link.DOMAIN),
        state, s.rx_ar_ch_addr, s.id_addr, s.flag_addr, R+busy, R+tick if tick else 0,
        sync | 1, 2 if secure else 1, s.eread | 1 if tick else 0, s.ewrite | 1 if tick else 0,
        R+dirty if dirty else 0, R+shadow if shadow else 0, R+menu if menu else 0, s.xr_ui_dirty_addr,
    )
    stubs, labels = bind(site, radio, state, table, reset, rx.handler, F+original)
    blob = (stubs + radio.CODE + block).ljust(table-site, b"\xff") + descriptor
    if menu:
        # The native scatter-loaded menu maxima still have zero in slot
        # six. Without a matching boot check both KEY and AR are lost
        # during record validation even though packing is correct.
        at = {"xr": 0x9F6C, "xrs": 0x9174}[s.device_id] + F
        entry = site + len(blob)
        a = _Thumb1Asm(entry)
        a.cmp_imm(0, 6)
        a.bne("stock")
        a.movs(4, 2 if secure else 1)
        a.b("test")
        a.label("stock")
        a.ldrb_reg(4, 2, 0)
        a.label("test")
        a.cmp_reg(3, 4)
        a.bx_lr()
        blob += a.finish()[0]
        patches.append((at, bytes.fromhex("145ca342"), _t_bl(at, entry), "Validate saved KEY row"))
    if len(blob) > EXTRA:
        raise ValueError("Receiver mode section too large")
    patches.extend((
        (site, b"\xff"*EXTRA, blob.ljust(EXTRA, b"\xff"), "Wireless mode receiver"),
        (boot, struct.pack("<I", reset), struct.pack("<I", labels["boot"] | 1), "Clear mode queue"),
        (rx.call, _t_bl(rx.call, rx.handler), _t_bl(rx.call, labels["dispatch"]), "A9 mode requests"),
        (F+task, _t_bl(F+task, F+original), _t_bl(F+task, labels["idle"]), "Apply while idle"),
    ))
