"""Replay numeric X1T Fn pages through the physical handlers and foreground loop."""
from __future__ import annotations

import hashlib
from itertools import product
from pathlib import Path
import random
import unittest

import fri
from families import g1_fri as avr, x1t_avr as panel, x1t_numeric as pages
from families.x3_scan import SHORT_SCAN
from verify_button_channel import channel_to_regs
import verify_dial_paths as rotary
from verify_hss import _original
import verify_saved_triggers as saved
from verify_segment_avr import NVM, BOARDS
from verify_x1t_avr import Bench, KEY

# Open, SET, up, down, Fn mode, edit flag, display, blink, device role.
INPUT = {
    "x1tc": (0x69CC, 0x608C, 0x74DE, 0x8368, 0x2353, 0x23FB, 0x47B4, 0x23D9, 0x23A7),
    "x1tn": (0x757C, 0x6C48, 0x8048, 0x8C6E, 0x2639, 0x270F, 0x4FF6, 0x26E0, 0x26A4),
    "x1ts": (0x4D2A, 0x466E, 0x56CA, 0x625A, 0x21B1, 0x2245, 0x2DDA, 0x222B, 0x21F2),
}
WORK = 0x2900


class Rotary(Bench):
    def __init__(self, d, led=False, mem=None, ar=True, usb=False):
        super().__init__(d, ar, led, usb)
        if mem is not None:
            self.mem = dict(mem)
        (self.open_fn, self.key, self.up, self.down, self.menu, self.editing,
         self.display_fn, self.blink, self.role) = INPUT[d]
        self.cut = None
        self.begin = self.first + 3
        self.preset = 12 if led else 4
        self.index = self.e["cfn_sel_ram"]
        self.r = self.u.sram
        self.channel = self.s["ar_ext"]["ch_ram"]
        self.mode, self.fec, self.power, self.disp = panel.FIELDS[d]
        load, _, _, wait, _ = NVM[d]
        for w in (*BOARDS[d][-1], wait):
            self.u.stubs[w] = lambda _: None
        self.run(load)
        self.writes.clear()
        self.run(self.open_fn)
        if self.r[self.menu] != 1:
            raise AssertionError("Fn not open")

    def write(self, u):
        page, offset = u.regs[24], u.regs[22]
        if page > 6 or offset >= 64:
            raise AssertionError((self.d, page, offset))
        if self.cut is None or len(self.writes) < self.cut:
            super().write(u)

    def set_key(self, key=1):
        self.u.regs[24] = key
        self.run(self.key)

    def select(self, row):
        if self.r[self.index] != self.begin+row:
            if self.r[self.editing]:
                self.set_key()
            for _ in range(self.begin+self.preset+7):
                self.run(self.up)
                if self.r[self.index] == self.begin+row:
                    break
            else:
                raise AssertionError(("inaccessible row", row, self.r[self.index]))
        if not self.r[self.editing]:
            self.set_key()
        if self.r[self.editing] != 1:
            raise AssertionError("SET did not enable editing")

    def turn(self, row, amount=1):
        self.select(row)
        for _ in range(abs(amount)):
            self.run(self.up if amount > 0 else self.down)
        if self.frames:
            raise AssertionError("transmit during edit")

    def idle(self, n=1):
        site, _ = pages.TICKS[self.d]
        for i in range(n):
            self.run(site, site+4)
            if self.u.sp != 0x3FFF or self.u.regs[1]:
                raise AssertionError("foreground ABI")
        packets = [bytes(x).hex() for x in self.frames]
        self.frames.clear()
        return packets

    def screen(self, blink=1):
        at = self.e["lcd_buf"]
        self.r[at:at+20] = bytes(20)
        self.r[self.blink] = blink
        self.run(self.display_fn)
        return bytes(self.r[at:at+20])

    def flush(self):
        self.run(*BOARDS[self.d][-2])
        frames = [bytes(p) for p in self.frames]
        self.frames.clear()
        return frames

    def rows(self):
        return [bytes(self.r[a:a+5]) for a in panel.FIELDS[self.d]]

    def scene(self, stops):
        self.r[self.mode:self.mode+3] = bytes([1, 6, 0])
        self.r[self.power] = self.r[self.disp] = self.unit * stops
        self.r[self.fec+2] = self.unit

    def rotate(self, amount=1):
        self.turn(self.first-1-self.begin, amount)


