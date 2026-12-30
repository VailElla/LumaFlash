"""Board coverage, the exact EV grid and Studio's independent LOCAL history."""
from __future__ import annotations

import csv
from fractions import Fraction
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "keypatch"))

import feature_catalog as catalog
from families import head_avr, head_direct, head_segment, head_thumb
from target_identity import TARGETS
from verify_settings import act, node


class HeadDirect(unittest.TestCase):
    def test_coverage_and_optional_build(self):
        self.assertEqual(set(head_avr.LOAD), catalog.AVR)
        self.assertEqual(set(head_segment.SITES), catalog.COMPACT)
        self.assertEqual(set(head_thumb.DIAL), catalog.DOT | {"v860iin_g3"})
        self.assertEqual({k.partition(":")[0] for k in head_direct.SITES}, catalog.TCM_HEAD)
        for family, adapters in (
            (catalog.AVR, head_avr),
            (catalog.COMPACT | catalog.DOT | {"v860iin_g3"}, head_thumb),
            (catalog.TCM_HEAD - catalog.X5, head_direct),
        ):
            self.assertEqual(set(adapters.REFRESH), {d for d in family if TARGETS[d].mount in ("C", "N")})
        for did in catalog.X5:
            self.assertEqual({k.split(":")[1] for k in head_direct.SITES if k.startswith(did+":")},
                             set("cnsofl"))
        self.assertEqual(catalog.ALL, TARGETS.keys())
        with (ROOT / "docs/head-ttl.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertCountEqual([r["target"] for r in rows], catalog.HEAD_DIRECT)
        for row in rows:
            board = TARGETS[row["target"]]
            self.assertEqual((board.version, board.mount), (row["version"], row["mount"]))
        for did in catalog.ALL:
            expected = did in catalog.DUAL
            self.assertEqual(catalog.capabilities(did)["linear_head"], expected, did)
            off = catalog.capabilities(did, {"native_ttl": False})
            self.assertEqual(off["linear_head"], expected and did not in catalog.TTL_SWITCH_ROLES, did)
            self.assertEqual(catalog.HEAD_HELP in catalog.standard_help(did), expected, did)
            if not expected:
                with self.assertRaises(ValueError):
                    catalog.head_scale(did, "C", False)

    def test_every_physical_step(self):
        for did in catalog.HEAD_DIRECT:
            for mount in TARGETS[did].mount.split("/"):
                for high in (0, 1):
                    p = catalog.head_scale(did, mount, high)
                    self.assertEqual(p.units, {"C": 8, "N": 12}.get(mount, 10))
                    self.assertEqual(p.index(-1), 0)
                    self.assertEqual(p.index(255), p.steps * p.stops)
                    for x in range(p.units * p.stops + 1):
                        # Quantize the compensated EV first, then choose the
                        # nearest LUT entry, preferring the lower one at a tie.
                        e = int(Fraction(x * 8, p.units) + Fraction(1, 2))
                        ideal = Fraction(e * p.steps, 8)
                        expected = int(ideal) + int(ideal % 1 > Fraction(1, 2))
                        self.assertEqual(p.index(x), expected, (did, high, x))
                        self.assertEqual(p.e5(x), 192 - p.stops * 8 + e)
                        if p.units == 8:
                            fused = x if p.steps == 8 else (10*x + 2) >> 3
                        else:
                            inv, bias, count, change = p.correction()
                            adjusted = x + change * (((x * inv - bias) & 255) < count)
                            fused = adjusted * p.steps // p.units
                        self.assertEqual(fused, expected, (did, high, x))

    def test_studio_head_and_tcm(self):
        for did in sorted(catalog.HEAD_DIRECT):
            with self.subTest(device=did):
                n = node(did, wireless_mode="ONCAM", mode="TTL")
                if did in catalog.X5:
                    n.configure({"mount": "S"})
                for sync in ("FRONT", "HSS"):
                    n.configure({"sync_mode": sync, "mode": "TTL", "local_fec": 1, "ttl_protocol": "standard"})
                    old = act(n, "shutter_fire", local_ev="-5.7")
                    self.assertEqual(old["exposure"]["LOCAL"]["effective_ev"], "-47/10")
                    n.configure({"ttl_protocol": "linear"})
                    report = act(n, "shutter_fire", local_ev="-5.7")
                    self.assertEqual(report["metered"], ["LOCAL"])
                    self.assertFalse(report["remote_pulses_us"])
                    local = report["exposure"]["LOCAL"]
                    self.assertEqual(local["requested_ev"], "-47/10")
                    mount = "S" if did in catalog.X5 else TARGETS[did].mount
                    native = did in catalog.COMPACT or did.startswith("ad360")
                    expected = {"C": "-19/4" if native else "-24/5", "N": "-14/3" if native else "-23/5"}
                    self.assertEqual(local["effective_ev"], expected.get(mount, "-24/5"))
                    other = act(n, "shutter_fire", local_ev="-4.7", local_fec_included=True)
                    self.assertEqual(local["manual_code"], other["exposure"]["LOCAL"]["manual_code"])
                    self.assertEqual(act(n, "tcm_convert")["converted"][0]["power_tenths"],
                                     90 - local["manual_code"])
                    self.assertFalse(n.meter.last)
                if did in catalog.TTL_SWITCH_ROLES:
                    n.configure({"mode": "TTL", "options": {"native_ttl": False}})
                    self.assertEqual(act(n, "shutter_fire", local_ev="-4.7")["exposure"]["LOCAL"]
                                     ["effective_ev"], "-47/10")

    def test_master_head_and_remote_are_independent(self):
        for did in sorted(catalog.HEAD_DIRECT):
            for sync in ("FRONT", "HSS"):
                with self.subTest(device=did, sync=sync):
                    n = node(did, wireless_mode="TX", mode="TTL")
                    if did in catalog.X5:
                        n.configure({"mount": "S"})
                    n.configure({"sync_mode": sync, "ttl_protocol": "linear", "local_fec": 1,
                                 "groups_state": {"A": {"mode": "TTL"}}})
                    report = act(n, "shutter_fire", local_ev="-5.7", meter_ev={"A": -3})
                    self.assertCountEqual(report["metered"], ["LOCAL", "A"])
                    head = report["exposure"]["LOCAL"]
                    self.assertEqual(head["requested_ev"], "-47/10")
                    mount = "S" if did in catalog.X5 else TARGETS[did].mount
                    scale = catalog.head_scale(did, mount, sync == "HSS")
                    self.assertEqual(Fraction(head["effective_ev"]), scale.effective(Fraction(-47, 10)))
                    self.assertEqual(report["exposure"]["A"]["effective_ev"], "-3")
                    converted = act(n, "tcm_convert")["converted"]
                    self.assertEqual([(r["group"], r["power_tenths"]) for r in converted], [("A", 60)])


if __name__ == "__main__":
    unittest.main()
