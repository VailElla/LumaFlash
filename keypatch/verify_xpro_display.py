"""Compare all LCD bytes against the same XPro-C without the extra pages.

Both builds retain their original version, power extensions, radio options,
battery, KEY, camera preparation and native font. Only the repeated drawing
routines differ. Exercise both the selected and unselected LCD backgrounds.
"""
from functools import lru_cache
from itertools import product
import random
import unittest
from unittest.mock import patch

from devices import load
from dfuse import unpack_dfu
from families import xpro_pages
from families.xpro_pages_code import C_SYMBOLS
from verify_xpro_panel import Bench, R, SP, _original

DEVICE = "xproc"


@lru_cache(maxsize=2)
def previous(extensions):
    boards = {k: v for k, v in xpro_pages.BOARDS.items() if k != DEVICE}
    with patch.dict(xpro_pages.BOARDS, boards, clear=True):
        out, _ = load(DEVICE).apply(_original(DEVICE), 0x6523, options={
            "unlock_1024": extensions, "overdrive_11": extensions,
        })
    return unpack_dfu(out, verify_crc=True)["payload"]


class Display(unittest.TestCase):
    def setUp(self):
        self.before, self.after = Bench(DEVICE), Bench(DEVICE)
        self.before.uc.mem_write(xpro_pages.BASE, previous(True))
        self.rand = random.Random(3328)
        self.ram = bytearray(0x1100)

    def background(self):
        self.ram[0x298:0x298+2592] = self.rand.randbytes(2592)

    def compare(self, site, *args, target=None, context=None):
        out = []
        for board, fn in ((self.before, site), (self.after, target or site)):
            board.uc.mem_write(R, bytes(self.ram))
            board.call(fn, *args)
            self.assertEqual(board.uc.reg_read(SP), board.stack)
            # Compare the live settings and group map alongside the entire
            # 144 x 18 framebuffer. Scratch stack bytes are not persistent.
            out.append(bytes(board.uc.mem_read(R, len(self.ram))))
        if out[0] != out[1]:
            diffs = [(i, x, y) for i, (x, y) in enumerate(zip(*out)) if x != y]
            self.fail(f"{site:#x} {context or args}: {len(diffs)} differences, first {diffs[:4]}")

    def test_all_menu_values_and_edit_highlights(self):
        for item, maximum in enumerate((1, 1, 5, 2, 1, 1, 6, 2, 1, 99, 3, 2)):
            self.ram[0xCF8:0xD04] = bytes(12)
            for value, edit, held in product(range(maximum+1), range(2), range(2)):
                self.background()
                self.ram[0xCF8+item] = value
                self.ram[0x39:0x3B] = bytes([edit, item])
                self.ram[0x8E] = held
                self.compare(0x3B58, context=(item, value, edit, held))

    def test_rows_and_wrapped_group_window(self):
        for entry in (0x662C, 0x68A0):
            starts = (10,) if entry == 0x662C else (0, 10, 12, 14, 15)
            for first, selected, zoom, wide, bulb, phase in product(
                starts, (0, 1, 3, 4, 255), range(2), range(2), range(2), range(3)
            ):
                self.background()
                self.ram[0x2E] = first
                self.ram[0x2F] = 255 if selected == 255 else (first+selected)%16
                self.ram[0x2A] = zoom
                self.ram[0xCFD] = wide
                self.ram[0x31] = bulb
                for i in range(16):
                    self.ram[0x51+i] = self.rand.choice([0, 24, 35, 50, 70, 85, 105, 200])
                    self.ram[0xCB8+i] = (i+phase)%3
                    self.ram[0xCC8+i] = self.rand.choice([0, 3, 7, 10, 33, 37, 63, 70, 80, 100, 254])
                    self.ram[0xCE8+i] = self.rand.choice([0, 3, 5, 8, 16, 24, 248, 240])
                    self.ram[0xD04+i] = self.rand.randrange(2)
                    self.ram[0xD14+i] = self.rand.randrange(2)
                self.compare(entry, context=(first, selected, zoom, wide, bulb, phase))

    def test_single_group(self):
        for mode, first, zoom, wide, bulb, focus in product(
            range(3), (0, 10, 15), (0, 24, 85, 100, 105, 200), range(2), range(2), (1, 8, 24)
        ):
            self.background()
            self.ram[0x2E], self.ram[0x37], self.ram[0x31] = first, focus, bulb
            self.ram[0xCFD] = wide
            self.ram[0xD14+first] = self.rand.randrange(2)
            self.ram[0xCB8+first] = mode
            self.ram[0xCC8+first] = self.rand.choice([0, 20, 23, 37, 70, 80, 100, 254])
            self.ram[0xCE8+first] = self.rand.randrange(256)
            self.ram[0x51+first] = zoom
            self.compare(0x7058, target=C_SYMBOLS["single_group"], context=(first, mode, zoom, focus))

    def test_compensation_zoom_and_multi(self):
        for value, odd in product(range(256), (0, 1)):
            self.background()
            self.compare(0x54E4, 14, 50, value, odd, target=C_SYMBOLS["compensation"])
            self.compare(0x5CA0, 14, 20, value, odd, target=C_SYMBOLS["zoom"])
        for value, sel in product(range(256), (3, 4, 5)):
            self.background()
            self.ram[0x2B:0x2D] = bytes([value, 255-value])
            self.ram[0x37] = sel
            self.ram[0xCD8] = self.rand.choice([0, 20, 50, 70, 80, 90, 100])
            self.compare(0x7294, context=(value, sel))

    def test_restricted_build(self):
        self.before.uc.mem_write(xpro_pages.BASE, previous(False))
        raw, _ = load(DEVICE).apply(_original(DEVICE), 0x6523, options={
            "unlock_1024": False, "overdrive_11": False,
        })
        self.after.uc.mem_write(xpro_pages.BASE, unpack_dfu(raw, verify_crc=True)["payload"])
        for step, focus, power in product(range(6), (3, 4, 24), (0, 3, 10, 60, 70, 80)):
            self.background()
            self.ram[0xCFA], self.ram[0x37], self.ram[0xCD8] = step, focus, power
            self.ram[0x39:0x3B] = b"\1\2"
            self.compare(0x3B58)
            self.compare(0x7294)

    def test_status_icons_and_fill(self):
        for value in (0, 1, 85, 128, 255):
            self.background()
            self.compare(0x52E0, value)
        for addr, name, count in (
            (0x6368, "radio_icon", 2), (0x63A8, "battery_icon", 4), (0x63E8, "speaker", 1),
            (0x6424, "status_icon", 1), (0x6460, "footer_icon", 1), (0x64A0, "lamp_icon", 1),
            (0x64FC, "hot_icon", 1), (0x6538, "fast_icon", 1), (0x6574, "standby", 1),
        ):
            for i in range(count):
                self.background()
                self.compare(addr, 17, 12, i, target=C_SYMBOLS[name])


if __name__ == "__main__":
    unittest.main()
