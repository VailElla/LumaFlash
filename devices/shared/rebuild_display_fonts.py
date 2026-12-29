"""Build iT and X3 LCD glyphs using the project's pinned Noto Sans SC variable font."""

import argparse
import hashlib
import textwrap
from pathlib import Path

from PIL import Image, ImageFont

MODULE = Path(__file__).resolve().parents[2] / "keypatch/families/touch_glyphs.py"
SHA256 = "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da"
# The native faces contain A-E and A-F respectively. Match *ink* height,
# not the line height of the menu or numeric fonts.
FACES = {
    # size, weight, characters, cap height (Latin only), bits per pixel
    "IT_TX": (33, 700, "0123456789F", 25, 4),
    "IT_RX": (27, 550, "0123456789", 20, 4),
    "IT_MENU": (22, 400, "模式抗重放隐藏", 0, 4),
    "IT30_COMPACT_TTL": (22, 400, "·准原发增射强接收标", 0, 4),
    "IT30_COMPACT_TTL_ICON": (15, 450, "发射接收", 0, 4),
    "AD100II_TTL_RX": (20, 420, "接收", 0, 4),
    "IT32_TTL": (15, 400, "接收发射标准增强原版协议", 0, 2),
    "WZ_TTL_VALUES": (16, 400, "标准增强原版协议", 0, 4),
    "PRESET_TITLE": (28, 500, "预设", 0, 4),
    "IT_ACTIONS": (20, 450, "储存覆盖删除失败空槽取消确认应用已成功", 0, 4),
    "X3_ACTIONS": (24, 450, "保存读取删除空", 0, 2),
}


def generate(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"Expected NotoSansSC[wght].ttf, SHA256 {SHA256}")
    rows = [
        '"""LCD glyphs from devices/shared/rebuild_display_fonts.py.',
        "",
        "Noto Sans SC, Copyright 2014-2021 Adobe. SIL OFL 1.1, see OFL-NotoSansSC.txt.",
        '"""',
    ]
    for name, (size, weight, chars, cap, bpp) in FACES.items():
        font = ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.BASIC)
        font.set_variation_by_axes([weight])
        rows.extend(["", f"# {size}px, {bpp} bpp  {chars}", name + " = ("])
        for ch in sorted(set(chars)):
            mask, (left, top) = font.getmask2(ch, mode="L", anchor="ls")
            if name == "IT32_TTL":
                # The two small native font banks cannot store unused
                # near-transparent border pixels. Quantize before cropping.
                mask = Image.frombytes("L", mask.size, bytes(mask)).point(
                    [(value * 3 + 127) // 255 * 85 for value in range(256)]
                )
            box = mask.getbbox()
            if not box:
                raise ValueError(f"Missing {ch}")
            mask = mask.crop(box)
            w, h = mask.size
            advance = round(font.getlength(ch))
            x, y = left + box[0], -top - box[3]
            if name == "IT32_TTL":
                advance = 17
                x = (advance - w + 1) // 2
            if cap:
                if h != cap or y:
                    raise ValueError(f"Wrong cap height or baseline for {ch}: {h}, {y}")
                x = (advance - w + 1) // 2
            # LVGL aligns each packed glyph at a byte boundary, not each row.
            levels = (1 << bpp) - 1
            levels_data = mask.tobytes() if name == "IT32_TTL" else mask
            bits = "".join(f"{(v * levels + 127) // 255:0{bpp}b}" for v in levels_data)
            bits += "0" * (-len(bits) % 8)
            packed = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
            rows.append(f'    (ord("{ch}"), {advance * 16}, {w}, {h}, {x}, {y}, bytes.fromhex(')
            rows.extend(f'        "{chunk}"' for chunk in textwrap.wrap(packed.hex(), 96))
            rows.append("    )),")
        rows.append(")")
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = generate(args.font)
    if args.write:
        MODULE.write_text(result, encoding="utf-8", newline="\n")
    elif MODULE.read_text(encoding="utf-8") != result:
        raise SystemExit("iT and X3 display glyphs differ")
    print("iT and X3 display glyphs verified")
