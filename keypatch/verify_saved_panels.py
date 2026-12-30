"""Check current settings across independent machines with virtual flash.

The application chooses, encodes and scans the record. Only the physical
flash erase/program operations are simulated. The release packet is a
test input after the restored transmitter has sent its own settings.
"""
from __future__ import annotations

import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import feature_catalog as c
import verify_g3_panel as g3
from verify_compact_panel import Bench
from verify_panel_ui import F, R, R0, R1, R2, _image
from verify_speedlite_contact import Shoe, call
from verify_trigger_contact import receive

# Background save, boot reader, pending byte, unlock, lock, erase and program.
SEGMENT = {
    "tt350p": (0x9D18, 0xA8F8, 0x021E, 0x6BF4, 0x6B64, 0x6AC4, 0x6B78),
}

BUTTON = {
    "v1c":       (0xE9A0, 0xFEF8, 0x0534, 0xB5F4, 0xB564, 0xB4C4, 0xB578),
    "v1f":       (0xDB94, 0xF000, 0x04C8, 0xA9B0, 0xA920, 0xA880, 0xA934),
    "v1n":       (0xD428, 0xEB74, 0x05F0, 0xA07C, 0x9FEC, 0x9F4C, 0xA000),
    "v1o":       (0xD2E4, 0xEBD4, 0x01E4, 0xA194, 0xA104, 0xA064, 0xA118),
    "v1p":       (0xD6CC, 0xEEE4, 0x042E, 0xA2E0, 0xA250, 0xA1B0, 0xA264),
    "v1proc":    (0xF140, 0x10650, 0x0548, 0xBC40, 0xBBB0, 0xBB10, 0xBBC4),
    "v1prof":    (0xE468, 0xF8F4, 0x04D6, 0xB110, 0xB080, 0xAFE0, 0xB094),
    "v1pron":    (0xDC78, 0xF3E8, 0x05FC, 0xA7D0, 0xA740, 0xA6A0, 0xA754),
    "v1proo":    (0xDBC4, 0xF4D4, 0x01F2, 0xA908, 0xA878, 0xA7D8, 0xA88C),
    "v1pros":    (0xE020, 0xF4AC, 0x0520, 0xACC0, 0xAC30, 0xAB90, 0xAC44),
    "v1s":       (0xD7EC, 0xEC58, 0x0512, 0xA584, 0xA4F4, 0xA454, 0xA508),
    "v860iiic":  (0xEAF4, 0x10060, 0x0536, 0xB6C4, 0xB634, 0xB594, 0xB648),
    "v860iiif":  (0xDE60, 0xF344, 0x05D8, 0xABF8, 0xAB68, 0xAAC8, 0xAB7C),
    "v860iiin":  (0xD634, 0xEDFC, 0x05EE, 0xA280, 0xA1F0, 0xA150, 0xA204),
    "v860iiio":  (0xD54C, 0xEEB4, 0x0560, 0xA37C, 0xA2EC, 0xA24C, 0xA300),
    "v860iiis":  (0xD9C8, 0xEEB0, 0x0518, 0xA758, 0xA6C8, 0xA628, 0xA6DC),
    "v860iin_g3": (0xD3DC, 0xE8D4, 0x0476, 0x9E10, 0x9D80, 0x9CE0, 0x9D94),
}

# Background save, boot reader, pending byte, unlock, lock, erase, program and status.
TOUCH = {
    "v1midn":    (0x11358, 0x1483C, 0x034B, 0x2B0F8, 0x2B028, 0x2B038, 0x2B120, 0x2B01C),
    "v480c":     (0x115E4, 0x149E8, 0x038B, 0x2BEC8, 0x2BDF8, 0x2BE08, 0x2BEF0, 0x2BDEC),
    "v1midc":     (0x11520, 0x147C0, 0x038B, 0x2BB60, 0x2BA90, 0x2BAA0, 0x2BB88, 0x2BA84),
    "v480f":     (0x121A0, 0x15570, 0x033B, 0x2BC7C, 0x2BBAC, 0x2BBBC, 0x2BCA4, 0x2BBA0),
    "v1midf":     (0x12124, 0x15380, 0x033B, 0x2B9B4, 0x2B8E4, 0x2B8F4, 0x2B9DC, 0x2B8D8),
    "v480n":     (0x113D4, 0x14A2C, 0x034B, 0x2B404, 0x2B334, 0x2B344, 0x2B42C, 0x2B328),
    "v480o":     (0x11288, 0x14ABC, 0x038B, 0x2B0B0, 0x2AFE0, 0x2AFF0, 0x2B0D8, 0x2AFD4),
    "v1mido":     (0x1122C, 0x148EC, 0x038B, 0x2AFCC, 0x2AEFC, 0x2AF0C, 0x2AFF4, 0x2AEF0),
    "v480s":     (0x11EB4, 0x15290, 0x038B, 0x2BE7C, 0x2BDAC, 0x2BDBC, 0x2BEA4, 0x2BDA0),
    "v1mids":     (0x11E44, 0x150B0, 0x038B, 0x2BB54, 0x2BA84, 0x2BA94, 0x2BB7C, 0x2BA78),
}


