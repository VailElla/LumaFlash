"""Replay X3 Pro editing and reset interrupts down to emulated UART writes."""
from __future__ import annotations

import unittest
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


# Fixed interoperability vectors, independent of encoder internals.
EXAMPLES = (
    "F0BE080102010A01052E0712",
    "F0BE080102020A01054104EB",
    "F0BE080102030A000541016C",
)


class Decoder(unittest.TestCase):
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
        if len(self.wire) % 12 == 0:
            packet = bytes(self.wire[-12:])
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
        self.initial(0)
        self.edit(0, 4, 0x85)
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

    def examples(self):
        self.initial(0)
        self.edit(0, 4, 0x85)
        self.edit(0, 8, 46)
        self.tick(3)
        self.edit(0, 8, 65)
        self.tick(4)
        self.edit(0, 4, 5)
        self.tick(4)
        return [raw.hex().upper() for raw in self.raw]


def check_partial(test, b, cut, *, reset=True, repeat=False, status=False):
    """Make a valid ON frame ending in F0, then interrupt its byte stream."""
    model = lp.panel.SETTERS[b.spec.ver_id][1]
    seq = {1: 182, 2: 84, 3: 10, 4: 137, 5: 215}[model]
    on = uart.BEPanelChange(model, seq, 10, 1, 5, 56, 3).encode()
    test.assertEqual(on[-1], 0xF0)
    b.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.SEQ, bytes([seq - 1]))

    def edit(power):
        value = power << 7 | 5
        if b.screen is not None:
            b.edit(0, 4, value)
        else:
            b.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.SLOTS, bytes((value, 56, 3 if power else 1, 0)))
            b.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.PENDING, b"\1\0")

    if b.screen is not None:
        b.initial(0)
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
    if repeat and cut < 11:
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
    test.assertEqual(b.stream[:3], b"\xf0\xbe\x08")
    test.assertEqual(b.stream[max(3, cut):11], bytes(11 - max(3, cut)))
    test.assertEqual(b.stream[11], lp.crc8_maxim(b.stream[:11]) ^ 1)
    test.assertNotIn(on, b.stream)
    test.assertEqual(b.rejected, [bytes(b.stream[:12])])
    test.assertEqual([f.cmd for f in b.out], [0xB9, 0xBE] if status else [0xBE])
    off = uart.BEPanelChange(model, seq + 1, 10, 0, 5, 56, 1).encode()
    test.assertEqual(b.stream[12:], b"".join(frame.encode() for frame in b.out))
    test.assertEqual(b.wire[12:], off)


