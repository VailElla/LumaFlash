"""Digital 350 shoe and native group preparation. Execute through NVIC restore."""

from __future__ import annotations

import unittest
from itertools import product

import verify_hss as h
from exposure import choose_measurement
from families import proii_rx
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R1 as R1
from verify_compact_groups import INPUT
from verify_panel_ui import _image
from verify_segment_shoe import (
    MODELS,
    R0,
    F,
    R,
    Segment,
    native,
    panel,
    shoot_compact,
)

# Same board order as MODELS, verified by the timer driver in HSS.
TIMERS = {
    "tt350c": 0x1E4,
    "tt350n": 0x3CC,
    "tt350s": 0x230,
    "tt350o": 0x294,
    "tt350f": 0x318,
    "tt350p": 0x3CC,
    "v350c": 0x230,
    "v350n": 0x344,
    "v350s": 0x1A0,
    "v350o": 0x1DC,
    "v350f": 0x33C,
}
SET, CLEAR = 0xE000E100, 0xE000E180


class Digital(Segment):
    def __init__(self, d, build=63):
        super().__init__(d, build)
        q, u = self.q, self.u
        self.select(False)
        self.profile = native._MODEL_SPECS[d]
        self.raw = self.profile["rx"]["ttl_ram"]
        self.arms = []
        self.fifo = []
        self.strobes = []
        self.high = 0
        self.inject = None
        self.live = False
        self.writes = []
        u.mem_write(R + TIMERS[d], (0x40010000).to_bytes(4, "little"))

        def observe(cpu, pc, *_):
            if self.live:
                assert (
                    self.writes == [(CLEAR, 32)]
                    and not self.commands
                    and not self.pulses
                )
                # Stage a real pending request while the sender is running.
                if self.inject == len(self.frames):
                    q.set(0x40010414, 1)
                self.arms.append((len(self.frames), cpu.reg_read(R1)))

        def strobe(cpu, *_):
            value = cpu.reg_read(R0)
            if value == 0x35:
                assert self.fifo == [b"\xd5"] and not self.live
                self.commands.append(self.fifo[0])
            self.strobes.append(value)
            q.skip(cpu)

        def fifo(cpu, *_):
            assert (
                self.live and self.writes == [(CLEAR, 32)] and self.frames[-1][2] == 180
            )
            self.fifo.append(bytes(u.mem_read(cpu.reg_read(R0), cpu.reg_read(R1))))
            q.skip(cpu)

        q.hook(self.profile["send_prop"], observe)
        u.hook_add(
            UC_HOOK_MEM_WRITE,
            lambda u, m, p, s, v, c: self.writes.append((p, v)),
            begin=SET,
            end=CLEAR,
        )
        if d[-1] in "nf":
            q.hook(q.m.SPEC.write_cmd, strobe)
            q.hook(q.m.SPEC.write_reg, q.skip)
            q.hook(q.m.AR_SPEC.tx_fifo_va, fifo)

    def call_site(self, site, *args):
        # This call may also lie inside the just-executed EXTI routine.
        # Split the block at its return even on a warm MCU.
        pc = F + site + 4
        marker = self.u.hook_add(
            UC_HOOK_CODE, lambda u, *args: u.emu_stop(), begin=pc, end=pc
        )
        try:
            self.q.call(site, *args, end=site + 4)
        finally:
            self.u.hook_del(marker)

    def arm(self, site, enabled=32):
        self.writes.clear()
        self.fifo.clear()
        self.strobes.clear()
        self.arms.clear()
        self.frames.clear()
        self.commands.clear()
        self.pulses.clear()
        self.u.mem_write(CLEAR, (67 | enabled).to_bytes(4, "little"))
        self.live = True
        self.call_site(site)
        self.live = False
        assert self.writes == [(CLEAR, 32), (SET, enabled)], (self.d, site, self.writes)
        assert not self.commands and not self.pulses
        return self.frames[:]

    def setup(self, A, B, high, linear, multi=None):
        q, u = self.q, self.u
        self.commands.clear()
        self.pulses.clear()
        self.q.set(self.ready, 1)  # Simulated charge completion between exposures
        self.prepare("both", 30)
        q.set(panel.RAM, linear)
        for i, name in enumerate((A, B, "OFF")):
            q.set(
                self.groups + i + int(not q.c),
                0 if name == "TTL" else 2 if q.c and name == "OFF" else 1,
            )
            if not q.c:
                q.set(self.enable + i + 1, int(name != "OFF"))
        if multi:
            owner, n, hz, power = multi
            q.set(self.mode, 2)
            at = self.enable + int(not q.c)
            u.mem_write(at, bytes([1 - owner, owner, 0]))
            q.set(self.power + (10 if q.c else 8), power * (8 if q.c else 6) // 10)
            q.set(self.mode - 10 - q.c, n)
            q.set(self.mode - 9 - q.c, hz)
        if q.c and self.calc:
            q.call(self.calc)
        self.frames.clear()
        # Send a real ALL refresh, including the profile, before the exposure.
        _, _, brand, sites = shoot_compact._PREP[self.d]
        q.set(self.shoot, 1)
        self.call_site(sites[-1], 80, 192, brand)
        assert self.frames[0] == bytes([169, 80, 192, brand])
        assert not self.commands and not self.pulses
        self.high = high
        q.set(self.raw - 1, 10 + 16 * high)
        u.mem_write(self.raw, bytes([INPUT[self.d][2]]) * (3 if q.c else 4))
        self.initial = self.frames[:]
        if not q.c:
            loc = F + panel.PREP[self.d][1][0] + 2
            q.set(q.word((loc & ~3) + 4 + 4 * q.byte(loc)), high)

    def round(self, A, B, high, linear, phase, caller=0):
        self.setup(A, B, high, linear)
        entry = panel.PREP[self.d][int(high) if not self.q.c else 1]
        site = entry[1 + caller % (len(entry) - 1)]
        self.inject = {"first": 0, "middle": 1, "late": None}[phase]
        data = self.arm(site)
        assert data[0] == bytes([169, 80, 179, high]) and data[-1][2:] == bytes(
            [180, 2]
        ), (self.d, data)
        assert self.arms and self.arms[0] == (0, 179)
        for i, mode in enumerate((A, B)):
            frames = [
                f[2]
                for f in data
                if f[1] == 10 + i and (f[2] == 229 or f[2] == 185 and f[3] != 255)
            ]
            assert frames == (
                ([185, 229] if linear else [185]) if mode == "TTL" else []
            ), (self.d, mode, frames, data)
        fast = high and self.d[-1] in "nf"
        local, release = self.edge(0xFFFFFFFE, pending=phase != "late")
        assert release == [b"\xd5" if fast else b"\xd5\x19"], (self.d, high, release)
        if fast:
            assert self.strobes[:2] == [52, 53] and self.strobes.count(53) == 1
        assert (
            local and local[-1] == 0 and (local[0] == 60 if high else len(local) == 2)
        ), (self.d, high, A, B, local)
        repeat = self.edge(0)
        if self.d in panel.PAIR:
            assert self.q.byte(self.raw - 1) == 0
        assert repeat == ([], []), (self.d, A, B, high, phase, repeat)
        return dict(
            device=self.d,
            A=A,
            B=B,
            high=high,
            linear=linear,
            phase=phase,
            caller=site,
            head=local,
            preload=[f.hex() for f in self.fifo],
            settings=[p.hex() for p in self.initial],
            frames=[p.hex() for p in data + release],
        )


def cases(d):
    a = Digital(d)
    for i, (A, B, high, linear, phase) in enumerate(
        product(
            ("M", "TTL"),
            ("M", "TTL", "OFF"),
            range(2),
            range(2),
            ("first", "middle", "late"),
        )
    ):
        yield a.round(A, B, high, linear, phase, i)


def receivers(rows, image):
    for r in rows:
        if r["phase"] != "middle":
            continue
        packets = [bytes.fromhex(f) for f in r["settings"] + r["frames"]]
        for g, std in product("AB", range(2)):
            addr = int(g, 16)
            unit = h._Receiver(
                image,
                ttl=True,
                group=addr,
                brand_id=packets[0][3],
                trace_hss=True,
                trace_regular=not r["high"],
            )
            if std:
                h._put(unit.u, h.ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
            for param in packets[:-1]:
                assert unit.feed(param) is None
            power = h._byte(unit.u, h.ad.RAM_M_POWER)
            ttl = unit.state()[4]
            if r[g] == "TTL":
                assert choose_measurement(
                    packets[:-1], address=addr, standard_only=std
                ) == (229 if r["linear"] and not std else 185, ttl), r
            else:
                assert power == (30 if r[g] == "M" else 255)
            length = unit.length
            result = unit.feed(packets[-1])
            if r[g] == "OFF":
                assert result is None and not unit.gates and not unit.enabled, r
            elif r["high"]:
                assert result == "HSS" and unit.enabled == [1, 0], r
            else:
                assert result == "REG" and unit.gates == [True, False], r
            yield dict(
                device=r["device"],
                group=g,
                A=r["A"],
                B=r["B"],
                high=r["high"],
                linear=r["linear"],
                standard=std,
                power=power,
                ttl=ttl,
                length=length,
                command=packets[-1].hex(),
                dispatch=result,
                gates=unit.gates,
                enabled=unit.enabled,
            )


class Verify(unittest.TestCase):
    def test_busy(self):
        for d in MODELS:
            for hs in range(2):
                with self.subTest(device=d, high=hs):
                    a = Digital(d)
                    a.setup("M", "TTL", hs, 1)
                    a.q.set(a.ready, 0)
                    a.arm(panel.PREP[d][1 if a.q.c else hs][1])
                    self.assertEqual(a.edge(), ([], []))
                    # A new preparation must release, including a different mode.
                    a.round("TTL", "M", hs, 1, "late")

    def test_digital(self):
        rx = _image("ad200proii_mask")
        for d in MODELS:
            with self.subTest(device=d):
                rows = list(cases(d))
                self.assertEqual(len(rows), 72)
                self.assertEqual(len(list(receivers(rows, rx))), 96)

    def test_every_caller(self):
        for d in MODELS:
            with self.subTest(device=d):
                a = Digital(d, 0)
                for i, (_, *sites) in enumerate(panel.PREP[d]):
                    for site in sites:
                        a.setup("M", "TTL", int(i == 1), 0)
                        frames = a.arm(site, 0)
                        self.assertTrue(any(f[2] == 180 for f in frames))
                        a.select(True)
                        a.call_site(site)
                        self.assertEqual(a.frames, frames)
                        a.select(False)


if __name__ == "__main__":
    unittest.main()
