"""Source-only cases shared with check_gr_pages.py. No device inputs required."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_gr_pages as replay
import target_identity
import ttl_groups
from devices import load
from radio_values import ALL, OFF, POWER, Group, power_label, resolve_power


class GrPages(unittest.TestCase):
    def test_off_fingerprint_keeps_position_spacing_and_weight(self):
        # Small synthetic strokes only. Native LCD pixels never leave the replay.
        def sample(x=40, middle=4, bold=False):
            rgb = bytearray(replay.WIDTH * replay.HEIGHT * 3)
            first = ("###", "# #", "# #", "# #", "###")
            other = ("###", "#  ", "###", "#  ", "#  ")
            for start, letter in ((x, first), (x + middle, other), (x + 9, other)):
                for y, line in enumerate(letter):
                    for dx, dot in enumerate(line):
                        if dot == "#" or (bold and dx == 1):
                            i = 3 * ((10 + y) * replay.WIDTH + start + dx)
                            rgb[i:i + 3] = b"\xff" * 3
            return replay.fingerprint(rgb)

        clean = sample()
        self.assertEqual(clean["xywh"], [136, 15, 12, 5])
        self.assertEqual(sample(x=41)["xywh"], [137, 15, 12, 5])
        for changed in (sample(middle=5), sample(bold=True)):
            self.assertEqual(changed["xywh"], clean["xywh"])
            self.assertNotEqual(changed["rgb"], clean["rgb"])
        with self.assertRaisesRegex(AssertionError, "Empty power cell"):
            replay.fingerprint(bytes(replay.WIDTH * replay.HEIGHT * 3))

    def test_picker_masks_keep_the_gap_for_zero(self):
        for case in replay.VECTORS["picker"]:
            mask = int(case["mask"], 16)
            with self.subTest(names=case["groups"]):
                self.assertFalse(mask & 0xFC40)
                selected = [Group.from_label(c) for c in case["groups"]]
                self.assertEqual([g.index for g in selected], [i for i in range(16) if mask >> i & 1])
                self.assertEqual([g.address() for g in selected], [int(c, 16) for c in case["groups"]])
        self.assertEqual(replay.PICKER, "ABCDEF123")
        self.assertEqual(Group.from_label("0").index, 6)
        self.assertEqual(Group.from_label("1").index, 7)

    def test_visible_groups_are_not_metering_slots(self):
        for suffix in "scnfol":
            did = "it30pro" + suffix
            identity = target_identity.identify(load(did).DEVICE)
            profile = ttl_groups.limits(identity, "standard", "FRONT")
            capacity = 4 if suffix == "c" else 3
            with self.subTest(device=did):
                self.assertEqual(profile["selectable"], "ABCDE")
                self.assertEqual(profile["simultaneous"], capacity)
                # The three metered letters straddle a viewport boundary.
                # Neither the two visible rows nor their order sets the route.
                modes = {c: "TTL" if c in "CDE" else "M" for c in replay.PICKER}
                slots = "BCD" if capacity == 4 else "ABC"
                expected = dict(zip("CDE", slots, strict=True))
                for offset in range(len(modes)):
                    order = replay.PICKER[offset:] + replay.PICKER[:offset]
                    rotated = {c: modes[c] for c in order}
                    self.assertEqual(ttl_groups.sources(did, rotated, profile), expected)
                with self.assertRaises(ValueError):
                    ttl_groups.sources(did, dict.fromkeys(replay.PICKER, "TTL"), profile)

    def test_low_only_changes_out_of_range_manual_values(self):
        for name, before in replay.VECTORS["power"].items():
            self.assertEqual("".join(before), replay.PICKER)
            after = {}
            for group, code in before.items():
                decision = resolve_power(code, floor=replay.FLOOR, overdrive=False)
                self.assertEqual(decision.requested, code)
                self.assertEqual(power_label(decision.effective) == "OFF", code == OFF)
                after[group] = decision.effective
            self.assertEqual(after, {**before, name: 70})
            self.assertEqual(power_label(after[name]), "1/128")
            self.assertEqual(power_label(before[name]), {"C": "1/8192", "1": "1/256+0.9"}[name])

    def test_power_frame_isolation(self):
        # ALL zoom remains valid across pages. It must not substitute for a
        # power command to a single group or mask an extra write to row 0.
        frames = [bytes((0xA9, ALL, 0xB2, 50)), bytes.fromhex("a90fbc46"), bytes.fromhex("a901bcff")]
        self.assertEqual(replay.powers(frames, "F1", "shoe"), {"F": 70, "1": OFF})
        for addr in (ALL, 0, 4, 0xFF, 0x10, 15, 1):
            with self.subTest(address=addr), self.assertRaises(AssertionError):
                replay.powers(frames + [bytes((0xA9, addr, POWER, OFF))], "F1", "shoe")
        with self.assertRaises(AssertionError):
            replay.powers(frames[:-1], "F1", "test")


if __name__ == "__main__":
    unittest.main()
