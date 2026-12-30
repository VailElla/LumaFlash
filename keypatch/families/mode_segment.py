"""Mode control placement and role-dependent detents on 350 panels."""
from hashlib import sha256
from pathlib import Path
import struct

import antireplay
import common
import mode_link
from . import (
    cm0_dfuse as thumb, mode_segment_code, mode_segment_menu_code,
    mode_segment_menu_p_code, mode_segment_p_code, mode_segment_receive_code,
    mode_space, segment_dial as dial, segment_tcm,
)
from .mode_space import BASE, F, R, Region
from .trigger_cm0_m4 import _Thumb1Asm

STATE = R + 0xB00
# The only caller of the native directed A9 handler on each SKU.
A9 = {
    "tt350c": 0xA7D6, "tt350f": 0xA23A, "tt350n": 0x9CCA, "tt350o": 0xA552,
    "tt350s": 0xA3A2, "tt350p": 0xA672, "v350c": 0xA93E, "v350f": 0xA37A,
    "v350n": 0x9E4A, "v350o": 0xA6BE, "v350s": 0xA55A,
}
# Prefer a new tail where it fits. Only the smallest boards reuse checked
# HAL blocks. Keep all profiles and existing calibration tables intact.
CLOCK = {"tt350c", "v350c", "tt350f", "v350f", "tt350o", "v350o", "tt350s", "v350s"}
DMA = {"tt350c", "v350c", "v350f", "tt350p", "tt350f"}


def size(did):
    return (0 if did in CLOCK else 924) + (0 if did in DMA else 464) + (0 if did in mode_space.BUS else 360)


def layout(did, tail, rom=None):
    big = small = None
    if did in CLOCK or did in DMA:
        big, small = mode_space.banks(did, rom)
    if did not in CLOCK:
        big = Region(tail, 924, b"")
        tail += big.size
    if did not in DMA:
        small = Region(tail, 464, b"")
        tail += small.size
    if did in mode_space.BUS:
        page, patch = mode_space.bus_region(rom, did)
    else:
        page, patch = Region(tail, 360, b""), None
    return big, small, page, patch


def navigation(did, last, big, page):
    # BL replaces ADD/UXTB ahead of the native wrap check. Skip the
    # last row in every role except wireless master (3). On the reverse
    # edge the dial handlers return through a common six-register frame.
    c = did.endswith("c")
    idx = 25 if c else 24
    reg = 0 if c else 2 if did == "tt350p" else 1
    a = _Thumb1Asm(big.cursor)
    a.adds_imm8(reg, 1)
    a.cmp_imm(reg, last)
    a.bne("done")
    a.ldrb_imm(3, 4, idx+1)
    a.cmp_imm(3, 3)
    a.beq("done")
    a.movs(reg, 0)
    a.label("done")
    a.bx_lr()
    inc = big.put(a.finish()[0])
    a = _Thumb1Asm(page.cursor)
    a.movs(0, last-1)
    a.ldrb_imm(3, 4, idx+1)
    a.cmp_imm(3, 3)
    a.bne("store")
    a.adds_imm8(0, 1 + int(did in segment_tcm.MAINS))
    a.label("store")
    a.strb_imm(0, 4, idx)
    a.pop(0x1f8)
    dec = page.put(a.finish()[0])
    return inc, dec


def reset(small, previous):
    a = _Thumb1Asm(small.cursor)
    a.ldr_lit(1, STATE)
    a.movs(2, 0)
    a.movs(3, 32)
    a.label("clear")
    a.emit16(0xC104)  # STM R1!,{R2}
    a.subs_imm8(3, 1)
    a.bne("clear")
    a.ldr_lit(1, previous | 1)
    a.emit16(0x4708)  # BX R1
    return small.put(a.finish()[0])


def relocate(image, config):
    if sha256(image.CODE).hexdigest() != image.SHA256:
        raise ValueError("Invalid 350 mode code")
    token = struct.pack("<I", 0x0800ABC0)
    if token not in image.CODE:
        raise ValueError("Missing 350 mode binding")
    return image.CODE.replace(token, struct.pack("<I", config))


def reference(panel):
    if not panel.p:
        return thumb._original_payload(panel.spec)
    device = panel.spec.device
    original = Path(common.resolve_repo_path(device["image"])).read_bytes()
    if sha256(original).hexdigest() != device["sha256"]:
        raise ValueError("Wrong 350-P reference")
    return original


