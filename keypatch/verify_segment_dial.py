"""350 C.Fn entry, SET, both detents, segment RAM, settings poll and A9/D5."""
from __future__ import annotations

import unittest

import feature_catalog as c
import verify_dial_paths as rotary
from families import segment_dial as dial, segment_panel as panel
from verify_saved_panels import Page
from verify_saved_segments import Bytes, EEPROM
from verify_segment_shoe import Segment
from verify_panel_ui import F, R, SP, _image, _original
from verify_trigger_contact import receive

# C.Fn entry, SET, CW, CCW and first display byte. Start before native
# navigation, including the edit flag and its wrap in both directions.
KEYS = {
    "tt350f": (0x3CBC, 0xBC60, 0x86E0, 0x45A8, 0x468),
    "tt350n": (0x3ADC, 0xB614, 0x811C, 0x4214, 0x418),
    "tt350o": (0x3F88, 0xB9E4, 0x8A0C, 0x47F4, 0x2F4),
    "tt350p": (0x3B48, 0xBDA0, 0x8B3C, 0x4690, 0x48C),
    "tt350s": (0x3DE4, 0xBC8C, 0x888C, 0x48B8, 0x30C),
    "v350f":  (0x3D48, 0xBDAC, 0x8734, 0x4618, 0x418),
    "v350n":  (0x3B70, 0xB798, 0x819C, 0x4298, 0x420),
    "v350o":  (0x4010, 0xBB5C, 0x8A68, 0x4860, 0x2FC),
    "v350s":  (0x3EC4, 0xBE44, 0x8944, 0x4970, 0x318),
    "tt350c": (0x4014, 0xC25C, 0x8B68, 0x4B1C, 0x304),
    "v350c":  (0x40B4, 0xC3CC, 0x8BF8, 0x4BA8, 0x30C),
}


class PowerDial(unittest.TestCase):
    """Run the detent through its full return, including the shared epilogue."""

    def test_other_dial_positions(self):
        from verify_saved_segments import Saved

        # A switch can enter the middle of an apparently unused block.
        # Exercise both physical entry points with the same initial panel
        # state in the reference and in every LOW/OD combination.
        def turn(b, initial, key, cursor, value):
            q = b.q
            first = b.mode - (11 if q.c else 10)
            b.u.mem_write(R, initial)
            q.set(b.mode+6, cursor)
            q.set(b.mode+1, value)
            q.set(first, value)
            q.set(first+1, value)
            q.call(key)
            self.assertEqual(b.u.reg_read(SP), q.stack)
            return bytes(b.u.mem_read(first, 99))

        for did, (_, _, cw, ccw, _) in KEYS.items():
            stock, _ = Saved().boot(did, build=0)
            stock.q.set(stock.mode, 1)
            stock.prepare("remote", 30)
            initial = bytes(stock.u.mem_read(R, 0x1000))
            stock.u.mem_write(stock.q.m.DEVICE["base"], stock.q.panel.payload(_original(did)))
            stock.u.ctl_flush_tb()
            cases = {
                (key, cursor, value): turn(stock, initial, key, cursor, value)
                for key in (cw, ccw) for cursor in range(1, 12)
                for value in (0, 1, 3, 17, 20, 23, 25, 50, 80, 90, 99)
            }
            for build in (0, 4, 8, 63):
                with self.subTest(device=did, build=build):
                    b, _ = Saved().boot(did, build=build)
                    for args, expected in cases.items():
                        self.assertEqual(turn(b, initial, *args), expected, (did, build, args))

    def test_dial_returns_to_refresh(self):
        from verify_saved_segments import Saved

        self.assertEqual(set(KEYS), c.COMPACT)
        for did, (_, _, cw, ccw, _) in KEYS.items():
            for build, flags in ((0, 0), (4, 0), (8, 0), (8, 8), (12, 4), (63, 12)):
                b, _ = Saved().boot(did, build=build)
                q = b.q
                first = 0 if q.c else 1
                width = 8 if q.c else 6
                last = 30 if flags & 4 else 21
                for group in (None, first, first+1, first+2):
                    with self.subTest(device=did, build=build, flags=flags, group=group):
                        q.set(b.mode, 1)
                        b.prepare("local" if group is None else "remote", 30)
                        at = group or 0
                        q.set(q.index + (2 if q.c else 3), at)
                        q.set(panel.RAM, flags)
                        q.set(b.groups+at, 1)
                        if not q.c:
                            q.set(b.enable+at, 1)
                        # The C layout uses 0, 2 and 5 eighths for manual
                        # thirds. Its FEC editor has a different middle stop.
                        levels = bytearray(b.u.mem_read(b.power, 4))
                        for key, steps in ((cw, range(8, -1, -1)), (ccw, range(1, last+1)),
                                           (cw, range(last-1, -1, -1))):
                            for step in steps:
                                q.call(key)
                                self.assertEqual(q.uc.reg_read(SP), q.stack)
                                levels[at] = step * width // 3
                                self.assertEqual(b.u.mem_read(b.power, 4), levels)
                        self.assertFalse(b.pulses or b.commands)


