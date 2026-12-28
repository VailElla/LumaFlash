"""Traverse X1T menus from native Fn entry, SET and both encoder handlers.

Only the EEPROM writer, elapsed peripheral waits and radio I/O are virtual.
The edited record, screen buffer, boot parser, packet bytes, status reads and
tuning registers are produced by the individual application under test.
"""
from __future__ import annotations

from itertools import product
import random
import unittest

from unicorn.arm_const import UC_ARM_REG_PRIMASK as PRIMASK
from families.x3_scan import SHORT_SCAN
from verify_button_channel import DIAL, channel_to_regs
import verify_dial_paths as rotary
import verify_saved_triggers as saved
from verify_segment_contact import THUMB
from verify_x1t_panel import Controller, PROFILES, F, R, R0, R1, SP, panel

EEPROM = F + 0x80000


class Rotary(Controller):
    def __init__(self, did, led=False, stored=None, ar=True, usb=False):
        super().__init__(did, 7 | (8 if ar else 0) | (64 if led else 0) | (128 if usb else 0))
        self.uc.mem_map(0x50000000, 0x10000)
        self.stored = []
        self.cut = None
        self.preset = 12 if led else 4
        self.begin = self.first + 3
        self.last = self.begin + self.preset + 6  # Ln follows the battery readout
        self.index = self.e.cfn_cur_item_va
        self.dial_up, self.dial_down = DIAL[did][:2]
        self.boot, self.menu, self.key, self.wipe = (
            (0xA334, 0x3A20, 0x86F4, 0x42E0) if did == "x1tf"
            else (0xA724, 0x3E5C, 0x8BC4, 0x4720)
        )
        self.uc.mem_write(EEPROM, stored if stored is not None else b"\xff" * 256)
        self.uc.mem_write(self.m.AR_SPEC.freq_tbl_va, self.m.AR_SPEC.freq_tbl_data)
        self.hook(self.field("reset"), self.write_byte)
        self.call(self.boot)
        self.stored.clear()
        self.call(self.menu)
        if self.byte(self.index-2) != 1:
            raise AssertionError("Fn did not open")

    def write_byte(self, u, *_):
        address, value = u.reg_read(R0), u.reg_read(R1)
        if address >= 128:
            raise AssertionError(f"write outside EEPROM map {address:#x}")
        if self.cut is None or len(self.stored) < self.cut:
            self.stored.append(address)
            self.set(EEPROM+address, value & 255)
        self.skip(u)

    def memory(self):
        return bytes(self.uc.mem_read(EEPROM, 256))

    def select(self, row):
        target = self.begin + row
        if target == self.byte(self.index) and self.byte(self.index-1):
            return
        if self.byte(self.index-1):
            self.call(self.key, 1)
        for _ in range(self.last+1):
            if self.byte(self.index) == target:
                break
            self.call(self.dial_up)
        else:
            raise AssertionError(f"unreachable row {row}")
        self.call(self.key, 1)
        if self.byte(self.index-1) != 1:
            raise AssertionError("SET did not enter edit mode")

    def screen(self):
        return self.render(self.byte(self.index), 1, 1)

    def turn(self, row, amount=1):
        self.select(row)
        for _ in range(abs(amount)):
            self.call(self.dial_up if amount > 0 else self.dial_down)
        if self.frames:
            raise AssertionError("send during key processing")

    def idle(self, n=1):
        for _ in range(n):
            self.site("poll")
            if self.uc.reg_read(SP) != self.stack or self.uc.reg_read(PRIMASK):
                raise AssertionError("foreground context not restored")
        packets = [bytes(x).hex() for x in self.frames]
        self.frames.clear()
        return packets

    def flush(self):
        _, begin, end, *_ = THUMB[self.d]
        self.call(begin, end=end)
        packets = [bytes(x) for x in self.frames]
        self.frames.clear()
        return packets


class Survey:
    """Drive status/RSSI through native SPI calls, never inject sorted results."""
    def __init__(self, b, raw, initial=1):
        self.b = b
        self.raw = raw
        self.registers, self.calls, self.tuning = [], [], []
        self.n = 0
        self.state = initial
        self.fail_at = None
        s = b.m.SPEC
        b.hook(s.write_reg, self.reg)
        b.hook(s.write_cmd, self.strobe)
        b.hook(s.delay_us, b.skip)
        b.hook(b.m.AR_SPEC.spi_rd_va, self.read)

    def reg(self, u, *_):
        index = u.reg_read(R0)
        if index in (13, 14, 15):
            if self.state != 1:
                raise AssertionError("retune outside idle state")
            if index != 13 + len(self.registers):
                raise AssertionError("partial channel write")
            self.registers.append(u.reg_read(R1) & 255)
            if len(self.registers) == 3:
                self.tuning.append(tuple(self.registers))
                self.registers.clear()
        self.b.skip(u)

    def strobe(self, u, *_):
        command = u.reg_read(R0)
        if command not in (0x36, 0x33, 0x34, 0x3A):
            raise AssertionError(f"unexpected strobe {command:#x}")
        self.calls.append(command)
        self.state = 13 if command == 0x34 else 1
        self.b.skip(u)

    def read(self, u, *_):
        op = u.reg_read(R0)
        if op not in (0xF4, 0xF5) or u.reg_read(R0+2) != 1:
            raise AssertionError("only RSSI and MARCSTATE may be read")
        if op == 0xF4:
            if self.state != 13:
                raise AssertionError("RSSI outside RX")
            value = self.raw[self.n]
            self.n += 1
        else:
            value = 17 if self.n == self.fail_at and self.state == 13 else self.state
        self.b.set(u.reg_read(R1), value)
        self.b.skip(u)


