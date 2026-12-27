"""Exercise manual CH selection on controllers without a verified SCAN entry.

Trace both directions through wraparound to the actual three RF register
writes. A working tuner on its own does not constitute a spectrum scan.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import feature_catalog as c
from devices import load
from verify_panel_ui import R, R0, R1, SP
from verify_x1t_avr import Bench as AVR
from verify_x1t_panel import Controller
from verify_xpro_panel import Bench as XPro
from studio.sim.protocol import channel_to_regs

# Increment, decrement, edit cursor, channel, periodic apply.
DIAL = {
    "x1tf":    (0x7F94, 0x3B38, 0x002D, 0x0038, 0x9E40),
    "x1to":    (0x845C, 0x3F74, 0x0027, 0x0031, 0xA254),
    "xproc":   (0x9B14, 0x4C00, 0x0037, 0x002D, 0xB260),
    "xprof":   (0x9464, 0x46B8, 0x002E, 0x0023, 0xAB30),
    "xpron":   (0x9668, 0x45E8, 0x0027, 0x001D, 0xAD34),
    "xproo":   (0x9878, 0x4AE8, 0x0025, 0x001B, 0xAE90),
    "xprop":   (0x9878, 0x4710, 0x012A, 0x011F, 0xAF44),
    "xpros":   (0x95CC, 0x48A0, 0x0029, 0x001F, 0xACCC),
}
# CH branches of the button handler and the apply-on-change task.
SEGMENT = {
    "x1tc": (0x75AC, 0x8422, 0x6052),
    "x1tn": (0x8208, 0x8E88, 0x6C1C),
    "x1ts": (0x589E, 0x6470, 0x872E),
}


def turns():
    # The UI uses one-based labels. The setting is a zero-based index.
    for channel in range(32, 0, -1):
        yield False, channel
    for channel in (*range(2, 33), 1):
        yield True, channel


class ManualChannel(unittest.TestCase):
    def test_dial_and_apply(self):
        self.assertEqual(set(DIAL) | set(SEGMENT), c.X1T | c.XPRO)
        for did, (cw, ccw, cursor, setting, task) in DIAL.items():
            with self.subTest(device=did):
                board = Controller(did) if did in c.X1T else XPro(did)
                m = load(did)
                s = m.SPEC
                if did in c.X1T:
                    board.uc.mem_map(0x50000000, 0x10000)
                    # Startup copies the frequency table to SRAM.
                    board.uc.mem_write(m.AR_SPEC.freq_tbl_va, m.AR_SPEC.freq_tbl_data)
                writes = []

                def record(u, *_):
                    address = u.reg_read(R0)
                    if address in (13, 14, 15):
                        writes.append((address, u.reg_read(R1) & 255))
                    board.skip(u)

                board.hook(s.write_reg, record)
                board.hook(s.strobe if did == "xprop" else s.write_cmd, board.skip)
                board.hook(s.delay_us, board.skip)
                board.set(R + cursor, 10)
                for up, channel in turns():
                    writes.clear()
                    board.call(cw if up else ccw)
                    self.assertEqual(board.byte(R + setting), channel - 1)
                    board.call(task)
                    self.assertEqual(board.uc.reg_read(SP), board.stack)
                    self.assertEqual(writes, list(enumerate(channel_to_regs(channel), 13)))
                    writes.clear()
                    board.call(task)
                    self.assertEqual(writes, [])

    def test_avr_ch_branches(self):
        for did, (cw, ccw, apply) in SEGMENT.items():
            with self.subTest(device=did):
                b = AVR(did)
                addr = b.s["ar_ext"]["ch_ram"]
                writes = []

                def record(u):
                    if u.regs[24] in (13, 14, 15):
                        writes.append((u.regs[24], u.regs[22]))

                b.u.stubs[b.s["write_reg_fn"]] = record
                for key in ("delay_fn", "write_cmd_fn"):
                    b.u.stubs[b.s[key]] = lambda _: None
                for up, channel in turns():
                    writes.clear()
                    if up:
                        b.run(cw, cw + 20)
                    else:
                        b.run(ccw, ccw + 22)
                    self.assertEqual(b.u.sram[addr], channel - 1)
                    # Stop after the tuner, before waiting for the radio.
                    b.run(apply, apply + (14 if did == "x1ts" else 16))
                    self.assertEqual(writes, list(enumerate(channel_to_regs(channel), 13)))
                    # Resume after the peripheral wait and execute the
                    # native cache write as well.
                    cache = apply + (16 if did == "x1ts" else 24)
                    b.run(cache, cache + 8)
                    offset = int.from_bytes(b.image[apply + 6:apply + 8], "little")
                    self.assertEqual(b.u.sram[offset], channel - 1)


if __name__ == "__main__":
    unittest.main()
