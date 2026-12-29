"""Check the iT30 Pro's native TTL menu without Gr or physical hardware."""

import argparse
import hashlib
import sys
from pathlib import Path

from targets import DEVICES, hw, select_device

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "keypatch"))


def check_menu(image, tx, lang):
    import settings
    from PIL import Image, ImageChops
    from menu import CN, EN, LANG, Menu
    from families.it30pro_gr_hooks import RETAINED_CHOICES

    d = Menu(image)
    d.drain()
    d.byte(LANG, lang)
    d.switch(3)
    language = EN if lang else CN
    need = (language[3], language[4]) if tx else (language[4],)
    first = d.caption()
    titles = {}
    for _ in range(32):
        title = d.caption()
        if title.startswith("TTL "):
            titles[title] = d.rd(hw.menu_id, 1)
        d.turn(1)
        if d.caption() == first:
            break
    assert titles.keys() == {before for before, _ in need}, titles

    def fits():
        # Inspect the native RGB565-derived text, not a separately drawn label.
        _, top, _, bottom = d.rect(d.rd(hw.title))
        frame = d.save_png().crop((0, top, 320, bottom + 1))
        ink = ImageChops.difference(frame, Image.new("RGB", frame.size, frame.getpixel((0, 0))))
        bounds = ink.getbbox()
        assert bounds and 40 <= bounds[0] < bounds[2] <= 280 and 20 <= bounds[3] - bounds[1] <= 24, bounds

    def touch(title, after):
        tile = d.tile(titles[title])
        # First select via the real wheel; touch then activates the centered tile.
        for direction in (-1, 1):
            for _ in range(32):
                if d.caption() == title:
                    break
                d.turn(direction)
        assert d.caption() == title
        if not lang:
            fits()
        left, top, right, bottom = d.rect(tile)
        d.press((left + right) // 2, (top + bottom) // 2)
        d.settle()
        assert d.caption() == after, d.caption()
        if not lang:
            fits()

    for before, after in need:
        touch(before, after)
    chosen = bytes(d.u.mem_read(RETAINED_CHOICES, 4))
    assert chosen[0] == (24 if tx else 16)
    assert not d.frames, "The menu itself must not transmit a flash request"
    d.click()  # The physical SET action reaches the same native selector.
    assert d.caption() == language[4][0]
    assert d.u.mem_read(RETAINED_CHOICES, 1)[0] == (8 if tx else 0)

    # Reuse the existing native record unchanged. Capture only the normal
    # menu selection, start from a fresh emulated board, and exercise reset.
    cpu = settings._cpu(image)
    settings._run(cpu, settings.FACTORY)
    cpu.mem_write(RETAINED_CHOICES, chosen)
    saved = settings._pack(cpu)
    settings._boot(cpu, saved)
    assert cpu.mem_read(RETAINED_CHOICES, 4) == chosen
    settings._run(cpu, settings.FACTORY)
    assert cpu.mem_read(RETAINED_CHOICES, 4) == bytes(4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=DEVICES, default="it30pros")
    parser.add_argument("--inputs", type=Path, default=ROOT)
    args = parser.parse_args()
    select_device(args.device)
    from devices import load

    device = load(args.device)
    stock = (args.inputs / device.DEVICE["image"]).read_bytes()
    assert hashlib.sha256(stock).hexdigest() == device.DEVICE["sha256"]
    for standalone in (False, True):
        for tx in (False, True):
            opts = {"tx_gr_scroll": False, "led_mgr": standalone, "native_ttl": tx}
            image, _ = device.apply(stock, 0xD798, options=opts)
            for lang in (0, 1):
                check_menu(image, tx, lang)
                print(args.device, opts, "EN" if lang else "ZH",
                      "native menu, save/restart/reset passed", flush=True)


if __name__ == "__main__":
    main()
