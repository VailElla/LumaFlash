"""Rear-curtain markers, delayed edge, TCM and receiver on X3 / X3 Pro.

The camera supplies 0x2a to the shoe firmware. Release time is a controlled
input to the CPU clocks, independent of real shutter travel or RF latency.
B6 does not distinguish this sample from front sync. Only a BA header
confirmed by both E0 and E1 can extend the measurement lifetime.
"""

import struct
import unittest
from itertools import product

import verify_trigger_sync as sync
from families.shoot_x3 import _clock
from verify_hss import MODELS, PRO, _byte, _put, _Receiver
from verify_panel_ui import _image
from verify_shooting import act, transmit
from verify_trigger_contact import advance
from verify_x3_controls import CARD


def photo(r, rear=True, b=0, **reading):
    args = (r.direct, 0, 1)
    if r.tx:
        return sync.h._shoe(r.d, r.image, *args, group_b=b, rear=rear, **reading)
    return sync._shoe(r.d, r.image, r.s, *args, group_b=b, rear=rear, **reading)


def moment(r, ms):
    r.u.mem_write(_clock(r.d), struct.pack("<I", ms & 0xFFFFFFFF))


def convert_a(r):
    """Execute the group button through the native power lookup."""
    if r.tx:
        n = r.tx.native
        g = n.g_groups
        _put(r.u, n.g_sys_cfg + 2, 1)  # Native 0.1 EV steps
        _put(r.u, g, 0)
        r.tx.call(n.tcm_caller_fn, 0)
    else:
        s = r.s
        g = s.grp_ram
        _put(r.u, s.step_mode_ram, 0)
        _put(r.u, s.min_power_ram, 100)
        event = 0x20029000
        table = CARD.get(r.d, 0x20041B18) + 0xA0
        r.u.mem_write(table, struct.pack("<I", 0x123456))
        r.u.mem_write(event, struct.pack("<IIII", 0, 0, 4, 0x123456))
        r.call(s.hotshoe_fire + 0x2700, event)
    assert not _byte(r.u, g)
    return _byte(r.u, g + 1)