class Dial(Segment):
    def __init__(self, d, value=63, data=None):
        super().__init__(d, value, contact=False)
        q = self.q
        for fn in (q.m.SPEC.write_reg, q.m.SPEC.write_cmd, q.m.SPEC.delay_us):
            q.hook(fn, q.skip)
        self.store = p = Page(self.u, d, data) if q.p else Bytes(self, data)
        self.u.mem_write(dial.WORK, b"\xb7" * 80)
        q.call(p.boot)
        self.boot = p.events[:]
        p.events.clear()
        q.set(self.mode, 1)
        self.prepare("remote" if q.c else "both", 30)
        self.frames.clear()
        self.top = self.row + 1
        self.length = 15 if value & 256 else 7
        enter, self.press, self.cw, self.ccw, fb = KEYS[d]
        self.fb = R + fb
        q.call(enter)
        if q.byte(q.index - 2) != 1 or q.byte(q.index - 1) or q.byte(q.index):
            raise AssertionError(("C.Fn", d, self.u.mem_read(q.index-2, 3)))
        q.call(self.ccw)
        if q.byte(q.index) != self.top + self.length - 1:
            raise AssertionError(("last", d, q.byte(q.index)))
        q.call(self.cw)
        if q.byte(q.index) != 0:
            raise AssertionError(("first", d, q.byte(q.index)))

    def select(self, row):
        if not 0 <= row < self.length:
            raise AssertionError(row)
        q = self.q
        delta = self.top + row - q.byte(q.index)
        if q.byte(q.index - 1):
            if not delta:
                return
            q.call(self.press)
        # O hides native row 1 on this page.
        for _ in range(abs(delta) - int(self.d.endswith("o") and not q.byte(q.index))):
            q.call(self.cw if delta > 0 else self.ccw)
        q.call(self.press)
        if q.byte(q.index-1) != 1 or q.byte(q.index) != self.top + row:
            raise AssertionError(("SET", self.d, row, q.byte(q.index)))

    def turn(self, row, amount=1):
        self.select(row)
        for _ in range(abs(amount)):
            self.q.call(self.cw if amount > 0 else self.ccw)
        if self.frames or self.commands or self.pulses:
            raise AssertionError("Unexpected output while editing")

    def screen(self, blink=1):
        self.u.mem_write(self.fb, bytes(10))
        self.q.set(self.q.field("blink")+1, blink)
        self.q.call(self.q.ops["render"] - 14)
        return bytes(self.u.mem_read(self.fb, 10))

    def idle(self, n=1):
        for _ in range(n):
            self.q.call(self.store.tick)
        frames = [p.hex() for p in self.frames]
        self.frames.clear()
        return frames


