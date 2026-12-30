"""Replay X3 Pro editing and reset interrupts down to emulated UART writes."""
from __future__ import annotations

import os
import struct
import sys
import unittest
from pathlib import Path

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK,
    UC_ARM_REG_R0, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

from verify_x3pro_cct import Screen, SCREENS
from verify_x3pro_led_prog import UC_SENTINEL, UC_STACK_TOP
from verify_x3pro_split_program import Engine, lp, uart
from verify_hss import _original
from devices import load


SCREENS_DIR = os.environ.get("X3PRO_LIGHT_SCREENS")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devices/x3pros/group_controls"))
sys.path.insert(0, str(ROOT / "studio"))

# Fixed interoperability vectors, independent of encoder internals.
EXAMPLES = (
    "F0BE080102010A01052E0712",
    "F0BE080102020A01054104EB",
    "F0BE080102030A000541016C",
)


V2 = (
    "F0BE0C02020101016438010000640362",
    "F0BE0C020202010164380267012038E4",
    "F0BE0C0202030100003802670120032B",
)


class Decoder(unittest.TestCase):
    def test_independent_light(self):
        for raw in map(bytes.fromhex, V2):
            event = uart.decode_ext_payload(uart.decode_frame(raw))
            self.assertIsInstance(event, uart.BEContinuousChange)
            self.assertEqual(event.encode(), raw)
            for index in range(len(raw)):
                bad = bytearray(raw)
                bad[index] ^= 1
                with self.assertRaises(ValueError):
                    uart.decode_frame(bytes(bad))
        payload = bytes.fromhex(V2[0])[3:-1]
        for i, bad in ((0, 1), (1, 6), (1, 0x17), (1, 0x2B), (3, 0), (3, 7), (4, 2),
                       (5, 101), (5, 0), (6, 17), (6, 101), (7, 0), (7, 3), (9, 2),
                       (10, 101), (11, 0), (11, 64)):
            with self.assertRaises(ValueError):
                uart.BEContinuousChange.from_payload(payload[:i] + bytes((bad,)) + payload[i+1:])
        for bad in (payload[:-1], payload + b"0", payload[:8]+b"\x68\x01"+payload[10:]):
            with self.assertRaises(ValueError):
                uart.BEContinuousChange.from_payload(bad)
        for model in (*range(1, 6), *range(17, 23), *range(33, 43)):
            for slot in (5, 6):
                event = uart.BEContinuousChange(model, 0, slot, 1, 50, 56, 1, 0, 100, 3)
                if model <= 5:
                    self.assertEqual(uart.decode_ext_payload(uart.decode_frame(event.encode())), event)
                else:
                    with self.assertRaises(ValueError):
                        event.encode()
            for dim in range(101):
                event = uart.BEContinuousChange(model, 0, 4, int(dim > 0), dim, 18, 2, 359, 100, 63)
                self.assertEqual(uart.decode_ext_payload(uart.decode_frame(event.encode())), event)

    def test_samples_and_validation(self):
        for raw in map(bytes.fromhex, EXAMPLES):
            event = uart.decode_ext_payload(uart.decode_frame(raw))
            self.assertIsInstance(event, uart.BEPanelChange)
            self.assertEqual(event.encode(), raw)
            for index in range(len(raw)):
                bad = bytearray(raw)
                bad[index] ^= 1
                with self.assertRaises(ValueError):
                    uart.decode_frame(bytes(bad))
        payload = bytes.fromhex(EXAMPLES[0])[3:-1]
        for i, bad in ((0, 0), (0, 2), (1, 0), (1, 6), (3, 16), (4, 2),
                       (5, 101), (6, 17), (6, 101), (7, 0), (7, 8)):
            with self.assertRaises(ValueError):
                uart.BEPanelChange.from_payload(payload[:i] + bytes((bad,)) + payload[i+1:])
        for p in (payload[:-1], payload + b"\0"):
            with self.assertRaises(ValueError):
                uart.BEPanelChange.from_payload(p)


