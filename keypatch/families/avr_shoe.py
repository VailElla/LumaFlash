"""G1 PC1 center input. Reuse the board's original pin check, RF and M drivers."""

from __future__ import annotations

from typing import NamedTuple

from families import g1_fri as v
from families import shoot_avr


class Board(NamedTuple):
    select: int
    link: int
    trigger: int
    factory: int
    ready: int
    busy: int
    head: int
    radio: int
    tick: int
    counter: int
    secondary: int = 0
    inhibit: int = 0
    local: int = 0


BOARDS = {
    "ad360iic": Board(
        0xCABE,
        0x3971,
        0xCB10,
        0x91D0,
        0x3163,
        0x31A7,
        0x8FA2,
        0xE574,
        0xCEFE,
        0x3983,
        0xCB82,
        0x39A8,
        0x396A,
    ),
    "ad360iin": Board(
        0xADCA, 0x3854, 0xAE14, 0x7A2A, 0x2FFD, 0x306B, 0x7832, 0xC878, 0xB256, 0x386E
    ),
    "v860iic": Board(
        0xE4A8,
        0x3B29,
        0xE4FA,
        0xA9EC,
        0x3313,
        0x3357,
        0xA6D2,
        0x105CA,
        0xE8EA,
        0x3B3A,
        0xE56C,
        0x3B5F,
        0x3B23,
    ),
    "v860iin": Board(
        0xC7C2, 0x38BE, 0xC80C, 0x90EE, 0x305D, 0x30CD, 0x8E00, 0xE878, 0xCC56, 0x38D7
    ),
    "v860iis": Board(
        0xD350, 0x3773, 0xD3B8, 0x9C90, 0x2EE4, 0x2F6F, 0x9978, 0xF422, 0xD844, 0x378D
    ),
    "v860iif": Board(
        0xF00A, 0x385F, 0xF0BE, 0x9C5C, 0x2F6C, 0x3042, 0x9944, 0x110CC, 0xF486, 0x3887
    ),
    "v860iio": Board(
        0xCF6A, 0x377F, 0xD020, 0x98E0, 0x2EE0, 0x2F6B, 0x95C8, 0xF9F6, 0xD3F4, 0x3799
    ),
    "tt685c": Board(
        0xE438,
        0x3B2A,
        0xE48A,
        0xA988,
        0x3314,
        0x3358,
        0xA66E,
        0x105F0,
        0xE87A,
        0x3B3B,
        0xE4FC,
        0x3B60,
        0x3B24,
    ),
    "tt685n": Board(
        0xC74A, 0x38BF, 0xC794, 0x908A, 0x305E, 0x30CE, 0x8D9C, 0xE896, 0xCBDE, 0x38D8
    ),
    "tt685s": Board(
        0xCEE8, 0x3571, 0xCF50, 0x9842, 0x2CE5, 0x2D6D, 0x952A, 0xEF60, 0xD3DC, 0x358B
    ),
    "tt685f": Board(
        0xEB94, 0x365D, 0xEC48, 0x9800, 0x2D6D, 0x2E40, 0x94E8, 0x10BFC, 0xF010, 0x3685
    ),
    "tt685o": Board(
        0xCAFE, 0x357D, 0xCBB4, 0x948E, 0x2CE1, 0x2D69, 0x9176, 0xF4FA, 0xCF86, 0x3597
    ),
}

PIN = 16
COOLDOWN = 12

# Camera command byte read by the native digital main preparation.
SHOT = {
    "ad360iic": 0x31B2, "ad360iin": 0x3079,
    "v860iic": 0x3362, "v860iin": 0x30DB, "v860iis": 0x2F7F,
    "v860iif": 0x3054, "v860iio": 0x2F7B,
    "tt685c": 0x3363, "tt685n": 0x30DC, "tt685s": 0x2D7D,
    "tt685f": 0x2E52, "tt685o": 0x2D79,
}


