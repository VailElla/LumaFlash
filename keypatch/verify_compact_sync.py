"""Replay V480 and V1 mid N through their camera SPI, EXTI and RF FIFO."""
from __future__ import annotations

import itertools
from typing import NamedTuple
import unittest

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0, UC_ARM_REG_SP as SP

from families import cm4_v100, compact_preferences, shoot_touch
from shutter_replay import interleave, interrupt
import verify_hss as h
from verify_panel_ui import _image
from verify_touch_groups import PROFILES
import verify_sync as sync


class Board(NamedTuple):
    parser: int
    shoe: int
    spi: int
    digital: int
    short: int
    wait: int
    strobe: int


BOARDS = {
    "v480s": Board(0x08019510, 0x20000478, 0x0804EA8E, 0x0800B534, 0x08014E9C, 0x08025C60, 0),
    "v1mids": Board(0x08019258, 0x20000478, 0x0804E5CE, 0x0800B52C, 0x08014CBC, 0x08025938, 0),
    "v480c": Board(0x080194A0, 0x2000047C, 0x0804EAB6, 0x0800ABD4, 0x080145F0, 0, 0),
    "v1midc": Board(0x080191D4, 0x20000478, 0x0804E5A2, 0x0800ABCC, 0x080143C8, 0, 0),
    "v480n": Board(0x080188E4, 0x20000438, 0x0804DEFE, 0x0800AC00, 0x08014638, 0x080251D0, 0x0801F62C),
    "v480f": Board(0x08019488, 0x20000428, 0x0804E996, 0x0800B188, 0x0801517C, 0x08025A4C, 0x0801FF10),
    "v1midf": Board(0x080191DC, 0x20000428, 0x0804E52A, 0x0800B180, 0x08014F8C, 0x08025784, 0x0801FC48),
    "v480o": Board(0x08018958, 0x20000478, 0x0804DD4A, 0x0800ACB4, 0x080146C8, 0x08024E94, 0x0801F3A0),
    "v1mido": Board(0x080186CC, 0x20000478, 0x0804DAC2, 0x0800ACAC, 0x080144F8, 0x08024DB0, 0x0801F2BC),
    "v1midn": Board(0x08018644, 0x20000438, 0x0804DA76, 0x0800AC00, 0x08014448, 0x08024EC4, 0x0801F320),
}
RAM, END, STACK = 0x20000000, 0x20050000, 0x2004FE00
PIN = 0x40021010


class Camera:
    def __init__(self, did, image):
        self.did = did
        self.spec = spec = h.load(did).SPEC
        self.board = board = BOARDS[did]
        self.radio = radio = shoot_touch._LAYOUTS[did]
        self.arm = cm4_v100.NATIVE_TTL_RX_SPECS[did]["ttl_arr"] - 1
        self.mount = PROFILES[did][-1]
        self.preload = spec.rf_cfg_base + (22 if did.startswith("v1mid") else 24)
        self.frames, self.calls = [], []
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        for addr, size in ((0x08000000, 0x100000), (RAM, 0x60000), (0x40000000, 0x200000), (0xE000E000, 0x2000)):
            u.mem_map(addr, size)
        u.mem_write(0x08008000, image)
        self.irq = int.from_bytes(u.mem_read(0x0800809C, 4), "little") & ~1
        for address in (0x40013C14, 0x40013C00):
            u.mem_write(address, b"\0\1\0\0")
        for address, value in ((self.arm - 6, 1), (spec.rf_cfg_base, 3), (spec.rf_cfg_base + 1, 6),
                               (spec.id_addr, 5), (radio.camera, self.mount),
                               (spec.ext_sl.ext_sram + 3, cm4_v100.EXT_INIT_MAGIC),
                               (spec.ext_sl.ext_sram + 0x13, cm4_v100.PERSIST_MAGIC)):
            h._put(u, address, value)

        def hook(cpu, pc, size, _):
            if pc == board.digital:
                self.calls.append(pc)
                return
            if pc == radio.fifo:
                self.frames.append(cpu.mem_read(radio.buffer, 4).hex())
            if pc == board.short:
                self.frames.append(f"d5{cpu.reg_read(R0):02x}")
            if pc == board.spi + 4:
                cpu.reg_write(R0, 1)
            cpu.reg_write(PC, cpu.reg_read(LR))

        for addr in {board.spi, board.spi + 4, board.digital, radio.fifo, board.short, spec.delay_us, board.wait} - {0}:
            u.hook_add(UC_HOOK_CODE, hook, begin=addr, end=addr)
        if board.strobe:
            # Observe the actual GPIO write. Execute preload, trigger and cleanup.
            at = board.strobe + 8
            assert u.mem_read(at, 2).hex() == "a561"
            u.hook_add(UC_HOOK_CODE, lambda *_: self.frames.append("d5"), begin=at, end=at)
        u.hook_add(UC_HOOK_MEM_READ, lambda cpu, _, addr, *args: cpu.mem_write(addr, b"\1\0\1\0"),
                   begin=0xE000E010, end=0xE000E010)
        self.initial = self.save()

    def save(self):
        return (bytes(self.u.mem_read(RAM, 0x1800)), bytes(self.u.mem_read(0x2005D000, 0x3000)))

    def restore(self, state):
        self.u.mem_write(RAM, state[0])
        self.u.mem_write(0x2005D000, state[1])

    def configure(self, a, b, linear):
        self.restore(self.initial)
        e = self.spec.ext_sl
        h._put(self.u, e.ext_sram + compact_preferences.TX, linear)
        for i, mode in enumerate([a, b, "OFF", "OFF", "OFF"][:5 - e.grp_cur_base]):
            j = i + e.grp_cur_base
            h._put(self.u, RAM + PROFILES[self.did][2] + i * 6 + 3, 0xC0)
            h._put(self.u, self.radio.enabled + j, int(mode != "OFF"))
            h._put(self.u, e.mode_byte_ram + 1 + j, ("TTL", "M", "OFF").index(mode))
            h._put(self.u, e.m_arr_ram + j, 53 + i)
        self.slots = [i for i, mode in enumerate((a, b)) if mode == "TTL"]
        self.saved = self.save()

    def call(self, value, *, budget=200000):
        u = self.u
        u.reg_write(SP, STACK)
        u.reg_write(LR, END | 1)
        u.reg_write(R0, value)
        u.emu_start(self.board.parser | 1, END, count=budget)
        assert u.reg_read(PC) == END and u.reg_read(SP) == STACK, (self.did, hex(u.reg_read(PC)))

    def feed(self, body):
        for value in (*body, (sum(body) + 1) & 255):
            self.call(value)
        assert not h._byte(self.u, self.board.shoe + 0x19)

    def replay(self, phase, high, *, duplicate=True, ready=1, release=False, reset=True, decoded=None):
        u = self.u
        if reset:
            self.restore(self.saved)
        if self.slots:
            if self.mount == 2:
                for slot in self.slots:
                    self.feed([0xB2, slot + 1, 1])
            else:
                self.feed({1: [0xB1, 80], 3: [0xB2, 80, 37 | (high << 7)],
                           4: [0xB1, 37, 1], 5: [0xB1, 37]}[self.mount])
        self.frames.clear()
        self.calls.clear()
        body = [0xB6, high, 12, 16, 32, 45, 56, 69]
        for value in body:
            self.call(value)
        assert not self.frames
        timing = []

        def edge():
            h._put(u, self.arm - 6, ready)
            timing.append(len(self.frames))
            interrupt(u, self.irq, END)
            timing.append(len(self.frames))
            if duplicate:
                interrupt(u, self.irq, END)
            if release:
                h._put(u, PIN + 1, 1)

        shot, at = interleave(u, self.board.parser, (sum(body) + 1) & 255, stack=STACK, end=END, arm=self.arm,
                              send=self.radio.send, phase=phase, edge=edge, decoded=decoded)
        if duplicate and phase != "cancel":
            interrupt(u, self.irq, END)
        h._put(u, PIN + 1, 0)
        h._put(u, self.arm - 6, 1)
        return dict(shot=shot, at=hex(at), edge=timing, dispatch=len(self.calls),
                    frames=self.frames.copy(), preloaded=h._byte(u, self.preload))


