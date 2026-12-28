"""AD200 Pro II manual rounds, including the native HSS-to-regular hold.

Replay a fresh ready indication between successful shots. Do not reset the
receiver, clear the HSS countdown or substitute a pulse during a transition.
"""

from __future__ import annotations

from functools import lru_cache
from itertools import product
import unittest

from verify_release import ad, h, Train, _image, release, rejected, receiver

HEADS = ((1, 1), (1, 6), (2, 2), (3, 3), (3, 7))
LEVELS = (60, 70, 80, 90, 100, 101, 110, 120, 127, 128, 129, 130)
READY = 0x20000048
COMMAND = 0x20000042


def rounds(image, profile, head, sub, codes=LEVELS):
    lamp = h._Receiver(image, ttl=False, brand_id=profile, head=head, sub=sub,
                       trace_regular=True, trace_hss=True)
    unit = Train(None, rx=lamp)
    for phase, high in enumerate((False, True, False)):
        for code in codes:
            for values in (lamp.calls, lamp.widths, lamp.gates, lamp.compares, lamp.periods, lamp.enabled):
                values.clear()
            h._put(unit.u, READY, 1)
            unit.feed(f"a950c0{profile:02x}", f"a950b30{int(high)}", "a90ab101",
                      f"a90abc{code:02x}", "a950b402")
            assert not lamp.calls and not lamp.gates and not lamp.enabled
            hold = h._byte(unit.u, ad.RAM_SLAVE_HSS)
            stored = h._byte(unit.u, ad.RAM_M_POWER)
            length = lamp.length
            cmd = h._byte(unit.u, COMMAND)
            count = len(lamp.branches)
            # An immediate D5 can arrive before the next background
            # selector pass. B4 itself must have refreshed the width.
            first = release(unit) if high else lamp.feed(b"\xd5\x19")
            # A second copy must not be able to consume an already used round,
            # even if the lamp reports ready again.
            h._put(unit.u, READY, 1)
            duplicate = release(unit)
            assert duplicate is None and len(lamp.branches) == count + int(first is not None)
            assert len(lamp.calls) <= 1
            if high and first == "HSS":
                assert lamp.enabled == [1, 0] and len(lamp.compares) == 101
                assert len(set(lamp.compares[1:])) == 1 and lamp.periods == [840] * 101
            elif first == "REG":
                assert lamp.gates == [True, False] and len(lamp.widths) == 1
                assert not lamp.enabled
            elif first is None:
                assert not lamp.gates and not lamp.enabled
            yield dict(profile=profile, head=head, subtype=sub, phase=phase, high=high,
                       request=code, stored=stored, command=cmd, hold=hold, fifo=length,
                       output=first, duplicate=duplicate, pulse=lamp.widths[0] if first == "REG" else None,
                       startup=lamp.compares[0] if lamp.compares else None,
                       sustain=lamp.compares[-1] if lamp.compares else None)


