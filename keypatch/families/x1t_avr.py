"""X1T C/N/S runtime preferences. Preserve the existing GR offset, including ALL."""

from __future__ import annotations

import struct

from common import normalize_options

from families import avr_direct, avr_manual, avr_mode
from families import g1_fri as v
from families import panel_fri as image
from families import x1t_numeric as pages
from families import x1t_usb as usb

SIZE = 1120
LIMIT = usb.LIMIT
# First free bytes beyond the existing board data and radio scratch.
STATE = {"x1tc": 0x2469, "x1tn": 0x277A, "x1ts": 0x22B3}


def menu(spec):
    return spec["x1t_ext"]["cfn_count_orig"] + 2


def battery(pool, spec, patches):
    """Include the existing low-battery segment in the Fn refresh branch."""
    site, render, finish, low, blink, segment = {
        "x1tc": (0x4DC2, 0x47B4, 0x5296, 0x237C, 0x23D9, 0x1AC2),
        "x1tn": (0x5600, 0x4FF6, 0x626E, 0x2683, 0x26E0, 0x18AC),
        "x1ts": (0x3160, 0x2DDA, 0x3CDE, 0x21D2, 0x222B, 0x0E8A),
    }[spec["id"]]
    old = v._AvrAsm(site)
    old.rcall(render)
    old.rjmp(finish)
    a = v._AvrAsm(0)
    a.emit(v._avr_call(render))
    a.emit(v._avr_lds(24, low) + v._avr_lds(25, blink) + v._avr_and(24, 25))
    a.breq("battery_done")
    a.emit(v._avr_ldi(22, 0x1A))
    if spec["id"] != "x1ts":
        # C/N have a second glass layout where (1, 26) is a digit.
        a.emit(v._avr_lds(25, blink - 1) + v._avr_and(25, 25))
        a.brne("battery_icon")
        a.emit(v._avr_ldi(24, 3) + v._avr_ldi(22, 0x11))
        a.label("battery_icon")
    a.emit(v._avr_call(segment))
    a.label("battery_done")
    a.emit(v._avr_jmp(finish))
    addr = pool.alloc_fixed(a.link(), "X1T Fn battery segment", prefer="ar_1")
    patches.append((site, old.link(), v._avr_jmp(addr), "X1T Fn battery refresh"))


def jump(data, at):
    op, lo = struct.unpack_from("<HH", data, at)
    if op != 0x940C:
        raise ValueError(f"Unexpected AVR jump at {at:#x}")
    return lo * 2


POWER = {"x1tc": 0x2404, "x1tn": 0x2715, "x1ts": 0x224A}


# External rows only. The sixth native element on N/S is a separate
# Multi setting at index zero. Keep display and encoded power together.
FIELDS = {
    "x1tc": (0x23CF, 0x238E, 0x2404, 0x231F),
    "x1tn": (0x26D5, 0x268C, 0x2715, 0x25F0),
    "x1ts": (0x2221, 0x21D9, 0x224A, 0x218B),
}


def pointer(reg, address):
    return v._avr_ldi(reg, address & 255) + v._avr_ldi(reg + 1, address >> 8)


def group_code(spec):
    """Use the two encoder tails. Neither function runs on the radio path."""
    d = spec["id"]
    p = spec["x1t_ext"]["pwr_ext"]
    # Rotate each field as a ring of five live and eleven hidden values.
    # Z points at the native row, X walks the hidden rows across calls.
    s = v._AvrAsm(0)

    s.label("live")
    s.emit(v._avr_ldd_z(21, 1) + v._avr_st_z_inc(21) + v._avr_dec(20))
    s.brne("live")
    s.emit(v._avr_ld_x(21) + v._avr_st_z(21) + v._avr_movw(30, 26))
    s.emit(v._avr_adiw(26, 11) + v._avr_ldi(20, 10))
    s.label("hidden")
    s.emit(v._avr_ldd_z(21, 1) + v._avr_st_z_inc(21) + v._avr_dec(20))
    s.brne("hidden")
    s.emit(v._avr_st_z(19) + v._avr_ret())
    shift = s.link()
    a = v._AvrAsm(0)
    a.emit(v._avr_ldi(18, 1) + v._avr_sbrc(25, 0) + v._avr_ldi(18, 15))
    a.label("turn")
    a.emit(pointer(26, STATE[d] + 4))
    for addr in FIELDS[d]:
        a.emit(pointer(30, addr))
        a.rcall("field")
    a.emit(v._avr_dec(18))
    a.brne("turn")
    a.emit(v._avr_ret())
    a.label("field")
    a.emit(v._avr_ldd_z(19) + v._avr_ldi(20, 4))
    a.emit(v._avr_jmp(p["enc_sw_cave"]["end"] - len(shift)))
    return shift, bit_code(spec) + a.link()


