"""Observe final GPIO and timer writes on all iT30 boards and iT32 WZ.

Run the actual release routine after A9 preparation. Supply ADC samples,
a timer handle and SysTick completion. Skip only DMA start/stop. Digital
gate events and timer counts are not measured light output.
"""

from __future__ import annotations

import struct
import unittest

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

from devices import load
from families import speedlite_direct
from verify_direct_ev import _arm, _prop
from verify_hss import _original
from verify_manual_drive import Drive, END, LOCAL, _literal
from verify_panel_ui import _image

GPIO, TICK, TIMER = 0x40020018, 0xE000E014, 0x40000C00
COMPARE_A, COMPARE_B = TIMER + 0x34, TIMER + 0x38


class Output(Drive):
    def __init__(self, device, image):
        super().__init__(device, image)
        base = load(device).DEVICE["base"]
        cpu = self.rx
        cpu.mem_map(0xE000E000, 4096)
        cpu.mem_map(0x40000000, 0x30000)
        self.wz = device == "it32_wz"
        self.events = []

        def match(signature):
            data = bytes.fromhex(signature)
            if image.count(data) != 1:
                raise AssertionError((device, "ambiguous routine", signature))
            return base + image.index(data)

        def literal(address):
            return _literal(image, base, address)

        def dma(u, addr, _size, _data):
            u.reg_write(UC_ARM_REG_PC, addr + 5)

        def done(u, _access, addr, _size, _value, _data):
            u.mem_write(addr, struct.pack("<I", 0x10005))

        def write(_u, _access, addr, _size, value, _data):
            if addr in (GPIO, TICK, TIMER, COMPARE_A, COMPARE_B):
                self.events.append((addr, value))

        self.entry = 0x08031920 if self.wz else match("10b5134800240470")
        self.ready = literal(self.entry + (12 if self.wz else 8))
        handle = literal(match("0a49002008600a480068") + 6)
        cpu.mem_write(handle, struct.pack("<I", TIMER))
        adc = 0x080188DC if self.wz else match("10b584b01648")
        for site in (adc + 6, adc + 88):
            cpu.hook_add(UC_HOOK_CODE, dma, begin=site, end=site)
        for offset in (8, 32, 56, 80) if self.wz else (8, 24, 40, 56):
            cpu.mem_write(literal(adc + 10) + offset, struct.pack("<I", 2048))
        sample = 0x080243BE if self.wz else match("2f48dfed2f0a2f4e")
        cpu.mem_write(literal(sample), struct.pack("<H", 512))
        cpu.hook_add(UC_HOOK_MEM_WRITE, write)
        cpu.hook_add(UC_HOOK_MEM_READ, done, begin=TICK - 4, end=TICK - 4)

    def prepare(self, code, high, profile):
        self.configure(0, 495)
        self.path.send(80, 0xC0, profile)
        self.path.send(10, 0xB1, 1)
        self.path.send(80, 0xB3, int(high))
        self.path.manual(code)
        # Some profile-specific B4 paths exceed the slot-only budget.
        _prop(self.rx, self.path.entry, 80, 0xB4, 2, budget=50000)
        return self.path.read(self.path.power)

    def fire(self, ready=True):
        cpu = self.rx
        self.events.clear()
        cpu.mem_write(self.ready, bytes([int(ready)]))
        cpu.reg_write(UC_ARM_REG_SP, END - 256)
        cpu.reg_write(UC_ARM_REG_LR, END | 1)
        cpu.emu_start(self.entry | 1, END, count=600000)
        if cpu.reg_read(UC_ARM_REG_PC) != END or cpu.reg_read(UC_ARM_REG_SP) != END - 256:
            raise AssertionError((self.device, "incomplete release", hex(self.entry)))
        return list(self.events)

    def check_gate(self, test, events, high, target):
        test.assertGreater(target, 0)
        gate = 1 if self.wz else 2
        on, off = (GPIO, gate), (GPIO, gate << 16)
        # WZ can wait 42 us before raising the gate.
        if self.wz and events[:1] == [(TICK, 42 * 168)]:
            events = events[1:]
        if high:
            compare = COMPARE_A if self.wz else COMPARE_B
            expected = [on, off] * 4 + [(compare, target), (TIMER, 1)]
            expected += [(TICK, 119 * 168), (compare, target)] * 80
            expected += [(compare, 0), (TIMER, 0), off, off]
        else:
            expected = [on, (TICK, 168 * target), off]
        test.assertEqual(events, expected)
        test.assertEqual(self.fire(), [], "duplicate release")


