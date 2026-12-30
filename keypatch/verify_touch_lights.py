"""Feed actual touch edits to both AD300 Pro II FIFO paths and the PWM task.

Step times are controlled by the test. A flash-colour C3 must leave this
head's continuous D8 colour alone. There is no physical colour measurement.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import unittest

import feature_catalog as c
from verify_compact_panel import Bench
from verify_lamp_master import LampRadio
from verify_panel_ui import _image


class Editing(unittest.TestCase):
    def compact(self, did):
        q = Bench(did, led_mgr=True)
        q.open_group()
        for point in ((290, 165), (290, 210), (130, 210), (290, 210), (140, 165)):
            q.frames.clear()
            q.tap_at(*point)
            self.assertEqual(q.frames, [])
            packets = list(map(bytes, q.idle(6)))
            if point == (130, 210):
                self.assertEqual(packets, [])
            else:
                yield packets
        self.assertEqual(q.idle(24), [])
        q.tap_at(140, 165)
        # Changing RF settings before the periodic sync cancels the edit.
        q.set(q.spec.rf_cfg_base + 1, 11)
        self.assertFalse([f for f in q.idle(24) if f[2] in (0xD1, 0xD3, 0xD6)])

    def strip(self, did):
        # The two board harnesses bind globals at import. Each runs in
        # its own process, just as for the Gr layout tests.
        it = did in c.IT30
        folder = "it30pros/gr_scroll" if it else "v100s/gr_controls"
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "devices" / folder))
        from targets import select_device
        select_device(did)
        image = _image(did, led_mgr=True, tx_gr_scroll=False)
        if it:
            from menu import Menu

            q = Menu(image)
            q.drain()
            q.switch(3)
            q.drain()
            target, less, value, more = (q.rd(0x2001FD40 + n) for n in (8, 12, 16, 20))
            for button in (more, more, more, more, less):
                q.tap(button)
                self.assertEqual(q.drain(), [])
                q.tap(value)
                yield q.drain()
                q.tap(target)
            for _ in range(8):
                self.assertEqual(q.drain(), [])
        else:
            from lvgl import Board

            q = Board(image)
            q.sync(8)
            q.scroll(1800)
            for x in (441, 441, 441, 441, 210):
                q.tap(x, 250)
                self.assertEqual(q.sync(3), [])
                q.tap(325, 250)
                yield list(map(bytes.fromhex, q.sync(4)))
                q.tap(132, 250)
            self.assertEqual(q.sync(24), [])

    def native_controls(self, did):
        from targets import hw

        it = did in c.IT30
        image = _image(did, led_mgr=False, tx_gr_scroll=False)
        if it:
            from menu import Menu
            from presets import Flash

            q = Menu(image)
            q.drain()
            q.switch(3)
            q.drain()
            first, tools, last = hw.first, 0x2001FE20, 0x2001FE0E

            def tap(index, hold=False):
                q.tap(q.rd(0x2001FD44 + 4 * index), long=hold)
                return q.drain()
        else:
            from lvgl import Board
            from lighting import Flash

            q = Board(image)
            q.sync(8)
            q.scroll(1800)
            first, tools, last = 0, 0x1000FD28, 0x1000FD8E

            def tap(index, hold=False):
                q.tap((35, 132, 210, 325, 441)[index], 250, hold=q.long + 50 if hold else 0)
                return list(map(bytes.fromhex, q.sync(4)))

        q.flash = Flash(q)
        mode, power, fec = (a + first for a in (hw.mode, hw.power, hw.fec))

        def put(addr, v):
            q.u.mem_write(addr, bytes([v]))

        def get(addr):
            return q.rd(addr, 1)

        # Without the independent light option FLASH and STEP must be absent.
        for key, value in ((0xD3, 0), (0xD1, 50), (0xD8, 42), (0xD3, 0)):
            self.assertEqual(tap(3), [bytes((0xA9, 10, key, value))])
            tap(1)
        tap(1, True)
        tap(0, True)
        self.assertEqual(get(tools), 1)
        frame = q.save_png() if it else q.render()
        self.assertEqual(frame.size, (320, 172) if it else (480, 360))
        # verify_sync separately checks these exact committed bytes against
        # the FIFO on both shutter edges, for standard and linear operation.
        if it:
            put(hw.other_setting, 1)
        put(mode, 0)
        put(fec, 0)
        put(power, 20)
        put(last + 5, 0)
        put(last + 10, get(hw.channel))
        put(last + 11, get(hw.id))
        put(last + 12, int(bool(get(0x2001FF9C) & 8 if it else get(0x1000FE88) & 2)))
        # A rejected SET M consumes the sample. Restoring the previous
        # settings must not resurrect it before the next main flash.
        for field in (hw.channel, hw.id, fec):
            put(last, 41)
            saved = get(field)
            put(field, saved ^ 1)
            tap(3)
            self.assertEqual((get(mode), get(power), get(last)), (0, 20, 0))
            put(field, saved)
            tap(3)
            self.assertEqual((get(mode), get(power), get(last)), (0, 20, 0))
        put(last, 41)
        tap(3)
        self.assertEqual((get(mode), get(power), get(last)), (1, 40, 0))

        # Native DIM reaches 1%, and CCT uses the full D8 wire range.
        # Exercise the real SAVE/LOAD callbacks with the lamp switched on.
        lamp = 0x2001FD40 + 28 if it else 0x1000FD18 + 20
        dim = lamp + (2 if it else 1)
        put(lamp, 1)
        for slot, (pct, cct) in enumerate(((1, 18), (9, 61), (10, 27), (100, 100))):
            tap(1)
            self.assertEqual(get(tools), 2 + slot)
            tap(4)
            put(power, 40 + slot)
            put(dim, pct)
            put(dim + 1, cct)
            tap(3)
            self.assertEqual(get(tools + 2), 1)
            if it and slot == 0:
                # The native page can clamp the dormant neighbour at its
                # next update. Confirm with that cached value still set.
                put(mode + 1, 2)
                put(power + 1, 254)
            tap(3)
            self.assertEqual(get(tools + 3), 1, (did, slot, 'save'))
            if it and slot == 0:
                put(power + 1, 20)
            put(power, 10)
            put(dim, 50)
            put(dim + 1, 42)
            tap(2)
            tap(3)
            self.assertEqual(get(power), 10)
            self.assertEqual((get(dim), get(dim + 1)), (50, 42))
            tap(3)
            self.assertEqual(get(power), 40 + slot)
            if it and slot == 0:
                self.assertEqual((get(mode + 1), get(power + 1)),
                                 (2, 100 if get(hw.max_level) == 101 else 70))
            self.assertEqual((get(dim), get(dim + 1)), (pct, cct))
            tap(2)
            tap(3)
            tap(3)
            self.assertEqual(get(tools + 3), 1, (did, slot, 'delete'))
            tap(4)
            tap(3)
            tap(3)
            self.assertEqual(get(tools + 3), 2, (did, slot, 'empty'))
        tap(1)
        self.assertEqual(get(tools), 0)

    def replay(self, did):
        if did in c.V480:
            edits = self.compact(did)
            expected = (("d301 d600 d133", 51, 12), ("d82a", 51, 14), ("c338", 51, 14), ("d300", 0, 0))
        else:
            edits = self.strip(did)
            expected = (("d301", 20, 12), ("d133", 51, 12), ("d82b", 51, 15),
                        ("c339", 51, 15), ("d300", 0, 0))
        radios = [LampRadio("ad300proii") for _ in range(2)]
        for packets, (commands, level, color) in zip(edits, expected, strict=True):
            self.assertEqual(packets, [bytes.fromhex("a90a" + s) for s in commands.split()])
            for index, lamp in enumerate(radios):
                for packet in packets:
                    lamp.send(packet, index)
                calls = [("gpio", 1), ("set", level, color)] if level else [("off",)]
                self.assertEqual(lamp.tick(), calls)
                self.assertEqual(lamp.tick(102, dark=not level), calls)

    def test_lamp_page(self):
        for did in sorted(c.V480):
            with self.subTest(device=did):
                self.replay(did)

    def test_independent_strip(self):
        for did in sorted(c.V100 | c.IT30):
            with self.subTest(device=did):
                subprocess.run([sys.executable, "-B", __file__, "--strip", did], check=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--strip" and sys.argv[2] in c.V100 | c.IT30:
        Editing().replay(sys.argv[2])
        Editing().native_controls(sys.argv[2])
    else:
        unittest.main()
