"""Enter C.Fn on each XPro and follow its dial, screen and foreground task.

Simulate EEPROM/flash program, SPI and peripheral waits. Exercise native boot,
RF tuning, packet generation and the receiving lamp with the emitted packets.
"""
from __future__ import annotations

from itertools import product
import random
import struct
import unittest

from unicorn.arm_const import UC_ARM_REG_PRIMASK as PRIMASK
from devices import load
import feature_catalog as catalog
from families.x3_scan import SHORT_SCAN
from families.xpro_pages import BOARDS, WORK
from verify_button_channel import channel_to_regs
import verify_dial_paths as rotary
import verify_saved_triggers as saved
import verify_x1t_pages as x1
from verify_xpro_panel import Bench, panel, F, R, R0, SP


# Native C.Fn and SET handlers.
BUTTON = {
    "xproc": (0xAB30, 0xC210),
    "xprof": (0xA454, 0xBA98),
    "xpron": (0xA658, 0xB9AC),
    "xproo": (0xA86C, 0xB854),
    "xprop": (0xA8D8, 0xBDD0),
    "xpros": (0xA5D8, 0xBA68),
}


class Rotary(saved.SavedPro):
    def __init__(self, did, led=False, stored=None, **kwargs):
        self.cut = None
        super().__init__(did, stored, led=led, **kwargs)
        self.writes.clear()
        self.preset = 12 if led else 4
        self.begin = self.first + 4
        self.last = self.begin + self.preset + 4
        self.site, self.channel = F + BOARDS[did][0], R + BOARDS[did][-1]
        self.menu, self.enter = BUTTON[did]
        self.call(self.menu)
        if self.byte(self.index-2) != 1:
            raise AssertionError("Fn did not open")

    def store(self, u, *_):
        if self.cut is not None and len(self.writes) >= self.cut:
            u.reg_write(R0, 1)
            self.skip(u)
            return
        super().store(u)

    def select(self, row):
        target = self.begin + row
        if target == self.byte(self.index) and self.byte(self.index-1):
            return
        if self.byte(self.index-1):
            self.call(self.enter, 1)
        for _ in range(self.last + 1):
            if self.byte(self.index) == target:
                break
            self.call(self.handlers[1])
        else:
            raise AssertionError(f"unreachable row {row}")
        self.call(self.enter, 1)
        if self.byte(self.index-1) != 1:
            raise AssertionError("SET did not enter edit mode")

    def screen(self):
        return self.render(self.byte(self.index), 1)

    def turn(self, row, amount=1):
        self.select(row)
        for _ in range(abs(amount)):
            self.call(self.handlers[int(amount > 0)])
        self.checked()
        if self.frames:
            raise AssertionError("send during key processing")

    def idle(self, n=1):
        for _ in range(n):
            self.call(self.site, end=self.site+4)
            self.checked()
            if self.uc.reg_read(PRIMASK):
                raise AssertionError("foreground left interrupts masked")
        packets = [bytes(x).hex() for x in self.frames]
        self.frames.clear()
        return packets


class Survey(x1.Survey):
    def __init__(self, raw, initial=1):
        self.n = 0
        self.state = initial
        self.raw = raw
        self.registers, self.calls, self.tuning = [], [], []
        self.fail_at = None
        self.b = None

    def attach(self, b):
        self.b = b
        b.hook(load(b.d).SPEC.write_reg-0x82, self.read)
        self.calls.clear()
        self.tuning.clear()

    def reg(self, u, *_):
        if self.b is None:
            return Bench.skip(u)
        super().reg(u)

    def strobe(self, u, *_):
        if self.b is None:
            return Bench.skip(u)
        super().strobe(u)

    def read(self, u, *_):
        op = u.reg_read(R0)
        if op == 0xF4 and self.state == 13:
            value = self.raw[self.n]
            self.n += 1
        elif op == 0xF5:
            value = 17 if self.n == self.fail_at and self.state == 13 else self.state
        else:
            raise AssertionError(f"unexpected read {op:#x} in state {self.state}")
        u.reg_write(R0, value)
        self.b.skip(u)


