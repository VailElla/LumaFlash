"""Older studio heads, from FIFO commands to timer, LED and release pins.

Use a recognized type 2 head on the modular boards. The idle application
task, ADC-ready input and user blanking setting are supplied by the bench.
Compare the short test release with a prepared manual exposure. Run the
board's own calibration lookup using the first table bank and a fixed ADC.
"""
from __future__ import annotations

import unittest

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0

from verify_lamp_blanking import CLOCK, TIMER, tick
from verify_lamp_properties import LEVELS, receivers
from verify_low_hss import FLASH as F, RAM as R, read, run

# Receiver, FIFO, RF command, delay, idle command, ready, task, timer handle.
BOARDS = {
    "ad100": (0xAA74, 0x0CB4A, 0x0CDF4, 0x0CAB8, 0x1B2, 0x1B8, 0x98F8, 0x0260),
    "ad300": (0xA898, 0x0C294, 0x0C53C, 0x0C200, 0x1E3, 0x1EA, 0x99FC, 0x041C),
    "ad400": (0xBC08, 0x0DFF6, 0x0E2BC, 0x0DF88, 0x13C, 0x162, 0xAB4C, 0x0310),
    "ad600pro": (0xB904, 0x0E07C, 0x0E1D0, 0x0DE9C, 0x148, 0x172, 0xA8DC, 0x1328),
    "ad1200": (0xBCC8, 0x0E04E, 0x0E314, 0x0DF88, 0x173, 0x1C2, 0xAE1C, 0x02F0),
    "ad600bm_g3": (0xB38C, 0x0D8A6, 0x0DB6C, 0x0D838, 0x131, 0x172, 0xA740, 0x080C),
    "ad200": (0xA954, 0x0C8BC, 0x0CB64, 0x0C828, 0x1A0, 0x1A6, 0x9C14, 0x0318),
    "ad200a": (0xA7CC, 0x0C6C6, 0x0C984, 0x0C5F2, 0x084, 0x08A, 0x9A90, 0x0154),
    "ad200_v1": (0x9E40, 0x0BFD4, 0x0C120, 0x0BD8E, 0x07C, 0x082, 0x9038, 0x013C),
    "p2400": (0xF7E4, 0x1355A, 0x13768, 0x12F90, 0x1EB, 0x24E, 0xE968, 0x0360),
}
# Compare register offset and the counts observed for D1 requests of 18, 45, 85.
PWM = {
    "ad100": (20, (990, 1220, 1650)),
    "ad300": (20, (850, 875, 920)),
    "ad400": (20, (2910, 2640, 1880)),
    "ad600pro": (28, (175, 148, 106)),
    "ad1200": (28, (176, 144, 74)),
    "ad600bm_g3": (28, (183, 143, 10)),
    "p2400": (28, (160, 135, 90)),
}
# Option, hold countdown, amount consumed by one complete lamp task.
BLANKING = {
    "ad400": (0x13EA, 0x18A, 1),
    "ad600pro": (0x1296, 0x19A, 1),
    "ad1200": (0x13CA, 0x1EE, 2),
    "ad600bm_g3": (0x13E, 0x1A4, 1),
    "p2400": (0x1834, 0x22E, 2),
}
# Manual lookup, two expected gate widths for BC=45 and BC=60. The last
# two boards report SysTick reloads, the others call a delay routine.
MANUAL = {
    "ad100": (0x65CC, 107, 66),
    "ad300": (0x5EB4, 222, 143),
    "ad400": (0x7D48, 224, 145),
    "ad600pro": (0x7AF4, 260, 171),
    "ad1200": (0x7F40, 275, 177),
    "ad200": (0x6118, 182, 117),
    "ad200a": (0x6000, 182, 117),
    "ad200_v1": (0x5A98, 191, 117),
    "ad600bm_g3": (0x6BF0, 12576, 7680),
    "p2400": (0x4E60, 1056, 600),
}
CALIBRATION = {
    "ad300": (0x160, 0xD2FC),
    "ad400": (0x1C4, 0x14048),
    "ad600pro": (0x1D0, 0x12D8C),
}


