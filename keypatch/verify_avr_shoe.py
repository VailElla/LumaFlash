"""G1 XMEGA flash shoe, EEPROM, pulse timer and over-the-air group settings."""

from __future__ import annotations

import unittest
from itertools import product

from families import avr_shoe, shoot_avr
from verify_avr_controls import NAMES, Bench
from verify_panel_ui import _image
from verify_speedlite_groups import LEGACY
from verify_trigger_contact import receive

# PORTC_INT0, low level D5 handoff, pulse timer, contact delay.
DRIVERS = {
    "ad360iic": (0xCA8A, 0xDEFC, 0xD048, 0xD164),
    "ad360iin": (0xAD8E, 0xC228, 0xB39C, 0xB468),
    "v860iic": (0xE474, 0xFE5A, 0xEEEC, 0xF008),
    "v860iin": (0xC786, 0xE12A, 0xD254, 0xD348),
    "v860iis": (0xD314, 0xED34, 0xDE78, 0xDF70),
    "v860iif": (0xEFCE, 0x1093A, 0xFA7E, 0xFB76),
    "v860iio": (0xCF2E, 0xF2AA, 0xE420, 0xE518),
    "tt685c": (0xE404, 0xFE80, 0xEE7C, 0xEF98),
    "tt685n": (0xC70E, 0xE148, 0xD1DC, 0xD2D0),
    "tt685s": (0xCEAC, 0xE8CC, 0xDA10, 0xDB08),
    "tt685f": (0xEB58, 0x104C4, 0xF608, 0xF700),
    "tt685o": (0xCAC2, 0xEE08, 0xDF7E, 0xE076),
}

# Full foreground power dispatcher. Entering the receiver calculation
# part-way through can apply the selected group's power to the local head.
METER = {
    "ad360iic": 0x7988, "ad360iin": 0x6608,
    "tt685c": 0x88E6, "tt685f": 0x7BD0, "tt685n": 0x7650,
    "tt685o": 0x78EE, "tt685s": 0x7A02,
    "v860iic": 0x894A, "v860iif": 0x7DD2, "v860iin": 0x76B4,
    "v860iio": 0x7AE4, "v860iis": 0x7BF2,
}


