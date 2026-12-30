"""Long-press conversion through the actual XPro camera, IRQ and TCM call sites."""

import struct
import unittest
from itertools import product

from exposure import Target
from families.xpro_meter import METER
from families.xpro_panel import RAM
from verify_key_sync import _END, F, R, Shot, _run
from verify_shoot_trigger import _cpu, _reg
from verify_xpro_panel import build

from devices import load


class Capture(Shot):
    def __init__(self, d, linear=True, modes=bytes(5), include_linear=True):
        super().__init__(d, build(d, include_linear)[1], int(linear), tuple(modes))
        _, button, table, draft, channel, tick, sync, *_ = METER[d]
        self.table = F + table
        self.site = F + button
        self.count = 3 if d == "xpron" else 5
        self.valid_mask = (1 << self.count) - 1
        self.modes = self.cfg - 54
        self.powers = self.cfg - 38
        self.channel = R + channel
        self.clock = R + tick
        self.draft = R + draft
        self.sync = R + sync if sync else RAM + 26
        self.sensor = self.cfg + {"xproc": 76, "xpros": 94}.get(d, 54)
        self.gain = {"xproc": 148, "xpros": 32, "xprop": 96}.get(d, 48)
        self.u.mem_write(self.sensor, bytes([self.gain] * 5))

    def read(self, addr, size=1):
        return bytes(self.u.mem_read(addr, size))

    def take(self):
        assert _run(self.u, self.site, self.site + 4) == self.site + 4
        return self.read(self.modes, 5), self.read(self.powers, 5)

    def stamp(self, tick):
        self.u.mem_write(self.clock, struct.pack("<I", tick & 0xFFFFFFFF))

    def standard(self, raw):
        scaled = (
            max(raw - (128 if self.d == "xproc" else 0), 0)
            * 10
            // {"xproc": 8, "xpron": 12}.get(self.d, 10)
        )
        return self.read(self.table + min(80, scaled))[0]