class Head:
    def __init__(self, did, blank=True):
        self.did = did
        self.path = next(receivers(did))
        self.u = u = self.path.cpu
        entry, fifo, strobe, delay, command, ready, task, handle = BOARDS[did]
        self.entry, self.task = F + entry, F + task
        self.ready, self.command = R + ready, R + command
        self.pending = None
        self.commands = []
        self.edges = []
        self.delays = []
        u.mem_map(0x40000000, 0x30000)
        u.mem_map(0x48000000, 0x20000)
        u.mem_map(0x50000000, 0x10000)
        u.mem_map(0xE000E000, 0x2000)
        self.base = 0x50000000 if did in ("ad200a", "ad200_v1") else 0x48000000
        if did in BLANKING:
            self.put(BLANKING[did][0], int(blank))
        if did.startswith("ad200"):
            self.put(0x1D0 if did == "ad200" else 0xA, 2)
            self.timer = 0x40012C00 if did == "ad200" else 0x40001000
        else:
            self.timer = TIMER
        self.put(handle, self.timer, 4)
        if did in ("ad100", "ad300"):
            self.put(0x16B if did == "ad100" else 0x197, 55)
        if did == "ad1200":
            self.put(0x1FE, 1)
        if did == "p2400":
            self.put(0x230, 8)  # Clock scale fixture for the virtual SysTick.

        def io(cpu, pc, *_):
            arg = cpu.reg_read(R0)
            if pc == F + fifo:
                if cpu.reg_read(R0 + 1) != 4 or self.pending is None:
                    raise AssertionError((did, self.pending))
                cpu.mem_write(arg, self.pending)
                self.pending = None
            elif pc == F + strobe:
                self.commands.append(arg)
            else:
                self.delays.append(arg)
            cpu.reg_write(PC, cpu.reg_read(LR))

        def watch(cpu, access, addr, size, value, context):
            self.edges.append((addr, value))

        for site in (fifo, strobe, delay):
            u.hook_add(UC_HOOK_CODE, io, begin=F + site, end=F + site)
        u.hook_add(UC_HOOK_MEM_READ, tick, begin=CLOCK, end=CLOCK)
        u.hook_add(UC_HOOK_MEM_WRITE, watch, begin=self.base, end=self.base + 0x1FFF)

    def put(self, off, value, width=1):
        self.u.mem_write(R + off, value.to_bytes(width, "little"))

    def send(self, *packet):
        self.commands.clear()
        self.edges.clear()
        self.delays.clear()
        self.pending = bytes(packet).ljust(4, b"\0")
        run(self.u, self.entry)
        if self.pending is not None or self.commands != [58, 52]:
            raise AssertionError((self.did, packet, self.pending, self.commands))

    def steps(self, n=1):
        self.edges.clear()
        for _ in range(n):
            run(self.u, self.task)

    def active(self):
        dim, switch = LEVELS[self.did]
        return read(self.u, R + (switch or dim))

    def main(self, level):
        if self.did in CALIBRATION:
            slot, bank = CALIBRATION[self.did]
            self.put(slot, F + bank, 4)
        if self.did == "ad600bm_g3":
            self.put(0x11E, 1)
            self.put(0x13B, 3)
        self.u.mem_write(self.ready - 2, (500).to_bytes(2, "little") + b"\1")
        for frame in ((80, 0xB3, 0), (10, 0xB1, 1), (10, 0xBC, level), (80, 0xB4, 2)):
            self.send(0xA9, *frame)
        run(self.u, F + MANUAL[self.did][0])
        if self.did == "p2400":
            self.put(0x214, 1)
        self.steps()
        self.send(0xD5, 0x19)

    def release(self):
        if self.did == "p2400":
            run(self.u, F + 0x4E60)
            self.put(0x214, 1)
        elif self.did == "ad600bm_g3":
            self.put(0x11E, 1)
            self.put(0x13B, 3)
            run(self.u, F + 0x6BF0)
        else:
            self.send(0xA9, 10, 0xB1, 0)
        self.u.mem_write(self.ready, b"\1")
        self.u.mem_write(self.command, b"\0")
        self.send(0xD5, 9)


