"""Execute the XMEGA shoe vectors, EEPROM routines and A9/D5 transport."""

from __future__ import annotations

import unittest
from itertools import product

from verify_panel_ui import _image
from verify_trigger_contact import receive
from verify_x1t_avr import Bench, stop

# Port input, bit, digital link, sync, busy, mode, power, physical ISR,
# D5 transport, countdown, foreground settings update, timer/wait functions.
BOARDS = {
    "x1tc": (
        0x768,
        1,
        0x23B8,
        0x2367,
        0x231D,
        0x23CF,
        0x2404,
        0x98A2,
        0xA794,
        0x9D78,
        (0xAF6E, 0xB01C),
        (0x9B56, 0x10D6, 0x10AA),
    ),
    "x1tn": (
        0x688,
        3,
        0x26B4,
        0x2645,
        0x25ED,
        0x26D5,
        0x2715,
        0x9A40,
        0xB50C,
        0xA46E,
        (0xB8AA, 0xB926),
        (0xAF24, 0xA350, 0x181A, 0xD0E, 0xCE2, 0xB71C),
    ),
    "x1ts": (
        0x768,
        1,
        0x2210,
        0x21BC,
        0x2188,
        0x2221,
        0x224A,
        0x6F38,
        0x7D1A,
        0x74F2,
        (0x8862, 0x8918),
        (0x7468, 0x76BA, 0x768A, 0x7416),
    ),
}
# Native load/save, dirty flag, NVM I/O, EEPROM location.
NVM = {
    "x1tc": (0x5712, 0x5D12, 0x22FC, 0xFC8, (0, 39)),
    "x1tn": (0x6550, 0x69B2, 0x2566, 0xBCC, (0, 40)),
    "x1ts": (0x3F58, 0x43E2, 0x2150, 0xB14, (2, 21)),
}


class Shoe:
    def __init__(self, d, ar, linear):
        self.q = q = Bench(d, ar)
        self.d = d
        (
            self.pin,
            self.bit,
            self.link,
            self.sync,
            self.busy,
            self.mode,
            self.power,
            self.irq,
            self.d5,
            self.clock,
            self.poll,
            self.waits,
        ) = BOARDS[d]
        self.base = q.s["settings_base"]
        self.shoot = self.base + (9 if d == "x1tn" else 8)
        q.mem[(0, 0)], q.mem[(0, 1)] = 0x3C, 0x5D
        if linear:
            q.edit(q.first)
        self.linear = linear
        self.setting(1)

    def setting(self, on):
        q = self.q
        load, save, flag, wait, slot = NVM[self.d]
        q.u.stubs[wait] = lambda _: None
        q.frames.clear()
        q.edit(1, not on)
        q.u.sram[flag] = 1
        q.run(save)
        assert q.mem[slot] == on
        q.u = self.u = q.new()
        u = self.u
        for addr in (wait, *self.waits):
            u.stubs[addr] = lambda _: None
        u.stubs[self.d5] = q.capture
        q.run(load)
        self.mem = mem = u.sram
        assert mem[self.base + 1] == on and mem[q.state] == self.linear and not q.frames
        mem[self.link] = 1
        mem[self.sync] = 10
        mem[self.mode : self.mode + 5] = bytes([1, 6, 6, 6, 6])
        mem[self.pin] = 0

    def edge(self, high=False):
        u = self.u
        q = self.q
        q.frames.clear()
        regs = u.regs[:]
        q.run(0x97A2 if high else self.irq)
        assert u.sp == 0x3FFF and regs == u.regs, (
            q.d,
            hex(u.sp),
            [(i, x, y) for i, (x, y) in enumerate(zip(regs, u.regs)) if x != y],
        )
        return [bytes(f[:2]) for f in q.frames]

    def recharge(self):
        assert self.mem[self.busy] == 5
        for value in reversed(range(5)):
            self.q.run(self.clock, self.clock + 10)
            assert self.mem[self.busy] == value


