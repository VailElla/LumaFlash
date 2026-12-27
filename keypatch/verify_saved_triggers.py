"""Cold-start the trigger with only its own nonvolatile bytes preserved.

The normal settings journal holds the latest edit. Its physical entries
must not be advertised as user-selectable presets. Only the settings
snapshot comes from each rebooted trigger. A fixed D5 releases both lamps.
"""
from __future__ import annotations

import unittest

import feature_catalog as c
from devices import load
from verify_button_channel import DIAL
from verify_panel_ui import _image, F, R, R0, R1, R2, SP
from verify_trigger_contact import receive
import verify_x1t_groups as x1
from verify_xpro_lamp import Remote

# Foreground tick, boot reader, physical store and output countdown.
PRO = {
    "xproc": (0xB910, 0xAE30, 0x77D0, 0x84),
    "xprof": (0xB450, 0xA754, 0x7070, 0x70),
    "xpron": (0xB284, 0xA9A0, 0x717C, 0x66),
    "xproo": (0xB204, 0xAB6C, 0x74A4, 0x66),
    "xpros": (0xB3D8, 0xA8D8, 0x725C, 0x72),
    "xprop": (0xA87C, 0xABB4, 0x7D74, 0x1C8),
}


class SavedPro(Remote):
    def __init__(self, did, data=None, *, bus=None, **options):
        super().__init__(did, **options)
        self.tick, read, write, timer = PRO[did]
        self.timer = R + timer
        self.writes = []
        spec = load(did).SPEC
        self.hook(spec.write_reg, bus.reg if bus else self.skip)
        self.hook(spec.strobe if self.is_p else spec.write_cmd, bus.strobe if bus else self.skip)
        if self.is_p:
            self.base, self.size = F + 0x1E000, 16 * 120
            self.hook(0x7DF0, self.skip)
            self.hook(0x7D60, self.skip)
            self.hook(0x7CC0, self.erase)
        else:
            self.base, self.size = F + 0x80000, 256
        self.hook(write, self.store)
        self.uc.mem_write(self.base, data if data is not None else b"\xff" * self.size)
        self.call(read)
        self.checked()

    def checked(self):
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError("Unbalanced settings call")

    def erase(self, u, *_):
        addr = u.reg_read(R0)
        if self.word(addr + 4) != self.base or self.word(addr + 8) != 1:
            raise AssertionError("Unexpected XPro page erase")
        u.mem_write(self.base, b"\xff" * self.size)
        u.reg_write(R0, 0)
        self.skip(u)

    def store(self, u, *_):
        a, b = u.reg_read(R0), u.reg_read(R1)
        if self.is_p:
            if (a != 2 or not self.base <= b <= self.base + self.size - 4 or b % 4
                    or self.word(b) != 0xFFFFFFFF):
                raise AssertionError("Invalid flash program")
            self.writes.append(b - self.base)
            u.mem_write(b, u.reg_read(R2).to_bytes(4, "little"))
        else:
            if not 0 <= a < self.size:
                raise AssertionError("Invalid EEPROM address")
            self.writes.append(a)
            self.set(self.base + a, b & 255)
        u.reg_write(R0, 0)
        self.skip(u)

    def image(self):
        return bytes(self.uc.mem_read(self.base, self.size))

    def edit_power(self, reverse):
        self.writes.clear()
        cw, ccw, focus, _, _ = DIAL[self.d]
        self.set(self.cursor, 10)
        self.set(R + focus, 2)
        self.call(ccw if reverse else cw)
        self.checked()
        if self.uc.mem_read(self.timer, 2) != b"\xc8\0":
            raise AssertionError("Power dial did not arm the save timer")
        for _ in range(199):
            self.call(self.tick)
        if self.writes:
            raise AssertionError("Early save")
        self.call(self.tick)
        self.checked()
        if not self.writes:
            raise AssertionError("Missing save")


class Startup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lamp = _image("ad200proii_mask")

    def width(self, frames, level):
        self.assertIn(bytes([0xA9, 10, 0xBC, level]), frames)
        self.assertIn(b"\xa9\x0b\xbc\xff", frames)
        return receive(self.lamp, frames, [b"\xd5\x09"], level)

    def test_pro_dial_and_save_delay(self):
        self.assertEqual(set(PRO), c.XPRO)
        for did in PRO:
            with self.subTest(device=did):
                board = SavedPro(did)
                widths = [self.width(board.action(), 70)]
                for reverse, level in ((False, 67), (False, 63), (True, 67), (True, 70)):
                    board.edit_power(reverse)
                    if board.is_p:
                        self.assertEqual(board.writes, list(range(120, 236, 4)))
                    board = SavedPro(did, board.image())
                    if board.is_p:
                        # Boot selects the newest record, erases the page
                        # and rewrites a single current record at the front.
                        self.assertEqual(board.writes, list(range(0, 116, 4)))
                        self.assertEqual(board.image()[120:], b"\xff" * (15 * 120))
                    else:
                        self.assertEqual(board.writes, [])
                    self.assertEqual(board.byte(board.sb - 48 + 10), level)
                    widths.append(self.width(board.action(), level))
                self.assertTrue(0 < widths[0] < widths[1] < widths[2])
                self.assertEqual(widths[3:], widths[1::-1])

    def test_pro_journal_rollover(self):
        q = SavedPro("xprop")
        for i in range(1, 18):
            q.edit_power(i % 2 == 0)
            self.assertEqual(q.writes[0], i % 16 * 120)
            if i in (15, 16, 17):
                restored = SavedPro("xprop", q.image())
                self.width(restored.action(), 67 if i % 2 else 70)

    def test_x1_current_rows(self):
        for did in sorted(c.X1T):
            with self.subTest(device=did):
                group = x1.Groups()
                group.start(did)
                group.setrow(1, (6, 0, 0, 0))
                unit = 8 if did == "x1tc" else 6
                widths = []
                for stops in (3, 5, 3):
                    group.setrow(0, (1, 0, unit * stops, unit * stops))
                    before = group.rows()
                    group.save()
                    group.boot(did)
                    self.assertEqual(group.rows(), before)
                    poll = group.foreground()
                    group.b.frames.clear()
                    poll()
                    frames = [bytes(p) for p in group.b.frames]
                    widths.append(self.width(frames, stops * 10))
                self.assertGreater(widths[0], widths[1])
                self.assertEqual(widths[0], widths[2])


if __name__ == "__main__":
    unittest.main()
