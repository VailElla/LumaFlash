"""Replay the native request dispatcher and pinned preset storage code."""

from __future__ import annotations

import hashlib
import struct
import sys
import unittest
import zlib
from functools import lru_cache
from pathlib import Path

from families import x3pro_scene as adapter
from families.x3pro_scene import RECORDS, SCRATCH, STATE, STOP, F
from families.x3pro_scene_code import CODE, ENTRIES, SHA256, SOURCE_SHA256, START
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_PRIMASK,
    UC_ARM_REG_R0,
)
from verify_hss import _args, _byte, _original, _put, _Transmitter

from devices import load

ROOT = Path(__file__).resolve().parents[1]
SIZE = 0x6B0
ERASED = b"\xff" * (STOP - RECORDS)
SETTINGS = 0x081EC000
INDEX = 0x20000684
DIRTY = 0x2000067D
ALL = tuple(adapter.SITES)


@lru_cache(maxsize=5)
def build(d):
    return load(d).apply(_original(d), 0x5261, options={"min_power": "8192"})[0]


class Bank(_Transmitter):
    def __init__(self, d="x3pros", raw=ERASED, mask=0):
        super().__init__(d, build(d))
        u = self.u
        self.board = b = adapter.SITES[d]
        self.groups = self.native.g_groups
        self.mask = self.native.glob_flags_ram + 7
        self.pending_slot = self.groups - 0x68F
        self.dispatch = self.s.extras.preset_apply + 232
        self.boot = F + b.boot
        self.flush = self.boot + 244
        self.steps = 0
        self.settings_steps = 0
        self.allow_settings_rotation = False
        self.erases = []
        self.fail = None
        self.locked = True
        self.cache = True
        u.mem_write(RECORDS, raw)
        u.mem_write(INDEX, b"\xff" * 4)  # The native writer pre-increments the index.
        u.mem_map(0xBFA0000, 0x1000)
        u.mem_write(0xBFA07A0, struct.pack("<H", 2048))
        # Run the actual defaults routine. The request dispatcher and
        # single-page selection wrapper also run unmodified.
        self.call(self.s.extras.default_lang_store - 88)
        _put(u, self.mask, mask)
        self.set_power()
        for pc in (
            b.unlock,
            b.unlock + 0x28,
            b.unlock + 0x94,
            b.unlock + 0x134,
            b.cache,
            b.cache - 20,
        ):
            u.hook_add(UC_HOOK_CODE, self.hal, begin=F + pc, end=F + pc)

    def set_power(self, low=True, od=True):
        _put(self.u, self.native.g_sys_cfg + 1, 130)
        self.u.mem_write(
            0x20000E12, bytes([0x96 if low else 0x69, 0x4B if od else 0xB4])
        )

    def hal(self, u, pc, sz, _):
        b = self.board
        pc -= F
        a, x, y = _args(u)
        result = 0
        assert u.reg_read(UC_ARM_REG_PRIMASK) == 1
        if pc == b.cache:
            assert self.cache
            self.cache = False
            result = int(self.fail == "cache")
        elif pc == b.cache - 20:
            assert not self.cache
            self.cache = True
        elif pc == b.unlock:
            assert not self.cache and self.locked
            self.locked = False
            result = int(self.fail == "unlock")
        elif pc == b.unlock + 0x28:
            assert not self.locked
            self.locked = True
        elif pc == b.unlock + 0x134:
            assert not self.locked and not self.cache
            kind, bank, page, count = struct.unpack("<4I", u.mem_read(a, 16))
            assert (kind, bank, count) == (2, 2, 1)
            assert page in (120, 121) or (self.allow_settings_rotation and page in (118, 119))
            self.erases.append(page)
            if self.fail == "erase":
                result = 1
            else:
                u.mem_write(RECORDS + (page - 120) * 8192, b"\xff" * 8192)
        else:
            assert pc == b.unlock + 0x94 and not self.locked and not self.cache
            assert a == 1 and x % 16 == 0
            assert bytes(u.mem_read(x, 16)) == b"\xff" * 16
            data = bytes(u.mem_read(y, 16))
            if SETTINGS <= x <= SETTINGS + 70 * 224 - 16:
                assert y == 0x20000D38 + (x - SETTINGS) % 224
                if self.fail == ("settings", self.settings_steps):
                    result = 1
                else:
                    u.mem_write(x, data)
                self.settings_steps += 1
            else:
                assert RECORDS <= x <= STOP - 16 and SCRATCH <= y <= SCRATCH + SIZE - 16
                if self.fail == self.steps:
                    result = 1
                elif self.fail == "verify":
                    u.mem_write(x, data[:5])
                else:
                    u.mem_write(x, data)
                self.steps += 1
        u.reg_write(UC_ARM_REG_R0, result)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

    def request(self, i, load=False):
        addr = self.pending_slot + int(load)
        _put(self.u, addr, i + 1)
        self.call(self.dispatch)
        assert not _byte(self.u, addr)
        assert self.locked and self.cache and not self.fifo
        assert self.u.reg_read(UC_ARM_REG_PRIMASK) == 0
        return self.message()

    def message(self):
        return _byte(self.u, STATE + 8)

    def data(self):
        return bytes(self.u.mem_read(RECORDS, len(ERASED)))

    def cold_boot(self):
        # Carry only the two flash regions across reset. The native startup
        # scans the settings journal and gates scene_boot on its stored mask.
        q = Bank(self.id, self.data())
        q.u.mem_write(SETTINGS, bytes(self.u.mem_read(SETTINGS, RECORDS - SETTINGS)))
        q.call(q.boot + 0x248)
        return q

    def lighting(self):
        return bytes(self.u.mem_read(self.groups, 160))

    def group(self, i, values):
        self.u.mem_write(self.groups + i * 10, bytes(values))

    def example(self, i):
        for j in range(16):
            self.group(
                j,
                [
                    int(j == 0),
                    10 + j + i,
                    30 + i,
                    0xC0 if j != 14 else 0x80,
                    0x80 + 40 + i,
                    j % 2,
                    50,
                    i % 2,
                    28 + i + j,
                    96 - i - j,
                ],
            )
        self.u.mem_write(self.native.glob_flags_ram, bytes([1, 5 + i, 70, 5, 56]))


