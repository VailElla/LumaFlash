"""Run the G1 main flash from the native RX command slots through PORTC."""

from __future__ import annotations

import unittest
from itertools import product

from families import avr_shoe, shoot_avr
from verify_avr_controls import fri, panel
from verify_avr_shoe import NAMES, Lamp, _image
from verify_segment_sync import receivers
from verify_speedlite_groups import LEGACY

STROBE = {
    "ad360iin": 0xBDEE,
    "v860iin": 0xDCF0,
    "v860iif": 0x104FA,
    "tt685n": 0xDD0E,
    "tt685f": 0x10084,
}


class Digital(Lamp):
    def __init__(self, d):
        super().__init__(d)
        self.select(False)
        old, _ = panel.container.restore(self.data, panel.SIZE)
        self.base = fri.unpack_fri(old)["payload"]
        self.entries = avr_shoe.PREP[d]
        self.raw, self.fec, self.zone, self.sites = LEGACY[d]
        self.sync = (
            self.zone - (1 if d.endswith("n") else 2)
            if self.off
            else int.from_bytes(
                self.base[self.entries[0] + 2 : self.entries[0] + 4], "little"
            )
        )
        self.r[0x246] = 1  # ADC ready
        self.r[0x250:0x252] = (500).to_bytes(2, "little")
        self.preload = []
        self.strobes = []
        self.live = False
        self.inject = 0
        self.pending = False
        if not self.off:
            self.u.stubs[self.sites[2]] = lambda _: None
        if d in STROBE:
            self.u.stubs[STROBE[d]] = self.command
            self.u.stubs[self.s["ar_ext"]["tx_fifo_addr"]] = self.fifo

    def fifo(self, cpu):
        packet = bytes(self.r[cpu._get16(24) : cpu._get16(24) + cpu.regs[22]])
        if packet == b"\xd5":
            assert self.live and self.r[0x649] & 3 == 0 and self.events[-1][2] == 180
            self.preload.append(packet)

    def command(self, cpu):
        value = cpu.regs[24]
        self.strobes.append(value)
        if value == 0x35:
            assert not self.live and self.preload == [b"\xd5"]
            self.events.append((213,))

    def record(self, cpu):
        super().record(cpu)
        if self.live:
            assert self.r[0x649] == (0xA8 if self.off else 0xA0)
            assert self.events[-1][0] == 169 and not self.pulses
            if len(self.events) == self.inject:
                self.pending = True
                self.r[0x64C] = 1

    def setup(self, A, B, high, linear):
        self.events.clear()
        self.pulses.clear()
        self.groups("both", 30)
        r = self.r
        r[self.state] = linear
        for i, name in enumerate((A, B, "OFF")):
            r[self.zone + i] = (
                0 if name == "TTL" else 2 if not self.off and name == "OFF" else 1
            )
            if self.off:
                r[shoot_avr._GROUPS[self.d][0] + i] = int(name != "OFF")
        self.initial = self.snapshot(contact=False)
        r[self.shoot] = 1
        r[self.sync] = 10 + 16 * high
        value = {"c": 138, "s": 18, "n": 72, "o": 28, "f": 29}[self.d[-1]]
        r[self.raw : self.raw + self.count] = bytes([value] * self.count)
        if self.off:
            gate = int.from_bytes(
                self.base[self.entries[1] + 2 : self.entries[1] + 4], "little"
            )
            r[gate] = high
        r[0x649] = 0xAA
        r[0x64C] = 0
        self.preload.clear()
        self.strobes.clear()
        self.events.clear()
        self.pending = False

    def arm(self, site, inject):
        self.live = True
        self.inject = inject
        before = self.u.sp
        self.run(site, budget=60000)
        self.live = False
        assert self.r[0x649] == 0xAA and before == self.u.sp
        assert self.pending == bool(inject) and self.r[0x64C] & 1 == bool(inject)
        return [bytes(p) for p in self.events]

    def capture(self, A, B, high, linear, phase):
        self.setup(A, B, high, linear)
        entry = self.entries[high if self.off else 1]
        data = self.arm(entry, {"first": 1, "middle": 2, "late": 0}[phase])
        assert data[0] == bytes([169, 80, 179, high]) and data[-1][2:] == bytes(
            [180, 2]
        ), data
        for i, name in enumerate((A, B)):
            values = [
                f[2]
                for f in data
                if f[1] == 10 + i and f[2] in (185, 229) and f[3] != 255
            ]
            assert values == (
                ([185, 229] if linear else [185]) if name == "TTL" else []
            ), (self.d, A, B, values, data)
        local, release = self.edge()
        fast = high and self.d in STROBE
        assert release == [b"\xd5" if fast else b"\xd5\x19"] and local, (
            self.d,
            A,
            B,
            high,
            release,
            local,
        )
        if fast:
            assert self.strobes.count(53) == 1 and self.strobes.index(
                52
            ) < self.strobes.index(53)
        assert self.edge() == ([], []) and self.r[self.sync] == 0, (
            self.d,
            A,
            B,
            high,
            self.r[self.sync],
        )
        return dict(
            device=self.d,
            A=A,
            B=B,
            high=high,
            linear=linear,
            phase=phase,
            caller=entry,
            head=local,
            preload=[f.hex() for f in self.preload],
            settings=[p.hex() for p in self.initial],
            frames=[p.hex() for p in data + release],
        )


def cases(d):
    a = Digital(d)
    for args in product(
        ("M", "TTL"),
        ("M", "TTL", "OFF"),
        range(2),
        range(2),
        ("first", "middle", "late"),
    ):
        yield a.capture(*args)


class Verify(unittest.TestCase):
    def test_digital(self):
        rx = _image("ad200proii_mask")
        for d in NAMES:
            with self.subTest(device=d):
                rows = list(cases(d))
                self.assertEqual(len(rows), 72)
                self.assertEqual(len(list(receivers(rows, rx))), 96)

    def test_entries(self):
        for d in NAMES:
            with self.subTest(device=d):
                a = Digital(d)
                for i, site in enumerate(a.entries):
                    a.setup("M", "TTL", int(i == 1), 0)
                    frames = a.arm(site, 1)
                    assert any(f[2] == 180 for f in frames)
                    a.r[a.b.ready] = 0
                    self.assertEqual(a.edge(), ([], []))
                    a.events.clear()
                    a.r[a.state] = 16
                    a.run(site)
                    self.assertFalse(a.events)


if __name__ == "__main__":
    unittest.main()
