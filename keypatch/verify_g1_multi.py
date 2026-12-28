"""G1 PORTC and G3 EXTI with the native Multi mode and timer commands."""

import unittest
from itertools import product

from families import shoot_avr
from verify_avr_sync import NAMES, Digital
from verify_g3_shoe import D, R, Shoe
from verify_multi import Pair, Train, check_pair, replay
from verify_panel_ui import _image

# Independent version-specific addresses read by the camera serializer,
# in power, count and rate order. C keeps a separate three-row bank.
LEVEL = {
    "ad360iic": (0x3183, 0x39AE, 0x31BF),
    "ad360iin": (0x303E, 0x38A0, 0x3094),
    "v860iic": (0x3333, 0x3B65, 0x336F),
    "v860iin": (0x309F, 0x3909, 0x30F6),
    "v860iis": (0x2F44, 0x37C4, 0x2F9E),
    "v860iif": (0x2FFF, 0x38E3, 0x3078),
    "v860iio": (0x2F40, 0x37D0, 0x2FAA),
    "tt685c": (0x3334, 0x3B66, 0x3370),
    "tt685n": (0x30A0, 0x390A, 0x30F7),
    "tt685s": (0x2D44, 0x35C2, 0x2D9C),
    "tt685f": (0x2DFF, 0x36E1, 0x2E76),
    "tt685o": (0x2D40, 0x35CE, 0x2DA8),
}


G1_C = tuple(d for d in LEVEL if d.endswith("c"))


def g1(t, g, phase=0, *, bank=2):
    d = t.d
    t.setup("M", "OFF", 0, 0)
    n, hz, p = (3, 9, 60) if g else (5, 7, 40)
    r = t.r
    r[t.mode] = 2
    level, ct, h = LEVEL[d]
    r[ct] = n
    r[h] = hz
    v = p * (8 if t.p["is_8ev"] else 6) // 10
    if not t.off:
        r[t.e["gr_ram"] + 1] = 0
        r[level - 14] = bank
        r[level : level + 3] = bytes(v if row == g else 255 for row in range(3))
        site = t.entries[3]
    else:
        r[level] = v
        en = shoot_avr._GROUPS[d][0]
        r[en : en + 3] = bytes([1 - g, g, 0])
        site = t.entries[0]
    m = t.snapshot(contact=False)
    r[t.shoot] = 1
    t.events.clear()
    a = t.arm(site, phase)
    gate, release = t.edge()
    return [f.hex() for f in m], [f.hex() for f in a], gate, [f.hex() for f in release]


def g3(t, g, phase="late"):
    n, hz, p = (3, 9, 60) if g else (5, 7, 40)
    t.groups("both")
    t.set(R + 0x402, 2)
    t.set(R + 0x415, p * 6 // 10)
    t.set(R + 0x41E, n)
    t.set(R + 0x41F, hz)
    t.set(R + 0xFC, 1)
    t.set(R + 0x446, 1 - g)
    t.set(R + 0x447, g)
    t.frames.clear()
    t.call(0x13C64, end=0x13C68)
    m = [bytes(p).hex() for p in t.frames]
    t.invoke(0x8798)
    a = t.arm(0, phase)
    gate, release = t.edge(pending=phase != "late")
    return m, [f.hex() for f in a], gate, [f.hex() for f in release]


def rotation(d, rx):
    pair = Pair(rx)
    cams = [Digital(d) if d != D else Shoe() for _ in range(2)]
    if d == D:
        for c in cams:
            c.choose(True)
            c.choose(False)
    for owner, phase in ((0, "late"), (1, "first"), (0, "middle"), (1, "late")):
        c = cams[owner]
        m, a, gates, f = (
            g3(c, owner, phase)
            if d == D
            else g1(c, owner, {"late": 0, "first": 1, "middle": 2}[phase])
        )
        assert c.edge() == ([], []), (d, phase, "echo")
        frames = m + a + f
        yield dict(
            device=d,
            owner=owner,
            phase=phase,
            local=gates,
            frames=frames,
            lamps=pair.play(frames, interval_ms=1000),
        )


def check(row):
    f = row["frames"]
    owner = row["owner"]
    assert f[-1] == "d519" and f.count("d519") == 1, row
    at = next(i for i, s in enumerate(f) if s.endswith("b402"))
    assert f"a950be{3 if owner else 5:02x}" in f[:at], row
    assert f"a950bf{9 if owner else 7:02x}" in f[:at], row
    assert bool(row["local"]) == (not row["device"].endswith("c") or not owner), row
    check_pair(row, first_power=40)


class Multi(unittest.TestCase):
    def test_alternating(self):
        rx = _image("ad200proii_mask")
        self.assertEqual(set(NAMES), set(LEVEL))
        for d in [*NAMES, D]:
            with self.subTest(device=d):
                for row in rotation(d, rx):
                    check(row)

    def test_c_bank_selectors(self):
        for d in G1_C:
            c = Digital(d)
            for bank in (0, 1, 2):
                g1(c, 0)
                c.r[LEVEL[d][0] - 14] = bank
                c.pulses.clear()
                c.events.clear()
                c.pending = False
                frames = c.arm(c.entries[3], 2)
                self.assertEqual([p[2] for p in frames[:3]], [177, 190, 191])
                self.assertEqual(
                    [p[1] for p in frames if p[2] == 189],
                    ([80], [10, 11], [10, 11, 12])[bank],
                )
                self.assertEqual(
                    [p[1] for p in frames if p[2] == 180], ([80], [10, 11], [80])[bank]
                )

    def test_c_final_selection_on_each_receiver_group(self):
        from verify_settings import node

        rx = _image("ad200proii_mask")
        for d, bank, enabled in product(G1_C, range(3), range(3)):
            settings, frames, _, edge = g1(Digital(d), enabled, bank=bank)
            # 0 sends the A level to all. 1 closes A and B separately.
            # 2 supplies individual A/B/C levels and closes by broadcast.
            for index, group in enumerate("ABCDEF0123456789"):
                with self.subTest(device=d, bank=bank, enabled=enabled, group=group):
                    active = enabled == 0 if bank == 0 else index == enabled <= bank
                    expected = (3 if enabled else 5) if active else 0
                    lamp = Train(rx, group=int(group, 16))
                    lamp.feed(*settings, *frames)
                    lamp.calculate()
                    lamp.feed(*edge)
                    result = lamp.result()
                    self.assertEqual(len(result["widths"]), expected)
                    model = node("ad200proii_mask", group=group, mode="M")
                    pulses, report = replay(model, settings + frames + edge, "one")
                    self.assertEqual(pulses, expected)
                    if expected:
                        self.assertEqual(result["level"], 60 if enabled else 40)
                        self.assertEqual(report["level"], result["level"])


if __name__ == "__main__":
    unittest.main()
