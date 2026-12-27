"""Replay G1 current settings, foreground delay and a cold shoe release."""

from __future__ import annotations

import unittest

import feature_catalog as c
from families import avr_shoe, shoot_avr
from verify_avr_shoe import Lamp
from verify_panel_ui import _image
from verify_trigger_contact import receive

# Application reader, background save and its native 16-bit countdown.
STORE = {
    "ad360iic": (0x6544, 0x6A7C, 0x3197),
    "ad360iin": (0x50CA, 0x55C8, 0x3052),
    "tt685c":   (0x7146, 0x7672, 0x3349),
    "tt685f":   (0x62FC, 0x688E, 0x2E17),
    "tt685n":   (0x5EB2, 0x63B0, 0x30B6),
    "tt685o":   (0x601A, 0x65AC, 0x2D54),
    "tt685s":   (0x60AC, 0x6626, 0x2D58),
    "v860iic":  (0x71AA, 0x76D6, 0x3348),
    "v860iif":  (0x63BC, 0x694E, 0x3018),
    "v860iin":  (0x5F16, 0x6414, 0x30B5),
    "v860iio":  (0x60CE, 0x6660, 0x2F55),
    "v860iis":  (0x615E, 0x66D8, 0x2F59),
}


class Saved(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lamp = _image("ad200proii_mask")

    def boot(self, did, journal=None):
        b = Lamp(did, contact=False)
        if journal is not None:
            b.journal = journal.copy()
        b.run(STORE[did][0], budget=30000)
        self.assertEqual(bool(b.writes), journal is None)
        self.assertEqual(b.u.sp, 0x3FFF)
        self.assertEqual([b.journal[0, i] for i in (0, 1)], [0x3C, 0x5A])
        self.assertEqual(b.r[avr_shoe.SHOT[did]], 0)
        self.assertFalse(b.events or b.pulses)
        b.attach()
        return b

    def commit(self, b, first):
        _, save, timer = STORE[b.d]
        # The keypad calls this scheduler on activity. The separate
        # preference record writes immediately, group values only at zero.
        b.run(save - 48)
        self.assertEqual(b.r[timer:timer + 2], (600).to_bytes(2, "little"))
        b.writes.clear()
        for _ in range(599):
            b.run(save)
        self.assertEqual(b.r[timer:timer + 2], b"\x01\x00")
        self.assertEqual(b.writes, [(1, 4), (1, 5)] if first else [])
        before = self.boot(b.d, b.journal)
        self.assertEqual(before.r[b.state], 16)
        self.assertEqual(before.r[b.role], 0 if first else 3)
        b.writes.clear()
        b.run(save, budget=30000)
        self.assertEqual(b.r[timer:timer + 2], b"\0\0")
        self.assertTrue(b.writes and all(page == 0 for page, _ in b.writes))
        b.writes.clear()
        b.run(save)
        self.assertEqual(b.writes, [])
        return self.boot(b.d, b.journal)

    def exercise(self, did):
        b = self.boot(did)
        self.assertEqual(b.edit(b.pin), 16)
        for i, (local, level, remote) in enumerate(
            ((True, 30, 50), (False, 30, 30), (True, 50, 30))
        ):
            b.groups("both" if local else "remote", level)
            # C shares the first manual row. On the other mounts the
            # head and A deliberately have different values.
            if not b.off and local:
                remote = level
            unit = 8 if b.p["is_8ev"] else 6
            a = b.p["pwr_arr"] + b.off
            b.r[a] = remote * unit // 10 - 2
            self.assertEqual(b.dial(b.off, False), remote * unit // 10)
            n = self.commit(b, i == 0)
            self.assertEqual(n.r[n.state], 16)
            self.assertEqual((n.r[n.role], n.r[n.mode]), (3, 1))
            self.assertEqual(n.r[a], remote * unit // 10)
            if n.off:
                enable, modes, _ = shoot_avr._GROUPS[did]
                self.assertEqual(n.r[enable - 1], int(local))
                self.assertEqual(n.r[modes], 1)
                self.assertEqual(n.r[a - 1], level * unit // 10)
            n.meter()
            packets = n.snapshot()
            self.assertEqual(n.r[avr_shoe.SHOT[did]], 0)
            pulses, release = n.edge()
            widths = {30: 370, 50: 168} if did.startswith("ad360") else {30: 220, 50: 95}
            self.assertEqual(pulses, [widths[level]] if local else [])
            self.assertEqual(release, [b"\xd5\x09"])
            self.assertEqual(receive(self.lamp, packets, release, remote), {30: 295, 50: 134}[remote])
            n.tick()
            n.r[avr_shoe.SHOT[did]] = 8
            self.assertEqual(n.edge(), ([], []))

    def test_reboot(self):
        self.assertEqual(set(STORE), c.AVR)
        for did in sorted(STORE):
            with self.subTest(device=did):
                self.exercise(did)


if __name__ == "__main__":
    unittest.main()
