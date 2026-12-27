"""Run the two iT32 standby paths down to WFI and back to a live RF send.

External clocks, display/peripheral drivers and the wake event are supplied
by the harness. Sensor levels and timings are examples, not battery data.
"""
from __future__ import annotations

import unittest

from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK, UC_ARM_REG_SP
from verify_it32_panel import Board, F, R, air, cold, get, pair, put
import verify_it32_wz as wz
import verify_hss as hss
from verify_panel_ui import _image

# Keep the idle counters, role gates, STOP entry, wake discrimination and
# foreground return intact. Stub board operations that depend on external I/O.
DRIVERS = {
    "it32": (
        0x188C4, 0x3B9C4, 0x3B9B8, 0x30990, 0x40428, 0x1F150,
        0x16CBC, 0x1F8EC, 0x59E8C, 0x57A60, 0x2F838, 0x2ED90,
        0x14380, 0x27778, 0x3FEB4, 0x59DE0, 0x1A7BC, 0x2F854,
        0x4005C, 0x2777A, 0x2ED8E, 0x30F14, 0x1E55C, 0x42F54,
        0x42FE4, 0x4E4B4, 0x4E398, 0x1F168, 0x57A20, 0x2F7F8,
        0x1AF0C, 0x156A0, 0x2D360, 0x36C28,
    ),
    "it32_wz": (
        0x188B0, 0x3BB88, 0x3BB7C, 0x30B54, 0x405EC, 0x1F184,
        0x16CA8, 0x1F920, 0x5A080, 0x57C54, 0x2F9FC, 0x2EF54,
        0x14380, 0x2780C, 0x40078, 0x59FD4, 0x1A7A8, 0x2FA18,
        0x40220, 0x2780E, 0x2EF52, 0x310D8, 0x1E590, 0x43118,
        0x431A8, 0x4E678, 0x4E55C, 0x1F19C, 0x57C14, 0x2F9BC,
        0x1AEF8, 0x1568C, 0x2D4CC,
    ),
}
SLEEP = R + 0xB70
SCR = 0xE000ED10


def initialize(did, role, selector):
    wide = did == "it32_wz"
    q = wz.cold(wz.Board()) if wide else cold(Board(did, pair(did)[1]))
    u = q.u
    u.mem_map(0xE000E000, 0x1000)
    put(u, R + (0x1618 if wide else 0x160C), 0x40003000, 4)
    put(u, R + 0x828, role)
    put(u, R + 0x829, 12)
    put(u, R + 0x82B, 37)
    put(u, R + 0xBC, 2)
    put(u, R + 0xC9, 1)
    put(u, R + (0xBE4 if wide else 0xBE3), 1)
    put(u, R + 0x1FF40, 1)
    for a in (0x9EC, 0xAE3, 0x112, 0xB73, 0xAF9):
        put(u, R + a, 0)
    base = R + (0x1538 if wide else 0x152C)
    u.mem_write(base + 4, bytes([0, 1, selector]))
    put(u, 0x40020010, 0xFFFF, 4)
    put(u, 0x40020810, 0xFFFF, 4)
    put(u, 0x40021C10, 1, 4)
    for site in DRIVERS[did]:
        q.stub(F + site, lambda *_: 0)
    return q, air(q)


class Standby(unittest.TestCase):
    def test_threshold_and_resume(self):
        lamp = _image("ad200proii_mask")
        for did in DRIVERS:
            for selector, threshold in enumerate((4749, 6249, 9249), 1):
                for role in (0, 3, 4):
                    for source in (("button", "usb", "maintenance") if role != 4 else ("blocked",)):
                        with self.subTest(device=did, selector=selector, role=role, source=source):
                            self.exercise(lamp, did, selector, threshold, role, source)

    def exercise(self, lamp, did, selector, threshold, role, source):
        q, wire = initialize(did, role, selector)
        u = q.u
        wide = did == "it32_wz"
        timer = R + 0xB6E if wide else 0x1000FA60
        tick = F + (0x2F418 if wide else 0x2F254)
        entry = F + (0x2EFFC if wide else 0x2EE38)
        wfi = F + (0x1A4BE if wide else 0x1A4D2)
        self.assertEqual(u.mem_read(wfi, 2), b"\x30\xbf")
        # Include the complete second stage: WZ resets its first counter
        # before the 250-tick grace period. The other board counts through.
        put(u, timer, threshold - 250, 2)
        for _ in range(249):
            q.call(tick)
        self.assertEqual(get(u, SLEEP), 0)
        q.call(entry)
        self.assertFalse(get(u, SCR, 4) & 4)
        q.call(tick)
        u.reg_write(UC_ARM_REG_SP, q.sp)
        u.reg_write(UC_ARM_REG_LR, q.end | 1)
        u.emu_start(entry | 1, q.end, count=150000)
        self.assertFalse(wire)
        if role == 4:
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), q.end)
            self.assertEqual(get(u, SLEEP), 0)
            self.assertFalse(get(u, SCR, 4) & 4)
            return
        for event in (("rtc", "button") if source == "maintenance" else (source,)):
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), wfi + 2)
            self.assertTrue(get(u, SCR, 4) & 4)
            self.assertEqual(get(u, SLEEP), 1)
            self.assertFalse(wire)
            if event == "rtc":
                put(u, R + 0xAB0, 1)
                put(u, R + 0xAF3, 1)
            elif event == "button":
                put(u, R + 0xAF3, 0)
                put(u, 0x40020010, 0xFEFF, 4)
            else:
                put(u, 0x40021C10, 0, 4)
            u.emu_start((wfi + 2) | 1, q.end, count=150000)
        self.assertEqual(u.reg_read(UC_ARM_REG_PC), q.end)
        self.assertEqual(u.reg_read(UC_ARM_REG_SP), q.sp)
        self.assertEqual(u.reg_read(UC_ARM_REG_PRIMASK), 0)
        self.assertFalse(get(u, SCR, 4) & 4)
        self.assertEqual(get(u, SLEEP), 0)
        self.assertEqual(tuple(get(u, R + i) for i in (0x828, 0x829, 0x82B)), (role, 12, 37))
        self.assertFalse(wire)
        if role == 3:
            # First explicit group edit after resume. Bridge the actual SPI
            # FIFO payload to a second CPU, not the expected packet.
            q.call(F + (0x22E44 if wide else 0x22DBC), 1, 188, 50)
            self.assertEqual(bytes(wire), bytes.fromhex("7FA90ABC32353B"))
            rx = hss._Receiver(lamp, group=10, ch=12, ident=37, power=30, trace_regular=True)
            self.assertIsNone(rx.feed(bytes(wire[1:5])))
            self.assertEqual(hss._byte(rx.u, hss.ad.RAM_M_POWER), 50)
            self.assertFalse(rx.gates)


if __name__ == "__main__":
    unittest.main(verbosity=2)