class GeneratedSender(unittest.TestCase):
    def test_timeout_never_completes_on_with_the_next_header(self):
        for spec in lp.SPECS.values():
            for cut in range(1, 12):
                with self.subTest(variant=spec.ver_id, sent=cut):
                    check_partial(self, Board(spec, None), cut)

    def test_reset_after_claim_without_private_images(self):
        for spec in lp.SPECS.values():
            for site, byte in (("panel_claimed", 0), ("su_panel", 0),
                               ("panel_tx_ready", 0), ("panel_tx_crc", 7),
                               ("panel_tx_commit", 8), ("panel_tx_ready", 11)):
                with self.subTest(variant=spec.ver_id, site=site, byte=byte):
                    b = Board(spec, None)

                    def enqueue(power):
                        b.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.SLOTS, bytes((power << 7 | 5, 46, 1, 0)))
                        b.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.PENDING, b"\1\0")

                    enqueue(1)
                    b.tick(2)
                    written = b.interrupt(site, byte)
                    self.assertFalse(b.out or b.raw or b.rf)
                    self.assertEqual(len(b.wire), 12 if written else 0)
                    self.assertEqual(len(b.rejected), int(bool(written)))
                    self.assertEqual(b.word(b.state), lp.panel.READY)
                    enqueue(0)
                    b.tick(4)
                    self.assertEqual(len(b.out), 1)
                    self.assertEqual(uart.decode_ext_payload(b.out[0]).power, 0)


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
        cct, dim = map(uart.decode_ext_payload, b.out)
        self.assertEqual((cct.gid, cct.power, cct.dim, cct.cct_100k, cct.changed), (10, 1, 40, 43, 4))
        self.assertEqual((dim.gid, dim.power, dim.dim, dim.cct_100k, dim.changed), (10, 1, 52, 42, 2))
        self.assertEqual(len(b.wire), 24)
        self.assertEqual(b.word(b.state), lp.panel.READY)
        self.assertEqual(b.read(lp.OFF_TX_SEQ), b"\0")

    def test_wire_samples(self):
        b = self.board
        received = b.examples()
        model = {"x3pro_c": 1, "x3pro_s": 2, "x3pro_n": 3, "x3pro_f": 4, "x3pro_o": 5}[self.spec.ver_id]
        if model == 2:
            self.assertEqual(received, list(EXAMPLES))
        self.assertEqual([uart.decode_ext_payload(f) for f in b.out], [
            uart.BEPanelChange(model, 1, 10, 1, 5, 46, 7),
            uart.BEPanelChange(model, 2, 10, 1, 5, 65, 4),
            uart.BEPanelChange(model, 3, 10, 0, 5, 65, 1),
        ])
        b.tick(30)
        self.assertEqual(len(b.raw), 3)
        self.assertFalse(b.rf)

    def test_groups_coalesce_and_wrap(self):
        b = self.board
        b.cpu.mem_write(lp.EXT_RAM_BASE + lp.panel.SEQ, b"\xfe")
        for g in reversed(range(16)):
            b.initial(g)
            b.edit(g, 8, 18 + g)
            b.edit(g, 4, 128 + g)
            b.edit(g, 4, 128 + 50 + g)
        self.assertFalse(b.raw)
        self.assertEqual(b.read(lp.panel.PENDING, 2), b"\xff\xff")
        b.tick(63)
        events = [uart.decode_ext_payload(f) for f in b.out]
        self.assertEqual(len(events), 16)
        for g, event in enumerate(events):
            self.assertEqual((event.seq, event.gid, event.power, event.dim, event.cct_100k, event.changed),
                             ((255 + g) & 255, (g + 10) & 15, 1, 50 + g, 18 + g, 7))
        self.assertEqual(b.read(lp.panel.PENDING, 2), b"\0\0")

    def test_group_a_off_after_255_group_b_edits(self):
        # Sequence is global. A receiver filtering out B must still accept
        # A's new OFF after a complete cycle, even with the same sequence.
        b = self.board
        b.initial(0)
        b.initial(1)
        b.edit(0, 4, 128 + 52)
        b.tick(4)
        for i in range(255):
            b.edit(1, 4, 128 + (i % 100 + 1))
            b.tick(4)
        b.edit(0, 4, 52)
        b.tick(20)
        events = [uart.decode_ext_payload(f) for f in b.out]
        self.assertEqual(bytes(b.wire), b"".join(b.raw))
        self.assertEqual(len(b.wire), 257 * 12)
        self.assertEqual([e.seq for e in events], [(1 + i) & 255 for i in range(257)])
        self.assertEqual([(e.gid, e.power, e.dim) for e in events],
                         [(10, 1, 52)] + [(11, 1, i % 100 + 1) for i in range(255)] + [(10, 0, 52)])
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
        b.edit(0, 8, 60)
        b.send(uart.B0GlobalConfig(enable=3, sync_mode=0).encode())
        b.edit(0, 4, 128)
        b.send(uart.B0GlobalConfig(enable=7, sync_mode=0).encode())
        b.tick(4)
        self.assertFalse(b.out)
        b.edit(0, 8, 65)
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
        cuts += [("panel_tx_ready", i, i) for i in range(12)]
        cuts += [("panel_tx_crc", i, i + 1) for i in range(11)]
        cuts += [("panel_tx_commit", i, i + 1) for i in range(11)]
        for label, skip, written in cuts:
            with self.subTest(point=label, byte=skip):
                b = Board(self.spec, self.image)
                b.arm_edit()
                self.assertEqual(b.interrupt(label, skip), written)
                self.assertFalse(b.raw or b.out or b.rf)
                self.assertEqual(b.word(b.state), lp.panel.READY)
                self.assertEqual(b.read(lp.panel.PENDING, 2), b"\0\0")
                if written:
                    self.assertEqual(len(b.wire), 12)
                    self.assertEqual(b.rejected, [bytes(b.wire)])
                    self.assertEqual(b.wire[:3], b"\xf0\xbe\x08")
                    start = max(3, written)
                    self.assertEqual(b.wire[start:11], bytes(11 - start))
                    self.assertEqual(b.wire[-1], lp.crc8_maxim(b.wire[:11]) ^ 1)
                else:
                    self.assertFalse(b.wire)
                b.tick(4)
                self.assertFalse(b.out)
                b.edit(0, 4, 5)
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
                        if case != "paused" and (case != "tc" or len(b.wire) == 12):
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
                self.assertEqual(len(b.wire), 12 if case == "tc" else 0)
                self.assertEqual(b.word(b.state), 0x22 if case == "busy" else lp.panel.READY)
                self.assertEqual(u.reg_read(UC_ARM_REG_PRIMASK), int(case == "masked"))

    def test_timeout_reset_and_repeated_interruption(self):
        for cut in range(1, 12):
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