def bit_code(spec):
    a = v._AvrAsm(0)
    emit = a.emit
    first = menu(spec)
    a.label("bit")
    emit(v._avr_subi(24, first) + v._avr_mov(18, 24) + v._avr_ldi(24, 1))
    a.label("bit_loop")
    emit(v._avr_and(18, 18))
    a.breq("ready")
    emit(v._avr_lsl(24) + v._avr_dec(18))
    a.rjmp("bit_loop")
    a.label("ready")
    emit(v._avr_ret())

    return a.link()


def swap_tail(spec):
    """Exchange the two native D/E modes with the muted pair on a width change."""
    d = spec["id"]
    return (
        pointer(30, FIELDS[d][0] + 3)
        + pointer(26, STATE[d] + 2)
        + b"".join(
            v._avr_ldd_z(18)
            + v._avr_ld_x(19)
            + v._avr_st_z_inc(19)
            + v._avr_st_x_inc(18)
            for _ in range(2)
        )
        + v._avr_ret()
    )


def blank_bank(spec):
    state = STATE[spec["id"]]
    a = v._AvrAsm(0)
    a.emit(pointer(30, state + 2) + v._avr_ldi(24, 6))
    a.label("blank_next")
    a.emit(v._avr_st_z_inc(24) + v._avr_cpi(30, (state + 15) & 255))
    a.brne("blank_check")
    a.emit(v._avr_ldi(24, 0))
    a.label("blank_check")
    a.emit(v._avr_cpi(30, (state + 48) & 255))
    a.brne("blank_next")
    a.emit(v._avr_ret())
    return a.link()


def write_row(spec):
    """X is the power address. Mirror only clamped values into the display."""
    d = spec["id"]
    # Only the displaced array lies above 0x80 within its SRAM page.
    assert (POWER[d] & 255) < 124 and 128 <= ((STATE[d] + 26) & 255) <= 245
    delta = POWER[d] - FIELDS[d][3]
    a = v._AvrAsm(0)
    a.emit(v._avr_st_x(24) + v._avr_movw(22, 30) + v._avr_movw(30, 26))
    a.emit(v._avr_sbrc(30, 7))
    a.rjmp("hidden_display")
    a.emit(v._avr_subi(30, delta & 255) + v._avr_sbci(31, delta >> 8))
    a.emit(v._avr_st_z(24))
    a.rjmp("written")
    a.label("hidden_display")
    a.emit(v._avr_std_z(24, 11))
    a.label("written")
    a.emit(v._avr_movw(30, 22) + v._avr_ret())
    return a.link()


def _rows(a, spec):
    """Clamp native, displaced and temporarily muted manual rows in place."""
    d = spec["id"]
    modes = SHOE[d][7]
    state = STATE[d]
    unit = 8 if spec["x1t_ext"]["pwr_ext"]["is_8ev"] else 6
    emit = a.emit
    a.label("rows")
    emit(v._avr_lds(18, STATE[d]) + v._avr_ldi(19, unit * 7))
    emit(v._avr_lds(24, spec["settings_base"] + 5) + v._avr_sbrc(24, 0))
    emit(v._avr_ldi(19, unit * 8))
    # The shadow pair holds D/E modes on a three-position page, their
    # power bytes remain in the native array. Otherwise both bytes are
    # OFF or parked TTL, so neither can trigger a manual clamp.
    for mode, power, count in (
        (state + 4, state + 26, 11),
        (state + 2, POWER[d] + 3, 2),
        (modes, POWER[d], 5),
    ):
        # After the shadow pair, X points to the end of the live array.
        x = v._avr_sbiw(26, 5) if count == 5 else pointer(26, power)
        z = v._avr_sbiw(30, 13) if count == 2 else pointer(30, mode)
        emit(z + x + v._avr_ldi(20, count))
        if count != 5:
            a.rcall("row_check")
    a.label("row_check")
    emit(v._avr_ld_z_inc(24) + v._avr_cpi(24, 1))
    a.brne("row_done")
    emit(v._avr_ld_x(24) + v._avr_cpi(24, 254))
    a.brne("row_low")
    emit(v._avr_sbrc(18, 2))
    a.rjmp("row_done")
    emit(v._avr_ldi(24, 0))
    a.rjmp("clamp")
    a.label("row_low")
    emit(v._avr_sbrc(18, 1))
    a.rjmp("row_done")
    emit(v._avr_cp(19, 24))
    a.brcc("row_done")
    emit(v._avr_cpi(24, unit * 10 + 1))
    a.brcc("row_done")
    avr_manual.detent(a, 24, unit, "row_done")
    emit(v._avr_mov(24, 19))
    a.label("clamp")
    if d == "x1tc":
        e = spec["x1t_ext"]
        emit(
            v._avr_call(
                e["cave1_addr"]
                + len(bytes.fromhex(e["cave1_orig"]))
                - len(write_row(spec))
            )
        )
    else:
        a.rcall("write_row")
    a.label("row_done")
    emit(v._avr_adiw(26, 1) + v._avr_dec(20))
    a.brne("row_check")
    emit(v._avr_ret())
    if d != "x1tc":
        a.label("write_row")
        emit(write_row(spec))


