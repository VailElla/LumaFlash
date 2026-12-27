"""Restart 350 panels with only their virtual nonvolatile storage retained."""

from __future__ import annotations

import unittest

import feature_catalog as c
from verify_panel_ui import F, R, R0, R1, _image
from verify_saved_panels import Page
from verify_segment_panel import panel
from verify_segment_shoe import Segment
from verify_trigger_contact import receive

# Background save, cold reader, byte program, dirty byte and A9 foreground.
EEPROM = {
    "tt350c": (0xBA34, 0xAA80, 0x5C7C, 0xB2, 0xB4E0),
    "tt350f": (0xB54C, 0xA4E8, 0x56B0, 0xC4, 0xAD24),
    "tt350n": (0xAE10, 0x9F7C, 0x5274, 0xAE, 0xAA14),
    "tt350o": (0xB2E0, 0xA800, 0x5908, 0xB8, 0xB018),
    "tt350s": (0xB488, 0xA64C, 0x5950, 0xBE, 0xAEE8),
    "v350c":  (0xBBA4, 0xABF4, 0x5CFC, 0xD0, 0xB650),
    "v350f":  (0xB698, 0xA634, 0x5704, 0x1C0, 0xAE70),
    "v350n":  (0xAFA0, 0xA108, 0x52E8, 0xB2, 0xABA4),
    "v350o":  (0xB458, 0xA97C, 0x5958, 0xBA, 0xB190),
    "v350s":  (0xB640, 0xA810, 0x59F8, 0xBA, 0xB0A0),
}


class Bytes:
    base = F + 0x80000

    def __init__(self, b, data):
        self.u = b.u
        self.events = []
        self.tick, self.boot, write, flag, _ = EEPROM[b.d]
        self.pending = R + flag
        self.u.mem_write(self.base, data if data is not None else b"\xff" * 256)
        b.q.hook(write, self.program)

    def program(self, u, *_):
        offset = u.reg_read(R0)
        if offset >= 256:
            raise AssertionError("Unexpected EEPROM write")
        self.events.append(offset)
        u.mem_write(self.base + offset, bytes([u.reg_read(R1) & 255]))
        Page.done(u)

    def snapshot(self):
        return bytes(self.u.mem_read(self.base, 256))


class Saved(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lamp = _image("ad200proii_mask")

    def boot(self, did, data=None, build=63):
        b = Segment(did, build, contact=False)
        q = b.q
        spec = q.m.SPEC
        for addr in (spec.write_reg, spec.write_cmd, spec.delay_us):
            q.hook(addr, q.skip)
        store = Page(b.u, did, data) if q.p else Bytes(b, data)
        # Do not inherit manual mode from the shoe test fixture.
        q.set(b.mode, 0)
        q.call(store.boot)
        if q.p:
            self.assertEqual(store.events, ["erase", *range(0, 52, 4)])
            if data is None:
                self.assertEqual(b.u.mem_read(b.power, 4), b"\x2a" * 4)
                self.assertEqual(b.u.mem_read(b.enable, 4), b"\x01\x00\x00\x00")
            else:
                self.assertEqual(q.byte(q.e._ZOOM_INDEX), 4)
        else:
            self.assertEqual(bool(store.events), data is None)
        self.assertFalse(b.pulses or b.commands)
        return b, store

    def change(self, b, store, local, level, group):
        q = b.q
        b.pulses.clear()
        b.commands.clear()
        q.set(b.mode, 1)
        b.prepare("both" if local else "remote", 70)
        # Supply the mode and selected rows. Turn each dial one detent
        # from the next brighter stop using the retained menu preference.
        for i, target in enumerate((level, group)):
            ui = target * (8 if q.c else 6) // 10
            self.assertEqual(q.dial(i, ui - 2, q.byte(panel.RAM)), (ui, 0))
        store.events.clear()
        q.set(store.pending, 1)
        q.call(store.tick)
        self.assertTrue(store.events)
        return store.snapshot()

    def output(self, b, local, level, group):
        q = b.q
        self.assertEqual(q.byte(panel.RAM), 16)
        self.assertEqual((q.byte(b.role), q.byte(b.mode)), (3, 1))
        for i, target in enumerate((level, group)):
            self.assertEqual(q.byte(b.power + i), target * (8 if q.c else 6) // 10)
        if b.calc:
            q.call(b.calc)
        for _ in range(8):
            q.call(0xB0E0 if q.p else EEPROM[b.d][-1])
        # C panels share row zero with group A. Use B with the head off.
        address = 11 if q.c and not local else 10
        remote = level if q.c and local else group
        self.assertEqual(
            [p[1::2] for p in b.frames if p[2] == 0xBC],
            [bytes([a, remote if a == address else 255]) for a in range(10, 13)],
        )
        pulses, release = b.edge()
        self.assertEqual(pulses, [{30: 159, 50: 80}[level], 0] if local else [])
        self.assertEqual(release, [b"\xd5\x09"])
        width = receive(self.lamp, b.frames, release, remote, address)
        self.assertEqual(width, {30: 295, 50: 134}[remote])

    def test_restart_and_replace(self):
        self.assertEqual(set(EEPROM) | {"tt350p"}, c.COMPACT)
        for did in sorted(c.COMPACT):
            with self.subTest(device=did):
                b, store = self.boot(did)
                b.q.edit(b.row, "inc")
                for state in ((True, 30, 50), (False, 50, 30), (True, 50, 30)):
                    b, store = self.boot(did, self.change(b, store, *state))
                    self.output(b, *state)

    def test_page_wrap(self):
        b, store = self.boot("tt350p")
        b.q.edit(b.row, "inc")
        for i in range(1, 22):
            state = (True, 30, 50) if i % 2 else (False, 50, 30)
            data = self.change(b, store, *state)
            offset = 100 * (i % 20)
            expected = list(range(offset, offset + 52, 4))
            self.assertEqual(store.events, expected if offset else ["erase", *expected])
            store.save()
            self.assertEqual(store.events, [])
            self.assertEqual(store.snapshot(), data)
            if i >= 19:
                self.output(self.boot(b.d, data)[0], *state)

    def test_default_record(self):
        for mask in range(256):
            if mask & 3 not in (0, 3) or (mask > 63 and not mask & 16):
                continue
            with self.subTest(build=mask):
                b, store = self.boot("tt350p", build=mask)
                n, _ = self.boot(b.d, store.snapshot(), mask)
                self.assertEqual(n.q.byte(n.power), 42)
                self.assertEqual(n.q.byte(n.enable), 1)


if __name__ == "__main__":
    unittest.main()
