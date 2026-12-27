"""Distinguish exposure blanking from a flash-synchronous modeling pulse.

Feed the board's FIFO, select manual flash, and operate the continuous LED.
Observe the timer at both PB4 edges, throughout blanking and on recovery.
Supply virtual buses, ADC samples, clock and peripheral register banks.
"""
from __future__ import annotations

import re
import unittest

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0, UC_ARM_REG_SP as SP,
)

import feature_catalog as c
from devices import load
from verify_it32_sync import Camera
from verify_lamp_properties import LEVELS, receivers
from verify_low_hss import FLASH, RAM, STOP, read, run
from verify_manual_drive import _literal
from verify_panel_ui import _image
from verify_speedlite_sync import Digital
from verify_x5_chain import Body, ev, h, put

# Lamp task, complete receive routine, FIFO, timer handle, blank option
# (next byte is the restoration timer), flash ready, GPIO write.
DOT = {
    "v1c": (0xEB88, 0x0FBA4, 0x15620, 0x6F4, 0x4B5, 0x50A, 0xB882),
    "v1f": (0xDD74, 0x0ECB0, 0x13960, 0x6F0, 0x44F, 0x49E, 0xAC36),
    "v1n": (0xD608, 0x0E820, 0x13374, 0x7B4, 0x573, 0x5C4, 0xA302),
    "v1o": (0xD4C4, 0x0E884, 0x12974, 0x6AC, 0x169, 0x1B8, 0xA41A),
    "v1p": (0xD8AC, 0x0EB8C, 0x12F6C, 0x5E4, 0x3B7, 0x406, 0xA566),
    "v1proc": (0xF334, 0x102FC, 0x15EF4, 0x728, 0x4C5, 0x51E, 0xBECE),
    "v1prof": (0xE654, 0x0F5A4, 0x144DC, 0x710, 0x457, 0x4AC, 0xB396),
    "v1pron": (0xDE64, 0x0F094, 0x13E18, 0x898, 0x57B, 0x5D0, 0xAA56),
    "v1proo": (0xDDB0, 0x0F184, 0x13500, 0x6C4, 0x171, 0x1C6, 0xAB8E),
    "v1pros": (0xE20C, 0x0F15C, 0x140D4, 0x79C, 0x49F, 0x4F6, 0xAF46),
    "v1s": (0xD9CC, 0x0E908, 0x135AC, 0x610, 0x497, 0x4E8, 0xA80A),
    "v860iiic": (0xECDC, 0x0FD0C, 0x15740, 0x61C, 0x4B7, 0x50C, 0xB952),
    "v860iiif": (0xE040, 0x0EFF4, 0x13D44, 0x868, 0x55D, 0x5AE, 0xAE7E),
    "v860iiin": (0xD814, 0x0EAA8, 0x13674, 0x714, 0x571, 0x5C2, 0xA506),
    "v860iiio": (0xD72C, 0x0EB64, 0x12CF8, 0x610, 0x4E3, 0x534, 0xA602),
    "v860iiis": (0xDBA8, 0x0EB60, 0x13878, 0x5C4, 0x49D, 0x4EE, 0xA9DE),
}
TIMER = 0x40010000
CLOCK = 0xE000E010
RAMP = (59, 62, 66, 70, 75, 80, 85, 90, 95, 100)
# Lamp task, settings, timer handle. The R board writes CCR1 directly.
DOCK = {
    "it32": (0x20AC4, 0x152C, 0x1840),
    "it32_wz": (0x20B4C, 0x1538, 0x184C),
    "it32r": (0x20B40, 0x1570, None),
}


def tick(cpu, *_):
    cpu.mem_write(CLOCK, (read(cpu, CLOCK, 4) | (1 << 16)).to_bytes(4, "little"))


