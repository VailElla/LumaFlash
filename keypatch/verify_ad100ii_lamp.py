"""Replay both AD100 Pro II switches, both receivers, PWM and PA7.

Run the startup copy to obtain the ten board values. The two sampled
input registers, GPIO writes and live timer register windows are virtual.
ADC transfer boundaries and delay loops stand in for physical peripherals.
"""
from functools import lru_cache
from itertools import product
import unittest

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE

from devices import ad100proii as board
from verify_lamp_master import RADIOS
from verify_lamp_properties import receivers
from verify_low_hss import FLASH as F, RAM as R, STOP, LR, PC, SP, R0, R1, read
from verify_panel_ui import _image

DEVICE = "ad100proii"
PWM, GATE = 0x40000C00, 0x40020018
CURVE = (20, 35, 50, 65, 80, 100, 120, 140, 160, 180)
# Dispatch, B1/B3 mode bits, preparation, first accepted PA7 edge.
RELEASE = (
    (0xE97C, 0, 10, 0xDFF0), (0xE97C, 1, 10, 0x1247C),
    (0xE97C, 17, 26, 0x1237E), (0xE97C, 2, 10, 0x13EEA),
    (0x17CF8, 0, 10, 0x17BD8), (0x17CF8, 0, 26, 0x17AC2),
    (0x17CF8, 2, 10, 0x17CA4), (0x1695C, 2, 10, 0x13F6A),
)


@lru_cache(maxsize=2)
def build(enabled):
    return _image(DEVICE) if enabled else _image(DEVICE, led_flash_mode=False)


class Head:
    def __init__(self, enabled=True):
        image = build(enabled)
        self.u = u = next(receivers(DEVICE, image)).cpu
        u.mem_map(0x40000000, 0x40000)
        u.reg_write(SP, R + 0x1BB00)
        u.emu_start(F + 0xC189, F + 0xC228, count=800000)
        if u.reg_read(PC) != F + 0xC228 or tuple(u.mem_read(R + 0xE8, 10)) != CURVE:
            raise AssertionError("Incomplete AD100 Pro II startup copy")
        self.task = board._bl_target(F + 0x2C1F6, self.at(image, 0x2C1F6)) - F
        self.pending = None
        self.events = []
        self.switches = []
        self.led = []

        def observe(cpu, addr, *_):
            where = addr - F
            if where in (0x11A12, 0x16AAC):
                self.switches.append(where)
                return
            if where in (0x15452, 0x1FCC4):
                if self.pending is None or len(self.pending) != cpu.reg_read(R1):
                    raise AssertionError("Invalid FIFO transfer")
                cpu.mem_write(cpu.reg_read(R0), self.pending)
                self.pending = None
            if where == 0x1AA78:
                self.events.append(("delay", cpu.reg_read(R0)))
            cpu.reg_write(PC, cpu.reg_read(LR))

        def edge(cpu, _access, _addr, _size, value, _data):
            if value in (0x80, 0x800000):
                self.events.append((cpu.reg_read(LR) - F - 5, value))
                self.led.append(self.output())

        for site in (0x11A12, 0x16AAC, 0x15452, 0x15520, 0x1FCC4, 0x1FE5C,
                     0x1AA78, 0x1A586, 0xF68C, 0xF7E0, 0xDEB8, 0xF104):
            u.hook_add(UC_HOOK_CODE, observe, begin=F + site, end=F + site)
        u.hook_add(UC_HOOK_MEM_WRITE, edge, begin=GATE, end=GATE)
        self.set(0x86C, PWM, 4)
        self.set(0x7EC, 0x40000400, 4)
        self.set(0x8EC, 0x40014400, 4)
        for port in (0x40020410, 0x40020810, 0x40020C10):
            u.mem_write(port, b"\xff" * 4)
        self.set(0xD6, 2, 2)
        self.set(0x9BB, 1)
        self.set(0x9BD, 25)
        self.set(0x2EC, 1)
        self.send(0xA9, 10, 0xD8, 40)

    @staticmethod
    def at(image, pc):
        start = F + pc - board.BASE
        return image[start:start + 4]

    def set(self, reg, value, n=1):
        self.u.mem_write(R + reg, value.to_bytes(n, "little"))

    def get(self, reg, n=1):
        return read(self.u, R + reg, n)

    def output(self):
        return (read(self.u, PWM + 0x20, 4) >> 12) & 1, read(self.u, PWM + 0x40, 4)

    def run(self, pc):
        u = self.u
        u.reg_write(LR, STOP | 1)
        u.reg_write(SP, STOP - 256)
        u.emu_start((F + pc) | 1, STOP, count=100000)
        if u.reg_read(PC) != STOP or u.reg_read(SP) != STOP - 256:
            raise AssertionError((hex(pc), hex(u.reg_read(PC)), hex(u.reg_read(SP))))

    def send(self, *packet, radio=0):
        self.pending = (b"" if radio else bytes([self.get(0x9BD)])) + bytes(packet).ljust(4, b"\0")
        self.run(RADIOS[DEVICE][radio + 1][0])
        if self.pending is not None:
            raise AssertionError("No receive")

    def tick(self, n=1):
        for _ in range(n):
            self.run(self.task)

    def press(self, home=False, scans=None):
        self.set(0x2EC, int(home))
        port, pin = (0x40020C10, 1 << 10) if home else (0x40020810, 8)
        for bits, periods in ((0xFFFF ^ pin, scans or (42 if home else 1)), (0xFFFF, 1)):
            self.u.mem_write(port, bits.to_bytes(4, "little"))
            for _ in range(periods * 5):
                self.run(0x117DC)
                self.tick()

    def select(self, home=False):
        self.press(home)
        self.press(home)
        self.press(home)
        self.tick(20)

    def fire(self, route, ready=1):
        pc, mode, prep, _ = route
        for reg, value in ((0x34, mode), (0x39, prep), (0x40, int(prep == 26)), (0x44, ready),
                           (0x3A, int(pc == 0x1695C)), (0x30, 1), (0x9AF, 1),
                           (0x116, 40), (0x117, 42), (0x7D, int(pc == 0x1695C))):
            self.set(reg, value)
        self.set(0x54, 77, 2)
        self.events.clear()
        self.led.clear()
        self.run(pc)


