"""X1T Multi, SHOOT and application priority over repeated camera cycles."""

import unittest

from verify_multi import Pair, check_pair
from verify_panel_ui import _image
from verify_segment_avr import BOARDS, Shoe, stop
from verify_segment_contact import ICER, THUMB, F, R, Segment


def arm(t, d, g=0, mode=1, app=0):
    q = t.q
    p, n, hz = (60, 3, 9) if g else (40, 5, 7)
    q.set(q.settings + 4, 1)
    q.uc.mem_write(q.field("shoot"), bytes([mode, app]))
    at = R + (0x3B if d == "x1tf" else 0x34)
    q.uc.mem_write(at, bytes([p * 6 // 10, 0, n, hz, 2 << g]))
    q.frames.clear()
    q.set(q.field("shot"), 10)
    q.call(F + (0xB2B0 if d == "x1tf" else 0xB058))
    initial = q.frames[:]
    q.uc.mem_write(ICER, b"\x80\0\0\0")
    q.frames.clear()
    q.call(t.shot[0], 0, end=t.shot[0] + 4)
    before = q.frames[:]
    out = t.edge()
    return [[bytes(f).hex() for f in fr] for fr in (initial, before, out)]


def avr(t, d, g=0, mode=1, app=0):
    q = t.q
    r = t.mem
    pin = t.pin
    p, n, hz = (60, 3, 9) if g else (40, 5, 7)
    r[t.shoot : t.shoot + 2] = bytes([mode, app])
    r[t.base + 4] = 1
    r[pin + 1] = 14
    r[0x649] = 15
    r[pin] = 1 << t.bit
    r[t.sync] = 10
    q.frames.clear()
    if d == "x1tc":
        r[0x23D6] = 0
        r[0x23E3] = 2
        r[0x234E] = 18
        r[0x236B] = n
        r[0x23E8] = hz
        r[0x23F2:0x23F5] = bytes(
            [255 if g else p * 8 // 10, p * 8 // 10 if g else 255, 255]
        )
        entry = 0xA8DE
    elif d == "x1tn":
        r[0x262F] = 0
        r[0x262E] = 2 << g
        r[0x263D] = p * 6 // 10
        r[0x26DA] = n
        r[0x2684] = hz
        t.u.stubs[0xD298] = stop
        q.run(0xD230)
        entry = 0xB73C
    else:
        r[0x21B6] = 5
        r[0x21A9] = 0
        r[0x21A8] = 2 << g
        r[0x21B3] = p * 6 // 10
        r[0x2247] = n
        r[0x21D5] = hz
        q.run(0x838E)
        entry = 0x842A
    initial = q.frames[:]
    q.frames.clear()

    def protected(cpu):
        q.capture(cpu)
        assert r[pin + 1] == 12 and r[0x649] == (3 if d == "x1tc" else 15)

    t.u.stubs[q.e["send_a9_tx"]] = protected
    q.run(entry)
    t.u.stubs[q.e["send_a9_tx"]] = q.capture
    assert r[pin + 1] == 14 and r[0x649] == 15
    before = [v if v[0] == 169 else v[:2] for v in q.frames]
    r[pin] = 0

    def release(cpu):
        q.capture(cpu)
        if q.frames[-1][1] == 25:
            r[pin] = 1 << t.bit

    t.u.stubs[t.d5] = release
    # Supply the physical release rather than spinning on a held GPIO.
    if d == "x1tn":
        t.u.stubs[0xA3C8] = lambda _: None
    out = t.edge()
    return [[bytes(f).hex() for f in fr] for fr in (initial, before, out)]


def controller(d, build):
    if d in THUMB:
        return Segment(d, 15 if build else 7, 1, 40, 0, 0)
    c = Shoe(d, build, 0)
    c.setting(0)
    return c


def shoot(c, d, g, mode=1, app=0):
    if d in THUMB:
        m, a, f = arm(c, d, g, mode, app)
    else:
        m, a, f = avr(c, d, g, mode, app)
    assert not c.edge(), (d, "echo")
    if d in BOARDS:
        if d != "x1ts":
            c.recharge()
        assert not c.mem[c.busy]
    return m + a + f


def rotation(d, rx, build):
    cams = [controller(d, build) for _ in range(2)]
    pair = Pair(rx)
    for owner in (0, 1, 0, 1):
        f = shoot(cams[owner], d, owner)
        yield dict(
            device=d,
            ar=build,
            owner=owner,
            frames=f,
            lamps=pair.play(f, extra=False, interval_ms=1000, release_ticks=6),
        )


def check(row):
    d = row["device"]
    f = row["frames"]
    at = f.index("a950b402")
    assert "a950b102" in f[:at] and "a950b300" in f[:at], row
    assert not set(f[:at]) & {"d509", "d519"}, row
    if d in BOARDS:
        assert f[-3:] == ["d519", "d519", "d521"], row
    else:
        assert f[-1] == "d519", row
    check_pair(row, first_power=40)


class SegmentMulti(unittest.TestCase):
    def test_handoff(self):
        rx = _image("ad200proii_mask")
        for d in (*THUMB, *BOARDS):
            for ar in (False, True):
                with self.subTest(device=d, ar=ar):
                    for row in rotation(d, rx, ar):
                        check(row)
                        if d in BOARDS:
                            for ticks in (0, 1):
                                a, b = Pair(rx).play(
                                    row["frames"], extra=False, release_ticks=ticks
                                )
                                self.assertEqual(
                                    [len(x["widths"]) for x in (a, b)],
                                    [
                                        ticks + 1 if j == row["owner"] else 0
                                        for j in (0, 1)
                                    ],
                                )

    def test_one_and_app(self):
        for d in (*THUMB, *BOARDS):
            c = controller(d, True)
            for mode, app in ((0, 0), (1, 1), (0, 1), (1, 0)):
                with self.subTest(device=d, mode=mode, app=app):
                    f = shoot(c, d, 1, mode, app)
                    self.assertEqual("a950b102" in f, bool(mode and not app))
                    self.assertEqual(
                        any(p[4:6] == "bd" for p in f), bool(mode and not app)
                    )
                    self.assertIn("d519", f)


if __name__ == "__main__":
    unittest.main()