class Survey:
    def __init__(self, b, raw, state=1):
        self.state = state
        self.tuning = []
        self.n = 0
        self.raw = raw
        self.fail_at = None
        b.u.stubs[b.s["write_reg_fn"]] = self.reg
        b.u.stubs[b.s["write_cmd_fn"]] = self.command
        b.u.stubs[b.s["delay_fn"]] = lambda _: None
        b.u.stubs[b.s["write_reg_fn"]-32] = self.read

    def command(self, u):
        cmd = u.regs[24]
        if cmd not in (0x36, 0x33, 0x34, 0x3A):
            raise AssertionError(("unexpected strobe", cmd))
        self.state = 13 if cmd == 0x34 else 1

    def reg(self, u):
        if 13 <= u.regs[24] <= 15:
            if self.state != 1:
                raise AssertionError("retune outside idle state")
            self.tuning.append((u.regs[24], u.regs[22]))

    def read(self, u):
        addr = u.regs[24]
        if addr == 0xF5:
            u.regs[24] = 17 if self.n == self.fail_at else self.state
        elif addr == 0xF4 and self.state == 13:
            u.regs[24] = self.raw[self.n]
            self.n += 1
        else:
            raise AssertionError(("not an RX status read", addr, self.state))


def scale(d, old):
    b = Bench(d)
    if old:
        b.image = fri.unpack_fri(_original(d))["payload"]
        b.u = b.new()
    seen = []
    targets = ((0x1AC2, 0x1E8E, 0x1E08, 0x1F2C, 0x1FD6) if d == "x1tc" else
               (0x18AC, 0x1B44, 0x1C7E, 0x1BA4, 0x1C10))
    for pc in targets:
        b.u.stubs[pc] = lambda u, pc=pc: seen.append((pc, u.regs[24], u.regs[22]))

    def run(line, glass, value, edit, state):
        seen.clear()
        b.u.sram[b.e["v2_flag_ram"]] = glass
        b.u.sram[0x2369 if d == "x1tc" else 0x264D] = state
        b.u.regs[24], b.u.regs[22] = value, edit
        b.run(pages.MODULES[d].ROWS[line][0])
        if b.u.sp != 0x3FFF or b.u.regs[1]:
            raise AssertionError("display ABI")
        return tuple(seen)
    return run


def glass(before):
    """Compare the final 4x40 segment bitmap, including overlaid indicators."""
    b = Bench("x1tc")
    if before:
        base, _ = avr.apply_spec(b.s, b.m.DEVICE, _original(b.d), KEY, options={"anti_replay": True})
        b.image = fri.unpack_fri(base)["payload"]
        b.u = b.new()
    u, at = b.u, b.e["lcd_buf"]
    waits = []
    u.stubs[0x9B56] = lambda u: waits.append(tuple(u.regs[24:26]))

    def render(pc, line, version, fixed, power, index=0, width=5, mode=0, blink=1, d6=0, e3=0):
        waits.clear()
        u.sram[at:at+20] = bytes([0xAA if power & 1 else 0] * 20)
        controls = (0x23D8, 0x23C6, 0x2370, 0x235A, 0x2369, 0x23D9, 0x23D6, 0x23E3)
        for addr, value in zip(controls, (version, fixed, index, width, mode, blink, d6, e3)):
            u.sram[addr] = value
        u.regs[24], u.regs[22], u.regs[20] = line, power, index
        saved = u.regs[2:18] + u.regs[28:30]
        b.run(pc)
        if u.sp != 0x3FFF or u.regs[1] or saved != u.regs[2:18] + u.regs[28:30]:
            raise AssertionError("segment renderer ABI")
        return bytes(u.sram[at:at+20]), tuple(waits)

    return render


