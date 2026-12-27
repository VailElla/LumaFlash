"""Replay actual X3 Pro editing paths up to (but not through) the UART HAL."""
from __future__ import annotations

import unittest
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_PRIMASK

from verify_x3pro_cct import Screen, SCREENS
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
        self.timeouts = []
        super().__init__(spec, image)
        self.labels["set"] = SCREENS[spec.ver_id][6]
        self.screen = Screen(image, False, spec, cpu=self.cpu)

    def io(self, cpu, pc, *args):
        if pc == self.spec.hal_uart_transmit:
            ptr, size, timeout = (cpu.reg_read(UC_ARM_REG_R0 + i) for i in (1, 2, 3))
            self.raw.append(bytes(cpu.mem_read(ptr, size)))
            self.timeouts.append(timeout)
        super().io(cpu, pc, *args)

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


class Panel:
    @classmethod
    def setUpClass(cls):
        cls.device = load(cls.spec.device_dir)
        cls.source = _original(cls.spec.device_dir)
        cls.image = cls.device.apply(cls.source, 0x4321, options={"led_mgr": True})[0]

    def setUp(self):
        self.board = Board(self.spec, self.image)

    def test_opt_in_only_and_restore(self):
        s = self.spec
        plain = self.device.apply(self.source, 0x4321)[0]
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
        self.assertEqual(b.timeouts, [3, 3])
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


for _id, _s in lp.SPECS.items():
    _name = f"Panel_{_id}"
    globals()[_name] = type(_name, (Panel, unittest.TestCase), {"spec": _s})


if __name__ == "__main__":
    unittest.main()
