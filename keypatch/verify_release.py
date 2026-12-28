"""Addressed preparation, cancellation and the final receiver output."""

import unittest
from itertools import product

from families import proii_rx
from verify_multi import Train, _image, h
from verify_trigger_contact import advance

ad = h.ad


def receiver(image, high, profile=3, ttl=True, standard=False):
    lamp = h._Receiver(
        image, group=10, brand_id=profile, ttl=ttl, trace_regular=True, trace_hss=True
    )
    if standard:
        h._put(lamp.u, ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
    unit = Train(None, rx=lamp)
    unit.feed(f"a950c0{profile:02x}", f"a950b30{high}")
    return unit


def release(unit):
    unit.calculate()
    cmd = "d5" if unit.r.length == 1 else "d519"
    return unit.r.feed(bytes.fromhex(cmd))


def rejected(unit):
    for _ in range(2):
        assert not release(unit), unit.r.branches
    assert not unit.r.gates and not unit.r.enabled, (unit.r.gates, unit.r.enabled)


def radio_ticks(lamp, count):
    """Run the native FIFO timeout, separate from the millisecond clock."""
    from unicorn.arm_const import UC_ARM_REG_PC as PC
    from unicorn.arm_const import UC_ARM_REG_SP as SP

    h._put(lamp.u, 0x20000008, 1)  # wireless receiver
    for _ in range(count):
        ad._call(lamp.u, lamp.end, 0x0801A1F8)
        assert lamp.u.reg_read(PC) == lamp.end and lamp.u.reg_read(SP) == 0x1000E000


def matrix(image):
    levels = dict(
        cancel=["a90ab977"],
        invalid=["a90ab977"],
        missing=[],
        other=["a90bb996", "a90be580"],
        off=["a90abcff"],
        broadcast=["a950e501"],
        early=["a90ab977"],
        direct=["a90ae598"],
        both=["a90ab977", "a90ae598"],
        reverse=["a90ae598", "a90ab977"],
        standard=["a90ab977"],
    )
    for high, profile, standard, scenario in product(
        (0, 1), range(1, 8), (0, 1), levels
    ):
        unit = receiver(image, high, profile, standard=standard)
        expect = scenario in ("early", "both", "reverse", "standard") or (
            scenario == "direct" and not standard
        )
        if scenario == "invalid":
            unit.feed("a950b3ff")
        unit.feed(*levels[scenario])
        if scenario == "early":
            rejected(unit)
            assert unit.read(0x20000048, 1) == 1
        if scenario == "cancel":
            unit.feed("a950b400")
        unit.feed("a950b402")
        if expect:
            assert unit.r.state()[4] == (
                152
                if not standard and scenario in ("direct", "both", "reverse")
                else 119
            )
            assert release(unit) == ("HSS" if high else "REG"), (
                high,
                profile,
                scenario,
                unit.r.state(),
            )
            assert release(unit) is None
            assert unit.r.enabled == [1, 0] if high else unit.r.gates == [True, False]
        else:
            rejected(unit)
        yield dict(
            sync=high,
            profile=profile,
            standard=standard,
            scenario=scenario,
            output=unit.r.branches,
        )


class Release(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(len(list(matrix(_image("ad200proii_mask")))), 308)

    def test_old_n_meter_before_b3(self):
        image = _image("ad200proii_mask")
        for high, standard, scenario in product(
            (0, 1),
            (0, 1),
            (
                "good",
                "no-mode",
                "no-profile",
                "miss",
                "other",
                "cancel",
                "stale",
                "changed",
                "fresh",
                "wrap",
            ),
        ):
            u = Train(
                None,
                rx=h._Receiver(
                    image,
                    group=10,
                    brand_id=2,
                    ttl=True,
                    trace_hss=True,
                    trace_regular=not high,
                ),
            )
            if standard:
                h._put(u.u, ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
            advance(u.r, 0xFFFFFFF8)
            if scenario != "no-profile":
                u.feed("a950c002")
            if scenario != "no-mode":
                u.feed("a90ab100")
            if scenario != "miss":
                u.feed("a950e030")
                if scenario == "other":
                    u.feed("a90bb958", "a90be584")
                else:
                    u.feed("a90ab958", "a90ae584")
            if scenario == "cancel":
                u.feed("a950b400")
            if scenario == "changed":
                h._put(u.u, ad.RAM_RF_CH, 7)
            if scenario in ("stale", "fresh", "wrap"):
                advance(u.r, 250 if scenario == "wrap" else 251)
            u.feed(f"a950b30{high}")
            if scenario == "fresh":
                u.feed("a90ab943")
            u.feed("a950b402")
            if scenario not in ("good", "wrap", "fresh"):
                rejected(u)
                continue
            self.assertEqual(
                u.r.state()[4], 67 if scenario == "fresh" else 88 if standard else 132
            )
            self.assertEqual(
                h._byte(u.u, ad.RAM_NTTL_STATE + 6),
                int(not standard and scenario != "fresh"),
            )
            self.assertEqual(release(u), "HSS" if high else "REG")
            # A second round without the prefix cannot inherit the shot.
            u.feed("a950b300", "a950b402")
            self.assertIsNone(release(u))

    def test_fast_fifo(self):
        image = _image("ad200proii_mask")
        for value in range(256):
            u = receiver(image, 1, profile=(2, 4, 5, 7)[value % 4])
            u.feed("a90ab944", "a950b402")
            self.assertEqual(u.r.length, 1)
            n = len(u.r.reads)
            shot = u.r.feed(bytes([value]))
            self.assertEqual(u.r.reads[n:], [1])
            self.assertEqual(shot, "HSS" if value == 213 else None)
            self.assertEqual(u.r.enabled, [1, 0] if value == 213 else [])
            self.assertEqual(u.r.state()[2], 0)
            self.assertEqual(u.r.length, 4)
            self.assertIsNone(u.r.feed(b"\xd5\x19"))
        for profile, cmd in product((2, 4, 5, 7), ("a950b400", "d5")):
            u = receiver(image, 1, profile)
            u.feed("a90ab944", "a950b402")
            u.r.so_busy = cmd == "d5"
            n = len(u.r.reads)
            u.feed(cmd)
            self.assertEqual(u.r.reads[n:], [] if u.r.so_busy else [1])
            self.assertFalse(u.r.enabled)
            self.assertEqual(u.r.length, 4)
            self.assertEqual(u.r.state()[2], 0)
            u.r.so_busy = False
            u.feed("a950b301", "a90ab955", "a950b402")
            self.assertEqual(release(u), "HSS")

    def test_fast_claim_after_address_change(self):
        image = _image("ad200proii_mask")
        for profile, linear, field in product(
            range(1, 8), (0, 1), (ad.RAM_RF_GROUP, ad.RAM_RF_CH, ad.RAM_RF_ID)
        ):
            with self.subTest(profile=profile, linear=linear, field=hex(field)):
                unit = receiver(image, 1, profile)
                unit.feed("a90ab100", "a90ae598" if linear else "a90ab944", "a950b402")
                self.assertEqual(unit.r.length, 1 if profile in (2, 4, 5, 7) else 4)
                saved = h._byte(unit.u, field)
                h._put(unit.u, field, saved ^ 1)
                self.assertIsNone(release(unit))
                h._put(unit.u, field, saved)
                rejected(unit)  # returning to the old address cannot revive D5
                unit.feed("a950b300", "a90ab100", "a90ab955", "a950b402")
                self.assertEqual(release(unit), "REG")

    def test_fast_expiration_and_last_valid_tick(self):
        for ar, profile, elapsed in product((True, False), (2, 4, 5, 7), (99, 100, 101)):
            with self.subTest(ar=ar, profile=profile, elapsed=elapsed):
                unit = receiver(_image("ad200proii_mask", anti_replay=ar), 1, profile)
                unit.feed("a90ab944", "a950b402")
                self.assertEqual(unit.read(0x2000006C, 1), 100)
                radio_ticks(unit.r, elapsed)
                self.assertEqual(unit.read(0x2000006C, 1), max(0, 100 - elapsed))
                if elapsed < 100:
                    self.assertEqual(unit.r.length, 1)
                    self.assertEqual(release(unit), "HSS")
                else:
                    self.assertEqual(unit.r.length, 4)
                    self.assertEqual(unit.r.state()[2], 0)
                    rejected(unit)
                    self.assertEqual(unit.r.reads[-2:], [4, 4])
                # A delayed ordinary main must survive any leftover timer.
                h._put(unit.u, 0x20000048, 1)
                unit.feed("a950b300", "a90ab966", "a950b402")
                h._put(unit.u, 0x2000006C, 1)
                radio_ticks(unit.r, 1)
                advance(unit.r, 30000)
                self.assertEqual(release(unit), "REG")

    def test_early_bank_cannot_finish_a_previous_exposure(self):
        image = _image("ad200proii_mask")
        for armed, linear, next_bank in product((False, True), (0, 1), (
            ("a950b408",),
            ("a950b408", "a950c003", "a90ab100", "a90abcff"),
            ("a950b408", "a950c003", "a90ab100", "a90abcff", "a90ae588"),
        )):
            with self.subTest(armed=armed, linear=linear, next_bank=next_bank):
                unit = receiver(image, 0)
                unit.feed("a90ab100", "a90ae598" if linear else "a90ab955")
                if armed:
                    unit.feed("a950b402")
                unit.feed(*next_bank, "a950b402")
                rejected(unit)
                unit.feed("a950b300", "a90ab100", "a90ab966", "a950b402")
                self.assertEqual(unit.r.state()[4], 0x66)
                self.assertEqual(release(unit), "REG")

    def test_phase_and_identity(self):
        image = _image("ad200proii_mask")
        for high, ttl in product((0, 1), (False, True)):
            for field in [ad.RAM_RF_GROUP, ad.RAM_RF_CH, ad.RAM_RF_ID]:
                u = receiver(image, high, ttl=ttl)
                u.feed("a90ab977" if ttl else "a90abc32")
                h._put(u.u, field, h._byte(u.u, field) + 1)
                u.feed("a950b402")
                rejected(u)
            for delay in (250, 251):
                unit = receiver(image, high, ttl=ttl)
                advance(unit.r, 0xFFFFFFFE)
                unit.feed(f"a950b30{high}", "a90ab977" if ttl else "a90abc32")
                advance(unit.r, delay)
                unit.feed("a950b402")
                if delay == 250:
                    self.assertEqual(release(unit), "HSS" if high else "REG")
                else:
                    rejected(unit)
            for split in range(3):
                u = receiver(image, high, ttl=ttl)
                if split:
                    u.feed("a90ab977" if ttl else "a90abc32")
                if split == 2:
                    u.feed("a950b402")
                u.feed("a950b400")
                rejected(u)
                u.feed(f"a950b30{high}", "a90ab978" if ttl else "a90abc32", "a950b402")
                self.assertEqual(release(u), "HSS" if high else "REG")


if __name__ == "__main__":
    unittest.main()
