"""G1 flash C.Fn group, lens and independent lighting pages."""
from __future__ import annotations

import struct

from . import avr_direct, avr_dial_code as dial, avr_shoe, g1_fri as v, shoot_avr
from .avr_rx_settings import branch

PROGRAM = 1 << 31
# Stored tags remain fixed even if more boards join the menu family.
MARKER = {
    "ad360iic": 0x81, "ad360iin": 0x84, "tt685c": 0x87, "tt685f": 0x8A,
    "tt685n": 0x8D, "tt685o": 0x90, "tt685s": 0x93, "v860iic": 0x96,
    "v860iif": 0x99, "v860iin": 0x9C, "v860iio": 0x9F, "v860iis": 0xA2,
}
# Foreground CALL, original service, Fn menu, edit flag, radio channel.
BOARDS = {
    "ad360iic": (0xD00A, 0x6A7C, 0x31A5, 0x39AC, 0x317B),
    "ad360iin": (0xB35A, 0x55C8, 0x3069, 0x389C, 0x302D),
    "tt685c": (0xE998, 0x7672, 0x3355, 0x3B64, 0x332C),
    "tt685f": (0xF126, 0x688E, 0x2E3D, 0x36DE, 0x2DE3),
    "tt685n": (0xCCF4, 0x63B0, 0x30CB, 0x3906, 0x308E),
    "tt685o": (0xD0A2, 0x65AC, 0x2D67, 0x35CB, 0x2D2E),
    "tt685s": (0xD52A, 0x6626, 0x2D6B, 0x35BF, 0x2D32),
    "v860iic": (0xEA08, 0x76D6, 0x3354, 0x3B63, 0x332B),
    "v860iif": (0xF59C, 0x694E, 0x303E, 0x38E0, 0x2FE3),
    "v860iin": (0xCD6C, 0x6414, 0x30CA, 0x3905, 0x308D),
    "v860iio": (0xD510, 0x6660, 0x2F68, 0x37CD, 0x2F2E),
    "v860iis": (0xD992, 0x66D8, 0x2F6C, 0x37C1, 0x2F32),
}


def count(mask):
    return (12 if mask & PROGRAM else 4) + 3


def base(state):
    # Follow the per-group manual requests and contact cooldown.
    return (state + 16) & ~3


