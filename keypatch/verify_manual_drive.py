"""Run manual A9 preparation through the local and remote output selectors.

Each board has seven callers of the slave M lookup and seven of the HSS
lookup. Exercise the complete enclosing functions, including scaling at
two supply readings. Timer values are not calibrated exposure measurements.
"""

from __future__ import annotations

from itertools import product
import struct
import unittest

from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

from devices import load
from families.cm4_proii import t32_bl
from families.manual_cm4 import RX_LOOKUP
from verify_direct_ev import _selector_cpu
from verify_manual_receive import paths
from verify_panel_ui import _image

F = 0x08000000
# Local M and HSS preparation, each using the local head slot at offset zero.
LOCAL = {
    "it30proc": (0x0CE58, 0x0D084),
    "it30prof": (0x102A4, 0x105C4),
    "it30prol": (0x15A1C, 0x15C98),
    "it30pron": (0x173F0, 0x175C4),
    "it30proo": (0x17C34, 0x17F00),
    "it30pros": (0x1C270, 0x1C4C4),
    "it32_wz": (0x0DC58, 0x0DE58),
}
END = 0x2001F100


def _call(cpu, entry):
    cpu.reg_write(UC_ARM_REG_SP, END - 256)
    cpu.reg_write(UC_ARM_REG_LR, END | 1)
    cpu.emu_start(entry | 1, END, count=3000)
    if cpu.reg_read(UC_ARM_REG_PC) != END or cpu.reg_read(UC_ARM_REG_SP) != END - 256:
        raise AssertionError(("output selector did not return", hex(entry)))


def _callers(image, base, target):
    # Candidate BL pairs are checked against the complete encoded target.
    sites = [base + i for i in range(0, len(image) - 3, 2)
             if image[i + 1] & 0xF8 == 0xF0 and image[i + 3] & 0xD0 == 0xD0
             and image[i:i + 4] == t32_bl(base + i, target)]
    if len(sites) != 7:
        raise AssertionError((hex(target), sites))
    return sites


def _literal(image, base, instruction):
    word = struct.unpack_from("<H", image, instruction - base)[0]
    if word & 0xF800 != 0x4800:
        raise AssertionError(("missing literal", hex(instruction)))
    ptr = ((instruction + 4) & ~3) + (word & 255) * 4
    return struct.unpack_from("<I", image, ptr - base)[0]


class Drive:
    def __init__(self, d, image):
        self.device = d
        m = load(d)
        self.ext = m.SPEC.ext
        self.path = next(paths(d, image))
        self.rx = self.path.cpu
        base = m.DEVICE["base"]
        self.local = _selector_cpu(image, base, {})
        leaf = RX_LOOKUP[d]
        hss = leaf - 144
        normal = _callers(image, base, leaf)
        high = _callers(image, base, hss)
        offsets = ((156, 76, 92, 112, 76, 76, 86) if d == "it32_wz"
                   else (166, 90, 90, 124, 88, 90, 82))
        self.remote = ([site - 20 for site in normal],
                       [site - delta for site, delta in zip(high, offsets)])
        self.width = _literal(image, base, normal[0] + 4)
        self.sample = _literal(image, base, normal[0] + 6)
        self.compare = _literal(image, base, hss + 26)
        self.period = _literal(image, base, hss + 4)
        self.mirror, self.bank = struct.unpack_from("<II", image, leaf - base + 52)
        self.tables = struct.unpack_from("<I", image, leaf - base + 60)[0]
        for site in normal:
            if (_literal(image, base, site + 4), _literal(image, base, site + 6)) != (self.width, self.sample):
                raise AssertionError((d, "different output destination", hex(site)))

    def configure(self, bank, sample):
        for cpu in (self.local, self.rx):
            cpu.mem_write(self.bank, bytes([bank]))
            cpu.mem_write(self.sample, struct.pack("<H", sample))

    def measure(self, cpu, entry, high):
        addresses = (self.compare, self.period) if high else (self.width,)
        for ptr in addresses:
            cpu.mem_write(ptr, b"\xad\xde")
        _call(cpu, entry)
        values = tuple(int.from_bytes(cpu.mem_read(ptr, 2), "little") for ptr in addresses)
        if 0xDEAD in values:
            raise AssertionError(("missing drive write", self.device, hex(entry), values))
        return values

    def on_camera(self, code, high=False):
        self.local.mem_write(self.ext.mode_ram, bytes([1 | (16 if high else 0)]))
        self.local.mem_write(self.ext.hss_ram, bytes([int(high)]))
        self.local.mem_write(self.ext.mpwr_ram, bytes([code]))
        return self.measure(self.local, F + LOCAL[self.device][int(high)], high)

    def receive(self, code, high=False):
        self.path.send(10, 0xB1, 1)
        self.path.send(80, 0xB3, int(high))
        self.path.manual(code)
        self.path.send(80, 0xB4, 2)
        return self.path.read(self.path.power)

    def prepared(self, high=False):
        return [self.measure(self.rx, entry, high) for entry in self.remote[int(high)]]


class NativeManual(unittest.TestCase):
    def test_slot_to_width_and_hss(self):
        self.assertEqual(set(LOCAL), set(RX_LOOKUP))
        for d in LOCAL:
            x = Drive(d, _image(d))
            for bank, sample in product(range(2), (380, 495)):
                x.configure(bank, sample)
                for high in (False, True, False):
                    with self.subTest(device=d, bank=bank, sample=sample, high=high):
                        for code in (0, 60, 70, 79, 80, 81, 90, 99, 100, 101, 130):
                            stored = x.receive(code, high)
                            self.assertEqual(stored, min(code, 100))
                            local = x.on_camera(stored, high)
                            self.assertEqual(x.prepared(high), [local] * 7, code)
                            self.assertLessEqual(x.path.read(x.mirror), 80)
                            if high:
                                self.assertEqual(local[1], 20)
                            else:
                                self.assertGreater(local[0], 0)

    def test_full_ladder_and_disabled_extensions(self):
        for d in LOCAL:
            for low, od in product((False, True), repeat=2):
                with self.subTest(device=d, extended=low, od=od):
                    x = Drive(d, _image(d, unlock_1024=low, overdrive_11=od))
                    x.configure(0, 495)
                    limit = 100 if low else 70
                    for code in range(131):
                        stored = x.receive(code)
                        self.assertEqual(stored, min(code, limit))
                        value, = x.measure(x.rx, x.remote[0][0], False)
                        self.assertEqual((value,), x.on_camera(stored), code)
                        if stored > 80:
                            self.assertEqual(value, x.ext.low20_pulses[100 - stored])
                        self.assertEqual(x.path.read(x.mirror), max(0, 80 - stored))
                    for code in (131, 253, 255):
                        self.assertEqual(x.receive(code), 255)
                        self.assertEqual(x.prepared(), [(0,)] * 7)
                    self.assertEqual(x.receive(254), 0)
                    standard = x.on_camera(0)[0]
                    self.assertEqual(x.prepared(), [(standard * 8 // 5 if od else standard,)] * 7)
                    self.assertEqual(x.receive(0), 0)
                    self.assertEqual(x.prepared(), [(standard,)] * 7)


if __name__ == "__main__":
    unittest.main()