class Page:
    def __init__(self, u, did, data=None):
        self.u = u
        self.touch = did in TOUCH
        self.base = F + (0xFF000 if self.touch else 0x1E000 if did in SEGMENT else 0x1F000)
        self.size = 4096 if self.touch else 2048
        self.start = self.base + self.size - 2048
        self.events = []
        self.tick, self.boot, flag, unlock, lock, erase, write, *clear = (TOUCH | SEGMENT | BUTTON)[did]
        self.pending = R + flag
        if self.touch:
            # Supply the low-capacity flash layout at the size register.
            u.mem_map(0x1FFF7000, 4096)
        if data is not None and len(data) != self.size:
            raise ValueError("Unexpected settings sector size")
        u.mem_write(self.base, data if data is not None else b"\xff" * self.size)
        for address in (unlock, lock, *clear):
            self.hook(address, self.done)
        self.hook(erase, self.erase)
        self.hook(write, self.program)

    def hook(self, address, callback):
        self.u.hook_add(UC_HOOK_CODE, callback, begin=F + address, end=F + address)

    @staticmethod
    def done(u, *_):
        u.reg_write(R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def erase(self, u, *_):
        a = u.reg_read(R0)
        if self.touch:
            valid = a == self.base
        else:
            valid = (int.from_bytes(u.mem_read(a + 4, 4), "little") == self.base
                     and int.from_bytes(u.mem_read(a + 8, 4), "little") == 1)
        if not valid:
            raise AssertionError("Unexpected settings erase")
        u.mem_write(self.base, b"\xff" * self.size)
        self.events.append("erase")
        self.done(u)

    def program(self, u, *_):
        a, b, value = (u.reg_read(r) for r in (R0, R1, R2))
        if self.touch:
            a, b, value = 2, a, b
        if (a != 2 or b % 4 or not self.start <= b <= self.start + 2044
                or u.mem_read(b, 4) != b"\xff" * 4):
            raise AssertionError("Invalid settings page program")
        u.mem_write(b, value.to_bytes(4, "little"))
        self.events.append(b - self.start)
        self.done(u)

    def save(self):
        # The fixture requests a save on the next foreground poll.
        self.events.clear()
        self.u.mem_write(self.pending, b"\x01")
        call(self.u, F + self.tick)

    def snapshot(self):
        return bytes(self.u.mem_read(self.base, self.size))


class Settings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lamp = _image("ad200proii_mask")

    def width(self, packets, level):
        frames = list(map(bytes, packets))
        self.assertIn(bytes((0xA9, 10, 0xBC, level)), frames)
        self.assertIn(b"\xa9\x0b\xbc\xff", frames)
        return receive(self.lamp, frames, [b"\xd5\x09"], level)

    def button(self, did, data=None):
        if did == "v860iin_g3":
            q = g3.Bench()
            q.hook(0x141B8, q.skip)  # inter-frame delay
            u = q.uc
        else:
            q = Shoe(did)
            u = q.u
        page = Page(u, did, data)
        call(u, F + page.boot)
        self.assertEqual(page.events, ["erase", *range(0, 72, 4)])
        self.assertEqual(page.snapshot()[100:], b"\xff" * 1948)
        return q, page

    def test_dot_matrix(self):
        self.assertEqual(set(BUTTON), c.DOT | {"v860iin_g3"})
        for did in sorted(c.DOT):
            with self.subTest(tx=did):
                q, page = self.button(did)
                first = int(not q.ext["is_canon"])
                widths = []
                for i in range(1, 22):
                    level = 30 if i % 2 else 50
                    # Supply a manual row and a disabled neighbour with
                    # stale power. Use the actual LOW menu handler.
                    q.configure(3, level)
                    q.u.mem_write(q.active, bytes([1] * (first + 1) + [0] * (3 - first)))
                    q.u.mem_write(q.mode + 1, bytes([1] * (first + 1) + [2] * (3 - first)))
                    q.set(q.power + first, level)
                    q.set(q.power + first + 1, 55)
                    q.index = q.ext["opt_idx"] + 4
                    q.click()
                    page.save()
                    start = i % 20 * 100
                    expected = list(range(start, start + 72, 4))
                    self.assertEqual(page.events, expected if start else ["erase", *expected])
                    page.save()
                    self.assertEqual(page.events, [])
                    if i not in (1, 2, 19, 20, 21):
                        continue
                    n, _ = self.button(did, page.snapshot())
                    self.assertEqual(n.u.mem_read(n.flags, 1), q.u.mem_read(q.flags, 1))
                    self.assertEqual(n.u.mem_read(n.role, 1), b"\x03")
                    self.assertEqual(n.u.mem_read(n.power + first, 2), bytes((level, 55)))
                    self.assertEqual(n.u.mem_read(n.active + first, 2), b"\x01\0")
                    for _ in range(260):
                        call(n.u, n.poll)
                    widths.append(self.width(map(bytes.fromhex, n.rf), level))
                self.assertGreater(widths[0], widths[1])
                self.assertEqual(widths[2:], widths[:2] + widths[:1])

    def test_g3_dial(self):
        did = "v860iin_g3"
        q, page = self.button(did)
        for addr, value in ((0x431, 3), (0x41C, 2), (0x43B, 1)):
            q.set(R + addr, value)
        q.uc.mem_write(R + 0x402, b"\x01\x01\0\0")
        q.uc.mem_write(R + 0x445, b"\x01\x01\0\0")
        q.uc.mem_write(g3.POWER, bytes([30] * 8))
        widths = []
        for i, level in enumerate((50, 40, 50), 1):
            if i > 1:
                for _ in range(3):
                    q.invoke(g3.H.inc_entry if i == 2 else g3.H.dec_entry)
            page.save()
            self.assertEqual(page.events, list(range(i * 100, i * 100 + 72, 4)))
            n, _ = self.button(did, page.snapshot())
            self.assertEqual(n.byte(g3.POWER + 1), level * 6 // 10)
            for _ in range(260):
                n.invoke(0xF8D8)
            widths.append(self.width(n.frames, level))
        self.assertLess(widths[0], widths[1])
        self.assertEqual(widths[0], widths[2])

    def test_touch_save(self):
        self.assertEqual(set(TOUCH), c.V480)
        for did in sorted(c.V480):
            with self.subTest(device=did):
                q = Bench(did)
                page = Page(q.uc, did)
                q.open_group()
                q.set(q.mode + 1, 2)
                # The touch page must itself mark the record dirty. Start
                # at the default 50 and edit through the actual slider.
                for x, down in ((120, 1), (136, 1), (160, 1), (160, 0)):
                    q.touch(x, 64, down)
                widths = []
                for i, level in enumerate((30, 29, 30), 1):
                    if i > 1:
                        q.tap_at(290 if i == 2 else 20, 64)
                    self.assertEqual(q.byte(page.pending), 1)
                    page.events.clear()
                    q.call(page.tick)
                    self.assertEqual(page.events, list(range(i * 80, i * 80 + 80, 4)))
                    self.assertEqual(q.byte(page.pending), 0)
                    n = Bench(did)
                    restored = Page(n.uc, did, page.snapshot())
                    n.call(restored.boot)
                    self.assertEqual(n.byte(n.mode), 1)
                    self.assertEqual(n.byte(n.mode + 1), 2)
                    self.assertEqual(n.byte(n.power), level)
                    widths.append(self.width(n.idle(24), level))
                self.assertLess(widths[0], widths[1])
                self.assertEqual(widths[0], widths[2])


if __name__ == "__main__":
    unittest.main()
