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
    else:
        unittest.main()
