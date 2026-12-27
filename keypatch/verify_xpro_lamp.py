"""Operate the first XPro lamp key and deliver its actual radio packets.

Use both the five- and sixteen-group banks. Master start is deferred on
some heads, so the final output is observed past the expiry of that timer.
"""
from __future__ import annotations

import unittest

import feature_catalog as c
from devices import load
from families.xpro_panel import LAMP
from verify_button_channel import DIAL
from verify_lamp_master import LampRadio, OFF, ON
from verify_lamp_properties import LEVELS, receivers
from verify_panel_ui import R, SP
from verify_xpro_panel import Bench

# Lamp button, highlighted row, short-packet radio driver.
BUTTON = {
    "xproc": (0xA260, 0x02F, 0xE220),
    "xprof": (0x9B68, 0x025, 0xC1C0),
    "xpron": (0x9D7C, 0x01F, 0xC5F0),
    "xproo": (0x9F8C, 0x01D, 0xBF68),
    "xprop": (0x9F8C, 0x121, 0xC4D0),
    "xpros": (0x9CE4, 0x021, 0xC1A0),
}
MASTER = 0xFF


class Remote(Bench):
    def __init__(self, did, extended=False, **kwargs):
        super().__init__(did, **kwargs)
        self.task = DIAL[did][-1]
        self.button, cursor, send = BUTTON[did]
        self.cursor = R + cursor
        self.uc.mem_map(0x50000000, 0x10000)
        self.hook(load(did).SPEC.delay_us, self.skip)
        self.hook(send, self.short)
        self.set(self.sb + 5, int(extended))

    def short(self, u, *_):
        self.frames.append(tuple(u.mem_read(self.word(self.prop + 20), 2)))
        self.skip(u)

    def action(self, row=None):
        self.frames.clear()
        if row is not None:
            self.set(self.cursor, row)
            self.call(self.button)
        self.call(self.task)
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError("Unbalanced periodic apply")
        return [bytes(f) for f in self.frames]


def lamp(row, on):
    return bytes((0xA9, row, 0xD3, int(on)))


class RadioOutput(unittest.TestCase):
    def test_key_and_periodic_apply(self):
        self.assertEqual(set(BUTTON), c.XPRO)
        for did in BUTTON:
            for extended, rows in ((False, range(10, 15)), (True, range(16))):
                with self.subTest(device=did, extended=extended):
                    q = Remote(did, extended)
                    mirror = R + LAMP[did][-1]
                    self.assertEqual(q.action(), [])
                    self.assertEqual(q.action(MASTER), [ON, *(lamp(k, True) for k in rows)])
                    for k in rows:
                        self.assertEqual(q.action(k), [lamp(k, False)])
                        self.assertEqual(q.action(), [])
                        self.assertEqual(q.action(k), [lamp(k, True)])
                    dark = {rows[0], 10, rows[-1]}
                    for k in sorted(dark):
                        self.assertEqual(q.action(k), [lamp(k, False)])
                    before = bytes(q.uc.mem_read(q.sb + 28, 16))
                    self.assertEqual(q.action(MASTER), [OFF])
                    self.assertEqual(q.action(), [])
                    self.assertEqual(q.action(MASTER), [ON, *(lamp(k, k not in dark) for k in rows)])
                    self.assertEqual(q.action(), [])
                    self.assertEqual(q.uc.mem_read(q.sb + 28, 16), before)
                    self.assertEqual(q.uc.mem_read(mirror, 16), before)

    def test_group_control_and_deferred_output(self):
        for did in BUTTON:
            for radio in (0, 1):
                with self.subTest(device=did, radio=radio):
                    q = Remote(did, linear=bool(radio))
                    light = LampRadio("ad300proii")
                    head = list(receivers("ad200proii_mask"))[radio]
                    switch = R + LEVELS[head.device][1]

                    def deliver(row):
                        for frame in q.action(row):
                            light.send(frame, radio)
                            if frame[0] == 0xA9:
                                head.send(*frame[1:])

                    deliver(MASTER)
                    self.assertEqual(head.read(switch), 1)
                    self.assertNotEqual(light.tick(101), [("off",)])
                    for k in (10, 11, 11):
                        deliver(k)
                        self.assertEqual(head.read(switch), 0)
                        light.tick(101, dark=True)
                    deliver(MASTER)
                    light.tick(101, dark=True)
                    deliver(MASTER)
                    light.tick(101, dark=True)
                    self.assertEqual(head.read(switch), 0)
                    deliver(10)
                    self.assertEqual(head.read(switch), 1)
                    self.assertNotEqual(light.tick(), [("off",)])


if __name__ == "__main__":
    unittest.main()
