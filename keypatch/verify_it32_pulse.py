"""Follow the iT32 FL switch to the native modeling and exposure timers.

Use the real touch handler, both X5 processors, radio parser, protection
task and GPIO registers. DMA and external clocks are peripheral inputs.
"""
from functools import lru_cache
import itertools
import unittest

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC,
                               UC_ARM_REG_PRIMASK as MASK, UC_ARM_REG_SP as SP)

import feature_catalog as c
from devices import load
from families import it32_lights as light
from verify_it32_lights import Touch, STATE, image
from verify_it32_sync import Camera
from verify_lamp_blanking import DOCK, TIMER, Dock, hss_timer, sequences
from verify_low_hss import STOP
from verify_panel_ui import _image
from verify_x5_chain import Body, F, R, Rail, get, put

PULSE, TICKS = STATE + 52, STATE + 53
GATE = 0x40020018
# S refreshes the ADC ring after the gate. Skip the two DMA calls, not
# the calculation, receiver dispatcher, shutter or the timer outputs.
S_DMA = {"it32": 0x18A86, "it32r": 0x18A26, "it32_wz": 0x18A72}
LOCAL = {"it32": (0x20EF4, 0x1F20C), "it32r": (0x20F84, 0x1F23C),
         "it32_wz": (0x20F7C, 0x1F240)}


@lru_cache(maxsize=6)
def built(d, enabled):
    return _image(d, led_flash_mode=enabled)


def lamp(d, u, level=4):
    r = d == "it32r"
    put(u, R + 0xAE8 + 2*r, 1)
    put(u, R + 0xAE9 + 2*r, level)
    if not r:
        put(u, R + DOCK[d][2], TIMER, 4)
    return 0x40000034 if r else TIMER + 28


def levels(d):
    return ((182, 264, 388, 513, 637, 762, 886, 1011, 1135, 1260)
            if d == "it32r" else tuple(range(55, 101, 5)))


def selected(d, program=False):
    touch = Touch(d, program, 1)
    touch.tap(288, 16)
    touch.tap(24, 16)
    put(touch.u, R + 0x828, 4)
    return Dock(d, booted=touch.q)