def connect(a, ops, rom, spec, mask, state):
    d = spec["id"]
    b = BOARDS[d]
    fe = spec["flash_ext"]
    gr = fe["gr_ram"]
    pwr = spec["power_spec"]["pwr_arr"]
    hold = state + COOLDOWN
    emit = a.emit
    lds, sts = v._avr_lds, v._avr_sts

    def hook(site, expected):
        if rom[site : site + 4] != expected:
            raise ValueError(f"Unexpected {d} shoe site {site:#x}")
        ops[site] = v._avr_call(a.pc)

    # A stale digital registration must not override a persisted PC1 input.
    # C also has an independent INT1 digital path on the same port.
    for site, source, replacement in (
        (b.select, b.link, 0),
        (b.secondary, b.inhibit, 1),
    ):
        if not site:
            continue
        original = lds(24, source)
        hook(site, original)
        emit(
            original
            + lds(25, state)
            + v._avr_sbrc(25, 4)
            + v._avr_ldi(24, replacement)
            + v._avr_ret()
        )

    # Decrement on the same timer as the native inhibit counter. No spin
    # loop in the shutter path and no dependence on the main loop cadence.
    old = lds(24, b.counter)
    hook(b.tick, old)
    emit(lds(24, hold) + v._avr_and(24, 24))
    a.breq("pin_idle")
    emit(v._avr_dec(24) + sts(hold, 24))
    a.label("pin_idle")
    emit(old + v._avr_ret())

    hook(b.trigger, v._avr_call(b.factory))
    emit(lds(24, state) + v._avr_sbrs(24, 4) + v._avr_jmp(b.factory))

    def require(addr, value, bits=255):
        emit(lds(24, addr))
        if bits != 255:
            emit(v._avr_andi(24, bits))
        emit(v._avr_cpi(24, value))
        a.breq(a.pc + 4)
        emit(v._avr_ret())

    emit(lds(24, SHOT[spec["id"]]) + v._avr_andi(24, 15) + v._avr_cpi(24, 8))
    a.brne(a.pc + 4)
    emit(v._avr_ret())
    require(hold, 0)
    require(b.ready, 1)
    require(b.busy, 0)
    require(shoot_avr.flag(spec, bool(mask & 16)), 0)
    require(gr + 8, 1, 0x13)
    # r18 bit 0 is the head, bit 1 means at least one manual remote.
    emit(v._avr_ldi(18, 1) + lds(24, fe["wireless_ram"]) + v._avr_and(24, 24))
    a.brne("pin_master")
    a.rjmp("pin_head")
    a.label("pin_master")
    emit(v._avr_cpi(24, 3))
    a.breq(a.pc + 4)
    emit(v._avr_ret())

    def manual(name, enabled, modes, start, count):
        for i in range(count):
            end = f"pin_{name}_{i}"
            if enabled:
                emit(lds(24, enabled + i) + v._avr_and(24, 24))
                a.breq(end)
            if modes:
                emit(lds(24, modes + i))
                if not enabled:
                    emit(v._avr_cpi(24, 2))
                    a.brcc(end)
                emit(v._avr_cpi(24, 1))
                a.breq(a.pc + 4)
                emit(v._avr_ret())
            emit(lds(24, pwr + start + i) + v._avr_cpi(24, 255))
            a.breq(end)
            emit(v._avr_ori(18, 2))
            if i == 0 and b.local:
                emit(lds(24, b.local) + v._avr_sbrc(24, 0) + v._avr_ori(18, 1))
            a.label(end)

    emit(v._avr_ldi(18, 0))
    if b.local:
        emit(lds(24, gr + 1) + v._avr_cpi(24, 1))
        a.breq("pin_individual")
        manual("shared", 0, 0, 0, 3)
        a.rjmp("pin_head")
        a.label("pin_individual")
        manual("individual", 0, gr - 5, 0, 5)
    else:
        enable, modes, _ = shoot_avr._GROUPS[d]
        emit(lds(24, enable - 1) + v._avr_cpi(24, 1))
        a.brne("pin_remote")
        # On N the byte just before group A is the camera command,
        # normally zero after boot. The head uses the gr+8 mode checked
        # above. The other boards also have a separate head mode.
        if modes - 1 != SHOT[d]:
            require(modes - 1, 1)
        emit(v._avr_ori(18, 1))
        a.label("pin_remote")
        manual("remote", enable, modes, 1, 3)
    a.label("pin_head")
    emit(lds(24, pwr) + v._avr_cpi(24, 255))
    a.brne("pin_enabled")
    emit(v._avr_andi(18, 2))
    a.label("pin_enabled")
    emit(v._avr_and(18, 18))
    a.breq("pin_done")
    emit(v._avr_ldi(24, 4) + sts(hold, 24))
    emit(v._avr_sbrs(18, 1))
    a.rjmp("pin_local")
    emit(v._avr_push(18) + v._avr_ldi(24, 9) + v._avr_call(b.radio) + v._avr_pop(18))
    a.label("pin_local")
    emit(v._avr_sbrc(18, 0) + v._avr_jmp(b.head))
    a.label("pin_done")
    emit(v._avr_ret())


# C: ordinary A, individual A-E, manual, Multi. Other mounts: normal and HSS.
PREP = {
    "ad360iic": (0xE5FA, 0xE682, 0xE6FA, 0xE878),
    "ad360iin": (0xCA0E, 0xCB62),
    "v860iic": (0x10650, 0x106D8, 0x10750, 0x108CE),
    "v860iin": (0xEA0E, 0xEB62),
    "v860iis": (0xF4D2, 0xF756),
    "v860iif": (0x118C6, 0x11C54),
    "v860iio": (0x10408, 0x1083C),
    "tt685c": (0x10676, 0x106FE, 0x10776, 0x108F4),
    "tt685n": (0xEA2C, 0xEB80),
    "tt685s": (0xF010, 0xF294),
    "tt685f": (0x113F4, 0x11782),
    "tt685o": (0xFF0C, 0x10340),
}
# After the separate half-press/preflash branch in the port ISR.
MAIN = {
    "v860iif": (0xF084, 0x9D50),
    "v860iio": (0xCFE4, 0x99CA),
    "tt685f": (0xEC0E, 0x98F0),
    "tt685o": (0xCB78, 0x9574),
}


