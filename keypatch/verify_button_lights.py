"""Run dial, SET, C.Fn display, periodic tasks and native A9 serialization."""
from __future__ import annotations

import unittest

import feature_catalog as c
from devices import load
from families import button_lights, x2t_panel, xpro2_panel
from verify_button_battery import ADC, BARS
from verify_module_control import Module
from verify_panel_ui import _Panel, F, R, SP
from verify_x2t_panel import _KEYS
from verify_xpro2_panel import INPUTS


class Dial(Module):
    def __init__(self, did, enabled=True, **options):
        super().__init__(did, led_mgr=enabled, **options)
        self.s = s = load(did).SPEC
        self.enabled = enabled
        self.set(self.link, 0)  # No module connection required
        if self.x2:
            self.ccw, self.cw, self.ok, self.menu = _KEYS[did][:4]
            panel = x2t_panel
            self.cur, self.fb = s.x2t_cursor_addr, s.x2t_fb_addr
            self.draw = panel.LAYOUTS[did][1]
            self.call(panel.ENTRIES["panel_boot"])
            self.call(self.menu)
        else:
            self.cw, self.ccw = INPUTS[did][:2]
            panel = xpro2_panel
            self.cur, self.fb = s.xpro_cfn_cur_addr, s.xpro_fb_addr
            self.ok = panel.SITES[did][0][0] - 96
            self.draw = panel.SITES[did][4][1]
            self.call(panel.ENTRIES["panel_boot"], R + 0x2400)
            self.set(self.cur - 2, 1)
        self.first = self.uc.mem_read(panel.HELPERS - 8, 1)[0]
        self.last = (12 if enabled else 4) + button_lights.SYNC_ROWS  # MODE LINK follows the lamps
        self.set(self.cur, 0)
        self.call(self.ccw)
        self.require(self.first + self.last, 0)
        self.task = button_lights.SERVICES[did][0]
        _, start, delay, stop, self.level, *_ = BARS[did]
        self.adc = ADC(self, start, delay, stop)
        self.adc.raw = 4095
        self.sent.clear()

    def require(self, index, edit):
        state = bytes(self.uc.mem_read(self.cur - 2, 3))
        if state != bytes([1, edit, index]):
            raise AssertionError((self.did, state.hex(), edit, index))

    def screen(self):
        size = 1280 if self.x2 else 2592
        self.uc.mem_write(self.fb, bytes(size))
        if self.direct:
            self.call(self.draw)
        else:
            self.step(self.draw)
        return bytes(self.uc.mem_read(self.fb, size))

    def step(self, site):
        _Panel.call(self, site, end=site + 4)
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError((self.did, hex(site), "stack"))

    def tick(self, n):
        for _ in range(n):
            self.step(self.task)

    def edit(self, row, turns=1, *, stay=False):
        if not 0 <= row <= self.last:
            raise ValueError(row)
        index = self.first + row
        pos = self.uc.mem_read(self.cur, 1)[0]
        self.require(pos, 0)
        for _ in range(abs(index - pos)):
            self.call(self.cw if pos < index else self.ccw)
        self.require(index, 0)
        self.call(self.ok)
        self.require(index, 1)
        for _ in range(abs(turns)):
            self.call(self.cw if turns > 0 else self.ccw)
        self.require(index, 1)
        if not stay:
            self.call(self.ok)
            self.require(index, 0)

    def frames(self):
        frames, self.sent = self.sent, []
        return [p.hex() for p in frames]