class Paths(unittest.TestCase):
    def test_wraparound_and_output(self):
        self.assertEqual(set(BOARDS), catalog.DOT_SURVEY)
        for d, led in product(BOARDS, (False, True)):
            with self.subTest(d=d, led=led):
                b = Rotary(d, led)
                b.call(b.handlers[0])
                self.assertEqual(b.byte(b.index), b.last)
                b.call(b.handlers[1])
                self.assertEqual(b.byte(b.index), 0)
                for row in range(b.preset+5):
                    b.select(row)
                    self.assertTrue(any(b.screen()[13*144:15*144]))
                rotary.Addressed.check_head(self, b)
                if led:
                    rotary.Addressed.check_program(self, b)
                    b = Rotary(d, True, b.image())
                    b.turn(11)
                    self.assertFalse(b.idle(105))

    def test_survey(self):
        raw = random.Random(79).randbytes(SHORT_SCAN.sweep_size)
        tie = bytes([255, 1, 0, 128, 127, 135]) * 128
        for d, samples, initial in product(BOARDS, (raw, tie), (1, 13)):
            with self.subTest(d=d, previous=initial, first=samples[0]):
                bus = Survey(samples, initial)
                b = Rotary(d, True, bus=bus)
                bus.attach(b)
                b.set(b.channel, 18)
                b.turn(15)
                for i in range(128):
                    self.assertFalse(b.idle())
                    self.assertEqual((bus.state, b.byte(b.channel)), (initial, 18))
                    self.assertEqual(bus.tuning[-2:], [
                        tuple(channel_to_regs(i//4+1)), tuple(channel_to_regs(19)),
                    ])
                self.assertFalse(b.writes)
                self.assertEqual(bus.n, len(samples))
                scores = SHORT_SCAN.scan(samples)
                self.assertEqual(list(b.uc.mem_read(WORK+44, 32)), list(scores.scores))
                self.assertEqual(list(b.uc.mem_read(WORK+108, 8)), list(scores.channels))
                digits = {}
                def trace(u, *_):
                    if u.reg_read(R0) == 13:
                        digits[u.reg_read(R0+1)] = u.reg_read(R0+2)
                b.hook(b.draw, trace)
                b.select(16)
                for i, ch in enumerate((*scores.channels, scores.channels[0])):
                    digits.clear()
                    self.assertTrue(any(b.screen()))
                    self.assertEqual((digits[49], digits[96]*10+digits[104]), (i%8+1, ch))
                    b.turn(16)
                self.assertFalse(b.idle(3))
                self.assertEqual(bus.n, len(samples))

    def test_cancel_and_busy(self):
        for d, cause in product(BOARDS, ("tx", "rx", "close", "stop", "channel", "id", "contact")):
            with self.subTest(d=d, cause=cause):
                bus = Survey(b"\x80"*64, 19 if cause == "tx" else 1)
                b = Rotary(d, bus=bus)
                bus.attach(b)
                b.turn(7)
                if cause == "rx":
                    bus.fail_at = 4
                self.assertFalse(b.idle())
                if cause == "close":
                    b.call(b.menu)
                elif cause == "stop":
                    b.turn(7, -1)
                elif cause == "channel":
                    b.set(b.channel, 2)
                elif cause == "id":
                    b.set(b.sb+9, 9)
                elif cause == "contact":
                    b.set(R+panel.SHOE[d][-1], 9)
                self.assertFalse(b.idle(6))
                self.assertEqual(bus.n, {"tx": 0, "rx": 4}.get(cause, 6))
                if cause == "tx":
                    self.assertFalse(bus.calls)
                else:
                    self.assertEqual(bus.tuning[-1], tuple(channel_to_regs(1)))
                self.assertFalse(b.writes)
                self.assertEqual(b.byte(WORK+116), 255)
        for d in BOARDS:
            b = Rotary(d)
            b.turn(2)
            for i in range(6):
                if i:
                    b.turn(0)
                b.turn(3)
                self.assertEqual(b.idle(), [f"a9{10+i:02x}d301"])
            for field, value in ((b.channel, 32), (b.sb+9, 9), (R+panel.SHOE[d][3], 8),
                                 (R+panel.SHOE[d][3], 10), (R+panel.SHOE[d][-1], 1)):
                before = b.byte(field)
                b.turn(3)
                b.set(field, value)
                self.assertFalse(b.idle())
                b.set(field, before)
                self.assertFalse(b.idle(3))

    def test_highlight_preserved(self):
        # Compare all 2592 bytes including the cross-page and wraparound
        # cases, all sixteen selected groups and the master row.
        bg = random.Random(42).randbytes(2592)
        for d in BOARDS:
            stock, after = Bench(d, stock=True), Bench(d)
            at = stock.draw-0x71C
            fb, first, cursor, modes, focus, mapping = struct.unpack(
                "<6I", stock.uc.mem_read(at+624, 24))
            def run(b):
                b.uc.mem_write(fb, bg)
                b.set(first, start)
                b.set(cursor, (start+selected)%16)
                b.set(focus, value)
                b.uc.mem_write(mapping, bytes((start+j)%16 for j in range(5)))
                b.uc.mem_write(modes, bytes(2 if mask & (1<<((i-start)%16)) else 1 for i in range(16)))
                b.call(at, (start+row)%16 if row < 16 else 255)
                self.assertEqual(b.uc.reg_read(SP), b.stack)
                return bytes(b.uc.mem_read(fb, 2592))
            for start, row, selected, mask, value in product(
                (0, 5, 10, 12, 14, 15), range(17), (0, 3, 4), (0, 2, 7, 11, 25, 31), (0, 25)
            ):
                self.assertEqual(run(after), run(stock), (d, start, row, selected, mask, value))

    def test_four_slots_after_cold_start(self):
        receiver = saved.Startup()
        receiver.setUpClass()
        for d, wide in product(BOARDS, (0, 1)):
            with self.subTest(d=d, wide=wide):
                b = Rotary(d)
                live = b.sb-64
                b.set(b.sb+5, wide)
                b.set(live+12, 0)  # C TTL
                if wide:
                    for i in (*range(10), 15):
                        b.set(live+i, 1)
                        b.set(live+i+16, i)
                for slot in range(4):
                    if slot:
                        b.turn(4)
                    b.set(live+26, 30+slot*10)
                    step = (0, 3, 5, 8) if d == "xproc" else (0, 2, 4, 6)
                    b.set(live+60, (-step[slot]) & 255)
                    b.turn(5)
                    self.assertFalse(b.idle())
                    self.assertEqual(b.byte(WORK+121), 5)
                    self.assertTrue(b.writes)
                    b.writes.clear()
                    b.turn(5)
                    self.assertFalse(b.idle())
                    self.assertFalse(b.writes, "unchanged preset wore storage")
                snapshot = b.image()
                widths = []
                for slot in range(4):
                    b = Rotary(d, True, snapshot)
                    b.set(b.sb+5, 1-wide)
                    b.set(live+32, 27)
                    if slot:
                        b.turn(12, slot)
                    before = b.uc.mem_read(live, 64)
                    b.turn(14)
                    self.assertFalse(b.idle())
                    self.assertEqual(b.byte(WORK+121), 10)
                    self.assertEqual(b.uc.mem_read(live, 64), before)
                    b.set(b.sb+5, wide)
                    b.turn(14)
                    self.assertFalse(b.idle())
                    self.assertEqual(b.byte(WORK+121), 9)
                    self.assertEqual(list(b.uc.mem_read(live+10, 3)), [1, 2, 0])
                    self.assertEqual(b.byte(live+60), (-step[slot]) & 255)
                    self.assertEqual(b.byte(live+32), 27)
                    self.assertEqual(b.byte(live+15), 1 if wide else 2)
                    b.call(b.menu)
                    self.assertEqual(b.byte(b.index-2), 0)
                    # The dial arms a 20-pass debounce before the normal
                    # apply task can serialize the recalled row table.
                    for _ in range(19):
                        self.assertFalse(b.action())
                    frames = b.action()
                    self.assertIn(b"\xa9\x0c\xb1\x00", frames)
                    if wide:
                        for i in (*range(10), 15):
                            self.assertIn(bytes([0xA9, i, 0xBC, i]), frames)
                    widths.append(receiver.width(frames, 30+slot*10))
                self.assertGreater(min(widths), 0)
                self.assertEqual(widths, sorted(set(widths), reverse=True))

    def test_invalid_slot_data_and_reduced_range(self):
        for d in BOARDS:
            with self.subTest(d=d):
                b = Rotary(d)
                live = b.sb-64
                b.set(live+14, 1)
                for invalid in (71, 100, 254, 255):
                    b.set(live+30, invalid)
                    b.turn(5)
                    self.assertFalse(b.idle())
                    self.assertEqual(b.byte(WORK+121), 6)
                    self.assertFalse(b.writes)
                b.set(live+30, 80)
                b.set(b.sb+2, 1)
                b.turn(5)
                self.assertFalse(b.idle())
                self.assertEqual(b.byte(WORK+121), 5)
                b.set(live+26, 24)
                b.set(live+30, 25)
                before = b.uc.mem_read(live, 64)
                for step in (0, 2, 4, 7, 255):
                    b.set(b.sb+2, step)
                    b.turn(6)
                    self.assertFalse(b.idle())
                    self.assertEqual(b.byte(WORK+121), 10)
                    self.assertEqual(b.uc.mem_read(live, 64), before)
                b.set(b.sb+2, 1)
                b.uc.mem_write(panel.RAM, b"\x01\x02\x03\x07")
                b.turn(6)
                self.assertFalse(b.idle())
                self.assertEqual(b.byte(WORK+121), 9)
                self.assertEqual(b.byte(live+30), 80)
                self.assertEqual(b.word(panel.RAM), 1)

    def test_torn_writes_and_reset(self):
        for d in BOARDS:
            with self.subTest(d=d):
                b = Rotary(d)
                power = b.sb-38
                b.set(power, 30)
                b.turn(5)
                b.idle()
                old = b.image()
                b.writes.clear()
                b.set(power, 40)
                b.turn(5)
                b.idle()
                self.assertTrue(b.writes)
                if b.is_p:
                    self.assertEqual(b.writes, [*range(244, 304, 4), 240])
                else:
                    self.assertEqual(b.writes[-1], 192)
                    self.assertEqual(b.image()[:192], old[:192])
                for cut in range(len(b.writes)):
                    x = Rotary(d, stored=old)
                    x.cut = cut
                    x.set(power, 40)
                    x.turn(5)
                    self.assertFalse(x.idle())
                    self.assertEqual(x.byte(WORK+121), 6)
                    cold = Rotary(d, stored=x.image())
                    cold.turn(6)
                    self.assertFalse(cold.idle())
                    self.assertEqual(cold.byte(power), 30)
                damaged = bytearray(b.image())
                damaged[b.writes[-1]+17] ^= 4
                cold = Rotary(d, stored=bytes(damaged))
                cold.turn(6)
                self.assertFalse(cold.idle())
                self.assertEqual(cold.byte(power), 30)
                b.uc.reg_write(R0+4, b.sb)
                b.call(b.reset, 0, end=b.reset+4)
                cold = Rotary(d, stored=b.image())
                cold.turn(6)
                self.assertFalse(cold.idle())
                self.assertEqual(cold.byte(WORK+121), 10)

    def test_p_journal_compaction(self):
        b = Rotary("xprop")
        power = b.sb-38
        for n in range(34):
            b.set(power, n)
            b.turn(5)
            self.assertFalse(b.idle())
            self.assertEqual(b.byte(WORK+121), 5)
            self.assertEqual(b.image()[0], 0x5C)
            if n in (14, 15, 16, 29, 30, 31):
                x = Rotary("xprop", stored=b.image())
                x.turn(6)
                self.assertFalse(x.idle())
                self.assertEqual(x.byte(power), n)
        # Rollover through normal settings writes must also carry the bank.
        b.call(b.menu)
        for i in range(18):
            b.set(power, i)
            b.uc.mem_write(b.timer, b"\x01\x00")
            b.call(b.tick)
            x = Rotary("xprop", stored=b.image())
            self.assertEqual(x.byte(power), i)
            x.turn(6)
            self.assertFalse(x.idle())
            self.assertEqual(x.byte(power), 33)


if __name__ == "__main__":
    unittest.main()
