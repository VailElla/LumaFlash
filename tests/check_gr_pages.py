"""Replay iT30 Pro Gr in Unicorn with the built image, native LVGL and simulated RF.

Run `python tests/check_gr_pages.py [--inputs .local/inputs] [--device it30pros]`.
The default is phase 3 acceptance. --baseline instead requires the *exact*
recorded LOW and OFF defects and still fails on any other difference.
Only local pinned inputs are read. No device access or screenshots on disk.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VECTORS = json.loads((HERE / "vectors/gr_pages.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(ROOT / "keypatch"))
from radio_values import ALL, GROUPS, OFF, POWER, Group, power_label

PITCH = 71
PICKER = "ABCDEF123"
FLOOR = 70  # iT30 Pro external manual minimum without LOW, 1/128
LEFT, TOP, WIDTH, HEIGHT = 96, 5, 144, 55


def equal(got, want, context):
    if got != want:
        raise AssertionError(f"{context}: got {got!r}, expected {want!r}")


def powers(frames, selected, source, *, complete=True):
    """Do not collapse duplicate addresses or silently ignore an ALL power write."""
    result = {}
    for frame in frames:
        if len(frame) == 4 and frame[0] == 0xA9 and frame[2] == POWER:
            group = Group.from_wire(frame[1]).label
            if group not in selected:
                raise AssertionError(f"{source}: unexpected power destination {group}")
            if group in result:
                raise AssertionError(f"{source}: repeated power for {group}")
            result[group] = frame[3]
    if complete:
        equal(sorted(result), sorted(selected), f"{source} power destinations")
    return result


def fingerprint(rgb):
    """Measure bright ink for diagnostics and keep every RGB pixel for comparison."""
    equal(len(rgb), WIDTH * HEIGHT * 3, "RGB cell length")
    ink = [divmod(i, WIDTH) for i, color in enumerate(iter_unpack("BBB", rgb)) if min(color) >= 200]
    if not ink:
        raise AssertionError("Empty power cell")
    rows, cols = zip(*ink)
    x, y = min(cols), min(rows)
    return {
        "xywh": [LEFT + x, TOP + y, max(cols) - x + 1, max(rows) - y + 1],
        "rgb": sha256(rgb).hexdigest(),
    }


def glyph(frame, top):
    # Keep the same row-relative origin even if the label moves. Exclude the
    # focus border, group stripe, slider and +/- buttons, never recenter ink.
    tile = frame.crop((LEFT, top + TOP, LEFT + WIDTH, top + TOP + HEIGHT))
    return fingerprint(tile.tobytes())


def check_radio_pages(image, slots):
    """B03. The RF banks cover 16 addresses, independently of the nine tiles."""
    from radio import _layout, verify_radio

    # Malformed replay input must not be normalized into a different test.
    for banks, retired in (
        ([], []), ([list(range(10, 11 + slots))], []), ([[10], [11]], []),
        ([[15, None, 1]], []), ([[1, 15]], []), ([[15, 15]], []),
        ([[ALL]], []), ([[0xFF]], []), ([[1]], [1]), ([[1]], [0, 0]),
    ):
        try:
            _layout(banks, retired)
        except ValueError:
            continue
        raise AssertionError(f"Accepted invalid RF banks {banks} with retired {retired}")

    paths = 0
    for case in VECTORS["radio"]:
        selected = [int(c, 16) for c in case["groups"]]
        retired = [int(c, 16) for c in case["removed"]]
        pages = [selected[i:i + slots] for i in range(0, len(selected), slots)] or [[]]
        result = verify_radio(image, pages, retired=retired, test_button=True)
        equal(result["tx_paths"], len(pages) * 2, f"RF banks {case}")
        equal(result["rx_checks"], len(pages) * 32, f"RF addresses {case}")
        paths += result["tx_paths"]
    return paths


def check_modes(d):
    """Try manual-only rows with TTL slots still free, then fill slots from E."""
    from lvgl import STATE
    from targets import hw

    metered = "EDCBA"[:hw.slots]
    for name in "F123EDCBA":
        index = GROUPS.index(name)
        equal(d.byte(STATE + 16 + index), 2, f"{name} not initially OFF")
        _, y = d.named(name)
        d.press(160, y, long=True)
        equal(d.byte(STATE + 16 + index), 0 if name in metered else 1, f"{name} TTL capacity")
    live = d.rd(STATE + 0x5C, 2)
    equal(live, sum(1 << GROUPS.index(name) for name in metered), "scroll displaced TTL")
    d.drain()


def check_picker(image):
    """B04/B11. Start with only archived addresses and repaginate at the footer."""
    import settings
    from lvgl import DRAFT, ENTRY, MASK, PALETTE, STATE
    from menu import Menu
    from targets import hw

    archived = 0xFC40  # 0 and 4..9 are hidden on this panel, not removed.
    u = settings._cpu(image)
    settings._seed(u, archived, 0)
    d = Menu(image, settings._pack(u))
    equal(d.rd(MASK, 2), 0, "archived-only boot")
    equal(d.drain(), [], "archived-only boot transmitted")
    stops = 0
    for case in VECTORS["picker"]:
        names, mask = case["groups"], int(case["mask"], 16)
        d.select(names)
        d.snap()
        equal(d.rd(MASK, 2), mask, f"selection {names}")
        # Removing a visible row may send OFF. Hidden rows may not receive it.
        frames = d.drain()
        for f in frames:
            if len(f) == 4 and f[2] in (0xB1, POWER):
                equal(Group.from_wire(f[1]).label in PICKER, True, f"archived TX {f.hex()}")
        if names == PICKER:
            check_modes(d)
        if names == "F13":
            # All nine were enabled. Only explicitly removed groups get BC FF.
            equal(powers(frames, PICKER, "shrink"),
                  {g: 70 if g in names else OFF for g in PICKER}, "retired vs retained")
        state = d.live()
        rows = hw.local + names
        last = max(0, len(rows) - 1) * PITCH
        # Inspect either side of every card boundary in both directions.
        offsets = sorted({i + dx for i in range(0, last + 1, PITCH)
                          for dx in (-1, 0, 1) if 0 <= i + dx <= last})
        for y in offsets + offsets[-2::-1]:
            d.scroll(y)
            context = f"groups={names!r}, y={y}"
            equal(d.offset(), y, context)
            visible = "".join(name for i, name in enumerate(rows)
                              if -68 <= i * PITCH - y < 2 * PITCH)
            equal(d.rows(), visible, context)
            start = min(max(0, y // PITCH - hw.first), max(0, len(names) - hw.slots))
            equal(d.byte(STATE), start, context + " recycled window")
            equal(d.live(), state, context + " changed live groups")
            stops += 1
        d.scroll_bottom()
        equal(d.offset(), last, f"footer {names}")
        equal(d.hit(154, 130 if rows else 59), d.rd(ENTRY), f"footer hit {names}")
        buttons = d.open()
        for index in (0, 8):
            d.tap(buttons[index])
        equal(d.rd(DRAFT, 2), mask ^ 0x201, f"draft {names}")
        equal(d.text(buttons[PALETTE]), f"{(mask ^ 0x201).bit_count()}/9", "draft count")
        equal(d.rd(MASK, 2), mask, "draft leaked into active selection")
        d.close(buttons, save=False)
        d.snap()
        equal(d.rd(MASK, 2), mask, "cancel changed selection")
        equal(d.live(), state, "cancel or scroll changed output")
        equal(d.drain(), [], "browsing or cancelling transmitted")
        record = settings._pack(d.u)
        encoded = sum(((record[0x29 + i] >> 1) & 15) << (4 * i) for i in range(4))
        equal(encoded, archived | mask, "lost archived selection")
        settings._boot(u, record)
        equal(settings._mask(u), mask, "archived group became active on reload")
    return stops


def toggle_low(d):
    from menu import FLAGS, LOW

    before = d.byte(FLAGS)
    d.switch(3)
    d.goto(LOW)
    d.menu_press()
    equal(d.byte(FLAGS), before ^ 32, "LOW changed another switch")
    equal(d.frames, [], "menu transmitted")
    d.switch(1)
    frames = d.drain()
    equal([f for f in frames if f[0] == 0xD5], [], "LOW triggered a shot")
    # A future implementation may suppress redundant updates. The next shoe
    # and TEST requests still have to include every selected group.
    return powers(frames, PICKER, "LOW poll", complete=False)


def commands(d):
    results = {}
    for source in ("shoe", "test"):
        frames = d.run_tx(source)
        if source == "shoe":
            equal(any(f[:3] == bytes((0xA9, ALL, 0xB2)) for f in frames), True, "ALL zoom")
        results[source] = powers(frames, PICKER, source)
    d.drain()
    return results


def list_value(d, slot):
    from lvgl import TX_UI

    # The list uses four separate LVGL labels, including the fractional stop.
    den, num, slash, tail = [d.text(d.rd(TX_UI + 0x54 + slot * 28 + i * 4)) for i in range(4)]
    return num + slash + den + tail


def inspect_low(d, name, issues):
    """A07. Compare the still-enabled manual row with real poll, shoe and TEST requests."""
    from controls import VALUE
    from lvgl import STATE

    before = VECTORS["power"][name]
    for source, values in commands(d).items():
        equal(values, before, f"{name} before LOW off, {source}")
    poll = toggle_low(d)
    emitted = {"poll": poll, **commands(d)}
    for key, old in before.items():
        mode = 2 if old == OFF else 1
        equal(d.byte(STATE + 16 + GROUPS.index(key)), mode, f"{key} mode after LOW off")
        if key != name:
            for source, values in emitted.items():
                if key in values:
                    equal(values[key], old, f"{name} changed {key} on {source}")

    slot, _ = d.named(name)
    d.snap()
    label = list_value(d, slot)
    frame = d.save_png()
    if label == "1/128":
        equal(glyph(frame, 30), VECTORS["1/128"], f"{name} clamped LCD")
    if name == "C":
        equal(d.rows(), "CD", "C/D after LOW off")
        equal(glyph(frame, 101), VECTORS["off"], "D changed while C was manual")
        if label == "OFF":
            issues["manual_off"] = glyph(frame, 30)
    d.detail(name)
    equal(d.mode(), "M", f"{name} detail switch after LOW off")
    actual = {"list": label, "detail": d.label(VALUE),
              **{k: values[name] for k, values in emitted.items() if name in values}}
    want = {"list": power_label(FLOOR), "detail": power_label(FLOOR),
            "shoe": FLOOR, "test": FLOOR}
    if name in poll:
        want["poll"] = FLOOR
    if actual != want:
        issues[f"LOW {name}"] = actual
    # Deliberately turn off the group using the mode tile, even if it read OFF.
    d.key(VALUE)
    equal((d.mode(), d.label(VALUE)), ("OFF", "OFF"), f"{name} explicit OFF")
    d.back()
    d.drain()
    for source, values in commands(d).items():
        equal(values, {**before, name: OFF}, f"{name} explicit OFF {source}")


def check_display(image):
    """B04/B05/A07. Drive actual touch and encoder transitions on one live display."""
    from controls import MINUS, PLUS, VALUE
    from lvgl import MASK, STATE, TX_UI
    from menu import FLAGS, Menu

    d = Menu(image)
    issues = {}
    reused = {}

    def sample(stage, names):
        equal(d.rows(), names, stage)
        frame = d.save_png()
        for row, name in enumerate(names):
            slot = d.offset() // PITCH + row - d.byte(STATE)
            top = 30 + row * PITCH
            equal(d.rect(d.rd(TX_UI + 4 + slot * 4))[1], top, f"{stage} {name} row")
            equal(d.byte(STATE + 16 + GROUPS.index(name)), 2, f"{stage} {name} mode")
            equal(list_value(d, slot), "OFF", f"{stage} {name} label")
            signature = glyph(frame, top)
            if signature != VECTORS["off"]:
                reused[stage] = reused.get(stage, "") + name
                issues.setdefault("reused_off", signature)
                equal(signature, issues["reused_off"], f"{stage} {name} different OFF glyph")

    def jump(name):
        d.named(name)
        d.snap()

    d.drain()
    equal(d.byte(FLAGS) & 32, 0, "LOW default")
    d.select(PICKER)
    d.snap()
    d.drain()
    for name in "CD":
        d.detail(name)
        if d.mode() == "M":  # D starts active only on the C mount.
            d.key(VALUE)
        equal(d.mode(), "OFF", name)
        d.back()
        d.drain()
    jump("C")
    sample("initial", "CD")
    toggle_low(d)
    d.detail("C")
    d.manual()
    d.drag(155, 30, 66, 30, 5)
    equal(d.label(VALUE), "1/8192", "C extended endpoint")
    d.back()
    d.drain()
    slot, _ = d.named("C")
    equal(list_value(d, slot), "1/8192", "C list before LOW off")
    equal(glyph(d.save_png(), 30), VECTORS["1/8192"], "C LCD before LOW off")
    inspect_low(d, "C", issues)

    stable = d.live()
    jump("C")
    sample("closed", "CD")
    d.drag(160, 143, 160, 43, 8, 6, Menu.rows)
    sample("swipe", "DE")
    for names in ("12", "23", "3", "F1", "CD"):
        jump(names[0])
        sample(names, names)
    d.detail("D", x=22, second=True)
    d.turn(1)
    d.turn(-1)
    d.back()  # also checks focus, position and underlying encoder state
    sample("back", "CD")
    buttons = d.open()
    d.tap(buttons[2])
    d.tap(buttons[8])
    d.close(buttons, save=False)
    d.snap()
    jump("C")
    sample("cancel", "CD")
    d.scroll(0)
    d.snap()
    jump("C")
    sample("via top", "CD")
    equal(d.rd(MASK, 2), 0x03BF, "selection after browsing")
    equal(d.live(), stable, "browsing changed groups")
    equal(d.drain(), [], "browsing transmitted")
    d.switch(3)
    d.switch(1)
    jump("C")
    sample("new page", "CD")
    if reused:
        issues["reused_rows"] = reused

    # Adjacent to the limit, exercise a non-native slot and the F -> 1 gap.
    d.drain()
    toggle_low(d)
    for name, key in (("E", PLUS), ("F", None), ("1", MINUS)):
        d.detail(name)
        d.manual()
        if key is not None:
            d.key(key)
        equal(d.label(VALUE), power_label(VECTORS["power"]["1"][name]), f"{name} setup")
        d.back()
        d.drain()
    inspect_low(d, "1", issues)
    for name in "EF":
        slot, _ = d.named(name)
        equal(list_value(d, slot), power_label(VECTORS["power"]["1"][name]),
              f"{name} in-range display after LOW off")
    equal(glyph(d.save_png(), 30), VECTORS["1/128"], "F native boundary LCD")
    return issues


def baseline(slots):
    sample = VECTORS["baseline"]
    return {"LOW C": sample["held"], "LOW 1": sample["held"],
            "manual_off": sample["manual_off"], "reused_off": sample["reused_off"],
            "reused_rows": sample["reused_rows"][str(slots)]}


def run_boards(folder, replay, description):
    """Isolate each board. The existing harnesses bind addresses at import time."""
    sys.path.insert(0, str(ROOT / "devices" / folder))
    from targets import DEVICES, select_device

    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--device", choices=DEVICES, help="default: all mounts")
    parser.add_argument("--inputs", type=Path, help="root containing devices/<id>/firmware/")
    parser.add_argument("--baseline", action="store_true", help="reproduce known defects, not acceptance")
    args = parser.parse_args()
    if not __debug__:
        parser.error("The board harness requires assertions")
    if not args.device:
        failed = []
        for name in DEVICES:
            run = subprocess.run([sys.executable, "-B", *sys.argv, "--device", name])
            if run.returncode:
                failed.append(name)
        if failed:
            sys.exit("Gr replay failed: " + ", ".join(failed))
        return

    root = args.inputs or Path(os.environ.get("GODOX_DATA_DIR") or ROOT / ".local/inputs")
    os.environ["GODOX_DATA_DIR"] = str(root)
    select_device(args.device)
    import common
    from devices import load

    info = load(args.device).DEVICE
    path = root / info["image"]
    if not path.is_file():
        parser.error(f"Missing local input {path}. Provide --inputs or GODOX_DATA_DIR.")
    replay(common.checked_source(info, path.read_bytes()), args.baseline)


def check_font_restore(image):
    """Native OFF omits a font write. Cover both previous small-font paths."""
    from controls import PLUS, VALUE
    from menu import Menu, OD
    from targets import hw

    for decimal in (False, True):
        d = Menu(image)
        d.drain()
        if decimal:
            toggle_low(d)
            d.u.mem_write(hw.decimal, bytes([1]))
        else:
            d.switch(3)
            d.goto(OD)
            d.menu_press()
            d.switch(1)
            d.drain()
        d.detail("A")
        d.manual()
        if decimal:
            d.drag(155, 30, 66, 30, 5)
        else:
            d.key(PLUS)
        equal(d.label(VALUE), "-3.0" if decimal else "1.1/1", "small font setup")
        d.back()
        d.drain()
        d.named("A")
        d.snap()
        d.detail("A")
        d.key(VALUE)
        d.back()
        d.drain()
        slot, _ = d.named("A")
        d.snap()
        equal(list_value(d, slot), "OFF", "explicit OFF")
        equal(glyph(d.save_png(), 30), VECTORS["off"], "OFF after small text")


def check_it30(stock, reproduce):
    from targets import hw
    from verify import build_and_check

    image = build_and_check(stock, {"tx_gr_scroll": True, "led_mgr": True})
    paths = check_radio_pages(image, hw.slots)
    stops = check_picker(image)
    issues = check_display(image)
    print(f"{hw.device}: {paths} RF paths, {stops} scroll positions, {len(VECTORS['picker'])} selections")
    if reproduce:
        equal(issues, baseline(hw.slots), f"{hw.device} baseline")
        print(f"REPRODUCED {VECTORS['baseline']['revision']}: LOW sent OFF at 71 and 130, "
              f"47x20 vs 76x32 OFF. Phase 3 acceptance still fails.")
    elif issues:
        sys.exit(f"{hw.device}: expected manual 1/128 (BC=70) and uniform OFF. "
                 + json.dumps(issues, sort_keys=True))
    else:
        check_font_restore(image)
        plain = build_and_check(stock, {"tx_gr_scroll": True, "led_mgr": False})
        equal(check_display(plain), {}, "default layout")
        check_font_restore(plain)
        from menu import verify_header, verify_modelling
        from mode_replay import verify_mode
        from shoot import verify_flash_cct
        from typography import verify_typography
        verify_modelling(image, plain)
        verify_flash_cct(image)
        for banked in (False, True):
            strip = build_and_check(stock, {"tx_gr_scroll": False, "led_mgr": True,
                                             "ui_redesign": banked, "touch_ui": banked})
            verify_header(strip)
            equal(verify_mode(strip, gr=False), 9, "non-Gr strip mode combinations")
            if banked:
                verify_typography(stock, plain, strip)
        equal(verify_mode(image), 9, "Gr mode combinations")
        equal(verify_mode(plain), 9, "default mode combinations")
        for gr in (False, True):
            paired = build_and_check(stock, {"tx_gr_scroll": gr, "led_mgr": gr,
                                             "touch_ui": gr, "ui_redesign": gr, "anti_replay": False})
            equal(verify_mode(paired, gr=gr, secure=False), 4, "two-mode build")
        from gr_updates import check as check_updates
        from presets import verify_off_after_low
        for current in (image, plain):
            verify_off_after_low(current)
            check_updates(hw.device, current)
        print(f"{hw.device}: Gr phase 3 replay passed")


if __name__ == "__main__":
    run_boards("it30pros/gr_scroll", check_it30, __doc__)
