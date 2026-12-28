"""Replay the physical switch, persistent record, PB2, PB14 and PE7 inputs and live power poll."""

from __future__ import annotations

import unittest
from itertools import product

from families import x2t_panel as panel
from families.trigger_contact import X2T
from families.x2t_panel_code import ENTRIES
from verify_key_sync import Shot, image
from verify_panel_ui import _image
from verify_shoot_trigger import F, _reg, _run
from verify_trigger_contact import receive
from verify_x2t_panel import Board
from verify_xpro2_panel import XPRO2, shoe_trace

# Native change loop in each pinned image. M4 also uses R8/R10/R11 for
# the shadow, mode and manual power arrays.
POLL = {
    "x2tc": (0xF8F8, 0xF96E, 0xB44),
    "x2tc_v1": (0xC938, 0xC9AE, 0xD64),
    "x2tf": (0xC354, 0xC3CA, 0xEC0),
    "x2tn": (0xC230, 0xC2A6, 0xF90),
    "x2to": (0xBCEC, 0xBD62, 0xDC0),
    "x2tp": (0xBF64, 0xBFDA, 0xDB4),
    "x2ts_v1": (0xC424, 0xC4A2, 0xDB0),
    "x2tc_z01": (0xB50C, 0xB584, 0x558),
    "x2tn_z01": (0xADA4, 0xAE1A, 0x786),
    "x2ts": (0xAE0C, 0xAE8E, 0x584),
}


def x2trace(d, p):
    board = Board(d)
    board.write(board.cfg + 7, 0)
    board.write(board.mode + 10, [1] + [2] * 5)
    board.write(board.power + 10, p)
    board.run(board.menu)

    def choose(value):
        board.write(board.cur, board.key + 6)
        board.run(ENTRIES["panel_menu"])
        board.run(board.set)
        board.run(board.cw)
        assert board.get(board.ext + 1) == 8 - value
        board.run(board.set)
        assert board.get(board.ext + 1) == value
        record = board.record()
        assert record[170] == value
        board.reboot(record)
        assert board.get(board.ext + 1) == value and board.get(board.cfg + 7) == 0
        x = Shot(d, image(d), 0, shoot=0)
        u = x.u
        u.mem_write(board.ext, board.data(board.ext, 16))
        u.mem_write(board.mode, board.data(board.mode, 84))
        return x

    unit = choose(8)
    spec = board.s
    u = unit.u
    first, end, cache = POLL[d]
    for i, v in (
        (5, 16),
        (6, 16),
        (7, 10),
        (8, spec.x2t_ram_base + cache),
        (10, board.mode),
        (11, board.power),
    ):
        _reg(u, i, v)
    assert _run(u, F + first, F + end) == F + end
    sent = [tuple(b[1:]) for b, *_ in unit.rx]
    assert (10, 188, p) in sent and (11, 188, 255) in sent, (d, p, sent)

    def edge():
        unit.rx.clear()
        unit.interrupt()
        return [b[1] for b, *_ in unit.rx if b != b"\xd5\x21"]

    pin = int.from_bytes(u.mem_read(panel.PROFILE + 120, 4), "little")
    # The mode offset and the F/O repeat flag are separate profile bytes.
    offset, repeat = u.mem_read(panel.PROFILE + 124, 2)
    multi = spec.x2t_state_base + offset
    assert multi == (spec.x2t_state_base + 33 if d == "x2tn" else spec.x2t_page2_addr + 1)
    assert repeat == int(d in ("x2tf", "x2to"))
    for ptr, bad in (
        (pin, 4),
        (unit.cfg + 9, 1),
        (unit.cfg + 9, 2),
        (unit.shot, 8),
        (unit.shot, 26),
        (board.mode + 10, 0),
        (board.mode + 10, 2),
        (multi, 2),
    ):
        orig = bytes(u.mem_read(ptr, 1))
        u.mem_write(ptr, bytes([bad]))
        assert not edge(), (d, hex(ptr), bad)
        u.mem_write(ptr, orig)
    release = edge()
    assert release == [9] * (1 if d in ("x2tp", "x2tc_z01") else 2) and not edge(), (
        d,
        release,
    )
    counter = spec.x2t_ram_base + X2T[d][3]
    assert u.mem_read(counter, 1) == b"\x0a"
    u.mem_write(counter, bytes(1))
    assert edge() == release and not edge()
    restored = choose(0)
    restored.u.mem_write(board.mode + 11, bytes(1))
    assert "d519" in restored.prepare(0, phase="last")
    return sent, release


