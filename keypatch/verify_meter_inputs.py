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


# Full input handler, selector (F only), primary packet, alternate packet.
LEGACY = {
    "tt685f": (0xA2C8, 0x2DA8, 0x36B4, 0x3641),
    "v860iif": (0xA73E, 0x2FA7, 0x38B6, 0x3843),
    "tt685o": (0xD9EC, 0, 0x35F2, 0),
    "v860iio": (0xDE5A, 0, 0x37F4, 0),
}


def legacy_capture(d, high, linear, value, source, changed):
    from verify_avr_sync import Digital, shoot_avr

    start, selector, first, alternate = LEGACY[d]
    a = Digital(d)
    a.setup("TTL", "TTL", high, linear)
    r = a.r
    # Seed four distinct stale values. Observe the camera copying just one.
    r[a.raw - 1 : a.raw + 3] = bytes([0x32, 0x58, 0x77, 0x19])
    r[a.fec : a.fec + 3] = bytes(6 * int(i == changed) for i in range(3))
    r[a.zone + 2] = 0
    r[shoot_avr._GROUPS[d][0] + 2] = 1
    r[a.sync] = 0
    if selector:
        r[selector] = source
        r[first + 1] = value if not source else 49
        r[first + 2] = 0
        r[alternate] = 0
        r[alternate + 1] = value if source else 43
        r[alternate + 3] = high

        # This entry includes C0 and the group selection before B3. Only
        # the short FIFO write belongs to the fast strobe.
        def tx(cpu):
            address = cpu._get16(24)
            packet = bytes(r[address : address + cpu.regs[22]])
            if packet == b"\xd5":
                assert r[0x649] & 3 == 0 and bytes(a.events[-1]) == bytes.fromhex(
                    "a950b402"
                )
                a.preload.append(packet)

        a.u.stubs[a.s["ar_ext"]["tx_fifo_addr"]] = tx
    else:
        r[first + 1] = 3
        r[first + 2] = value | (high << 7)
        if d == "v860iio":
            r[0x37AA] = 0  # TTL. The manual branch has a separate sync selector.
    a.run(start, budget=60000)
    assert r[a.sync] == 10 + 16 * high and r[a.raw - 1 : a.raw + 3] == bytes(
        [value] * 4
    )
    packets = [bytes(p).hex() for p in a.events]
    assert packets[-1] == "a950b402" and f"a950b30{high}" in packets
    assert len(a.preload) == int(bool(selector and high))
    return packets


def legacy_rows(d):
    paths = [(0, 0), (1, 1), (1, 0)] if d.endswith("f") else [(0, 0), (0, 1)]
    for (source, high), linear in product(paths, range(2)):
        for value, changed in ((40, -1), (48, -1), (40, 0), (40, 1), (40, 2)):
            data = legacy_capture(d, high, linear, value, source, changed)
            pairs = [(p[2:6], int(p[6:], 16)) for p in data if p[4:6] in ("b9", "e5")]
            assert [k for k, v in pairs] == [
                f"{i:02x}" + key
                for i in (10, 11, 12)
                for key in (("b9", "e5") if linear else ("b9",))
            ]
            if value == 40 and changed == -1:
                base = dict(pairs)
                assert len({v for k, v in pairs if k.endswith("b9")}) == 1
                if linear:
                    assert len({v for k, v in pairs if k.endswith("e5")}) == 1
            else:
                for key, v in pairs:
                    if value != 40:
                        assert v != base[key]
                    else:
                        delta = (
                            (10 if key.endswith("b9") else 8)
                            if int(key[:2], 16) == 10 + changed
                            else 0
                        )
                        assert v == base[key] - delta
            yield dict(
                device=d,
                source=source,
                high=high,
                linear=linear,
                input=value,
                compensated=changed,
                frames=data,
            )


class MeterInputs(unittest.TestCase):
    def test_legacy_shared_input(self):
        for d in LEGACY:
            with self.subTest(device=d):
                self.assertEqual(
                    len(list(legacy_rows(d))), 30 if d.endswith("f") else 20
                )

    def test_full_preparation(self):
        for d in sorted(catalog.X5 | catalog.V480):
            with self.subTest(model=d):
                self.assertEqual(
                    len(list(readings(d, _image(d)))),
                    (7 if d in catalog.X5 else 1) * 24,
                )


if __name__ == "__main__":
    unittest.main()
