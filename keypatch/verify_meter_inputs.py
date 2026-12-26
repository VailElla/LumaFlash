"""Vary one data byte in a complete B6, through the native parser and the A9 handoff.

All TTL flags are active, independently of the camera's real metering support.
Both C slots use the C packet layout. The fifth RAM byte on a docked body is
outside this packet, even when that byte still holds a plausible old value.
"""

from __future__ import annotations

import unittest
from itertools import product

import feature_catalog as catalog
import target_identity
import ttl_groups
import verify_compact_sync as compact
import verify_it32_sync as dock
from verify_panel_ui import _image
from verify_touch_groups import PROFILES
from verify_x5_chain import R, load, put

LEVEL = {1: 140, 2: 84, 3: 15, 4: 35, 5: 42, 7: 56}


def capture(d, image, slot, high, linear, offset):
    if slot is not None:
        q = dock.Camera(d, image, slot)
        q.configure(0, 0, linear, high)
        shift = int(q.r) * 2
        raw = R + 0xB4B if q.wz else 0x1000FF48
        count = 4
        first = q.first
        enable = R + 0xB3C + shift
        mode = q.mode + 1
        flags = R + 0x145D if q.wz else 0x1000FFC0
        fec = R + 0xB26 + shift
    else:
        q = compact.Camera(d, image)
        q.configure("TTL", "TTL", linear)
        raw = q.arm + 1
        count = 5
        first = q.spec.ext_sl.grp_cur_base
        enable = q.radio.enabled
        mode = q.spec.ext_sl.mode_byte_ram + 1
        flags = R + PROFILES[d][2]
        fec = R + PROFILES[d][3]

    for i in range(5):
        put(q.u, flags + 6 * i + 3, 0xC0)
    for i in range(first, count):
        put(q.u, enable + i, 1)
        put(q.u, mode + i, 0)
        put(q.u, fec + i, 0)
    value = LEVEL[q.mount]
    body = [0xB6, high] + [value + 7 * (k == offset) for k in range(2, 8)]
    if slot is not None:
        q.parse(body + [(sum(body) + 1) & 255])
    else:
        q.feed(body)
    out = {}
    for f in q.frames:
        if f[4:6] not in ("b9", "e5"):
            continue
        g = chr(55 + int(f[2:4], 16))
        key = (g, f[4:6])
        assert key not in out
        out[key] = int(f[6:], 16)
    assert q.frames[-1] == "a950b402" and not any(f.startswith("d5") for f in q.frames)
    return list(q.u.mem_read(raw, count)), out


def readings(d, image):
    ident = target_identity.identify(load(d).DEVICE)
    for slot in range(7) if d in dock.SITES else (None,):
        mount = "NFOCSLC"[slot] if slot is not None else ident["mount"]
        count = 4 if slot is not None else 5
        first = int(mount != "C")
        labels = "ABCDE"[: count - first]
        shared = mount in "FOL"
        for high, linear in product(range(2), repeat=2):
            rule = ttl_groups.limits(
                ident,
                "linear" if linear else "standard",
                "HSS" if high else "FRONT",
                mount=mount,
            )
            assert rule["effective"] == labels
            assert rule["input_route"] == ("shared" if shared else "positions")
            samples, reference = capture(d, image, slot, high, linear, -1)
            assert set(reference) == set(
                product(labels, ("b9", "e5") if linear else ("b9",))
            ), (d, slot, reference)
            for offset in range(2, 8):
                raw, output = capture(d, image, slot, high, linear, offset)
                indices = [
                    i
                    for i in range(count)
                    if (offset == 3 if shared else offset == 3 + i)
                ]
                assert [i for i in range(count) if samples[i] != raw[i]] == indices
                affected = "".join(labels[i - first] for i in indices if i >= first)
                assert output.keys() == reference.keys()
                changed = [k for k in output if output[k] != reference[k]]
                assert set(changed) == {k for k in output if k[0] in affected}, (
                    d,
                    slot,
                    high,
                    linear,
                    offset,
                    reference,
                    output,
                )
                yield dict(
                    device=d,
                    mount=mount,
                    slot=slot,
                    high=high,
                    linear=linear,
                    offset=offset,
                    raw=samples,
                    modified=raw,
                    affected=affected,
                    before={"/".join(k): v for k, v in reference.items()},
                    after={"/".join(k): v for k, v in output.items()},
                )


class MeterInputs(unittest.TestCase):
    def test_full_preparation(self):
        for d in sorted(catalog.X5 | catalog.V480):
            with self.subTest(model=d):
                self.assertEqual(
                    len(list(readings(d, _image(d)))),
                    (7 if d in catalog.X5 else 1) * 24,
                )


if __name__ == "__main__":
    unittest.main()
