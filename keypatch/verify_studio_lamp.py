"""Native modeling switches, lamp outputs and shutter trains on studio heads.

Feed the idle scheduler calls, radio FIFO, calibration bank, ADC-ready
status and timer handles. Compare the complete release train with a build
without the option. The digital service count does not measure light.
"""
from functools import lru_cache
import unittest

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC,
                               UC_ARM_REG_PRIMASK as MASK, UC_ARM_REG_SP as SP)

from devices import load
from families.studio_lamp import HEADS
from verify_legacy_lamp import BLANKING, BOARDS, Head, MANUAL, PWM
from verify_lamp_blanking import CLOCK, TIMER
from verify_low_hss import FLASH as F, RAM as R, STOP, read, run
from verify_panel_ui import _image

# Two receiver routes, three contact/local routes, exposure width and
# the two fields selecting the high-speed timing branch of the first contact.
ROUTES = {
    "ad100": (0xC4E8, 0xC674, 0x91C4, 0x9CB4, 0x9D28, 0x1C4, 0x182, 0x175),
    "ad200": (0xC354, 0xC4D4, 0x9560, 0x9E14, 0x9E88, 0x1B2, 0x16B, 0x15D),
    "ad200a": (0xC208, 0xC388, 0x93CC, 0x9C90, 0x9D04, 0x096, 0x04F, 0x041),
    "ad200_v1": (0xB9C0, 0xBB40, 0x89B4, 0x923C, 0x92B0, 0x08E, 0x04E, 0x03F),
    "ad300": (0xBD38, 0xBEAC, 0x92D4, 0x9C08, 0x9C7C, 0x1F6, 0x1AE, 0x1A1),
    "ad1200": (0xD9C4, 0xDB3C, 0xA7A8, 0xB0CC, 0xB148, 0x1D0, 0x179, 0x16C),
    "ad400": (0xDA14, 0xDB7C, 0xA4F0, 0xAE00, 0xAE7C, 0x16A, 0x141, 0x132),
    "ad600pro": (0xD88C, 0xD9EC, 0xA280, 0xAB8C, 0xAC08, 0x17A, 0x14E, 0x13E),
    "ad600bm_g3": (0xD2E8, 0xD440, 0xA050, 0xA920, 0xA99C, 0x180, 0x139, 0x129),
}
# HSS timer, ADC with DMA (zero if the release has no ADC loop).
HSS = {
    "ad100": (0x30C, 0x3AC),
    "ad200": (0x390, 0),
    "ad200a": (0x1C4, 0),
    "ad200_v1": (0x1AC, 0),
    "ad300": (0x2FC, 0x374),
    "ad1200": (0x37C, 0x254),
    "ad400": (0x39C, 0x288),
    "ad600pro": (0x2B4, 0x12A0),
    "ad600bm_g3": (0x298, 0x784),
}
# First calibration page and compensation offsets for the table-based heads.
BANKS = {
    "ad300": (0x168, 0x170, 0xD468, 0xDA34),
    "ad400": (0x1D4, 0x1DC, 0x141B4, 0x14B7C),
    "ad600pro": (0x1E0, 0x1E8, 0x12EF8, 0x138C0),
}


@lru_cache(maxsize=10)
def disabled(d):
    return load(d)._PANEL.split(_image(d, led_flash_mode=False))


