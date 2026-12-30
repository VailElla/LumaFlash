"""Turn the native C.Fn dial and replay captured foreground packets at the receivers."""
from __future__ import annotations

import hashlib
from pathlib import Path
import unittest

import feature_catalog as c
from families import avr_dial, avr_dial_code, avr_shoe, g1_fri as v
from verify_avr_shoe import Lamp
from verify_saved_avr import STORE
from verify_lamp_master import LampRadio
from verify_manual_receive import paths
from verify_panel_ui import _image
from verify_zoom import checked, read_targets


class Rotary(Lamp):
    def __init__(self, did, enabled, journal=None, *, secure=True):
        super().__init__(did, (63 if secure else 47) | (avr_dial.PROGRAM if enabled else 0), contact=False)
        if journal is not None:
            self.journal = dict(journal)
            self.run(STORE[did][0], budget=30000)
            self.attach()
        self.enabled = enabled
        self.site, _, self.menu, self.editing, self.channel = avr_dial.BOARDS[did]
        self.cursor = self.e["cfn_sel_ram"]
        self.top = self.first + len(self.options)
        self.heights = 17 if enabled else 9
        self.cw = self.e["cfn_up_wrap"] - 14
        self.ccw = self.e["cfn_dn_wrap"] - 16
        self.r[self.e["wireless_ram"]] = 3
        self.r[self.e["gr_ram"] + 8] = 1
        # Native menu entry resets the edit flag. The same SET branch
        # toggles it for both the original and the new fields.
        opening = v._avr_ldi(24, 1) + v._avr_sts(self.menu, 24) + v._avr_sts(self.editing, 1)
        self.set_key = self.image.index(
            v._avr_lds(24, self.menu) + v._avr_cpi(24, 1) + b"\x29\xf4"
            + v._avr_lds(25, self.editing) + v._avr_eor(24, 25) + v._avr_sts(self.editing, 24)
        )
        start = self.image.index(opening)
        self.run(start, start + len(opening))
        self.run(self.ccw)
        if self.r[self.cursor] != self.top + self.heights - 1:
            raise AssertionError("unexpected Fn wrap")
        self.run(self.cw)
        if self.r[self.cursor]:
            raise AssertionError("next after the final row must return to the native menu")
        self.run(self.ccw)

    def select(self, row):
        if not -self.top <= row < self.heights:
            raise AssertionError(row)
        target = self.top + row
        if self.r[self.cursor] == target and self.r[self.editing]:
            return
        if self.r[self.editing]:
            self.run(self.set_key, self.set_key + 18)
        diff = target - self.r[self.cursor]
        for _ in range(abs(diff)):
            self.run(self.cw if diff > 0 else self.ccw)
        self.run(self.set_key, self.set_key + 18)
        if self.r[self.cursor] != target or self.r[self.editing] != 1:
            raise AssertionError((self.d, target, self.r[self.cursor], self.r[self.editing]))

    def turn(self, row, amount=1):
        self.select(row)
        for _ in range(abs(amount)):
            self.run(self.cw if amount > 0 else self.ccw, budget=12000)
        if self.events:
            raise AssertionError(("unexpected send during edit", self.events))

    def screen(self):
        return self.page(self.r[self.cursor])

    def idle(self, n=1):
        for _ in range(n):
            self.run(self.site, self.site + 4, budget=30000)
        if self.u.sp != 0x3FFF or self.u.regs[1]:
            raise AssertionError("G1 call conventions not preserved")
        packets = [bytes(x).hex() for x in self.events]
        self.events.clear()
        return packets

    def guards(self):
        return ((self.menu, 0), (self.editing, 0), (self.e["wireless_ram"], 2),
                (self.e["gr_ram"] + 8, 2), (avr_shoe.SHOT[self.d], 8),
                (self.state + avr_shoe.COOLDOWN, 1), (avr_shoe.BOARDS[self.d].busy, 1),
                (self.channel, 5), (self.s["id_addr"], 15))