class Board:
    def __init__(self, did):
        self.p = next(receivers(did))
        self.u = u = self.p.cpu
        task, rx, fifo, pwm, blank, ready, gpio = DOT[did]
        self.task, self.rx = FLASH + task, FLASH + rx
        self.blank, self.ready = RAM + blank, RAM + ready
        self.hold = self.blank + 1
        self.level, self.switch = (RAM + i for i in LEVELS[did])
        self.mask, self.compare = (1 << 16, 28) if did.startswith("v1pro") else (1, 16)
        self.pending = None
        self.commands = []
        self.gates = []
        self.delays = []
        u.mem_map(0x40000000, 0x30000)
        u.mem_map(0x48000000, 0x20000)
        u.mem_map(0xE000E000, 0x2000)
        u.mem_write(RAM + pwm, TIMER.to_bytes(4, "little"))

        def intercept(cpu, pc, *_):
            r0, r1, r2 = (cpu.reg_read(R0 + i) for i in range(3))
            if pc == FLASH + gpio:
                if (r0, r1) == (0x48000400, 16):
                    self.gates.append((r2, self.enabled()))
                return
            if pc == FLASH + fifo:
                if r1 != 4 or self.pending is None:
                    raise AssertionError((did, r1, self.pending))
                cpu.mem_write(r0, self.pending)
                self.pending = None
            elif pc == spec["write_cmd"]:
                self.commands.append(r0)
            else:
                self.delays.append(r0)
            cpu.reg_write(PC, cpu.reg_read(LR))

        spec = load(did).SPEC
        u.hook_add(UC_HOOK_MEM_READ, tick, begin=CLOCK, end=CLOCK)
        for address in (FLASH + gpio, FLASH + fifo, spec["write_cmd"], spec["delay_us"]):
            u.hook_add(UC_HOOK_CODE, intercept, begin=address, end=address)

    def enabled(self):
        return read(self.u, TIMER, 4) & self.mask

    def state(self):
        p = self.p
        return (p.read(self.switch), p.read(self.level), p.read(self.blank + 1),
                self.enabled(), read(self.u, TIMER + self.compare, 4))

    def send(self, *values):
        self.commands.clear()
        self.gates.clear()
        self.delays.clear()
        # The one-byte main strobe triggers directly in the short-packet
        # ISR. Reading an ordinary four-byte FIFO here would be an error.
        self.pending = None if values == (0xD5,) else bytes(values).ljust(4, b"\0")
        u = self.u
        u.reg_write(SP, STOP - 256)
        u.reg_write(LR, STOP | 1)
        u.emu_start(self.rx | 1, STOP, count=250_000)
        if (u.reg_read(PC), u.reg_read(SP), self.pending, self.commands) != (
            STOP, STOP - 256, None, [58, 52]
        ):
            raise AssertionError((self.p.device, values, hex(u.reg_read(PC)), self.pending, self.commands))

    def steps(self, count=1):
        for _ in range(count):
            run(self.u, self.task)


class Dock(Body):
    def __init__(self, did, *, booted=None):
        super().__init__(did, _image(did), 4, 4, booted=booted)
        u = self.u
        _, _, profile, memory = ev._arm(did, h._original(did))
        for address, value in memory.items():
            put(u, address, value)
        put(u, RAM + 0x82A, 10)
        put(u, profile, 1)
        task, settings, handle = DOCK[did]
        if handle:
            put(u, RAM + handle, TIMER, 4)
        u.hook_add(UC_HOOK_MEM_READ, tick, begin=CLOCK, end=CLOCK)
        self.task = FLASH + task
        self.blank = RAM + settings + 28
        self.compare = TIMER + 28 if handle else 0x40000034
        self.hold = RAM + (0xAF2 if handle else 0xAF4)

    def enabled(self):
        return read(self.u, self.compare, 4)

    def send(self, *values):
        return self.receive([bytes(values)])

    def steps(self, count=1):
        for _ in range(count):
            run(self.u, self.task)


def hss_timer(did, u):
    """Bind the flash PWM independently of the continuous-light timer."""
    im = _image(did)
    base = load(did).DEVICE["base"]

    def unique(pattern):
        match, = re.finditer(pattern, im, re.DOTALL)
        return base + match.start()

    def skip_adc(cpu, pc, *_):
        cpu.reg_write(PC, cpu.reg_read(LR) if did in DOT else pc + 5)

    if did in DOT:
        timer = 0x40000400
        setup = unique(b"\x10\xb5.\x4a\x40\x1e\x13\x68\xd8\x62")
        put(u, _literal(im, base, setup + 2), timer, 4)
        adc = unique(b"\x7f\xb5[\x0c\x14]\x22.\x49.\x48")
        u.hook_add(UC_HOOK_CODE, skip_adc, begin=adc, end=adc)
    else:
        timer = 0x40002000 if did == "it32r" else 0x40000C00
        handle = {"it32": 0x16D8, "it32_wz": 0x16E4, "it32r": 0x17F4}[did]
        put(u, RAM + handle, timer, 4)
        adc = unique(b"\x10\xb5\x84\xb0\x16\x48")
        for site in (adc + 6, adc + 88):  # DMA stop and start only
            u.hook_add(UC_HOOK_CODE, skip_adc, begin=site, end=site)
        for offset in (8, 32, 56, 80):
            put(u, _literal(im, base, adc + 10) + offset, 2048, 4)
    return timer


