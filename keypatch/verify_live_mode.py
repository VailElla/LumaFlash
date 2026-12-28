"""Native panel turns/taps → Studio's virtual RF bus → independent AD100 Pro II panel.

The display CPUs expose the committed foreground queue. RF FIFO and SPI
validation is separate, in the per-family suites.
"""

import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import feature_catalog as catalog
from families import cm4_v100, mode_radio

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "studio"), str(ROOT)]
from sim import live
from sim.practice import Selections


class PanelInput(unittest.TestCase):
    def setUp(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.enterContext(patch.dict(os.environ, {"LUMAFLASH_CACHE_DIR": cache.name}))
        files = Selections()
        self.addCleanup(files.close)
        self.desk = live.Desk(files)
        self.addCleanup(self.desk.close)

    def attach(self, name, d):
        receiver = name == "rx0"
        data = dict(
            model=d,
            firmware="paired" if receiver else "patched",
            ar=receiver,
            channel=18,
            radioId=5,
            group="F" if receiver else "A",
            powers={"A": "1/16"},
        )
        item = self.desk.exchange(dict(op="attach", node=name, config=data))["node"]
        self.assertEqual(item["displayExecution"], "firmware", item.get("reason"))
        self.assertFalse(item["mode_link"])
        if receiver:
            self.assertNotIn("set_mode_link", item["actions"])
        else:
            self.panel = self.desk.sim._get_node(name)._display
            self.assertIn("set_mode_link", item["actions"])

    def event(self, key, *coords, target=None):
        event = dict(key=key, **dict(zip(("x", "y", "x2", "y2"), coords)))
        record = self.desk.exchange(
            dict(op="input", node="tx0", generation=self.desk.serial["tx0"], input=event)
        )
        self.assertEqual(record["node"]["displayExecution"], "firmware")
        if target is None:
            self.assertFalse(record.get("frames"))
            return
        frames = record["frames"]
        self.assertEqual(len(frames), 37)
        self.assertTrue(all(f["burst_tag"].startswith("mode_link_") for f in frames))
        tx, rx = record["node"], record["nodes"]["rx0"]
        self.assertTrue(tx["mode_link"])
        for n in (tx, rx):
            self.assertEqual((n["key_enabled"], n["anti_replay_active"]), (target > 0, target == 2))
            self.assertEqual((n["channel"], n["rf_id"], n["flash_count"]), (18, 5, 0))
        self.assertEqual((rx["group"], rx["tx_count"], rx["menuKey"]), ("F", 0, target))

    def tap_row(self, d, offset, target):
        p = self.panel
        obj = p.word(p.spec.ext_sl.ext_sram + offset)
        self.assertNotEqual(obj, 0)

        def box():
            return struct.unpack("<4h", p.uc.mem_read(obj + 20, 8))

        def scroll(y):
            if d in catalog.V100:
                p.call(p.hw.scroll, p.word(p.hw.menu), y, 0)
                p.layout()
            else:
                e = p.spec.ext_sl
                p.lv(0x3EEDC, p.word(e.menu_ui_struct + e.menu_cont_off), y, 0)
                p.poll(33)

        scroll(0)
        scroll(box()[1] - 6)
        left, top, right, bottom = box()
        self.event("tap", (left + right) // 2, (top + bottom) // 2, target=target)

    def check_touch(self, d):
        op, p = self.event, self.panel
        if d in catalog.V100 | catalog.V480:
            op("settings")
            for mode, row in enumerate((mode_radio.ROW, 0x14, cm4_v100.AR_OFF_ROW)):
                self.tap_row(d, row, mode)
        elif d in catalog.IT30:
            op("settings")
            h = p.hw
            for index in (h.tiles + 9, h.tiles):
                p.call(h.focus, p.call(h.child, p.word(h.menu_cont), index))
                for _ in range(8):
                    p.advance()
                self.assertEqual(p.read(h.menu_id), index)
                if index == h.tiles:
                    op("press", target=1)
                    op("press", target=2)
                else:
                    op("tap", 160, 72, target=0)
        elif d in catalog.X3:
            op("swipe", 190, 15, 190, 322)
            op("tap", 283, 408)
            for _ in range(2):
                op("swipe", 210, 342, 210, 70)
            op("tap", 90 if d in ("x3l", "x3o") else 266, 162)
            for mode, (x, y) in enumerate(((188, 392), (76, 170), (130, 290))):
                op("tap", x, y, target=mode)
        elif d in catalog.X3_PRO:
            op("settings")
            op("swipe", 110, 544, 110, 40)
            op("tap", 180, 225)
            op("tap", 240, 552, target=0)
            op("home")
            op("settings")
            for _ in range(3):
                op("swipe", 110, 538, 110, 108)
            op("tap", 120, 458)
            op("tap", 220, 81, target=1)
            op("tap", 220, 280, target=2)
        else:
            for _ in range({"it32r": 11, "it32": 2, "it32_wz": 3}[d]):
                op("tap", 275, 72)
            if d != "it32r":
                op("tap", 160, 72)
            op("tap", 251, 48, target=0)
            op("tap", 251, 48)
            self.assertFalse(p.node.mode_link)

    def test_registered_inputs(self):
        for d in sorted(catalog.TX):
            with self.subTest(model=d):
                self.attach("rx0", "ad100proii")
                self.attach("tx0", d)
                if d in catalog.TOUCH:
                    self.check_touch(d)
                else:
                    if d in catalog.X2T | catalog.XPRO_II:
                        self.event("menu")
                    self.event("left")
                    self.event("press")
                    if d in catalog.X2T:
                        # These boards edit a draft before SET.
                        self.event("right")
                        self.event("press", target=0)
                    else:
                        self.event("right", target=0)


if __name__ == "__main__":
    unittest.main()
