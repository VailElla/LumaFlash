"""Replay V100 Gr rows, the OLD confirmation page and LOW using local RC9 inputs.

Run python tests/check_v100_gr_pages.py [--inputs .local/inputs] [--device v100s].
Supply both the stock image and baselines/<device>.bin. Use --baseline only
to reproduce the known HOLD behavior. Normal acceptance requires 1/256.
"""

from collections import Counter
from hashlib import sha256

from check_gr_pages import GROUPS, PICKER, VECTORS, equal, run_boards

LCD = VECTORS["v100"]
PITCH = 86


def cell(frame, top):
    # Row-relative power area without +/- keys, focus outline or progress bar.
    return sha256(frame.crop((138, top + 6, 362, top + 66)).tobytes()).hexdigest()


def check_rows(q):
    from lvgl import S
    from targets import hw
    from verify import mode

    # Use the actual picker to remove all six initial groups and add all nine.
    q.sync(5)
    for count in (6, 9):
        q.pick()
        for i in range(count):
            q.tap(60 + 120 * (i % 3), 60 + 120 * (i // 3))
        q.tap(420, 295)
        if count == 6:
            equal(q.rd(S, 2), 0x3F, "premature removal during preview")
            q.tap(420, 295)
            equal(q.rd(S, 2), 0, "empty selection")
    equal(q.rd(S, 2), 0x03BF, "ordinary picker exposed old addresses")
    q.sync(20)
    q.rf.clear()
    for offset in (0, 2, 4, 6, 7, 4, 0):
        q.scroll((offset + hw.first_row) * PITCH)
        q.poll()
        frame = q.render()
        for j, name in enumerate(PICKER[offset:offset + 3]):
            index = GROUPS.index(name)
            top = q.rect(q.row(index))[1]
            equal(top, 42 + j * PITCH, f"{name} row at {offset}")
            equal(mode(q, index), 2, f"re-added {name} became active")
            equal(cell(frame, top), LCD["off"], f"{name} OFF at {offset}")
    equal(q.rf, [], "scroll callback sent RF")
    equal(q.sync(4), [], "scroll queued RF")


def check_old(q):
    """Keep active old addresses through scrolling, preview and cancellation."""
    from lvgl import S
    from verify import mode, power

    # Simulate RC9 retaining legacy manual groups. Let the firmware find
    # them at poll time, without setting its selection or preview masks.
    old = [GROUPS.index(c) for c in "0456789"]
    for i in old:
        q.wr(0x1000FF88 + i - 5, 1)
        q.wr(0x1000FF98 + i - 5, 35 + i)
    q.poll()
    restored = [f"a9{int(GROUPS[i], 16):02x}{item}" for i in old
                for item in ("b101", f"bc{35 + i:02x}")]
    equal(Counter(q.sync(20)), Counter(restored), "restored addresses")
    equal(q.sync(4), [], "restored group update did not settle")
    equal(q.rd(S, 2), 0xFFFF, "legacy rows not restored")
    q.pick()
    q.tap(60, 60)  # ordinary A, before the seven legacy addresses
    q.tap(420, 60)  # cancel in the ordinary picker
    equal(q.rd(S, 2), 0xFFFF, "ordinary picker lost legacy rows")
    equal(q.rf, [], "ordinary picker sent RF")
    equal(q.sync(4), [], "ordinary picker queued RF")
    for confirm in (False, True):
        q.options()
        q.tap(80, 260)  # OLD
        q.tap(60, 60)   # first tile, 0
        q.tap(60, 300)  # last tile, 9
        q.tap(300, 300)  # empty ninth tile must do nothing
        equal(q.rd(S + 2, 2), 0x7FBF, "wrong OLD draft")
        q.tap(420, 295)  # first OK only previews
        preview = q.render()
        for x, y in ((10, 10), (10, 255), (368, 260)):
            equal(preview.getpixel((x, y)), (139, 44, 41), "missing red OFF preview")
        equal(preview.getpixel((130, 10)), (24, 28, 24), "retained group 4 marked for removal")
        equal(q.rd(S, 2), 0xFFFF, "preview removed groups")
        equal(q.rf, [], "OLD callback sent RF")
        equal(q.sync(15), [], "OLD preview queued RF")
        q.tap(420, 295 if confirm else 60)
        equal(q.rd(S, 2), 0x7FBF if confirm else 0xFFFF, "OLD result")
        equal(q.rf, [], "OLD close callback sent RF")
        for i in old:
            removed = confirm and i in (old[0], old[-1])
            equal((mode(q, i), power(q, i)), (2 if removed else 1, 35 + i), f"OLD {GROUPS[i]}")
        # RC9 repeats each retirement three times. Nothing else may go out.
        stops = ["a900b101", "a900bcff", "a909b101", "a909bcff"] * 3 if confirm else []
        equal(Counter(q.sync(25)), Counter(stops), "OLD stop addresses")


def check_low(q, reproduce):
    from lighting import toggle
    from targets import hw
    from verify import mode, power

    def row_b():
        q.scroll(PITCH * (1 + hw.first_row))
        q.poll()
        return cell(q.render(), q.rect(q.row(1))[1])

    q.sync(5)
    for level, text in ((80, "1/256"), (130, "1/8192")):
        if level == 130:
            toggle(q, 0)
            q.sync(5)
        q.open(1)
        q.drag(300, 47, 153, 47)
        q.tap(27, 47)
        equal((mode(q, 1), power(q, 1), row_b()), (1, level, LCD[text]), f"B {text}")
        equal(set(q.sync(8)), {f"a90bbc{level:02x}"}, "B setup command")

    q.rf.clear()
    toggle(q, 0)
    equal(q.rf, [], "LOW callback sent RF")
    pixels = row_b()
    label = next((key for key, digest in LCD.items() if digest == pixels), pixels)
    after = (mode(q, 1), power(q, 1), label, set(q.sync(8)))
    if reproduce:
        equal(after, (2, 130, "hold", {"a90bb101", "a90bbcff"}), "known V100 HOLD")
        print(f"{hw.device}: OFF and OLD passed. REPRODUCED HOLD and BC FF after LOW off.")
    else:
        equal(after[:3], (1, 80, "1/256"), f"{hw.device} B after LOW off, frames={after[3]}")
        equal(after[3] - {"a90bb101"}, {"a90bbc50"}, "B clamped command")


def check_v100(stock, reproduce):
    from lvgl import Board
    from targets import hw
    from verify import OPTIONS, build, verify_group_memory, verify_lights

    image = build(stock, OPTIONS)
    board = Board(image)
    check_rows(board)
    check_old(board)
    check_low(Board(image), reproduce)
    if not reproduce:
        extended = build(stock, {**OPTIONS, "led_mgr": True})
        verify_lights(stock, image, extended)
        board = Board(extended)
        check_rows(board)
        check_old(board)
        check_low(Board(extended), False)
        from settings import verify_mode_link
        from verify import KEY
        from gr_updates import check as check_updates
        verify_mode_link(image, KEY, gr=True)
        for current in (image, extended):
            verify_group_memory(current)
            check_updates(hw.device, current)
        print(f"{hw.device}: Gr phase 3 replay passed")


if __name__ == "__main__":
    run_boards("v100s/gr_controls", check_v100, __doc__)