class Lighting(unittest.TestCase):
    def test_head_editor_to_both_receivers(self):
        from verify_lamp_master import LampRadio

        self.assertEqual(set(button_lights.SERVICES), c.BUTTON_MODULE)
        for did in sorted(c.BUTTON_MODULE):
            for enabled in (False, True):
                with self.subTest(board=did, program=enabled):
                    b = Dial(did, enabled)
                    original = b.uc.mem_read(b.lamp, b.cfg + 20 - b.lamp)
                    q = LampRadio("ad300proii")
                    b.edit(2)
                    base = b.screen()
                    b.edit(3, -1)
                    self.assertEqual(b.frames(), [])
                    b.edit(3)
                    on = b.frames()
                    self.assertEqual(on, ["a90ad301"])
                    b.edit(1)
                    b.edit(2, 30)
                    self.assertNotEqual(b.screen(), base)
                    self.assertEqual(b.frames(), [])
                    b.edit(3)
                    dim = b.frames()
                    self.assertEqual(dim, ["a90ad600", "a90ad137"])
                    b.edit(1)
                    b.edit(2, -1)
                    b.edit(3)
                    color = b.frames()
                    self.assertEqual(color, ["a90ad827"])
                    b.edit(0)
                    b.edit(2, 1)
                    b.edit(3)
                    other = b.frames()
                    self.assertEqual(other, ["a90bd828"])
                    b.edit(0, -1)
                    b.edit(1)
                    b.edit(3)
                    off = b.frames()
                    self.assertEqual(off, ["a90ad300"])
                    for radio in (0, 1):
                        for packet in [*on, *dim, *color, *other]:
                            q.send(bytes.fromhex(packet), radio)
                        self.assertEqual(q.tick(101), [("gpio", 1), ("set", 55, 11)])
                        q.send(bytes.fromhex(off[0]), radio)
                        q.tick(101, dark=True)
                    self.assertEqual(b.uc.mem_read(b.lamp, len(original)), original)
                    # The native row bounds remain in force without the
                    # standalone suite. No accidental wrap into its fields.
                    b.call(b.ccw)
                    b.require(b.first + 2, 0)
                    if not enabled:
                        b.call(b.cw)
                        for _ in range(button_lights.SYNC_ROWS + 1):
                            b.call(b.cw)
                        b.require(b.first + b.last, 0)
                        b.call(b.cw)
                        b.require(0, 0)
                        self.assertEqual(b.frames(), [])

    def test_color_limits_and_wrap(self):
        for did in sorted(c.BUTTON_MODULE):
            with self.subTest(board=did):
                b = Dial(did)
                b.edit(5, 2)
                for delta, n in ((-22, 18), (-1, 100), (1, 18)):
                    b.edit(6, delta)
                    b.edit(7)
                    self.assertEqual(b.frames(), [f"a90ad8{n:02x}"])

    def test_steps_and_interruptions(self):
        for did in sorted(c.BUTTON_MODULE):
            with self.subTest(board=did):
                b = Dial(did)
                b.edit(11)  # empty
                b.edit(6)
                b.edit(10)  # A on
                b.edit(8)
                b.edit(5)
                b.edit(9)
                b.edit(10)  # A dim 25
                b.edit(8)
                b.edit(4, -1)
                b.edit(5)
                b.edit(10)  # 9 CCT 4000
                b.edit(8)
                b.edit(4)
                b.edit(5)
                b.edit(10)  # A off
                b.edit(7, -1)
                self.assertEqual(b.frames(), [])
                b.edit(11, stay=True)
                self.assertEqual(b.frames(), ["a90ad301"])
                running = b.screen()
                for delay, packet in ((100, "a90ad119"), (200, "a909d828"), (200, "a90ad300")):
                    b.tick(delay - 1)
                    self.assertEqual(b.frames(), [])
                    b.tick(1)
                    self.assertEqual(b.frames(), [packet])
                self.assertGreater(b.adc.count, 0)
                self.assertEqual(b.uc.mem_read(R + b.level, 1)[0], 4)
                self.assertNotEqual(b.screen(), running)
                b.tick(101)
                self.assertEqual(b.frames(), [])
                for stop in ("dial", "set", "exit"):
                    b.call(b.cw)
                    self.assertEqual(b.frames(), ["a90ad301"])
                    if stop == "dial":
                        b.call(b.ccw)
                    elif stop == "set":
                        b.call(b.ok)
                    else:
                        b.set(b.cur - 2, 0)
                    b.tick(101)
                    self.assertEqual(b.frames(), [])
                    if stop == "set":
                        b.call(b.ok)
                    elif stop == "exit":
                        b.set(b.cur - 2, 1)
                    b.require(b.first + 11, 1)
                b.call(b.ok)
                b.edit(8, -2)
                b.edit(10, -1)  # gap before step 3
                b.edit(11, stay=True)
                b.tick(210)
                self.assertEqual(b.frames(), [])

    def test_minimal_build_and_manual_limits(self):
        for did in sorted(c.BUTTON_MODULE):
            with self.subTest(board=did):
                b = Dial(did, native_ttl=False, min_power="256", overdrive_level="off",
                         usb_trigger=False, anti_replay=False)
                b.edit(0, -1)
                b.edit(1)
                b.edit(2, -16)
                b.edit(3)
                last = "f" if b.x2 else "e"
                self.assertEqual(b.frames(), ["a90" + last + "d600", "a90" + last + "d164"])
                b.edit(2)
                b.edit(3)
                self.assertEqual(b.frames(), ["a90" + last + "d600", "a90" + last + "d10a"])
                b.edit(4, 6)
                b.edit(5, -1)
                b.edit(6, -23)
                b.edit(7)
                self.assertEqual(b.frames(), ["a900d864"])
                b.edit(6)
                b.edit(7)
                self.assertEqual(b.frames(), ["a900d812"])
                b.edit(5, -1)
                b.edit(6, -24)
                b.edit(7)
                self.assertEqual(b.frames(), ["a900d101"])


if __name__ == "__main__":
    unittest.main()