class Paths(unittest.TestCase):
    def test_wraparound_and_send(self):
        for d, led in product(PROFILES, (False, True)):
            with self.subTest(d=d, led=led):
                b = Rotary(d, led)
                b.call(b.dial_down)
                self.assertEqual(b.byte(b.index), b.last)
                b.call(b.dial_up)
                self.assertEqual(b.byte(b.index), 0)
                for item in range(b.last+1):
                    self.assertEqual(b.byte(b.index), item)
                    if item >= b.begin:
                        active = b.render(item, 1)
                        blank = b.render(item, 1, 0)
                        self.assertTrue(any(active[14:]))
                        self.assertTrue(any(active[11:13]))
                        self.assertFalse(any(blank[11:13]))
                        b.call(b.key, 1)
                    b.call(b.dial_up)
                self.assertEqual(b.byte(b.index), 0)
                rotary.Addressed.check_head(self, b)
                if led:
                    rotary.Addressed.check_program(self, b)
                    b = Rotary(d, True, b.memory())
                    b.turn(11)
                    self.assertFalse(b.idle(105))

    def test_all_six_groups_and_guards(self):
        for d in PROFILES:
            b = Rotary(d, True)
            b.turn(b.e.grp_cfn_idx-b.begin, 2)
            self.assertEqual(b.byte(b.field("group")), 2)
            b.turn(2)
            for group in range(10, 16):
                b.turn(3)
                self.assertEqual(b.idle(), [f"a9{group:02x}d301"])
                b.turn(0)
            for addr, value in (
                (b.index-2, 0), (b.index-1, 0), (b.field("shot"), 8),
                (R+THUMB[d][0], 1), (b.field("shoot")+1, 1),
                (b.m.AR_SPEC.cc_init_ch_va, 17), (b.settings+b.m.SPEC.id_idx, 8),
                (b.settings+b.m.SPEC.flag_idx, 1),
            ):
                with self.subTest(d=d, addr=hex(addr)):
                    b.turn(3)
                    old = b.byte(addr)
                    self.assertNotEqual(old, value)
                    b.set(addr, value)
                    self.assertFalse(b.idle())
                    b.set(addr, old)
                    self.assertFalse(b.idle())
            b.turn(3)
            b.call(b.key, 8)
            self.assertEqual(b.byte(b.index-2), 0)
            self.assertFalse(b.idle())

    def test_physical_preset_and_receiver(self):
        saved.Startup.setUpClass()
        receiver = saved.Startup()
        for d in PROFILES:
            with self.subTest(d=d):
                b = Rotary(d)
                b.call(b.key, 8)  # Leave Fn, default A..E all TTL.
                mode = 0x9600 if d == "x1tf" else 0x9AA0
                b.call(mode)  # A manual, +1/3 stop
                b.call(b.key, 1)
                b.call(b.dial_up)
                b.call(b.key, 1)
                b.call(b.dial_up)
                b.call(mode)
                b.call(mode)  # B off
                b.call(b.dial_up)
                b.call(b.key, 1)
                b.call(b.dial_down)  # C TTL, +1/3 stop
                b.call(b.key, 1)
                b.call(b.menu)
                b.turn(5)
                self.assertFalse(b.idle())
                self.assertEqual(b.memory()[64:70], bytes([40, 255, 130, 128, 128, 255]))
                self.assertEqual(b.stored[-1], 91)
                b.stored.clear()
                b.turn(5)
                self.assertFalse(b.idle())
                self.assertFalse(b.stored)
                b = Rotary(d, True, b.memory())
                self.assertEqual(b.byte(b.field("modes")+1), 0)
                b.turn(14)
                self.assertFalse(b.idle())
                self.assertEqual(b.byte(b.field("modes")+9), 2)
                receiver.width(b.flush(), 67)
                # Native mode change writes B1 and BC together. Only the
                # next manual-only poll updates the separate BC cache.
                self.assertEqual(b.flush(), [b"\xa9\x0a\xbc\x43"])
                self.assertFalse(b.flush())
                b.idle()
                b = Rotary(d, False, b.memory())
                receiver.width(b.flush(), 67)
                # B..F must not keep A..E's change-only mode cache.
                b.turn(b.e.grp_cfn_idx-b.begin)
                frames = b.flush()
                self.assertIn(b"\xa9\x0b\xbc\xff", frames)
                self.assertIn(b"\xa9\x0f\xbc\xff", frames)
                self.assertNotIn(10, [f[1] for f in frames])
                self.assertFalse(b.flush())

    def test_presets_limits_and_partial_writes(self):
        for d in PROFILES:
            with self.subTest(d=d):
                b = Rotary(d)
                original = b.memory()
                m = b.field("modes")
                b.set(m+1, 1)
                b.set(m+2, 6)
                for slot in range(4):
                    if slot:
                        b.turn(4)
                    b.set(b.power+1, 12+6*slot)
                    b.turn(5)
                    self.assertFalse(b.idle())
                self.assertEqual(b.memory()[:64], original[:64])
                self.assertEqual(b.memory()[128:], original[128:])
                snapshot = b.memory()
                b = Rotary(d, stored=snapshot)
                for slot in range(4):
                    if slot:
                        b.turn(4)
                    b.turn(6)
                    self.assertFalse(b.idle())
                    self.assertEqual(b.byte(b.power+1), 12+6*slot)
                    self.assertIn(bytes([169, 10, 188, 20+slot*10]), b.flush())
                b = Rotary(d, stored=snapshot)
                b.set(m+1, 1)
                b.set(b.power+1, 36)
                b.turn(5)
                b.idle()
                self.assertEqual(b.stored[-1], 91)
                for cut in range(len(b.stored)):
                    x = Rotary(d, stored=snapshot)
                    x.set(m+1, 1)
                    x.set(x.power+1, 36)
                    x.cut = cut
                    x.turn(5)
                    self.assertFalse(x.idle())
                    cold = Rotary(d, stored=x.memory())
                    cold.turn(6)
                    self.assertFalse(cold.idle())
                    self.assertEqual(cold.byte(cold.power+1), 12)
                # A smaller power range must reject the entire record.
                b.turn(b.first+1-b.begin)
                b.set(b.power+1, 60)
                b.turn(5)
                b.idle()
                limited = Rotary(d, stored=b.memory())
                before = limited.uc.mem_read(m, 24)
                limited.turn(6)
                self.assertFalse(limited.idle())
                self.assertEqual(before, limited.uc.mem_read(m, 24))
                limited.call(limited.wipe)
                cold = Rotary(d, stored=limited.memory())
                cold.turn(6)
                self.assertFalse(cold.idle())
                self.assertFalse(cold.stored)
                self.assertNotIn(183, (cold.memory()[91], cold.memory()[123]))

    def test_surveys(self):
        noise = random.Random(123).randbytes(SHORT_SCAN.sweep_size)
        tied = bytes([255, 1, 0, 128, 127, 135]) * 128
        for d, raw, initial in product(PROFILES, (noise, tied), (1, 13)):
            with self.subTest(d=d, first=raw[0], initial=initial):
                b = Rotary(d, True)
                tune = b.m.AR_SPEC.cc_init_ch_va
                b.set(tune, 18)
                radio = Survey(b, raw, initial)
                b.turn(15)
                for i in range(128):
                    self.assertFalse(b.idle())
                    self.assertEqual(radio.state, initial)
                    self.assertEqual(radio.tuning[-2:], [
                        tuple(channel_to_regs(i//4+1)), tuple(channel_to_regs(19)),
                    ])
                    self.assertEqual(b.byte(tune), 18)
                self.assertEqual(radio.n, len(raw))
                self.assertFalse(b.stored)
                scores = SHORT_SCAN.scan(raw)
                self.assertEqual(list(b.uc.mem_read(panel.PAGES+44, 32)), list(scores.scores))
                b.select(16)
                for ch in (*scores.channels, scores.channels[0]):
                    # Segment renderer maps the low/high nibbles to the glass.
                    digits = b.screen()[11:13]
                    self.assertEqual(digits, segment_pair(ch))
                    b.turn(16)
                self.assertFalse(b.idle(3))
                self.assertEqual(radio.n, len(raw))

    def test_cancel_survey(self):
        for d, failure in product(PROFILES, ("tx", "rx", "turn", "leave")):
            with self.subTest(d=d, failure=failure):
                b = Rotary(d)
                radio = Survey(b, b"\x80" * 24, 19 if failure == "tx" else 1)
                b.turn(7)
                if failure == "rx":
                    radio.fail_at = 4
                self.assertFalse(b.idle())
                if failure == "turn":
                    b.turn(7, -1)
                elif failure == "leave":
                    b.call(b.key, 8)
                self.assertFalse(b.idle(8))
                self.assertEqual(radio.n, {"tx": 0, "rx": 4}.get(failure, 6))
                if failure == "tx":
                    self.assertEqual(radio.calls, [])
                else:
                    self.assertEqual(radio.tuning[-1], tuple(channel_to_regs(1)))
                self.assertFalse(b.stored)


def segment_pair(value):
    digits = [panel.SEGMENTS[value//10] if value >= 10 else 0, panel.SEGMENTS[value%10]]
    result = bytearray()
    for digit in digits:
        mask = 0
        for bit, position in enumerate((6, 7, 3, 0, 0, 4, 5, 2)):
            if digit & 1 << bit:
                mask |= 1 << ((position >> 1) + 4*(position & 1))
        result.append(mask)
    return bytes(result)


if __name__ == "__main__":
    unittest.main()
