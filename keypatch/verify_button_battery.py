"""Replay ADC inputs, filtering, native icons, C.Fn readings and low alerts."""
from __future__ import annotations

import struct
import unittest
from itertools import product

from unicorn import UC_HOOK_MEM_READ

import dfuse
import feature_catalog as c
from devices import load
from families import button_power, trigger_cm0_m4, x2t_panel, xpro_panel, xpro2_panel
from verify_panel_ui import R, R0, R1, R2, SP, _Panel, _image
from verify_x1t_avr import Bench
from verify_x1t_panel import Controller

# Periodic task, ADC start / delay / stop, level byte, LCD call site and
# first page of the icon. Zero start/stop use the ADC registers directly.
BARS = {
    "x2tc":      (0x5914, 0xB498, 0x156F8, 0xB54C, 0x00C0, 0x84C2, 0x02FA),
    "x2tc_v1":   (0x383C, 0x8E6C, 0x11F08, 0x8F0C, 0x01C4, 0x629A, 0x04F6),
    "x2tc_z01":  (0x38C4, 0, 0x10DB2, 0, 0x200A0, 0x64E6, 0x2065A),
    "x2tf":      (0x3AC0, 0x8C6C, 0xFCEC, 0x8D0C, 0x01C1, 0x607A, 0x062A),
    "x2tn":      (0x3A24, 0x8A74, 0x10D20, 0x8B14, 0x01C4, 0x602E, 0x066E),
    "x2tn_z01":  (0x3AA4, 0, 0xFD28, 0, 0x200A8, 0x623A, 0x20888),
    "x2to":      (0x3B38, 0x8A00, 0xE5C0, 0x8AA0, 0x01BC, 0x5F76, 0x052A),
    "x2tp":      (0x39E4, 0x8918, 0xECDC, 0x89B8, 0x01BC, 0x5FBE, 0x0546),
    "x2ts":      (0x3BA0, 0, 0xDE50, 0, 0x200A0, 0x66BA, 0x20686),
    "x2ts_v1":   (0x3B2C, 0x8E78, 0xF300, 0x8F18, 0x01BC, 0x640E, 0x051A),
    "xpro2c":    (0x37B0, 0xBC3C, 0x14DE0, 0xBCDC, 0x01E5, 0x144F2, 0x0E00),
    "xpro2f":    (0x3A68, 0xB84C, 0x13814, 0xB8EC, 0x01E6, 0x12652, 0x0F18),
    "xpro2l":    (0x3A48, 0xB764, 0x132F0, 0xB804, 0x01ED, 0x12452, 0x0E20),
    "xpro2n":    (0x39A0, 0xB83C, 0x136FE, 0xB8DC, 0x01E5, 0x1283A, 0x0F4C),
    "xpro2o":    (0x3B08, 0xB6C4, 0x12364, 0xB764, 0x01E6, 0x1191A, 0x0E38),
    "xpro2s":    (0x3AE4, 0xBB08, 0x1312C, 0xBBA8, 0x01E5, 0x12596, 0x0E08),
    "xproc":     (0x347C, 0x7F38, 0xE544, 0x7FD8, 0x0063, 0x518C, 0x0C1E),
    "xprof":     (0x3744, 0x7808, 0xD518, 0x78A8, 0x005A, 0xC28C, 0x0CDE),
    "xpron":     (0x3618, 0x78E8, 0xCEF8, 0x7988, 0x0052, 0x4B80, 0x0CFE),
    "xproo":     (0x3B88, 0x7B18, 0xD02C, 0x7BB8, 0x0052, 0xC864, 0x0BC2),
    "xprop":     (0x361C, 0x783C, 0xD34C, 0x78DC, 0x0156, 0xCB80, 0x0D1E),
    "xpros":     (0x3740, 0x7928, 0xCFCC, 0x79C8, 0x0054, 0xC26C, 0x0BDE),
}
# Sample, start, delay, stop, hysteresis, flag, display task, LCD transfer.
WARNING = {
    "x1tf": (0x31F4, 0x62D4, 0xC504, 0x6374, 0x3770, 0xC0, 0x8CE4, 0xD040),
    "x1to": (0x3610, 0x66C4, 0xC3FC, 0x6764, 0x3BA4, 0xB4, 0x91B8, 0xCBAC),
}
# Periodic converter, low flag, segment dispatch, blink phase.
SEGMENT = {
    "x1tc": (0x10E8, 0x237C, 0x4DD0, 0x23D9),
    "x1tn": (0x0D20, 0x2683, 0x560E, 0x26E0),
    "x1ts": (0x0D70, 0x21D2, 0x316E, 0x222B),
}