class Bench(Head):
    def __init__(self, did, enabled=True):
        super().__init__(did, blank=False)
        h = self.h = HEADS[did]
        self.state = R + h.state
        self.visible = False
        self.hits = []
        if not enabled:
            self.u.mem_write(F + 0x3000, disabled(did))

        def output(u, access, addr, size, value, data):
            if value == h.pin and addr in (h.port + 0x18, h.port + 0x28):
                self.visible = addr == h.port + 0x18

        def call(u, pc, *_):
            self.hits.append(pc - F)

        if not h.timer:
            self.u.hook_add(UC_HOOK_MEM_WRITE, output, begin=h.port, end=h.port + 0x28)
        for site in h.shots:
            self.u.hook_add(UC_HOOK_CODE, call, begin=F + site, end=F + site)

    def lit(self):
        return bool(read(self.u, TIMER, 4) & 0x10001) if self.h.timer else self.visible

    def site(self, offset):
        run(self.u, F + offset, F + offset + 4)

    def steps(self, n=1):
        self.edges.clear()
        for _ in range(n):
            self.site(self.h.task[0])

    def key(self):
        self.site(self.h.key[0])

    def turn_off(self):
        for _ in range(4):
            self.key()
            self.steps()
            if not self.active():
                return
        raise AssertionError((self.did, "switch never reached OFF"))

    def select(self, wait=0):
        self.turn_off()
        self.steps(wait)
        self.key()
        self.steps()
        if not self.active():
            raise AssertionError((self.did, "switch stayed off"))

    def level(self, value):
        self.send(0xA9, 10, 0xD1, value)
        self.steps(400 if self.did in PWM else 1)

    def route(self, route, high=False, width=55):
        u, d = self.u, self.did
        p = ROUTES[d]
        self.put(p[5], width, 2)
        self.put(BOARDS[d][4], 0x1A if high else 0x0A)
        self.put(p[6], int(high))
        self.put(p[7], 16 * int(high))
        if d in BANKS:
            addr, comp, table, fec = BANKS[d]
            self.put(addr, F + table, 4)
            self.put(comp, F + fec, 4)
        timer, adc = HSS[d]
        self.put(timer, 0x40014400, 4)
        if adc:
            self.put(adc, 0x40012400, 4)
            self.put(adc + 0x3C, R + 0x3600, 4)
            self.put(0x3600, 0x40020008, 4)

            def ready(cpu, access, addr, size, value, data):
                cpu.mem_write(addr, int(addr == 0x40012400).to_bytes(4, "little"))

            for reg in (0x40012400, 0x40012408):
                u.hook_add(UC_HOOK_MEM_READ, ready, begin=reg, end=reg)
        self.edges.clear()
        self.delays.clear()
        self.hits.clear()
        reloads = []

        def record(cpu, access, addr, size, value, data):
            reloads.append((addr, value))

        for start, end in ((0x40014400, 0x4001447F), (CLOCK + 4, CLOCK + 4)):
            u.hook_add(UC_HOOK_MEM_WRITE, record, begin=start, end=end)
        u.reg_write(LR, STOP | 1)
        u.reg_write(SP, STOP - 256)
        u.emu_start((F + p[route]) | 1, STOP, count=200000)
        if (u.reg_read(PC), u.reg_read(SP), u.reg_read(MASK)) != (STOP, STOP - 256, 0):
            raise AssertionError((self.did, route, high, hex(u.reg_read(PC))))
        return self.gates(), self.delays, reloads

    def gates(self):
        port, pin = (self.base + 0x400, 16) if self.did in BLANKING else (self.base, 128)
        return [addr - port for addr, val in self.edges
                if val == pin and addr in (port + 0x18, port + 0x28)]


