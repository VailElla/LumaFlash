"""Retained light settings with no demonstrated local LED release output.

Exercise the FIFO dispatcher, settings serializer and deserializer. Supplying
the internal iT30 field 15 tests a latent encoder branch only. It does not
establish that a panel entry exists. No host serial or GPIO is accessed.
"""
from __future__ import annotations

import unittest

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0

import feature_catalog as c
from verify_lamp_properties import LEVELS, modeling, receivers
from verify_low_hss import FLASH as F, RAM as R, STOP, read

# Pack, unpack, record in RAM, RX dispatcher, CS enable, SPI write and SPI read.
SLOTS = {
    "it30proc": (0x0E074, 0x31780, 0xBB0, 0x18A1C, 0x2F7A0, 0x2F714, 0x2F688),
    "it30prof": (0x0DF14, 0x31540, 0xB64, 0x18D08, 0x2F558, 0x2F4CC, 0x2F440),
    "it30prol": (0x0DDEC, 0x310E4, 0xBB4, 0x18878, 0x2F104, 0x2F078, 0x2EFEC),
    "it30pron": (0x0DBB0, 0x30D08, 0xB70, 0x18464, 0x2ED28, 0x2EC9C, 0x2EC10),
    "it30proo": (0x0DF4C, 0x312E0, 0xBAC, 0x18A18, 0x2F2F8, 0x2F26C, 0x2F1E0),
    "it30pros": (0x0DFA8, 0x316E8, 0xBB4, 0x1884C, 0x2F708, 0x2F67C, 0x2F5F0),
    "luxmaster": (0x09A58, 0x20BA8, 0xC24, 0x0D610, 0x1F31C, 0x1F2B4, 0x1F250),
}

# Receive mode, CS deassertion, encoder task, active field, page and panel group.
ENCODER = {
    "it30proc": (0x3D8, 0x2EA92, 0x0DEE4, 0x59F, 0x65B, 0xF2A),
    "it30prof": (0x38C, 0x2E84A, 0x0DD94, 0x553, 0x60F, 0xEDE),
    "it30prol": (0x3D8, 0x2E3F6, 0x0DC5C, 0x5A5, 0x65F, 0xF2E),
    "it30pron": (0x394, 0x2E01A, 0x0DA20, 0x55B, 0x61B, 0xEEA),
    "it30proo": (0x3D8, 0x2E5EA, 0x0DD9C, 0x599, 0x657, 0xF26),
    "it30pros": (0x3D8, 0x2E9FA, 0x0DE18, 0x5A1, 0x65F, 0xF2E),
}


class Trace:
    def __init__(self, device):
        self.path = next(receivers(device))
        self.cpu = u = self.path.cpu
        self.did = device
        self.pack, self.unpack, record, self.rx, select, tx, rx = SLOTS[device]
        self.record = R + record
        self.dim, self.switch = LEVELS[device]
        self.packet, self.commands, self.writes, self.delays = [], [], [], []
        u.mem_map(0x40000000, 0x40000)

        def bus(cpu, pc, *_):
            if pc == F + rx:
                cpu.reg_write(R0, self.packet.pop(0))
            elif pc == F + tx:
                self.commands.append(cpu.reg_read(R0))
            elif pc == F + 0x17D22:
                self.delays.append((cpu.reg_read(R0), read(cpu, 0x40020414, 2)))
            cpu.reg_write(PC, cpu.reg_read(LR))

        def observe(_u, _op, address, _size, value, _data):
            self.writes.append((address, value))

        if device in ENCODER:
            mode, cs, self.task, self.field, self.page, self.panel_group = ENCODER[device]
            self.group = mode + 2
            self.set(mode, 4)
            self.set(0x78, 4)
        else:
            cs = 0x17D22  # Lux busy wait, observe gate level at entry.
        for pc in (select, tx, rx, cs):
            u.hook_add(UC_HOOK_CODE, bus, begin=F + pc, end=F + pc)
        u.hook_add(UC_HOOK_MEM_WRITE, observe, begin=0x40000000, end=0x4003FFFF)

    def set(self, offset, value, size=1):
        self.cpu.mem_write(R + offset, value.to_bytes(size, "little"))

    def call(self, pc, arg=0):
        u = self.cpu
        u.reg_write(SP, STOP - 256)
        u.reg_write(LR, STOP | 1)
        u.reg_write(R0, arg)
        u.emu_start(F + pc + 1, STOP, count=600000)
        if u.reg_read(PC) != STOP or u.reg_read(SP) != STOP - 256:
            raise AssertionError((self.did, hex(pc), hex(u.reg_read(PC))))

    def send(self, *frame):
        self.packet[:] = bytes(frame).ljust(4, b"\0")
        self.commands.clear()
        self.writes.clear()
        self.delays.clear()
        self.call(self.rx)
        if self.packet or self.commands != [255, 58, 52]:
            raise AssertionError((self.did, frame, self.packet, self.commands))

    def state(self):
        return read(self.cpu, R + self.switch), read(self.cpu, R + self.dim)

    def restore(self):
        self.call(self.pack, self.record)
        self.set(self.switch, 0x55)
        self.set(self.dim, 0xAA)
        self.call(self.unpack)
        return self.state()


