"""V860II-N G3 V2.0 PC0, local gate, master and digital preparation."""

from __future__ import annotations

import struct
import unittest
from itertools import product

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PRIMASK as PRIMASK
from verify_g3_panel import FRAME, POWER, PREF, SP, Bench, D, R
from verify_panel_ui import R0, R1, F, _image
from verify_segment_sync import CLEAR, SET, receivers
from verify_trigger_contact import receive


class Shoe(Bench):
    def __init__(self, low=True):
        super().__init__(low)
        u = self.uc
        u.mem_map(0x48000000, 0x20000)
        u.mem_write(R + 0x6E8, struct.pack("<I", 0x40010000))
        self.hook(0x8D74, self.skip)
        u.mem_write(R + 0x3B6, struct.pack("<H", 500))
        u.mem_write(R + 0x44A, struct.pack("<H", 495))
        self.commands = []
        self.gates = []
        self.durations = []
        self.writes = []
        self.fifo = []
        self.inject = None
        self.row = 13 + int(low)

        def delay(cpu, addr, *_):
            if addr == F + 0x13E30 and self.gates and self.gates[-1]:
                self.durations.append(cpu.reg_read(R0))
            self.skip(cpu)

        def send(cpu, addr, *_):
            self.commands.append(bytes(cpu.mem_read(FRAME, 2)))
            self.skip(cpu)

        def preload(cpu, addr, *_):
            assert self.writes == [(CLEAR, 32)] and self.frames[-1][2:] == (180, 2)
            self.fifo.append(bytes(cpu.mem_read(cpu.reg_read(R0), cpu.reg_read(R1))))
            self.skip(cpu)

        def fast(cpu, *_):
            assert self.fifo == [b"\xd5"]
            self.commands.append(self.fifo[0])

        for fn in (0x13DA0, 0x13E30, 0x13E54):
            self.hook(fn, delay)
        self.hook(0x12238, send)
        self.hook(0x121D0, fast)
        self.hook(0x1441C, preload)

        def gate(cpu, access, addr, size, value, data):
            if value == 64:
                # HSS teardown redundantly deasserts PC6. Record edges.
                on = addr == 0x48000818
                if on or self.gates and self.gates[-1]:
                    self.gates.append(on)

        u.hook_add(UC_HOOK_MEM_WRITE, gate, begin=0x48000818, end=0x48000828)
        u.hook_add(
            UC_HOOK_MEM_WRITE,
            lambda u, k, p, s, v, c: self.writes.append((p, v)),
            begin=SET,
            end=CLEAR,
        )
        self.set(R + 0x402, 1)
        self.set(R + 0x44C, 1)
        self.set(R + 0x461, 1)
        self.set(R + 0x45C, 30)
        u.mem_write(R + 0x457, bytes((88, 88, 88)))

    def frame(self, u, *_):
        if self.inject is not None:
            assert self.writes == [(CLEAR, 32)] and not self.gates and not self.commands
            if self.inject == len(self.frames):
                self.set(0x40010414, 1)
        super().frame(u)

    def choose(self, on):
        self.menu(self.row, 1, on)
        data = self.save()
        self.set(PREF, 0)
        assert self.load(data) & 8 == 8 * on and not self.commands and not self.gates

    def edge(self, tick=0, pending=False):
        self.uc.mem_write(R + 0x60C, struct.pack("<I", tick))
        self.durations.clear()
        self.gates.clear()
        self.commands.clear()
        if pending:
            assert self.byte(0x40010414) & 1
        else:
            self.set(0x40010414, 1)
        self.invoke(self.word(F + 0x3000 + 21 * 4) & ~1)
        self.set(0x40010414, 0)
        assert not self.uc.reg_read(PRIMASK) and self.uc.reg_read(SP) == self.stack
        assert self.gates == [True, False] * (len(self.gates) // 2)
        return self.durations[:], self.commands[:]

    def groups(self, where, p=30):
        self.set(R + 0x431, 0 if where == "local" else 3)
        self.uc.mem_write(R + 0x445, bytes([int(where != "remote"), 1, 0, 0]))
        self.uc.mem_write(R + 0x403, bytes([1] * 3))
        self.uc.mem_write(POWER, bytes([p * 6 // 10, p * 6 // 10, 6, 6]))
        self.frames.clear()
        if where != "local":
            self.invoke(0xF7C8)
        return [bytes(t) for t in self.frames]

    def arm(self, high, phase):
        self.fifo.clear()
        self.commands.clear()
        self.gates.clear()
        self.writes.clear()
        self.frames.clear()
        self.set(R + 0x455, 10 + 16 * high)
        self.set(R + 0x4D4, high)
        self.set(CLEAR, 35)
        self.inject = {"first": 0, "middle": 1, "late": -1}[phase]
        site = 0x13C30 if high else 0x13C1E
        self.call(site, end=site + 4)
        self.inject = None
        assert not self.gates and not self.commands
        return [bytes(p) for p in self.frames]


def contact(rx):
    for low, where, p in product(range(2), ("local", "both", "remote"), (30, 50, 70)):
        a = Shoe(low)
        a.choose(True)
        params = a.groups(where, p)
        a.set(R + 0x43F, 2)  # Editing B must not supply the local pulse.
        assert not a.arm(0, "late") and not a.writes
        for addr, value in (
            (0x48000810, 1),
            (R + 0x455, 8),
            (R + 0x455, 24),
            (R + 0x402, 0),
            (R + 0x402, 17),
            (R + 0x402, 2),
            (R + 0x431, 4),
            (R + 0xFC, 1),
            (R + 0x44C, 0),
            (R + 0x47A, 1),
            (R + 0x484, 1),
            (R + 0x487, 1),
        ):
            old = a.byte(addr)
            a.set(addr, value)
            assert a.edge() == ([], []), (hex(addr), value)
            a.set(addr, old)
        if where != "local":
            a.set(R + 0x403, 0)
            assert a.edge() == ([], [])
            a.set(R + 0x403, 1)
        got = a.edge(0xFFFFFFFE)
        local, commands = got
        assert a.byte(R + 0x43F) == 2
        assert len(local) == int(where != "remote") and commands == [b"\xd5\x09"] * int(
            where != "local"
        ), got
        assert a.edge(1) == ([], []) and a.edge(6) == got
        width = receive(rx, params, commands, p) if commands else None
        yield dict(
            device=D,
            low=low,
            case=where,
            power=p,
            head=local,
            remote=width,
            params=[f.hex() for f in params],
            main=[f.hex() for f in commands],
        )


def digital():
    for A, B, high, linear, phase in product(
        ("M", "TTL"),
        ("M", "TTL", "OFF"),
        range(2),
        range(2),
        ("first", "middle", "late"),
    ):
        a = Shoe()
        a.choose(True)
        a.choose(False)
        if linear:
            a.menu(11)
        a.groups("both")
        a.set(POWER + 2, 18)
        a.set(R + 0xFC, 1)
        a.set(R + 0x447, int(B != "OFF"))
        a.set(R + 0x403, int(A == "M"))
        a.set(R + 0x404, int(B != "TTL"))
        a.frames.clear()
        a.call(0x13C64, end=0x13C68)
        settings = [bytes(p).hex() for p in a.frames]
        assert settings[0] == "a950c002"
        a.invoke(0x8798)
        data = a.arm(high, phase)
        assert a.writes == [(CLEAR, 32), (SET, 32)]
        assert data[0] == bytes([169, 80, 179, high]) and data[-1][2:] == bytes(
            (180, 2)
        )
        head, release = a.edge(pending=phase != "late")
        assert release == [b"\xd5" if high else b"\xd5\x19"] and head
        assert a.edge(1) == ([], [])
        yield dict(
            device=D,
            A=A,
            B=B,
            high=high,
            linear=linear,
            phase=phase,
            head=head,
            frames=[p.hex() for p in data + release],
            settings=settings,
            preload=[p.hex() for p in a.fifo],
        )


class Verify(unittest.TestCase):
    def test_metering_tag_never_releases(self):
        # The low nibble selects the camera phase. Exercise every flag
        # combination and ensure a regular edge after metering still fires.
        for low, where, flags in product((False, True), ("local", "remote", "both"), range(16)):
            a = Shoe(low)
            a.choose(True)
            a.groups(where)
            for phase in range(16):
                value = flags << 4 | phase
                a.set(R + 0x455, value)
                head, remote = a.edge(10 * (phase + 1))
                context = (low, where, value)
                self.assertEqual(len(head), int(phase != 8 and where != "remote"), context)
                self.assertEqual(remote, [b"\xd5\x09"] if phase != 8 and where != "local" else [], context)

    def test_manual(self):
        rows = list(contact(_image("ad200proii_mask")))
        self.assertEqual(len(rows), 18)
        for values in (
            [r["head"][0] for r in rows if r["head"]],
            [r["remote"] for r in rows if r["remote"]],
        ):
            self.assertTrue(
                values[0] > values[1] > values[2] > 0 and values == values[:3] * 4,
                values,
            )

    def test_digital(self):
        rows = list(digital())
        self.assertEqual(len(rows), 72)
        self.assertEqual(len(list(receivers(rows, _image("ad200proii_mask")))), 96)


if __name__ == "__main__":
    unittest.main()