class XProConversion(unittest.TestCase):
    def test_shared_x3_grid(self):
        from families.xpro_panel_code import GRID
        from verify_shoot_trigger import _run as run_grid

        cpu = _cpu()
        cpu.mem_write(F, GRID)
        for value, floor, step, enabled in product(range(241), (70, 80, 90, 100, 130), (0, 1), (0, 1)):
            for index, arg in enumerate((value, step, floor, step if enabled else 1 - step)):
                _reg(cpu, index, arg)
            self.assertEqual(run_grid(cpu, F), _END)
            level = min(value, floor)
            if enabled:
                whole, rem = divmod(level, 10)
                level = min(floor, whole * 10 + (0, 0, 3, 3, 3, 7, 7, 7, 7, 10)[rem])
            self.assertEqual(_reg(cpu, 0), level, (value, floor, step, enabled))

    def test_separate_c_caller(self):
        for tx in (False, True):
            for i, site in enumerate((0xD936, 0xDA8E)):
                a = Capture("xproc", tx)
                packets = a.prepare(0, site=site, phase="last")
                self.assertEqual(a.read(RAM + 3), b"\x1f")
                self.assertEqual(a.read(RAM + 32, 5), bytes([a.gain]) * 5)
                self.assertEqual(
                    sum(p[4:6] == ("e5" if tx else "b9") for p in packets), 5
                )
                if not i:
                    levels = a.take()
                else:
                    self.assertEqual(a.take(), levels)

    def test_native_calibration(self):
        for d in METER:
            a = Capture(d, False)
            ref = _cpu()
            ref.mem_write(a.base, build(d)[0])
            entry = F + METER[d][0]
            for value in range(256):
                ref.mem_write(a.modes, bytes(5))
                ref.mem_write(a.draft, bytes([value] * 5))
                self.assertEqual(_run(ref, entry), _END)
                _reg(a.u, 0, value)
                self.assertEqual(_run(a.u, entry), _END)
                self.assertEqual(
                    (_reg(a.u, 0), a.standard(value)),
                    (ref.mem_read(a.powers, 1)[0],) * 2,
                    (d, value),
                )

    def test_actual_main_then_unfired_preparation(self):
        for d, high, tx in product(METER, (0, 1), (0, 1)):
            with self.subTest(model=d, hss=high, linear=tx):
                a = Capture(d, tx)
                packets = a.prepare(high, phase="first")
                self.assertEqual(a.read(RAM + 3), bytes([a.valid_mask]))
                samples = a.read(a.draft, a.count)
                if tx:
                    samples = bytes(
                        next(
                            int(p[-2:], 16)
                            for p in packets
                            if p.startswith(f"a9{10 + i:02x}e5")
                        )
                        for i in range(a.count)
                    )
                self.assertEqual(a.read(RAM + 32, a.count), samples)
                levels = [
                    Target.linear(v).manual() if tx else a.standard(v) for v in samples
                ]
                self.assertLessEqual(max(levels), 70)
                a.u.mem_write(a.sensor, bytes([a.gain + 6] * 5))
                a.prepare(high)
                a.u.mem_write(a.shot, b"\0")
                # A preflash/cancelled round cannot replace any committed slot.
                self.assertEqual(a.read(RAM + 32, a.count), samples)
                self.assertEqual(
                    a.take(),
                    (
                        bytes([1] * a.count + [0] * (5 - a.count)),
                        bytes(levels + [50] * (5 - a.count)),
                    ),
                )

    def test_no_main_no_conversion_and_cancelled_radio(self):
        for d, tx in product(METER, (0, 1)):
            for action in ["blank", "half", "cancel", "preflash", "test"]:
                with self.subTest(model=d, tx=tx, action=action):
                    a = Capture(d, tx)
                    if action != "blank":
                        a.prepare(0)
                        a.u.mem_write(a.shot, b"\0")
                    if action in ("cancel", "preflash", "test"):
                        cmd, val = {
                            "cancel": (0xB4, 0),
                            "preflash": (0xB3, 3),
                            "test": (0xB3, 0),
                        }[action]
                        for i, v in enumerate([80, cmd, val]):
                            _reg(a.u, i, v)
                        self.assertEqual(_run(a.u, a.send), _END)
                        self.assertEqual(a.read(RAM + 1), b"\0")
                    self.assertEqual(a.take(), (bytes(5), bytes([50] * 5)))

    def test_standard_only_build_with_saved_preference(self):
        for d in METER:
            for index, (_, *sites) in enumerate(Capture(d).routines):
                for site in sites:
                    with self.subTest(device=d, site=hex(site)):
                        a = Capture(d, True, include_linear=False)
                        packets = a.prepare(index, site=site, phase="last")
                        self.assertFalse(any(p[4:6] == "e5" for p in packets))
                        self.assertEqual(a.read(RAM + 3), bytes([a.valid_mask]))
                        expected = bytes(
                            a.standard(v) for v in a.read(a.draft, a.count)
                        )
                        self.assertEqual(a.take()[1][: a.count], expected)

    def test_clock_wrap_and_late_strobe(self):
        for d, age in product(METER, (0, 250, 251)):
            a = Capture(d)
            a.stamp(-12)
            a.prepare(1)
            a.stamp(-12 + age)
            a.interrupt()
            self.assertEqual(
                a.read(RAM + 3), bytes([a.valid_mask if age <= 250 else 0]), (d, age)
            )

    def test_incompatible_calibration_group_or_link(self):
        for d, change in product(
            METER,
            (
                "channel",
                "id",
                "profile",
                "protocol",
                "wide",
                "key",
                "sync",
                "pin",
                "fec",
                "mode",
            ),
        ):
            with self.subTest(model=d, change=change):
                a = Capture(d)
                a.prepare(0, phase="last")
                key = load(d).SPEC
                addresses = {
                    "channel": a.channel,
                    "id": a.cfg + 9,
                    "profile": a.cfg + 10,
                    "protocol": RAM,
                    "wide": a.cfg + 5,
                    "key": key.flag_addr if d == "xprop" else key.key_flag_addr,
                    "sync": a.sync,
                    "pin": RAM,
                    "fec": a.cfg - 6,
                    "mode": a.modes,
                }
                addr = addresses[change]
                a.u.mem_write(
                    addr,
                    bytes([a.read(addr)[0] ^ {"mode": 2, "pin": 8}.get(change, 1)]),
                )
                modes, levels = a.take()
                if change in ("fec", "mode"):
                    self.assertEqual(
                        modes,
                        bytes(
                            [2 if change == "mode" else 0]
                            + [1] * (a.count - 1)
                            + [0] * (5 - a.count)
                        ),
                    )
                    self.assertEqual(levels[0], 50)
                else:
                    self.assertEqual((modes, levels), (bytes(5), bytes([50] * 5)))

    def test_group_swap_and_limits(self):
        for d in METER:
            with self.subTest(model=d):
                a = Capture(d, modes=(0, 2, 2, 1, 2))
                a.prepare(0, phase="late")
                self.assertEqual(a.read(RAM + 3), b"\1")
                a.u.mem_write(a.modes, b"\2\0")
                a.u.mem_write(a.sensor, bytes([a.gain + 4] * 5))
                a.prepare(0, phase="last")
                self.assertEqual(a.read(RAM + 3), b"\3")
                a.u.mem_write(a.modes, b"\0")
                readings = a.read(RAM + 32, 2)
                self.assertNotEqual(*readings)
                self.assertEqual(
                    a.take(),
                    (
                        bytes([1, 1, 2, 1, 2]),
                        bytes([Target.linear(v).manual() for v in readings] + [50] * 3),
                    ),
                )
        for d, raw in (("xpros", 16), ("xprop", 48)):
            for extend in (0, 2):
                a = Capture(d)
                a.u.mem_write(RAM, bytes([extend + 1]))
                a.u.mem_write(a.sensor, bytes([raw] * 5))
                a.prepare(0, phase="late")
                level = Target.linear(a.read(RAM + 32)[0]).manual()
                self.assertGreater(level, 70, (d, level))
                self.assertLessEqual(level, 100)
                self.assertEqual(
                    a.take(),
                    (bytes([bool(extend)] * 5), bytes([level if extend else 50] * 5)),
                )


if __name__ == "__main__":
    unittest.main()
