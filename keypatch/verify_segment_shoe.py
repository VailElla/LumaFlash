"""Execute the 350 PC0 input, physical head and radio handoff independently."""

from __future__ import annotations

import struct
import unittest
from itertools import product

from families import shoot_compact
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PRIMASK as PRIMASK
from verify_compact_groups import RADIO
from verify_panel_ui import R0, SP, F, R, _image
from verify_segment_panel import MODELS, Bench, native, panel
from verify_trigger_contact import receive

# EXTI0_1 vector, digital link, voltage, foreground M timing (where applicable),
# D5 transport. TT350P uses a different GPIO aperture.
INPUT = {
    "tt350c": (0x5D04, 0xFD, 0x8E, 0x6418, 0xE700),
    "tt350n": (0x5304, 0x9D, 0x8A, 0x597C, 0xC43C),
    "tt350s": (0x59E4, 0xAC, 0x92, 0, 0xC5DC),
    "tt350o": (0x599C, 0xA6, 0x94, 0, 0xC2E0),
    "tt350f": (0x5744, 0x5E, 0xA2, 0, 0xC598),
    "tt350p": (0x56B8, 0x19E, 0x18E, 0, 0xC7C8),
    "v350c": (0x5D80, 0x18, 0xAA, 0x648C, 0xE864),
    "v350n": (0x5370, 0x9F, 0x8C, 0x59E0, 0xC5B8),
    "v350s": (0x5A88, 0xA6, 0x8C, 0, 0xC758),
    "v350o": (0x59E8, 0xA6, 0x94, 0, 0xC448),
    "v350f": (0x5794, 0x15A, 0x19C, 0, 0xC6D8),
}