def contact(d, rx):
    for ar, linear, offset, p in product(
        (False, True), range(2), (0, 1, 6), (30, 50, 70)
    ):
        a = Shoe(d, ar, linear)
        q = a.q
        mem = a.mem
        mem[q.e["gr_ram"]] = offset
        mem[a.power] = q.unit * (p // 10)
        q.run(*a.poll)
        params = [bytes(f) for f in q.frames]
        address = (10 + offset) % 16
        assert (
            bytes((169, address, 188, p)) in params
            and bytes((169, address + 1, 188, 255)) in params
        ), (d, params)
        for pos, value in (
            (a.pin, 1 << a.bit),
            (a.busy, 1),
            (a.base + 4, 1),
            (a.shoot, 1),
            (a.shoot + 1, 1),
            (a.sync, 8),
            (a.sync, 26),
            (a.mode, 0),
            (a.mode, 6),
            (a.mode + 4, 0),
        ):
            before = mem[pos]
            mem[pos] = value
            assert not a.edge(), (d, hex(pos))
            mem[pos] = before
        if d == "x1tc":
            mem[a.sync] = 26
            assert not a.edge(True)
            mem[a.sync] = 10
        packets = a.edge()
        copies = {"x1tc": 3, "x1tn": 1, "x1ts": 2}[d]
        assert packets == [b"\xd5\x09"] * copies + (
            [b"\xd5\x21"] if d != "x1tc" else []
        ), packets
        assert not a.edge()
        a.recharge()
        assert a.edge() == packets
        width = receive(rx, params, packets, p, address)
        yield dict(
            device=d,
            ar=ar,
            linear=linear,
            address=address,
            power=p,
            main=[f.hex() for f in packets],
            width=width,
        )


def digital(d, *, all_shoot=False, meter_b=False, after_main=None, bank=0):
    for ar, linear, hss, inject in product(
        (False, True), range(2), range(2), (0, 1, 2)
    ):
        a = Shoe(d, ar, linear)
        a.setting(0)
        q = a.q
        mem = a.mem
        pin = a.pin
        mem[q.e["gr_ram"]] = bank
        mem[pin + 1] = 14
        mem[0x649] = 15
        if all_shoot:
            mem[a.shoot] = 1
        for cycle in range(2):
            q.frames.clear()
            modes = [0, 6, 6, 6, 6] if all_shoot else [0, 1, 6, 1, 1]
            if meter_b:
                modes[:2] = [1, 0]
            mem[a.mode : a.mode + 5] = bytes(modes)
            mem[pin] = 1 << a.bit
            mem[a.sync] = 10
            if d == "x1tc":
                mem[a.sync] = 26 if hss else 10
                mem[0x23D6] = mem[0x23E3] = 1
                mem[0x234E] = 0x12
                entry = 0xA8DE
            elif d == "x1tn":
                mem[0x262F] = hss
                a.u.stubs[0xD298] = stop
                q.run(0xD230)
                entry = 0xB73C
            else:
                mem[0x21B6] = 5
                mem[0x21A9] = hss
                q.run(0x838E)
                entry = 0x85C6 if hss else 0x842A
            settings = q.frames.copy() if all_shoot else []
            q.frames.clear()

            other = mem[0x649]

            def capture(cpu):
                q.capture(cpu)
                assert mem[pin + 1] == 12 and mem[0x649] == (
                    other & 0xF3 if d == "x1tc" else other
                )
                if (
                    len(q.frames) == 1
                    and inject == 0
                    or q.frames[-1][2] == 180
                    and inject == 1
                ):
                    mem[pin] = 0
                    mem[pin + 4] = 1

            a.u.stubs[q.e["send_a9_tx"]] = capture
            q.run(entry)
            a.u.stubs[q.e["send_a9_tx"]] = q.capture
            assert mem[pin + 1] == 14 and mem[0x649] == other and a.u.sp == 0x3FFF
            assert bool(mem[pin + 4]) == (inject != 2)
            frames = q.frames.copy()
            assert (169, 80, 179, hss) in frames and frames[-1] == (169, 80, 180, 2), (
                d,
                frames,
            )
            assert [f[2] for f in frames if f[1] == (10 + bank + meter_b) % 16 and f[2] in (185, 229)] == (
                [185, 229] if linear else [185]
            ), (d, frames)
            start = frames.index((169, 80, 179, hss))
            assert frames.count((169, 80, 179, hss)) == 1
            stop_at = frames.index((169, 80, 180, 2))
            assert all(start < i < stop_at for i, f in enumerate(frames) if f[2] in (185, 229)), frames
            mem[pin] = 0
            commands = a.edge(d == "x1tc" and hss)
            assert (
                commands == [b"\xd5\x19"] * (1 if d == "x1tn" else 2) and not a.edge()
            ), (d, commands)
            mem[pin + 4] = 0  # W1C
            a.recharge()
            if after_main:
                after_main(a, frames, hss, linear)
            yield dict(
                device=d,
                ar=ar,
                linear=linear,
                high=hss,
                inject=inject,
                cycle=cycle,
                settings=settings,
                frames=frames,
                main=[p.hex() for p in commands],
            )


class SegmentAVR(unittest.TestCase):
    def test_foreground_range_change(self):
        for d, native, rev in product(BOARDS, (0, 1), (False, True)):
            with self.subTest(d=d, native=native, rev=rev):
                a = Shoe(d, rev, True)
                b, mem = a.q, a.mem
                mem[a.base + 5] = native
                mem[a.mode : a.mode + 5] = bytes([1, 6, 0, 1, 1])
                mem[b.state] = 7
                old = 10 * b.unit
                low = (7 + native) * b.unit
                mem[a.power : a.power + 5] = bytes([old, old, old, 254, old - 1])
                self.assertEqual(b.edit(b.first + 1, rev), 5)
                self.assertEqual(mem[a.power : a.power + 5], bytes([low, old, old, 254, old - 1]))
                self.assertEqual(b.edit(b.first + 2, not rev), 1)
                self.assertEqual(mem[a.power : a.power + 5], bytes([low, old, old, 0, old - 1]))
                self.assertFalse(b.frames)
                b.run(*a.poll)
                radio = [(g, p) for _, g, cmd, p in b.frames if cmd == 188]
                self.assertIn((10, (7 + native) * 10), radio)
                self.assertIn((11, 255), radio)
                self.assertIn((13, 0), radio)
                self.assertIn((14, 255), radio)
                self.assertEqual(mem[a.mode : a.mode + 5], bytes([1, 6, 0, 1, 1]))
                b.edit(b.first + 1)
                b.edit(b.first + 2)
                self.assertEqual(mem[a.power : a.power + 5], bytes([low, old, old, 0, old - 1]))

    def test_manual(self):
        rx = _image("ad200proii_mask")
        for d in BOARDS:
            with self.subTest(device=d):
                cases = list(contact(d, rx))
                self.assertEqual(len(cases), 36)
                w = [r["width"] for r in cases]
                self.assertTrue(w[0] > w[1] > w[2] > 0 and w == w[:3] * 12)

    def test_sync(self):
        for d in BOARDS:
            with self.subTest(device=d):
                self.assertEqual(len(list(digital(d))), 48)


if __name__ == "__main__":
    unittest.main()
