"""Repack uncompressed LVGL glyphs without changing a pixel or a metric.

The objects, the cmap, the bitmap base and the descriptor table stay in
place. LVGL resolves each 4 bpp bitmap independently. Equal byte strings
can overlap. In particular, a run of FF in U+E697 is visible ink, not
erased space. Move all 18 icons away from the existing AD200 extension.
"""

from __future__ import annotations

import struct
from typing import NamedTuple

BASE = 0x0800C000
INDEX = 0xFFFFF


class Face(NamedTuple):
    bitmap: int
    records: int
    count: int
    fmt: int


FACES = {
    "ad200proii_mask": Face(0x08067E98, 0x08069F78, 18, 0x0806A024),
    "ad300proii": Face(0x0804A874, 0x08052280, 209, 0x08053280),
    "ad400proii": Face(0x08069AFC, 0x08071508, 209, 0x08072508),
    "ad600proii": Face(0x0804AA1C, 0x08052428, 209, 0x08053428),
}

# The fill segments of the indicator repeat. This order shares the full
# repeated rows; 14 is a byte-for-byte duplicate of 2.
ICON_ORDER = (0, 17, 7, 1, 2, 10, 9, 11, 8, 12, 4, 13, 3, 15, 5, 16, 6, 14)
ICON_END = 0x08068538
AD200_MENU = Face(0x08043160, 0x080492DC, 155, 0x080499D8)
# Pair the longest repeated suffix/prefix first (ascending indices on ties).
# Store the fixed order for this one face, without a search in every build.
MENU_ORDER = (
    0, 1, 5, 7, 2, 3, 12, 9, 8, 10, 11, 13, 14, 34, 51, 15, 17, 42,
    19, 44, 60, 103, 96, 20, 21, 61, 23, 24, 26, 27, 28, 29, 31, 72, 97, 127,
    136, 132, 138, 33, 35, 22, 46, 82, 143, 107, 99, 124, 94, 95, 118, 36, 56, 93,
    119, 123, 152, 37, 16, 38, 30, 18, 4, 6, 39, 40, 25, 47, 84, 81, 75, 41,
    43, 58, 45, 49, 50, 52, 53, 54, 55, 57, 68, 69, 77, 88, 59, 32, 48, 86,
    110, 146, 116, 104, 92, 78, 111, 105, 79, 73, 108, 117, 109, 121, 125, 122, 137, 141,
    134, 62, 63, 71, 98, 144, 114, 89, 112, 64, 106, 102, 153, 133, 131, 65, 66, 76,
    100, 145, 115, 91, 74, 83, 67, 85, 87, 120, 113, 80, 70, 90, 130, 139, 147, 126,
    148, 149, 128, 151, 154, 135, 101, 150, 129, 140, 142,
)
MENU_FREE = (0x08049150, AD200_MENU.records)


def read(image, face):
    bitmap, records = struct.unpack_from("<II", image, face.fmt - BASE)
    flags, = struct.unpack_from("<H", image, face.fmt - BASE + 18)
    if (bitmap, records, (flags & ~0x2000) >> 9) != (face.bitmap, face.records, 4):
        raise ValueError("Unexpected LVGL layout or compression")
    result = []
    for i in range(1, face.count + 1):
        word, w, h, x, y = struct.unpack_from("<IBBbb", image, records - BASE + i * 8)
        start = bitmap + (word & INDEX)
        end = start + (w * h + 1) // 2
        if end > records:
            raise ValueError("Glyph crosses descriptor array")
        result.append((word >> 20, w, h, x, y, image[start - BASE:end - BASE]))
    return result


def pack(glyphs, order):
    data = bytearray()
    offsets = [None] * len(glyphs)
    for i in order:
        pixels = glyphs[i][-1]
        offset = data.find(pixels)
        if offset < 0:
            shared = min(len(pixels), len(data))
            while shared and not data.endswith(pixels[:shared]):
                shared -= 1
            offset = len(data) - shared
            data.extend(pixels[shared:])
        offsets[i] = offset
    if any(x is None for x in offsets):
        raise ValueError("Incomplete glyph order")
    return bytes(data), offsets