def rows(d, im, receiver):
    for linear, delay in product(range(2), (1, 250, 251, 800, 30000)):
        r = sync.setup(d, im, linear, ("TTL", "TTL"))
        origin = 0xFFFFFFF0
        moment(r, origin)
        frame = photo(r)
        row = sync.replay(
            r, frame, "late", change=lambda tx: moment(tx, origin + delay)
        )
        frames = row["frames"]
        phase = frames.index("a950b402")
        assert row["dispatch"] == [phase + 1] and frames[phase + 1 :] == [
            "d519",
            "d519",
        ], row
        assert row["mask"] == (3 if linear or delay <= 250 else 0), row
        start = frames.index("a950b300")
        if linear:
            assert frame[0] == 0xBA and frame[13 if d in ("x3pro", "x3c") else 1] == 42
            assert frames[start - 1] == "a950e12d" and frames[start - 2].startswith(
                "a950e0"
            )
            assert int(frames[start - 2][-2:], 16) & 5 == 4
            value = next(int(k[-2:], 16) for k in frames if k.startswith("a90ae5"))
            level = convert_a(r)
            assert level == max(0, ((192 - value) * 10 + 4) // 8), (d, value, level)
        else:
            assert frame[0] == 0xB6 and not any(k.startswith("a950e1") for k in frames)
            level = None
        for g in (10, 11):
            brand = (
                PRO[d][0]
                if d in PRO
                else {"x3c": 1, "x3n": 2, "x3s": 3, "x3f": 4, "x3o": 5, "x3l": 7}[d]
            )
            lamp = _Receiver(
                receiver, ttl=True, group=g, brand_id=brand, trace_regular=True
            )
            advance(lamp, origin)
            for f in frames[: phase + 1]:
                assert lamp.feed(bytes.fromhex(f)) is None
            assert not lamp.branches and not lamp.gates
            advance(lamp, delay)
            assert [lamp.feed(bytes.fromhex(f)) for f in frames[phase + 1 :]] == [
                "REG",
                None,
            ]
            assert lamp.gates == [True, False]
        yield dict(
            device=d,
            linear=linear,
            delay_ms=delay,
            input=frame.hex(),
            power_a=level,
            **row,
        )


def guards(d, im):
    r = sync.setup(d, im, 1, ("TTL", "TTL"))

    def mask():
        return _byte(r.u, r.cache + (10 if r.tx else 12))

    def abort():
        r.feed(bytes.fromhex("b700b8"))
        r.raw.clear()
        if r.tx:
            r.tx.fire()
        else:
            r.call(r.fire, 0)
        assert not r.raw

    # A half-press must not discard the prior pair even on a curtain change.
    a = sync.replay(r, photo(r, rear=False), "late")
    assert a["mask"] == 3
    sync.replay(r, photo(r), "cancel")
    moment(r, 800)
    abort()
    assert mask() == 3
    b = r.tx.native.g_groups + 10 if r.tx else r.s.grp_ram + 6
    _put(r.u, b, 0)
    rear = sync.replay(r, photo(r, b=1), "late", change=lambda tx: moment(tx, 1600))
    assert rear["mask"] == 1, rear
    _put(r.u, b, 1)
    normal = sync.replay(
        r, photo(r, rear=False), "late", change=lambda tx: moment(tx, 1851)
    )
    assert normal["mask"] == 1, normal
    _put(r.u, b - (10 if r.tx else 6), 0)
    front = sync.replay(r, sync.camera_frame(r, 0, "M", "TTL"), "late")
    assert front["mask"] == 2, front


class Rear(unittest.TestCase):
    def test_standard_so_reading_and_regular_output(self):
        rx = _image("ad200proii_mask")
        for d in ("x3s", "x3pros", "x3o", "x3proo"):
            im = _image(d)
            sony = d.endswith("s")
            for raw, fec in product((0, 4, 22, 34, 48, 255), (0, 6, 250)):
                with self.subTest(device=d, raw=raw, fec=fec):
                    traces = []
                    for rear in (False, True):
                        r = sync.setup(d, im, 0, ("TTL", "OFF"))
                        frame = photo(r, rear, 6, raw=raw, fec=fec)
                        frames = sync.replay(r, frame, "late")["frames"]
                        self.assertIn("a90ab9%02x" % frame[3], frames)
                        self.assertFalse(any(f.startswith("a90bb9") for f in frames))
                        lamp = _Receiver(rx, ttl=True, group=10, brand_id=3 if sony else 5,
                                         trace_regular=True)
                        for f in frames:
                            lamp.feed(bytes.fromhex(f))
                        self.assertEqual(lamp.gates, [True, False])
                        self.assertTrue(lamp.widths)
                        traces.append((frame, frames, lamp.widths))
                    self.assertEqual(*traces)
                    if not fec and raw == (22 if sony else 48):
                        self.assertEqual(frame[3], 0x2D if sony else 0x4D)
                        for rear in (False, True):
                            r = sync.setup(d, im, 1, ("TTL", "OFF"))
                            ba = photo(r, rear, 6)
                            self.assertEqual(ba[1], 42 if rear else 10)
                            packets = sync.replay(r, ba, "late")["frames"]
                            self.assertIn("a90ae586" if sony else "a90ae5a6", packets)

    def test_session_headers(self):
        for d in MODELS:
            im = _image(d)
            for curtain in ("FRONT", "REAR", "HSS"):
                with self.subTest(device=d, curtain=curtain):
                    r = sync.setup(d, im, 1, ("TTL", "TTL"))
                    f = (
                        photo(r)
                        if curtain == "REAR"
                        else sync.camera_frame(r, int(curtain == "HSS"))
                    )
                    raw = sync.replay(r, f, "late")["frames"]
                    hdr = [
                        p.upper()
                        for p in raw
                        if p.startswith(("a950e0", "a950e1", "a950b3"))
                    ]
                    self.assertEqual(len(hdr), 3)
                    model = transmit(
                        d,
                        groups_state={"A": {"mode": "TTL"}},
                        sync_mode=curtain,
                        ttl_protocol="linear",
                    )
                    shot = act(model, "shutter_fire", meter_ev={"A": -4})
                    self.assertEqual(shot["preparation"][:3], hdr)

    def test_delayed_main(self):
        rx = _image("ad200proii_mask")
        for d in MODELS:
            with self.subTest(device=d):
                im = _image(d)
                self.assertEqual(len(list(rows(d, im, rx))), 10)
                guards(d, im)


if __name__ == "__main__":
    unittest.main()
