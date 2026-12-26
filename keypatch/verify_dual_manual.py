"""P2400 A9 and shared energy budget. No test infers light from nominal Ws."""

from __future__ import annotations

import struct
import unittest
from functools import lru_cache
from itertools import product

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP,
)

from verify_direct_ev import _selector_cpu
from verify_panel_ui import _image

BASE = 0x08003000
GROUP = (0x200001D4, 0x2000010B)
POWER = (0x2000180C, 0x20000464)
OD = (0x20001A38, 0x20001A48)
HEAD = 0x2000024E
INHIBIT = 0x2000013C
RX, BUDGET = 0x08010170, 0x0800E460
ALL, OFF, FE = 80, 255, 254
END = 0x20004000


@lru_cache(maxsize=4)
def build(extended, od):
    return _image("p2400", unlock_1024=extended, overdrive_11=od)


class Pack:
    def __init__(self, image, limit=100, od=True):
        self.limit, self.od = limit, od
        self.u = _selector_cpu(image, BASE, {})
        # Published display table, tenths of a Ws. The independent tail
        # is bounded in the same units, with OFF contributing no energy.
        stock = struct.unpack_from("<91H", image, 0x08016BD2 - BASE)
        self.energy = dict(enumerate((*reversed(stock), 44, 41, 39, 37, 34, 32, 30, 27, 25, 23)))
        self.energy[OFF] = 0
        self.bind(10, 11)

    def bind(self, a, b):
        self.group = (a, b)
        for i, g in enumerate(self.group):
            self.put(GROUP[i], g)
            self.put(HEAD + i, 1)
            self.put(INHIBIT + i, 0)
            if g < 16:
                self.put(POWER[i] + g, OFF)
                self.put(OD[i] + g, 0)

    def put(self, ptr, val):
        self.u.mem_write(ptr, bytes([val]))

    def values(self):
        return tuple(self.u.mem_read(ptr + g, 1)[0] if g < 16 else None
                     for cells in (POWER, OD) for ptr, g in zip(cells, self.group))

    def call(self, target, a, b, c=0):
        u = self.u
        for reg, v in ((UC_ARM_REG_R0, a), (UC_ARM_REG_R1, b), (UC_ARM_REG_R2, c),
                       (UC_ARM_REG_SP, END), (UC_ARM_REG_LR, END | 1)):
            u.reg_write(reg, v)
        u.emu_start(target | 1, END, count=3000)
        if u.reg_read(UC_ARM_REG_PC) != END or u.reg_read(UC_ARM_REG_SP) != END:
            raise AssertionError((hex(target), a, b, c))
        return u.reg_read(UC_ARM_REG_R0)

    def send(self, group, value):
        self.call(RX, group, 188, value)
        return self.values()

    def fit(self, request, peer):
        if request == FE:
            request = 0
        if request > 130:
            return OFF
        remaining = 24000 - self.energy[peer]
        return next((v for v in range(min(request, self.limit), self.limit + 1)
                     if self.energy[v] <= remaining), OFF)

    def project(self, old, group, code):
        state = list(old)
        for i, selected in enumerate(self.group):
            if selected >= 16 or group not in (selected, ALL):
                continue
            peer = state[1 - i]
            state[i] = self.fit(code, OFF if peer is None else peer)
            state[2 + i] = int(self.od and code == FE and state[i] == 0)
        return tuple(state)


class DualManual(unittest.TestCase):
    def test_budget_and_local_steps(self):
        for extended in (False, True):
            limit = 100 if extended else 90
            unit = Pack(build(extended, True), limit)
            for value, peer in product((*range(limit + 1), OFF), repeat=2):
                actual = unit.call(BUDGET, value, peer)
                self.assertEqual(actual, unit.fit(value, peer), (extended, value, peer))
                self.assertLessEqual(unit.energy[actual] + unit.energy[peer], 24000)

    def test_all_bytes_and_both_channel_orders(self):
        for extended, od in product((False, True), repeat=2):
            unit = Pack(build(extended, od), 100 if extended else 90, od)
            for pair, destination in product(((10, 11), (10, 10)), (10, 11, ALL)):
                with self.subTest(extended=extended, od=od, pair=pair, destination=destination):
                    unit.bind(*pair)
                    for value in (*range(256), FE, OFF, FE, 131, 64):
                        expected = unit.project(unit.values(), destination, value)
                        actual = unit.send(destination, value)
                        self.assertEqual(actual, expected, value)
                        self.assertLessEqual(sum(unit.energy[v] for v in actual[:2]), 24000)

    def test_groups_with_missing_inhibited_and_unbound_heads(self):
        unit = Pack(build(True, True))
        for channel, group in product(range(2), range(16)):
            other = (group + 1) & 15
            pair = (other, group) if channel else (group, other)
            unit.bind(*pair)
            for address in (group, other, ALL, 16, 255):
                for code in (30, 12, 0, FE, OFF, 100):
                    want = unit.project(unit.values(), address, code)
                    self.assertEqual(unit.send(address, code), want)
            for ptr, blocked in ((HEAD, 0), (INHIBIT, 1)):
                unit.bind(*pair)
                unit.send(group, FE)
                self.assertEqual(unit.values()[channel + 2], 1)
                unit.put(ptr + channel, blocked)
                self.assertEqual(unit.send(group, FE), (OFF, OFF, 0, 0))
                unit.put(ptr + channel, 1 - blocked)
                self.assertEqual(unit.send(group, 40)[channel], 40)
            for unbound in (16, 255):
                pair = (unbound, group) if channel else (group, unbound)
                unit.bind(*pair)
                for cells in (POWER, OD):
                    unit.put(cells[1 - channel] + unbound, 0xA6)
                self.assertEqual(unit.send(ALL, 70)[channel], 70)
                for cells in (POWER, OD):
                    address = cells[1 - channel] + unbound
                    # OD A[16] aliases the legitimate B[0] slot.
                    expected = 0 if address == OD[channel] + group else 0xA6
                    self.assertEqual(unit.u.mem_read(address, 1)[0], expected)

    def test_only_final_value_reaches_the_power_slots(self):
        for extended, od in product((False, True), repeat=2):
            unit = Pack(build(extended, od), 100 if extended else 90, od)
            trace = []

            def record(cpu, access, address, size, value, unused):
                if address in (POWER[0] + 10, POWER[1] + 11):
                    trace.append((address, value))

            unit.u.hook_add(UC_HOOK_MEM_WRITE, record)
            for value in (130, 131, FE, 0, OFF, 30):
                trace.clear()
                actual = unit.send(ALL, value)
                self.assertEqual(trace, [(POWER[0] + 10, actual[0]), (POWER[1] + 11, actual[1])])


if __name__ == "__main__":
    unittest.main()