def _settings(a, ops, rom, spec, mask):
    d = spec["id"]
    e = spec["x1t_ext"]
    state = STATE[d]
    first = menu(spec)
    numeric = d in pages.MODULES
    if d == "x1tn":
        _, n_labels = n_mode_code(spec)
    emit = a.emit

    def hook(site):
        original = jump(rom, site)
        ops[site] = v._avr_jmp(a.pc)
        return original

    for name, op, i in (
        ("cfn_up_wrap", v._avr_cpi, first),
        ("cfn_dn_wrap", v._avr_ldi, first - 1),
    ):
        addr = e[name]
        if rom[addr : addr + 2] != op(24, i):
            raise ValueError("X1T Fn number changed")
        more = (18 if mask & pages.PROGRAM else 10) if numeric else 0
        ops[addr] = op(24, i + 3 + more)

    bit = e["pwr_ext"]["enc_pwr"]["end"] - len(group_code(spec)[1])
    # Both directions enter the same handler with the direction in r25.
    original = hook(e["cfn_val_up"] + 2)
    if hook(e["cfn_val_dn"] + 2) != original:
        raise ValueError("Unpaired X1T edit handlers")
    emit(v._avr_lds(24, e["cfn_sel_ram"]) + v._avr_cpi(24, first))
    a.brcc("edit")
    width = 7 if d == "x1tn" else 6
    swap = v._avr_call(e["pwr_ext"]["ee_disps"][0]["addr"] + 10)
    emit(v._avr_lds(22, spec["settings_base"] + width))
    emit(v._avr_cpi(24, width))
    a.brne("check_offset")
    # Up selects five, down selects three. Ignore a repeated end stop.
    emit(v._avr_cp(22, 25))
    a.brne("native_edit")
    if d == "x1tn":
        emit(v._avr_sbrc(22, 0))
        emit(v._avr_call(n_labels["logical_modes"]))
    emit(swap)
    if d == "x1tn":
        emit(v._avr_sbrs(22, 0))
        emit(v._avr_call(n_labels["physical_modes"]))
    a.rjmp("native_edit")
    a.label("check_offset")
    emit(v._avr_cpi(24, first - 1))
    a.brne("native_edit")
    emit(v._avr_sbrs(22, 0) + swap)
    if d == "x1tn":
        emit(v._avr_sbrc(22, 0))
        emit(v._avr_call(n_labels["logical_modes"]))
    emit(v._avr_call(bit + len(bit_code(spec))))
    emit(v._avr_sbrs(22, 0) + swap)
    if d == "x1tn":
        emit(v._avr_sbrc(22, 0))
        emit(v._avr_call(n_labels["physical_modes"]))
    if d == "x1ts":
        # S suppresses unchanged modes by position even after GR changes.
        emit(pointer(30, 0x2137) + v._avr_ldi(18, 253))
        emit(v._avr_st_z_inc(18) * 5)
    a.rcall("rows")
    a.label("native_edit")
    emit(v._avr_jmp(original))
    a.label("edit")
    if numeric:
        pages.edit(a, e, d, first, mask)
    emit(v._avr_call(bit))
    emit(v._avr_lds(18, state) + v._avr_eor(18, 24) + v._avr_sts(state, 18))
    emit(v._avr_sbrs(24, 0))
    a.rcall("rows")
    a.label("return_edit")
    emit(v._avr_sbrs(25, 0) + v._avr_jmp(e["cfn_val_up_exit"]))
    emit(v._avr_jmp(e["cfn_val_dn_exit"]))
    for ver in ("v1", "v2"):
        site = "cfn_disp_" + ver
        if site not in e:
            continue
        target = hook(e[site])
        emit(v._avr_cpi(30, first))
        a.brcc("draw_" + ver)
        emit(v._avr_jmp(target))
        a.label("draw_" + ver)
        if numeric:
            pages.draw(a, e, d, first, mask, ver)
        emit(v._avr_mov(24, 30))
        emit(v._avr_call(bit))
        emit(v._avr_lds(18, state) + v._avr_and(18, 24))
        emit(v._avr_ldi(24, 0))
        a.breq("bool_" + ver)
        emit(v._avr_ldi(24, 1))
        a.label("bool_" + ver)
        emit(v._avr_jmp(e[site + "_bool"]))

    # Existing Page 1 offsets 0 and 1 stay with KEY and GR. Tag plus
    # complement at 2/3 defaults to zero across a torn write.
    def read(offset):
        emit(v._avr_ldi(22, offset))
        a.rcall("page_read")

    a.label("page_read")
    emit(v._avr_ldi(24, 1) + v._avr_jmp(e["ee_rd_fn"]))

    # Y is saved by the native prologue. Reuse its compare-before-write
    # subroutine (r28 = Page 1 offset, r29 = data) for the entire bank.
    sync = rom.index(
        v._avr_mov(22, 28) + v._avr_ldi(24, 1) + v._avr_call(e["ee_rd_fn"]),
        jump(rom, e["ee_save_end"]),
        jump(rom, e["ee_save_end"]) + 80,
    )
    target = hook(e["ee_load_end"])
    if numeric:
        pages.invoke(a, d, mask, 6)
    emit(v._avr_sts(state, 1) + v._avr_push(16))
    read(2)
    emit(v._avr_mov(16, 24) + v._avr_andi(24, 0xB8) + v._avr_cpi(24, 0xA0))
    a.brne("loaded")
    read(3)
    emit(v._avr_com(24) + v._avr_cp(24, 16))
    a.brne("loaded")
    emit(v._avr_andi(24, 7 | avr_mode.ENABLE) + v._avr_sts(state, 24))
    a.label("loaded")
    # Bind the bank to its offset, including when power fails before
    # the native KEY/GR tail writes the new selector.
    read(1)
    emit(pointer(28, state + 2) + v._avr_mov(16, 24) + v._avr_subi(16, 0xA5))
    a.label("load_bank")
    emit(v._avr_mov(22, 28) + v._avr_subi(22, (state - 2) & 255))
    a.rcall("page_read")
    emit(v._avr_std_y(24) + v._avr_eor(16, 24) + v._avr_adiw(28, 1))
    emit(v._avr_cpi(28, (state + 49) & 255))
    a.brne("load_bank")
    emit(v._avr_and(16, 16))
    a.breq("valid_bank")
    a.rcall("blank")
    a.label("valid_bank")
    a.rcall("rows")
    emit(v._avr_pop(16) + v._avr_jmp(target))
    a.label("blank")
    if d == "x1tc":
        emit(v._avr_jmp(e["pwr_ext"]["ee_disps"][1]["addr"] + 10))
    else:
        emit(blank_bank(spec))

    for name in ("ee_save_end", "ee_reset_end"):
        target = hook(e[name])
        if name == "ee_reset_end":
            if numeric:
                pages.invoke(a, d, mask, 7)
            emit(v._avr_sts(state, 1) + v._avr_sts(e["gr_ram"], 1))
            a.rcall("rows")
            a.rcall("blank")
            if d == "x1ts":
                # S resets to three positions but initializes all five
                # modes to M. The normal loader mutes D/E only on reboot.
                # A first GR shift must never rotate those stale M values
                # back over the two muted positions in the new window.
                emit(pointer(30, FIELDS[d][0] + 3) + v._avr_ldi(24, 6))
                emit(v._avr_st_z_inc(24) + v._avr_st_z(24))
        a.rcall("save")
        emit(v._avr_jmp(target))
    a.label("save")
    emit(
        v._avr_ldi(28, 2)
        + v._avr_lds(29, state)
        + v._avr_andi(29, 7 | avr_mode.ENABLE)
        + v._avr_ori(29, 0xA0)
        + v._avr_call(sync)
    )
    emit(v._avr_inc(28) + v._avr_com(29) + v._avr_call(sync))
    emit(v._avr_push(16) + v._avr_lds(16, e["gr_ram"]) + v._avr_subi(16, 0xA5))
    a.label("save_bank")
    emit(
        v._avr_inc(28)
        + pointer(30, state - 2)
        + v._avr_add(30, 28)
        + v._avr_adc(31, 1)
        + v._avr_ldd_z(29)
        + v._avr_eor(16, 29)
    )
    emit(v._avr_call(sync) + v._avr_cpi(28, 49))
    a.brne("save_bank")
    emit(v._avr_inc(28) + v._avr_mov(29, 16) + v._avr_pop(16) + v._avr_jmp(sync))

    if d == "x1tn":
        for site, reg in ((0x7254, 24), (0x72E2, 18)):
            if rom[site : site + 4] != v._avr_lds(reg, 0x26DE):
                raise ValueError("N group mode store moved")
            ops[site] = v._avr_call(n_labels[f"manual{reg}"])


