"""V860II-N V2.0 G3 control pages and SETTINGS → reboot → PC0 → receiver."""
from __future__ import annotations

from itertools import product
import unittest

import verify_dial_paths as rotary
import verify_g3_panel as g
from verify_g3_shoe import Shoe
from verify_saved_panels import Page
from verify_panel_ui import R, _image
from verify_trigger_contact import receive


class Dial(g.Bench):
    d = g.D

    def __init__(self, low, steps, data=None):
        super().__init__(low, True, steps)
        self.height = 15 if steps else 7
        self.top = 15 + int(low)
        self.hook(0x141B8, self.skip)
        self.storage = p = Page(self.uc, self.d, data)
        self.uc.mem_write(g.panel.WORK, b"\xb7" * 80)
        self.invoke(p.boot)
        self.boot = p.events[:]
        p.events.clear()
        self.set(R + 0x431, 3)
        self.uc.mem_write(R + 0x402, b"\1\1\1\1")
        self.uc.mem_write(R + 0x445, b"\0\1\0\0")
        self.uc.mem_write(g.POWER, bytes([12, 12, 6, 6]*2))
        if self.menu(0, 0, False) != self.top + self.height + 1:  # LINK, TCM in TX
            raise AssertionError("Last row missing")
        self.invoke(g.H.inc_entry)
        if self.byte(g.ITEM) != 0:
            raise AssertionError("Cannot return to the first row")

    def select(self, row):
        if not 0 <= row < self.height:
            raise AssertionError(row)
        diff = self.top + row - self.byte(g.ITEM)
        if self.byte(g.ITEM - 1):
            if not diff:
                return
            self.invoke(0x11154)
        for _ in range(abs(diff)):
            self.invoke(g.H.inc_entry if diff > 0 else g.H.dec_entry)
        self.invoke(0x11154)
        if self.byte(g.ITEM - 1) != 1 or self.byte(g.ITEM) != self.top + row:
            raise AssertionError(("SET", row, self.byte(g.ITEM)))

    def turn(self, row, amount=1):
        self.select(row)
        for _ in range(abs(amount)):
            self.invoke(g.H.inc_entry if amount > 0 else g.H.dec_entry)
        if self.frames:
            raise AssertionError("A dial edit transmitted from the key task")

    def screen(self):
        self.uc.mem_write(g.LCD, bytes(1920))
        self.invoke(0x3FF0)
        return bytes(self.uc.mem_read(g.LCD, 1920))

    def idle(self, n=1):
        for _ in range(n):
            self.invoke(self.storage.tick)
        out = [bytes(x).hex() for x in self.frames]
        self.frames.clear()
        return out

    def bank(self, key):
        self.turn(self.height - 3 + key)
        if self.idle():
            raise AssertionError("Bank change fired a command")


