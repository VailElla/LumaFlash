"""iT32 V1.18 LCD. Test both font formats without device images.

With local images, execute the actual screen constructors, input handler
and LVGL renderer in emulated memory with simulated touch, GPIO and LCD.
"""
from __future__ import annotations

import struct
import unittest
from pathlib import Path

from PIL import Image, ImageChops
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

import common
from devices import load
from families import cm4_proii as cm, it_display, mode_host, touch_glyphs


class MenuFontTest(unittest.TestCase):
    def test_menu_records(self):
        base = 0x08080000
        for name in ("it32", "it32_wz", "it30pros"):
            with self.subTest(model=name):
                ext = load(name).SPEC.ext
                data = cm._build_lvgl_fallback_font_28(base, ext)
                large = name in ("it32", "it32_wz")
                stride = 16 if large else 8
                self.assertEqual(len(data), 512 if large else 448)
                if ext.aux_cave_va:
                    self.assertLessEqual(len(data), ext.aux_cave_size)
                bitmap, records, cmap = struct.unpack_from("<III", data, 28)
                start, _, first, points = struct.unpack_from("<IHHI", data, cmap - base)
                self.assertEqual(first, 1)
                self.assertEqual(points - records, 8 * stride)
                self.assertEqual(data[records - base:records - base + stride], bytes(stride))
                offset = 0
                for i, (cp, advance, w, h, x, y, pixels) in enumerate(cm._IT_FB_GLYPHS):
                    code = struct.unpack_from("<H", data, points - base + 2 * i)[0]
                    self.assertEqual(start + code, cp)
                    record = records - base + (first + i) * stride
                    if large:
                        got = struct.unpack_from("<IIHHhh", data, record)
                    else:
                        word, *box = struct.unpack_from("<IBBbb", data, record)
                        got = (word & 0xFFFFF, word >> 20, *box)
                    self.assertEqual(got, (offset, advance, w, h, x, y))
                    pos = bitmap - base + offset
                    self.assertEqual(data[pos:pos + len(pixels)], pixels)
                    offset += len(pixels)


    def test_menu_title_substitute_matches_native_font(self):
        for name in ("it32", "it32_wz", *("it30pro" + m for m in "scnfol")):
            with self.subTest(model=name):
                spec = load(name).SPEC
                base, data = it_display.settings_font(spec)
                self.assertEqual(struct.unpack_from("<HH", data, 8), (24, 5))
                table, records, cmap = struct.unpack_from("<III", data, 28)
                flag, = struct.unpack_from("<H", data, 28 + 18)
                self.assertEqual(flag >> 9, 4)
                start, _, _, points, _, count = struct.unpack_from("<IHHIIH", data, cmap - base)
                codes = struct.unpack_from(f"<{count}H", data, points - base)
                self.assertEqual(set(chr(start + c) for c in codes), set("模式抗重放隐藏"))
                self.assertTrue(base < records < table < base + len(data))
                ink = {digit for value in data[table - base:] for digit in (value >> 4, value & 15)}
                self.assertGreater(len(ink), 8)

    def test_group_faces(self):
        for name in ("it32_wz", *("it30pro" + m for m in "scnfol")):
            with self.subTest(model=name):
                spec = load(name).SPEC
                ext = spec.ext
                wz = name == "it32_wz"
                raw = bytearray(b"\xff" * spec.payload_size)
                faces = [(it_display.WZ_RX if wz else it_display.RX, ext.grp_font_orig_va, 20, "0123456789")]
                if not wz:
                    faces.append((it_display.TX, ext.grp_font_orig_va + 0x6E8, 25, "0123456789F"))
                for _, original, cap, _ in faces:
                    struct.pack_into("<IIHH", raw, original - cm.BASE, ext.lv_get_glyph_dsc_fmt_va | 1,
                                     ext.lv_get_bitmap_fmt_va | 1, cap, 0)
                patches = it_display.patches(spec, raw, cm.BASE, tx=not wz, gr=not wz)
                data = {cm.BASE + offset: blob for offset, _, blob, _ in patches}
                self.assertEqual(struct.unpack("<I", data[ext.grp_font_lit_va])[0], faces[0][0])
                for address, original, cap, chars in faces:
                    font = data[address]
                    self.assertEqual(struct.unpack_from("<I", font, 20)[0], original)
                    start, _, _, points, _, count = struct.unpack_from("<IHHIIH", font, 52)
                    codes = struct.unpack_from(f"<{count}H", font, points - address)
                    self.assertEqual("".join(chr(start + c) for c in codes), chars)
                    stride = 16 if wz else 8
                    self.assertEqual(points - address, 72 + (count + 1) * stride)
                    for i in range(1, count + 1):
                        record = struct.unpack_from("<IIHHhh" if wz else "<IBBbb", font, 72 + i * stride)
                        self.assertEqual((record[-3], record[-1]), (cap, 0))
                if wz:
                    self.assertEqual(len(data), 2)
                else:
                    self.assertIn(it_display.CARD, data)
                    self.assertIn(it_display.ACTIONS, data)
                raw[ext.grp_font_orig_va - cm.BASE] ^= 1
                with self.assertRaisesRegex(ValueError, "native RX"):
                    it_display.patches(spec, raw, cm.BASE, tx=False, gr=False)
        self.assertEqual({chr(row[0]) for row in touch_glyphs.PRESET_TITLE}, set("预设"))