class Board(Engine):
    def __init__(self, spec, image):
        self.raw = []
        self.wire = bytearray()
        self.stream = bytearray()
        self.rejected = []
        self.native_busy = False
        super().__init__(spec, image)
        self.labels["set"] = SCREENS[spec.ver_id][6]
        self.screen = Screen(image, False, spec, cpu=self.cpu) if image is not None else None
        self.cpu.mem_map(lp.panel.USART2 & ~4095, 4096)
        if image is None:
            # Public CI has no device images. Provide only a clock and handle.
            clock = lp.panel.tick_address(spec)
            self.cpu.mem_write(clock, b"\x00\x48\x70\x47")  # return the following word
            self.clock_word = clock + 4
            self.word(spec.huart2, lp.panel.USART2)
        else:
            # Execute the actual initialization up to its first HAL call.
            init = lp.panel.uart_init(spec)
            saved = self.cpu.context_save()
            self.cpu.emu_start(init | 1, init + 0x2C, count=40)
            assert self.cpu.reg_read(UC_ARM_REG_PC) == init + 0x2C
            self.cpu.context_restore(saved)
            assert self.word(spec.huart2) == lp.panel.USART2
            assert self.word(spec.huart2 + 4) == 115200 and self.word(spec.huart2 + 8) == 0
            self.clock_word = self.word(lp.panel.tick_address(spec) + 8)
        self.state = spec.huart2 + lp.panel.UART_STATE
        self.word(self.state, lp.panel.READY)
        self.status = lp.panel.USART2 + lp.panel.ISR
        self.word(self.status, 0xC0)  # TXE + TC
        tdr = lp.panel.USART2 + lp.panel.TDR
        self.cpu.hook_add(UC_HOOK_MEM_WRITE, self.store, begin=tdr, end=tdr)

    def word(self, address, value=None):
        if value is not None:
            self.cpu.mem_write(address, value.to_bytes(4, "little"))
        return int.from_bytes(self.cpu.mem_read(address, 4), "little")

    def store(self, cpu, access, addr, size, value, _):
        assert cpu.reg_read(UC_ARM_REG_PRIMASK) == 1 and size == 4
        assert self.word(self.state) == lp.panel.BUSY_TX
        self.wire.append(value)
        self.stream.append(value)
        if len(self.wire) % 16 == 0:
            packet = bytes(self.wire[-16:])
            try:
                frame = uart.decode_frame(packet)
            except ValueError:
                self.rejected.append(packet)
            else:
                self.raw.append(packet)
                self.out.append(frame)

    def io(self, cpu, pc, *args):
        if pc == self.spec.hal_uart_transmit:
            if self.native_busy:
                return  # let the unmodified native HAL execute its BUSY branch
            ptr, size = (cpu.reg_read(UC_ARM_REG_R0 + i) for i in (1, 2))
            packet = bytes(cpu.mem_read(ptr, size))
            assert not (packet[:2] == b"\xf0\xbe" and len(packet) > 2)
            assert self.read(lp.panel.TAIL_NEXT) == b"\0"
            self.stream.extend(packet)
            self.raw.append(packet)
        super().io(cpu, pc, *args)

    def arm_edit(self):
        self.enqueue(0, 1, 5, 3)
        self.tick(2)
        assert self.read(lp.panel.PENDING, 2) == b"\1\0"

    def interrupt(self, label, skip=0, *, expire=False, reset=True):
        """Request a real C1 interrupt, respecting any short PRIMASK window."""
        u = self.cpu
        u.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        u.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        u.reg_write(UC_ARM_REG_CPSR, 0x01000000)

        def stop_at(start, name, count):
            addr = self.labels[name]

            def visit(cpu, *args):
                nonlocal count
                if count == 0:
                    cpu.emu_stop()
                count -= 1

            hook = u.hook_add(UC_HOOK_CODE, visit, begin=addr, end=addr)
            try:
                u.emu_start(start | 1, UC_SENTINEL, count=30000)
            finally:
                u.hook_del(hook)
            assert u.reg_read(UC_ARM_REG_PC) == addr, name

        stop_at(self.labels["Hook_Main5msTick"], label, skip)
        if label == "panel_tx_commit":
            assert u.reg_read(UC_ARM_REG_PRIMASK) == 1
            stop_at(u.reg_read(UC_ARM_REG_PC), "panel_tx_after_byte", 0)
        assert u.reg_read(UC_ARM_REG_PRIMASK) == 0
        saved = u.context_save()
        before = len(self.wire)
        if reset:
            epoch = self.word(lp.EXT_RAM_BASE + lp.panel.EPOCH)
            u.reg_write(UC_ARM_REG_SP, UC_STACK_TOP - 0x400)
            u.reg_write(UC_ARM_REG_R3, 0xC1)
            u.emu_start(self.labels["Hook_BLE_Dispatch"] | 1, self.spec.ble_handle_c1, count=1000)
            assert u.reg_read(UC_ARM_REG_PC) == self.spec.ble_handle_c1
            assert self.word(lp.EXT_RAM_BASE + lp.panel.EPOCH) == (epoch + 1) & 0xFFFFFFFF
        if expire:
            self.word(self.status, 0)
            self.word(self.clock_word, (self.word(self.clock_word) + lp.panel.TX_MS) & 0xFFFFFFFF)
        assert len(self.wire) == before
        u.context_restore(saved)
        u.emu_start(u.reg_read(UC_ARM_REG_PC) | 1, UC_SENTINEL, count=30000)
        assert u.reg_read(UC_ARM_REG_PC) == UC_SENTINEL
        assert u.reg_read(UC_ARM_REG_SP) == UC_STACK_TOP
        assert u.reg_read(UC_ARM_REG_PRIMASK) == 0
        return before

    def initial(self, group):
        self.cpu.mem_write(self.spec.g_groups + group * 10, bytes(
            (0, 30, 0, 0xC0, 40, 0, 0, 0, 56, 56)))

    def edit(self, group, field, value):
        for i, arg in enumerate((self.screen.model, group, field, value)):
            self.cpu.reg_write(UC_ARM_REG_R0 + i, arg)
        self.run("set")

    def enqueue(self, slot, power, dim, changed):
        # Isolate transport interruptions from GUI processing. Full panel
        # tests below also execute the actual Thumb producer and consumer.
        self.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.SLOTS + slot*8,
                           bytes((power, dim, 56, 1, 0, 0, 100, changed)))
        mask = self.read(lp.panel.PENDING)[0] | 1 << slot
        self.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.PENDING, bytes((mask, 0)))