def edges(did):
    if did == "x2tc":
        return 804, 848, 880, 928
    if did in ("x2tc_z01", "x2ts"):
        return 1072, 1168, 1204, 1312
    if did == "x2tn_z01":
        return 1536, 1632, 1668, 1768
    if did == "xprop":
        return 1500, 1592, 1656, 1748
    if did in c.XPRO:
        return 1584, 1676, 1740, 1832
    return 1464, 1548, 1608, 1692


class ADC:
    def __init__(self, panel, start, delay, stop, second=False):
        self.second = second
        self.panel = panel
        self.count = 0
        self.raw = 0
        panel.hook(delay, panel.skip)
        if start:
            panel.hook(start, self.dma)
            panel.hook(stop, panel.skip)
        else:
            status = 0x40020C00
            for address, handler in ((status, self.ready), (status + 0x4C, self.convert)):
                panel.uc.hook_add(UC_HOOK_MEM_READ, handler, begin=address, end=address)

    def values(self):
        # Exercise both outlier rejection and the selected DMA channel.
        return 4095, self.raw, 0, self.raw

    def dma(self, u, *_):
        if u.reg_read(R2) != 8:
            raise AssertionError("unexpected ADC buffer length")
        words = [0] * 8
        words[int(self.second)::2] = self.values()
        u.mem_write(u.reg_read(R1), struct.pack("<8I", *words))
        self.count += 4
        u.reg_write(R0, 0)
        self.panel.skip(u)

    @staticmethod
    def ready(u, access, address, *_):
        u.mem_write(address, struct.pack("<I", 2))

    def convert(self, u, access, address, *_):
        u.mem_write(address, struct.pack("<I", self.values()[self.count % 4]))
        self.count += 1


class Indicator(_Panel):
    def __init__(self, did):
        image = _image(did)
        if image.startswith(b"DfuSe"):
            image = dfuse.unpack_dfu(image)["payload"]
        elif load(did).SPEC.container_builtin:
            image = trigger_cm0_m4.split_container(image)["payload"]
        super().__init__(did, image)
        self.task, start, delay, stop, self.level, self.draw, self.first = BARS[did]
        self.adc = ADC(self, start, delay, stop, did in c.XPRO)
        self.pages = (R + self.first, R + self.first + (160 if did in c.X2T else 144))

    def sample(self, raw):
        self.adc.raw = raw
        self.adc.count = 0
        for _ in range(200):
            self.call(self.task)
        if self.adc.count != 16 or self.uc.reg_read(SP) != self.stack:
            raise AssertionError("incomplete battery sampling")
        return self.uc.mem_read(R + self.level, 1)[0]

    def pixels(self):
        for page in self.pages:
            self.uc.mem_write(page, bytes(7))
        self.call(self.draw, end=self.draw + 8)
        return int.from_bytes(b"".join(self.uc.mem_read(p, 7) for p in self.pages), "little")

    def settings(self, did, edit):
        mod = load(did)
        s = mod.SPEC
        if did in c.X2T:
            site = x2t_panel.LAYOUTS[did][1]
            cursor, first = s.x2t_cursor_addr, s.x2t_cfn_orig_count + 3
            fb, draw = s.x2t_fb_addr, s.x2t_draw_glyph
            line, x, size = 7, 150, 1280
        elif did in c.XPRO_II:
            site = xpro2_panel.SITES[did][4][1]
            cursor, first = s.xpro_cfn_cur_addr, s.xpro_key_cur + 1
            fb, draw = s.xpro_fb_addr, s.xpro_cfn_chr_fn
            line, x, size = 1, 42, 2592
        else:
            site = xpro_panel.MODELS[did].menu
            if did == "xprop":
                cursor, fb, draw = s.xpro_cfn_cur_addr, s.xpro_fb_addr, s.xpro_cfn_chr_fn
            else:
                e = mod.XPRO_SPEC
                cursor, fb, draw = e.cur_item_addr, e.fb_addr, e.draw_char_va
            first = 13 if did == "xpros" else 12
            line, x, size = 17, 64, 2592
        glyphs = {}

        def record(u, *_):
            glyphs[u.reg_read(R0), u.reg_read(R1)] = u.reg_read(R2)

        self.hook(draw, record)

        def render():
            glyphs.clear()
            self.uc.mem_write(fb, bytes(size))
            self.uc.mem_write(cursor - 1, bytes([edit, first]))
            if did in ("x2tc_z01", "x2tn_z01", "x2ts"):
                self.call(site)  # Tail branch on M4
            else:
                self.call(site, end=site + 4)
            if self.uc.reg_read(SP) != self.stack or len(glyphs) < 6:
                raise AssertionError("incomplete C.Fn rendering")
            return glyphs.get((line, x)), bytes(self.uc.mem_read(fb, size))

        return render


