"""A1U/B1 final A9, camera D5 and C.Fn adapter. PCs use byte addresses."""
import struct

import tcm
from . import avr_direct, avr_mode_tcm_code, avr_shoe, g1_fri as v, shoot_avr

# FEC vector, normal and fast main CALLs. F and N fast sites strobe
# a preloaded FIFO. Do not wrap the generic D5 sender or TEST.
SITES = {
    "ad360iic": (0x3941, 0x9308, 0x9334), "ad360iin": (0x3021, 0x7B6E, 0x7B66),
    "tt685c": (0x3AF2, 0xAAD0, 0xAAFC), "tt685n": (0x3082, 0x91EA, 0x91E2),
    "tt685s": (0x2D25, 0x900A, 0x8EDA), "tt685o": (0x2D21, 0x8D88, 0x8C7C),
    "tt685f": (0x2DC6, 0x90E2, 0x8FC4), "v860iic": (0x3AF1, 0xAB34, 0xAB60),
    "v860iin": (0x3081, 0x924E, 0x9246), "v860iis": (0x2F25, 0x9456, 0x9326),
    "v860iif": (0x2FC6, 0x953E, 0x9420), "v860iio": (0x2F21, 0x91DA, 0x90CE),
    "x1tc": (0x238E, 0x95CE, 0x9728), "x1tn": (0x268C, 0xB70A),
    "x1ts": (0x21D9, 0x8BC8, 0x8BCC),
}
BOARD, STATE = 0x3D10, 0x3D30


def binding(spec, state):
    from . import avr_mode, x1t_avr

    d = spec["id"]
    tx = avr_direct.TX[d]
    minimum = bank = over = enable = 0
    count = 5
    if d in avr_mode.X1T:
        modes, fec, power, display = x1t_avr.FIELDS[d]
        role, shot = avr_mode.MASTER, avr_mode.X1T[d][2]
        minimum, bank = spec["settings_base"] + 5, spec["flag_addr"] + 1
    else:
        e, ps = spec["flash_ext"], spec["power_spec"]
        offset = int(e["gr_1based"])
        modes, fec = e["gr_ram"] - 5, SITES[d][0]
        if offset:
            enable, modes, _ = shoot_avr._GROUPS[d]
            count = 3
        role, shot = e["wireless_ram"], avr_shoe.SHOT[d]
        power, display = ps["pwr_arr"] + offset, ps["disp_arr"] + offset
        over = state + 2 + offset
    return struct.pack("<14H", tx.buf, state, spec["ar_ext"]["ch_ram"], spec["id_addr"],
                       role, shot, modes, fec, power, display, enable, over, minimum, bank
                       ) + tcm.compact_profile(d, count)


def install(a, ops, rom, spec, state, module):
    from . import avr_mode as radio

    d = spec["id"]
    tx = avr_direct.TX[d]
    z = d not in radio.X1T and d[-1] in "sof"
    site = tx.entry + (22 if z else 20)
    saved = (v._avr_std_z(22, 2) + v._avr_std_z(20, 3) if z else v._avr_sts(tx.buf + 3, 20))
    if rom[site:site + 4] != saved or site in ops:
        raise ValueError(f"{d}: unexpected final A9 payload")
    ops[site] = v._avr_call(a.pc)
    a.emit(saved)
    for key in (0xB3, 0xB4, 0xB9, 0xE5):
        a.emit(v._avr_cpi(22, key))
        a.breq("meter_wire")
    a.emit(v._avr_ret())
    a.label("meter_wire")
    radio._save(a)
    a.emit(v._avr_ldi(24, 0))
    a.rjmp("meter_dispatch")

    for site in SITES[d][1:]:
        old = rom[site:site + 4]
        if site in ops:
            raise ValueError(f"{d}: overlapping main at {site:#x}")
        if old[:2] == v._avr_ldi(24, 25) and old[3] >> 4 == 13:
            imm = int.from_bytes(old[2:], "little") & 4095
            old = old[:2] + v._avr_call(site + 4 + 2 * ((imm ^ 2048) - 2048))
        elif old[:2] != b"\x0e\x94":
            raise ValueError(f"{d}: invalid camera main")
        ops[site] = v._avr_call(a.pc)
        a.emit(old)
        a.rjmp("meter_main")
    for label, action in (("meter_main", 1), ("meter_apply", 2)):
        a.label(label)
        radio._save(a)
        a.emit(v._avr_ldi(24, action))
        a.rjmp("meter_dispatch")
    a.label("meter_dispatch")
    a.emit(v._avr_lds(19, radio.MAGIC) + v._avr_cpi(19, 0xBA))
    a.breq("meter_bound")
    a.rcall("init")
    a.label("meter_bound")
    # The call follows a fixed-size register restore and the radio module.
    restore = v._AvrAsm(0)
    radio._restore(restore)
    tail = restore.link() + v._avr_ret()
    a.emit(v._avr_call(a.pc + 4 + len(tail) + len(module.CODE)) + tail)


def init(a, spec, state):
    from .avr_mode import _pointer
    params = binding(spec, state)
    if len(params) != STATE - BOARD:
        raise ValueError("Invalid AVR TCM binding")
    a.emit(_pointer(26, BOARD))
    for value in params:
        a.emit(v._avr_ldi(19, value) + v._avr_st_x_inc(19))
    a.emit(v._avr_ldi(19, 32))
    a.label("meter_clear")
    a.emit(v._avr_st_x_inc(1) + v._avr_dec(19))
    a.brne("meter_clear")


def body(start):
    from .avr_mode import relocate
    return relocate(avr_mode_tcm_code, start)
