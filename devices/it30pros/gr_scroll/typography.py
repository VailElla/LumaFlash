"""Read the real RGB565 panel after native group changes and language switches."""

from PIL import Image, ImageChops

from controls import LIGHT
from lvgl import ENTRY, GROUPS, RADIO_GROUPS, TX_UI, Display, check
from menu import Menu
from presets import CLOSE, DELETE, SAVE, USE, Panel
from targets import hw


class PresetMenu(Panel, Menu):
    """Use the emulated preset journal and the native Settings page loader."""


def ink(tile):
    background = Image.new("RGB", tile.size, tile.getpixel((0, 0)))
    bounds = ImageChops.difference(tile, background).getbbox()
    check(bounds, "Blank LCD label")
    return bounds


def group_cell(d, slot, name, lamp=False):
    row = d.rd(TX_UI + 4 + slot * 4)
    top = d.rect(row)[1]
    check(30 <= top <= 101 and d.text(d.rd(TX_UI + 0x34 + slot * 4)) == name, f"Wrong row for {name}")
    frame = d.save_png()
    if lamp:
        # The bulb must be visible, as well as separate from the letter.
        bulb = frame.crop((14, top, 34, top + 17))
        check(ink(bulb)[3] >= 13, "Missing modelling lamp")
    # Include the two scan lines between lamp and group, not the stripe.
    tile = frame.crop((5, top + 17, 45, top + 48))
    left, y, right, bottom = ink(tile)
    check((y, bottom) == (2, 27) and abs(left + right - 40) <= 3,
          f"Misaligned TX {name}: {(left, y, right, bottom)}")
    return tile.tobytes(), frame.getpixel((24, top + 53))


def first_page(image):
    d = Display(image)
    cells = {}
    for slot, name in enumerate(hw.default_groups, hw.first):
        d.scroll(71 * min(slot, 2))
        cells[name] = group_cell(d, slot, name)
    return cells


def receiver(image, groups, output=None):
    d = Menu(image)
    d.u.mem_write(hw.role, b"\4")
    d.u.mem_write(hw.ui_role, b"\4")
    d.u.mem_write(hw.rx_mode, b"\1")
    d.u.mem_write(hw.rx_slot, bytes([hw.first]))
    d.u.mem_write(hw.wire, b"\x0a")
    d.switch(2)
    cells = {}
    for name in groups:
        d.u.mem_write(hw.wire, bytes([int(name, 16)]))
        d.update()
        frame = d.save_png()
        tile = frame.crop((20, 35, 46, 61))
        x, y, right, bottom = ink(tile)
        check((y, bottom) == (3, 23) and abs(x + right - 26) <= 2, f"Misaligned RX {name}")
        cells[name] = tile.tobytes()
        if output:
            frame.save(output / f"rx-{name}.png")
    check(len(set(cells.values())) == len(groups), "Reused RX badge")
    return cells


def paged_groups(image, output=None):
    d = Menu(image)
    bank = d.rd(ENTRY)
    x, y = d.center(bank)
    drawer = d.hit(40, 12)
    check(d.rect(drawer) == (0, -196, 319, 23), "Native drawer lost")
    d.check_routing()
    # An independent dialog on the top layer must still cover the bank.
    modal = d.call(hw.create, d.top)
    d.call(hw.size, modal, 320, 30)
    d.call(hw.align, modal, 1, 0, 0)
    d.layout()
    check(d.hit(x, y) == modal, "TX bank intercepted a dialog")
    d.call(hw.destroy, modal)
    d.layout()
    colors = {}
    for start in range(0, 16, hw.slots):
        names = (RADIO_GROUPS * 2)[start:start + hw.slots]
        check("".join(d.cards()) == names, f"Expected bank {names}")
        check(d.text(bank) == f"{names[0]}-{names[-1]}", f"Wrong bank title {names}")
        d.scroll(0)
        if output:
            d.save_png(output / f"bank-{names}.png")
        for slot, name in enumerate(names, hw.first):
            d.scroll(71 * min(slot, 2))
            _, color = group_cell(d, slot, name)
            check(colors.setdefault(name, color) == color, f"Unstable stripe for {name}")
        d.tap(bank)
    check("".join(d.cards()) == hw.default_groups, "Bank did not return to the first page")
    check(len(set(colors.values())) == 16, "Recycled bank kept a previous stripe")
    return colors


def verify_typography(stock, image, paged, output=None):
    if output:
        output.mkdir(exist_ok=True, parents=True)
    original = first_page(stock)
    check(first_page(image) == original, "Gr changed native group ink or position")
    check(first_page(paged) == original, "Banked layout changed native group ink or position")
    stock_rx = receiver(stock, "ABCDE")
    rx = receiver(image, RADIO_GROUPS, output)
    check(all(rx[g] == pixels for g, pixels in stock_rx.items()), "Native RX badge pixels changed")
    colors = paged_groups(paged, output)

    d = PresetMenu(image)
    d.select(GROUPS)
    d.snap()
    for name in GROUPS:
        slot, _ = d.named(name)
        _, color = group_cell(d, slot, name)
        check(colors[name] == color, f"{name} stripe differs between banked and Gr layouts")
    d.detail("A")
    d.key(LIGHT)
    d.back()
    slot, _ = d.named("A")
    group_cell(d, slot, "A", lamp=True)
    if output:
        d.save_png(output / "tx-lamp.png")
    d.drain()
    for lang in (0, 1):
        if lang:
            d.switch(3)
            d.u.mem_write(hw.language, b"\1")
            d.switch(1)
        d.scroll_bottom()
        title = d.hit(240, 132)
        check(d.text(title) == ("Preset" if lang else "预设"), "Stale preset language")
        frame = d.save_png()
        tile = frame.crop((170, 108, 312, 164))
        x, y, right, bottom = ink(tile)
        check(abs(x + right - 142) <= 4 and abs(y + bottom - 56) <= 4, "Off-center preset title")
        check(bottom - y >= (19 if lang else 25) and len(tile.getcolors()) >= 8, "Small or aliased title")
        if output:
            frame.save(output / ("tx-preset-en.png" if lang else "tx-preset-zh.png"))
        d.presets()
        check(d.summary(0) == ("Empty" if lang else "空槽"), "Empty preset summary")
        d.action(SAVE)
        check(d.action_text(CLOSE) == ("Cancel" if lang else "取消"), "Wrong confirmation language")
        d.action(USE)
        check(d.summary(0) == GROUPS, "Longest preset summary")
        summary = d.call(hw.child, d.buttons_p[0], 0)
        x, y, right, bottom = d.rect(summary)
        check(48 <= x < right < 200 and 2 <= y < bottom < 41, "Preset groups wrapped or clipped")
        if output:
            d.save_png(output / ("tx-saved-en.png" if lang else "tx-saved-zh.png"))
        d.action(DELETE)
        d.action(USE)
        d.action(CLOSE)
        d.snap()
    return dict(tx_height=25, rx_height=20, paged_groups=len(colors), preset_languages=["zh", "en"])
