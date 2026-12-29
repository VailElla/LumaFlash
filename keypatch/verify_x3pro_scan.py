"""X3 Pro 频道扫描回归。放好五份原版应用后运行 python keypatch/verify_x3pro_scan.py。"""

from __future__ import annotations

import struct
import unittest
from typing import NamedTuple

from families.x3_scan import X3_PRO
from verify_x3_scan import MANUAL, Replay, original

from devices import x3pro, x3prof, x3pron, x3proo, x3pros


class Scan(NamedTuple):
    entry: int
    tick: int
    service: int
    spi_command: int
    spi_read: int
    active: int
    state: int
    result: int
    scores: int


# 仅用于离线模拟硬件。每版从实际扫描入口执行，不预设 R7 或跳过排序。
# fmt: off
SCANS = {
    x3pro:  Scan(0x0802F178, 0x08022CD0, 0x0802C4B4, 0x0802DC24, 0x0802E258, 0x20001D0B, 0x20001998, 0x2000196C, 0x200019A0),
    x3pros: Scan(0x0802F1F8, 0x08022C50, 0x0802C520, 0x0802DCA4, 0x0802E2D8, 0x20001D0B, 0x20001998, 0x2000196C, 0x200019A0),
    x3pron: Scan(0x0802F154, 0x08022C30, 0x0802C454, 0x0802DBF8, 0x0802E22C, 0x20001D0B, 0x20001998, 0x2000196C, 0x200019A0),
    x3prof: Scan(0x0802F194, 0x08022C48, 0x0802C4FC, 0x0802DC40, 0x0802E274, 0x20001D03, 0x20001990, 0x20001968, 0x20001998),
    x3proo: Scan(0x0802F13C, 0x08022C48, 0x0802C4A8, 0x0802DBE8, 0x0802E21C, 0x20001D0B, 0x20001998, 0x20001970, 0x200019A0),
}
# fmt: on


def samples(reverse: bool) -> bytes:
    """CH4 每轮仅对调首尾，去掉两端各 4 项后的均值应恒为 95。"""
    raw = bytearray()
    for level in [98, 97, 96, 95] + [90] * 28:
        scores = [level] * 32
        if level == 95:
            scores[0], scores[-1] = (96, 94) if reverse else (94, 96)
        raw.extend(bytes((2 * (75 - score)) & 0xFF for score in scores) * 100)
    return bytes(raw)


def run_scan(device, image: bytes, raw: bytes, *, cancellations=()):
    if len(raw) != 32 * 100 * 32:
        raise ValueError("expected a full X3 Pro sweep")
    spec, scan = device.SPEC, SCANS[device]
    stubs = (
        scan.tick,
        scan.service,
        spec.strobe,
        spec.write_reg,
        spec.gpio_write,
        spec.delay_us,
        scan.spi_command,
    )
    replay = Replay(
        spec, image, scan.entry, scan.spi_read, spec.extras.set_ch_fn, stubs
    )
    uc = replay.uc
    uc.mem_write(spec.gpio_read, bytes.fromhex("0020 7047"))
    uc.mem_write(spec.settings, MANUAL)
    uc.mem_write(scan.active - 1, b"\x01\x01")
    uc.mem_write(scan.state, b"\x01")

    def check_stopped(state):
        if (
            uc.mem_read(scan.state, 1)[0] != state
            or uc.mem_read(scan.active - 1, 1)[0] != state
            or any(uc.mem_read(scan.state + 4, 2))
        ):
            raise RuntimeError("X3 Pro scan did not stop")
        if (
            uc.mem_read(spec.settings, 2) != MANUAL
            or uc.mem_read(scan.active + 3, 2) != MANUAL[::-1]
        ):
            raise RuntimeError("X3 Pro scan did not restore manual channel and ID")

    def complete(capture):
        replay.feed(capture)
        replay.advance(32 * 100, len(capture))
        replay.check_tuning(32 * 100, 100)
        check_stopped(5)
        if uc.mem_read(scan.result - 4, 1)[0] != 100:
            raise RuntimeError("incomplete X3 Pro sweep")
        # Pro stores zero-based recommendations.
        channels = tuple(idx + 1 for idx in uc.mem_read(scan.result, 8))
        return channels, struct.unpack("<32H", uc.mem_read(scan.scores, 64))

    if not cancellations:
        return complete(raw)

    complete(samples(False))
    previous = uc.mem_read(scan.result, 8)
    # With the enable flag off, Pro holds the results for 3000 task ticks.
    uc.mem_write(scan.active, b"\0")
    replay.advance(3000, len(raw))
    check_stopped(5)
    replay.advance(1, len(raw))
    check_stopped(0)
    for rounds in cancellations:
        uc.mem_write(scan.active, b"\1")
        replay.feed(b"\x80" * (32 * rounds))
        replay.advance(rounds, rounds * 32)
        if rounds:
            uc.mem_write(scan.active + 3, b"\xff\xff")
        uc.mem_write(scan.active, b"\0")
        replay.advance(2, rounds * 32)
        replay.check_tuning(rounds, 100)
        check_stopped(0)
        if uc.mem_read(scan.result, 8) != previous or (
            rounds and uc.mem_read(scan.result - 4, 1)[0] >= 100
        ):
            raise RuntimeError("X3 Pro published an interrupted scan")
    uc.mem_write(scan.active, b"\1")
    return complete(raw)


