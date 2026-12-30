"""X3 Multi hand-off, including addressed and broadcast B4 completions."""

import unittest

from families.shoot_x3 import SITES, _config
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from verify_multi import Pair, check_pair
from verify_panel_ui import _image
from verify_shoot import early_frame
from verify_trigger_sync import camera_frame, replay, setup

BROADCAST = {"x3s", "x3f", "x3n", "x3l", "x3proo"}


def master(d, im, owner, bits=None, linear=0):
    r = setup(d, im, linear, ("M", "M"))
    n, hz, p = (3, 9, 60) if owner else (5, 7, 45)
    configure(r, 1 << owner if bits is None else bits, n, hz, p)
    return r


def configure(r, bits, n, hz, p):
    flags = _config(r.s)[2]
    v = 128 + bits
    if r.tx:
        r.u.mem_write(flags, bytes([v, n, p, hz]))
    else:
        r.u.mem_write(flags, bytes([v]))
        r.u.mem_write(flags + 0x31, bytes([p, n, hz]))


def rotation(d, im, rx, linear):
    cams = [master(d, im, g, linear=linear) for g in (0, 1)]
    lamps = Pair(rx)
    frames = [camera_frame(r, 0, "M", "M") for r in cams]
    for g, phase in ((0, "late"), (1, "first"), (0, "last"), (1, "start")):
        r = cams[g]
        r.raw.clear()
        row = replay(r, frames[g], phase)
        f = row["frames"]
        yield {
            **row,
            "device": d,
            "phase": phase,
            "linear": linear,
            "lamps": lamps.play(f, extra=False),
            "owner": g,
        }


def check(row):
    d = row["device"]
    owner = row["owner"]
    f = row["frames"]
    stop = "a950b402" if row["linear"] or d in BROADCAST else f"a9{10 + owner:02x}b402"
    assert f[-3:] == [stop, "d519", "d519"] and row["dispatch"] == [len(f) - 2], row
    assert "a950b102" in f, row
    assert row["mask"] == 0, row
    check_pair(row)


def masks(d, im):
    for mask in (0, 5, 21, 31):
        r = master(d, im, 0, mask)
        frame = camera_frame(r, 0, "M", "M")
        row = replay(r, frame, "late")
        assert bool(row["dispatch"]) == bool(mask), (d, mask, row)
        if not mask:
            continue
        ends = [f for f in row["frames"] if f.endswith("b402")]
        want = [f"a9{10 + i:02x}b402" for i in range(5) if mask & (1 << i)]
        assert ends == (["a950b402"] if d in BROADCAST else want), (d, mask, row)
        assert row["frames"][-3] == ends[-1] and row["dispatch"] == [
            len(row["frames"]) - 2
        ]
        # Lose the first completion by addressing it to an unrelated group.
        # B3, the remaining B4 packets and the actual shutter IRQ still run.
        r.raw.clear()
        lost = replay(r, frame, "last", change=lambda cam: cam.u.reg_write(R0, 15))
        assert not lost["dispatch"] and "d519" not in lost["frames"], (d, mask, lost)
        # The old bank cannot complete after the user switches groups.
        r.raw.clear()
        changed = replay(
            r,
            frame,
            "late",
            change=lambda cam: cam.u.mem_write(
                _config(cam.s)[2], bytes([128 | (mask ^ 2)])
            ),
        )
        assert not changed["dispatch"] and "d519" not in changed["frames"], (
            d,
            mask,
            changed,
        )


class Series(unittest.TestCase):
    def test_multi_edit_after_early_setup(self):
        rx = _image("ad200proii_mask")
        for did in SITES:
            image = _image(did)
            for linear in (0, 1):
                for owner, n, hz, power in ((0, 5, 7, 45), (0, 3, 7, 45), (0, 5, 9, 45),
                                            (0, 5, 7, 60), (1, 5, 7, 45)):
                    with self.subTest(device=did, linear=linear, owner=owner, count=n, hz=hz, power=power):
                        radio = master(did, image, 0, linear=linear)
                        frame = camera_frame(radio, 0, "M", "M")
                        radio.feed(early_frame(did))
                        before = [p.hex() for p in radio.raw]
                        self.assertIn("a90abd2d", before)
                        configure(radio, 1 << owner, n, hz, power)
                        main = replay(radio, frame, "late")["frames"]
                        lamps = Pair(rx).play(before + main, extra=False)
                        lamp, off = lamps[owner], lamps[1 - owner]
                        self.assertEqual((lamp["times"], lamp["hz"], lamp["level"]), (n, hz, power))
                        self.assertEqual(len(lamp["widths"]), n)
                        self.assertEqual(off["widths"], [])
                        self.assertEqual(main.count("a950b102"), 1)

    def test_incomplete_handoff_cannot_use_previous_power_or_timing(self):
        rx = _image("ad200proii_mask")
        for d in SITES:
            image = _image(d)
            for linear in (0, 1):
                def trace(owner):
                    r = master(d, image, owner, linear=linear)
                    return replay(r, camera_frame(r, 0, "M", "M"), "late")["frames"]

                first, second = trace(0), trace(1)
                for missing in ("a90abdff", "a90bbd3c", "a950be03", "a950bf09"):
                    with self.subTest(device=d, linear=linear, missing=missing):
                        damaged = second.copy()
                        damaged.remove(missing)
                        pair = Pair(rx)

                        def run(frames, counts):
                            lamps = pair.play(frames, extra=False, interval_ms=2000)
                            self.assertEqual([len(l["widths"]) for l in lamps], counts)
                            if counts[1]:
                                self.assertEqual(lamps[1]["period"], 50000 // 9)

                        run(first, [5, 0])
                        run(damaged, [0, 3 if missing == "a90abdff" else 0])
                        run(second, [0, 3])

    def test_series(self):
        rx = _image("ad200proii_mask")
        for d in SITES:
            with self.subTest(model=d):
                im = _image(d)
                for linear in (0, 1):
                    for row in rotation(d, im, rx, linear):
                        check(row)
                masks(d, im)


if __name__ == "__main__":
    unittest.main()