def n_mode_code(spec):
    """Use N's existing menu padding. These paths run on a MODE key edit."""
    d = spec["id"]
    state = STATE[d]
    a = v._AvrAsm(0x2B20)
    emit = a.emit
    for reg in (24, 18):
        a.label(f"manual{reg}")
        # Z points to the native mode byte. Retire just this position's
        # parked TTL before a manual -> OFF cycle loses evidence of the edit.
        emit(v._avr_cpi(30, 0xD8))
        a.brne(f"check_e{reg}")
        emit(v._avr_ldi(reg, 6) + v._avr_sts(state + 2, reg))
        a.rjmp(f"finish{reg}")
        a.label(f"check_e{reg}")
        emit(v._avr_cpi(30, 0xD9))
        a.brne(f"finish{reg}")
        emit(v._avr_ldi(reg, 6) + v._avr_sts(state + 3, reg))
        a.label(f"finish{reg}")
        emit(v._avr_lds(reg, 0x26DE) + v._avr_ret())
    # The N loader changes TTL in positions D/E to manual. Park TTL
    # as OFF instead, retaining its logical mode in the two spare
    # bytes while five positions are visible. A manual edit wins.
    for name in ("logical_modes", "physical_modes"):
        a.label(name)
        emit(pointer(30, FIELDS[d][0] + 3) + pointer(26, state + 2))
        emit(v._avr_ldi(20, 6))
        a.label(name + "_next")
        emit(v._avr_ldd_z(18))
        if name == "logical_modes":
            emit(v._avr_cpi(18, 6))
            a.brne(name + "_keep")
            emit(v._avr_ld_x(18))
            a.label(name + "_keep")
            emit(v._avr_st_z_inc(18) + v._avr_st_x_inc(20))
        else:
            emit(v._avr_and(18, 18))
            a.brne(name + "_keep")
            emit(v._avr_st_x(1) + v._avr_st_z(20))
            a.label(name + "_keep")
            emit(v._avr_adiw(26, 1) + v._avr_adiw(30, 1))
        emit(v._avr_cpi(30, (FIELDS[d][0] + 5) & 255))
        a.brne(name + "_next")
        emit(v._avr_ret())

    return a.link(), a.labels