class ScanTest(unittest.TestCase):
    def test_order_independence(self):
        normal, reverse = samples(False), samples(True)
        expected = X3_PRO.scan(normal)
        self.assertEqual(X3_PRO.scan(reverse), expected)
        self.assertEqual(expected.channels, (1, 2, 3, 32, 31, 30, 29, 28))
        self.assertEqual(expected.scores, (90,) * 28 + (95, 96, 97, 98))
        for device in SCANS:
            with self.subTest(model=device.SPEC.model):
                stock = original(device)
                patched, _ = device.apply(stock, 0xD789)
                self.assertEqual(run_scan(device, stock, normal), expected)
                wrong_channels, wrong_scores = run_scan(device, stock, reverse)
                self.assertEqual(wrong_channels[:3], (4, 1, 2))
                self.assertEqual(wrong_scores[-4:], (96, 97, 98, 98))
                for raw in (normal, reverse):
                    self.assertEqual(run_scan(device, patched, raw), expected)
                if device is x3pros:
                    legacy, _ = device.apply(stock, 0xD789, options={"mode": "id99"})
                    self.assertEqual(run_scan(device, legacy, reverse), expected)

    def test_silent_and_trim_boundaries(self):
        one_tail = (b"\x7f" * 4 + bytes(28)) * (32 * 100)
        row = b"\x7f" * 4 + bytes(24) + b"\x80" * 4
        raw = (row + row[::-1] + bytes(64)) * 800
        expected = X3_PRO.scan(raw)
        self.assertEqual(expected, ((32, 31, 30, 29, 28, 16, 15, 14), (75,) * 32))
        for device in SCANS:
            with self.subTest(model=device.SPEC.model):
                patched, _ = device.apply(original(device), 0xD789)
                self.assertEqual(run_scan(device, patched, raw), expected)
                self.assertEqual(run_scan(device, patched, one_tail), expected)

    def test_cancel_and_restart(self):
        raw = bytes(range(256)) * 400
        expected = X3_PRO.scan(raw)
        self.assertEqual(expected.channels, (32, 16, 30, 8, 28, 14, 26, 24))
        self.assertEqual(expected.scores, (73,) * 16 + (76,) * 16)
        for device in SCANS:
            with self.subTest(model=device.SPEC.model):
                patched, _ = device.apply(original(device), 0xD789)
                self.assertEqual(
                    run_scan(device, patched, raw, cancellations=(0, 1, 101, 3199)),
                    expected,
                )


if __name__ == "__main__":
    unittest.main()