def place(panel, body, start, ops, last, value, key=None, report=None, *, undo=False, rom=None):
    did, p = panel.did, panel.p
    c = did.endswith("c")
    extra = int(did in segment_tcm.MAINS)
    if undo:
        last -= extra
    base = start - dial.size(did)
    tail = base - size(did)
    big, small, page, patch = layout(did, tail, rom)
    offsets = dial.segment_c.LABELS[did] if c else {
        k: base + v for k, v in dial.module(did).OFFSETS.items()
    }
    if p and not undo:
        struct.pack_into("<I", body, offsets["profile"]-BASE+84, panel.spec.sync_fn | 1)
    a9 = panel.controls._RF_A9_ENTRY if p else panel.controls.a9_entry
    idle = mode_segment_p_code if p else mode_segment_code
    menu = mode_segment_menu_p_code if p else mode_segment_menu_code
    config = small.cursor
    poll = big.put(relocate(idle, config)) + idle.OFFSETS["idle"]
    block = big.put(antireplay.emit_speck64_128_thumb1())
    secure = bool(value & 16)
    tick = R + mode_space.BOARDS[did][3]
    # Undo needs the exact layout only. Rebuilding in verify() then
    # checks all bytes using the supplied pairing value.
    if undo:
        small.put(bytes(56))
    else:
        small.put(struct.pack(
            "<12IH4B2x", block | 1,
            *antireplay.derive_master_key_128(key, salt=mode_link.DOMAIN),
            offsets["profile"], tick, panel.spec.sync_fn | 1, offsets["foreground"] | 1,
            offsets["dial_entry"] | 1, a9 | 1, offsets["wipe"] | 1,
            int(panel.spec.device["sha256"][:4], 16), 3 if secure else 2,
            (value >> 6) & 3 if secure else 0, panel.spec.key_flag_addr-panel.spec.settings_base, last,
        ))
    rx = small.put(relocate(mode_segment_receive_code, config))
    boot = reset(small, offsets["read_slot"])
    entry = page.put(relocate(menu, config))
    inc, dec = navigation(did, last, big, page)
    old_cw = bytes.fromhex("401cc0b2" if c else "521cd2b2" if p else "491cc9b2")
    old_ccw = bytes((last-1,)) + (bytes.fromhex("222276") if p else
              bytes.fromhex("202076") if did.endswith("o") else bytes.fromhex("20fbe7"))

    def edit(addr, old, new):
        pos = addr - BASE
        if undo:
            old, new = new, old
        if body[pos:pos+len(old)] != old:
            raise ValueError(f"{did}: unexpected mode route {addr:#x}")
        body[pos:pos+len(new)] = new
        if report is not None:
            report.append(dict(addr=addr, offset=pos, before=old.hex(" "), after=new.hex(" "),
                               desc="350 模式联动"))

    convert = segment_tcm.place(panel, body, tail, offsets, last + 1, edit, undo, start, ops["wire"], rom)
    if extra and not undo:
        data = bytearray(small.code)
        struct.pack_into("<I", data, config - small.address + 36, convert | 1)
        small.code = bytes(data)
    if patch:
        edit(*patch)
    addr = ops["inc_wrap"] - 6
    edit(addr, old_cw, thumb.t_bl(addr, inc))
    addr = ops["dec_wrap"]
    edit(addr, old_ccw, thumb.t_bl(addr, dec))
    edit(ops["inc_wrap"], bytes((last-1,)), bytes((last+extra,)))
    for name, new in (("foreground", poll), ("read_slot", boot)):
        site = F + dial.hooks(did)[name][0]
        edit(site, thumb.t_bl(site, offsets[name]), thumb.t_bl(site, new))
    site = F + A9[did]
    edit(site, thumb.t_bl(site, a9), thumb.t_bl(site, rx))
    if undo:
        if did in CLOCK or did in DMA:
            raw = reference(panel)
            for region in (big, small, page):
                if region.address < tail:
                    body[region.span()] = raw[region.span()]
        return

    sites = [offsets["menu"]+6] if c else [offsets[name]+4 for name in ("inc", "dec", "menu")]
    for site in sites:
        edit(site, thumb.t_bl(site, offsets["dial_entry"]), thumb.t_bl(site, entry+menu.OFFSETS["edit"]))
    site = offsets["clear"]+2
    edit(site, thumb.t_bl(site, offsets["wipe"]), thumb.t_bl(site, entry+menu.OFFSETS["clear"]))
    for region in (big, small, page):
        body[region.span()] = region.image()
        if report is not None:
            report.append(dict(addr=region.address, offset=region.address-BASE, before="",
                               after=f"{region.size} B", desc="350 地址广播、段码菜单与接收"))