def check_partial(test, b, cut, *, reset=True, repeat=False, status=False):
    """Make a valid ON frame ending in F0, then interrupt its byte stream."""
    model = b.spec.ver_code
    seq = {1: 61, 2: 223, 3: 129, 4: 2, 5: 92}[model]
    on = uart.BEContinuousChange(model, seq, 1, 1, 5, 56, 1, 0, 100, 3).encode()
    test.assertEqual(on[-1], 0xF0)
    b.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.SEQ, bytes([seq - 1]))

    def edit(power):
        b.enqueue(0, power, 5, 3 if power else 1)

    edit(1)
    b.tick(2)
    test.assertEqual(b.interrupt("panel_tx_poll", cut, expire=True, reset=reset), cut)
    test.assertEqual(b.stream, on[:cut])
    test.assertEqual(b.word(b.state), lp.panel.BUSY_TX)
    test.assertEqual(b.read(lp.panel.TAIL_NEXT), bytes([cut]))
    if b.screen is not None:
        # Even an ordinary native transmission cannot acquire the UART here.
        b.native_busy = True
        b.labels["native_tx"] = b.spec.hal_uart_transmit
        for i, arg in enumerate((b.spec.huart2, lp.EXT_RAM_BASE + lp.OFF_UART_TXBUF, 2, 3)):
            b.cpu.reg_write(UC_ARM_REG_R0 + i, arg)
        b.run("native_tx")
        b.native_busy = False
        test.assertEqual(b.cpu.reg_read(UC_ARM_REG_R0), 2)
    if repeat and cut < 15:
        b.word(b.status, 0xC0)
        b.interrupt("panel_tx_poll", 1, expire=True)
        test.assertEqual(b.read(lp.panel.TAIL_NEXT), bytes([cut + 1]))
    if not reset:
        b.cpu.reg_write(UC_ARM_REG_R3, 0xC1)
        b.run("Hook_BLE_Dispatch", b.spec.ble_handle_c1)
    # B0 and other producers may clear pending edits and reuse the scratch
    # buffer. Neither may clear the wire cursor or insert a new header.
    b.send(uart.B0GlobalConfig(enable=3, sync_mode=0).encode())
    b.send(uart.B0GlobalConfig(enable=7, sync_mode=0).encode())
    b.send(uart.B6QueryStatus().encode())
    b.cpu.mem_write(lp.EXT_RAM_BASE + lp.OFF_UART_TXBUF, b"\xff" * 32)
    edit(0)
    b.tick(5)
    test.assertFalse(b.out)
    test.assertEqual(b.word(b.state), lp.panel.BUSY_TX)
    test.assertEqual(b.read(lp.panel.PENDING, 2), b"\1\0")
    if status:
        b.send(uart.B6QueryStatus().encode(), tick=False)
    b.word(b.status, 0xC0)
    b.tick(4)
    test.assertEqual(b.word(b.state), lp.panel.READY)
    test.assertEqual(b.read(lp.panel.TAIL_NEXT), b"\0")
    test.assertEqual(b.cpu.reg_read(UC_ARM_REG_PRIMASK), 0)
    test.assertEqual(b.stream[:cut], on[:cut])
    test.assertEqual(b.stream[:3], b"\xf0\xbe\x0c")
    test.assertEqual(b.stream[max(3, cut):15], bytes(15 - max(3, cut)))
    test.assertEqual(b.stream[15], lp.crc8_maxim(b.stream[:15]) ^ 1)
    test.assertNotIn(on, b.stream)
    test.assertEqual(b.rejected, [bytes(b.stream[:16])])
    test.assertEqual([f.cmd for f in b.out], [0xB9, 0xBE] if status else [0xBE])
    off = uart.BEContinuousChange(model, seq + 1, 1, 0, 5, 56, 1, 0, 100, 1).encode()
    test.assertEqual(b.stream[16:], b"".join(frame.encode() for frame in b.out))
    test.assertEqual(b.wire[16:], off)