class StudioLamp(unittest.TestCase):
    def test_reversible_builds(self):
        for d, h in HEADS.items():
            with self.subTest(device=d):
                m = load(d)
                panel = m._PANEL
                ordinary = _image(d, led_flash_mode=False)
                enhanced = _image(d)
                base, mask = panel.restore(enhanced)
                self.assertEqual(base, panel.restore(ordinary)[0])
                self.assertEqual(len(enhanced), m.DEVICE["out_size"])
                self.assertEqual(panel.install(base, mask, key=0x5261), enhanced)
                self.assertNotEqual(ordinary, enhanced)
                self.assertIn("造型灯键", m.DEVICE["usage"]["tip"])
                for enabled in (False, True):
                    checks = m.verify(ordinary, 0x5261, options={"led_flash_mode": enabled})
                    self.assertEqual(all(ok for ok, _ in checks), not enabled)
                for site in (h.start, h.key[0], h.task[0], *h.shots, *h.line, *h.enable[1:], *h.disable[1:]):
                    restored = bytearray(panel.split(base))
                    offset = site - 0x3000
                    # Startup and foreground always service the radio,
                    # including when the local modeling pulse is omitted.
                    if site in (h.start, h.task[0]):
                        self.assertNotEqual(disabled(d)[offset:offset + 4], restored[offset:offset + 4])
                    else:
                        self.assertEqual(disabled(d)[offset:offset + 4], restored[offset:offset + 4])
                    restored[offset] ^= 1
                    with self.assertRaises(ValueError):
                        panel.install(panel.join(base, restored), mask, key=0x5261)

    def test_physical_keys_and_boot(self):
        self.assertEqual(HEADS.keys(), ROUTES.keys())
        self.assertEqual(HEADS.keys(), HSS.keys())
        for d, h in HEADS.items():
            with self.subTest(device=d):
                q = Bench(d)
                u = q.u
                u.mem_write(q.state - 1, b"\xA5" + b"\xD6" * 5 + b"\x5A")
                start = read(u, F + h.start, 4)
                u.reg_write(SP, R + h.sp)
                u.emu_start(start, F + 0x30C0, count=64)
                self.assertEqual(u.reg_read(PC), F + 0x30C0)
                self.assertEqual(u.mem_read(q.state - 1, 7), b"\xA5" + bytes(5) + b"\x5A")
                self.assertEqual(read(u, F + 0x3000, 4), R + h.sp)
                q.select(80)
                q.level(45)
                self.assertTrue(q.lit())
                self.assertEqual(read(u, q.state), 0)
                q.select(75)
                q.level(45)
                self.assertEqual(read(u, q.state), 0xD6)
                self.assertFalse(q.lit())
                q.main(45)
                self.assertTrue(q.lit())
                q.turn_off()
                self.assertEqual(read(u, q.state, 3), 0)
                self.assertFalse(q.lit())
                q.key()
                q.level(45)
                self.assertTrue(q.lit())
                self.assertEqual(read(u, q.state), 0)

    def test_brightness_and_gate(self):
        for d, h in HEADS.items():
            for i, dim in enumerate((18, 45, 85)):
                with self.subTest(device=d, dim=dim):
                    q = Bench(d)
                    q.select()
                    q.level(dim)
                    self.assertFalse(q.lit())
                    for command in (0xD6, 0xD3):
                        q.send(0xA9, 11, command, 0)
                    q.send(0xD5, 9)
                    self.assertFalse(q.gates())
                    self.assertFalse(q.lit())
                    q.main(45 if i != 1 else 60)
                    self.assertEqual(q.gates(), [0x18, 0x28])
                    width = MANUAL[d][2 if i == 1 else 1]
                    if d == "ad600bm_g3":
                        self.assertEqual(read(q.u, CLOCK + 4, 4), width)
                    else:
                        self.assertEqual(q.delays[:2], [width, 3000])
                    self.assertTrue(q.lit())
                    if d in PWM:
                        off, table = PWM[d]
                        self.assertEqual(read(q.u, TIMER + off, 4), table[i])
                        if d == "ad300":
                            self.assertEqual(read(q.u, TIMER + 8, 4), (980, 1155, 1475)[i])
                    else:
                        self.assertEqual(q.active(), i + 1)
                        if i < 2:
                            compare = (57, 127) if d == "ad200" else (49, 119)
                            self.assertEqual(read(q.u, q.timer + 44, 4), compare[i])
                    q.steps(15)
                    self.assertTrue(q.lit())
                    self.assertEqual(read(q.u, q.state + 2), 1)
                    q.steps()
                    self.assertFalse(q.lit())
                    q.release()
                    self.assertTrue(q.lit())
                    self.assertEqual(q.gates(), [0x18, 0x28])
                    q.send(0xA9, 10, 0xD3, 0)
                    q.steps()
                    self.assertFalse(q.lit())
                    q.release()
                    self.assertFalse(q.lit())

    def test_release_trains(self):
        for d, h in HEADS.items():
            routes = [(0, False), (1, False), (0, True), (2, True), (2, False), (3, False), (4, False)]
            if d == "ad1200":
                routes.insert(3, (0, True))
                routes.insert(5, (2, True))
            self.assertEqual(len(routes), len(h.shots))
            for i, (route, high) in enumerate(routes):
                with self.subTest(device=d, site=hex(h.shots[i])):
                    cases = []
                    for enabled in (False, True):
                        q = Bench(d, enabled)
                        if d == "ad1200" and i in (3, 5):
                            q.put(h.connected, 3)
                        q.select()
                        q.level(45)
                        self.assertEqual(q.lit(), not enabled)
                        train = q.route(route, high)
                        self.assertEqual(q.hits, [h.shots[i]])
                        self.assertEqual((train[0][0], train[0][-1]), (0x18, 0x28))
                        self.assertTrue(q.lit())
                        self.assertEqual(read(q.u, q.state + 2), 16 if enabled else 0)
                        cases.append(train)
                    self.assertEqual(*cases)

    def test_dimmer_ramp(self):
        for d in HEADS.keys() & PWM.keys():
            with self.subTest(device=d):
                curves = []
                for enabled in (False, True):
                    q = Bench(d, enabled)
                    q.select()
                    samples = []
                    for dim in (18, 85, 45):
                        q.send(0xA9, 10, 0xD1, dim)
                        for _ in range(400):
                            q.steps()
                            self.assertEqual(q.lit(), not enabled)
                            samples.append(read(q.u, TIMER + PWM[d][0], 4))
                    self.assertGreater(len(set(samples)), 2)
                    curves.append(samples)
                self.assertEqual(*curves)

    def test_inhibits(self):
        for d, h in HEADS.items():
            for offset in (*h.stops, h.on, h.connected, h.head, h.head + 3 if h.head else 0):
                if not offset:
                    continue
                with self.subTest(device=d, offset=hex(offset)):
                    for active, immediate in ((False, True), (True, False), (True, True)):
                        q = Bench(d)
                        q.select()
                        q.level(45)
                        if active:
                            q.release()
                            self.assertTrue(q.lit())
                        q.put(offset, 0 if offset in (h.on, h.connected, h.head) else 1)
                        if immediate:
                            # Receiving a new packet clears the native RF
                            # timeout. A contact release leaves it asserted.
                            q.route(4)
                            self.assertEqual(q.gates(), [0x18, 0x28])
                            self.assertFalse(q.lit())
                            self.assertEqual(read(q.u, q.state + 2), 0)
                        q.steps()
                        self.assertFalse(q.lit())
                        self.assertEqual(read(q.u, q.state + 2), 0)

    def test_modular_heads_and_blanking(self):
        for d, h in HEADS.items():
            if h.head:
                for kind in range(6):
                    with self.subTest(device=d, head=kind):
                        q = Bench(d)
                        q.put(h.head, kind)
                        q.select()
                        q.main(45)
                        self.assertEqual(q.lit(), kind in (1, 2, 4, 5))
            if h.inter:
                with self.subTest(device=d):
                    q = Bench(d)
                    q.put(h.inter, 1)
                    q.select()
                    q.level(45)
                    self.assertEqual(read(q.u, q.state), 0)
                    self.assertTrue(q.lit())
                    q.put(h.inter, 0)
                    q.select()
                    q.level(45)
                    q.release()
                    self.assertTrue(q.lit())
                    q.put(h.inter, 1)
                    q.steps()
                    self.assertEqual(read(q.u, q.state, 3), 0)
                    q.release()
                    self.assertFalse(q.lit())

    def test_inter_before_next_task(self):
        for d in HEADS.keys() & BLANKING.keys():
            inter, counter, step = BLANKING[d]
            for enabled in (False, True):
                with self.subTest(device=d, option=enabled):
                    q = Bench(d, enabled)
                    q.select()
                    q.level(45)
                    q.release()
                    self.assertTrue(q.lit())
                    q.put(inter, 1)
                    q.release()
                    self.assertEqual((read(q.u, R + counter, 2), q.lit()), (100, False))
                    q.steps()
                    self.assertEqual((read(q.u, R + counter, 2), q.lit()), (100 - step, False))

    def test_radio_cannot_arm(self):
        for d in HEADS:
            with self.subTest(device=d):
                q = Bench(d)
                for cmd in ((0xA9, 10, 0xD3, 1), (0xA9, 10, 0xD1, 45), (0xA9, 10, 0xD6, 2),
                            (0xD5, 0x88), (0xD5, 0x89), (0xA9, 10, 0xD3, 0), (0xA9, 10, 0xD3, 1)):
                    q.send(*cmd)
                    q.steps()
                    self.assertEqual(read(q.u, q.state, 3), 0)
                q.select()
                q.level(45)
                for cmd in ((0xA9, 10, 0xD6, 2), (0xD5, 0x88), (0xD5, 0x89)):
                    q.send(*cmd)
                    q.steps()
                    self.assertFalse(q.lit())
                q.release()
                self.assertTrue(q.lit())


if __name__ == "__main__":
    unittest.main()