def relocate(start):
    if start & 1 or start + len(dial.CODE) > 0x20000:
        raise ValueError("G1 dial outside program memory")
    data = bytearray(dial.CODE)
    for i in dial.OFFSETS:
        opcode, addr = struct.unpack_from("<HH", data, i - 2)
        if opcode not in (0x940C, 0x940E) or addr * 2 >= len(data):
            raise ValueError("Unexpected dial instruction")
        struct.pack_into("<H", data, i, addr + start // 2)
    return bytes(data)


def draw_rows(a, first, mask):
    # The native renderer has four rows per page. Keep r16 = page,
    # r17 = line, as in the original extended preference rows.
    for i in range(count(mask)):
        page, offset = divmod(first + i, 4)
        a.emit(v._avr_cpi(16, page))
        a.brne(f"dial_skip{i}")
        a.emit(v._avr_ldi(17, 9 - offset * 2) + v._avr_ldi(22, i))
        a.rcall("dial_display")
        a.label(f"dial_skip{i}")


def intercept(a, first, direction, exit_pc):
    a.emit(v._avr_cpi(24, first))
    a.brcs("dial_plain" + direction)
    a.emit(v._avr_subi(24, first) + v._avr_mov(22, 24))
    a.emit(v._avr_ldi(20, 1 if direction == "up" else 2))
    a.rcall("dial_turn")
    a.emit(v._avr_jmp(exit_pc))
    a.label("dial_plain" + direction)


def install(a, ops, rom, spec, state, first, mask):
    did, e = spec["id"], spec["flash_ext"]
    site, service, menu, editing, channel = BOARDS[did]
    s = base(state)
    if s < state + 13 or s + 108 > 0x3C70:
        raise ValueError("G1 dial state outside reserved window")
    cursor = e["cfn_sel_ram"]
    wrap = e["cfn_up_wrap"]
    if (branch(rom, site, True) != service
            or rom[wrap-14:wrap-10] != v._avr_lds(24, editing)
            or v._avr_lds(24, menu) + v._avr_cpi(24, 1) not in rom[wrap-30:wrap]
            or (v._avr_lds(24, channel) + v._avr_subi(24, 255) + v._avr_cpi(24, 32))
            not in rom[wrap:wrap+5000]):
        raise ValueError("G1 foreground or Fn state does not match board")
    flags = (3 if e["gr_1based"] else 5) | 64 | (128 if mask & PROGRAM else 0)
    network = (channel, spec["id_addr"])
    out = a.emit

    def literal(pair, addr):
        out(v._avr_ldi(pair, addr & 255) + v._avr_ldi(pair + 1, addr >> 8))

    def command():
        literal(24, s)
        out(v._avr_ldi(18, flags) + v._avr_call(len(rom)))

    a.label("dial_display")
    out(v._avr_ldi(20, 3))
    command()
    out(v._avr_push(28) + v._avr_push(29))
    for offset, x in ((8, 136), (12, 61)):
        literal(26, s + offset)
        out(v._avr_ldi(28, x) + v._avr_ldi(29, 4))
        a.rcall("dial_word")
    out(v._avr_pop(29) + v._avr_pop(28) + v._avr_ret())
    a.label("dial_word")
    out(v._avr_ld_x_inc(20) + v._avr_and(20, 20))
    a.breq("dial_end")
    out(v._avr_cpi(20, 65))
    a.brcs("dial_digit")
    out(v._avr_subi(20, 7))
    a.label("dial_digit")
    out(v._avr_subi(20, 48) + v._avr_mov(24, 17) + v._avr_mov(22, 28))
    out(v._avr_push(26) + v._avr_push(27) + v._avr_call(e["draw_char_fn"]))
    out(v._avr_pop(27) + v._avr_pop(26) + v._avr_subi(28, 7) + v._avr_dec(29))
    a.brne("dial_word")
    a.label("dial_end")
    out(v._avr_ret())

    a.label("dial_turn")
    command()
    for i, src in enumerate(network):
        out(v._avr_lds(24, src) + v._avr_sts(s + 44 + i, 24))
    a.rjmp("dial_check")

    # Run the unmodified foreground save task first. It has no return
    # value. The dial, LCD and interrupt paths never enter the sender.
    ops[site] = v._avr_call(a.pc)
    out(v._avr_call(service))
    out(v._avr_lds(22, s + 4) + v._avr_and(22, 22))
    a.breq("dial_end")
    a.rcall("dial_check")
    out(v._avr_lds(22, s + 4) + v._avr_and(22, 22))
    a.breq("dial_end")
    out(v._avr_cpi(22, count(mask) - 3))
    a.brcs("dial_regular")
    a.rcall("bank_bind")
    a.label("dial_regular")
    out(v._avr_ldi(20, 4))
    command()
    out(v._avr_and(24, 24))
    a.breq("dial_end")
    out(v._avr_lds(24, s) + v._avr_subi(24, 10))
    out(v._avr_lds(22, s + 1) + v._avr_lds(20, s + 2))
    out(v._avr_jmp(avr_direct.TX[did].entry))

    a.label("dial_check")
    out(v._avr_lds(22, s + 4) + v._avr_and(22, 22))
    a.breq("dial_return")
    out(v._avr_lds(24, cursor) + v._avr_subi(24, first) + v._avr_cp(24, 22))
    a.brne("dial_stop")
    for addr, value in ((menu, 1), (editing, 1), (e["wireless_ram"], 3),
                        (avr_shoe.SHOT[did], 0), (state + avr_shoe.COOLDOWN, 0),
                        (avr_shoe.BOARDS[did].busy, 0)):
        out(v._avr_lds(24, addr) + v._avr_cpi(24, value))
        a.brne("dial_stop")
    out(v._avr_lds(24, e["gr_ram"] + 8) + v._avr_andi(24, 3) + v._avr_cpi(24, 2))
    a.breq("dial_stop")
    for i, src in enumerate(network):
        out(v._avr_lds(24, src) + v._avr_lds(25, s + 44 + i) + v._avr_cp(24, 25))
        a.brne("dial_stop")
    a.label("dial_return")
    out(v._avr_ret())
    a.label("dial_stop")
    out(v._avr_ldi(20, 5))
    command()
    out(v._avr_ret())

    a.label("bank_reset")
    a.rcall("bank_bind")
    out(v._avr_ldi(20, 7))
    command()
    out(v._avr_ret())
    a.label("bank_bind")
    # Bind on each bank access, including a factory reset before Fn opens.
    power, g = spec["power_spec"], e["gr_ram"]
    offset = int(e["gr_1based"])
    board = avr_shoe.BOARDS[did]
    enable, modes = shoot_avr._GROUPS[did][:2] if offset else (0, g - 5)
    params = struct.pack(
        "<14H3B", e["ee_rd_fn"] // 2, e["ee_wr_fn"] // 2, e["wireless_ram"], g,
        board.local, power["pwr_arr"] + offset, power["disp_arr"] + offset, modes, enable,
        state + 2 + offset, avr_shoe.SHOT[did], board.busy, state + avr_shoe.COOLDOWN, state,
        8 if power["is_8ev"] else 6, MARKER[did], int(bool(mask & 4)),
    )
    literal(26, s + 48)
    for x in params:
        out(v._avr_ldi(24, x) + v._avr_st_x_inc(24))
    out(v._avr_ret())