class GeneratedSender(unittest.TestCase):
    def test_thumb_panel_without_private_images(self):
        from families import x3pro_continuous as lights
        from families.x3pro_continuous_code import CODE, ENTRIES, START
        # Minimal view layout. Stub the native tick and invalidateRect. All touch
        # decisions, coalescing and transmission run as compiled Thumb.
        view, event, stub = 0x20003000, 0x20010000, UC_SENTINEL + 256
        for spec in lp.SPECS.values():
            b = Board(spec, None)
            b.labels.update(ENTRIES)
            b.cpu.mem_write(START, CODE)
            b.cpu.mem_write(stub, bytes.fromhex("7047"))
            b.cpu.mem_write(lights.PROFILE, struct.pack("<15I", 0, 0, 0, stub - 0xA4,
                                                       1, 2, 0, 0, 0, stub, 0, 0, 0, 0, 0))
            b.cpu.mem_write(view + 2, struct.pack("<h", -640))
            b.cpu.mem_write(view + 0x40c0 + 6, struct.pack("<h", -742))
            b.word(view + 0x10c + 6, 52)
            b.word(view + 0x6ca0 + 6, 125)
            b.word(view + 0x7394, 480)

            def send(kind, x, y, end=None):
                b.cpu.mem_write(event, struct.pack("<IBx4h", 0, kind, x, y, end or 0, y))
                b.cpu.reg_write(UC_ARM_REG_R0, view)
                b.cpu.reg_write(UC_ARM_REG_R0 + 1, event)
                b.run("light_drag" if end is not None else "light_click")

            for kind in (0, 1):
                b.cpu.mem_write(event, struct.pack("<IBx4h", 0, kind, 80, 270, 0, 0))
                b.cpu.reg_write(UC_ARM_REG_R0, view)
                b.cpu.reg_write(UC_ARM_REG_R0 + 1, event)
                b.run("light_grid_click")
            send(0, 40, 145)
            send(0, 40, 145, 440)
            send(1, 440, 145)
            b.tick(4)
            self.assertEqual(b.raw, [uart.BEContinuousChange(
                spec.ver_code, 1, 1, 1, 100, 56, 1, 0, 100, 3).encode()])
            send(0, 440, 145)
            b.cpu.reg_write(UC_ARM_REG_R3, 0xC1)
            b.run("Hook_BLE_Dispatch", b.spec.ble_handle_c1)
            send(0, 440, 145, 40)
            send(1, 40, 145)
            b.tick(4)
            self.assertEqual(len(b.raw), 1, "old gesture survived reconnect")
            send(0, 440, 145)
            send(0, 440, 145, 40)
            send(1, 40, 145)
            b.tick(4)
            self.assertEqual(b.raw[-1], uart.BEContinuousChange(
                spec.ver_code, 2, 1, 0, 0, 56, 1, 0, 100, 3).encode())
            self.assertFalse(b.rf)

    def test_timeout_never_completes_on_with_the_next_header(self):
        for spec in lp.SPECS.values():
            for cut in range(1, 16):
                with self.subTest(variant=spec.ver_id, sent=cut):
                    check_partial(self, Board(spec, None), cut)

    def test_reset_after_claim_without_private_images(self):
        for spec in lp.SPECS.values():
            for site, byte in (("panel_claimed", 0), ("su_panel", 0),
                               ("panel_tx_ready", 0), ("panel_tx_crc", 7),
                               ("panel_tx_commit", 8), ("panel_tx_ready", 15)):
                with self.subTest(variant=spec.ver_id, site=site, byte=byte):
                    b = Board(spec, None)

                    def enqueue(power):
                        b.enqueue(0, power, 5, 1)

                    enqueue(1)
                    b.tick(2)
                    written = b.interrupt(site, byte)
                    self.assertFalse(b.out or b.raw or b.rf)
                    self.assertEqual(len(b.wire), 16 if written else 0)
                    self.assertEqual(len(b.rejected), int(bool(written)))
                    self.assertEqual(b.word(b.state), lp.panel.READY)
                    enqueue(0)
                    b.tick(4)
                    self.assertEqual(len(b.out), 1)
                    self.assertEqual(uart.decode_ext_payload(b.out[0]).power, 0)


def open_drawer(q):
    q.swipe(220, 5, 0, 520, ticks=True)
    q.tick(32)


def display(image, device, *, focus=0, english=False):
    # Run the actual page constructors and native transitions using Studio's
    # existing heap and peripheral substitutes. Start with flash A/B/C visible.
    from board import Board as Display
    from dataclasses import replace
    from sim.panels.x3pro import X3Pro

    class MixedDisplay(Display):
        ttl_step = False
        _install = X3Pro._install
        settle = X3Pro._settle

        def _seed(self, b):
            self.packets = []
            for i in (3, 4):
                row = bytearray(self.group(i))
                row[3] &= 0x7f
                self.set_group(i, row)

        def call(self, entry, *args, **kwargs):
            if entry == self.hw.model_ctor:
                self.board = self
                # Let the real GPIO read routine see the simulated PA6 pin.
                self.spec = replace(self.spec, gpio_read=0)
                self._install(self)
            return super().call(entry, *args, **kwargs)

    q = MixedDisplay(image, device=device, focus=focus, english=english)
    q.tick(20)
    return q


def grid(q):
    q.tap(230, 459, 10)
    q.settle(32)
    assert q.read(0x20000087) == 19
    for _ in range(2):
        q.swipe(230, 545, 0, -462, ticks=True)
        q.settle(32)


