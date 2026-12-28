"""Actual camera Multi preparation and receiver pulses across touch panels."""

import subprocess
import sys
import unittest

import common
import verify_hss as h
from families import shoot_touch, shutter
from verify_local_shutter import Local, R
from verify_multi import Pair, check_pair, replay
from verify_panel_ui import _image

MODELS = tuple(shutter.SITES) + tuple(shutter.COMPACT)


def setup(d, image, gr, owner, rotate):
    c = Local(d, image, gr)
    n, hz, power = (3, 9, 60) if owner else (5, 7, 45)
    c.reset(0, 2)
    c.write(c.role, 3)
    if c.it:
        from targets import hw

        multi = hw.multi
        enabled = hw.enabled + hw.first
        timing = hw.timing
        c.write(R + 0x1FF94, rotate)
    elif c.compact:
        ext = c.b.spec.ext_sl
        multi = ext.multi_arr_ram
        enabled = c.b.radio.enabled + ext.grp_cur_base
        timing = c.s.mode - 23
        c.write(ext.ext_sram + shoot_touch.FLAG, rotate)
    else:
        from targets import hw

        multi = h.load(d).SPEC.ext_sl.multi_arr_ram
        enabled = hw.enabled
        timing = c.s.mode - 23
        c.write(0x1000FF80, 0x56463032, 4)
        c.write(0x1000FFE4, 0x41534F4E if rotate else 0, 4)
        c.write(0x1000FE92, rotate)
    c.write(multi, power)
    c.write(enabled, 1 - owner)
    c.write(enabled + 1, owner)
    c.write(timing, n)
    c.write(timing + 1 + d.endswith("c"), hz)
    return c, timing


def rotation(d, image, gr, rx):
    cams = [setup(d, image, gr, i, 1)[0] for i in (0, 1)]
    lamps = Pair(rx)
    for owner, phase in ((0, "late"), (1, "first"), (0, "armed"), (1, "last")):
        row = cams[owner].shoot(phase, 0)
        yield {**row, "gr": gr, "owner": owner, "lamps": lamps.play(row["frames"])}


def check(row):
    owner = row["owner"]
    frames = row["frames"]
    n, hz, p = (3, 9, 60) if owner else (5, 7, 45)
    assert (
        row["dispatch"] == 1 and frames[-1] == "d519" and frames.count("d519") == 1
    ), row
    stop = next(i for i, f in enumerate(frames) if f.endswith("b402"))
    before = frames[:stop]
    assert "a950b102" in before and "a950b300" in before, row
    assert f"a950be{n:02x}" in before and f"a950bf{hz:02x}" in before, row
    d = row["device"]
    size = (
        16
        if d.startswith("v100")
        else (5 - d.startswith("it30") - (not d.endswith("c")))
    )
    for i in range(size):
        power = p if i == owner else 255
        assert f"a9{(i + 10) % 16:02x}bd{power:02x}" in before, (i, row)
    check_pair(row)


def duration(d, image, gr, rx):
    if not d.endswith(("c", "n")):
        return
    from verify_settings import node

    # Keep the same two Studio receivers across ALL -> ONE. A fresh
    # directed timing update can use this camera's last successful level.
    models = [node("ad200proii_mask", group=g, mode="M") for g in "AB"]
    # The two ROMs have different shutter-code tables. Both entries
    # in this test mean 300 ms and the next round has no cap.
    for rotate in (1, 0):
        c, t = setup(d, image, gr, 0, rotate)
        pair = Pair(rx)
        if not rotate:
            pair.units[0].prepare(5, 7)
            pair.units[1].prepare(5, 7)
        for short in (True, False):
            if d.endswith("c"):
                c.write(t + 3, 1)
                c.write(t + 0x70, 0x44 if short else 0x10)
            else:
                c.write(t + (0x6C if c.it else 0x6E), 0xD7 if short else 0x80)
            row = c.shoot("armed" if short else "late", 0)
            lamps = pair.play(row["frames"])
            for model, lamp in zip(models, lamps, strict=True):
                pulses, report = replay(model, row["frames"], d)
                assert pulses == len(lamp["widths"]), (d, rotate, short, model.group, report, row)
                if pulses:
                    assert (report["level"], report["hz"]) == (lamp["level"], lamp["hz"])
            yield {
                **row,
                "owner": 0,
                "gr": gr,
                "all": rotate,
                "short": short,
                "count": c.read(t),
                "lamps": lamps,
            }


def check_duration(row):
    n = 2 if row["short"] else 5
    assert row["count"] == 5 and row["dispatch"] == 1, row
    assert (
        row["frames"][-1] == "d519"
        and [f for f in row["frames"] if f.startswith("a950be")][-1] == f"a950be{n:02x}"
    ), row
    check_pair(row, n)


def check_model(d):
    m = h.load(d)
    rx = _image("ad200proii_mask")
    for gr in (False, True) if d in shutter.SITES else [False]:
        opts = common.normalize_options(
            m.DEVICE, {"tx_gr_scroll": gr} if d in shutter.SITES else {}
        )
        im = m.apply(h._original(d), 0x6B21, options=opts)[0]
        for row in rotation(d, im, gr, rx):
            check(row)
        for row in duration(d, im, gr, rx):
            check_duration(row)
        if d.startswith("v100"):
            c, _ = setup(d, im, gr, 0, 1)
            c.write(0x1000FE38 + 0x1B, 1)
            assert "d519" not in c.shoot("last", 0)["frames"]


class TestTouchMulti(unittest.TestCase):
    def test_multi(self):
        for d in MODELS:
            h._original(d)
            with self.subTest(model=d):
                subprocess.run(
                    [sys.executable, "-B", __file__, "--device", d], check=True
                )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--device"]:
        if not __debug__:
            raise ValueError("Enable assertions")
        check_model(sys.argv[2])
    else:
        unittest.main()
