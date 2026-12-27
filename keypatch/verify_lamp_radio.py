"""Separate an addressed modeling switch, continuous power, and no response.

Use complete D5 and A9 dispatchers, including short and long radio forms
that carry similar property values. Prove reception by moving the M slot.
"""
from __future__ import annotations

import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0

import feature_catalog as c
from verify_lamp_properties import LEVELS, modeling, receivers
from verify_low_hss import FLASH, RAM, run
from verify_manual_gate import Output
from verify_manual_receive import AVR, expected
from verify_panel_ui import _image

# Complete receiver, read, strobe, panel A selector where one-based.
QUIET = {
    "ad360iic": (0x0E476, 0x0DC22, 0x0DA2E, 0x000),
    "ad360iin": (0x0C77A, 0x0BFE2, 0x0BDEE, 0x000),
    "tt350c": (0x0A73C, 0x0EE60, 0x0EFAC, 0x000),
    "tt350f": (0x0A180, 0x0DDF0, 0x0DF3C, 0x05D),
    "tt350n": (0x09C0C, 0x0D21C, 0x0D368, 0x04D),
    "tt350o": (0x0A498, 0x0D948, 0x0DA94, 0x04F),
    "tt350p": (0x0A5B4, 0x0D97A, 0x0DC34, 0x14F),
    "tt350s": (0x0A320, 0x0D890, 0x0D9DC, 0x04D),
    "tt685c": (0x104F2, 0x0FBA6, 0x0F9B2, 0x000),
    "tt685f": (0x10B12, 0x1027A, 0x10084, 0x000),
    "tt685n": (0x0E798, 0x0DF02, 0x0DD0E, 0x000),
    "tt685o": (0x0F40C, 0x0EBBE, 0x0E9C8, 0x000),
    "tt685s": (0x0EE76, 0x0E682, 0x0E48C, 0x000),
    "v350c": (0x0A8A4, 0x0EFF4, 0x0F144, 0x000),
    "v350f": (0x0A2C0, 0x0DF8C, 0x0E0DC, 0x159),
    "v350n": (0x09D90, 0x0D3E0, 0x0D530, 0x04F),
    "v350o": (0x0A604, 0x0DB0C, 0x0DC5C, 0x04F),
    "v350s": (0x0A4D8, 0x0DA60, 0x0DBB0, 0x047),
    "v860iic": (0x104CC, 0x0FB80, 0x0F98C, 0x000),
    "v860iif": (0x10FE2, 0x106F0, 0x104FA, 0x000),
    "v860iin": (0x0E77A, 0x0DEE4, 0x0DCF0, 0x000),
    "v860iin_g3": (0x0E5D0, 0x14226, 0x144F8, 0x000),
    "v860iio": (0x0F908, 0x0F060, 0x0EE6A, 0x000),
    "v860iis": (0x0F338, 0x0EAEA, 0x0E8F4, 0x000),
}

# Receiver, read, strobe, button, LED task, delay, current and stored steps.
BUTTON = {
    "ad600": (0x9F92, 0x985C, 0x9668, 0x72E4, 0x8DEC, 0x8B6C, 0x33C3, 0x2F2C),
    "ad600m": (0x955E, 0x9028, 0x8E34, 0x6B00, 0x85B8, 0x8338, 0x3354, 0x2EBC),
}


class Radio:
    def __init__(self, did, image=None):
        self.did = did
        self.path = next(receivers(did, image))
        self.u = u = self.path.cpu
        self.pending = None
        self.commands = []
        if did in BUTTON:
            self.entry, fifo, command, self.button, self.task, delay, self.live, self.saved = BUTTON[did]
            self.gates = []
            # Both the flash gate and LED inhibit are on this port.
            u.stubs[delay] = lambda cpu: self.gates.append((cpu._get16(24), cpu.sram[0x644] & 12))
        else:
            self.entry, fifo, command, selector = QUIET[did]
            if selector:
                u.mem_write(RAM + selector, b"\x01")
        if did in AVR:
            u.stubs[fifo] = lambda cpu: self.receive(cpu._get16(24), cpu.regs[22])
            u.stubs[command] = lambda cpu: self.commands.append(cpu.regs[24])
        else:
            def intercept(cpu, pc, *_):
                arg = cpu.reg_read(R0)
                if pc == FLASH + fifo:
                    self.receive(arg, cpu.reg_read(R0 + 1))
                else:
                    self.commands.append(arg)
                cpu.reg_write(PC, cpu.reg_read(LR))

            for site in (FLASH + fifo, FLASH + command):
                u.hook_add(UC_HOOK_CODE, intercept, begin=site, end=site)

    def receive(self, buffer, n):
        if n != 4 or self.pending is None:
            raise AssertionError((self.did, self.pending, n))
        if self.did in AVR:
            self.u.sram[buffer:buffer + n] = self.pending
        else:
            self.u.mem_write(buffer, self.pending)
        self.buffer = buffer
        self.pending = None

    def call(self, pc):
        if self.did in AVR:
            sp = self.u.sp
            if not self.u.run(pc, max_insns=30_000) or self.u.sp != sp:
                raise AssertionError((self.did, hex(pc), self.u.stop_reason))
        else:
            run(self.u, FLASH + pc)

    def send(self, *packet):
        self.pending = bytes(packet).ljust(4, b"\0")
        self.commands.clear()
        self.call(self.entry)
        if self.pending is not None or self.commands != [58, 52]:
            raise AssertionError((self.did, self.pending, self.commands))

    def memory(self):
        if self.did in AVR:
            data, pos = bytes(self.u.sram[:self.u.sp - 48]), self.buffer
        else:
            data, pos = bytes(self.u.mem_read(RAM, 0x3F00)), self.buffer - RAM
        if not 0 <= pos <= len(data) - 4:
            raise AssertionError((self.did, pos))
        return data[:pos] + data[pos + 4:]