class _Display:
    """Both builds use a 320 x 172 RGB565 panel."""

    def __init__(self, image, spec):
        self.ext = ext = spec.ext
        self.wz = wz = spec.device_id == "it32_wz"
        self.uc, _, _ = cm._make_uc(image[:spec.payload_size])
        self.uc.mem_map(0x10000000, 0x10000)
        self.sp = self.word(cm.BASE)
        self.delta = 0x1C4 if wz else 0  # LVGL code moves together in the WZ image.
        self.display = 0x2000103C if wz else 0x20001030
        self.call(self.word(ext.reset_main_lit_va), end=0x0800C26C)  # scatter load
        for fn in (0x08049CD8, 0x08050320, 0x08050374):  # LVGL, screen, inputs
            self.lv(fn)
        self.uc.mem_write(0x20000118, b"\1")  # acknowledge flush, skip physical display
        self.uc.mem_write(self.display + 1, b"\0")
        self.uc.mem_write(0x200000BC, b"\2")

    def show(self, scene, constructor, screen):
        wz = self.wz
        self.uc.mem_write(0x20000BE4 if wz else 0x20000BE3, bytes([scene]))
        # Run theme setup, stopping before the boot screen.
        self.call(0x080576A0 if wz else 0x080574AC, end=0x080576F2 if wz else 0x080574FE)
        self.call(constructor, limit=60_000_000 if scene == 1 else 10_000_000)
        self.screen = self.word(screen)
        self.lv(0x0804305C, self.screen)
        self.lv(0x0805005C, self.screen)
        self.animation = self.word(self.display + 0xE0)
        driver = self.word(self.word(self.display + 0x1C))
        self.timer = self.word(driver + 0x14)
        read = self.word(driver + 4) & ~1
        self.uc.hook_add(UC_HOOK_CODE, self.touch, begin=read, end=read)

    def word(self, addr):
        return int.from_bytes(self.uc.mem_read(addr, 4), "little")

    def call(self, addr, *args, end=0x080FF000, limit=10_000_000):
        uc = self.uc
        uc.reg_write(UC_ARM_REG_SP, self.sp)
        uc.reg_write(UC_ARM_REG_LR, 0x080FF001)
        for i in range(4):
            uc.reg_write(UC_ARM_REG_R0 + i, args[i] if i < len(args) else 0)
        uc.emu_start(addr | 1, end, count=limit)
        if uc.reg_read(UC_ARM_REG_PC) != end:
            raise AssertionError(f"UI call at {addr:#x} did not return")
        return uc.reg_read(UC_ARM_REG_R0)

    def lv(self, addr, *args):
        return self.call(addr + self.delta, *args)

    def touch(self, uc, *_):
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), self.sample)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def tap(self, x, y=72):
        for pressed, ms in ((0, 20), (1, 40), (1, 40), (0, 40), (0, 80), (0, 180), (0, 180)):
            self.sample = struct.pack("<hh10xBB", x, y, pressed, 0)
            self.lv(0x08053410, ms)
            self.lv(0x08049588, self.timer)
            self.lv(0x08034A08, self.animation)
            self.lv(0x0805005C, self.screen)

    def frame(self):
        display = self.lv(0x08042F54)
        self.lv(0x08032234, self.word(display + 4))
        area = struct.unpack("<4h", self.uc.mem_read(self.display + 12, 8))
        if area != (0, 0, 319, 171):
            raise AssertionError(f"incomplete LCD refresh {area}")
        data = self.uc.mem_read(self.word(self.display + 4), 320 * 172 * 2)
        return memoryview(data).cast("H")