# Entry of the B1 mode loop and end of the BC power loop.
PRO_POLL = {
    "xproc": (0xB3A4, 0xB43C),
    "xpron": (0xAE7E, 0xAF16),
    "xpros": (0xAE12, 0xAEAA),
    "xprof": (0xAC70, 0xAD08),
    "xproo": (0xAFD2, 0xB06A),
    "xprop": (0xB094, 0xB12C),
}


def protrace(d, p):
    from families.xpro_panel import RAM, SHOE
    from verify_xpro_panel import Bench

    board = Bench(d)
    link = 16 if p == 50 else 0
    board.set(RAM, link)

    def select(value):
        index = board.first + 3
        board.key(index, 1, 1)
        assert board.byte(RAM) == value
        saved = board.record(1, board.byte(RAM))
        assert board.restore(saved) == (value, 1)
        assert not board.frames
        unit = Shot(d, image(d), 0, (1, 2), 0)
        unit.u.mem_write(RAM, bytes([board.byte(RAM)]))
        return unit

    unit = select(8 | link)
    u = unit.u
    gpio = 0x48000411 if d == "xprop" else 0x50000411
    # C additionally samples PB13 (high) before accepting PB14 low.
    u.mem_write(gpio, b"\x20")
    u.mem_write(unit.cfg - 48 + 10, bytes([p]))
    first, end = PRO_POLL[d]
    # Busy wait between the native property sends.
    unit.stub(
        {
            "xproc": 0xE544,
            "xpron": 0xCEF8,
            "xpros": 0xCFCC,
            "xprof": 0xD518,
            "xproo": 0xD02C,
            "xprop": 0xD34C,
        }[d],
        unit.ret,
    )
    current = 5 if d in ("xproc", "xpron") else 6
    for i, v in [(current, 10), (11 - current, 14), (4, 10), (7, unit.cfg - 64)]:
        _reg(u, i, v)
    assert _run(u, F + first, F + end) == F + end
    sent = [tuple(frame[1:]) for frame, *_ in unit.rx]
    assert (10, 188, p) in sent and (11, 188, 255) in sent, (d, sent)
    assert not any(b[2] == 179 for b, *_ in unit.rx)
    _, _, _, shot, multi, countdown = SHOE[d]

    def edge():
        unit.rx.clear()
        unit.interrupt()
        return [b[1] for b, *_ in unit.rx]

    for ptr, bad in (
        (gpio, 96),
        (unit.cfg + 7, 1),
        (unit.cfg + 7, 2),
        (unit.cfg - 54, 0),
        (unit.cfg - 54, 2),
        (0x20000000 + multi, 2),
        (0x20000000 + shot, 8),
        (0x20000000 + shot, 26),
    ):
        original = bytes(u.mem_read(ptr, 1))
        u.mem_write(ptr, bytes([bad]))
        assert not edge(), (d, hex(ptr))
        u.mem_write(ptr, original)
    release = edge()
    assert release == [9] and not edge(), (d, release)
    assert u.mem_read(0x20000000 + countdown, 1) == b"\x0a"
    u.mem_write(0x20000000 + countdown, b"\0")
    assert edge() == release and not edge()
    restored = select(link)
    assert "d519" in restored.prepare(0, phase="last")
    return sent, release


def cases(d, p, rx):
    # A high-speed camera may still hold the independent PA5/PC4 input.
    # Exercise the real configuration even when no PB2/PE7 interrupt runs.
    if d.startswith("x2tc") or d == "xpro2c":
        x = Shot(d, image(d), 0, shoot=0)
        if d.startswith("x2tc"):
            from devices import load

            x.u.mem_write(panel.state(load(d).SPEC) + 1, b"\x08")
        else:
            x.u.mem_write(x.cfg + 7, b"\x01")
        x.prepare(1)
        assert not any(b[2] == 179 for b, *_ in x.rx)
        x.interrupt()
        assert not any(b[:1] == b"\xd5" for b, *_ in x.rx)
    sent, cmd = (x2trace if d in X2T else protrace if d in PRO_POLL else shoe_trace)(
        d, p
    )
    frames = [bytes((169, *t)) for t in sent]
    packets = [bytes((213, v)) for v in cmd]
    width = receive(rx, frames, packets, p)
    return dict(device=d, power=p, frames=sent, release=cmd, width=width)


class KeyContact(unittest.TestCase):
    def test_shoe(self):
        rx = _image("ad200proii_mask")
        for d, p in product((*X2T, *XPRO2, *PRO_POLL), (30, 50, 70)):
            with self.subTest(device=d, power=p):
                cases(d, p, rx)


if __name__ == "__main__":
    unittest.main()
