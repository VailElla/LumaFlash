"""Replay the six X3 scanners or run just the shared, image-free algorithm tests.

python keypatch/verify_x3_scan.py ScanAlgorithm
"""

from __future__ import annotations

import hashlib
import struct
import unittest
from pathlib import Path

import common
from families.x3_scan import SITES, X3, X3_PRO, rank_channels

from devices import load

F, R = 0x08000000, 0x20000000
MANUAL = bytes([12, 43])  # saved channel index and wireless ID
BOARDS = {
    "x3c": (0x115A0, 0x23480, 0x13E, 0xED6),
    "x3s": (0x1153C, 0x23368, 0x13E, 0xED2),
    "x3n": (0x1153C, 0x23368, 0x13E, 0xED2),
    "x3f": (0x1153C, 0x23368, 0x13E, 0xED2),
    "x3o": (0x114FC, 0x23324, 0x13A, 0xECE),
    "x3l": (0x11584, 0x233C8, 0x13E, 0xED2),
}


def spec_for(d):
    device = load(d)
    return device.UI_SPEC if hasattr(device, "UI_SPEC") else device.SPEC


def vector(reverse=False):
    raw = bytearray()
    for ch in range(32):
        level = {
            0: 98,
            1: 97,
            2: 96,
            3: 95,
            16: 93,
            17: 92,
            18: 91,
            19: 90,
            20: 89,
            21: 88,
        }.get(ch, 85)
        vals = [level] * 64
        if ch in (3, 21):
            vals[0 if reverse else -1] = 130
        raw.extend(bytes(2 * (75 - s) & 255 for s in vals) * 81)
    return bytes(raw)


