"""Exercise native SET, dial, display and USART1 on the 16 pinned images."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

from unicorn import UC_HOOK_MEM_WRITE

import feature_catalog as catalog
from devices import load
from verify_hss import _original
from families import button_lights, x2t_panel, xpro2_panel
from verify_button_lights import Dial
from verify_module_control import PORTS, USART
from verify_panel_ui import R, R0, R1, R2

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ble_bridge"))
from protocols import x3pro_uart as uart

ENABLE, SLOT, BIND, DIM, POWER, MODE, TEMP, HUE, SAT = range(9)


class Lights(Dial):
    def __init__(self, did, program=False):
        super().__init__(did, program)
        self.base = 12 if program else 4
        self.status = USART if self.direct else USART + 0x1C
        self.data = USART + (4 if self.direct else 0x28)
        self.set(self.status, 0xC0)
        self.set(self.link, 2)
        self.ack.clear()
        self.seq = 0
        self.model = button_lights.CONTINUOUS[did][0]

    def turn(self, row, count=1):
        self.edit(self.base + row, count)

    def bind(self):
        self.turn(ENABLE)
        self.turn(BIND)

    def event(self, changed, *, power=1, dim=1, cct=56, mode=1, hue=0, sat=100, slot=1):
        self.tick(1)
        self.seq = (self.seq + 1) & 255
        fields = self.model, self.seq, slot, power, dim, cct, mode, hue, sat, changed
        payload = bytes((2, *fields[:7], hue & 255, hue >> 8, sat, changed))
        actual = bytes(self.ack)
        self.ack.clear()
        if actual != uart.encode_frame(uart.X3ProCmd.PANEL_CHANGE, payload):
            raise AssertionError((self.did, actual.hex(), payload.hex()))
        frame = uart.decode_frame(actual)
        # Also exercise the shared typed decoder when built with #147.
        if hasattr(uart, "BEContinuousChange"):
            event = uart.BEContinuousChange(*fields)
            if uart.decode_ext_payload(frame) != event or event.encode() != actual:
                raise AssertionError((self.did, event, actual.hex()))
        return actual


class Continuous(unittest.TestCase):
    def test_models(self):
        self.assertEqual(set(button_lights.CONTINUOUS), catalog.BUTTON_MODULE)
        self.assertEqual({m for m, _ in button_lights.CONTINUOUS.values()},
                         set(range(0x11, 0x17)) | set(range(0x21, 0x2B)))
        for did, (model, link) in button_lights.CONTINUOUS.items():
            self.assertEqual(link, PORTS[did][1])
            self.assertEqual(link >= 0x20000, PORTS[did][0] == 0)
            if hasattr(uart, "CONTINUOUS_MODELS"):
                self.assertEqual(uart.CONTINUOUS_MODELS[model], did)

    def test_standard_images(self):
        for did in sorted(catalog.BUTTON_MODULE):
            mod = load(did)
            for opts in (None, {"led_mgr": True}):
                with self.subTest(device=did, options=opts):
                    image, _ = mod.apply(_original(did), 0x5261, options=opts)
                    self.assertEqual(len(image), mod.DEVICE["out_size"])
                    checks = mod.verify(image, 0x5261, options=opts)
                    self.assertTrue(checks)
                    self.assertEqual([msg for ok, msg in checks if not ok], [])

    def test_dial_to_uart(self):
        for did in sorted(catalog.BUTTON_MODULE):
            for program in (False, True):
                with self.subTest(device=did, led_mgr=program):
                    d = Lights(did, program)
                    raw = d.uc.mem_read(d.lamp, d.cfg + 20 - d.lamp)
                    d.turn(BIND)
                    d.turn(DIM)
                    d.turn(ENABLE)
                    d.turn(DIM)
                    d.tick(2)
                    self.assertFalse(d.ack)
                    d.turn(BIND)
                    d.turn(DIM)
                    first = d.event(3)
                    if did == "xpro2c":
                        self.assertEqual(first.hex(), "f0be0c02110101010138010000640300")
                    d.turn(DIM, 101)
                    d.event(2, dim=100)
                    d.turn(DIM, -101)
                    d.event(3, power=0, dim=0)
                    d.turn(TEMP, -60)
                    d.event(4, power=0, dim=0, cct=18)
                    d.turn(TEMP, 90)
                    d.event(4, power=0, dim=0, cct=100)
                    d.turn(HUE)
                    d.turn(SAT, -1)
                    d.turn(POWER)
                    d.event(3, cct=100)
                    d.turn(POWER, -1)
                    d.turn(MODE)
                    d.turn(TEMP, -5)
                    d.turn(HUE, 361)
                    d.turn(SAT, -101)
                    d.event(57, cct=100, mode=2, power=0, hue=359, sat=0)
                    d.turn(HUE, -361)
                    d.turn(SAT, 101)
                    d.event(48, cct=100, mode=2, power=0)
                    self.assertEqual(d.uc.mem_read(d.lamp, len(raw)), raw)
                    self.assertEqual(d.frames(), [])

    def test_bindings_disconnect_reset_and_no_echo(self):
        for did in sorted(catalog.BUTTON_MODULE):
            with self.subTest(device=did):
                d = Lights(did)
                d.bind()
                d.turn(DIM, 11)
                for level in (22, 33, 44):
                    d.turn(SLOT)
                    d.turn(BIND)
                    d.turn(DIM, level)
                for slot in range(1, 5):
                    d.event(3, dim=11 * slot, slot=slot)
                d.turn(SLOT)
                d.turn(DIM)
                d.set(d.link, 0)
                d.tick(1)
                d.turn(DIM)
                d.set(d.link, 2)
                d.tick(2)
                self.assertFalse(d.ack)
                d.turn(DIM)
                d.event(2, dim=14)
                d.turn(DIM)
                d.turn(BIND, -1)
                d.turn(DIM)
                d.tick(2)
                self.assertFalse(d.ack)
                d.turn(SLOT)
                d.turn(DIM)
                d.event(2, dim=23, slot=2)
                d.turn(DIM)
                d.turn(ENABLE, -1)
                d.tick(1)
                self.assertFalse(d.ack)
                d.turn(ENABLE)
                d.tick(2)
                self.assertFalse(d.ack)
                d.turn(DIM)
                d.event(2, dim=25, slot=2)
                d.group(10, 31, 2)
                d.ack.clear()
                d.tick(2)
                self.assertFalse(d.ack)
                d.bind()
                d.turn(DIM)
                if d.x2:
                    d.call(x2t_panel.ENTRIES["panel_boot"])
                else:
                    d.call(xpro2_panel.ENTRIES["panel_boot"], R + 0x2400)
                d.turn(DIM)
                d.tick(1)
                self.assertFalse(d.ack)

    def test_sequence_wrap(self):
        for did in ("x2tc", "x2ts", "xpro2s"):
            with self.subTest(device=did):
                d = Lights(did)
                d.bind()
                d.turn(DIM)
                d.event(3)
                for n in range(255):
                    d.turn(POWER, 1 if n & 1 else -1)
                    d.event(1, power=n & 1)
                self.assertEqual(d.seq, 0)

    def test_uart_timeout_and_recovery(self):
        for did in sorted(catalog.BUTTON_MODULE):
            with self.subTest(device=did):
                d = Lights(did)
                d.bind()
                d.turn(DIM)

                def stall(*_):
                    if len(d.ack) == 7:
                        d.set(d.status, 0)

                hook = d.uc.hook_add(UC_HOOK_MEM_WRITE, stall, begin=d.data, end=d.data)
                d.tick(2)
                self.assertEqual(len(d.ack), 7)
                d.uc.hook_del(hook)
                d.set(d.status, 0xC0)
                d.tick(1)
                self.assertEqual(len(d.ack), 16)
                with self.assertRaises(ValueError):
                    uart.decode_frame(bytes(d.ack))
                d.ack.clear()
                d.seq = 1
                d.turn(DIM)
                d.event(2, dim=2)

    def test_disconnect_during_tx_cancels_other_slots(self):
        for did in sorted(catalog.BUTTON_MODULE):
            with self.subTest(device=did):
                d = Lights(did)
                d.bind()
                d.turn(DIM)
                d.turn(SLOT)
                d.turn(BIND)
                d.turn(DIM)

                def disconnect(*_):
                    if len(d.ack) == 15:
                        d.set(d.link, 0)

                hook = d.uc.hook_add(UC_HOOK_MEM_WRITE, disconnect, begin=d.data, end=d.data)
                d.tick(1)
                d.uc.hook_del(hook)
                self.assertEqual(len(d.ack), 16)
                with self.assertRaises(ValueError):
                    uart.decode_frame(bytes(d.ack))
                d.ack.clear()
                d.set(d.link, 2)
                d.tick(2)
                self.assertFalse(d.ack)
                d.turn(POWER, -1)
                d.seq = 1
                d.event(1, power=0, slot=2)

    def test_disconnect_while_waiting_for_uart_cancels_other_slots(self):
        for did in sorted(catalog.BUTTON_MODULE):
            with self.subTest(device=did):
                d = Lights(did)
                d.bind()
                d.turn(DIM)
                d.turn(SLOT)
                d.turn(BIND)
                d.turn(DIM)

                def stall_and_disconnect(*_):
                    if len(d.ack) == 7:
                        d.set(d.status, 0)
                        d.set(d.link, 0)

                hook = d.uc.hook_add(UC_HOOK_MEM_WRITE, stall_and_disconnect,
                                     begin=d.data, end=d.data)
                d.tick(1)
                d.uc.hook_del(hook)
                self.assertEqual(len(d.ack), 7)
                # Reconnect before the next service: only finish the invalid
                # partial frame. L2 was queued for the old connection.
                d.set(d.link, 2)
                d.set(d.status, 0xC0)
                d.tick(3)
                self.assertEqual(len(d.ack), 16)
                with self.assertRaises(ValueError):
                    uart.decode_frame(bytes(d.ack))
                d.ack.clear()
                d.seq = 1
                d.turn(DIM)
                d.event(2, dim=2, slot=2)

    def test_screen_bounds(self):
        for did in sorted(catalog.BUTTON_MODULE):
            with self.subTest(device=did):
                d = Lights(did)
                width, pages = (160, 8) if d.x2 else (144, 18)
                glyph = d.s.x2t_draw_glyph if d.x2 else d.s.xpro_cfn_chr_fn
                cells = []

                def capture(cpu, *_):
                    cells.append(tuple(cpu.reg_read(r) for r in (R0, R1, R2)))

                d.hook(glyph, capture)
                d.bind()
                d.turn(DIM, 100)
                d.turn(TEMP, 60)
                frames = set()
                for row in range(9):
                    d.edit(d.base + row, 0, stay=True)
                    cells.clear()
                    frames.add(d.screen())
                    self.assertTrue(cells)
                    occupied = set()
                    for y, x, _ in cells:
                        self.assertTrue(1 <= y < pages and 0 <= x <= width - 8, (y, x))
                        area = {(line, col) for line in (y - 1, y) for col in range(x, x + 8)}
                        self.assertFalse(occupied & area)
                        occupied.update(area)
                    d.call(d.ok)
                self.assertEqual(len(frames), 9)


if __name__ == "__main__":
    unittest.main()