def _power(a, ops, rom, spec):
    e = spec["x1t_ext"]
    p = e["pwr_ext"]
    state = STATE[spec["id"]]
    entry = p["enc_sw_cave"]["start"] + 126
    normal = (56, 64, 80) if p["is_8ev"] else (42, 48, 60)
    lower, higher, extended = normal
    # Avoid the legacy invalid -> 1/128 conversion before the final gate.
    bad = p["enc_pwr"]["start"] + (44 if p["is_8ev"] else 30)
    if rom[bad : bad + 4] != v._avr_ldi(24, 70) + v._avr_ret():
        raise ValueError("Unknown X1T invalid power path")
    ops[bad] = v._avr_ldi(24, 255)
    down = entry + (52 if p["is_8ev"] else 38)
    if rom[entry : entry + 4] != v._avr_and(25, 25) + v._avr_brne(entry + 2, down):
        raise ValueError("Unexpected X1T power step")
    ops[entry] = v._avr_jmp(a.pc)
    emit = a.emit
    # Single and ALL call the same step. Only r24:r25 and Z are scratch.
    emit(v._avr_lds(24, state))
    emit(v._avr_cpi(30, 254))
    a.breq("od_request")
    emit(v._avr_cpi(30, extended + 1))
    a.brcc("invalid")
    emit(v._avr_sbrc(24, 1))
    a.rjmp("direction")
    emit(v._avr_lds(31, spec["settings_base"] + 5) + v._avr_cpi(31, 1))
    emit(v._avr_ldi(31, lower))
    a.brne("test_limit")
    emit(v._avr_ldi(31, higher))
    a.label("test_limit")
    emit(v._avr_cp(30, 31))
    a.brcs("direction")
    a.brne("minimum")
    emit(v._avr_and(25, 25))
    a.breq("direction")
    a.label("minimum")
    emit(v._avr_mov(24, 31))
    a.rjmp("same")
    a.label("invalid")
    emit(v._avr_ldi(24, 255))
    a.rjmp("same")
    a.label("direction")
    emit(v._avr_and(25, 25))
    a.brne("down")
    emit(v._avr_and(30, 30))
    a.brne("up")
    a.label("od_request")
    emit(v._avr_sbrs(24, 2))
    a.rjmp("full")
    emit(v._avr_and(25, 25))
    a.brne("down")
    a.label("up")
    emit(v._avr_jmp(entry + 4))
    a.label("down")
    emit(v._avr_jmp(down))
    a.label("full")
    emit(v._avr_ldi(24, 0))
    a.label("same")
    emit(v._avr_mov(25, 24) + v._avr_ret())