class _Settings(_Display):
    def __init__(self, image, spec, language):
        super().__init__(image, spec)
        ext = self.ext
        order = (0xD0, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xDD, 0xD8, 0xD9, 0xDA)
        for i, slot in enumerate(order):
            self.uc.mem_write(0x20000000 + slot, bytes([i]))
        self.uc.mem_write(ext.car_cnt_ram, bytes([len(order)]))
        self.uc.mem_write(ext.cur_setting_ram, bytes([len(order)]))
        self.uc.mem_write(ext.car_title_settings_ram + order.index(0xD8), bytes([language]))
        # Standard includes the TTL tile added by the baseline.
        self.show(3, 0x0805D560 if self.wz else 0x08096000, 0x20000C30)


class _Main(_Display):
    def __init__(self, image, spec, scene=2, mode=0, group="A", status=0):
        super().__init__(image, spec)
        self.uc.mem_map(0x40020000, 0x1000)  # GPIO writes in standard TX Multi
        self.uc.mem_write(spec.rf_state_addr, bytes([(0, 3, 4)[scene], 31, int(group, 16)]))
        self.uc.mem_write(self.ext.rx_grp_ram, bytes(["ABCDEF0123456789".index(group)]))
        self.uc.mem_write(self.ext.mode_ram, bytes([mode]))
        self.uc.mem_write(0x20000109, b"\1")
        self.uc.mem_write(cm.EXT_RAM_KEY_MODE, bytes([status]))
        self.uc.mem_write(cm.EXT_RAM_ATK_ALARM, bytes([status == 3]))
        # Native local, master and receiver constructors. Their status
        # calls are pinned separately for each build.
        entry = self.ext.sbar_callers[scene] - (0x64, 0x96, 0x56)[scene]
        self.show(scene, entry, (0x20000C28, 0x20000C54, 0x20000C58)[scene])

    def pixels(self):
        return Image.frombytes("RGB", (320, 172), bytes(self.frame()), "raw", "BGR;16")

    def label(self, slot):
        obj = self.word(slot)
        return cm._read_cstr(self.uc, self.word(obj + 0x24)), struct.unpack("<4h", self.uc.mem_read(obj + 20, 8))