class Addressed(unittest.TestCase):
    def test_source(self):
        folder = Path(__file__).resolve().parents[1] / "devices/tt685c/controls"
        src = b"".join((folder / f).read_bytes()
                       for f in ("dial.c", "scenes.h", "../../shared/dial_menu.h", "../../shared/lamp_sequence.h"))
        self.assertEqual(hashlib.sha256(src).hexdigest(), avr_dial_code.SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(avr_dial_code.CODE).hexdigest(), avr_dial_code.SHA256)
        self.assertEqual(set(avr_dial.BOARDS), c.AVR)

    def check_head(self, b):
        turn, idle = b.turn, b.idle
        b.select(2)
        before = b.screen()
        turn(2)
        self.assertNotEqual(before, b.screen())
        self.assertFalse(idle(3))
        turn(3, -1)
        self.assertFalse(idle(2))
        turn(3)
        on = idle()
        self.assertEqual(on, ["a90ad301"])
        turn(1)
        turn(2, 5)
        turn(3)
        mode = idle()
        self.assertEqual(mode, ["a90ad600"])
        level = idle()
        self.assertEqual(level, ["a90ad137"])
        turn(1)
        turn(2, -3)
        turn(3)
        color = idle()
        self.assertEqual(color, ["a90ad827"])
        turn(0)
        turn(2)
        turn(3)
        other = idle()
        self.assertEqual(other, ["a90bd828"])
        # D8 is an absolute target. The receiver applies its own limits.
        for delta, kelvin in ((-22, 18), (-1, 100), (1, 18)):
            turn(2, delta)
            turn(3)
            self.assertEqual(idle(), [f"a90bd8{kelvin:02x}"])
        turn(0, -1)
        turn(1, 1 if b.d in c.TRIGGERS else 2)
        turn(3)
        off = idle()
        self.assertEqual(off, ["a90ad300"])
        lamp = LampRadio("ad300proii")
        for radio in (0, 1):
            for packet in on + mode + level + color + other:
                lamp.send(bytes.fromhex(packet), radio)
            self.assertEqual(lamp.tick(101), [("gpio", 1), ("set", 55, 11)])
            lamp.send(bytes.fromhex(off[0]), radio)
            self.assertEqual(lamp.tick(101, dark=True), [("off",)])
        self.assertFalse(idle(8))

    def check_zoom(self, b):
        turn, idle = b.turn, b.idle
        turn(1, -1)
        receivers = list(paths("tt350s", _image("tt350s")))
        self.assertTrue(receivers)
        for rx in receivers:
            rx.send(10, 0xB1, 1)
            rx.send(10, 0xBC, 30)
        for mm in c.ZOOM_STOPS[1:] + (0,):
            turn(2)
            self.assertFalse(idle())
            turn(3)
            packets = idle()
            self.assertEqual(packets, [f"a90ab2{mm:02x}"])
            for rx in receivers:
                power = rx.read(rx.power)
                self.assertGreater(power, 0)
                rx.send(*bytes.fromhex(packets[0])[1:])
                checked(rx, mm)
                self.assertEqual(rx.read(rx.power), power)
        turn(0)
        turn(2, -1)
        turn(3)
        packets = idle()
        self.assertEqual(packets, ["a90bb2c8"])
        for rx in receivers:
            target = read_targets(rx)
            rx.send(*bytes.fromhex(packets[0])[1:])
            self.assertEqual(read_targets(rx), target)
        turn(0, len(c.HEAD_ROWS[b.d]) - 1)
        turn(3)
        self.assertEqual(idle(), ["a90ab2c8"])

    def check_program(self, b):
        turn, idle = b.turn, b.idle
        # Walk every independent address through each board's native sender.
        turn(4, -1)
        for address in "9abcdef0123456789":
            turn(7)
            self.assertEqual(idle(), [f"a90{address}d300"])
            turn(4)
        turn(6)
        turn(7)
        self.assertEqual(idle(), ["a90ad301"])
        turn(10)
        for edits in (((5, 1), (6, 1)), ((4, 1), (5, 1), (9, 1)), ((4, -1), (5, 1))):
            turn(8)
            for row, delta in edits:
                turn(row, delta)
            turn(10)
        self.assertFalse(idle(6))
        turn(11)
        self.assertEqual(idle(), ["a90ad301"])
        for delay, packet in ((100, "a90ad133"), (100, "a90bd82a"), (200, "a90ad300")):
            self.assertFalse(idle(delay - 1))
            self.assertEqual(idle(), [packet])
        self.assertFalse(idle(101))
        for stop in (1, -1):
            turn(11)
            self.assertEqual(idle(), ["a90ad301"])
            turn(11, stop)
            self.assertFalse(idle(110))
        turn(8, -1)
        turn(10, -1)
        turn(11)
        self.assertFalse(idle(110))
        turn(10)
        turn(11)
        self.assertEqual(idle(), ["a90ad301"])

    def test_flash_dial(self):
        for did in sorted(c.AVR):
            for enabled in (False, True):
                with self.subTest(device=did, steps=enabled):
                    b = Rotary(did, enabled)
                    levels = b.p["pwr_arr"]
                    b.r[levels:levels+6] = bytes(range(30, 36))
                    self.check_head(b)
                    self.check_zoom(b)
                    self.assertEqual(b.r[levels:levels+6], bytes(range(30, 36)))
                    if enabled:
                        self.check_program(b)
                        b.storage("load")
                        self.assertFalse(b.idle(101))
                        b.turn(11)
                        self.assertFalse(b.idle(110))

    def test_cancel_before_send(self):
        for did in sorted(c.AVR):
            b = Rotary(did, True)
            b.turn(2)
            for addr, value in b.guards():
                with self.subTest(device=did, address=hex(addr)):
                    b.turn(3)
                    previous = b.r[addr]
                    self.assertNotEqual(value, previous)
                    b.r[addr] = value
                    self.assertFalse(b.idle())
                    b.r[addr] = previous
                    self.assertFalse(b.idle(5))
                    b.turn(3)
                    self.assertEqual(b.idle(), ["a90ad301"])


if __name__ == "__main__":
    unittest.main()