class Scenes(unittest.TestCase):
    def test_generated(self):
        folder = ROOT / "devices/x3pros/scenes"
        source = b"".join(
            (folder / f).read_bytes() for f in ("scenes.c", "screen.h", "../../shared/scene_capture.h")
        )
        self.assertEqual(hashlib.sha256(source).hexdigest(), SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(CODE).hexdigest(), SHA256)
        self.assertLessEqual(START + len(CODE), adapter.END)
        self.assertEqual(
            set(ENTRIES),
            {"scene_save", "scene_load", "scene_flush", "scene_boot", "scene_screen"},
        )

    def test_eight_slots_native_dispatch_and_restart(self):
        for d in ALL:
            with self.subTest(d=d):
                q = Bank(d)
                self.assertEqual(q.request(0, True), 1)
                expected = []
                for i in range(8):
                    q.example(i)
                    expected.append(q.lighting())
                    self.assertEqual(q.request(i), 6)
                    self.assertEqual(_byte(q.u, q.mask), (2 << i) - 1)
                    self.assertEqual(q.steps, 107 * (i + 1))
                    self.assertEqual(q.request(i), 6)
                    self.assertEqual(q.steps, 107 * (i + 1))
                self.assertEqual(q.erases, [])
                q.call(q.flush)
                self.assertEqual(q.steps, 856)
                self.assertEqual(q.data()[4 * SIZE : 5 * SIZE], b"\xff" * SIZE)
                q = Bank(d, q.data(), 255)
                q.call(q.boot)
                protected = {
                    q.s.settings: b"\x0b\x17\x01",
                    q.native.tcm_en_base_ram: bytes([2, 1, 0, 1, 1, 0, 0, 1, 0]),
                    0x20000E11: b"\x01\x96\x4b",
                    q.native.g_sys_cfg: bytes([0, 130, 1, 50, 1, 1, 0, 0, 0, 1, 0, 1]),
                }
                for addr, b in protected.items():
                    q.u.mem_write(addr, b)
                for i in (3, 0, 7, 6, 5, 2, 4, 1):
                    self.assertEqual(q.request(i, True), 7)
                    self.assertEqual(q.lighting(), expected[i])
                    self.assertEqual(_byte(q.u, q.native.glob_flags_ram + 1), 5 + i)
                    self.assertEqual(
                        bytes(q.u.mem_read(q.native.tcm_buf_ram, 10)), b"\x00\x01" * 5
                    )
                    for addr, b in protected.items():
                        self.assertEqual(q.u.mem_read(addr, len(b)), b)
                self.assertEqual(q.steps, 0)

    def test_single_contact_load_is_atomic_and_keeps_both_edges(self):
        from types import SimpleNamespace
        from verify_trigger_contact import set_contact, edge, shoot_x3

        for d in ALL:
            for mode in ("M", "TTL", "MULTI"):
                with self.subTest(device=d, mode=mode):
                    q = Bank(d)
                    q.example(0)
                    flags = q.native.glob_flags_ram
                    if mode != "TTL":
                        _put(q.u, q.groups, 0)
                    if mode == "MULTI":
                        _put(q.u, flags, 129)
                    self.assertEqual(q.request(0), 6)
                    r = SimpleNamespace(tx=q, raw=q.fifo, u=q.u, d=d, s=q.s)
                    set_contact(r, 1)
                    _put(q.u, q.groups + 1, 30)

                    def trigger(tick):
                        q.u.mem_write(shoot_x3._clock(d), tick.to_bytes(4, "little"))
                        self.assertEqual([p.hex() for p in edge(r)], ["d509", "d509"])
                        q.fifo.clear()

                    trigger(20)
                    before = q.lighting(), q.u.mem_read(flags, 5), q.data()
                    self.assertEqual(q.request(0, True), 7 if mode == "M" else 2)
                    if mode == "M":
                        self.assertEqual(_byte(q.u, q.groups + 1), 10)
                    else:
                        self.assertEqual((q.lighting(), q.u.mem_read(flags, 5), q.data()), before)
                    trigger(40)
                    trigger(60)
                    set_contact(r, 0)
                    self.assertEqual(q.request(0, True), 7)

    def test_rotation(self):
        for d in ALL:
            with self.subTest(d=d):
                q = Bank(d)
                for i in range(13):
                    q.example(i)
                    self.assertEqual(q.request(i % 8), 6)
                self.assertEqual(q.erases, [120, 121])
                again = Bank(d, q.data(), 255)
                again.call(again.boot)
                for i in range(8):
                    self.assertEqual(again.request(i, True), 7)
                    q.example(i + 8 if i <= 4 else i)
                    self.assertEqual(again.lighting(), q.lighting())

    def test_legacy_rows_keep_live_temperatures(self):
        for d in ALL:
            with self.subTest(d=d):
                q = Bank(d)
                q.call(q.boot - 0x14C)  # native initialization of the slot RAM
                q.call(q.boot - 0x1F4)  # native packer
                old = bytes(q.u.mem_read(SCRATCH, SIZE))
                self.assertEqual(old[:4], bytes.fromhex("1e2d3c4b"))
                self.assertEqual(old[0x6A0], 90)
                q.u.mem_write(RECORDS + 4 * SIZE, old)
                _put(q.u, q.mask, 1)
                q.call(q.boot)
                q.example(1)
                previous = q.lighting()
                self.assertEqual(q.request(0, True), 7)
                for i in range(16):
                    now = q.lighting()[10 * i : 10 * i + 10]
                    self.assertEqual(now[:8], old[7 + 10 * i : 15 + 10 * i])
                    self.assertEqual(now[8:], previous[10 * i + 8 : 10 * i + 10])
                q.example(2)
                self.assertEqual(q.request(1), 6)
                self.assertEqual(q.data()[4 * SIZE : 5 * SIZE], old)
                q = Bank(d, q.data(), 3)
                q.example(3)
                self.assertEqual(q.request(0, True), 7)
                self.assertEqual(q.lighting()[8:10], bytes([31, 93]))
                self.assertEqual(q.request(1, True), 7)
                self.assertEqual(q.lighting()[8:10], bytes([30, 94]))

    def test_presenter_and_dormant_fields(self):
        from verify_x3pro_panel import call

        for d in ALL:
            for state in ("off", "auto", "multi", "disabled", "ttl"):
                with self.subTest(d=d, state=state):
                    q = Bank(d)
                    setter = q.s.extras.sgp_cmp - 92
                    if state == "off":
                        call(q, setter, 0x20021000, 0, 4, 0)
                    elif state == "auto":
                        call(q, setter, 0x20021000, 0, 7, 1)
                        call(q, setter, 0x20021000, 0, 6, 61)
                    elif state == "multi":
                        q.u.mem_write(q.native.glob_flags_ram, bytes([1, 0, 70, 0, 56]))
                    elif state == "disabled":
                        q.group(15, [0, 255, 30, 0x80, 50, 0, 24, 0, 56, 56])
                    else:
                        q.group(15, [1, 23, 30, 0x80, 50, 0, 24, 0, 56, 56])
                    before = q.lighting()
                    self.assertEqual(q.request(0), 6)
                    self.assertEqual(q.lighting(), before)
                    self.assertEqual(q.request(0, True), 7)
                    if state == "off":
                        self.assertEqual(q.lighting()[4], 10)
                    elif state == "auto":
                        self.assertEqual(q.lighting()[6:8], bytes([0, 1]))
                    elif state == "multi":
                        self.assertEqual(q.u.mem_read(q.native.glob_flags_ram, 5),
                                         bytes([1, 5, 70, 5, 56]))
                    elif state == "disabled":
                        self.assertEqual(q.lighting()[151:154], bytes([80, 30, 0x80]))
                    else:
                        self.assertEqual(q.lighting()[150:154], bytes([0, 23, 30, 0x80]))

    def test_saved_means_cold_boot_can_find_the_slot(self):
        for d in ALL:
            with self.subTest(d=d):
                q = Bank(d)
                q.call(q.boot - 0x854)  # Factory settings record with no presets.
                q.example(2)
                before = q.lighting()
                self.assertEqual(q.request(0), 6)
                cold = q.cold_boot()  # No service tick or orderly shutdown.
                self.assertEqual(_byte(cold.u, cold.mask), 1)
                self.assertEqual(cold.request(0, True), 7)
                self.assertEqual(cold.lighting(), before)
                self.assertEqual(_byte(q.u, DIRTY), 0)
                q.call(q.boot + 0x1B0)  # Deferred settings service.
                self.assertEqual(q.request(0), 6)
                self.assertEqual((q.steps, q.settings_steps), (107, 28))
                q.fail = ("settings", 41)  # Last settings word, including its marker.
                self.assertEqual(q.request(1), 4)
                self.assertEqual(_byte(q.u, q.mask), 1)
                cold = q.cold_boot()
                self.assertEqual(cold.request(0, True), 7)
                self.assertEqual(cold.request(1, True), 1)
                q.fail = None
                self.assertEqual(q.request(1), 6)
                self.assertEqual(q.cold_boot().request(1, True), 7)

    def test_new_slot_at_settings_rollover(self):
        for d in ALL:
            with self.subTest(d=d):
                q = Bank(d)
                q.example(2)
                first = q.lighting()
                self.assertEqual(q.request(0), 6)
                # Fill the native journal with copies of its real first entry.
                q.u.mem_write(SETTINGS, bytes(q.u.mem_read(SETTINGS, 224)) * 70)
                q.u.mem_write(INDEX, struct.pack("<I", 69))
                q.allow_settings_rotation = True
                q.example(3)
                second = q.lighting()
                self.assertEqual(q.request(1), 6)
                self.assertEqual(q.erases, [118, 119])
                self.assertEqual(_byte(q.u, INDEX), 0)
                after = q.cold_boot()
                for slot, expected in enumerate((first, second)):
                    self.assertEqual(after.request(slot, True), 7)
                    self.assertEqual(after.lighting(), expected)

    def test_settings_write_cuts_keep_the_old_slot(self):
        for cut in range(14):
            with self.subTest(cut=cut):
                q = Bank()
                q.example(2)
                expected = q.lighting()
                self.assertEqual(q.request(0), 6)
                q.example(3)
                q.fail = ("settings", 14 + cut)
                self.assertEqual(q.request(1), 4)
                after = q.cold_boot()
                self.assertEqual(after.request(1, True), 1)
                self.assertEqual(after.request(0, True), 7)
                self.assertEqual(after.lighting(), expected)

    def test_validation_and_ranges(self):
        for d in ALL:
            q = Bank(d)
            q.example(1)
            self.assertEqual(q.request(0), 6)
            good = q.data()
            for i, v in (
                (0, 3),
                (1, 255),
                (2, 61),
                (3, 63),
                (4, 229),
                (5, 2),
                (6, 61),
                (7, 2),
                (8, 17),
                (9, 101),
            ):
                q.example(1)
                if i == 6:
                    _put(q.u, q.groups + 157, 0)  # Invalid manual zoom.
                _put(q.u, q.groups + 150 + i, v)
                self.assertEqual(q.request(0), 2, (d, i))
                self.assertEqual(q.data(), good)
            for multi in ([129, 0, 70, 5, 56], [129, 5, 70, 0, 56]):
                q.example(1)
                q.u.mem_write(q.native.glob_flags_ram, bytes(multi))
                self.assertEqual(q.request(0), 2)
                self.assertEqual(q.data(), good)
            q.example(1)
            _put(q.u, q.groups + (30 if d == "x3pron" else 50), 1)
            self.assertEqual(q.request(0), 2)
            q.example(2)
            _put(q.u, q.groups + 151, 130)
            self.assertEqual(q.request(0), 6)
            q.example(1)
            _put(q.u, q.native.g_sys_cfg + 1, 80)
            before = q.lighting()
            self.assertEqual(q.request(0, True), 3)
            self.assertEqual(before, q.lighting())
            self.assertEqual(q.request(8), 2)
            self.assertEqual(q.request(8, True), 2)
            self.assertEqual(q.steps, 214)

    def test_interrupted_program_and_torn_last_quadword(self):
        # Fill both pages, then cut each of the 107 program operations
        # while replacing slot 1. Reboot from the resulting bytes.
        q = Bank()
        for i in range(8):
            q.example(i)
            self.assertEqual(q.request(i), 6)
        full = q.data()
        q.example(0)
        expected = q.lighting()
        for fail in (*range(107), "cache", "unlock", "verify", "erase"):
            q = Bank(raw=full, mask=255)
            q.example(7)
            q.fail = fail
            self.assertEqual(q.request(0), 4, fail)
            after = Bank(raw=q.data(), mask=255)
            after.call(after.boot)
            self.assertEqual(after.request(0, True), 7)
            self.assertEqual(after.lighting(), expected)
        q = Bank(raw=full, mask=255)
        q.example(7)
        self.assertEqual(q.request(0), 6)
        good = q.data()
        self.assertEqual(
            struct.unpack_from("<I", good, SIZE - 4)[0], zlib.crc32(good[: SIZE - 4])
        )
        for i in (*range(SIZE - 16, SIZE), 0, 73, 0x66C, 0x674):
            corrupt = bytearray(good)
            corrupt[i] ^= 2
            after = Bank(raw=bytes(corrupt), mask=255)
            after.call(after.boot)
            self.assertEqual(after.request(0, True), 7)
            self.assertEqual(after.lighting(), expected)

    def test_mask_reduction_identity_and_invalid_bank(self):
        q = Bank()
        for i in range(2):
            q.example(i)
            self.assertEqual(q.request(i), 6)
        _put(q.u, q.mask, 2)
        q.call(q.flush)
        self.assertEqual(q.steps, 321)
        after = Bank(raw=q.data(), mask=3)
        after.call(after.boot)
        self.assertEqual(_byte(after.u, after.mask), 2)
        self.assertEqual(after.request(0, True), 1)
        self.assertEqual(after.request(1, True), 7)
        # Reset must not resurrect slots if only the storage page survives.
        reset = Bank(raw=q.data())
        reset.call(reset.boot)
        self.assertEqual(reset.request(1, True), 1)
        corrupt = Bank(raw=bytes(len(ERASED)), mask=255)
        self.assertEqual(corrupt.request(1, True), 5)
        self.assertEqual(corrupt.request(1), 5)
        self.assertEqual(corrupt.steps, 0)
        self.assertFalse(corrupt.erases)

    def test_native_touch_save_through_flash_driver(self):
        sys.path.insert(0, str(ROOT / "devices/x3pros/group_controls"))
        from board import Board, PAGE

        # View constructors reached from goto_preset. Let the native
        # presenter and request dispatcher execute on the same CPU.
        views = {
            "x3pro": 0x0808CEB0, "x3pros": 0x0808A71C, "x3pron": 0x0808AA9C,
            "x3prof": 0x0808A5C8, "x3proo": 0x0808A67C,
        }

        def unlock(u, access, address, size, value, context):
            if value == 0xCDEF89AB:  # KEYR second write clears CR.LOCK
                u.mem_write(0x40022028, bytes(4))

        for d in ALL:
            with self.subTest(d=d):
                q = Board(build(d), device=d, focus=0)
                e = q.spec.extras
                pending = e.g_groups - 0x68F
                mask = e.g_groups - 0x53C + 7
                q.cpu.mem_map(0x40022000, 4096)
                q.cpu.mem_map(0x40030000, 4096)
                q.cpu.hook_add(UC_HOOK_MEM_WRITE, unlock, begin=0x40022008, end=0x40022008)
                q.cpu.mem_write(RECORDS, ERASED)
                q.call(e.default_lang_store - 88)
                q.write(INDEX, 0xFFFFFFFF)
                q.call(F + adapter.SITES[d].boot - 0x854)
                q.call(e.sgp_cmp - 92, q.MODEL, 0, 4, 0)
                self.assertEqual(q.group(0)[4], 0)
                q.write(PAGE, 13, 1)
                q.call(views[d], q.VIEW)
                q.call(views[d] - 0x104, q.PRESENTER, q.VIEW)
                q.write(q.PRESENTER + 8, q.MODEL)
                q.write(q.MODEL, q.PRESENTER + 4)
                q.write(q.VIEW + 60, q.PRESENTER)
                q.view_call(0x0C)
                q.tick(16)
                q.tap(160, 65)
                q.tick(18)
                q.tap(225, 295)
                self.assertEqual((q.read(pending), q.read(mask)), (1, 0))
                q.call(e.preset_apply + 232)
                self.assertEqual((q.read(STATE + 8), q.read(pending), q.read(mask)), (6, 0, 1))
                self.assertEqual(q.read(SETTINGS + 224 + 0xD2), 1)
                self.assertEqual(q.read(RECORDS + 7 + 4), 10)
                self.assertEqual(q.group(0)[4], 0)

    def test_ui_mask_publication(self):
        for d in ALL:
            with self.subTest(d=d):
                q = Bank(d)
                u = q.u
                for touch in (False, True):
                    if touch:
                        for i, v in enumerate([0x20025000, 0x1234, 7, q.mask]):
                            u.reg_write(UC_ARM_REG_R0 + i, v)
                        start = F + q.board.touch_mask
                        u.emu_start(start | 1, start + 8, count=16)
                        self.assertEqual(u.reg_read(UC_ARM_REG_R0 + 1), 0x1234)
                        self.assertEqual(_byte(u, 0x200250FE), 0)
                    else:
                        u.reg_write(UC_ARM_REG_R0, q.pending_slot)
                        u.reg_write(UC_ARM_REG_R0 + 4, 1)
                        u.reg_write(UC_ARM_REG_R0 + 5, 1)
                        u.reg_write(UC_ARM_REG_R0 + 6, q.mask)
                        start = F + q.board.key_mask - 2
                        u.emu_start(start | 1, start + 4, count=3)
                        self.assertEqual(_byte(u, q.pending_slot), 1)
                    self.assertEqual(_byte(u, q.mask), 0)
                    q.fail = "unlock"
                    self.assertEqual(q.request(0), 4)
                    self.assertEqual(_byte(u, q.mask), 0)
                q.fail = None
                self.assertEqual(q.request(0), 6)
                self.assertEqual(_byte(u, q.mask), 1)
                u.reg_write(UC_ARM_REG_R0, 0x20025000)
                u.reg_write(UC_ARM_REG_R0 + 2, 0)
                u.reg_write(UC_ARM_REG_R0 + 3, q.mask)
                start = F + q.board.touch_mask
                u.emu_start(start | 1, start + 8, count=16)
                self.assertEqual(_byte(u, q.mask), 0)

    def test_clipped_feedback(self):
        sys.path.insert(0, str(ROOT / "devices/x3pros/group_controls"))
        from board import Board

        for d in ALL:
            q = Board(build(d), device=d, focus=0, power=90)
            q.tick(16)
            start = q.frame()
            q.call(q.spec.extras.preset_apply, 7)
            self.assertEqual(q.read(STATE + 8), 1)
            self.assertEqual(
                start.crop((0, 50, 480, 640)).tobytes(),
                q.frame().crop((0, 50, 480, 640)).tobytes(),
            )
            self.assertNotEqual(
                start.crop((100, 0, 380, 50)).tobytes(),
                q.frame().crop((100, 0, 380, 50)).tobytes(),
            )

    def test_static_checks(self):
        for d in ALL:
            m = load(d)
            orig = _original(d)
            image = build(d)
            start = RECORDS - m.SPEC.base
            self.assertEqual(
                image[start : start + len(ERASED)], orig[start : start + len(ERASED)]
            )
            self.assertTrue(all(ok for ok, _ in m.verify(image, 0x5261)))
            for addr, _, body, _ in adapter._parts(m.SPEC, image):
                damaged = bytearray(image)
                damaged[addr - m.SPEC.base + len(body) - 1] ^= 1
                self.assertFalse(all(ok for ok, _ in m.verify(bytes(damaged), 0x5261)))


if __name__ == "__main__":
    unittest.main()