class MainDisplayTest(unittest.TestCase):
    def images(self, name):
        mod = load(name)
        path = Path(common.resolve_repo_path(mod.DEVICE["image"]))
        if not path.is_file():
            self.skipTest(f"{name} local image unavailable")
        stock = path.read_bytes()
        return mod.SPEC, stock, mod.apply(stock, 0x5261, options={})[0]

    def test_receiver_badges(self):
        for name in ("it32", "it32_wz"):
            spec, stock, patched = self.images(name)
            badges = set()
            for group in "ABCDEF0123456789":
                with self.subTest(model=name, group=group):
                    box = (20, 35, 46, 61)
                    tile = _Main(patched, spec, group=group).pixels().crop(box)
                    bg = Image.new("RGB", tile.size, tile.getpixel((0, 0)))
                    ink = ImageChops.difference(tile, bg).getbbox()
                    self.assertIsNotNone(ink)
                    self.assertEqual(ink[1::2], (3, 23))
                    self.assertLessEqual(abs(ink[0] + ink[2] - 26), 2)
                    badges.add(tile.tobytes())
                    if group in "ABC":
                        native = _Main(stock, spec, group=group).pixels().crop(box)
                        self.assertEqual(native.tobytes(), tile.tobytes())
            self.assertEqual(len(badges), 16)

    def test_status_bar(self):
        for name in ("it32", "it32_wz"):
            spec, _, patched = self.images(name)
            for scene in (0, 1, 2):
                for mode, status in ((0, 1), (1, 2), (2, 0), (2, 3)):
                    with self.subTest(model=name, scene=scene, mode=mode, status=status):
                        ui = _Main(patched, spec, scene, mode, status=status)
                        frame = ui.pixels()
                        text, key = ui.label(cm.EXT_RAM_TKEY_LBL)
                        label, power = ui.label(cm.EXT_RAM_TMODE_LBL)
                        self.assertEqual(text, ("STD", "KEY", "AR", "ATK")[status])
                        self.assertEqual(label, ("TTL", "M", "MULTI")[mode])
                        self.assertTrue(99 < key[0] < key[2] < power[0] < power[2] < 258)
                        if name == "it32" and scene != 1:
                            self.assertTrue(key[2] < 132 and power[0] > 180)
                            self.assertIsNotNone(frame.crop((132, 0, 181, 24)).getbbox())


class SettingsDisplayTest(unittest.TestCase):
    def assert_panel(self, ui, name, title):
        pixels = ui.frame()
        tile = [pixels[y * 320 + x] for y in range(40, 104) for x in range(128, 192)]
        self.assertGreater(tile.count({"KEY": 0xCC40, "OPT": 0x1BCB}[name]), 3000)
        self.assertGreater(tile.count(0xFFFF), 10)  # white text, not a blank colored button
        label = ui.word(ui.ext.car_title_ui_ram)
        self.assertEqual(cm._read_cstr(ui.uc, ui.word(label + 0x24)), title)
        left, top, right, bottom = struct.unpack("<4h", ui.uc.mem_read(label + 0x14, 8))
        self.assertTrue(0 < left < right < 319 and 104 < top < bottom < 172)
        self.assertGreater(sum(bool(c) for c in pixels[124 * 320:]), 150)

    def check_model(self, name):
        mod = load(name)
        path = Path(common.resolve_repo_path(mod.DEVICE["image"]))
        if not path.is_file():
            self.skipTest(f"{name} local image unavailable")
        image, _ = mod.apply(path.read_bytes(), 0x5261, options={"anti_replay": True})
        for lang in (0, 1):
            with self.subTest(language=lang):
                ui = _Settings(image, mod.SPEC, lang)
                ui.uc.mem_write(mod.SPEC.rf_state_addr, b"\x03")
                ui.uc.mem_write(mode_host.RAM, b"\x01")
                self.assert_panel(ui, "KEY", "KEY: OFF" if lang else "KEY模式: 关")
                ui.tap(160)
                self.assertEqual(ui.uc.mem_read(mode_host.RAM + 1, 1)[0], 2)
                ui.tap(160)
                self.assertEqual(ui.uc.mem_read(mode_host.RAM + 1, 1)[0], 3)
                self.assert_panel(ui, "KEY", "KEY: AR-ON" if lang else "KEY模式: 抗重放")
                ui.tap(278)
                self.assert_panel(ui, "OPT", "Hide Opt: OFF" if lang else "隐藏光控: 关")
                ui.tap(160)
                self.assert_panel(ui, "OPT", "Hide Opt: ON" if lang else "隐藏光控: 开")
                ui.tap(42)
                self.assert_panel(ui, "KEY", "KEY: AR-ON" if lang else "KEY模式: 抗重放")

    def test_standard(self):
        self.check_model("it32")

    def test_wz(self):
        self.check_model("it32_wz")


if __name__ == "__main__":
    unittest.main()