class Switch(unittest.TestCase):
    def test_unresponsive_controls(self):
        self.assertEqual(set(QUIET), modeling.QUIET)
        self.assertEqual(set(QUIET) | set(BUTTON), c.LAMPS - set(LEVELS))
        for did in QUIET:
            with self.subTest(device=did):
                q = Radio(did)
                for group in q.path.addresses():
                    q.send(0xA9, group, 0xB1, 1)
                    for value in (30, 60):
                        q.send(0xA9, group, 0xBC, value)
                        self.assertEqual(q.path.read(q.path.power), expected(did, value))
                    before = q.memory()
                    for address in (group, (group + 1) & 15, 80):
                        for key, value in ((0xD3, 1), (0xD1, 99), (0xD6, 1), (0xD8, 50),
                                           (0xD8, 0), (0xD3, 0), (0xD6, 0), (0xD1, 10)):
                            q.send(0xA9, address, key, value)
                            self.assertTrue(q.memory() == before, (did, group, address, key, value))
                    for value in (0x89, 0x88, 0x89):
                        q.send(0xD5, value)
                        self.assertTrue(q.memory() == before, (did, group, value))
                    q.send(0xA9, group, 0xBC, 30)
                    self.assertEqual(q.path.read(q.path.power), expected(did, 30))

    def test_button_memory_and_blank(self):
        self.assertEqual(set(BUTTON), modeling.LOCAL_STEP)
        for did in BUTTON:
            for blank in (True, False):
                with self.subTest(device=did, blank=blank):
                    q = Radio(did)
                    r = q.u.sram
                    q.send(0xA9, 10, 0xD3, 1)
                    self.assertEqual(r[q.live], 0)
                    for level, duty in ((1, 128), (2, 240), (3, 240), (0, 240)):
                        q.call(q.button)
                        q.call(q.task)
                        self.assertEqual((r[q.live], r[q.saved]), (level, level or 3))
                        self.assertEqual((r[0x820], r[0x826], r[0x644] & 4), (duty, duty, 0 if level else 4))
                    for frame, step in (
                        ((0xA9, 11, 0xD3, 1), 0), ((0xA9, 10, 0xD3, 1), 3),
                        ((0xA9, 10, 0xD1, 10), 3), ((0xA9, 11, 0xD3, 0), 3),
                        ((0xD5, 0x88), 0), ((0xD5, 0x89), 3),
                        ((0xA9, 80, 0xD3, 0), 0), ((0xA9, 80, 0xD3, 2), 3),
                    ):
                        q.send(*frame)
                        q.call(q.task)
                        self.assertEqual((r[q.live], r[q.saved], r[0x644] & 4), (step, 3, 0 if step else 4))
                    r[q.saved - 0x28] = 1  # ready
                    r[q.saved + 0x18] = int(not blank)
                    counter = q.saved + 0x29
                    q.send(0xD5, 9)
                    inhibit = 4 if blank else 0
                    self.assertEqual(q.gates, [(50, 8 | inhibit), (3000, inhibit)])
                    self.assertEqual(int.from_bytes(r[counter:counter + 2], "little"), 2500 if blank else 0)
                    if blank:
                        for _ in range(2499):
                            q.call(q.task)
                            self.assertTrue(r[0x644] & 4)
                        q.call(q.task)
                    self.assertEqual((r[q.live], r[0x644] & 4), (3, 0))

    def test_it30_flash_gate_does_not_follow_dim(self):
        for did in sorted(c.IT30):
            for high in (False, True):
                with self.subTest(device=did, high=high):
                    q = Output(did, _image(did))
                    dim, switch = LEVELS[did]
                    for on, value in ((0, 1), (1, 55), (1, 100), (0, 100)):
                        q.path.send(10, 0xD3, on)
                        q.path.send(10, 0xD1, value)
                        q.path.send(11, 0xD3, 1 - on)
                        state = (on, (value - 1) // 10)
                        stored = q.prepare(60, high, 3)
                        self.assertEqual(stored, 60)
                        events = q.fire()
                        q.check_gate(self, events, high, q.on_camera(60, high)[0])
                        self.assertEqual((q.path.read(RAM + switch), q.path.read(RAM + dim)), state)


if __name__ == "__main__":
    unittest.main()