class G3Pages(unittest.TestCase):
    def test_dial_and_focus(self):
        for low, steps in product((False, True), repeat=2):
            with self.subTest(low=low, steps=steps):
                b = Dial(low, steps)
                for row in range(b.height):
                    b.select(row)
                    before = b.screen()
                    b.invoke(0x11154)
                    after = b.screen()
                    changed = [i for i, (x, y) in enumerate(zip(before, after)) if x != y]
                    line = 9 - 2*(row % 4)
                    self.assertTrue(changed)
                    self.assertTrue(all(i//160 in (line, line-1) and 7 <= i%160 <= 92 for i in changed))
                    self.assertTrue(any(after[line*160+106:line*160+140]))
                    self.assertTrue(any(after[line*160+30:line*160+63]))
                rotary.Addressed.check_head(self, b)
                rotary.Addressed.check_zoom(self, b)
                if steps:
                    rotary.Addressed.check_program(self, b)

    def test_stopped_before_send(self):
        b = Dial(True, True)
        for offset, blocked in ((0x42E, 0), (0x42F, 0), (0x431, 2), (0x402, 0), (0x402, 17),
                                (0x497, 1), (0x47A, 1), (0x46C, 1), (0x455, 8), (0x4D1, 1),
                                (0x1035, 31), (0x1036, 99)):
            with self.subTest(at=hex(offset)):
                b.turn(3)
                old = b.byte(R + offset)
                self.assertNotEqual(old, blocked)
                b.set(R + offset, blocked)
                self.assertFalse(b.idle())
                b.set(R + offset, old)
                self.assertFalse(b.idle(3))
                b.turn(3)
                self.assertEqual(b.idle(), ["a90ad300"])

    def test_actual_foot_edge(self):
        lamp = _image("ad200proii_mask")
        b = Dial(True, True)
        raw = (18, 30, 24)
        for i, power in enumerate(raw):
            if i:
                b.bank(0)
            b.set(g.POWER + 1, power)
            b.bank(1)
            self.assertEqual(b.storage.events[-1], (i+1)*100 + 88)
            b.storage.events.clear()
            b.bank(1)
            self.assertFalse(b.storage.events)
        data = b.storage.snapshot()
        widths = []
        for i, power in enumerate(raw):
            n = Shoe(low=False)
            n.hook(0x141B8, n.skip)
            page = Page(n.uc, g.D, data)
            n.invoke(page.boot)
            self.assertEqual(page.events[-1], 88)
            n.set(R+0x402, 1)
            n.groups("remote", 20)
            n.set(R+0x447, 1)
            n.frames.clear()
            for _ in range(i):
                n.menu(19)
                n.invoke(page.tick)
            n.menu(21)
            n.invoke(page.tick)
            self.assertFalse(n.frames or n.commands)
            self.assertEqual(n.byte(g.POWER), 12)
            self.assertEqual(n.byte(g.POWER+1), power)
            self.assertEqual(n.byte(g.POWER+5), power)
            self.assertEqual(n.uc.mem_read(R+0x445, 4), b"\0\1\0\0")
            # A complete boot has already run. Enable the contact through
            # its menu and persist via the foreground writer.
            n.menu(n.row)
            self.assertEqual(n.byte(g.PREF) & 8, 8)
            page.save()
            self.assertTrue(page.events)
            n.set(g.ITEM-2, 0)
            n.invoke(0xF7C8)
            local, commands = n.edge()
            self.assertFalse(local)
            self.assertEqual(commands, [b"\xd5\x09"])
            widths.append(receive(lamp, list(map(bytes, n.frames)), commands, power*10//6))
        self.assertGreater(widths[0], widths[2])
        self.assertGreater(widths[2], widths[1])
        for end in (0, 4, 8, 12, 16):
            cut = bytearray(data)
            cut[372+end:392] = b"\xff" * (20-end)
            n = Dial(True, False, bytes(cut))
            self.assertEqual(n.boot, ["erase", *range(0, 72, 4)])
            n.bank(2)
            self.assertEqual(n.byte(g.POWER+1), 12)
        # The full front-panel reset uses the original defaults branch.
        b.call(0xCB46, end=0xCB4A)
        b.storage.save()
        n = Dial(True, False, b.storage.snapshot())
        self.assertEqual(n.boot, ["erase", *range(0, 72, 4)])

    def test_low_and_selector(self):
        b = Dial(True, False)
        for value in (2, 4, 8, 38, 40, 42, 44, 46, 60):
            b.set(g.PREF, 4)
            b.set(g.POWER+1, value)
            b.bank(1)
            b.set(g.POWER+1, 12)
            b.set(g.PREF, 0)
            b.bank(2)
            self.assertEqual(b.byte(g.POWER+1), 12 if value > 42 else value)
            b.set(g.PREF, 4)
            b.bank(2)
            self.assertEqual(b.byte(g.POWER+1), value)
            self.assertEqual(b.byte(g.POWER+5), min(42, (value+4)//6*6))
        disabled = Dial(False, False, b.storage.snapshot())
        disabled.set(g.PREF, 4)
        disabled.bank(2)
        self.assertEqual(disabled.byte(g.POWER+1), 12)


if __name__ == "__main__":
    unittest.main()