class Converter(bytearray):
    raw = 0
    count = 0

    def __getitem__(self, key):
        if key == 0x206:
            return 1  # CH0 conversion complete
        if key == 0x210:
            self.count += 1
            return self.raw & 255
        if key == 0x211:
            return self.raw >> 8
        return super().__getitem__(key)


class Battery(unittest.TestCase):
    def test_settings_follow_native_adc(self):
        for did in BARS:
            with self.subTest(device=did):
                board = Indicator(did)
                for edit in (0, 1):
                    render = board.settings(did, edit)
                    frames = set()
                    for bars, raw in enumerate((0, *edges(did))):
                        self.assertEqual(board.sample(raw), bars)
                        digit, pixels = render()
                        self.assertEqual(digit, bars)
                        frames.add(pixels)
                    self.assertEqual(len(frames), 5)
                    board.set(R + board.level, 255)
                    self.assertIsNone(render()[0])

    def test_adc_lcd_thresholds(self):
        self.assertEqual(set(BARS), c.X2T | c.XPRO | c.XPRO_II)
        for did in BARS:
            with self.subTest(device=did):
                board = Indicator(did)
                icons = [0]
                self.assertEqual(button_power.thresholds(did), edges(did))
                for level, edge in enumerate(edges(did), 1):
                    self.assertEqual(board.sample(edge - 1), level - 1)
                    self.assertEqual(board.sample(edge), level)
                    pixels = board.pixels()
                    self.assertEqual(pixels & icons[-1], icons[-1])
                    self.assertGreater(pixels.bit_count(), icons[-1].bit_count())
                    icons.append(pixels)
                self.assertEqual(board.sample(4095), 4)
                self.assertEqual(board.pixels(), icons[4])
                # A low raw reading must not wrap through the calibration offset.
                for raw in (0, 1, 463, 464):
                    self.assertEqual(board.sample(raw), 0)
                blink = [board.pixels() for _ in range(82)]
                self.assertEqual(set(blink), {0, icons[1]})
                self.assertEqual(blink[:41], blink[41:])

    def test_segment_hysteresis(self):
        self.assertEqual(set(SEGMENT) | set(WARNING), c.X1T)
        for did, (sample, start, delay, stop, check, flag, display, transfer) in WARNING.items():
            with self.subTest(device=did):
                board = Controller(did)
                board.set(R + flag + 1, 0x7B)  # completed startup
                adc = ADC(board, start, delay, stop)
                frames = []

                def lcd(u, *_):
                    self.assertEqual((u.reg_read(R1), u.reg_read(R2)), (board.e.lcd_fb_addr, 16))
                    frames.append(u.mem_read(u.reg_read(R1), 16)[4] & 2)
                    board.skip(u)

                board.hook(transfer, lcd)
                for raw, expected in ((591, 1), (592, 1), (631, 1), (632, 0)):
                    adc.raw = raw
                    adc.count = 0
                    for _ in range(200):
                        board.call(sample)
                        board.call(check)
                    self.assertEqual(board.byte(R + flag), int(raw != 591))
                    board.call(sample)
                    board.call(check)
                    self.assertEqual(adc.count, 804)
                    self.assertEqual(board.byte(R + flag), expected)
                    for menu in (0, 1):
                        board.set(board.e.cfn_cur_item_va - 2, menu)
                        board.set(board.e.cfn_cur_item_va, board.first)
                        frames.clear()
                        for _ in range(200):
                            board.call(display)
                        self.assertEqual(len(frames), 20)
                        self.assertEqual(frames.count(2), expected * 10)

    def test_battery_preserves_fn_digits(self):
        for did, (_, low, display, phase) in SEGMENT.items():
            done = {"x1tc": 0x5296, "x1tn": 0x626E, "x1ts": 0x3CDE}[did]
            for ar, led in product((False, True), repeat=2):
                with self.subTest(device=did, anti_replay=ar, led=led):
                    b = Bench(did, ar, led)
                    fb, m = b.e["lcd_buf"], b.u.sram
                    for layout in ((1,) if did == "x1ts" else (0, 1)):
                        if did != "x1ts":
                            m[phase - 1] = layout
                        # Include HEAD, optional LED, banks, SCAN and BEST.
                        for item in range(b.first + 3 + (12 if led else 4) + 5):
                            m[b.e["cfn_sel_ram"]] = item
                            for warning, blink in ((0, 1), (1, 1), (1, 0)):
                                m[fb:fb + 20] = bytes(20)
                                m[low], m[phase] = warning, blink
                                b.run(display - 14, done)
                                frame = m[fb:fb + 20]
                                byte, bit = (8, 4) if layout else (17, 2)
                                if not warning:
                                    self.assertFalse(frame[byte] & bit, (layout, item))
                                    clean = frame
                                    continue
                                expected = clean.copy()
                                if blink:
                                    expected[byte] |= bit
                                self.assertEqual(frame, expected, (layout, item))

    def test_arm_fn_warning_has_its_own_segment(self):
        for did, (_, _, _, _, _, flag, _, _) in WARNING.items():
            for mask in (15, 79, 143, 207):
                with self.subTest(device=did, mask=mask):
                    b = Controller(did, mask)
                    b.set(b.e.cfn_cur_item_va - 2, 1)
                    for item in range(b.first + 3 + (12 if mask & 64 else 4) + 5):
                        for edit, blink in product((0, 1), repeat=2):
                            b.set(R + flag, 0)
                            expected = bytearray(b.render(item, edit, blink))
                            self.assertFalse(expected[4] & 2, (item, edit, blink))
                            if blink:
                                expected[4] |= 2
                            b.set(R + flag, 1)
                            self.assertEqual(b.render(item, edit, blink), expected, (item, edit, blink))

    def test_segment_avr(self):
        for did, (task, low, display, phase) in SEGMENT.items():
            with self.subTest(device=did):
                b = Bench(did)
                memory = b.u.sram = Converter(b.u.sram)
                fb = b.e["lcd_buf"]

                def visible(on):
                    memory[fb:fb + 20] = bytes(20)
                    memory[phase] = int(on)
                    if did == "x1ts":
                        b.run(display, display + 22)
                    else:
                        memory[phase - 1] = 1  # normal display layout
                        b.run(display, display + 48, display + 66)
                    return bool(memory[fb + 8] & 4)

                memory.raw = 1924
                for _ in range(200):
                    b.run(task)
                self.assertEqual(memory[low], 0)
                b.run(task)
                self.assertEqual(memory[low], 1)
                self.assertEqual(memory.count, 804)
                self.assertFalse(visible(False))
                self.assertTrue(visible(True))
                memory.raw = 1925
                b.run(task)
                self.assertEqual(memory[low], 0)
                self.assertFalse(visible(True))


if __name__ == "__main__":
    unittest.main()
