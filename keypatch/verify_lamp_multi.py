"""Re-enter the physical lamp controller, then feed its packets to two lamps."""

import unittest

import verify_segment_sync as seg
import verify_speedlite_sync as speed
from verify_multi import Pair, check_pair
from verify_panel_ui import _image

MODELS = tuple(seg.INPUT) + tuple(speed.MODELS)


def shoot(c, owner, phase, i):
    active = ("OFF", "M") if owner else ("M", "OFF")
    multi = (owner, 3, 9, 60) if owner else (owner, 5, 7, 40)
    if isinstance(c, seg.Digital):
        c.setup(*active, 0, 0, multi=multi)
        entry = seg.panel.PREP[c.d][3 if c.q.c else 0]
        site = entry[1 + i % (len(entry) - 1)]
        c.inject = {"first": 0, "middle": 1, "late": None}[phase]
        a = c.arm(site)
        gates, output = c.edge(i * 1000, pending=phase != "late")
        assert c.edge(i * 1000 + 1) == ([], [])
        return [p.hex() for p in c.initial + a + output], gates
    # C Multi starts directly with C0 and B1. Exercise the earlier
    # decoded camera input in place of the absent B3 boundary.
    if c.ch == "c" and phase == "first":
        phase = "decoded"
    initial, a, _, _ = c.start(0, *active, 0, phase, variant=i, multi=multi)
    assert not c.gates
    gates, output = c.edge_at(i * 1000, phase == "late")
    assert c.edge_at(i * 1000 + 1, True) == ([], [])
    return initial + a + output, gates


def rotation(d, rx):
    factory = seg.Digital if d in seg.INPUT else speed.Digital
    cams = [factory(d), factory(d)]
    pair = Pair(rx)
    for i, phase in enumerate(("late", "first", "middle", "late"), 1):
        owner = (i - 1) % 2
        c = cams[owner]
        f, gates = shoot(c, owner, phase, i)
        yield dict(
            device=d,
            owner=owner,
            phase=phase,
            frames=f,
            local=gates,
            lamps=pair.play(f, interval_ms=1000),
        )


def check(row):
    f = row["frames"]
    assert f[-1] == "d519" and f.count("d519") == 1, row
    assert "a950b102" in f and any(s.endswith("b402") for s in f), row
    # C's A slot also gates the local head. Other mounts have a separate switch.
    assert bool(row["local"]) == (
        not row["device"].endswith("c") or not row["owner"]
    ), row
    check_pair(row, first_power=40)


class LampMulti(unittest.TestCase):
    def test_handoff(self):
        rx = _image("ad200proii_mask")
        for d in MODELS:
            with self.subTest(device=d):
                for row in rotation(d, rx):
                    check(row)


if __name__ == "__main__":
    unittest.main()
