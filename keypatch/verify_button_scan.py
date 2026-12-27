"""Exercise the real scan menu, 32 x 50 SPI rounds and eight LCD results.

The dial handles SCAN/YES. Use the native sorter, tuning schedule, cancel
routine and digit renderer. Only SPI samples and peripheral calls are virtual.
"""
from __future__ import annotations

import struct
import unittest

from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R5, UC_ARM_REG_SP

import feature_catalog as c
import trigger_usb_hid as hid
from devices import load
from families import trigger_cm0_m4, x2t_panel, xpro2_panel, x3_scan
from verify_low_hss import read
from verify_panel_ui import R, _Panel, _image
from verify_x2t_panel import _KEYS
from verify_xpro2_panel import INPUTS

# Code: task, SPI, enter, leave, cancel, digit. RAM: state, completed
# rounds, scores, eight recommendations. All offsets are board-specific.
LAYOUT = {
    "x2tc":       (0xF5DC, 0x15C28, 0xF598, 0xF578, 0xF78C, 0x8F18, 0x0060, 0x0074, 0x0A0C, 0x00DD),
    "x2tc_v1":    (0xC64C, 0x123A0, 0xC620, 0xC60C, 0xC7FC, 0x6CDC, 0x0164, 0x0178, 0x0C1C, 0x01DD),
    "x2tc_z01":   (0xB1F8, 0x112E0, 0xAE28, 0xAE08, 0xB3C4, 0x6F40, 0x2003D, 0x20050, 0x20430, 0x200BF),
    "x2tf":       (0xC068, 0x105A8, 0xC03C, 0xC028, 0xC218, 0x6AB4, 0x0160, 0x0174, 0x0D50, 0x01E4),
    "x2tn":       (0xBF44, 0x112FC, 0xBF18, 0xBF04, 0xC0F4, 0x6A68, 0x0167, 0x017A, 0x0DE3, 0x01EA),
    "x2tn_z01":   (0xAA94, 0x10338, 0xA6C4, 0xA6A4, 0xAC60, 0x6C58, 0x20049, 0x2005C, 0x205FB, 0x200D2),
    "x2to":       (0xBA00, 0xEA40, 0xB9D4, 0xB9C0, 0xBBB0, 0x69B0, 0x015F, 0x0170, 0x0C50, 0x01D2),
    "x2tp":       (0xBC8C, 0xF088, 0xBC60, 0xBC4C, 0xBE3C, 0x69F8, 0x015F, 0x0170, 0x0C6C, 0x01D4),
    "x2ts":       (0xAAF8, 0xE7A8, 0xA728, 0xA708, 0xACC4, 0x70D8, 0x20044, 0x20056, 0x20434, 0x200C9),
    "x2ts_v1":    (0xC138, 0xFB7C, 0xC10C, 0xC0F8, 0xC2E8, 0x6E48, 0x015F, 0x0170, 0x0C40, 0x01D4),
    "xpro2c":     (0xFA28, 0x1539E, 0xF9E0, 0xF9BC, 0xFBD8, 0x878C, 0x017B, 0x0196, 0x1578, 0x01FF),
    "xpro2f":     (0xF438, 0x1413A, 0xF3F0, 0xF3CC, 0xF5E8, 0x84D4, 0x017B, 0x0196, 0x1680, 0x020C),
    "xpro2l":     (0xF36C, 0x13892, 0xF324, 0xF300, 0xF51C, 0x837C, 0x0185, 0x01A0, 0x1588, 0x022F),
    "xpro2n":     (0xF520, 0x13D52, 0xF4D8, 0xF4B4, 0xF6D0, 0x85B8, 0x017C, 0x0196, 0x16B4, 0x01FE),
    "xpro2o":     (0xEF80, 0x128F6, 0xEF38, 0xEF14, 0xF130, 0x845C, 0x017B, 0x0196, 0x15A0, 0x0200),
    "xpro2s":     (0xF6CC, 0x13A6A, 0xF684, 0xF660, 0xF87C, 0x88C8, 0x017B, 0x0198, 0x1570, 0x0205),
}
PROFILE = x3_scan.BUTTON_SCAN
MANUAL = b"\x0c\x2b"


def samples(reverse=False):
    raw = bytearray()
    for channel in range(32):
        level = (98, 97, 96, 95, 94, 93)[channel % 6]
        # A uniform round makes no swaps. Reverse the order on the
        # remaining rounds without changing the trimmed samples.
        for i in range(50):
            middle = [level] * 47 + [level + i % 2]
            row = [12] * 8 + middle + [139] * 8 if i % 5 else [level] * 64
            if reverse:
                row.reverse()
            raw.extend(2 * (75 - n) & 255 for n in row)
    return bytes(raw)


