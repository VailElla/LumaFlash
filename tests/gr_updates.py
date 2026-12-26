"""Drive an actual LOW or OD edit, then race the next camera B6 against polling."""

from __future__ import annotations

from itertools import product


def edit_it30(q, boost):
    from controls import PLUS
    from lvgl import STATE
    from menu import LOW, OD

    def toggle(tile):
        q.switch(3)
        q.goto(tile)
        q.menu_press()
        q.switch(1)
        assert not q.frames, q.frames

    if boost:
        toggle(OD)
        q.drain()
    q.detail("B")
    if boost:
        q.drag(89, 30, 259, 30, 6)
        q.key(PLUS)
    else:
        q.drag(155, 30, 66, 30, 5)
    q.back()
    before = [p.hex() for p in q.drain()]
    toggle(OD if boost else LOW)
    assert q.byte(STATE + 17) == 1
    return before, q.byte(STATE + 33)


def edit_v100(q, boost):
    from lighting import toggle
    from targets import hw

    q.sync(5)
    if boost:
        toggle(q, 1)
        q.sync(5)
    q.open(1)
    if boost:
        q.drag(185, 40, 399, 40)
        q.tap(433, 39)
    else:
        q.drag(300, 47, 153, 47)
    q.tap(27, 47)
    before = q.sync(9)
    q.rf.clear()
    toggle(q, int(boost))
    assert not q.rf and q.rd(hw.mode + 1, 1) == 1
    return before, q.rd(hw.power + 1, 1)


def records(device, image, boost):
    from verify_sync import IT30, it30, v100
    from targets import hw

    it = device in IT30
    configure, replay, q = (it30 if it else v100)(device, image)
    configure("M", "M", 0)
    before, power = (edit_it30 if it else edit_v100)(q, boost)
    previous = 254 if boost else 130
    assert f"a90bbc{previous:02x}" in before and power == (0 if boost else 70 if it else 80)
    assert not any(f.startswith("d5") for f in before)
    # Every run starts on the same post-edit screen, with the previously
    # sent BC still cached at the receiver and no new foreground task yet.
    regions = ((0x20000000, 0x20000), (0x10000000, 0x10000)) if it else (
        (0x20000000, 0x4000), (0x1000FB00, 0x500))
    saved = [(addr, bytes(q.u.mem_read(addr, n))) for addr, n in regions]
    for polled in range(2):
        for addr, data in saved:
            q.u.mem_write(addr, data)
        idle = ([f.hex() for f in q.drain()] if it else q.sync(12)) if polled else []
        assert not any(f.startswith("d5") for f in idle)
        if polled:
            assert f"a90bbc{power:02x}" in idle, (device, boost, idle)
        active = [(addr, bytes(q.u.mem_read(addr, n))) for addr, n in regions]
        for linear, high in product(range(2), repeat=2):
            for addr, data in active:
                q.u.mem_write(addr, data)
            if it:
                from shoot import FLAGS, LINEAR
                q.byte(FLAGS, (q.byte(FLAGS) & ~LINEAR) | (LINEAR if linear else 0))
                q.frames.clear()
            else:
                from metering import DIRECT
                q.wr(DIRECT, 2 * linear)
                # Touch events set EXTI9 in the peripheral stub. Inject a new
                # PC12 pending bit for this shutter edge, as verify_sync does.
                q.wr(0x40013C14, 0x1000, 4)
            result = replay("first", high, False, reset=False, duplicate=True)
            frames = result["frames"]
            end = frames.index("a950b402")
            assert not any(f.startswith("d5") for f in frames[:end])
            assert result["dispatch"] == 1 and frames[end + 1:] in (["d5"], ["d519"])
            yield dict(device=hw.device, previous=previous, selected=power, polled=polled,
                       linear=linear, high=high, initial=before, idle=idle,
                       camera=frames, dispatch=result["dispatch"])


def check(device, image):
    for boost in (False, True):
        for row in records(device, image, boost):
            frames = row["camera"]
            updated = [f for f in row["idle"] + frames if f.startswith("a90bbc")]
            assert updated and set(updated) == {f"a90bbc{row['selected']:02x}"}, row
            if not row["polled"]:
                assert len(updated) == 1, row
            # The ordinary M-only shot must not replay edits after polling.
            if row["polled"] and not row["high"] and not row["linear"]:
                assert not any(f.startswith("a90bbc") for f in frames), row