class ManualRelease(unittest.TestCase):
    def test_invalid_manual_cannot_reuse_the_ttl_width(self):
        for extended, invalid in product((False, True), ("off", "limit", "adc")):
            with self.subTest(extended=extended, invalid=invalid):
                image = _image("ad200proii_mask", unlock_1024=extended)
                unit = receiver(image, 0)
                unit.feed("a90ab100", "a90ae5a0", "a950b402")
                self.assertGreater(unit.read(0x2000004E, 2), 0)
                unit.feed("a950b300", "a90ab101", "a90abcff" if invalid == "off" else "a90abc20")
                if invalid == "limit":
                    h._put(unit.u, ad.RAM_M_POWER, 101 if extended else 91)
                if invalid == "adc":
                    unit.u.mem_write(0x20000046, bytes(2))
                unit.feed("a950b402")
                self.assertEqual(unit.read(0x2000004E, 2), 0)
                self.assertEqual(unit.read(COMMAND, 1), 0)
                unit.feed("d519", "d519")
                self.assertFalse(unit.r.gates)
                self.assertFalse(unit.r.enabled)

    def test_immediate_manual_after_ttl(self):
        image = _image("ad200proii_mask", unlock_8192=True)
        for profile, sample, level in product(range(1, 8), ("a90ab968", "a90ae5a0"), (0, 30, 80, 110)):
            with self.subTest(profile=profile, sample=sample, level=level):
                unit = receiver(image, 0, profile)
                unit.feed("a90ab100", sample, "a950b402", "d519")
                self.assertEqual(len(unit.r.widths), 1)
                h._put(unit.u, READY, 1)
                unit.feed("a950c003", "a90ab101", f"a90abc{level:02x}", "a950b300", "a950b402")
                expected = ad._query_pulse(image, level, 0, head=1, sub=6)[0]
                self.assertEqual(unit.read(0x2000004E, 2), expected)
                unit.feed("d519", "d519")
                self.assertEqual(unit.r.branches, ["REG", "REG"])
                self.assertEqual(unit.r.widths[1:], [expected])

    def test_same_lamp_normal_high_normal(self):
        for limit in (90, 100, 130):
            image = _image("ad200proii_mask", unlock_1024=limit >= 100, unlock_8192=limit == 130)

            @lru_cache(maxsize=None)
            def local(head, sub, code):
                return ad._query_pulse(image, code, 0, head=head, sub=sub)[0]

            for profile, (head, sub) in product(range(1, 8), HEADS):
                with self.subTest(limit=limit, profile=profile, head=head, sub=sub):
                    for row in rounds(image, profile, head, sub):
                        code = min(row["request"], limit)
                        self.assertEqual(row["stored"], code, row)
                        if row["high"]:
                            self.assertEqual(row["output"], "HSS", row)
                            self.assertEqual(row["fifo"], 1 if profile in (2, 4, 5, 7) else 4)
                            if code >= 70:
                                self.assertEqual(row["startup"], 42)
                                self.assertEqual(row["sustain"], 42 - (code - 67) // 6)
                        else:
                            self.assertEqual(row["output"], "REG", row)
                            self.assertEqual(row["pulse"], local(head, sub, code))
                            self.assertGreater(row["pulse"], 0)
                            self.assertEqual(row["command"], 10)
                            if row["phase"] == 2 and profile in (3, 4, 5, 7):
                                self.assertEqual(row["hold"], 40)

    def test_special_head_and_od_restrictions(self):
        image = _image("ad200proii_mask", unlock_8192=True)
        for sub in (5, 6):
            for row in rounds(image, 3, 1, sub, (130, 254, 255, 0, 131, 253)):
                with self.subTest(row=row):
                    code = row["request"]
                    if code in (131, 253, 255):
                        self.assertEqual(row["stored"], 255)
                        self.assertIsNone(row["output"])
                        continue
                    if code == 130 and sub == 5:
                        self.assertEqual(row["stored"], 100 if row["phase"] == 0 else 70)
                    if code in (254, 0) and not row["high"]:
                        # HSS hold and subtype 5 still veto OD.
                        od = code == 254 and not row["hold"] and sub != 5
                        self.assertEqual(row["pulse"], 8480 if od else 5300)
                    self.assertEqual(row["output"], "HSS" if row["high"] else "REG")

    def test_hold_alone_never_arms_an_output(self):
        image = _image("ad200proii_mask", unlock_8192=True)
        for event in ("cancel", "not_ready", "off", "early", "bad_sync", "changed_group"):
            with self.subTest(event=event):
                unit = receiver(image, 1, 3, ttl=False)
                unit.feed("a90ab101", "a90abc82", "a950b402")
                self.assertEqual(release(unit), "HSS")
                self.assertEqual(h._byte(unit.u, READY), 0)
                unit.r.gates.clear()
                unit.r.enabled.clear()
                if event != "not_ready":
                    h._put(unit.u, READY, 1)
                unit.feed("a950b300", "a90ab101", "a90abc82")
                self.assertEqual(h._byte(unit.u, ad.RAM_SLAVE_HSS), 40)
                if event == "changed_group":
                    h._put(unit.u, ad.RAM_RF_GROUP, 11)
                elif event in ("cancel", "off", "bad_sync"):
                    unit.feed({"cancel": "a950b400", "off": "a90abcff", "bad_sync": "a950b3ff"}[event])
                if event != "early":
                    unit.feed("a950b402")
                rejected(unit)


if __name__ == "__main__":
    unittest.main()