class Controls(unittest.TestCase):
    def test_editor(self):
        self.assertEqual(set(KEYS), c.SEGMENT_DIAL)
        self.assertEqual(set(dial.BOARDS), c.SEGMENT_DIAL)
        for d in KEYS:
            for value in (0, 63, 319):
                with self.subTest(device=d, value=value):
                    b = Dial(d, value)
                    power = b.u.mem_read(b.power, 8)
                    for row in range(b.length):
                        b.select(row)
                        self.assertNotEqual(b.screen(), b.screen(0))
                    rotary.Addressed.check_head(self, b)
                    rotary.Addressed.check_zoom(self, b)
                    if value & 256:
                        rotary.Addressed.check_program(self, b)
                    self.assertEqual(b.u.mem_read(b.power, 8), power)
                    self.assertFalse(b.commands or b.pulses)

    def test_guard(self):
        for d in KEYS:
            with self.subTest(device=d):
                b = Dial(d, 319)
                q = b.q
                b.turn(6)
                b.turn(10)
                spec = q.m.SPEC
                for addr, value in (
                    (q.index - 2, 0), (q.index - 1, 0), (q.index, b.top),
                    (b.role, 4), (b.mode, 17), (b.block, 1), (b.block+2, 1),
                    (q.rx["ttl_ram"]-1, 8), (q.index+10+int(d.endswith("f")), 9),
                    (spec.settings_base + (spec.cfn_id_idx if q.p else spec.id_idx), 37),
                ):
                    b.turn(11)
                    old = q.byte(addr)
                    q.set(addr, value)
                    self.assertFalse(b.idle())
                    q.set(addr, old)
                    self.assertFalse(b.idle(2))
                off = (q.index-23, 1) if q.c else (b.enable+1, 0)
                for addr, value in ((b.groups+1, 0), off, (b.power+1, 43),
                                    (b.power+1, 80 if q.c else 60), (R+0xFF0, 1)):
                    old = q.byte(addr)
                    q.set(addr, value)
                    b.turn(13)
                    self.assertFalse(b.idle())
                    q.set(addr, old)
                # P also saves normal role, level, channel and ID edits.
                # None of these rejected actions can commit a bank.
                self.assertEqual(b.u.mem_read(dial.WORK+44, 9), b"\xff"*9)
                self.assertTrue(all(x == "erase" or x % 100 < 52 for x in b.store.events))
                self.assertFalse(b.pulses or b.commands)

    def test_retained_banks(self):
        lamp = _image("ad200proii_mask")
        for d in KEYS:
            with self.subTest(device=d):
                b = Dial(d, 319)
                q = b.q
                q.set(panel.RAM, 4)
                if q.c:
                    b.u.mem_write(b.groups, b"\1\2\1")
                else:
                    b.u.mem_write(b.enable+1, b"\1\0\1")
                at = int(not q.c)
                unit = 8 if q.c else 6
                for slot, level in enumerate((5*unit, 2*unit, 10*unit)):
                    if slot:
                        b.turn(12)
                    b.u.mem_write(b.power+at, bytes([level, 16, 3*unit]))
                    b.turn(13)
                    self.assertFalse(b.idle())
                    self.assertTrue(b.store.events)
                    b.store.events.clear()
                    b.turn(13)
                    self.assertFalse(b.idle())
                    self.assertFalse(b.store.events)
                data = b.store.snapshot()
                # Disable LOW for the second boot. Only slot 3 needs it.
                b = Dial(d, 63, data)
                q = b.q
                q.set(panel.RAM, 16)
                b.turn(4, -1)
                b.turn(6)
                self.assertFalse(b.idle())
                self.assertEqual(q.byte(b.power+at), 3*unit)
                q.set(panel.RAM, 20)
                b.turn(6)
                self.assertFalse(b.idle())
                self.assertEqual(q.byte(b.power+at), 10*unit)
                self.assertEqual(q.byte(q.base+at), 7*unit)
                b.turn(4, -1)
                b.turn(6)
                self.assertFalse(b.idle())
                self.assertEqual(q.byte(b.power+at), 2*unit)
                b.turn(4, -1)
                b.turn(6)
                self.assertFalse(b.idle())
                if q.c:
                    self.assertEqual(b.u.mem_read(b.groups, 3), b"\1\2\1")
                    self.assertEqual(b.u.mem_read(b.power, 4), bytes([40, 24, 24, 24]))
                else:
                    self.assertEqual(b.u.mem_read(b.enable, 4), b"\1\1\0\1")
                    self.assertEqual(b.u.mem_read(b.power, 4), bytes([18, 30, 18, 18]))
                if b.calc:
                    q.call(b.calc)
                for _ in range(65):
                    q.call(0xB0E0 if q.p else EEPROM[d][-1])
                self.assertEqual([x.hex() for x in b.frames if x[2] == 0xBC],
                                 ["a90abc32", "a90bbcff", "a90cbc1e"])
                pulses, commands = b.edge()
                self.assertEqual((pulses, commands), ([] if q.c else [159, 0], [b"\xd5\x09"]))
                self.assertEqual(receive(lamp, b.frames, commands, 50, 10), 134)
                self.assertEqual(receive(lamp, b.frames, commands, 30, 12, off_address=11), 295)
                site = F + b.store.boot + 24
                factory = 0x4C3C if q.p else panel.thumb._xpro_decode_bl(
                    bytes(b.u.mem_read(site, 4)), site)
                q.call(factory)
                b.idle()
                after = Dial(d, 319, b.store.snapshot())
                self.assertEqual(after.u.mem_read(dial.WORK+44, 9), b"\xff"*9)

    def test_page_wrap(self):
        b = Dial("tt350p")
        for i in range(1, 23):
            b.q.set(b.power+1, 2*i if i <= 21 else 4)
            b.turn(5)
            self.assertFalse(b.idle())
            start = 100 * (i % 20)
            events = b.store.events
            self.assertEqual(events[0], start or "erase")
            self.assertEqual(events[-1], start + 64)
            self.assertTrue(all(x == "erase" or start <= x < start+68 for x in events))
            events.clear()
        data = b.store.snapshot()
        for pos in range(252, 268):
            bad = bytearray(data)
            bad[pos] ^= 1
            boot = Dial(b.d, data=bytes(bad))
            self.assertEqual(boot.u.mem_read(dial.WORK+44, 9), b"\xff"*9)
        boot = Dial(b.d, data=data)
        self.assertEqual(boot.q.byte(dial.WORK+44), 4)

    def test_interruption(self):
        for d in KEYS:
            with self.subTest(device=d):
                b = Dial(d)
                prior, last = (40, 56) if b.q.c else (30, 42)
                if b.q.c:
                    b.u.mem_write(b.groups, b"\1\2\2")
                for level in (24, prior, last):
                    start = bytearray(b.store.snapshot())
                    b.store.events.clear()
                    b.q.set(b.power+int(not b.q.c), level)
                    b.turn(5)
                    self.assertFalse(b.idle())
                end = b.store.snapshot()
                events = b.store.events
                if b.q.p:
                    self.assertEqual(events[0], 300)
                    self.assertEqual(events[-1], 364)
                    self.assertTrue(all(300 <= pos <= 364 for pos in events))
                    # A torn trailer must never validate. Boot may still
                    # select the entire previous record before the first word.
                    for i, pos in enumerate(events):
                        start[pos:pos+4] = end[pos:pos+4]
                        boot = Dial(d, data=bytes(start))
                        self.assertEqual(boot.q.byte(dial.WORK+44), 42 if i+1 == len(events) else 255)
                else:
                    self.assertEqual((events[0], events[-1]), (75, 75))
                    self.assertTrue(all(64 <= pos < 80 for pos in events))
                    for i, pos in enumerate(events):
                        start[pos] = end[pos] if i else 0
                        boot = Dial(d, data=bytes(start))
                        self.assertEqual(boot.q.byte(dial.WORK+44), last if i+1 == len(events) else prior)
                    for pos in range(64, 80):
                        bad = bytearray(end)
                        bad[pos] ^= 1
                        boot = Dial(d, data=bytes(bad))
                        self.assertEqual(boot.q.byte(dial.WORK+44), prior)


if __name__ == "__main__":
    unittest.main()