def arrange(device, image):
    return _arrange(image, FACES[device], device == "ad200proii_mask")


def ad200(image):
    _, icons = arrange("ad200proii_mask", image)
    gap, labels = _arrange(image, AD200_MENU, False)
    if gap != MENU_FREE:
        raise ValueError("Unexpected AD200 menu bank size")
    return icons + labels


def _arrange(image, face, icons):
    glyphs = read(image, face)
    if icons:
        order = ICON_ORDER
    elif face == AD200_MENU:
        order = MENU_ORDER
    else:
        # AD300/400/600 share one 209-glyph face. Put matching bitmap
        # prefixes after their suffixes to free space for the RX glyphs.
        order = list(range(len(glyphs)))
        for left, right in ((38, 44), (81, 68), (154, 112), (131, 169), (115, 167),
                            (100, 153), (27, 12), (162, 97), (188, 171)):
            order.remove(right)
            order.insert(order.index(left) + 1, right)
    pixels, offsets = pack(glyphs, order)
    address = face.records - len(pixels) if icons else face.bitmap
    if icons:
        free = (0x080682C8, ICON_END)
        if address < free[1]:
            raise ValueError("AD200 icons overlap code")
    else:
        free = ((address + len(pixels) + 3) & ~3, face.records)
        if free[0] >= free[1]:
            raise ValueError("No space left after labels")
    records = bytearray()
    for (advance, w, h, x, y, _), offset in zip(glyphs, offsets, strict=True):
        word = (advance << 20) | (address - face.bitmap + offset)
        records.extend(struct.pack("<IBBbb", word, w, h, x, y))
    entries = [(address, pixels, "LVGL shared 4 bpp bitmap ranges"),
               (face.records + 8, bytes(records), "LVGL per-glyph bitmap offsets")]
    return free, entries


# Hand-drawn 13 px masks. The bitmaps, descriptors and cmap fit
# the AD200's 240-byte allowance. Keep the native 22 px advance and centre
# the ink on the same baseline. Each row is packed MSB first without padding.
_MENU_MASKS = {
    "增": (
        "..#...#....#.",
        "..#....#..#..",
        "..#..########",
        "..#..#..#...#",
        "####.##.#.#.#",
        "..#..#..#...#",
        "..#..########",
        "..#..........",
        "..##..######.",
        ".##...#....#.",
        "#.....######.",
        "......#....#.",
        "......######.",
    ),
    "强": (
        "####..######.",
        "...#..#....#.",
        "...#..#....#.",
        "####..######.",
        "#.......#....",
        "#....########",
        "####.#..#...#",
        "...#.#..#...#",
        "...#.########",
        "...#....#....",
        "...#....#..#.",
        "...#.#######.",
        ".##.........#",
    ),
    "抗": (
        "..#....#.....",
        "..#.....#....",
        "####.########",
        "..#..........",
        "..#...#####..",
        "..##..#...#..",
        ".##...#...#..",
        "#.#...#...#..",
        "..#...#...#..",
        "..#...#...#.#",
        "..#..#....#.#",
        ".##.#......##",
    ),
    "放": (
        "..#.....#....",
        "...#....#....",
        "######..#....",
        "..#....######",
        "..#....#...#.",
        "..####.#...#.",
        "..#..##.#..#.",
        "..#..#..#.#..",
        "..#..#..#.#..",
        ".#...#...#...",
        ".#...#..#.#..",
        "#....#.#...#.",
        "...##.#.....#",
    ),
    "重": (
        ".........##..",
        "..#######....",
        "#############",
        "..#########..",
        "..#...#...#..",
        "..#########..",
        "..#...#...#..",
        "..#########..",
        "......#......",
        ".###########.",
        "......#......",
        "#############",
    ),
}


def menu_glyphs(chars):
    for ch in sorted(chars):
        rows = _MENU_MASKS[ch]
        assert all(len(row) == 13 for row in rows)
        bits = "".join(rows).replace(".", "0").replace("#", "1")
        data = (int(bits, 2) << (-len(bits) % 8)).to_bytes((len(bits) + 7) // 8, "big")
        yield ord(ch), 352, 13, len(rows), 4, 1, data