class Lamp(Bench):
    def __init__(self, d, mask=63, *, contact=True):
        super().__init__(d, mask)
        self.b = avr_shoe.BOARDS[d]
        self.hold = self.state + avr_shoe.COOLDOWN
        self.shoot = shoot_avr.flag(self.s, bool(mask & 16))
        self.mode = self.e["gr_ram"] + 8
        self.role = self.e["wireless_ram"]
        self.pin = self.first + len(self.options) - 1
        self.pulses = []
        if contact:
            self.select(True)

    def select(self, on):
        assert self.edit(self.pin, not on) & 16 == 16 * on
        self.storage("save")
        self.boot()
        assert self.storage("load") & 16 == 16 * on and self.r[self.hold] == 0
        assert not self.events
        self.attach()

    def attach(self):
        self.irq, radio, timer, delay = DRIVERS[self.d]
        self.u.stubs[radio] = self.record
        self.u.stubs[delay] = lambda _: None
        if self.off and (pause := shoot_avr._GROUPS[self.d][2]):
            self.u.stubs[pause] = lambda _: None

        def wait(cpu):
            if cpu.sram[0x644] & 8:
                self.pulses.append(cpu.regs[24] + 256 * cpu.regs[25])

        self.u.stubs[timer] = wait

    def groups(self, where, power):
        g = self.e["gr_ram"]
        r = self.r
        r[self.mode] = 1
        r[self.role] = 0 if where == "local" else 3
        en = int(where != "remote")
        if not self.off:
            r[self.b.local] = en
            r[g + 1] = 1
            self.zones = g - 5
            r[g - 5 : g] = bytes([1, 2, 2, 2, 2])
        else:
            enable, self.zones, _ = shoot_avr._GROUPS[self.d]
            r[enable - 1 : enable + 3] = bytes([en, 1, 0, 0])
            r[self.zones : self.zones + 3] = bytes([1] * 3)
            if self.zones - 1 != avr_shoe.SHOT[self.d]:
                r[self.zones - 1] = 1
        p = self.p
        size = self.off + self.count
        r[p["pwr_arr"] : p["pwr_arr"] + size] = bytes(
            [power * (8 if p["is_8ev"] else 6) // 10] * size
        )
        self.meter()

    def meter_ready(self):
        r, p = self.r, self.p
        r[0x648] = 4
        r[self.b.ready] = 1
        r[self.b.busy] = 0
        r[self.b.link] = 1
        r[p["vcap_addr"] : p["vcap_addr"] + 2] = (330).to_bytes(2, "little")
        if p.get("tbl2_ram"):
            r[p["tbl2_ram"]] = 1

    def meter(self):
        self.meter_ready()
        r, p = self.r, self.p
        before = self.u.sp
        self.run(METER[self.d], budget=5000)
        assert self.u.sp == before
        self.width = int.from_bytes(
            r[p["pulse_out_lo"] : p["pulse_out_lo"] + 2], "little"
        )

    def snapshot(self, *, contact=True):
        # The ALL refresh must be completed before a center-only shutter.
        self.events.clear()
        self.r[self.shoot] = 1
        if not self.off:
            pc = shoot_avr._C[self.d][0]
            self.u.regs[24], self.u.regs[22], self.u.regs[20] = 80, 192, 1
            self.run(pc, pc + 4, 12000)
        else:
            self.run(shoot_avr._REFRESH[self.d][0], budget=12000)
        assert all(p[0] == 169 for p in self.events) and not self.pulses
        params = [bytes(f) for f in self.events]
        if contact:
            assert self.edge() == ([], [])
        self.r[self.shoot] = 0
        return params

    def edge(self, irq=None):
        self.events.clear()
        self.pulses.clear()
        regs = self.u.regs[:]
        self.run(irq or self.irq, budget=800000)
        assert self.u.regs == regs and self.u.sp == 0x3FFF
        return self.pulses[:], [bytes(t[:2]) for t in self.events]

    def tick(self, n=4):
        for _ in range(n):
            before = self.r[self.hold]
            self.run(self.b.tick, self.b.tick + 4)
            assert self.r[self.hold] == max(before - 1, 0)


def cases(d, rx):
    for mask, where, p in product((3, 63), ("local", "both", "remote"), (30, 50, 70)):
        a = Lamp(d, mask)
        b = a.b
        a.groups(where, p)
        params = [] if where == "local" else a.snapshot()
        # Same camera command byte as the digital shutter replay.
        sync = LEGACY[d][2] - (1 if d.endswith("n") else 2) if a.off else b.ready + 0x4F
        limits = [
            (sync, 8),
            (0x648, 6),
            (b.busy, 1),
            (b.ready, 0),
            (a.mode, 0),
            (a.mode, 2),
            (a.mode, 17),
            (a.role, 4),
            (a.shoot, 1),
        ]
        if where != "local":
            limits.append((a.zones, 0))
            if where == "both" and a.off and not d.endswith("n"):
                limits.append((a.zones - 1, 0))
        if where == "local":
            limits.append((a.p["pwr_arr"], 255))
        for pos, value in limits:
            old = a.r[pos]
            a.r[pos] = value
            assert a.edge() == ([], []), (d, pos, value)
            a.r[pos] = old
        if b.secondary:
            assert a.edge(b.secondary - 52) == ([], [])
        local = [] if where == "remote" else [a.width]
        release = [] if where == "local" else [b"\xd5\x09"]
        actual = a.edge()
        assert actual == (local, release), (d, mask, where, p, actual, local)
        assert a.edge() == ([], [])
        a.tick(3)
        assert a.edge() == ([], [])
        a.tick()
        assert a.edge() == actual
        remote = None
        if release:
            remote = receive(rx, params, release, p)
        a.events.clear()
        a.pulses.clear()
        a.select(False)
        yield dict(
            device=d,
            mask=mask,
            case=where,
            power=p,
            head=local,
            remote=remote,
            params=[f.hex() for f in params],
            main=[f.hex() for f in release],
        )


class Verify(unittest.TestCase):
    def test_centers(self):
        rx = _image("ad200proii_mask")
        for d in NAMES:
            with self.subTest(device=d):
                rows = list(cases(d, rx))
                self.assertEqual(len(rows), 18)
                for widths in (
                    [r["head"][0] for r in rows if r["head"]],
                    [r["remote"] for r in rows if r["remote"]],
                ):
                    self.assertTrue(
                        widths[0] > widths[1] > widths[2] > 0
                        and widths == widths[:3] * 4,
                        widths,
                    )


if __name__ == "__main__":
    unittest.main()