class Modeling(unittest.TestCase):
    def test_switches(self):
        for home in (False, True):
            q = Head()
            if home:
                q.press(True, 41)
                self.assertEqual((q.switches, q.output()), ([], (0, 0)))
            q.select(home)
            self.assertEqual(q.switches, [0x11A12 if home else 0x16AAC] * 3)
            self.assertEqual((q.get(0x96), q.get(0x5D0), q.output()), (1, 0xD6, (0, 20)))
            q.press(home)
            self.assertEqual((q.get(0x96), q.get(0x5D0), q.output()), (0, 0, (0, 0)))
            q.press(home)
            q.tick(20)
            self.assertEqual(q.output(), (1, 20))
            q.press(home)
            q.tick(400)
            q.press(home)
            q.tick(20)
            self.assertEqual(q.output(), (1, 20))
            q.press(home)
            q.set(0x9B0, 1)
            q.press(home)
            self.assertEqual(q.get(0x5D0), 0)
        q = Head()
        q.set(0x5D0, 2**64 - 1, 8)
        q.run(board._bl_target(F + 0x2C11E, q.at(build(True), 0x2C11E)) - F)
        self.assertEqual(q.get(0x5D0, 8), 0)

    def test_release(self):
        for route in RELEASE:
            with self.subTest(site=hex(route[-1])):
                base, q = Head(False), Head()
                for head in (base, q):
                    head.select()
                    head.fire(route)
                    self.assertEqual(head.events[0], (route[-1], 128))
                    self.assertEqual(set(head.led), {(1, 20)})
                self.assertEqual(q.events, base.events)
                q.tick(15)
                self.assertEqual(q.output(), (1, 20))
                q.tick()
                self.assertEqual(q.output(), (0, 20))
                base.tick(16)
                self.assertEqual(base.output(), (1, 20))
                if route[0] != 0x1695C:
                    q.fire(route, 0)
                    self.assertEqual(q.led, [])
                    self.assertEqual(q.output(), (0, 20))

    def test_both_radios(self):
        for radio, command in product((0, 1), (9, 25)):
            with self.subTest(radio=radio, command=command):
                q = Head()
                q.select()
                q.set(0x44, 1)
                for i, value in enumerate(CURVE):
                    q.send(0xA9, 10, 0xD1, 10 * i + 1, radio=radio)
                    q.tick(21)
                    q.send(0xA9, 11, 0xD3, 0, radio=radio)
                    q.send(0xA9, 10, 0xD6, 0, radio=radio)
                    expected = 10 + value // 2
                    self.assertEqual((q.output(), q.get(0xC7)), ((0, expected), i))
                    q.send(0xD5, command, radio=radio)
                    self.assertEqual((q.led[-1], q.get(0x5D1)), ((1, expected), 16))
                    q.tick(16)
                    self.assertEqual(q.output(), (0, expected))
                q.send(0xD5, 0x88, radio=radio)
                q.send(0xD5, 0x89, radio=radio)
                q.tick(99)
                self.assertEqual((q.get(0xDD), q.output()), (1, (0, 0)))
                q.send(0xD5, 0x88, radio=radio)
                q.tick(101)
                self.assertEqual((q.get(0x96), q.get(0xDD), q.output()), (0, 0, (0, 0)))
                q.send(0xD5, command, radio=radio)
                self.assertEqual(q.led[-1], (0, 0))
                q.send(0xD5, 0x89, radio=radio)
                q.tick(280)
                self.assertEqual(q.output(), (0, 100))
                q.send(0xD5, command, radio=radio)
                self.assertEqual(q.led[-1], (1, 100))

    def test_metering(self):
        for radio, profile in product((0, 1), range(1, 8)):
            with self.subTest(radio=radio, profile=profile):
                q = Head()
                q.select()
                q.set(0x44, 1)
                for field, value in ((0xC0, profile), (0xB1, 0), (0xB4, 1)):
                    q.send(0xA9, 10, field, value, radio=radio)
                self.assertTrue(q.led)
                self.assertEqual(set(q.led), {(0, 20)})
                self.assertEqual(q.get(0x5D1), 0)

    def test_stop_and_restart(self):
        for stop in (0x11F, 0x7A, 0xA4, 0x139, 0x1AA, 0x9B0, 0x96):
            with self.subTest(stop=hex(stop)):
                q = Head()
                q.select()
                q.fire(RELEASE[0])
                q.set(stop, 0 if stop == 0x96 else 1)
                q.fire(RELEASE[0])
                self.assertEqual((q.led[-1][0], q.get(0x5D1)), (0, 0))
                q.tick()
                self.assertEqual(q.output()[0], 0)
                if stop == 0x9B0:
                    self.assertEqual(q.get(0x5D0), 0)
                    self.assertEqual(q.get(0x1AA, 2), 49)
                    q.tick(48)
                    self.assertEqual(q.output()[0], 0)
                    q.tick()
                    self.assertEqual(q.output()[0], 1)
                    continue
                q.set(stop, int(stop == 0x96))
                q.tick(22)
                self.assertEqual(q.output(), (0, 20))
                q.fire(RELEASE[0])
                self.assertEqual(q.output(), (1, 20))

    def test_inter_before_next_task(self):
        for enabled, route in product((False, True), (RELEASE[0], RELEASE[4], RELEASE[6])):
            with self.subTest(enabled=enabled, site=hex(route[-1])):
                q = Head(enabled)
                q.select()
                q.fire(route)
                self.assertEqual(q.output(), (1, 20))
                q.set(0x9B0, 1)
                q.fire(route)
                self.assertEqual((q.get(0x1AA, 2), q.led[0][0]), (50, 0))
                q.tick()
                self.assertEqual((q.get(0x1AA, 2), q.output()[0]), (49, 0))


if __name__ == "__main__":
    unittest.main()