class LampRelease(unittest.TestCase):
    def test_menu_and_build(self):
        self.assertEqual(set(light.RELEASE), c.X5)
        for d, program in itertools.product(sorted(c.X5), (False, True)):
            with self.subTest(device=d, program=program):
                m = load(d)
                off = _image(d, led_mgr=program, led_flash_mode=False)
                on = image(d, program)
                self.assertEqual(len(on), len(off))
                self.assertEqual(on[0xA0000:m.SPEC.payload_size], off[0xA0000:m.SPEC.payload_size])
                self.assertFalse(all(ok for ok, _ in m.verify(
                    off, 0x5261, {"led_mgr": program, "led_flash_mode": True})))
                q = Touch(d, program, 0)
                u = q.u
                self.assertIn(b"FL off", q.screen())
                inter = R + DOCK[d][1] + 28
                for role in (0, 3, 4):
                    put(u, R + 0x828, role)
                    q.sample(285, 16, 1)
                    q.sample(40, 16, 0)
                    self.assertEqual(get(u, PULSE, 2), 0)
                    put(u, inter, 1)
                    q.tap(285, 16)
                    self.assertEqual(get(u, PULSE, 2), 0)
                    self.assertIn(b"INTER", q.screen())
                    put(u, inter, 0)
                    q.tap(285, 16)
                    self.assertIn(b"FL on", q.screen())
                    self.assertEqual(get(u, PULSE, 2), 1)
                    q.tap(285, 16)
                    self.assertIn(b"FL off", q.screen())
                    self.assertEqual(get(u, PULSE, 2), 0)
                self.assertFalse(q.wire)

    def test_radio_levels(self):
        for d in sorted(c.X5):
            b = selected(d)
            u = b.u
            for key, value in ((0xB1, 1), (0xBC, 45), (0xD3, 1)):
                b.send(0xA9, 10, key, value)
            # Finishing a pre-existing INTER or startup wait must not
            # block all later releases. Neither wait lights the lamp.
            for address, size in ((b.hold, 1), (R + 0x10E, 2)):
                put(u, address, 3, size)
                for left in (2, 1, 0):
                    b.steps()
                    self.assertEqual((get(u, address, size), b.enabled()), (left, 0))
            for i, duty in enumerate(levels(d)):
                with self.subTest(device=d, step=i):
                    put(u, b.ready, 1)
                    b.send(0xA9, 10, 0xD1, 10*i+5)
                    b.send(0xA9, 11, 0xD1, 45)
                    b.steps(3)
                    self.assertFalse(b.enabled())
                    self.assertEqual(b.send(0xD5, 9), [9744])
                    self.assertEqual((get(u, TICKS), b.enabled()), (16, duty))
                    end = F + b.s.rx_done
                    u.emu_start((F + b.s.rx_output + 2) | 1, end, count=300_000)
                    self.assertEqual(u.reg_read(PC), end)
                    b.steps(15)
                    self.assertEqual((get(u, TICKS), b.enabled()), (1, duty))
                    b.steps()
                    self.assertEqual((get(u, TICKS), b.enabled()), (0, 0))
                    self.assertEqual(u.reg_read(MASK), 0)
                    if d != "it32r":
                        self.assertFalse(get(u, TIMER, 4) & (1 << 16))

    def test_protection(self):
        for d, condition, active in itertools.product(
            sorted(c.X5), ("switch", "stop", "warmup", "inter", "hold", "level"), (False, True)
        ):
            with self.subTest(device=d, reason=condition, active=active):
                b = selected(d, True)
                u = b.u
                lamp(d, u)
                r = d == "it32r"
                for key, value in ((0xB1, 1), (0xBC, 45), (0xD3, 1)):
                    b.send(0xA9, 10, key, value)
                if active:
                    put(u, b.ready, 1)
                    self.assertEqual(b.send(0xD5, 9), [9744])
                    end = F + b.s.rx_done
                    u.emu_start((F + b.s.rx_output + 2) | 1, end, count=300000)
                    self.assertEqual((u.reg_read(PC), get(u, TICKS)), (end, 16))
                    self.assertTrue(b.enabled())
                addr = {"switch": R + 0xAE8 + 2*r, "stop": R + 0xB67 + 2*r, "level": R + 0xAE9 + 2*r,
                        "warmup": R + 0x10E, "hold": b.hold, "inter": b.blank}[condition]
                put(u, addr, 10 if condition == "level" else int(condition != "switch"))
                put(u, b.ready, 1)
                self.assertEqual(b.send(0xD5, 9), [9744])
                self.assertEqual((b.enabled(), get(u, TICKS)), (0, 0))

    def test_unavailable_timer(self):
        for d in ("it32", "it32_wz"):
            for unbound in (False, True):
                with self.subTest(device=d, unbound=unbound):
                    b = selected(d)
                    u = b.u
                    lamp(d, u)
                    for key, value in ((0xB1, 1), (0xBC, 45), (0xD3, 1)):
                        b.send(0xA9, 10, key, value)
                    handle = R + DOCK[d][2]
                    if unbound:
                        put(u, handle, 0, 4)
                    else:
                        put(u, handle + 5, 1)
                    self.assertEqual(b.send(0xD5, 9), [9744])
                    self.assertEqual((b.enabled(), get(u, TICKS)), (0, 0))

    def test_local(self):
        for d, high, power in itertools.product(sorted(c.X5), (False, True), (0, 45)):
            with self.subTest(device=d, high=high, duration=power):
                b = selected(d)
                u = b.u
                lamp(d, u)
                hss_timer(d, u)
                put(u, R + 0xBC, 1)
                put(u, b.mode, 1 | (16 * high))
                put(u, R + 0xB7C + 2*(d == "it32r"), 1)
                for offset in (0, 2, 4):
                    put(u, b.duration + offset, power, 2)
                u.reg_write(SP, STOP - 256)
                u.reg_write(LR, STOP | 1)
                u.emu_start((F + LOCAL[d][high]) | 1, STOP, count=450_000)
                self.assertEqual((u.reg_read(PC), u.reg_read(SP)), (STOP, STOP - 256))
                self.assertEqual((get(u, TICKS), b.enabled()), (16, levels(d)[4]) if power else (0, 0))
                put(u, R + 0xB67 + 2*(d == "it32r"), 1)
                b.steps()
                self.assertEqual((get(u, TICKS), b.enabled()), (0, 0))

    def test_mechanical(self):
        for d, i, role in itertools.product(sorted(c.X5), range(7), (0, 3)):
            with self.subTest(device=d, slot=i, role=role):
                body = Body(d, built(d, True), i, role)
                shoe = Rail(i, built(d, True), load(d).SPEC.x5_subs[i])
                u = body.u
                reg = lamp(d, u)
                put(u, PULSE, 1)
                body.toggle()
                self.assertEqual(shoe.receive(body.frame()), 0)
                self.assertEqual(body.pulse(), ([], []))
                body.parse(shoe.bus[1:])
                body.prepare()
                self.assertFalse(get(u, reg, 4))
                self.assertEqual(shoe.tick(False), [])
                self.assertEqual(shoe.edge(), ([], [0, 1]))
                self.assertEqual(body.pulse(), ([9] if role else [], [106 * 168]))
                self.assertEqual((get(u, TICKS), get(u, reg, 4)), (16, levels(d)[4]))

    def test_radio_shutters(self):
        trains = list(sequences())
        for d in sorted(c.X5):
            b = selected(d)
            u = b.u
            timer = hss_timer(d, u)
            lamp(d, u)
            b.send(0xA9, 10, 0xD3, 1)
            b.send(0xA9, 10, 0xD1, 45)
            saved = [(p, bytes(u.mem_read(p, n))) for p, n in (
                (R, 0x2000), (TIMER, 256), (timer, 256), (0x40000000, 256),
                (0x1000FF00, 256), (STATE, 64),
            )]
            context = u.context_save()
            for i, high, frames in trains:
                with self.subTest(device=d, slot=i, high=high):
                    u.context_restore(context)
                    for p, data in saved:
                        u.mem_write(p, data)
                    b.receive(frames[:-1])
                    self.assertEqual((get(u, TICKS), b.enabled()), (0, 0))
                    result = b.send(*frames[-1])
                    self.assertEqual(result, [] if high else [106 * 168])
                    self.assertEqual((get(u, TICKS), b.enabled()), (16, levels(d)[4]))

    def test_digital(self):
        for d, i, high, mode in itertools.product(sorted(c.X5), range(7), (0, 1), range(3)):
            with self.subTest(device=d, slot=i, high=high, mode=mode):
                reference = self.digital(d, i, high, mode, False)
                self.assertEqual(self.digital(d, i, high, mode, True), reference)

    def digital(self, d, i, high, mode, enabled):
        # Run the very same camera transaction without a pulse program,
        # then with the menu active. Compare complete GPIO and RF output.
        m = Camera(d, built(d, enabled), i)
        u, r = m.u, m.r
        m.configure(0 if not mode else 1, 1, 1, high)
        if m.first:
            put(u, m.mode + 1, mode)
            put(u, R + 0xB3C + 2*r, int(mode != 2))
        put(u, R + 0xB30 + 2*r, int(mode != 2))
        reg = lamp(d, u)
        put(u, PULSE, int(enabled))
        hss_timer(d, u)
        for offset in (0, 0x1DC):
            adc = F + S_DMA[d] + offset
            u.hook_add(UC_HOOK_CODE, lambda cpu, pc, *_: cpu.reg_write(PC, pc + 5),
                       begin=adc, end=adc)
        gate = 128 if r else 1
        events = []

        def observe(cpu, access, address, size, value, user):
            if value in (gate, gate << 16):
                events.append(value)

        u.hook_add(UC_HOOK_MEM_WRITE, observe, begin=GATE, end=GATE)
        output = m.shutter(high, "late")
        self.assertIn(output["frames"][-1], ("d5", "d519"))
        self.assertEqual(events.count(gate), (4 if high else 1) if mode != 2 else 0)
        active = enabled and mode != 2
        self.assertEqual((get(u, TICKS), get(u, reg, 4)), (16, levels(d)[4]) if active else (0, 0))
        return output["frames"], events


if __name__ == "__main__":
    unittest.main()