def matrix(did, image):
    q = Camera(did, image)
    for a, b, linear in itertools.product(("M", "TTL"), ("M", "TTL", "OFF"), range(2)):
        q.configure(a, b, linear)
        for high, phase in itertools.product(range(2), ("late", "first", "armed", "last")):
            data = q.replay(phase, high)
            yield dict(device=did, A=a, B=b, high=high, phase=phase, linear=linear, **data)


def check(rows):
    sync.check_order(rows, compare=("frames",))
    for row in rows:
        assert not row["preloaded"], row


def guards(did, image):
    q = Camera(did, image)
    for linear in range(2):
        q.configure("M", "TTL", linear)
        if did in ("v480o", "v480c", "v1mido", "v1midc"):
            for code in (42, 8, 24):
                result = q.replay("late", 0, decoded=code)
                assert result["shot"] == 10, result
                assert result["dispatch"] == int(code == 42), result
                assert ("d519" in result["frames"]) == (code == 42), result
            if did.endswith("o"):
                assert not q.replay("late", 1, decoded=42)["dispatch"]
        ordinary = q.replay("late", 0)
        for high in range(2):
            ref = q.replay("late", high)
            short = q.replay("armed", high, release=True)
            assert ref["frames"] == short["frames"] and short["dispatch"] == 1, (did, ref, short)
            for phase in ("first", "armed", "last", "late"):
                for ready in (0, 2):
                    skipped = q.replay(phase, high, ready=ready)
                    assert not skipped["dispatch"] and not skipped["preloaded"], (did, phase, skipped)
                    assert not any(f.startswith("d5") for f in skipped["frames"]), skipped
                    assert q.replay("first", 0, reset=False)["frames"] == ordinary["frames"]
            cancelled = q.replay("cancel", high)
            assert not cancelled["dispatch"]
            q.feed([0xB7, 0])
            q.frames.clear()
            interrupt(q.u, q.irq, END)
            assert not q.frames and not h._byte(q.u, q.preload), (did, q.frames)
            assert q.replay("late", 0, reset=False)["frames"] == ordinary["frames"]


class CompactSync(unittest.TestCase):
    def test_compact_sync(self):
        for did in BOARDS:
            with self.subTest(device=did):
                image = _image(did)
                rows = list(matrix(did, image))
                check(rows)
                guards(did, image)
                self.assertEqual(len(list(sync.check_receivers(rows))), 96)


if __name__ == "__main__":
    unittest.main()