def _preflight(a, ops, rom, spec):
    """The stock ALL loops check every request before invoking a dial step."""
    d = spec["id"]
    state = STATE[d]
    emit = a.emit
    c = d == "x1tc"
    settings = spec["settings_base"]
    upper, indirect, lower, select = {
        "x1tc": (0x804A, 0x8254, None, ((0x8E08, 24), (0x8E70, 24), (0x8F1C, 20))),
        "x1tn": (0x8904, 0x8B5E, 0x9602, ((0x9836, 26),)),
        "x1ts": (0x5F4C, 0x6152, 0x6B24, ((0x6D38, 26),)),
    }[d]

    def check(site, raw):
        if rom[site : site + len(raw)] != raw:
            raise ValueError(f"Unknown X1T ALL guard at {site:#x}")

    def ceiling(reg, label):
        # The existing TST or CPSE treats zero as blocked. Preserve its
        # input except at the extra detent. R19 must survive the loop.
        emit(v._avr_cpi(reg, 254))
        a.breq(label)
        emit(v._avr_and(reg, reg))
        a.brne(label + "_return")
        emit(v._avr_push(19) + v._avr_lds(19, state) + v._avr_sbrc(19, 2))
        emit(v._avr_ldi(reg, 1))
        emit(v._avr_pop(19))
        a.rjmp(label + "_return")
        a.label(label)
        emit(v._avr_ldi(reg, 0))
        a.label(label + "_return")
        emit(v._avr_and(reg, reg) + v._avr_ret())

    if c:
        for k in range(3):
            old = v._avr_lds(24, 0x2305 + k)
            for site in (0x7F78 + 10 * k, 0x8146 + 10 * k):
                check(site, old + v._avr_and(24, 24))
                ops[site] = v._avr_call(a.pc)
            emit(old)
            a.rjmp("ceiling24")
    check(upper, v._avr_ld_x(24) + v._avr_and(24, 24))
    ops[upper] = v._avr_call(a.pc)
    emit(v._avr_ld_x(24))
    a.label("ceiling24")
    ceiling(24, "block24")
    old, reg = {
        "x1tc": ("bb4d2c91", 18),
        "x1tn": ("f84d9081", 25),
        "x1ts": ("fd4d8081", 24),
    }[d]
    check(indirect, bytes.fromhex(old))
    ops[indirect] = v._avr_call(a.pc)
    emit(bytes.fromhex(old))
    if reg == 24:
        a.rjmp("ceiling24")
    else:
        # Preserve r24 and return the same test flags for the alternate ABI.
        emit(v._avr_push(24) + v._avr_mov(24, reg))
        a.rcall("ceiling24")
        emit(v._avr_mov(reg, 24) + v._avr_pop(24) + v._avr_ret())
    # Only relax the lower limit. Multi still uses its own upper guard.
    # C has three separate native return points for the same selection.
    if c:
        a.label("read_low")
        emit(v._avr_lds(24, state) + v._avr_andi(24, 2))
        a.brne("read_low_done")
        emit(v._avr_lds(24, settings + 5))
        a.label("read_low_done")
        emit(v._avr_ret())
    for site, reg in select:
        old = v._avr_lds(24, settings + 5)
        check(site, old + v._avr_cpi(24, 1))
        ops[site] = v._avr_jmp(a.pc)
        if c:
            a.rcall("read_low")
            a.breq(f"native{site}")
        else:
            emit(v._avr_lds(24, state) + v._avr_sbrs(24, 1))
            a.rjmp(f"native{site}")
        emit(v._avr_ldi(reg, 80 if c else 60) + v._avr_jmp(site + 14))
        a.label(f"native{site}")
        if not c:
            emit(old)
        emit(v._avr_jmp(site + 4))
    if lower:
        for site, limit in ((lower, 42), (lower + 8, 48)):
            check(site, v._avr_ld_x(24) + v._avr_cpi(24, limit))
            ops[site] = v._avr_call(a.pc)
            emit(v._avr_lds(24, state) + v._avr_sbrs(24, 1))
            a.rjmp(f"native{limit}")
            emit(v._avr_ld_x(24) + v._avr_cpi(24, 60) + v._avr_ret())
            a.label(f"native{limit}")
            emit(v._avr_ld_x(24) + v._avr_cpi(24, limit) + v._avr_ret())


def _transmit(a, ops, rom, spec):
    d = spec["id"]
    tx = avr_direct.TX[d]
    state = STATE[d]
    original = jump(rom, tx.entry)
    # A direct B9 can bypass conversion. The regular sender still owns
    # address mapping and preserves ALL. N/S have a paired CLI/SEI.
    stock = rom.index(avr_direct._original(tx), original, original + 64)
    if d != "x1tc":
        stock -= 2
        if rom[stock : stock + 2] != v._u16(0x94F8):
            raise ValueError("Unexpected X1T radio entry")
    ops[tx.entry] = v._avr_jmp(a.pc)
    emit = a.emit
    emit(v._avr_cpi(22, 0xB9))
    a.brne("manual")
    emit(v._avr_lds(25, spec["settings_base"] + 1) + v._avr_cpi(25, 1))
    a.breq("no_meter")
    emit(v._avr_lds(25, state) + v._avr_sbrs(25, 0))
    a.rjmp("standard")
    a.rjmp("send")
    a.label("no_meter")
    if d != "x1tc":
        emit(v._u16(0x9478))
    emit(v._avr_ret())
    a.label("standard")
    emit(v._avr_jmp(stock))
    a.label("manual")
    emit(v._avr_cpi(22, 0xBC))
    a.breq("request")
    emit(v._avr_cpi(22, 0xBD))
    a.brne("send")
    a.label("request")
    emit(v._avr_cpi(20, 254))
    a.brne("range")
    emit(v._avr_cpi(22, 0xBC))
    a.brne("disable")
    avr_manual.transmit(a, state, 1, 2, spec["settings_base"] + 5)
    emit(v._avr_jmp(original))