def sequences():
    """Use native shutter outputs. The P body supplies the missing C0=6."""
    image = _image("it32_wz")
    for slot in range(8):
        for high in (0, 1):
            if slot == 7:
                shot = Digital("v1p").round("M", "M", high, 0, "late", 0)
            else:
                sender = Camera("it32_wz", image, slot)
                sender.configure(1, 2, 0, high)
                put(sender.u, sender.all, 1)
                shot = sender.shutter(high, "late")
            yield slot, high, [bytes.fromhex(f) for f in shot["frames"]]


class Blanking(unittest.TestCase):
    def test_first_nonzero_step(self):
        for did in (*DOT, *DOCK):
            with self.subTest(device=did):
                board = Board(did) if did in DOT else Dock(did)
                u = board.u
                if did in DOT:
                    put(u, load(did).SPEC["cfn_idx_ram"] + 1, 4)
                    put(u, board.ready - 2, 500, 2)
                put(u, board.ready, 1)
                put(u, board.blank, 1)
                for group, key, value in (
                    (80, 0xC0, 1), (80, 0xB3, 0), (10, 0xB1, 1),
                    (10, 0xBC, 30), (10, 0xD3, 1), (10, 0xD1, 10),
                ):
                    board.send(0xA9, group, key, value)
                board.steps(2)
                self.assertTrue(board.enabled())
                compare = TIMER + board.compare if did in DOT else board.compare
                self.assertEqual(read(u, compare, 4), 20 if did == "it32r" else 1)
                for _ in range(2):
                    board.send(0xA9, 80, 0xB4, 2)
                    self.assertEqual((board.enabled(), read(u, board.hold)), (0, 50))
                widths = board.send(0xD5, 0x19)
                if did in DOT:
                    self.assertEqual(board.gates, [(1, 0), (0, 0)])
                else:
                    self.assertEqual(widths, [106 * 168])
                self.assertFalse(board.enabled())

    def test_camera_sequences(self):
        frames = list(sequences())
        self.assertEqual(len(frames), 16)
        for slot, high, train in frames:
            profile = (2, 5, 4, 1, 3, 7, 1, 6)[slot]
            self.assertIn(bytes((0xA9, 80, 0xC0, profile)), train)
            self.assertIn(bytes((0xA9, 80, 0xB3, high)), train)
            self.assertIn(b"\xa9\x0a\xbc\x1e", train)
            end = b"\xd5" if high and profile in (2, 4, 5, 7) else b"\xd5\x19"
            self.assertEqual(train[-2:], [b"\xa9\x50\xb4\x02", end])
        for did in (*DOT, *DOCK):
            with self.subTest(device=did):
                self.check_camera(did, frames)

    def check_camera(self, did, frames):
        dot = did in DOT
        board = Board(did) if dot else Dock(did)
        u = board.u
        if dot:
            put(u, load(did).SPEC["cfn_idx_ram"] + 1, 4)
            put(u, board.ready - 2, 500, 2)
        timer = hss_timer(did, u)
        trace = []

        def observe(cpu, _, address, size, value, user):
            if address in (timer, timer + 52):
                trace.append((address - timer, value, board.enabled()))

        u.hook_add(UC_HOOK_MEM_WRITE, observe, begin=timer, end=timer + 52)
        board.send(0xA9, 80, 0xC0, 1)
        board.send(0xA9, 10, 0xD3, 1)
        board.send(0xA9, 10, 0xD1, 45 if dot else 75)
        board.steps(250)
        put(u, board.ready, 1)
        put(u, board.blank, 1)
        lit = board.enabled()
        self.assertGreater(lit, 0)
        # Restore the same lit RX, including the separate iT32 level bank,
        # before each real train. No polling between preparation and main.
        regions = [(RAM, 0x2000), (TIMER, 256), (timer, 256), (0x40000000, 256)]
        if not dot:
            regions.append((0x1000FF00, 256))
        saved = [(p, bytes(u.mem_read(p, n))) for p, n in regions]
        context = u.context_save()
        for group, command in ((11, 2), (80, 1), (80, 0)):
            board.send(0xA9, group, 0xB4, command)
            self.assertEqual((board.enabled(), read(u, board.hold)), (lit, 0))
        for slot, high, train in frames:
            expected = None
            for blank in (0, 1):
                with self.subTest(slot=slot, high=high, blank=blank):
                    u.context_restore(context)
                    for address, raw in saved:
                        u.mem_write(address, raw)
                    put(u, board.blank, blank)
                    trace.clear()
                    for frame in train[:-2]:
                        board.send(*frame)
                    self.assertEqual((board.enabled(), read(u, board.hold)), (lit, 0))
                    board.send(*train[-2])
                    active = 0 if blank else lit
                    self.assertEqual((board.enabled(), read(u, board.hold)), (active, 50 * blank))
                    self.assertFalse(trace)
                    result = board.send(*train[-1])
                    self.assertEqual(board.enabled(), active)
                    if dot:
                        on = sum(edge for edge, _ in board.gates)
                        self.assertGreaterEqual(on, 5 if high else 1)
                        self.assertEqual({val for _, val in board.gates}, {active})
                        self.assertEqual(board.gates[-1][0], 0)
                        if not high:
                            self.assertEqual(board.gates, [(1, active), (0, active)])
                    elif not high:
                        self.assertEqual(result, [106 * 168])
                    if high:
                        periods = [value for reg, value, _ in trace if reg == 52]
                        self.assertEqual({val for _, _, val in trace}, {active})
                        self.assertEqual(len(periods), 81 if dot else 82)
                        self.assertTrue(all(periods[:81]))
                        if not dot:
                            self.assertEqual(periods[-1], 0)
                        self.assertEqual([v for reg, v, _ in trace if not reg], [1] if dot else [1, 0])
                        # Same complete flash command sequence with INTER on or off.
                        actual = [(reg, value) for reg, value, _ in trace]
                        if blank:
                            self.assertEqual(actual, expected)
                            if slot in (5, 7):
                                board.steps(265)
                                self.assertEqual((board.enabled(), read(u, board.hold)), (lit, 0))
                        else:
                            expected = actual
                    else:
                        self.assertFalse(trace)

    def test_dock_receiver(self):
        self.assertEqual(set(DOCK), c.X5)
        for did, (_, _, handle) in DOCK.items():
            with self.subTest(device=did):
                body = Dock(did)
                u = body.u
                lit = 90 if handle else 1011
                steps = body.steps

                def output(left, pwm):
                    self.assertEqual((read(u, body.hold), body.enabled()), (left, pwm))
                    if handle:
                        self.assertEqual(bool(read(u, TIMER, 4) & (1 << 16)), bool(pwm))

                body.receive([bytes((0xA9, 10, k, v))
                              for k, v in ((0xB1, 1), (0xBC, 45), (0xD3, 1), (0xD1, 75))])
                body.receive([b"\xa9\x0b\xd3\x00"])

                # TEST and accepted MAIN both blank before any lamp task.
                # While prepared, the periodic task keeps the hold at 49.
                for blank, cancel, wait in (
                    (True, False, 0), (True, False, 8), (False, False, 1),
                    (False, False, None), (True, False, None), (True, True, None),
                ):
                    put(u, body.blank, int(blank))
                    put(u, body.ready, 1)
                    steps(250)
                    output(0, lit)
                    if wait is None:
                        left = 50 if blank else 0
                        self.assertEqual(body.receive([b"\xd5\x09"]), [9744])
                    else:
                        power = 60 if wait else 45
                        body.receive([bytes((0xA9, *fields)) for fields in (
                            (80, 0xB3, 0), (10, 0xB1, 1), (10, 0xBC, power), (80, 0xB4, 2),
                        )])
                        steps(wait)
                        left = (49 if wait else 50) if blank else 0
                        output(left, 0 if left else lit)
                        self.assertEqual(body.receive([b"\xd5\x19"]), [6216 if wait else 9744])
                    output(left, 0 if left else lit)
                    # Body stops immediately after the exposure timer write.
                    # Resume past its NOP so the real end routine clears busy.
                    resume = FLASH + body.s.rx_output
                    self.assertEqual(bytes(u.mem_read(resume, 2)), b"\0\xbf")
                    stop = FLASH + body.s.rx_done
                    u.emu_start((resume + 2) | 1, stop, count=300_000)
                    self.assertEqual(u.reg_read(PC), stop)
                    for remaining in reversed(range(left)):
                        if cancel and remaining == 24:
                            body.receive([b"\xa9\x0a\xd3\x00"])
                        steps(1)
                        output(remaining, 0)
                    steps(250)
                    output(0, 0 if cancel else lit)
                    self.assertEqual(tuple(read(u, RAM + i) for i in LEVELS[did]), (7, int(not cancel)))
                    body.receive([b"\xa9\x0a\xbc\x2d"])

    def test_prepared_main(self):
        for did in DOT:
            with self.subTest(device=did):
                q = Board(did)
                q.u.mem_write(load(did).SPEC["cfn_idx_ram"] + 1, b"\4")  # RX
                q.u.mem_write(q.ready - 2, (500).to_bytes(2, "little"))
                q.send(0xA9, 80, 0xC0, 1)
                q.send(0xA9, 10, 0xD3, 1)
                q.send(0xA9, 10, 0xD1, 45)
                q.steps(210)
                pro = did.startswith("v1pro")
                widths = (131, 86) if pro else (116 if did.startswith("v860") else 115, 71)
                # Even a back-to-back pair must blank before both gate edges.
                for blank, wait, power in ((1, 1, 45), (1, 0, 60), (0, 2, 45), (1, 65, 60)):
                    q.u.mem_write(q.ready, b"\1")
                    q.u.mem_write(q.blank, bytes([blank]))
                    for fields in ((80, 0xB3, 0), (10, 0xB1, 1), (10, 0xBC, power), (80, 0xB4, 2)):
                        q.send(0xA9, *fields)
                    q.steps(wait)
                    hold = (49 if wait else 50) if blank else 0
                    active = 0 if hold else q.mask
                    self.assertEqual(q.state(), (1, 4, hold, active, 75))
                    q.send(0xD5, 0x19)
                    self.assertEqual(q.gates, [(1, active), (0, active)])
                    width = widths[int(power == 60)]
                    if not pro and did[-1] in "fop":
                        self.assertEqual(q.delays, [8, width, 2000])
                    else:
                        self.assertEqual(read(q.u, CLOCK + 4, 4), width * 48)
                    q.steps(260)
                    self.assertEqual(q.state(), (1, 4, 0, q.mask, 75))
                    self.assertEqual(q.p.read(q.p.power), power)

    def test_gate_and_ramp(self):
        self.assertEqual(set(DOT), c.DOT)
        for did in DOT:
            with self.subTest(device=did):
                q = Board(did)
                q.send(0xA9, 10, 0xB1, 1)
                q.send(0xA9, 10, 0xBC, 60)
                self.assertEqual(q.p.read(q.p.power), 60)
                q.send(0xA9, 10, 0xD3, 1)
                for slot, target in enumerate(RAMP):
                    q.send(0xA9, 10, 0xD1, 10 * (slot + 1))
                    q.send(0xA9, 11, 0xD1, 100 if slot < 8 else 1)
                    q.steps(202 if slot == 0 else 14)
                    self.assertEqual(q.state(), (1, slot, 0, q.mask, target))
                for blank in (0, 1):
                    q.u.mem_write(q.blank, bytes([blank]))
                    q.u.mem_write(q.ready, b"\x01")
                    q.send(0xD5, 9)
                    active = 0 if blank else q.mask
                    self.assertEqual(q.gates, [(1, active), (0, active)])
                    self.assertEqual(q.state(), (1, 9, 50 * blank, active, 100))
                    if blank:
                        for left in reversed(range(50)):
                            q.steps()
                            self.assertEqual(q.state(), (1, 9, left, 0, 100))
                        q.steps(202)
                        self.assertEqual(q.state(), (1, 9, 0, q.mask, 100))
                q.send(0xD5, 0x88)
                q.steps()
                self.assertEqual(q.state(), (0, 9, 0, 0, 100))
                q.u.mem_write(q.ready, b"\x01")
                q.send(0xD5, 9)
                self.assertEqual(q.gates, [(1, 0), (0, 0)])
                q.steps(260)
                self.assertEqual(q.state(), (0, 9, 0, 0, 100))
                self.assertEqual(q.p.read(q.p.power), 60)


if __name__ == "__main__":
    unittest.main()