class LinearOutput(Output):
    """Read the unmodified TTL tables independently of the running image."""

    def __init__(self, device):
        super().__init__(device, _image(device))
        source = _original(device)
        base = load(device).DEVICE["base"]
        _, self.energy, self.profile, _ = _arm(device, source)
        self.indices = []
        self.tables_ttl = []

        def observe(cpu, _pc, _size, high):
            self.indices.append((high, cpu.reg_read(UC_ARM_REG_R0)))

        for high, (_, scale) in enumerate(speedlite_direct.SITES[device]):
            # At scale + 20 the native routine has the selected index in r0.
            # The normal table includes 101 words per head. Use bank 0 and
            # the nominal ADC reading so no voltage correction is needed.
            site = 0x08000000 + scale + 20
            offset = 2 if high else (12 if self.wz else 8)
            ptr = _literal(source, base, site + offset)
            self.tables_ttl.append(struct.unpack_from("<101H", source, ptr - base))
            self.rx.hook_add(UC_HOOK_CODE, observe, high, begin=site, end=site)

    def check_shot(self, test, high, packets):
        self.indices.clear()
        self.events.clear()
        self.configure(0, 495)
        self.path.send(80, 0xC0, 3)
        self.path.send(10, 0xB1, 0)
        value, = [p[3] for p in packets if p[:3] == b"\xa9\x0a\xe5"]
        for p in packets:
            test.assertEqual(p[0], 0xA9)
            _prop(self.rx, self.path.entry, *p[1:], budget=50000)
        test.assertEqual((self.path.read(self.energy), self.path.read(self.profile)), (value, 1))
        test.assertEqual(self.events, [], "gate before release")
        events = self.fire()
        index = min(100, max(0, (5 * (value - 112) + 1) // 4))
        test.assertEqual(self.indices, [(high, index)])
        target = self.tables_ttl[high][index]
        if high:
            test.assertEqual(int.from_bytes(self.rx.mem_read(self.period, 2), "little"), target >> 10)
            target &= 1023
        self.check_gate(test, events, high, target)


class ManualGate(unittest.TestCase):
    def test_linear_table(self):
        for device in LOCAL:
            x = LinearOutput(device)
            for value in range(256):
                for high in (0, 1):
                    with self.subTest(device=device, value=value, high=high):
                        packets = (bytes([0xA9, 80, 0xB3, high]),
                                   bytes([0xA9, 10, 0xE5, value]), b"\xa9P\xb4\x02")
                        x.check_shot(self, high, packets)

    def test_normal_hss_normal(self):
        for device in LOCAL:
            for extended in (False, True):
                x = Output(device, _image(device, unlock_1024=extended))
                limit = 100 if extended else 70
                for profile in range(1, 8):
                    for phase, high in enumerate((False, True, False)):
                        with self.subTest(device=device, extended=extended, profile=profile, phase=phase):
                            for code in (69, 70, 71, 79, 80, 81, 90, 99, 100, 101, 130, 131, 253, 255, 70):
                                stored = x.prepare(code, high, profile)
                                self.assertEqual(stored, min(code, limit) if code <= 130 else 255)
                                events = x.fire()
                                if stored == 255:
                                    self.assertEqual(events, [], code)
                                    continue
                                x.check_gate(self, events, high, x.on_camera(stored, high)[0])
                            x.prepare(100, high, profile)
                            self.assertEqual(x.fire(False), [], "not ready")


if __name__ == "__main__":
    unittest.main(verbosity=2)
