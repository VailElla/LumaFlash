"""Compare compact 350 startup and IRQ traces with the authenticated base."""
import struct
import unittest
from itertools import product

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_R2 as R2
from families.segment_tcm import TIMER
from verify_mode_space import fixture, _Panel, F, R, R0, CTX
from verify_segment_panel import Bench

REG = 0x40012400


class Probe(_Panel):
    def __init__(self, d, image):
        super().__init__(d, image)
        self.log = []

        def io(u, access, addr, size, value, _):
            if access == UC_MEM_READ:
                value = int.from_bytes(u.mem_read(addr, size), "little")
            self.log.append((access, addr, size, value & 0xffffffff))

        self.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, io,
                         begin=0x40000000, end=0x40023000)

    def seed(self, address, *values):
        self.uc.mem_write(address, struct.pack("<%dI" % len(values), *values))

    def stub(self, u, pc, *_):
        self.log.append(pc)
        u.reg_write(R0, int(self.fail == pc))
        self.skip(u)

    def timer(self, pc, pending, enabled):
        self.log.clear()
        self.seed(CTX, REG)
        self.seed(CTX + 20, 0x12345678, 0x87654321)
        self.seed(REG + 12, enabled, pending, 0x102, 0x201)
        self.call(pc, CTX)
        return self.log[:], self.word(CTX + 20), self.word(CTX + 24)

    def adc(self, pc, status, source, busy):
        self.log.clear()
        self.fail = None
        self.seed(CTX, REG, 0, 0, 0, 0, 1 << 30, 0, 4, 2, 0, 1, 0, 449, 0,
                  1, 4, 0, 0, 0, 0, 0, 0, status, 1)
        self.seed(REG, source, 0, busy, 0xeeeeeeee, 0xffffffff, 0x55)
        self.seed(0x40012708, 0xffffffff)
        result = self.call(pc, CTX)
        return result, self.log[:], bytes(self.uc.mem_read(CTX, 96))

    def rtc(self, pc, date, fail, locked, source):
        self.log.clear()
        self.fail = fail
        self.seed(CTX, REG, *([0] * 7), locked)
        self.seed(REG, 0, 0, source, 0xff)
        self.seed(CTX + 40, 0x16200404 if date else 0x40582417, 0, 0, 0, 0)
        result = self.call(pc, CTX, CTX + 40, 1 if date or not self.updated else 0)
        return result, self.log[:], bytes(self.uc.mem_read(CTX, 60))

    def pins(self):
        def record(u, pc, *_):
            a, b, c = [u.reg_read(i) for i in (R0, R0 + 1, R2)]
            if pc == F + 0x71F0:
                self.log.append((pc, a, bytes(u.mem_read(b, 16))))
            elif pc == F + 0x7584:
                self.log.append((pc, a))
            else:
                self.log.append((pc, a, b, c))
            self.skip(u)

        for addr in (0x737A, 0x71F0, 0x7598, 0x7584):
            self.hook(addr, record)
        self.call(0x9AF4)
        return self.log


def pair(d):
    for updated, image in enumerate((fixture(d), Bench(d).image)):
        q = Probe(d, image)
        q.updated = updated
        yield q


class Boot(unittest.TestCase):
    def test_timer(self):
        for d, pc in TIMER.items():
            a, b = pair(d)
            for args in product(range(256), (0, 0x55, 0xaa, 255)):
                self.assertEqual(a.timer(pc, *args), b.timer(pc, *args), (d, args))

    def test_adc(self):
        for d, pc in (("v350c", 0x6928), ("tt350c", 0x68B4)):
            a, b = pair(d)
            for q in (a, b):
                q.hook(pc + 452, q.stub)
            for args in product((0, 1, 16, 258), (0, 1), (0, 1, 4, 1 << 28)):
                self.assertEqual(a.adc(pc, *args), b.adc(pc, *args), (d, args))

    def test_calendar(self):
        for d, pc, enter in (("v350c", 0x8014, 0xAB4A), ("tt350c", 0x7F90, 0xA9D6)):
            a, b = pair(d)
            for q in (a, b):
                q.hook(enter, q.stub)
                q.hook(pc + 444, q.stub)
            for args in product((0, 1), (None, F + enter, F + pc + 444), (0, 1), (0, 32, 64)):
                self.assertEqual(a.rtc(pc if args[0] else pc + 204, *args), b.rtc(pc, *args), (d, args))

    def test_gpio(self):
        a, b = pair("v350c")
        self.assertEqual(a.pins(), b.pins())


if __name__ == "__main__":
    unittest.main()
