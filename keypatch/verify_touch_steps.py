"""Play four steps through native touch samples and the firmware's idle sender."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import unittest

import feature_catalog as c
from verify_compact_panel import Bench
from verify_panel_ui import _image


class TouchSteps(unittest.TestCase):
    def exercise(self, tap, idle, leave_network):
        def press(keys):
            for key in keys:
                tap(key)

        def expect(n, *payloads):
            self.assertEqual(idle(n), list(payloads))

        # H holds the field name or the colour cell. > taps the value.
        press("H>")
        for group in (*range(11, 16), *range(11)):
            press("+>>>>+>+")
            expect(1, f"a9{group:02x}d300")
            press(">>")
        press(">>>>-H")
        press("H>>>>>")          # SAVE without a row yet
        press(">+")
        expect(3)
        press(">>>>+>>+>")       # 1: A on, 1 unit
        press(">+>+>+>+>>+>")    # 2: B level 51
        press(">+>>+>>+>+>")     # 3: B 4200 K, 2 units
        press(">+>->+>>>+>")     # 4: A off
        expect(3)
        press("+")
        expect(1, "a90ad301")
        for gap, packet in ((100, "a90bd133"), (100, "a90bd82a"), (200, "a90ad300")):
            expect(gap - 1)
            expect(1, packet)
        expect(101)
        press("+")
        expect(1, "a90ad301")
        press("-")
        expect(110)
        press("+")
        expect(1, "a90ad301")
        press("H")                # leave the editor
        expect(110)
        press("H>")               # reopen on row 1
        press(">>>>->+")          # delete the first command, reject the gap
        expect(110)
        press(">>>>>>+>+")        # save it again and start
        expect(1, "a90ad301")
        leave_network()
        self.assertFalse([x for x in idle(220) if x[4:6] in ("d1", "d3", "d8")])

    def test_compact_steps(self):
        for did in sorted(c.V480):
            with self.subTest(device=did):
                q = Bench(did, led_mgr=True)
                q.open_group()
                q.idle(6)
                q.frames.clear()

                def tap(key):
                    if key == "H":
                        q.touch(150, 210, 1)
                        q.advance(10, 100)
                        q.touch(150, 210, 0)
                    else:
                        q.tap_at({">": 150, "+": 290, "-": 30}[key], 210)
                    self.assertFalse(q.frames, "touch sent a packet")

                def idle(n):
                    packets = [bytes(x).hex() for x in q.idle(n)]
                    q.frames.clear()
                    return packets

                channel = q.spec.rf_cfg_base + 1
                self.exercise(tap, idle, lambda: q.set(channel, q.byte(channel) ^ 1))

    def two_layouts(self, did):
        it = did in c.IT30
        folder = "it30pros/gr_scroll" if it else "v100s/gr_controls"
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "devices" / folder))
        from targets import hw, select_device
        select_device(did)
        for gr in (False, True):
            image = _image(did, led_mgr=True, tx_gr_scroll=gr)
            if it:
                from menu import Menu
                q = Menu(image)
                q.drain()
                if gr:
                    q.detail("A")
                    cells = q.controls[4:]
                else:
                    q.switch(3)
                    cells = [q.rd(0x2001FD40 + n) for n in (8, 12, 16, 20)]
                q.drain()

                def tap(key):
                    q.tap(cells["H->+".index(key)], long=key == "H")
                    self.assertFalse(q.frames, "touch sent a packet")

                def idle(n):
                    return [p.hex() for _ in range(n) for p in q.run_tx()]

            else:
                from lvgl import Board
                q = Board(image)
                q.sync(8)
                if gr:
                    q.open(0)
                else:
                    q.scroll(1800)
                q.sync(6)
                q.rf.clear()

                def tap(key):
                    xs = (220, 50, 220, 435) if gr else (132, 210, 325, 441)
                    q.tap(xs["H->+".index(key)], 315 if gr else 250, hold=q.long + 50 if key == "H" else 0)
                    self.assertFalse(q.rf, "touch sent a packet")

                def idle(n):
                    packets = q.sync(n)
                    q.rf.clear()
                    return packets

            def leave_network():
                # Model the first foreground pass after the channel retune.
                # The iT30 poller has a separate hardware channel shadow.
                changed = bytes([q.u.mem_read(hw.channel, 1)[0] ^ 1])
                q.u.mem_write(hw.channel, changed)
                if it:
                    q.u.mem_write(hw.cache, changed)

            self.exercise(tap, idle, leave_network)

    def test_touch_layouts(self):
        # Both target loaders select global board-specific addresses.
        for did in sorted(c.IT30 | c.V100):
            with self.subTest(device=did):
                subprocess.run([sys.executable, "-B", __file__, "--device", did], check=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--device" and sys.argv[2] in c.IT30 | c.V100:
        TouchSteps().two_layouts(sys.argv[2])
    else:
        unittest.main()
