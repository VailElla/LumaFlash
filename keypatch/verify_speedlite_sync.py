"""Drive the camera packet parsers, PC0 and local / remote gates on 16 M0 boards."""

import re
import unittest
from itertools import product

import verify_speedlite_contact as sc
import verify_speedlite_groups as sg
from families.shoot_speedlite import _C, _NORMAL
from families.speedlite_icons import BASE as base
from families.speedlite_sync import CAMERA, STATE, TAIL, F, fast_timer, tick
from speedlite_cm0_native_ttl import _dec_bl as bl
from speedlite_cm0_native_ttl import _dec_ldr_pc as ld
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PC as PC
from unicorn.arm_const import UC_ARM_REG_PRIMASK as PM
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from verify_panel_ui import _image
from verify_segment_sync import CLEAR, SET, receivers
from verify_speedlite_menu import MODELS, call


class Digital(sc.Shoe):
    def __init__(self, d, image=None):
        super().__init__(d, image)
        s, im, e = self.spec, self.image, self.ext
        self.d = d
        self.ch = k = d[-1]
        self.hss = 0
        self.c_packet = None
        self.val = e["nttl_ttl_ram"] - 1
        self.begin = F + CAMERA[d][0][0]
        self.writes = []
        self.trace = []
        self.gates = []
        self.fifo = []
        self.strobes = []
        self.inject = None
        self.flow = []

        def hook(addr, func):
            self.u.hook_add(UC_HOOK_CODE, func, begin=addr, end=addr)

        def skip(c, *_):
            c.reg_write(PC, c.reg_read(LR))

        def decoder(c, *_):
            # C has a separate SPI exchange. Supply its decoded exposure at
            # its return. Run its full metering, group and shutter code.
            self.point("decoded")
            self.set(self.val, 10 + 16 * self.hss)
            if self.c_packet is not None:
                grouped, levels = self.c_packet
                mode = self.literal(self.begin + 2)
                self.set(mode + 1, int(grouped))
                self.set(mode + 3, int(not grouped))
                self.set(self.mode, 0)
                c.mem_write(self.mode + 1, bytes(4))
                # Neutral preflash references avoid saturation in the
                # native grouped transform (sample + 160 - reference).
                c.mem_write(self.literal(self.begin + 0x88), bytes([160]) * 5)
                c.mem_write(self.val + 1, levels)
            skip(c)

        def fifo(c, *_):
            self.check_preload()
            self.fifo.append(bytes(c.mem_read(c.reg_read(R0), c.reg_read(R0 + 1))))
            skip(c)

        def cmd(c, *_):
            op = c.reg_read(R0)
            self.strobes.append(op)
            if op == 53:
                assert self.fifo == [b"\xd5"]
                self.rf.append("d5")
            skip(c)

        # Bind PWM, retaining the real PB4 pulse train. Stub the asynchronous ADC readout.
        for o in re.finditer(b"\x10\xb5.\x4a\x40\x1e\x13\x68\xd8\x62", im):
            self.set(self.literal(base + o.start() + 2), 0x40010000, 4)
        if k == "c":
            for off in (0x66, 0x6A):
                hook(bl(im, self.begin + off), skip)
            hook(bl(im, self.begin + 46), decoder)
        for x in re.finditer(b"\x7f\xb5[\x0c\x14]\x22.\x49.\x48", im):
            hook(base + x.start(), skip)
        if k in "nf":
            fast = bl(im, F + sg.LOOPS[d][2] + 0x52)
            hook(bl(im, fast + 24), fifo)
            hook(s["write_cmd"], cmd)
            hook(s["write_reg"], skip)
        ds = s["delay_us"] - base
        for x in re.finditer(re.escape(im[ds : ds + 48]), im):
            hook(x.start() + base, skip)
        if sg.LOOPS[d][-1]:
            hook(F + sg.LOOPS[d][-1], skip)

        def wr(c, acc, addr, sz, val, _):
            if addr in (0x48000418, 0x48000428) and val == 16:
                on = addr == 0x48000418
                if on or self.gates and self.gates[-1]:
                    self.gates.append(on)
            if addr in (SET, CLEAR):
                self.writes.append((addr, val))
            if addr == self.val:
                self.trace.append((val, len(self.writes)))
                if val in (10, 26) and self.inject is not None:
                    self.point("decoded")

        def path(c, addr, *_):
            if self.inject is None:
                return
            if c.reg_read(R0 + 1) == 179:
                self.point("first")
            if c.reg_read(R0 + 1) == 180:
                self.point("middle")
            self.flow.append((c.reg_read(R0 + 1), len(self.writes), c.reg_read(PM)))

        self.u.hook_add(UC_HOOK_MEM_WRITE, wr)
        hook(e["rf_tx_a9"], path)
        if k in "fop":
            self.clock = tick(im)
            self.u.mem_write(STATE, im[32:40])

    def check_preload(self):
        assert self.writes == [(CLEAR, 32)] and self.rf[-1] == "a950b402"

    def parse(self, site):
        call(self.u, site, end=site + 4)

    def literal(self, addr):
        return ld(self.image, addr)[1]

    def point(self, phase):
        assert self.writes == [(CLEAR, 32)] and not self.gates and not self.fifo, (
            self.d,
            phase,
            self.writes,
        )
        if self.inject == phase:
            self.set(0x40010414, 1)

    def edge_at(self, t, late):
        if self.ch in "fop":
            self.set(self.clock, t, 4)
        if not late:
            assert self.u.mem_read(0x40010414, 1) == b"\1"
        self.gates.clear()
        out, _ = self.edge()
        self.set(0x40010414, 0, 4)
        return self.gates[:], out

    def start(
        self,
        high,
        A="M",
        B="TTL",
        linear=1,
        phase="late",
        enabled=32,
        center=False,
        variant=0,
        multi=None,
        head_ttl=False,
    ):
        d, k = self.d, self.ch
        a = self.begin
        v = sg.SAMPLES[k]
        u = self.u
        self.hss = high
        self.configure(3, 30)
        self.set(self.ready, 1)
        self.set(self.shoot, 1)
        self.set(self.flags, linear + 16 * center)
        self.set(0x40010414, 0, 4)
        self.fifo.clear()
        self.strobes.clear()
        first = int(k != "c")
        for i, t in enumerate((A, B, "OFF")):
            self.set(
                self.mode + 1 + first + i,
                0 if t == "TTL" else 2 if not first and t == "OFF" else 1,
            )
            self.set(self.power + first + i, 30 if t != "OFF" else 255)
            self.set(self.active + first + i, int(t != "OFF"))
        if head_ttl:
            self.set(self.mode, high * 16)
            self.set(self.mode + 1, 0)
            self.set(self.active, 1)
        if multi:
            owner, n, hz, power = multi
            self.set(self.mode, 2)
            self.set(self.mode + 25, power)
            self.set(self.mode + 35, n)
            self.set(self.mode + 36 + 2 * (k == "c"), hz)
            self.set(self.active + first, 1 - owner)
            self.set(self.active + first + 1, owner)
        if self.compute:
            call(self.u, self.compute)
        self.rf.clear()
        if k == "c":
            site = F + _C[d]
            call(u, site, 80, 192, 1, end=site + 4)
        else:
            call(u, F + _NORMAL[d][0])
        initial = self.rf.copy()
        self.rf.clear()
        self.set(CLEAR, 3 | enabled, 4)

        def literal(off):
            return self.literal(a + off)

        if k == "c":
            self.set(literal(2) + 6, 1)
            self.set(self.role + 2, 1)
            self.set(literal(2) + 1, int(not multi))
            self.set(literal(2) + 3, int(bool(multi)))
            u.mem_write(self.val + 1, bytes([v]) * 4)
        elif k == "n":
            self.set(literal(2) + 14, 0xD4)
            u.mem_write(literal(4), bytes([0, 8 * high, v, v, v, v, 0]))
        elif k == "s":
            buf = literal(8)
            self.set(buf + 1, 0x80 if multi else 0)
            self.set(buf + 5, 128 * high)
            self.set(buf + 7, 128)
            self.set(buf + 9, 32 + v)
        elif k == "f":
            self.set(literal(12) + 1, 1)
            u.mem_write(literal(12) + 36, bytes([3, v, 0, high]))
        elif k == "o":
            u.mem_write(literal(6) + 1, bytes([3, v + high * 128]))
        elif k == "p":
            u.mem_write(literal(2) + 2, bytes([v % 16, v // 16]))
            self.set(literal(4), high)
        self.gates.clear()
        self.trace.clear()
        self.writes.clear()
        self.flow.clear()
        sites = CAMERA[d][0][1:]
        site = F + sites[variant % len(sites)]
        self.inject = phase
        self.parse(site)
        self.inject = None
        return initial, self.rf[:], self.fifo, self.strobes

    def round(self, A, B, high, linear, phase, i):
        settings, frames, preload, strobes = self.start(
            high, A, B, linear, phase, variant=i
        )
        assert self.writes == [(CLEAR, 32), (SET, 32)] + [(SET, 0)] * (self.d in TAIL)
        assert self.flow and all(x[1] == 1 for x in self.flow)
        assert not self.gates and settings[0].startswith("a950c0")
        assert frames.count("a950b30" + str(high)) == 1 and frames[-1] == "a950b402", (
            self.d,
            frames,
        )
        for j, m in enumerate((A, B)):
            got = [
                int(p[4:6], 16)
                for p in frames
                if int(p[2:4], 16) == 10 + j
                and p[4:6] in ("b9", "e5")
                and p[6:] != "ff"
            ]
            assert got == ([185, 229] if linear else [185]) * (m == "TTL"), (
                self.d,
                A,
                B,
                frames,
            )
        for f in frames:
            if f.startswith("a950e0"):
                assert int(f[-2:], 16) & 1 == high, (self.d, frames)
        fast = high and self.ch in "nf"
        assert preload == ([b"\xd5"] if fast else [])
        head, release = self.edge_at(0xFFFFFFFE, phase == "late")
        assert release == (["d5"] if fast else ["d519"]), (self.d, A, B, high, release)
        if fast:
            assert strobes[:2] == [52, 53] and strobes.count(53) == 1
        assert (
            head
            and head == [True, False] * (len(head) // 2)
            and (len(head) > 2 if high else len(head) == 2)
        ), (self.d, high, head)
        assert self.edge_at(0, True) == ([], []), (self.d, "repeat")
        return dict(
            device=self.d,
            A=A,
            B=B,
            high=high,
            linear=linear,
            phase=phase,
            head=len(head) // 2,
            settings=settings,
            frames=frames + release,
            preload=[p.hex() for p in preload],
        )


def cases(d):
    a = Digital(d)
    for i, values in enumerate(
        product(
            ("M", "TTL"),
            ("M", "TTL", "OFF"),
            range(2),
            range(2),
            ("decoded", "first", "middle", "late"),
        )
    ):
        yield a.round(*values, i)


def c_packets(d, image=None):
    c = Digital(d, image)
    for grouped, high, linear, change in product(
        range(2), range(2), range(2), range(5)
    ):
        raw = bytearray([128, 142, 148, 170])
        if change < 4:
            raw[change] += 4
        c.c_packet = grouped, bytes(raw)
        _, frames, _, _ = c.start(high, "TTL", "TTL", linear, "first")
        assert frames.count(f"a950b30{high}") == 1 and frames[-1] == "a950b402"
        expected = list(raw if grouped else [raw[0]] * 3)
        for key, levels in (("b9", expected), ("e5", expected if linear else [])):
            assert [f for f in frames if f[4:6] == key] == [
                f"a9{10 + i:02x}{key}{v:02x}" for i, v in enumerate(levels)
            ], (d, grouped, high, frames, expected)
        assert [f for f in frames if f.startswith("a950e0")] == [f"a950e01{high}"] * (
            linear * len(expected)
        ), (d, grouped, high, frames)
        yield dict(
            device=d,
            grouped=grouped,
            high=high,
            linear=linear,
            inputs=list(raw),
            levels=expected,
            frames=frames,
        )


class Verify(unittest.TestCase):
    def test_c_packet_layout_is_independent_of_sync(self):
        for d in _C:
            with self.subTest(device=d):
                self.assertEqual(len(list(c_packets(d))), 40)

    def test_sync(self):
        image = _image("ad200proii_mask")
        for d in MODELS:
            with self.subTest(device=d):
                rows = list(cases(d))
                self.assertEqual(len(rows), 96)
                self.assertEqual(len(list(receivers(rows, image))), 96)

    def test_multiple_and_group_swap(self):
        for d in MODELS:
            with self.subTest(device=d):
                a = Digital(d)
                a.round("M", "TTL", 1, 1, "middle", 0)
                a.round("TTL", "OFF", 0, 0, "decoded", 1)
                if a.ch == "o":
                    # The other O parser is entered by a MULTI refresh.
                    parser, site = CAMERA[d][1]
                    a.set(a.mode, 2)
                    a.set(a.literal(F + parser + 0x24) + 5, 15)
                    a.rf.clear()
                    a.writes.clear()
                    a.inject = "first"
                    call(a.u, F + site, end=F + site + 4)
                    self.assertEqual(a.rf[:3], ["a950c004", "a950b102", "a950b301"])
                    self.assertEqual(a.rf[-1], "a950b402")
                    self.assertEqual(a.writes, [(CLEAR, 32), (SET, 32)])
                    self.assertFalse(a.gates)

    def test_reject_and_replace(self):
        for d in MODELS:
            a = Digital(d)
            fast = a.ch in "nf"
            for high, blocker in product(range(2), ("busy", "charge", "level")):
                with self.subTest(device=d, high=high, reason=blocker):
                    a.start(high)
                    self.assertEqual(a.edge(pending=0), ([], []))
                    self.assertEqual(a.edge(pending=2), ([], []))
                    self.assertEqual(a.u.mem_read(a.val, 1)[0], 10 + 16 * high)
                    a.set(a.busy, int(blocker == "busy"))
                    a.set(a.ready, int(blocker != "charge"))
                    if blocker == "level" and a.ch == "c":
                        a.set(0x48000410, 0, 4)
                    self.assertEqual(a.edge(level=int(blocker == "level")), ([], []))
                    self.assertEqual(a.u.mem_read(a.val, 1)[0], 0)
                    if fast and high:
                        self.assertEqual(a.strobes, [52, 54, 59])
                        self.assertEqual(
                            a.u.mem_read(fast_timer(a.image, a.spec), 1)[0], 0
                        )
                    a.set(a.ready, 1)
                    a.set(a.busy, 0)
                    a.set(0x48000410, 256, 4)
                    self.assertEqual(a.edge_at(1, True), ([], []))
                    a.round("TTL", "M", 0, 0, "middle", 0)
            # Also drop an HSS exposure without ever delivering PC0.
            a.start(1)
            a.round("TTL", "OFF", 0, 1, "decoded", 1)
            if fast:
                self.assertEqual(a.strobes, [54, 59])

    def test_remote_only(self):
        for d in MODELS:
            with self.subTest(device=d):
                a = Digital(d)
                a.start(0)
                a.set(a.role + 2 if a.ch == "c" else a.active, 0)
                self.assertEqual(a.edge_at(0, True), ([], ["d519"]))
                self.assertEqual(a.edge_at(1, True), ([], []))

    def test_preserve(self):
        for d in MODELS:
            with self.subTest(device=d):
                a = Digital(d)
                _, data, _, _ = a.start(0, center=True)
                self.assertFalse(data or a.writes)
                a.start(1, enabled=0)
                self.assertEqual(
                    a.writes, [(CLEAR, 32), (SET, 0)] + [(SET, 0)] * (d in TAIL)
                )


if __name__ == "__main__":
    unittest.main()
