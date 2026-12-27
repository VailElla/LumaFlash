"""Dial to the LOW and OD stops on all X2T and XPro II images.

Read the X2T TX buffer or XPro II serializer arguments. Bridge the captured
manual value to AD200 Pro II, with a synthesized normal/HSS/normal shutter.
"""
from __future__ import annotations

import unittest

from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

import feature_catalog as catalog
import verify_x2t_panel as x2
import verify_xpro2_panel as pro
from verify_manual_release import ad, rounds
from verify_panel_ui import _image


def x2_packet(q, value):
    """Stop just after the native store of the fourth byte, before radio I/O."""
    u, entry = q.u, q.s.x2t_a9_fn
    end = entry + (28 if q.device == "x2tc_z01" else 26)
    for reg, arg in ((UC_ARM_REG_SP, q.sp), (UC_ARM_REG_LR, x2.END | 1),
                     (UC_ARM_REG_R0, 10), (UC_ARM_REG_R1, 188), (UC_ARM_REG_R2, value)):
        u.reg_write(reg, arg)
    u.emu_start(entry | 1, end, count=1000)
    if u.reg_read(UC_ARM_REG_PC) != end or u.reg_read(UC_ARM_REG_SP) != q.sp - 8:
        raise AssertionError((q.device, "incomplete property send"))
    packet = q.data(u.reg_read(UC_ARM_REG_R3), 4)
    u.reg_write(UC_ARM_REG_SP, q.sp)
    return packet


def x2_dial(did):
    q = x2.Board(did)
    q.write(q.ext + 1, 6)
    q.press(q.keys[0])
    for current, key, expected in ((129, q.ccw, 130), (0, q.cw, 254)):
        q.write(q.power + 10, current)
        other = q.get(q.power + 11)
        q.press(key)
        if q.get(q.power + 10) != expected or q.get(q.power + 11) != other:
            raise AssertionError((did, "single-group dial"))
        yield x2_packet(q, q.get(q.power + 10))
    q.write(q.ext + 1, 0)
    for stale in (130, 254, 255):
        yield x2_packet(q, stale)


def pro_dial(did):
    b = pro.Board(did)
    b.write(pro.STATE + 1, 6)
    b.write(b.cfg + 4, 3)  # tenths, base 1/128
    b.write(b.cur - 5, 25)  # ALL
    b.write(b.wide, 1)

    def send(value):
        b.radio.clear()
        b.run(b.s.xpro_rf_a9_fn, 10, 188, value)
        (record,) = b.radio
        return bytes((169, *record))

    for current, key, direction, expected in ((129, b.ccw, 2, 130), (0, b.cw, 4, 254)):
        b.write(b.dial + 24, direction)
        b.write(b.power, [current] * 16)
        b.run(key)
        if b.data(b.power, 16) != bytes([expected] * 16):
            raise AssertionError((did, "all-group dial"))
        yield send(b.get(b.power + 10))
    b.write(pro.STATE + 1, 0)
    for stale in (130, 254, 255):
        yield send(stale)


class ExternalPower(unittest.TestCase):
    def test_dial_sender_and_lamp(self):
        for unlocked, limit in ((False, 100), (True, 130)):
            image = _image("ad200proii_mask", unlock_8192=unlocked)
            for did in sorted(catalog.X2T | catalog.XPRO_II):
                with self.subTest(master=did, lamp_floor=limit):
                    x2t = did in catalog.X2T
                    packets = list(x2_dial(did) if x2t else pro_dial(did))
                    self.assertEqual(packets, [bytes((169, 10, 188, v))
                                               for v in (130, 254, 80 if x2t else 70, 0, 255)])
                    levels = tuple(p[3] for p in packets)
                    results = list(rounds(image, 3, 1, 6, codes=levels))
                    self.assertEqual(len(results), 3 * len(levels))
                    for row in results:
                        code = row["request"]
                        self.assertIsNone(row["duplicate"])
                        if code == 255:
                            self.assertEqual(row["stored"], 255)
                            self.assertIsNone(row["output"])
                            continue
                        slot = 0 if code == 254 else min(limit, code)
                        self.assertEqual(row["stored"], slot)
                        self.assertEqual(row["output"], "HSS" if row["high"] else "REG")
                        if row["high"]:
                            if slot >= 70:
                                self.assertEqual(row["sustain"], 42 - (slot - 67) // 6)
                        elif code == 254:
                            self.assertEqual(row["pulse"], 5300 if row["hold"] else 8480)
                        else:
                            self.assertEqual(row["pulse"], ad._query_pulse(image, slot, 0, head=1, sub=6)[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