# ISR branch, early return, port IN, bit, digital link, shutter, lockout,
# panel mode array and the preparation entries driving this camera shoe.
SHOE = {
    "x1tc": (0x98D6, 0x9A7C, 0x768, 1, 0x23B8, 0x2367, 0x231D, 0x23CF, ((0xA8DE, 9),)),
    "x1tn": (0x9A78, 0x9D92, 0x688, 3, 0x26B4, 0x2645, 0x25ED, 0x26D5, ((0xB73C, 10),)),
    "x1ts": (
        0x6F6C,
        0x6FBC,
        0x768,
        1,
        0x2210,
        0x21BC,
        0x2188,
        0x2221,
        ((0x842A, 13), (0x85C6, 13)),
    ),
}


def _shoe(a, ops, rom, spec):
    """C.Fn-01 selects the shoe even if the digital link outlives the camera."""
    d = spec["id"]
    site, done, pin, bit, link, sync, busy, groups, entries = SHOE[d]
    settings = spec["settings_base"]
    shoot = settings + (9 if d == "x1tn" else 8)
    emit = a.emit
    selected = v._avr_lds(24, settings + 1) + v._avr_cpi(24, 1)

    def replace(site, expected):
        if rom[site : site + 4] != expected:
            raise ValueError(f"Unknown {d} shoe instruction at {site:#x}")
        ops[site] = v._avr_jmp(a.pc)

    native = v._avr_lds(24, link)
    replace(site, native)
    emit(selected)
    a.breq("center")
    emit(native + v._avr_jmp(site + 4))
    a.label("center")
    emit(v._avr_lds(24, pin) + v._avr_sbrc(24, bit))
    a.rjmp("release_done")
    # Share the zero test to keep the contact guard inside the C image.
    emit(v._avr_lds(24, busy))
    for addr in (settings + 4, shoot, shoot + 1):
        emit(v._avr_lds(25, addr) + v._avr_or(24, 25))
    a.brne("release_done")
    emit(v._avr_lds(24, sync) + v._avr_sbrc(24, 4))
    a.rjmp("release_done")
    emit(v._avr_andi(24, 15) + v._avr_cpi(24, 8))
    a.breq("release_done")
    # M/OFF only, with at least one M. The poller visits all five
    # addresses, including the unused slots on a three-group page.
    emit(v._avr_ldi(30, groups & 255) + v._avr_ldi(31, groups >> 8))
    emit(v._avr_ldi(25, 5) + v._avr_ldi(18, 0))
    a.label("mode")
    emit(v._avr_ld_z_inc(24) + v._avr_cpi(24, 6))
    a.breq("next_group")
    emit(v._avr_cpi(24, 1))
    a.brne("release_done")
    emit(v._avr_ldi(18, 1))
    a.label("next_group")
    emit(v._avr_dec(25))
    a.brne("mode")
    emit(v._avr_and(18, 18))
    a.breq("release_done")
    emit(v._avr_ldi(24, 0) + v._avr_jmp(site + 4))
    a.label("release_done")
    emit(v._avr_jmp(done))
    ports = [(pin + 1, 0xFC)]
    if d == "x1tc":
        # A second ISR on INT1 handles the C digital high-speed signal.
        old = v._avr_lds(24, sync)
        replace(0x97C8, old)
        emit(selected)
        a.breq("ignore_high")
        emit(old + v._avr_jmp(0x97CC))
        a.label("ignore_high")
        emit(v._avr_jmp(0x986E))
        ports.append((0x649, 0xF3))
    if d == "x1tn":
        # The N group loop originally sent B9 before B3. Start the round
        # on entry to that loop, keeping the single native 500 us interval.
        # Non-group paths (including Multi) still enter the original B3.
        displaced = bytes.fromhex("0f2ef5ed")
        replace(0xB784, displaced)
        if (
            rom[0xB830:0xB834]
            != v._avr_breq(0xB830, 0xB834) + v._avr_rjmp(0xB832, 0xB7B0)
            or rom[0xB834:0xB83C]
            != v._avr_lds(24, 0x262F) + v._avr_cpi(24, 1) + v._avr_brne(0xB83A, 0xB846)
            or rom[0xB84C:0xB854]
            != v._avr_rcall(0xB84C, 0xB5E4)
            + v._avr_ldi(24, 244)
            + v._avr_ldi(25, 1)
            + v._avr_rcall(0xB852, 0xAF24)
        ):
            raise ValueError("Unknown X1T N measurement order")
        ops[0xB830] = v._avr_breq(0xB830, 0xB854)
        emit(v._avr_lds(20, 0x262F) + v._avr_cpi(20, 1))
        a.breq("n_sync")
        emit(v._avr_ldi(20, 0))
        a.label("n_sync")
        emit(v._avr_ldi(22, 0xB3) + v._avr_ldi(24, 80) + v._avr_call(0xB5E4))
        emit(v._avr_ldi(24, 244) + v._avr_ldi(25, 1) + v._avr_call(0xAF24))
        emit(displaced + v._avr_jmp(0xB788))

    # The RF code enables interrupts between packets. Keep the port
    # interrupt pending until the last arm packet, even across those SEIs.
    # Save each caller's interrupt levels, including disabled inputs.
    for entry, r in entries:
        old = v._avr_push(r) + v._avr_push(r + 1)
        replace(entry, old)
        emit(selected)
        a.brne(f"start{entry}")
        emit(v._avr_ret())
        a.label(f"start{entry}")
        for ctrl, mask in ports:
            emit(
                v._avr_lds(24, ctrl)
                + v._avr_push(24)
                + v._avr_andi(24, mask)
                + v._avr_sts(ctrl, 24)
            )
        a.rcall(f"preparation{entry}")
        for ctrl, _ in reversed(ports):
            emit(v._avr_pop(24) + v._avr_sts(ctrl, 24))
        emit(v._avr_ret())
        a.label(f"preparation{entry}")
        if d == "x1tc":
            # The two C shutter variants (09 and the ordinary group
            # packet) send only BE for Multi. In ALL the camera needs its
            # complete A-C bank, D/E OFF and BF even without a panel edit.
            # Use the existing full refresh inside the two-port guard.
            full = 0xADDE
            if rom[full : full + 4] != v._avr_push(7) + v._avr_push(8):
                raise ValueError("X1T C Multi snapshot moved")
            for addr, val in (
                (shoot, 1),
                (shoot + 1, 0),
                (0x23D6, 0),
                (0x23E3, 2),
                (0x2362, 0),
                (sync, 10),
            ):
                emit(v._avr_lds(24, addr) + v._avr_cpi(24, val))
                a.brne("camera_c")
            emit(v._avr_call(full))
            a.label("camera_c")
        emit(old + v._avr_jmp(entry + 4))