def original(device):
    path = Path(common.resolve_repo_path(device.DEVICE["image"]))
    if not path.is_file():
        raise unittest.SkipTest(f"local scan image required: {path.name}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != device.DEVICE["sha256"]:
        raise AssertionError(f"unexpected scan input: {path.name}")
    return data


class Replay:
    """Exercise the real task on one CPU across cancellation and restart."""

    cursor, data, stop = R + 0x10000, R + 0x20000, R + 0x50000
    channels, ids = R + 0x11000, R + 0x12000

    def __init__(self, spec, image, entry, spi, set_channel, stubs, seed=0):
        from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
        from unicorn.arm_const import (
            UC_ARM_REG_C1_C0_2,
            UC_ARM_REG_FPEXC,
            UC_ARM_REG_R4,
            UC_ARM_REG_SP,
        )

        self.entry, self.seed = entry, seed
        self.uc = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(F, 0x200000)
        u.mem_write(spec.base, image)
        u.mem_map(R, 0x60000)
        u.reg_write(UC_ARM_REG_SP, R + 0x5FF00)
        u.reg_write(UC_ARM_REG_C1_C0_2, 15 << 20)
        u.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
        u.reg_write(UC_ARM_REG_R4, seed)
        for address in stubs:
            u.mem_write(address, bytes.fromhex("7047"))
        # The SPI stub consumes one byte per read, without a Python callback.
        u.mem_write(
            spi,
            bytes.fromhex("0249 0a68 1078 0132 0a60 7047")
            + struct.pack("<I", self.cursor),
        )
        # Replace LDRB with STRB to record the channel and ID setter arguments.
        for fn, ptr in (
            (set_channel, self.cursor + 4),
            (spec.sync_fn, self.cursor + 8),
        ):
            u.mem_write(
                fn,
                bytes.fromhex("0249 0a68 1070 0132 0a60 7047") + struct.pack("<I", ptr),
            )

    def feed(self, raw):
        self.uc.mem_write(self.data, raw)
        self.uc.mem_write(
            self.cursor, struct.pack("<III", self.data, self.channels, self.ids)
        )

    def check_tuning(self, rounds, per_channel):
        """Every sampled round tunes the matching channel. Exiting restores both settings."""
        ch_end, id_end = struct.unpack("<II", self.uc.mem_read(self.cursor + 4, 8))
        visited = bytes(i // per_channel for i in range(rounds))
        restore = MANUAL if rounds else b""
        for start, end, expected in (
            (self.channels, ch_end, visited + restore[:1]),
            (self.ids, id_end, restore[1:]),
        ):
            if (
                end - start != len(expected)
                or self.uc.mem_read(start, len(expected)) != expected
            ):
                raise RuntimeError("wrong scan tuning or manual settings restore")

    def advance(self, ticks, expected_bytes):
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R4

        u = self.uc
        for _ in range(ticks):
            u.reg_write(UC_ARM_REG_LR, self.stop | 1)
            u.emu_start(self.entry | 1, self.stop, count=100000)
            if u.reg_read(UC_ARM_REG_PC) != self.stop:
                raise RuntimeError(f"bad scan return at {u.reg_read(UC_ARM_REG_PC):#x}")
        consumed = int.from_bytes(u.mem_read(self.cursor, 4), "little") - self.data
        if consumed != expected_bytes:
            raise RuntimeError(f"read {consumed} RSSI bytes, expected {expected_bytes}")
        if u.reg_read(UC_ARM_REG_R4) != self.seed:
            raise RuntimeError("scan did not restore caller R4")


def scan(d, image, raw, seed=0, *, cancellations=()):
    if len(raw) != 32 * 81 * 64:
        raise ValueError("expected a full X3 sweep")
    spec = spec_for(d)
    entry, spi, state, scores = BOARDS[d]
    state += R
    stubs = (
        spec.write_cmd,
        spec.write_reg,
        spec.delay,
        spec.cc2500_rx_restore,
        spec.cc2500_rx_restore + 0x24,
    )
    replay = Replay(spec, image, F + entry, F + spi, spec.set_channel, stubs, seed)
    u = replay.uc
    u.mem_write(spec.channel_ram, MANUAL[:1])
    u.mem_write(spec.id_ram, MANUAL[1:])
    u.mem_write(state + 6, b"\1\0\1")

    def check_idle():
        if (
            u.mem_read(state + 6, 1)[0]
            or u.mem_read(state + 8, 1)[0]
            or any(u.mem_read(state + 16, 2))
        ):
            raise RuntimeError("X3 scan still active")
        if (
            u.mem_read(state + 2, 2) != MANUAL
            or u.mem_read(spec.channel_ram, 1)[0] != MANUAL[0]
            or u.mem_read(spec.id_ram, 1)[0] != MANUAL[1]
        ):
            raise RuntimeError("X3 scan did not restore manual channel and ID")

    def complete(samples):
        replay.feed(samples)
        replay.advance(32 * 81 * 2, len(samples))
        replay.check_tuning(32 * 81, 81)
        check_idle()
        if u.mem_read(state + 9, 1)[0] != 100:
            raise RuntimeError("incomplete X3 sweep")
        return tuple(u.mem_read(state + 26, 8)), struct.unpack(
            "<32H", u.mem_read(R + scores, 64)
        )

    if not cancellations:
        return complete(raw)

    previous, _ = complete(vector())
    for rounds in cancellations:
        u.mem_write(state + 8, b"\1")
        replay.feed(b"\x80" * (64 * rounds))
        # Request cancellation between the two ticks required for one round.
        replay.advance(rounds * 2 + 1, rounds * 64)
        if rounds:
            u.mem_write(state + 2, b"\xff\xff")  # require a fresh settings restore
        u.mem_write(state + 8, b"\0")
        replay.advance(3, rounds * 64)
        replay.check_tuning(rounds, 81)
        check_idle()
        # Before the first sample, the progress byte still belongs to the last sweep.
        if tuple(u.mem_read(state + 26, 8)) != previous or (
            rounds and u.mem_read(state + 9, 1)[0] >= 100
        ):
            raise RuntimeError("X3 published an interrupted scan")
    u.mem_write(state + 8, b"\1")
    return complete(raw)


def images(d):
    device = load(d)
    data = original(device)
    output, _ = device.apply(data, 0x5261)
    return data, output


class ScanAlgorithm(unittest.TestCase):
    """No firmware or emulator needed for the scoring contract."""

    def test_all_rssi_bytes_and_trim_boundary(self):
        for profile, n, trim in ((X3, 64, 8), (X3_PRO, 32, 4)):
            with self.subTest(profile=profile):
                for x in range(256):
                    signed = int.from_bytes(bytes([x]), "little", signed=True)
                    self.assertEqual(
                        profile.score_round(bytes([x]) * n), 75 - int(signed / 2)
                    )

                # Symmetric tails can mask trimming one too few from each end.
                one_tail = b"\x7f" * trim + bytes(n - trim)
                self.assertEqual(profile.score_round(one_tail), 75)

                # The ninth (Pro: fifth) outlier survives trimming on its side.
                kept = n - 2 * trim
                tails = b"\x7f" * trim + b"\x80" * trim
                for extra, score in ((0, 75), (127, 12), (128, 139)):
                    row = tails + bytes(kept - 1) + bytes([extra])
                    expected = (75 * (kept - 1) + score) // kept
                    self.assertEqual(profile.score_round(row), expected)
                    self.assertEqual(profile.score_round(row[::-1]), expected)

    def test_round_before_channel_truncation(self):
        for profile in (X3, X3_PRO):
            with self.subTest(profile=profile):
                # A single 75.5 round among 76.5 rounds brings the score down to 75.
                low = b"\x00\xfe" * (profile.samples // 2)
                high = b"\xfe\xfc" * (profile.samples // 2)
                raw = (low + high * (profile.rounds - 1)) * 32
                result = profile.scan(raw)
                self.assertEqual(result.scores, (75,) * 32)
                self.assertEqual(result.channels, (32, 31, 30, 29, 28, 16, 15, 14))

    def test_exchange_ties_and_bank_limits(self):
        scores = [95] * 15 + [96, 95] + [94] * 14 + [96]
        before = scores.copy()
        result = rank_channels(scores)
        self.assertEqual(result.channels, (32, 16, 14, 13, 17, 31, 30, 29))
        self.assertEqual(result.scores, tuple(sorted(scores)))
        self.assertEqual(scores, before)
        self.assertEqual(
            rank_channels(range(71, 39, -1)).channels, (1, 2, 3, 17, 18, 19, 20, 21)
        )
        self.assertEqual(
            rank_channels(range(40, 72)).channels, (32, 31, 30, 29, 28, 16, 15, 14)
        )

    def test_reject_malformed_data(self):
        for profile in (X3, X3_PRO):
            for score, size in (
                (profile.score_round, profile.samples),
                (profile.scan, profile.sweep_size),
            ):
                for bad in (None, b"", bytes(size - 1), bytes(size + 1), [256] * size):
                    with (
                        self.subTest(profile=profile, size=size, kind=type(bad)),
                        self.assertRaises(ValueError),
                    ):
                        score(bad)
        for scores in (None, [75] * 31, [75] * 33):
            with self.assertRaises(ValueError):
                rank_channels(scores)
        for bad in (11, 140, 75.0, None):
            with self.assertRaises(ValueError):
                rank_channels([75] * 31 + [bad])

    def test_cancel_before_during_and_at_publication(self):
        for profile in (X3, X3_PRO):
            raw = bytearray(profile.sweep_size)
            total = 32 * profile.rounds
            for stop in (0, 1, profile.rounds, total - 1, total):
                with self.subTest(profile=profile, stop=stop):
                    seen = []

                    def cancelled(completed, seen=seen, stop=stop):
                        seen.append(completed)
                        return completed == stop

                    self.assertIsNone(profile.scan(raw, cancelled=cancelled))
                    self.assertEqual(seen, list(range(stop + 1)))
            self.assertEqual(profile.scan(raw).scores, (75,) * 32)
            self.assertEqual(raw, bytes(profile.sweep_size))


class ChannelScan(unittest.TestCase):
    def test_cancel_and_restart(self):
        raw = bytes(range(256)) * 648
        expected = X3.scan(raw)
        self.assertEqual(expected.channels, (32, 31, 16, 15, 28, 27, 8, 24))
        self.assertEqual(expected.scores, (74,) * 16 + (75,) * 16)
        for d in BOARDS:
            with self.subTest(device=d):
                _, after = images(d)
                self.assertEqual(
                    scan(d, after, raw, 77, cancellations=(0, 82, 2591)), expected
                )

    def test_position_of_outlier(self):
        normal, reverse = vector(False), vector(True)
        ideal = X3.scan(normal)
        self.assertEqual(ideal, X3.scan(reverse))
        self.assertEqual(ideal.channels, (1, 2, 3, 17, 18, 19, 20, 21))
        for d in BOARDS:
            with self.subTest(device=d):
                stock, after = images(d)
                self.assertEqual(scan(d, stock, normal), ideal)
                wrong = scan(d, stock, reverse)
                self.assertEqual(wrong[0][:3], (1, 4, 2))
                self.assertEqual(wrong[1][-4:], (96, 97, 97, 98))
                for samples in (normal, reverse):
                    self.assertEqual(scan(d, after, samples, 0x2000013E), ideal)

    def test_ties_silent_and_two_tails(self):
        # No variation, plus both extremes of the raw byte range. This
        # deliberately tests ties within and across both channel banks.
        empty = bytes(32 * 81 * 64)
        one_tail = (b"\x7f" * 8 + bytes(56)) * (32 * 81)
        quiet = X3.scan(empty)
        self.assertEqual(quiet, ((32, 31, 30, 29, 28, 16, 15, 14), (75,) * 32))
        raw = bytearray()
        for i in range(32):
            for j in range(81):
                center = (i % 8) * 12
                row = (
                    [127] * 8 + [(center + j + n) % 128 for n in range(48)] + [128] * 8
                )
                raw.extend(row)
        asc = bytes(raw)
        rev = b"".join(asc[i : i + 64][::-1] for i in range(0, len(asc), 64))
        expected = X3.scan(asc)
        self.assertEqual(X3.scan(rev), expected)
        for d in BOARDS:
            with self.subTest(device=d):
                _, after = images(d)
                self.assertEqual(scan(d, after, empty, 0xFFFFFFFF), quiet)
                self.assertEqual(scan(d, after, one_tail), quiet)
                self.assertEqual(scan(d, after, asc), expected)
                self.assertEqual(scan(d, after, rev, 77), expected)

    def test_instruction_guard(self):
        for d in BOARDS:
            with self.subTest(device=d):
                before, after = images(d)
                off = SITES[d] - spec_for(d).base
                self.assertEqual(after[off : off + 4], bytes.fromhex("4ff00004"))
                self.assertEqual(before[off : off + 4], bytes.fromhex("0cf0ff0c"))
                self.assertTrue(all(ok for ok, _ in load(d).verify(after, 0x5261)))
                restored = bytearray(after)
                restored[off : off + 4] = before[off : off + 4]
                self.assertTrue(
                    any(not ok for ok, _ in load(d).verify(bytes(restored), 0x5261))
                )


if __name__ == "__main__":
    unittest.main()
