"""Segment transmitters. Distinguish a physical shoe from PC sync, and
observe the receiver GPIO after the original group change poller.
"""

from __future__ import annotations

import struct
import unittest
from itertools import product

from families.trigger_sync import ICER, ISER
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PRIMASK as PRIMASK
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from unicorn.arm_const import UC_ARM_REG_SP as SP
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
        self.capture_short = False

        def send(u, *_):
            command = bytes(u.mem_read(q.buffer, 2))
            self.commands.append(command)
            if self.capture_short:
                q.frames.append(tuple(command))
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

    def settings(self, *, include_short=False):
        # O interleaves a D5 40 wake-up with the ALL properties. Preserve
        # its actual position when replaying a complete radio trace.
        self.q.frames.clear()
        self.capture_short = include_short
        self.q.call(F + (0xB2B0 if self.q.d == "x1tf" else 0xB058))
        self.capture_short = False
        return self.q.frames.copy()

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
            (q.field("shot"), 8),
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


def digital(d, *, ttl_row=2, include_settings=False):
    for build, bank, hs, linear in product((7, 15), range(3), range(2), range(2)):
        unit = Segment(d, build, bank, 30, linear, 0)
        q, u = unit.q, unit.u
        q.set(q.field("modes") + ttl_row, 0)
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
            q.set(q.field("shot"), 10 + 16 * hs)
            settings = unit.settings(include_short=True) if include_settings else []
            writes.clear()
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
            assert [k for a, g, k, v in q.frames if g == addr + ttl_row - 1] == (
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
                settings=settings,
                frames=q.frames,
                main=[p.hex() for p in commands],
            )


class Contacts(unittest.TestCase):
    def test_application_switch_and_snapshot(self):
        for d, build in product(THUMB, (7, 15)):
            with self.subTest(device=d, build=build):
                # Load the firmware's settings ceilings, then exercise
                # the actual native dial rather than forcing an APP flag.
                q = Controller(d, build)
                u = q.uc
                rec = F + (0xCEA4 if d == "x1to" else 0xD35C)
                src, ram, size, entry = struct.unpack("<4I", u.mem_read(rec, 16))
                for i, value in enumerate((src, ram, size)):
                    u.reg_write(R0 + i, value)
                u.reg_write(SP, q.stack)
                u.reg_write(LR, R + 0x7001)
                u.emu_start(entry | 1, R + 0x7000, count=10000)
                shoot = q.field("shoot") - q.settings
                for row in (shoot, shoot + 1):
                    q.set(q.settings + row, 0)
                    before = q.render(row)
                    q.set(q.e.cfn_edit_flag_va, 1)
                    u.reg_write(R0 + 5, q.e.cfn_cur_item_va - 22)
                    u.reg_write(R0 + 1, q.settings)
                    u.emu_start((q.e.ku_max_va - 18) | 1, q.e.ku_max_va + 8, count=300)
                    self.assertEqual(q.byte(q.settings + row), 1)
                    self.assertNotEqual(q.render(row), before)
                self.assertEqual(q.uc.mem_read(q.field("shoot"), 2), b"\1\1")
                for enable, app in product((0, 1), repeat=2):
                    m = Segment(d, build, 1, 30, 0, 0)
                    q = m.q
                    q.set(q.field("modes") + 2, 0)
                    q.uc.mem_write(R + PROFILES[d][-2], b"\x2a" * 6)
                    q.uc.mem_write(q.field("shoot"), bytes([enable, app]))
                    m.settings()
                    if d == "x1to":
                        self.assertEqual(
                            m.commands, [b"\xd5\x40"] if enable and not app else []
                        )
                    groups = [row for row in q.frames if row[1] != 80]
                    self.assertEqual(bool(groups), bool(enable and not app))
                    if groups:
                        self.assertIn((169, 10, 188, 30), groups)
                        self.assertIn((169, 12, 188, 255), groups)
                    q.set(q.field("shot"), 10)
                    q.uc.mem_write(ICER, b"\x80\0\0\0")
                    q.frames.clear()
                    q.call(m.shot[0], 0, end=m.shot[0] + 4)
                    self.assertEqual(any(k == 185 for _, _, k, _ in q.frames), not app)
                    self.assertIn(b"\xd5\x19", m.edge())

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
