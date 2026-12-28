"""Manual G1 scenes, including cold starts and byte-interrupted EEPROM writes."""
from __future__ import annotations

import unittest

import feature_catalog as c
from families import avr_dial, shoot_avr
from verify_dial_paths import Rotary
from verify_panel_ui import _image
from verify_trigger_contact import receive


class Banks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lamp = _image("ad200proii_mask")

    def stage(self, b, a, other):
        b.groups("remote", 30)
        unit = 8 if b.p["is_8ev"] else 6
        addr = b.p["pwr_arr"] + b.off
        if b.off:
            enabled = shoot_avr._GROUPS[b.d][0]
            b.r[enabled + 1] = int(other is not None)
        else:
            b.r[b.zones + 1] = 1 if other is not None else 2
        for i, value in enumerate((a, other)):
            if value is not None:
                desired = value * unit // 10
                b.r[addr + i] = desired - 2
                self.assertEqual(b.dial(i + b.off, False), desired)
        return addr

    def task(self, b, row, n=1):
        b.turn(b.heights - 4 + row, n)  # BANK / SAVE / LOAD precede the TX-only LINK row.
        self.assertFalse(b.idle())
        self.assertFalse(b.events or b.pulses)
        state = avr_dial.base(b.state)
        return b.r[state + 47]

    def boot(self, did, journal=None, enabled=True):
        b = Rotary(did, enabled, {} if journal is None else journal)
        if journal is None:
            b.edit(b.pin)
            b.storage("save")
        self.assertEqual(b.r[b.state], 16)
        self.assertFalse(b.pulses or b.events)
        return b

    def test_bank_to_shutter(self):
        for did in sorted(c.AVR):
            with self.subTest(device=did):
                b = self.boot(did)
                scenes = ((30, 50), (50, None), (30, 20))
                for slot, (level, other) in enumerate(scenes):
                    if slot:
                        self.task(b, 0)
                    self.stage(b, level, other)
                    self.assertEqual(self.task(b, 1), 1)
                    b.writes.clear()
                    self.assertEqual(self.task(b, 1), 1)
                    self.assertFalse(b.writes, "identical settings wore the bank")
                for slot, (level, other) in enumerate(scenes):
                    n = self.boot(did, b.journal, False)
                    p = self.stage(n, 10, 10)
                    if slot:
                        self.task(n, 0, slot)
                    n.writes.clear()
                    self.assertEqual(self.task(n, 2), 2)
                    self.assertFalse(n.writes)
                    self.assertEqual(n.r[p], n.r[n.p["disp_arr"] + n.off])
                    n.meter()
                    frames = n.snapshot()
                    self.assertIn(bytes([169, 10, 188, level]), frames)
                    self.assertIn(bytes([169, 11, 188, other or 255]), frames)
                    self.assertIn(bytes([169, 12, 188, 255]), frames)
                    pulses, release = n.edge()
                    self.assertEqual((pulses, release), ([], [b"\xd5\x09"]))
                    self.assertEqual(receive(self.lamp, frames, release, level, off_address=12),
                                     {30: 295, 50: 134}[level])
                    if other:
                        self.assertGreater(receive(self.lamp, frames, release, other, address=11), 0)
                b.storage("reset")
                n = Rotary(did, True, b.journal)
                p = self.stage(n, 10, 10)
                for i in range(3):
                    self.assertEqual(self.task(n, 2), 6)
                    self.assertEqual(n.r[p], 8 if n.p["is_8ev"] else 6)
                    self.task(n, 0)

    def test_interrupted_save(self):
        self.assertEqual(len({m + k for m in avr_dial.MARKER.values() for k in range(3)}), 36)
        for did in sorted(c.AVR):
            with self.subTest(device=did):
                b = self.boot(did)
                p = self.stage(b, 30, 20)
                initial = b.r[p:p+2]
                b.journal.update({(1, i): 120 + i for i in (6, 7, 62, 63)})
                self.task(b, 1)
                snapshots = [dict(b.journal)]
                b.writes.clear()

                def write(cpu):
                    b.write(cpu)
                    snapshots.append(dict(b.journal))

                b.u.stubs[b.e["ee_wr_fn"]] = write
                self.stage(b, 50, 40)
                updated = b.r[p:p+2]
                self.assertEqual(self.task(b, 1), 1)
                self.assertTrue(all(page == 1 and 17 <= address < 26 for page, address in b.writes))
                self.assertEqual(b.writes[0], (1, 17))
                self.assertEqual(b.writes[-1], (1, 17))
                # Each prefix is independently loaded by the normal boot routine.
                for i, content in enumerate(snapshots):
                    n = self.boot(did, content)
                    self.stage(n, 10, 10)
                    self.assertEqual(self.task(n, 2), 2)
                    self.assertEqual(n.r[p:p+2], updated if i + 1 == len(snapshots) else initial, i)
                for address in range(17, 26):
                    b.journal = dict(snapshots[-1])
                    b.journal[1, address] = b.journal.get((1, address), 255) ^ 1
                    self.stage(b, 10, 10)
                    self.assertEqual(self.task(b, 2), 2)
                    self.assertEqual(b.r[p:p+2], initial)
                b.journal = dict(snapshots[-1])
                b.u.stubs[b.e["ee_wr_fn"]] = lambda cpu: None
                self.stage(b, 10, 10)
                self.assertEqual(self.task(b, 1), 5)
                self.assertEqual(self.task(b, 2), 2)
                self.assertEqual(b.r[p:p+2], updated)

    def test_reject_unsafe_rows(self):
        for did in sorted(c.AVR):
            with self.subTest(device=did):
                b = self.boot(did)
                p = self.stage(b, 30, 50)
                self.assertEqual(self.task(b, 1), 1)
                self.stage(b, 10, 20)
                cases = [(b.zones, 0), (p, 3), (b.state + 2 + b.off, 1)]
                if not b.off:
                    cases += [(b.e["gr_ram"] + 1, 0), (b.b.local, 1)]
                for address, value in cases:
                    old = b.r[address]
                    b.r[address] = value
                    group = b.r[p:p+2]
                    b.writes.clear()
                    self.assertEqual(self.task(b, 1), 5)
                    self.assertEqual(self.task(b, 2), 6)
                    self.assertEqual(b.r[p:p+2], group)
                    self.assertFalse(b.writes)
                    b.r[address] = old
                # A stored low request must never be promoted into a
                # brighter request if LOW has since been switched off.
                b.r[b.state] |= 4
                self.stage(b, 90, 30)
                self.assertEqual(self.task(b, 1), 1)
                b.r[b.state] &= ~4
                self.stage(b, 20, 40)
                before = b.r[p:p+2]
                self.assertEqual(self.task(b, 2), 6)
                self.assertEqual(b.r[p:p+2], before)


if __name__ == "__main__":
    unittest.main()