class Continuous(unittest.TestCase):
    def check_output(self, q, index):
        did = q.did
        dark = index is None
        self.assertEqual(bool(q.active()), not dark)
        if did in PWM:
            off, table = PWM[did]
            if not dark:
                self.assertEqual(read(q.u, TIMER + off, 4), table[index])
            if did == "p2400":
                if dark:
                    self.assertEqual(read(q.u, TIMER + off, 4), 255)
            elif did in BLANKING:
                gpio = q.base + (0xC00 if did == "ad1200" else 0)
                self.assertIn((gpio + (0x28 if dark else 0x18), 128), q.edges)
            else:
                self.assertEqual(bool(read(q.u, TIMER, 4) & 65536), not dark)
                if did == "ad300" and not dark:
                    self.assertEqual(read(q.u, TIMER + 8, 4), (980, 1155, 1475)[index])
            return
        port = q.base + (0x1400 if did == "ad200" else 0x1C00)
        self.assertIn((port + (0x28 if dark else 0x18), 1), q.edges)
        if not dark:
            if index == 2:
                # The high setting uses the pin directly, with no new reload.
                self.assertIn((q.base + 0x28, 16), q.edges)
            else:
                counts = (57, 127) if did == "ad200" else (49, 119)
                self.assertEqual(read(q.u, q.timer + 44, 4), counts[index])

    def test_group_master_and_restoration(self):
        for did in BOARDS:
            with self.subTest(device=did):
                q = Head(did)
                q.send(0xA9, 10, 0xD3, 1)
                for i, value in enumerate((18, 45, 85)):
                    q.send(0xA9, 10, 0xD1, value)
                    q.send(0xA9, 11, 0xD3, 0)
                    q.steps(400 if did in PWM else 1)
                    self.check_output(q, i)
                for off, on in (((0xD5, 0x88), (0xD5, 0x89)),
                                ((0xA9, 10, 0xD3, 0), (0xA9, 10, 0xD3, 1))):
                    q.send(*off)
                    q.steps()
                    self.check_output(q, None)
                    q.send(*on)
                    q.steps(400 if did in PWM else 1)
                    self.check_output(q, 2)
                q.send(0xD5, 0x89)
                q.send(0xA9, 10, 0xD3, 0)
                q.steps(110 if did in PWM else 1)
                self.check_output(q, None)

    def test_prepared_main(self):
        self.assertEqual(BOARDS.keys(), MANUAL.keys())
        for did, (_, high, low) in MANUAL.items():
            for value, width in ((45, high), (60, low)):
                with self.subTest(device=did, power=value):
                    q = Head(did)
                    q.send(0xA9, 10, 0xD3, 1)
                    q.send(0xA9, 10, 0xD1, 45)
                    q.steps(400 if did in PWM else 1)
                    self.check_output(q, 1)
                    q.main(value)
                    if did == "p2400":
                        port, gate = q.base + 0x800, 512
                    elif did in BLANKING:
                        port, gate = q.base + 0x400, 16
                    else:
                        port, gate = q.base, 128
                    start = q.edges.index((port + 0x18, gate))
                    self.assertGreater(q.edges.index((port + 0x28, gate)), start)
                    if did in ("ad600bm_g3", "p2400"):
                        self.assertEqual(read(q.u, CLOCK + 4, 4), width)
                    else:
                        self.assertEqual(q.delays[:2], [width, 3000])
                    if did in BLANKING:
                        self.assertEqual(read(q.u, R + BLANKING[did][1], 2), 100)
                        if did != "p2400":
                            line = q.base + (0xC00 if did == "ad1200" else 0)
                            self.assertLess(q.edges.index((line + 0x28, 128)), start)
                    q.steps(400 if did in PWM else 1)
                    self.check_output(q, 1)

    def test_shutter_and_lamp_timer(self):
        for did in BOARDS:
            for blank in ((False, True) if did in BLANKING else (False,)):
                with self.subTest(device=did, blank=blank):
                    q = Head(did, blank)
                    for prop, value in ((0xB1, 1), (0xBC, 45), (0xD3, 1), (0xD1, 45)):
                        q.send(0xA9, 10, prop, value)
                    q.steps(400 if did in PWM else 1)
                    self.check_output(q, 1)
                    q.release()
                    if did == "p2400":
                        port, gate, clocks = q.base + 0x800, 512, 1056
                    elif did in BLANKING:
                        port, gate, clocks = q.base + 0x400, 16, 12576
                    else:
                        port, gate, clocks = q.base, 128, None
                    start = q.edges.index((port + 0x18, gate))
                    self.assertGreater(q.edges.index((port + 0x28, gate)), start)
                    if did in ("p2400", "ad600bm_g3"):
                        self.assertEqual(read(q.u, CLOCK + 4, 4), clocks)
                    else:
                        expected = 70 if did.startswith("ad200") else 50 if did in ("ad400", "ad600pro") else 100
                        self.assertEqual(q.delays[:2], [expected, 3000])
                    if did in BLANKING:
                        _, timer, decrement = BLANKING[did]
                        self.assertEqual(read(q.u, R + timer, 2), 100 if blank else 0)
                        if blank:
                            if did != "p2400":
                                line = q.base + (0xC00 if did == "ad1200" else 0)
                                self.assertLess(q.edges.index((line + 0x28, 128)), start)
                            q.steps()
                            self.assertEqual(read(q.u, R + timer, 2), 100 - decrement)
                            if did == "p2400":
                                self.assertEqual(read(q.u, TIMER + 28, 4), 255)
                            q.steps(100 // decrement - 1)
                            self.assertEqual(read(q.u, R + timer, 2), 0)
                    q.steps(400 if did in PWM else 1)
                    self.check_output(q, 1)


if __name__ == "__main__":
    unittest.main()