class Segment:
    def __init__(self, d, build=63, contact=True):
        self.d = d
        self.q = q = Bench(d, build)
        self.u = u = q.uc
        self.gpio = 0x48000000 if q.p else 0x50000000
        u.mem_map(self.gpio, 0x10000)
        self.irq, digital, voltage, self.calc, d5 = INPUT[d]
        assert q.word(panel.BASE + 21 * 4) == F + self.irq + 1
        self.full = shoot_compact._PREP[d][0]
        self.shoot = q.m.SPEC.settings_base + q.first - 1
        self.row = q.first + len(panel.rows(build, q.p)) // 8 - 1

        def ptr(off):
            a = F + self.full + off
            return q.word((a & ~3) + 4 + 4 * q.byte(a))

        self.role, self.mode, self.groups, self.power, self.enable = map(
            ptr, (2, 10, 16, 90, 106) if q.c else (2, 10, 22, 206, 16)
        )
        self.tick, self.ready, self.block = [R + i for i in panel.SHOE[d][-3:]]
        self.digital = R + digital
        self.frames = []
        self.pulses = []
        self.commands = []
        driver, buf = RADIO[d]
        # Some builds move the pulse timer to reuse its original body.
        # Decode the BL just after loading the selected pulse width.
        pc = (
            F
            + panel.SHOE[d][3]
            + (0xE8 if d[-1] in "cn" else 0xF0)
            + 2 * int(d[0] == "v")
        )
        timer = panel.thumb._xpro_decode_bl(bytes(u.mem_read(pc, 4)), pc)
        assert bytes(u.mem_read(pc, 4)) == panel.thumb.t_bl(pc, timer)
        delays = {timer, native._MODEL_SPECS[d]["canon_dly"]}

        def capture(cpu, pc, *_):
            if pc in delays:
                if self.pulses and self.pulses[-1] is None:
                    self.pulses[-1] = cpu.reg_read(R0)
            elif pc == F + driver:
                self.frames.append(bytes(u.mem_read(R + buf, 4)))
            else:
                self.commands.append(bytes(u.mem_read(R + buf, 2)))
            q.skip(cpu)

        for fn in (*delays, driver, d5):
            q.hook(fn, capture)

        def gate(cpu, access, addr, size, value, data):
            if value == 16:
                self.pulses.append(None if addr == self.gpio + 0x418 else 0)

        u.hook_add(
            UC_HOOK_MEM_WRITE, gate, begin=self.gpio + 0x418, end=self.gpio + 0x428
        )
        self.ack = []
        u.hook_add(
            UC_HOOK_MEM_WRITE,
            lambda u, a, p, s, v, c: self.ack.append(v),
            begin=0x40010414,
            end=0x40010414,
        )
        if contact:
            self.select(True)
        u.mem_write(R + voltage, (500).to_bytes(2, "little"))
        q.set(self.gpio + 0x410, 8)
        q.set(self.digital, 1)
        q.set(self.ready, 1)
        q.set(self.mode, 1)
        q.set(self.block, 0)

    def select(self, on):
        q = self.q
        q.edit(self.row, "inc" if on else "dec")
        flags = q.byte(panel.RAM)
        assert bool(flags & 16) == on
        assert q.read(q.store(0, flags)) == (0, flags, 0)
        assert not self.pulses and not self.commands

    def prepare(self, where, level):
        q, u = self.q, self.u
        remote = where != "local"
        local = where != "remote"
        q.set(self.role, 3 if remote else 0)
        if q.c:
            q.set(R + (0x2E if self.d == "tt350c" else 0x4C), int(local))
            u.mem_write(self.groups, bytes([1, 2, 2] if local else [2, 1, 2]))
        else:
            u.mem_write(self.groups, bytes([1] * 4))
            u.mem_write(self.enable, bytes([int(local), 1, 0, 0]))
        u.mem_write(self.power, bytes([level * (8 if q.c else 6) // 10] * 4))
        if self.calc:
            q.call(self.calc)
        self.frames.clear()
        if remote:
            q.call(self.full)
        assert not self.commands and not self.pulses
        return self.frames[:]

    def edge(self, ms=0, *, pending=False):
        q, u = self.q, self.u
        u.mem_write(self.tick, struct.pack("<I", ms))
        self.pulses.clear()
        self.commands.clear()
        self.ack.clear()
        if pending:
            assert q.byte(0x40010414) & 1
        else:
            q.set(0x40010414, 1)
        q.call(self.irq)
        assert u.reg_read(SP) == q.stack and not u.reg_read(PRIMASK)
        assert any(v & 1 for v in self.ack), self.ack
        q.set(0x40010414, 0)  # EXTI PR is write-one-to-clear.
        return self.pulses[:], self.commands[:]


def cases(d, rx):
    for build, where, level in product(
        (0, 63), ("local", "both", "remote"), (30, 50, 70)
    ):
        a = Segment(d, build)
        q = a.q
        params = a.prepare(where, level)
        blocks = [
            (a.gpio + 0x810, 1),
            (a.block, 1),
            (a.block + 2, 1),
            (native._MODEL_SPECS[d]["rx"]["ttl_ram"] - 1, 8),
            (a.ready, 0),
            (a.mode, 0),
            (a.mode, 2),
            (a.mode, 17),
            (a.role, 4),
            (a.shoot, 1),
        ]
        if where != "local":
            blocks.append((a.groups + int(not q.c), 0))
        for addr, val in blocks:
            prev = q.byte(addr)
            q.set(addr, val)
            assert a.edge() == ([], []), (d, where, hex(addr), val)
            q.set(addr, prev)
        local = [] if where == "remote" else [{30: 159, 50: 80, 70: 48}[level], 0]
        release = [b"\xd5\x09"] if where != "local" else []
        got = a.edge(0xFFFFFFFE)
        assert got == (local, release), (d, build, where, level, got)
        assert a.edge(0) == ([], [])
        assert a.edge(5) == got
        remote = None
        if release:
            addr = 11 if where == "remote" and q.c else 10
            remote = receive(rx, params, release, level, addr)
        if where == "both":
            # Suppressing the head must leave an active zone on the air.
            q.set(R + (0x2E if d == "tt350c" else 0x4C) if q.c else a.enable, 0)
            assert a.edge(12) == ([], release)
        if where == "local":
            q.set(a.power, 255)
            assert a.edge(12) == ([], [])
        a.pulses.clear()
        a.commands.clear()
        a.select(False)
        yield dict(
            device=d,
            build=build,
            case=where,
            power=level,
            head=local,
            remote=remote,
            params=[p.hex() for p in params],
            main=[p.hex() for p in release],
        )


class TestSegment(unittest.TestCase):
    def test_off_and_saturated_meter(self):
        for d, entry in (("tt350n", 0xB15C), ("v350n", 0xB2EC)):
            a = Segment(d, contact=False)
            q = a.q
            q.set(panel.RAM, 1)
            raw = native._MODEL_SPECS[d]["rx"]["ttl_ram"]
            q.set(raw - 1, 10)
            a.u.mem_write(raw + 1, b"\xff" * 3)
            for enabled in range(8):
                a.u.mem_write(a.enable + 1, bytes((enabled >> i) & 1 for i in range(3)))
                a.frames.clear()
                q.call(entry)
                for g in range(3):
                    packets = [p[2:] for p in a.frames if p[1] == g + 10]
                    self.assertEqual(
                        packets,
                        [b"\xb9\xff"] + ([b"\xe5\xf3"] if enabled & (1 << g) else []),
                    )

    def test_center(self):
        rx = _image("ad200proii_mask")
        for d in MODELS:
            with self.subTest(device=d):
                records = list(cases(d, rx))
                self.assertEqual(len(records), 18)
                widths = [r["remote"] for r in records if r["remote"] is not None]
                self.assertTrue(
                    widths[0] > widths[1] > widths[2] > 0 and widths[:3] * 4 == widths
                )


if __name__ == "__main__":
    unittest.main()