class Stored(unittest.TestCase):
    def test_short_long_and_settings(self):
        self.assertEqual(set(SLOTS), modeling.STATE_ONLY)
        self.assertEqual(set(ENCODER), c.IT30)
        for d in SLOTS:
            q = Trace(d)
            # Lux deasserts the radio CS directly. iT30 calls a GPIO helper.
            radio = [] if d in ENCODER else [(0x40020818, 0x8000)] * 3
            for group in (range(16) if d in ENCODER else q.path.addresses()):
                with self.subTest(device=d, group=group):
                    if d in ENCODER:
                        q.set(q.panel_group, group)
                        q.call(q.task)
                        self.assertEqual(read(q.cpu, R + q.group), group)
                    for level in (1, 45, 100):
                        q.send(0xA9, group, 0xD1, level)
                        self.assertEqual(q.writes, radio)
                        for switch in (1, 0):
                            for frame in ((0xA9, group, 0xD3, switch),
                                          (0xA9, (group + 1) & 15, 0xD3, 1 - switch),
                                          (0xA9, 80, 0xD6, 2),
                                          (0xD5, 0x89 - switch), (0xD5, 0x88 + switch)):
                                q.send(*frame)
                                expected = 1 - switch if frame == (0xD5, 0x89 - switch) else switch
                                self.assertEqual(q.state(), (expected, (level - 1) // 10), frame)
                                self.assertEqual(q.writes, radio)
                            self.assertEqual(q.restore(), (switch, (level - 1) // 10))
                            if d in ENCODER:
                                self.assertEqual(read(q.cpu, R + q.group), group)
                            self.assertEqual(q.writes, radio)

    def test_internal_field(self):
        for d in ENCODER:
            with self.subTest(device=d):
                q = Trace(d)
                # No supported menu navigation is assumed here.
                q.set(q.field, 15)
                q.set(q.page, 1)
                for offset, values in ((0x57, [*range(1, 11), 10]), (0x58, [*range(9, -1, -1), 0])):
                    for value in values:
                        q.set(offset, 1)
                        q.call(q.task)
                        self.assertEqual(q.state(), (int(value > 0), max(0, value - 1)))
                        self.assertEqual(read(q.cpu, R + offset), 0)
                        self.assertEqual(q.writes, [])
                for page, busy in ((3, 0), (5, 0), (1, 2)):
                    q.set(q.page, page)
                    q.set(0x7A, busy)
                    q.set(0x57, 1)
                    q.call(q.task)
                    self.assertEqual(q.state(), (0, 0))

    def test_lux_release(self):
        for high in (0, 1):
            for code, duration, duty in ((0, 3500, 380), (60, 66, 101), (100, 20, 53),
                                         (254, 5600, 380), (255, None, None)):
                for ready in (False, True):
                    reference = None
                    for switch, level in ((0, 1), (1, 45), (1, 100), (0, 100)):
                        with self.subTest(high=high, code=code, ready=ready, switch=switch, level=level):
                            q = Trace("luxmaster")
                            q.set(0x1C8, 1980, 2)
                            q.set(0x14C, 2000, 2)
                            q.set(0xC80, 2000, 4)
                            for key, value in ((0xB1, 1), (0xBC, code), (0xD3, switch), (0xD1, level)):
                                q.send(0xA9, 10, key, value)
                            q.send(0xA9, 80, 0xB3, high)
                            q.send(0xA9, 80, 0xB4, 2)
                            q.call(0xAF48)  # foreground energy calculation with a nominal ADC sample
                            q.set(0x1CA, int(ready))
                            q.send(0xD5, 25 if high else 9)
                            self.assertEqual(q.state(), (switch, (level - 1) // 10))
                            if reference is None:
                                reference = q.writes, q.delays
                            self.assertEqual((q.writes, q.delays), reference)
                            timer = [v for a, v in q.writes if a == 0x40010038]
                            if not ready or code == 255:
                                self.assertEqual((q.delays, timer), ([], []))
                                self.assertNotIn((0x40020414, 0x4000), q.writes)
                            elif high:
                                preamble = [(50, 0x4000), (10, 0)] + [(8, 0x4000), (12, 0)] * 5
                                preamble += [(8, 0x4000), (9, 0)]
                                self.assertEqual(q.delays, preamble + [(97, 0)] * 100 + [(3000, 0)])
                                self.assertEqual((len(timer), timer[:2], timer[-1]), (103, [duty] * 2, 0))
                            else:
                                self.assertEqual(q.delays, [(duration, 0x4000), (3000, 0)])
                                self.assertEqual(timer, [])


if __name__ == "__main__":
    unittest.main()
