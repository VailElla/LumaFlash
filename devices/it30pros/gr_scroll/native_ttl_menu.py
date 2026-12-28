"""Check the iT30 Pro's native TTL menu without Gr or physical hardware."""

import argparse
import hashlib
import sys
from pathlib import Path

from targets import DEVICES, hw, select_device

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "keypatch"))


def check_menu(image, tx):
    import settings
    from menu import Menu
    from families.it30pro_gr_hooks import RETAINED_CHOICES

    d = Menu(image)
    d.drain()
    d.switch(3)
    first = d.caption()
    titles = {}
    for _ in range(32):
        title = d.caption()
        if title.startswith("TTL "):
            titles[title] = d.rd(hw.menu_id, 1)
        d.turn(1)
        if d.caption() == first:
            break
    expected = {"TTL RX: Auto"}
    if tx:
        expected.add("TTL TX: Standard")
    assert titles.keys() == expected, titles

    def touch(title, after):
        tile = d.tile(titles[title])
        # First select via the real wheel; touch then activates the centered tile.
        for direction in (-1, 1):
            for _ in range(32):
                if d.caption() == title:
                    break
                d.turn(direction)
        assert d.caption() == title
        left, top, right, bottom = d.rect(tile)
        d.press((left + right) // 2, (top + bottom) // 2)
        d.settle()
        assert d.caption() == after, d.caption()

    if tx:
        touch("TTL TX: Standard", "TTL TX: Linear")
    touch("TTL RX: Auto", "TTL RX: Standard only")
    chosen = bytes(d.u.mem_read(RETAINED_CHOICES, 4))
    assert chosen[0] == (24 if tx else 16)
    assert not d.frames, "The menu itself must not transmit a flash request"
    d.click()  # The physical SET action reaches the same native selector.
    assert d.caption() == "TTL RX: Auto"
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
            check_menu(image, tx)
            print(args.device, opts, "native menu, save/restart/reset passed", flush=True)


if __name__ == "__main__":
    main()