def back(q):
    q.swipe(50, 270, 365, 0, ticks=True)
    q.settle(32)
    assert q.read(0x20000087) == 0


def open_lights(q):
    grid(q)
    q.tap(80, 270)
    back(q)


class Panel:
    @classmethod
    def setUpClass(cls):
        cls.device = load(cls.spec.device_dir)
        cls.source = _original(cls.spec.device_dir)
        cls.image = cls.device.apply(cls.source, 0x4321, options={"led_mgr": True})[0]

    def setUp(self):
        self.board = Board(self.spec, self.image)

    def test_standard_includes_panel_and_custom_opt_out_restores(self):
        s = self.spec
        self.assertEqual(self.device.apply(self.source, 0x4321)[0], self.image)
        plain = self.device.apply(self.source, 0x4321, options={"led_mgr": False})[0]
        addr = lp.INJ_BASE - self.device.SPEC.base
        self.assertEqual(plain[addr:addr+0x2000], self.source[addr:addr+0x2000])
        for ok, why in self.device.verify(self.image, 0x4321, options={"led_mgr": True}):
            self.assertTrue(ok, why)

    def test_touch_to_uart_and_pixels(self):
        self._touch_to_uart_and_pixels(self.image, self.spec.device_dir)
        if self.spec.device_dir == "x3pros":
            with self.subTest(mode="id99"):
                options = {"mode": "id99", "led_mgr": True}
                image, _ = self.device.apply(self.source, 0xD789, options=options)
                for ok, why in self.device.verify(image, 0xD789, options=options):
                    self.assertTrue(ok, why)
                self._touch_to_uart_and_pixels(image, "x3pros-id99")

    def test_native_footer_drawer_and_flash_coexistence(self):
        d = self.spec.device_dir
        plain = self.device.apply(self.source, 0x4321, options={"led_mgr": False})[0]
        for focus in (0, 2):
            with self.subTest(focus=focus):
                q = display(self.image, d, focus=focus, english=bool(focus))
                ref = display(plain, d, focus=focus, english=bool(focus))
                self.assertEqual(q.frame().tobytes(), ref.frame().tobytes())
                open_drawer(q)
                open_drawer(ref)
                self.assertEqual(q.frame().tobytes(), ref.frame().tobytes())
                q.tap(350, 555)
                self.assertEqual(q.read(0x20000087), 13)

        q, drain = self.touch_uart(self.image)
        self.assertEqual(drain(), b"")  # first main-loop tick initializes the mailbox
        q.tap(230, 459, 10)
        q.settle(32)
        self.assertEqual(q.read(q.VIEW + 0x154 + 6, 2), 798)  # native colour wheel
        q.tap(390, 100)  # Remove C, keeping three flash groups overall.
        q.tap(230, 410)  # Native flash 1
        self.assertTrue(q.group(7)[3] & 0x80)
        for _ in range(2):
            q.swipe(230, 545, 0, -462, ticks=True)
            q.settle(32)
        wheel = (280, 90, 360, 165)
        initial = q.frame().crop(wheel).tobytes()
        q.tap(310, 120, 10)
        q.tick(6)
        self.assertNotEqual(initial, q.frame().crop(wheel).tobytes())
        for i in range(6):
            q.tap(80 + 155 * (i % 3), 270 + 155 * (i // 3))
        back(q)
        flash = [q.group(i) for i in range(16)]
        self.assertEqual(drain(), b"")
        for row in range(2):
            q.swipe(230, 456, 0, -340, ticks=True)
            q.settle(32)
            for col in range(3):
                q.tap(430, 110 + col * 115)
                event = uart.decode_ext_payload(uart.decode_frame(drain()))
                self.assertEqual((event.slot, event.dim), (1 + row * 3 + col, 1))
        self.assertEqual([q.group(i) for i in range(16)], flash)
        self.assertEqual(q.read(0x20000087), 0)
        q.tap(105, 110)
        event = uart.decode_ext_payload(uart.decode_frame(drain()))
        self.assertEqual((event.slot, event.dim), (4, 0))

    def test_menu_release_returns_touch_to_the_native_drawer(self):
        from families.x3pro_layout import LAYOUTS

        # The centre menu key is PA6, distinct from the PC15 dial click.
        # Run the native scanner through debounce and release, not just the
        # three encoder callbacks already covered by the LED controller.
        scanner = {
            "x3pro": 0x08027E44, "x3pros": 0x08027EE8, "x3pron": 0x080290D0,
            "x3prof": 0x08027E9C, "x3proo": 0x08027EA0,
        }
        d = self.spec.device_dir
        ui = lp.EXT_RAM_BASE + lp.panel.UI

        def menu_key(q):
            for pressed, count in ((False, 12), (True, 8), (False, 3)):
                q.write(0x42020010, 0xffbf if pressed else 0xffff)
                for _ in range(count):
                    q.call(scanner[d])
            q.tick(24)
            self.assertEqual(q.read(q.FOCUS), 18)
            self.assertEqual(q.read(q.VIEW + LAYOUTS[d].drawer, 2), 0)

        for page in ("list", "drag", "detail"):
            with self.subTest(page=page):
                q = display(self.image, d)
                q.write(0x42020010, 0xffff)
                open_lights(q)
                if page == "drag":
                    q.down(40, 460)
                    q.move(100, 460)
                if page == "detail":
                    q.tap(220, 460)
                    self.assertEqual(q.read(ui), 1)
                    q.wheel(0)
                    q.tick()
                    self.assertEqual(q.read(ui + 5), 8)  # DIM -> CCT
                before = [q.group(i) for i in range(16)]
                menu_key(q)
                if page == "drag":
                    q.move(130, 543)
                    q.up()
                    self.assertEqual(q.read(0x20000087), 0)  # Old drag cannot choose a shortcut.
                q.tap(130, 543)  # Preset shortcut on the native drawer
                self.assertEqual(q.read(0x20000087), 13)
                self.assertEqual(q.read(ui), 0)
                self.assertEqual([q.group(i) for i in range(16)], before)

    def touch_uart(self, image):
        # One CPU from the TouchGFX callback to the UART data register.
        q = display(image, self.spec.device_dir)
        q.tick(16)
        wire = bytearray()
        q.cpu.mem_map(lp.panel.USART2 & ~4095, 4096)
        q.call(lp.panel.uart_init(self.spec), end=lp.panel.uart_init(self.spec) + 0x2C)
        q.write(self.spec.huart2 + lp.panel.UART_STATE, lp.panel.READY)
        q.write(lp.panel.USART2 + lp.panel.ISR, 0xC0)
        tdr = lp.panel.USART2 + lp.panel.TDR

        def capture(cpu, access, address, size, value, data):
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PRIMASK), 1)
            wire.append(value)

        q.cpu.hook_add(UC_HOOK_MEM_WRITE, capture, begin=tdr, end=tdr)

        def drain():
            for _ in range(4):
                q.call(self.board.labels["Hook_Main5msTick"])
            raw = bytes(wire)
            wire.clear()
            return raw

        return q, drain

    def _touch_to_uart_and_pixels(self, image, folder):
        q, drain = self.touch_uart(image)

        def event():
            return uart.decode_ext_payload(uart.decode_frame(drain()))

        def snapshot(name):
            q.tick()
            frame = q.frame()
            if SCREENS_DIR:
                dest = Path(SCREENS_DIR) / folder
                dest.mkdir(parents=True, exist_ok=True)
                frame.save(dest / (name + ".png"))
            return frame

        def slide(start, end, y):
            q.swipe(start, y, end - start)

        flash = [q.group(i) for i in range(16)]
        self.assertEqual(drain(), b"")
        initial = snapshot("flash")
        ui = lp.EXT_RAM_BASE + lp.panel.UI
        grid(q)
        q.tap(80, 270)
        snapshot("settings")
        back(q)
        self.assertEqual(drain(), b"")
        q.down(40, 460)
        for n in range(101):
            q.move(40 + n * 4, 460)
            self.assertEqual(q.read(lp.EXT_RAM_BASE + lp.panel.SLOTS, 2), n * 256 + int(n > 0))
        q.up()
        samples = [drain()]
        outer = snapshot("list")
        self.assertEqual(outer.crop((0, 0, 480, 50)).tobytes(), initial.crop((0, 0, 480, 50)).tobytes())
        self.assertEqual(outer.crop((0, 52, 480, 400)).tobytes(), initial.crop((0, 52, 480, 400)).tobytes())
        q.tap(220, 460)
        cct = snapshot("cct")
        q.tap(340, 570)
        slide(40, 440, 350)
        slide(440, 168, 480)
        samples.append(drain())
        rgb = snapshot("rgb")
        self.assertNotEqual(cct.crop((40, 420, 440, 535)).tobytes(),
                            rgb.crop((40, 420, 440, 535)).tobytes())
        q.damage()
        slide(440, 40, 235)
        samples.append(drain())
        damage = q.damage()
        self.assertTrue(damage)
        for rect in damage:
            q.draw(rect)
        partial = q.pixels()
        snapshot("zero")
        self.assertEqual(partial, q.pixels(), "partial repaint left stale pixels")
        for raw, expected in zip(samples, V2, strict=True):
            expected = bytearray.fromhex(expected)
            expected[4] = self.spec.ver_code
            expected[-1] = lp.crc8_maxim(expected[:-1])
            self.assertEqual(raw, bytes(expected))
        q.tap(340, 570)
        slide(240, 40, 350)
        self.assertEqual(event().cct, 18)
        slide(40, 440, 350)
        self.assertEqual(event().cct, 100)
        q.wheel(1)
        q.tick()
        self.assertEqual(event().cct, 99)
        q.tap(400, 92)
        self.assertEqual((event().power, q.read(lp.EXT_RAM_BASE + lp.panel.SLOTS + 1)), (1, 1))
        q.tap(400, 92)
        self.assertEqual(event().power, 0)
        q.tap(110, 580)
        slide(40, 440, 460)
        q.swipe(230, 456, 0, -340, ticks=True)
        q.settle(32)
        grid(q)
        q.tap(80, 270)  # unlink while a snapshot is pending
        self.assertEqual(drain(), b"")
        back(q)
        self.assertEqual(q.read(ui, 2), 0)
        self.assertEqual([q.group(i) for i in range(16)], flash)
        q.tap(225, 110, 12)
        q.tick(36)
        self.assertEqual(q.read(q.FOCUS), 1)
        q.tap(430, 468)
        self.assertNotEqual(q.group(0)[4], flash[0][4])
        self.assertEqual(drain(), b"")

    def test_native_drag(self):
        b = self.board
        screen = b.screen
        screen.press(125, 500, 42, 0)
        self.assertEqual(screen.send(2, 129, 500), 43)
        b.tick(2)
        self.assertFalse(b.out)
        b.tick()
        screen.press(125, 350, 42, 0)
        for x in (133, 150, 175):
            screen.send(2, x, 350)
        b.tick(4)
        self.assertFalse(b.out or b.wire)
        for group in range(16):
            b.initial(group)
            for field, value in ((4, 168), (8, 65), (9, 57), (4, 40)):
                b.edit(group, field, value)
        b.tick(8)
        self.assertFalse(b.out or b.wire)

    def test_slots_and_wrap(self):
        b = self.board
        b.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.SEQ, b"\xfe")
        for i in reversed(range(6)):
            b.enqueue(i, 1, 50+i, 3)
        b.tick(23)
        events = [uart.decode_ext_payload(f) for f in b.out]
        self.assertEqual([(e.seq, e.slot, e.dim) for e in events],
                         [(255, 1, 50), (0, 2, 51), (1, 3, 52), (2, 4, 53), (3, 5, 54), (4, 6, 55)])

    def test_slot_one_off_after_255_slot_two_edits(self):
        # Sequence is global. A receiver filtering out L2 must still accept
        # L1's new OFF after a complete cycle, even with the same sequence.
        b = self.board
        b.enqueue(0, 1, 52, 3)
        b.tick(4)
        for i in range(255):
            b.enqueue(1, 1, i % 100 + 1, 2)
            b.tick(4)
        b.enqueue(0, 0, 52, 1)
        b.tick(20)
        events = [uart.decode_ext_payload(f) for f in b.out]
        self.assertEqual(bytes(b.wire), b"".join(b.raw))
        self.assertEqual(len(b.wire), 257 * 16)
        self.assertEqual([e.seq for e in events], [(1 + i) & 255 for i in range(257)])
        self.assertEqual([(e.slot, e.power, e.dim) for e in events],
                         [(1, 1, 52)] + [(2, 1, i % 100 + 1) for i in range(255)] + [(1, 0, 52)])
        self.assertEqual(events[-1].changed, 1)
        self.assertFalse(b.rejected)
        self.assertFalse(b.rf)

    def test_mute_reset_repeats_and_invalid(self):
        b = self.board
        b.initial(0)
        b.edit(0, 9, 60)
        b.edit(0, 8, 56)
        b.tick(4)
        self.assertFalse(b.out)
        b.enqueue(0, 1, 40, 3)
        b.send(uart.B0GlobalConfig(enable=3, sync_mode=0).encode())
        b.edit(0, 4, 128)
        b.send(uart.B0GlobalConfig(enable=7, sync_mode=0).encode())
        b.tick(4)
        self.assertFalse(b.out)
        b.enqueue(0, 1, 45, 2)
        b.cpu.reg_write(UC_ARM_REG_R0 + 3, 0xC1)
        b.run("Hook_BLE_Dispatch", b.spec.ble_handle_c1)
        b.tick(4)
        self.assertFalse(b.out)
        b.edit(0, 8, 66)
        b.cpu.mem_write(b.spec.g_groups + 4, b"\xff")
        b.edit(0, 8, 67)
        b.tick(4)
        self.assertFalse(b.out)
        self.assertEqual(b.cpu.reg_read(UC_ARM_REG_PRIMASK), 0)
        b.cpu.reg_write(UC_ARM_REG_PRIMASK, 1)
        b.edit(0, 4, 129)
        self.assertEqual(b.cpu.reg_read(UC_ARM_REG_PRIMASK), 1)

    def test_no_remote_echo(self):
        b = self.board
        b.native(uart.B1RealtimeLightCtrl(1, 10, 1, 5, 46).encode())
        b.native(uart.B6QueryStatus().encode())
        b.native(uart.build_original_a1(raw_group=10, mode=0, power_wire=30,
                                        modeling_intensity=130, mod_cct_100k=49))
        b.native(bytes.fromhex(EXAMPLES[0]))
        b.tick(8)
        self.assertIn(0xB9, [f.cmd for f in b.out])
        self.assertIn(0xBA, [f.cmd for f in b.out])
        # Stock receiver emits a two-byte ACK even for unhandled commands.
        # This is never a panel event and must not be decoded as one.
        replies = [f for f in b.out if f.cmd == 0xBE]
        self.assertEqual([f.encode() for f in replies], [b"\xf0\xbe"])
        self.assertIsNone(uart.decode_ext_payload(replies[0]))
        self.assertEqual(b.read(lp.panel.PENDING, 2), b"\0\0")

    def test_reset_while_sending_and_recovery(self):
        # The first site is exactly the old race after the last epoch check.
        cuts = [(name, 0, 0) for name in (
            "panel_claimed", "Send_Uart_Frame", "su_panel", "Panel_Transmit", "panel_tx_poll")]
        cuts += [("panel_tx_ready", i, i) for i in range(16)]
        cuts += [("panel_tx_crc", i, i + 1) for i in range(15)]
        cuts += [("panel_tx_commit", i, i + 1) for i in range(15)]
        for label, skip, written in cuts:
            with self.subTest(point=label, byte=skip):
                b = Board(self.spec, self.image)
                b.arm_edit()
                self.assertEqual(b.interrupt(label, skip), written)
                self.assertFalse(b.raw or b.out or b.rf)
                self.assertEqual(b.word(b.state), lp.panel.READY)
                self.assertEqual(b.read(lp.panel.PENDING, 2), b"\0\0")
                if written:
                    self.assertEqual(len(b.wire), 16)
                    self.assertEqual(b.rejected, [bytes(b.wire)])
                    self.assertEqual(b.wire[:3], b"\xf0\xbe\x0c")
                    start = max(3, written)
                    self.assertEqual(b.wire[start:15], bytes(15 - start))
                    self.assertEqual(b.wire[-1], lp.crc8_maxim(b.wire[:15]) ^ 1)
                else:
                    self.assertFalse(b.wire)
                b.tick(4)
                self.assertFalse(b.out)
                b.enqueue(0, 0, 5, 1)
                b.tick(4)
                self.assertEqual(len(b.out), 1)
                self.assertEqual(uart.decode_ext_payload(b.out[0]).power, 0)

    def test_uart_busy_timeout_and_mask(self):
        for case in ("busy", "other", "width", "masked", "timeout", "tc", "paused"):
            with self.subTest(case=case):
                b = Board(self.spec, self.image)
                b.arm_edit()
                u = b.cpu
                if case == "busy":
                    b.word(b.state, 0x22)
                elif case == "other":
                    b.word(self.spec.huart2, 0)
                elif case == "width":
                    b.word(self.spec.huart2 + 8, 0x1000)
                elif case == "masked":
                    u.reg_write(UC_ARM_REG_PRIMASK, 1)
                else:
                    b.word(b.status, 0x80 if case == "tc" else 0)
                    clock = lp.panel.tick_address(self.spec)
                    tick = b.word(clock + 8)
                    b.word(tick, 0xFFFFFFFE)

                    def elapsed(cpu, *_):
                        assert cpu.reg_read(UC_ARM_REG_PRIMASK) == 0
                        if case != "paused" and (case != "tc" or len(b.wire) == 16):
                            b.word(tick, (b.word(tick) + 1) & 0xFFFFFFFF)

                    hook = u.hook_add(UC_HOOK_CODE, elapsed, begin=clock, end=clock)
                if case == "paused":
                    u.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
                    u.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
                    u.reg_write(UC_ARM_REG_CPSR, 0x01000000)
                    u.emu_start(b.labels["Hook_Main5msTick"] | 1, UC_SENTINEL, count=500000)
                    self.assertEqual(u.reg_read(UC_ARM_REG_PC), UC_SENTINEL)
                else:
                    b.tick()
                if case in ("timeout", "tc", "paused"):
                    u.hook_del(hook)
                self.assertEqual(len(b.wire), 16 if case == "tc" else 0)
                self.assertEqual(b.word(b.state), 0x22 if case == "busy" else lp.panel.READY)
                self.assertEqual(u.reg_read(UC_ARM_REG_PRIMASK), int(case == "masked"))

    def test_timeout_reset_and_repeated_interruption(self):
        for cut in range(1, 16):
            for reset, repeat, status in ((True, False, False), (False, False, True), (True, True, True)):
                with self.subTest(sent=cut, reset=reset, repeat=repeat, status=status):
                    check_partial(self, Board(self.spec, self.image), cut,
                                  reset=reset, repeat=repeat, status=status)

    def test_refuse_unknown_uart_layout(self):
        for address in (self.spec.hal_uart_transmit + 0x62, lp.panel.tick_address(self.spec),
                        lp.panel.tick_address(self.spec) + 8, lp.panel.uart_init(self.spec) + 0x9c):
            data = bytearray(self.source)
            data[address - lp.FLASH_BASE] ^= 1
            with self.assertRaisesRegex(ValueError, "UART"):
                lp.apply_led_prog(bytes(data), self.spec.ver_id)


for _id, _s in lp.SPECS.items():
    _name = f"Panel_{_id}"
    globals()[_name] = type(_name, (Panel, unittest.TestCase), {"spec": _s})


if __name__ == "__main__":
    unittest.main()
