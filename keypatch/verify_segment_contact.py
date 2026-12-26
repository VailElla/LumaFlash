"""Segment transmitters. Distinguish a physical shoe from PC sync, and
observe the receiver GPIO after the original group change poller.
"""

from __future__ import annotations

import unittest
from itertools import product

from families.trigger_sync import ICER, ISER
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PRIMASK as PRIMASK
from verify_panel_ui import _image
from verify_trigger_contact import receive
from verify_x1t_panel import PROFILES, Controller, F, R

# Status latch, manual poll, D5 radio I/O, timer I/O, ordinary and HSS callers.
THUMB = {
    "x1tf": (0xBE, 0x9F70, 0xA00A, 0xBBA0, (0x6B90, 0xC504, 0xC556), (0xBFAE, 0xC02E)),
    "x1to": (0xB2, 0xA35A, 0xA3F0, 0xB88C, (0x6F80, 0xC3FC, 0xC44E), (0xC324, 0xC32A)),
}


class Segment:
    def __init__(self, d, build, bank, level, linear, contact):
        self.q = q = Controller(d, build)
        self.u = u = q.uc
        ready, poll, tail, d5, waits, self.shot = THUMB[d]
        u.mem_map(0x50000000, 0x10000)
        self.irq = q.word(F + 0x3000 + 23 * 4) - 1
        q.set(q.settings + q.e.grp_cfn_idx, bank)
        q.set(q.field("width"), 3 if not bank else 5)
        u.mem_write(q.field("modes") + 1, bytes([1, 6, 6, 6, 6]))
        q.set(q.power + 1, level * 3 // 5)
        assert q.read(q.store(contact, linear)) == (contact, linear, 0)
        # Simulate a stale digital flag surviving a switch to PC6.
        q.set(R + ready, 1)
        self.commands = []

        def send(u, *_):
            self.commands.append(bytes(u.mem_read(q.buffer, 2)))
            q.skip(u)

        q.hook(F + d5, send)
        if d == "x1tf":

            def fast(u, *_):
                self.commands.append(b"\xd5")

            q.hook(F + 0xBB34, fast)
        for timer in waits:
            q.hook(F + timer, q.skip)
        q.call(poll, end=tail)
        assert not self.commands

    def edge(self, bit=6):
        self.q.set(0x40010414, 1 << bit)
        self.commands.clear()
        self.q.call(self.irq)
        assert not self.u.reg_read(PRIMASK)
        assert not self.q.byte(0x40010414) & (1 << bit)
        return self.commands[:]


def thumb_cases(d, image):
    for build, bank, p, linear in product((7, 15), range(3), (30, 50, 70), range(2)):
        m = Segment(d, build, bank, p, linear, 1)
        q = m.q
        addr = 11 if bank == 2 else 10
        snapshot = [bytes(f) for f in q.frames]
        assert (
            bytes([169, addr, 188, p]) in snapshot
            and bytes([169, addr + 1, 188, 255]) in snapshot
        )
        for where, value in (
            (0x50000810, 64),
            (q.settings + 4, 1),
            (q.field("shoot"), 1),
            (q.field("shoot") + 1, 1),
            (q.field("shot"), 26),
            (q.field("modes") + 1, 0),
            (q.field("modes") + 1, 6),
        ):
            old = q.byte(where)
            q.set(where, value)
            assert not m.edge(), (d, hex(where))
            q.set(where, old)
        q.set(q.field("modes") + 2, 0)
        expected = [b"\xd5\x09"] * (2 if d == "x1tf" and build == 7 else 1)
        cable = m.edge(7)
        assert cable == expected, (d, build, bank, cable)
        q.set(q.field("modes") + 2, 6)
        m.u.mem_write(R, (0xFFFFFFFE).to_bytes(4, "little"))
        commands = m.edge()
        assert commands == expected and not m.edge(), (d, commands)
        m.u.mem_write(R, (8).to_bytes(4, "little"))
        assert m.edge() == expected and not m.edge()
        result = receive(image, snapshot, commands, p, addr)
        yield dict(
            device=d,
            bank=bank,
            level=p,
            build=build,
            linear=linear,
            width=result,
            commands=[c.hex() for c in commands],
        )


def digital(d):
    for build, bank, hs, linear in product((7, 15), range(3), range(2), range(2)):
        unit = Segment(d, build, bank, 30, linear, 0)
        q, u = unit.q, unit.u
        q.set(q.field("modes") + 2, 0)
        addr = 11 if bank == 2 else 10
        u.mem_write(R + PROFILES[d][-2], b"\x2a" * 6)
        q.set(q.field("shoot"), 1)
        writes = []
        u.hook_add(
            UC_HOOK_MEM_WRITE,
            lambda u, a, p, s, v, c: writes.append((p, v)),
            begin=ISER,
            end=ICER,
        )
        for cycle in range(2):
            writes.clear()
            q.set(q.field("shot"), 10 + 16 * hs)
            u.mem_write(ICER, b"\x80\0\0\0")
            pc = unit.shot[hs]
            q.frames.clear()
            q.call(pc, 0, end=pc + 4)
            assert writes == [(ICER, 128), (ISER, 128)], (d, writes)
            assert q.frames[0] == (169, 80, 179, hs) and q.frames[-1] == (
                169,
                80,
                180,
                2,
            )
            assert [k for a, g, k, v in q.frames if g == addr + 1] == (
                [185, 229] if linear else [185]
            ), q.frames
            commands = unit.edge()
            expected = (
                [b"\xd5"]
                if hs and build == 7 and d == "x1tf"
                else [b"\xd5\x19"] * (1 if build == 15 else 2)
            )
            assert commands == expected and not unit.edge(), (d, hs, build, commands)
            yield dict(
                device=d,
                bank=bank,
                build=build,
                high=hs,
                linear=linear,
                cycle=cycle,
                frames=q.frames,
                main=[p.hex() for p in commands],
            )


class Contacts(unittest.TestCase):
    def test_manual(self):
        rx = _image("ad200proii_mask")
        for d in THUMB:
            with self.subTest(device=d):
                self.assertEqual(len(list(thumb_cases(d, rx))), 36)

    def test_digital(self):
        for d in THUMB:
            with self.subTest(device=d):
                self.assertEqual(len(list(digital(d))), 48)


if __name__ == "__main__":
    unittest.main()
