"""Trace an actual group editor through A9 B2 delivery to native target bytes.

A drive request or a relay port code is not a motor-position measurement.
"""

from __future__ import annotations

import unittest

import feature_catalog as catalog
from verify_compact_panel import Bench
from verify_dual_manual import Pack, build, RX
from verify_manual_receive import AVR, RAM, SLOTS, paths
from verify_panel_ui import _image

# Independently observed B2 target and shadow cells. Some share a structure
# with BC, others use a separate peripheral or hot-shoe staging record.
TARGETS = {
    "ad100": (0x231,), "ad100proii": (0x001,), "luxmaster": (0x153,),
    "it32": (0xB00, 0xB01), "it32_wz": (0xB00, 0xB01), "it32r": (0xB02, 0xB03),
    "tt350c": (0x038, 0x039), "tt350n": (0x03D, 0x03E), "tt350s": (0x03D, 0x03E),
    "tt350f": (0x04D, 0x04E), "tt350o": (0x03F, 0x040), "tt350p": (0x13F, 0x140),
    "v350c": (0x056, 0x057), "v350f": (0x149, 0x14A), "v350n": (0x03F, 0x040),
    "v350o": (0x03F, 0x040), "v350s": (0x037, 0x038),
    "tt685c": (0x3B26, 0x3B36), "tt685n": (0x38BB, 0x38CD), "tt685s": (0x356D, 0x3580),
    "tt685f": (0x3659, 0x367A), "tt685o": (0x3579, 0x358C),
    "v860iic": (0x3B25, 0x3B35), "v860iin": (0x38BA, 0x38CC), "v860iis": (0x376F, 0x3782),
    "v860iif": (0x385B, 0x387C), "v860iio": (0x377B, 0x378E),
    "v860iin_g3": (0x407, 0x409),
    "x1rc": (0x122,), "xr": (0x098,), "x1rn": (0x126,), "x1rs": (0x127, 0x131),
    "xrs": (0x068, 0x08E), "x1rc_g1": (0x2326,), "x1rn_g1": (0x2201,),
    "x1rs_g1": (0x2297, 0x22F3),
    **{d: (SLOTS[d] - 6, SLOTS[d] - 5) for d in catalog.IT30},
    **{d: (SLOTS[d] - 7, SLOTS[d] - 5) for d in catalog.V480 | catalog.V100},
    **{d: (SLOTS[d] - 6, SLOTS[d] - 4) for d in catalog.DOT},
}


def read_targets(p):
    base = 0 if p.device in AVR else RAM
    return tuple(p.read(base + cell) for cell in TARGETS.get(p.device, ()))


def native_frames(did="v480s"):
    panel = Bench(did)
    panel.open_group()
    for mm in catalog.ZOOM_STOPS[1:]:
        panel.tap_at(290, 112)
        caption = panel.caption(8)
        frames = panel.idle(3)
        if caption != f"ZOOM  {mm} mm" or frames != [(169, 10, 178, mm)]:
            raise AssertionError((did, mm, caption, frames))
        yield frames[0]


def checked(p, mm):
    target = catalog.zoom_target(p.device, mm)
    got = read_targets(p)
    if target is not None and (not got or got != (target,) * len(got)):
        raise AssertionError((p.device, hex(p.entry), mm, got, target))
    return got


class Zoom(unittest.TestCase):
    def test_display_radio_and_native_targets(self):
        self.assertEqual(set(TARGETS), catalog.ZOOM_INDEXED | catalog.RELAY)
        frames = tuple(native_frames())
        for d in sorted(set(SLOTS) | AVR):
            for p in paths(d, _image(d)):
                with self.subTest(device=d, entry=hex(p.entry)):
                    p.send(10, 177, 1)
                    before = p.manual(30)
                    for _, group, key, mm in frames:
                        p.send(group, key, mm)
                        checked(p, mm)
                        self.assertEqual(p.read(p.power), before[0])
                        if p.mute is not None:
                            self.assertEqual(p.read(p.mute), before[1])
                    for mm in range(256):
                        p.send(10, 178, mm)
                        checked(p, mm)
                        self.assertEqual(p.read(p.power), before[0])
        pack = Pack(build(True, True))
        before = pack.send(80, 70)
        for _, group, key, mm in frames:
            pack.call(RX, group, key, mm)
            self.assertEqual(pack.values(), before)

    def test_selected_all_unmatched_and_off(self):
        for d in sorted(TARGETS):
            for p in paths(d, _image(d)):
                with self.subTest(device=d, entry=hex(p.entry)):
                    for group in p.addresses():
                        p.send(group, 177, 1)
                        p.manual(255, group)
                        p.send(group, 178, 35)
                        target = checked(p, 35)
                        for other in ((group + 1) & 15, 16, 81, 255):
                            p.send(other, 178, 200)
                            self.assertEqual(read_targets(p), target, (d, group, other))
                        p.send(80, 178, 105)
                        self.assertNotEqual(checked(p, 105), target)
                        self.assertEqual(p.read(p.power), 255)
                        if p.mute is not None:
                            self.assertEqual(p.read(p.mute), 1)


if __name__ == "__main__":
    unittest.main()