def _camera_multi(a, ops, rom, pc, tx):
    # The three banks (all, A/B and A/B/C) converge on the same native
    # BE/BF calculator. Execute it after B1 so the camera duration cap is
    # final before ANY addressed B4. Keep the original BD and B4 loops.
    rate = pc + 0x8C
    send = v._avr_rcall(pc + 6, tx)
    if rom[pc + 4 : pc + 8] != v._avr_ldi(24, 80) + send:
        raise ValueError("G1 C Multi send changed")
    for at in (pc + 0x26, pc + 0x58):
        if rom[at : at + 2] != v._avr_rjmp(at, rate):
            raise ValueError("G1 C Multi count tail changed")
        ops[at] = v._avr_ret()
    at = rate - 2
    if rom[at:rate] != v._avr_rcall(at, tx):
        raise ValueError("G1 C Multi final B4 changed")
    ops[at] = v._avr_rjmp(at, tx)
    a.emit(rom[pc : pc + 6] + v._avr_call(tx) + v._avr_call(rate) + v._avr_jmp(pc + 8))


def digital(a, ops, rom, spec, state):
    d = spec["id"]
    board = BOARDS[d]
    emit = a.emit
    port = 0x649
    hold = state + COOLDOWN
    for i, pc in enumerate(PREP[d]):
        head = rom[pc : pc + 6]
        if board.secondary:
            expected = (
                head.startswith(b"\x80\x91"),
                head.startswith(v._avr_push(16) + v._avr_push(17)),
                head.startswith(v._avr_ldi(20, 1) + v._avr_ldi(22, 0xB1)),
                head.startswith(v._avr_ldi(20, 2) + v._avr_ldi(22, 0xB1)),
            )[i]
        else:
            expected = (
                head.startswith(b"\x80\x91")
                if i
                else head.startswith(b"\xf8\x94\x10\x92")
            )
        if not expected:
            raise ValueError(f"Unexpected {d} digital entry {pc:#x}")
        n = 6 if not board.secondary and i == 0 else 4
        ops[pc] = v._avr_jmp(a.pc) + (v._avr_nop() if n == 6 else b"")
        # INT0 is PC1. C uses INT1 as well. A pending event must survive
        # the stock RF wrapper's CLI/SEI transitions and final FIFO preload.
        emit(v._avr_lds(24, state) + v._avr_sbrc(24, 4) + v._avr_ret())
        emit(v._avr_lds(24, port) + v._avr_push(24))
        emit(v._avr_andi(24, 0xF0 if board.secondary else 0xFC) + v._avr_sts(port, 24))
        emit(v._avr_sts(hold, 1))
        a.rcall(f"prepare_{i}")
        emit(v._avr_pop(24) + v._avr_sts(port, 24) + v._avr_ret())
        a.label(f"prepare_{i}")
        if i == 3:
            _camera_multi(a, ops, rom, pc, PREP[d][0] - 0x7A)
        else:
            emit(head[:n] + v._avr_jmp(pc + n))
    if d in MAIN:
        pc, main = MAIN[d]
        # The Multi path in this ISR synthesizes 0A, then calls the
        # normal settings and preparation loops. Test the old stamp
        # before either call. The latter would otherwise rearm itself.
        refresh = v._avr_call(shoot_avr._REFRESH[d][0])
        if rom[pc - 8 : pc] != refresh + v._avr_call(PREP[d][0]):
            raise ValueError("Unknown G1 Multi edge calls")
        ops[pc - 8] = v._avr_jmp(a.pc)
        emit(v._avr_lds(24, hold) + v._avr_and(24, 24))
        a.breq("multi_setup")
        emit(v._avr_jmp(pc))
        a.label("multi_setup")
        emit(v._avr_ldi(24, 3) + refresh + v._avr_jmp(pc - 4))
        if rom[pc : pc + 4] != v._avr_call(main):
            raise ValueError("Unknown G1 digital M call")
        ops[pc] = v._avr_call(a.pc)
        emit(v._avr_lds(24, hold) + v._avr_and(24, 24))
        a.breq("new_edge")
        # The port ISR can synthesize 0A/1A *before* calling this site.
        # Retire the duplicate so it cannot arm a later camera cycle.
        emit(v._avr_sts(shoot_avr._GROUPS[d][1] - 2, 1) + v._avr_ret())
        a.label("new_edge")
        emit(v._avr_lds(24, board.ready) + v._avr_cpi(24, 1))
        a.brne("release")
        emit(v._avr_ldi(24, 4) + v._avr_sts(hold, 24))
        a.label("release")
        emit(v._avr_jmp(main))