class Scan(_Panel):
    cursor = R + 0x40000
    data = R + 0x50000

    def __init__(self, did):
        self.did = did
        self.x2 = did in c.X2T
        spec = load(did).SPEC
        image = _image(did)
        if spec.container_builtin:
            image = trigger_cm0_m4.split_container(image)["payload"]
        super().__init__(did, image)
        u = self.uc
        u.mem_map(0x48000000, 0x20000)
        u.mem_map(0x50000000, 0x30000)
        (self.task, spi, enter, leave, self.stop, digit, state, counter,
         scores, results) = LAYOUT[did]
        self.state, self.counter = R + state, R + counter
        self.scores, self.results = R + scores, R + results
        self.settings = spec.id_addr - 1
        self.channels, self.digits = [], []

        def tune(cpu, *_):
            self.channels.append(cpu.reg_read(UC_ARM_REG_R0))
            self.skip(cpu)

        def draw(cpu, *_):
            self.digits.append(tuple(cpu.reg_read(UC_ARM_REG_R0 + j) for j in range(3)))

        self.hook(hid.USB_HID_SPECS[did].ch_fn, tune)
        self.hook(digit, draw)  # Continue into the actual renderer.
        for address in (spec.write_reg, spec.delay_us, spec.strobe, enter, leave):
            u.mem_write(0x08000000 | address, b"\x70\x47")
        # Consume one byte per read. Align the literal in both SPI layouts.
        stub = (b"\x00\xbf" if spi & 2 else b"") + bytes.fromhex("0249 0a68 1078 0132 0a60 7047")
        u.mem_write(0x08000000 + spi, stub + struct.pack("<I", self.cursor))
        u.mem_write(self.settings, MANUAL)
        if self.x2:
            self.ccw, self.cw, self.confirm, menu = _KEYS[did][:4]
            self.fb = spec.x2t_fb_addr
            self.draw = x2t_panel.ENTRIES["panel_menu"]
            self.set(spec.x2t_cfn_max_tbl + 4, 1)  # startup max-value table
            self.call(menu)
            self.set(spec.x2t_cursor_addr, 4)
        else:
            self.cw = INPUTS[did][0]
            self.confirm = xpro2_panel.SITES[did][0][0] - 96
            self.fb = spec.xpro_fb_addr
            self.draw = xpro2_panel.ENTRIES["panel_menu"]
            self.set(spec.xpro_cfn_cur_addr - 2, 1)  # enter CH/ID page
            self.set(self.settings - 13, 1)
            for button in (self.confirm, self.cw, self.cw):
                self.call(button)

    def start(self, vector, seed):
        self.channels.clear()
        for button in (self.confirm, self.cw, self.confirm):
            self.call(button)
        self.uc.mem_write(self.data, vector)
        self.uc.mem_write(self.cursor, struct.pack("<I", self.data))
        self.uc.reg_write(UC_ARM_REG_R5, seed)
        if (read(self.uc, self.state), read(self.uc, self.counter, 2)) != (1, 0):
            raise AssertionError((self.did, "not scanning"))

    def advance(self, rounds):
        seed = self.uc.reg_read(UC_ARM_REG_R5)
        for _ in range(rounds):
            self.call(self.task)
        if self.uc.reg_read(UC_ARM_REG_SP) != self.stack or self.uc.reg_read(UC_ARM_REG_R5) != seed:
            raise AssertionError((self.did, "caller registers changed"))

    def close_scan(self):
        # On II the physical key dispatcher calls the dedicated cancel
        # routine before delivering any SET event to the ordinary menu.
        self.call(self.confirm if self.x2 else self.stop)


class ScanTest(unittest.TestCase):
    def test_menu_and_order_independence(self):
        self.assertEqual(set(LAYOUT), c.X2T | c.XPRO_II)
        self.assertEqual(set(x3_scan.BUTTON_SITES), set(LAYOUT))
        vectors = [samples(), samples(True)]
        expected = PROFILE.scan(vectors[0])
        self.assertEqual(PROFILE.scan(vectors[1]), expected)
        for did in LAYOUT:
            with self.subTest(device=did):
                b = Scan(did)
                for vector, seed in zip(vectors, (720, 0x12345678)):
                    b.start(vector, seed)
                    b.advance(1599)
                    self.assertEqual(read(b.uc, b.state), 1)
                    self.assertEqual(read(b.uc, b.counter, 2), 1599)
                    b.advance(1)
                    self.assertEqual((read(b.uc, b.state), b.word(b.cursor) - b.data), (3, len(vector)))
                    self.assertEqual(b.channels, [i // 50 for i in range(1600)] + [MANUAL[0]])
                    self.assertEqual(b.uc.mem_read(b.settings, 2), MANUAL)
                    self.assertEqual(tuple(b.uc.mem_read(b.scores, 32)), expected.scores)
                    self.assertEqual(tuple(n + 1 for n in b.uc.mem_read(b.results, 8)), expected.channels)
                    b.digits.clear()
                    b.uc.mem_write(b.fb, bytes(1280 if b.x2 else 2592))
                    b.call(b.draw)
                    self.assertTrue(any(b.uc.mem_read(b.fb, 1280 if b.x2 else 2592)))
                    self.assertEqual(b.digits[-16:], [
                        ((3 if b.x2 else 8) - 2 * (i // 4), 70 + 16 * (i % 4) + 6 * j, n)
                        for i, channel in enumerate(expected.channels)
                        for j, n in enumerate(divmod(channel, 10))
                    ])
                    b.close_scan()
                    self.assertEqual(read(b.uc, b.state), 0)

    def test_cancel_and_restart(self):
        vector = samples()
        for did in LAYOUT:
            with self.subTest(device=did):
                b = Scan(did)
                old = bytes(b.uc.mem_read(b.results, 8))
                for n in (0, 1, 49, 50, 100):
                    b.start(vector, 9)
                    b.advance(n)
                    b.close_scan()
                    self.assertEqual((read(b.uc, b.state), read(b.uc, b.counter, 2)), (0, 0))
                    b.advance(1)
                    self.assertEqual(b.channels, [i // 50 for i in range(n)] + [MANUAL[0]])
                    self.assertEqual(b.word(b.cursor), b.data + n * 64)
                    self.assertEqual(b.uc.mem_read(b.settings, 2), MANUAL)
                    self.assertEqual(b.uc.mem_read(b.results, 8), old)


if __name__ == "__main__":
    unittest.main()