def program(spec, rom, mask, key):
    a = v._AvrAsm(len(rom))
    ops = {}
    _rows(a, spec)
    _settings(a, ops, rom, spec, mask)
    for func in (_power, _preflight, _transmit, _shoe):
        if spec["id"] == "x1tc" and func is _preflight:
            func(v._AvrAsm(pages.ALL_GUARD), ops, rom, spec)
        else:
            func(a, ops, rom, spec)
    if spec["id"] in pages.MODULES:
        code = pages.finish(a, ops, rom, spec["id"], mask)
        if mask & usb.USB:
            code = usb.attach(spec, code, rom, ops)
        return avr_mode.attach(
            spec, rom, code, ops, key, secure=bool(mask & 1), station=(mask >> 1) & 3,
            state=STATE[spec["id"]], last=menu(spec)+3+(18 if mask & pages.PROGRAM else 10),
        )
    return a.link(), ops


def _pack(options):
    return (
        int(options["anti_replay"])
        | (int(options["tx_id"]) if options["anti_replay"] else 0) << 1
        | (pages.PROGRAM if options.get("led_mgr") else 0)
        | (usb.USB if options.get("usb_trigger") else 0)
    )


def apply(spec, device, data, key, options):
    opts = normalize_options(device, options)
    base, report = v.apply_spec(spec, device, data, key, options=opts)
    mask = _pack(opts)
    enabled = bool(mask & usb.USB)
    result = image.install(
        pages.fit(spec, base, report), usb.size(spec, enabled), LIMIT, mask,
        lambda b: program(spec, b, mask, key), report, compact=True, second_bank=True,
    )
    return result, report


def verify(spec, device, data, key, options):
    if len(data) == spec["fri_size"]:
        return v.verify_spec(spec, device, data, key, options=options)
    try:
        enabled = len(data) == device.get("out_size_usb")
        size = usb.size(spec, enabled)
        base, mask = image.restore(data, size)
        detected = {"anti_replay": bool(mask & 1), "tx_id": str(mask >> 1 & 3)}
        if spec["id"] in pages.MODULES:
            detected["led_mgr"] = bool(mask & pages.PROGRAM)
            detected["usb_trigger"] = bool(mask & usb.USB)
        opts = normalize_options(
            device, detected | dict(options or {}),
        )
        pages.check(spec, base, key, opts)
        if (
            mask != _pack(opts) or enabled != bool(mask & usb.USB)
            or image.install(
                base, size, LIMIT, mask, lambda b: program(spec, b, mask, key),
                compact=True, second_bank=True,
            )
            != data
        ):
            raise ValueError("X1T AVR overlay mismatch")
    except (ValueError, IndexError, AssertionError, struct.error) as exc:
        return [(False, str(exc))]
    return v.verify_spec(spec, device, base, key, options=opts) + [
        (True, "X1T TTL TX / LOW / OD")
    ]
