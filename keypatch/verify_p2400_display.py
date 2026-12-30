"""Composite the P2400 C.Fn screen in controller order, including the final page flip.

The external bitmap ROM is not part of the application. Simulate its sprites
using the manual's menu order and our build font. KEY and AR are pixel writes
from the running firmware, never replacement text. Set P2400_SCREENS to save PNGs.
"""
from functools import lru_cache
import os
from pathlib import Path
import unittest

from PIL import Image, ImageDraw, ImageFont

import common
from devices import load
from verify_strobe_link import build

# (source page, x, y) in the display controller's atlas. Only this menu page.
TEXT = {
    (4, 279, 1): "MENU", (4, 125, 13): "Ver.",
    (4, 240, 96): "菜单", (4, 211, 96): "版本",
    # Ten digit sources in the controller table at 0x08016C90.
    **{(4, x, 61): str(i) for i, x in enumerate((243, 312, 305, 297, 289, 281, 274, 266, 258, 250))},
    (4, 271, 73): "RECYC", (4, 119, 1): "LE",
    (4, 202, 61): "LANG", (4, 153, 61): "UAGE",
    (4, 271, 49): "RESET", (4, 42, 61): "TIMES",
    (4, 165, 124): "回电", (4, 293, 138): "语言",
    (4, 137, 124): "重置", (4, 109, 124): "次序",
    (7, 273, 64): "OFF", (7, 232, 64): "ON",
    (7, 273, 1): "关", (7, 298, 2): "开",
}
SIZE = (320, 240)
PRESENT = (5, 0, 0, 0, 0, 0, *SIZE)


@lru_cache(None)
def sprite(source, w, h):
    tile = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(tile)
    if source in TEXT:
        path = common.resolve_repo_path("fonts/NotoSansSC.ttf")
        if not Path(path).is_file():
            raise unittest.SkipTest("Missing display build font")
        font = ImageFont.truetype(path, 40)
        label = TEXT[source]
        x, y, right, bottom = font.getbbox(label)
        mask = Image.new("L", (right - x, bottom - y))
        ImageDraw.Draw(mask).text((-x, -y), label, font=font, fill=255)
        tile.paste("white", (0, 0, w, h), mask.resize((w, h), Image.Resampling.LANCZOS))
    elif source == (4, 3, 41):
        draw.polygon([(0, 0), (w - 1, h // 2), (0, h - 1)], fill="orange")
    elif source == (3, 288, 64):
        draw.ellipse((0, 0, w - 1, h - 1), fill="gray")
    elif source in {(4, 17, 45), (1, 315, 231)}:
        tile.paste("white", (0, 0, w, h))
    elif source in {(4, 10, 238), (4, 0, 49), (4, 169, 237)}:
        tile.paste("#606060", (0, 0, w, h))
    else:
        raise ValueError(f"Unknown external sprite {source}")
    return tile


def render(language, edit, mode):
    model = load("p2400")
    commands = []
    model._trace_tft_calls(
        build("p2400", True), 0x0800E62C, skip_ver=False, on_draw=commands.append,
        ram_init={0x20000110: b"\x01", 0x200001EA: b"\x14", 0x200001E9: bytes([edit]),
                  0x2000183D: bytes([language]), model._KEY_FLAG_ADDR: bytes([mode])},
    )
    if commands[0] != (5, 0, 0, *SIZE, 0) or commands.pop() != PRESENT:
        raise ValueError("Missing full clear or presentation")
    frame = Image.new("RGB", SIZE)
    for command in commands:
        fill = len(command) == 6
        page, x, y, w, h = command[:5] if fill else command[3:]
        if page != 5 or not (0 <= x < x + w <= SIZE[0] and 0 <= y < y + h <= SIZE[1]):
            raise ValueError(f"Invalid TFT window {command}")
        # The controller counts columns from the right edge.
        left = SIZE[0] - x - w
        if fill:
            color = {0: "black", 0xFFFF: "white"}[command[-1]]
            frame.paste(color, (left, y, left + w, y + h))
        else:
            frame.paste(sprite(command[:3], w, h), (left, y))
    return frame


class Menu(unittest.TestCase):
    def test_full_page(self):
        output = os.getenv("P2400_SCREENS")
        if output:
            Path(output).mkdir(parents=True, exist_ok=True)
        for language in range(2):
            for edit in range(2):
                for mode in range(3):
                    with self.subTest(language=language, edit=edit, mode=mode):
                        frame = render(language, edit, mode)
                        if output:
                            frame.save(Path(output) / f"menu-{language}-{edit}-{mode}.png")
                        # Native white 2x2 cells. Check the visible extents too,
                        # so a shift into a border or option fails the replay.
                        for box, bounds, count in [
                            ((28, 130, 158, 152), (10, 5, 48, 19), 42),
                            ((200, 155, 300, 180), (23, 4, 47, 18), 36),
                        ]:
                            ink = frame.crop(box)
                            self.assertEqual(ink.getbbox(), bounds)
                            self.assertEqual(ink.getchannel("R").histogram()[255], count * 4)
                        for row in range(3):
                            y = 85 + row * 34
                            mark = frame.crop((170, y, 191, y + 17))
                            self.assertEqual(mark.getbbox() is not None, row == mode)
                            if row == mode:
                                self.assertEqual(mark.getbbox(), (6, 0, 16, 17) if edit else (3, 5, 11, 13))
                            self.assertIsNotNone(frame.crop((200, y, 300, y + 28)).getbbox())


if __name__ == "__main__":
    unittest.main()
