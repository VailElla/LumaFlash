"""Replay the native X3/X3 Pro local settings reset during ordinary exposure."""

from __future__ import annotations

import sys
import unittest

from devices import load
from families import shutter, x3pro_panel
from families.x3_meter_code import ENTRIES as X3_METER
from families.x3pros_legacy_ttl_panel_code import ENTRIES as PRO_LEGACY
from families.x3pro_step_ttl_panel_code import ENTRIES as PRO_STEP
from verify_hss import _original
from verify_panel_ui import _image
from verify_shoot import _Radio
from verify_x3pro_panel import ENTRIES as PRO_PANEL, STATE as PRO_METER, group
from unicorn.arm_const import UC_ARM_REG_R0

X3_METER_RAM = 0x2005FDA0
ARMED = 3


def reset_slot(board, image):
    if not board.tx:
        board.call(board.s.reset_settings, 0)
        return
    if x3pro_panel.has_step_ttl(board.s, image):
        entries = PRO_STEP
    elif x3pro_panel.has_legacy_ttl(board.s, image):
        entries = PRO_LEGACY
    else:
        entries = PRO_PANEL
    board.tx.call(entries["panel_reset"])


def prepare_meter(board):
    # Configure ordinary Standard TTL and TCM for one enabled group.
    board.choose(0)
    if board.tx:
        tx = board.tx
        group(tx, 0, 53, mode=1)
        tx.u.mem_write(tx.native.tcm_en_base_ram, bytes((0, 0, 0, 1)))
    else:
        board.u.mem_write(board.s.grp_ram, bytes((1, 53, 30, 192, 178, 0)))
        board.u.mem_write(0x2000006B, b"\1")
    return board.feed(board.photo(0))


def finish_shot(board):
    if board.tx:
        board.tx.fire()
    else:
        board.call(board.s.hotshoe_fire, 0)


class FactoryReset(unittest.TestCase):
    def test_fresh_ordinary_contact_matches_a_clean_reset(self):
        for device, target in shutter.TRIGGERS.items():
            with self.subTest(device=device):
                image = _image(device)
                baseline, prepared = [_Radio(device, image, 0) for _ in range(2)]
                baseline.choose(0)
                prepare_meter(prepared)
                self.assertEqual(prepared.u.mem_read(target.state, 1)[0], ARMED)
                counts = []
                for board in (baseline, prepared):
                    reset_slot(board, image)
                    capture = board.tx.fifo if board.tx else board.raw
                    capture.clear()
                    finish_shot(board)
                    counts.append(sum(frame[:2] == b"\xd5\x19" for frame in capture))
                # A future legitimate contact must not inherit the status
                # of the already abandoned camera preparation.
                self.assertGreater(counts[0], 0)
                self.assertEqual(counts[1], counts[0])

    def test_prepared_and_completed_ordinary_shots_are_dropped(self):
        for device, target in shutter.TRIGGERS.items():
            options = {spec["id"] for spec in load(device).DEVICE.get("options", ())}
            ttl = "canon_ttl" if "canon_ttl" in options else "native_ttl"
            for flags in ({},
                          {"touch_ui": False, ttl: False, "min_power": "stock", "overdrive_level": "off"},
                          {"min_power": "8192", "overdrive_level": "1.3"}):
                with self.subTest(device=device, options=flags):
                    image = _image(device, **flags)
                    b = _Radio(device, image, 0)
                    u = b.u
                    prepare = lambda: prepare_meter(b)
                    phase = lambda: u.mem_read(target.state, 1)[0]
                    mask = PRO_METER + 47 if b.tx else X3_METER_RAM + 30
                    self.assertTrue(any(g == 10 and k == 0xB9 for g, k, value in prepare()))
                    self.assertEqual(phase(), ARMED)

                    # The same fixture can finish a genuinely prepared shot.
                    finish_shot(b)
                    self.assertTrue(u.mem_read(mask, 1)[0] & 1)

                    # Enter a second known preparation, leaving both old
                    # pending and completed TCM sources in the same fixture.
                    self.assertTrue(any(g == 10 and k == 0xB9 for g, k, value in prepare()))
                    self.assertEqual(phase(), ARMED)
                    self.assertTrue(u.mem_read(mask, 1)[0] & 1)
                    reset_slot(b, image)
                    self.assertEqual(phase(), 0)

                    if b.tx:
                        self.assertEqual(u.mem_read(mask, 1)[0], 0)
                    else:
                        b.call(X3_METER["x3m_take"], 0)
                        self.assertEqual(u.reg_read(UC_ARM_REG_R0), 256)

                    # Reset cannot remove the ordinary preparation capability.
                    self.assertTrue(any(g == 10 and k == 0xB9 for g, k, value in prepare()))
                    self.assertEqual(phase(), ARMED)


if __name__ == "__main__":
    if "--require-inputs" in sys.argv:
        sys.argv.remove("--require-inputs")
        for device in shutter.TRIGGERS:
            try:
                _original(device)
            except unittest.SkipTest as exc:
                raise SystemExit(str(exc)) from exc
    unittest.main()