class Numeric(unittest.TestCase):
    def test_c_display_rows(self):
        before, after = glass(True), glass(False)
        for line, version, fixed in product((1, 2, 3), range(2), range(2)):
            def check(pc, *args):
                case = (pc, line, version, fixed, *args)
                self.assertEqual(after(*case), before(*case), case)

            for width, k, mode, blink in product((3, 5), range(5), (0, 1, 2, 6, 15, 16, 17, 18, 19), range(2)):
                check(0x312E, 0, k, width, mode, blink)
            for i in range(6):
                check(0x43A4, i)
            entry = 0x3FA8 if fixed else 0x3CD2
            for p in range(256):
                check(entry, p, p % 5, 5, p % 2, p % 2, p % 3, (p//3) % 3)
            for k, blink, mode, flags in product(range(5), range(2), (2, 6, 15, 16, 17, 18), range(4)):
                check(entry, (2, 5, 56, 254)[flags], k, 5, mode, blink, flags >> 1, flags & 1)

    def test_guarded_placement(self):
        for d in pages.SCALES:
            b = Bench(d)
            base, _ = panel.image.restore(b.data, pages.size(b.s))
            payload = fri.unpack_fri(base)["payload"]
            for start, end, _, _ in pages.replacements(b.s, payload):
                changed = bytearray(payload)
                changed[end-1] ^= 1
                with self.assertRaises(ValueError, msg=(d, start, end)):
                    pages.check(b.s, fri.repack_fri(base, bytes(changed)), KEY,
                                {"anti_replay": True, "tx_id": "0"})

    def test_compensation_scale(self):
        for did in pages.SCALES:
            before, after = scale(did, True), scale(did, False)
            for line, glass in product(range(3), range(2)):
                with self.subTest(device=did, line=line, glass=glass):
                    for edit, state in ((0, 0), (1, 6), (4, 16), (0, 17), (2, 18), (1, 10)):
                        for value in range(256):
                            args = (line, glass, value, edit, state)
                            self.assertEqual(after(*args), before(*args), args)

    def test_sources_and_dial(self):
        folder = Path(__file__).resolve().parents[1] / "devices/x1tc/controls"
        source = b"".join((folder / name).read_bytes() for name in (
            "pages.c", "board.h", "glass.h", "monitor.S", "../../shared/trigger_menu.h", "../../shared/dial_menu.h",
            "../../shared/lamp_sequence.h", "../../shared/quiet_channels.h",
        ))
        self.assertEqual(set(INPUT), set(pages.MODULES))
        for d, led in product(INPUT, (False, True)):
            with self.subTest(device=d, led=led):
                self.assertEqual(hashlib.sha256(source).hexdigest(), pages.MODULES[d].SOURCE_SHA256)
                b = Rotary(d, led)
                b.run(b.down)
                self.assertEqual(b.r[b.index], b.begin+b.preset+6)
                b.run(b.up)
                self.assertEqual(b.r[b.index], 0)
                for row in range(b.preset+7):
                    b.select(row)
                    for version in (0, 1) if "v2_flag_ram" in b.e else (1,):
                        if "v2_flag_ram" in b.e:
                            b.r[b.e["v2_flag_ram"]] = version
                        self.assertNotEqual(b.screen(0), b.screen())
                rotary.Addressed.check_head(self, b)
                if led:
                    rotary.Addressed.check_program(self, b)
                    b.transfer("load")
                    self.assertFalse(b.idle())
                    b.turn(11)
                    self.assertFalse(b.idle())

    def test_offset_and_cancel(self):
        for d in INPUT:
            b = Rotary(d)
            b.turn(2)
            for i in range(16):
                b.rotate()
                b.turn(3)
                self.assertEqual(b.idle(), ["a90ad301"])
            for addr, val in (
                (b.menu, 0), (b.editing, 0), (b.role, 1), (b.channel, 16),
                (b.s["id_addr"], 17), (b.e["key_ram"], 1),
                (BOARDS[d][2], 1), (BOARDS[d][3], 8), (BOARDS[d][4], 1),
            ):
                with self.subTest(d=d, address=hex(addr)):
                    b.turn(3)
                    old = b.r[addr]
                    self.assertNotEqual(old, val)
                    b.r[addr] = val
                    self.assertFalse(b.idle())
                    b.r[addr] = old
                    self.assertFalse(b.idle())
            b.turn(3)
            b.set_key(8)
            self.assertFalse(b.idle())

    def test_survey_and_display(self):
        for d, state, ar in product(INPUT, (1, 13), (False, True)):
            with self.subTest(d=d, previous=state, enhanced=ar):
                b = Rotary(d, True, ar=ar)
                raw = random.Random(9+state).randbytes(SHORT_SCAN.sweep_size)
                radio = Survey(b, raw, state)
                b.r[b.channel] = 18
                b.turn(15)
                for i in range(128):
                    self.assertFalse(b.idle())
                    self.assertEqual(radio.tuning[-6:], [
                        *enumerate(channel_to_regs(i//4+1), 13),
                        *enumerate(channel_to_regs(19), 13),
                    ])
                    self.assertEqual((radio.state, b.r[b.channel]), (state, 18))
                self.assertEqual(radio.n, 768)
                self.assertFalse(b.writes)
                expected = SHORT_SCAN.scan(raw)
                self.assertEqual(bytes(b.r[WORK+44:WORK+76]), bytes(expected.scores))
                b.select(16)
                seen = []
                if "v2_flag_ram" in b.e:
                    b.r[b.e["v2_flag_ram"]] = 1
                b.u.stubs[b.e["draw7_v2_fn"]] = lambda u: seen.append((u.regs[24], u.regs[22]))
                for ch in (*expected.channels, expected.channels[0]):
                    b.screen()
                    self.assertEqual(seen[-2:], [(ch//10, 8), (ch%10, 10)])
                    b.turn(16)

    def test_no_partial_recommendations(self):
        for d, reason in product(INPUT, ("tx", "rx", "stop", "leave")):
            b = Rotary(d)
            radio = Survey(b, bytes(24), 19 if reason == "tx" else 1)
            if reason == "rx":
                radio.fail_at = 3
            b.turn(7)
            self.assertFalse(b.idle())
            if reason == "leave":
                b.set_key(8)
            elif reason == "stop":
                b.turn(7, -1)
            self.assertFalse(b.idle(6))
            self.assertEqual(radio.n, {"tx": 0, "rx": 3}.get(reason, 6))
            if reason == "tx":
                self.assertFalse(radio.tuning)
            else:
                self.assertEqual(radio.tuning[-3:], list(enumerate(channel_to_regs(1), 13)))
            self.assertEqual(b.r[WORK+116], 255)
            self.assertFalse(b.writes)

    def test_slots_across_group_windows(self):
        saved.Startup.setUpClass()
        receiver = saved.Startup()
        for d in INPUT:
            with self.subTest(d=d):
                b = Rotary(d)
                native = {k: v for k, v in b.mem.items() if k[0] < 3}
                for slot in range(4):
                    if slot:
                        b.turn(4)
                    b.scene(3+slot)
                    b.turn(5)
                    self.assertFalse(b.idle())
                self.assertEqual(native, {k: v for k, v in b.mem.items() if k[0] < 3})
                b = Rotary(d, True, b.mem)
                widths = []
                for slot in range(4):
                    if slot:
                        b.turn(12)
                    b.rotate(3)
                    b.turn(14)
                    self.assertFalse(b.idle())
                    b.rotate(-3)
                    self.assertEqual(b.r[b.mode:b.mode+3], bytes([1, 6, 0]))
                    self.assertEqual(b.r[b.fec+2], b.unit)
                    frames = b.flush()
                    widths.append(receiver.width(frames, 30+slot*10))
                self.assertTrue(all(a > z for a, z in zip(widths, widths[1:])))
                b.idle()
                cold = Rotary(d, mem=b.mem)
                self.assertEqual(cold.r[cold.power], cold.unit*6)
                self.assertEqual(cold.r[cold.fec+2], cold.unit)

    def test_power_loss_and_reset(self):
        for d in INPUT:
            with self.subTest(d=d):
                b = Rotary(d)
                b.scene(3)
                b.turn(5)
                b.idle()
                saved_bytes = dict(b.mem)
                b.writes.clear()
                b.turn(5)
                b.idle()
                self.assertFalse(b.writes)
                b.scene(5)
                b.turn(5)
                b.idle()
                self.assertEqual(b.writes[-1][0], (4, 17))
                for cut in range(len(b.writes)):
                    test = Rotary(d, mem=saved_bytes)
                    test.scene(5)
                    test.cut = cut
                    test.turn(5)
                    self.assertFalse(test.idle())
                    cold = Rotary(d, mem=test.mem)
                    cold.turn(6)
                    self.assertFalse(cold.idle())
                    self.assertEqual(cold.r[cold.power], cold.unit*3)
                b.transfer("reset")
                cold = Rotary(d, mem=b.mem)
                rows = cold.rows()
                cold.turn(6)
                self.assertFalse(cold.idle())
                self.assertEqual(cold.rows(), rows)

    def test_reject_invalid_and_out_of_range(self):
        for d in INPUT:
            b = Rotary(d)
            b.scene(3)
            for invalid in (1, 254, 255, 10*b.unit):
                b.r[b.power] = invalid
                b.turn(5)
                self.assertFalse(b.idle())
                self.assertFalse(b.writes)
            b.turn(b.first+1-b.begin)
            b.turn(5)
            self.assertFalse(b.idle())
            self.assertTrue(b.writes)
            # The normal Fn handler persists Lo along with the selection. A
            # cold load must reject this bank only after Lo is disabled.
            b.turn(b.first+1-b.begin, -1)
            b.idle()
            cold = Rotary(d, mem=b.mem)
            self.assertFalse(cold.r[cold.state] & 2)
            rows = cold.rows()
            cold.turn(6)
            self.assertFalse(cold.idle())
            self.assertEqual(cold.rows(), rows)


if __name__ == "__main__":
    unittest.main()
