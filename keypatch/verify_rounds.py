"""Deterministic camera and receiver scheduling, without hardware or a wall clock."""

import unittest
from itertools import permutations, product

from exposure import (
    LOCAL,
    SYNCS,
    Edge,
    MeasurementWindow,
    Meter,
    Target,
    choose_measurement,
    pulses,
)


class Rounds(unittest.TestCase):
    def test_order_and_channel_readiness(self):
        for sync, protocol, early, local, remote in product(
            SYNCS, ("standard", "linear"), range(2), range(2), range(2)
        ):
            m = Meter()
            seq = m.begin(sync, protocol, now_ms=10)
            requested = {
                LOCAL: Target.linear(152),
                "A": Target.linear(120),
                "B": Target.linear(104),
            }
            edge = Edge(bool(local), bool(remote), frozenset("B"))
            if not early:
                self.assertEqual(m.arm(seq, requested, now_ms=20), "armed")
            result = m.latch(seq, edge, now_ms=30)
            if not (local or remote):
                self.assertEqual(result, "no_main")
                self.assertIsNone(m.pending)
                continue
            if early:
                self.assertEqual(result, "queued")
                self.assertEqual(m.latch(seq, Edge(), now_ms=39), "duplicate")
                result = m.arm(seq, requested, now_ms=40)
            self.assertEqual(result, "dispatch")
            self.assertEqual(m.arm(seq, {}, now_ms=45), "duplicate")
            self.assertFalse(m.last)
            self.assertTrue(
                m.finish(seq, main=True, ready=True, fired=set(requested), now_ms=50)
            )
            self.assertEqual(
                set(m.last),
                ({LOCAL} if local else set()) | ({"B"} if remote else set()),
            )
            self.assertEqual(m.latch(seq, edge, now_ms=51), "stale")
            self.assertFalse(
                m.finish(seq, main=True, ready=True, fired={"A"}, now_ms=52)
            )

    def test_wrap_expiry_and_cancellation(self):
        m = Meter()
        a = Target.metered(-4, 1)
        seq = m.prepare({"A": a}, "REAR", "linear", now_ms=0xFFFFFFFE, rear_ms=3000)
        self.assertEqual(m.latch(seq, Edge(), now_ms=3248), "dispatch")
        self.assertTrue(m.finish(seq, main=True, ready=True, fired={"A"}, now_ms=3248))
        for phase in ("latch", "arm", "finish", "cancel", "invalid"):
            seq = m.begin("REAR", "linear", now_ms=0xFFFFFFFE)
            self.assertFalse(m.cancel(seq - 1))
            if phase == "latch":
                self.assertEqual(m.latch(seq, Edge(), now_ms=249), "expired")
            else:
                self.assertEqual(m.latch(seq, Edge(), now_ms=0), "queued")
                if phase == "arm":
                    self.assertEqual(m.arm(seq, {}, now_ms=249), "expired")
                elif phase == "finish":
                    self.assertEqual(
                        m.arm(seq, {"A": Target.linear(72)}, now_ms=2), "dispatch"
                    )
                    self.assertFalse(
                        m.finish(seq, main=True, ready=True, fired={"A"}, now_ms=249)
                    )
                elif phase == "cancel":
                    self.assertTrue(m.cancel(seq))
                else:
                    with self.assertRaises(ValueError):
                        m.arm(seq, {"0": a}, now_ms=3)
            self.assertIsNone(m.pending)
            self.assertEqual(m.lookup("A", "REAR", "linear").command, a)
        self.assertIsNone(m.lookup("A", "FRONT", "linear"))
        self.assertIsNone(m.lookup("A", "REAR", "standard"))
        self.assertIsNone(m.lookup(LOCAL, "REAR", "linear"))

    def test_grouping(self):
        def resolve(*frames, standard=False):
            return choose_measurement(
                [bytes.fromhex(p) for p in frames], address=11, standard_only=standard
            )

        begin, end, cancel = "a950b300", "a950b402", "a950b400"
        standard, direct = "a90bb987", "a90be598"
        for seq in permutations((standard, direct, "a950e502", "a90ae580", "a90bd20a")):
            self.assertEqual(resolve(begin, *seq, end), (229, 152))
            self.assertEqual(resolve(begin, *seq, end, end, standard=True), (185, 135))
        self.assertIsNone(resolve(begin, direct))
        self.assertIsNone(resolve(begin, direct, cancel))
        self.assertIsNone(resolve("a950b3ff", direct, end))
        self.assertEqual(resolve(begin, direct, begin, standard, end), (185, 135))
        self.assertEqual(resolve(begin, direct, end, standard), (185, 135))
        w = MeasurementWindow()
        for owner, frame in (
            (1, begin),
            (1, direct),
            (2, begin),
            (2, standard),
            (1, direct),
            (1, end),
            (2, end),
        ):
            w.feed(bytes.fromhex(frame), address=11, standard_only=False, owner=owner)
        self.assertIsNone(w.take(owner=1))
        self.assertEqual(w.take(owner=2), (185, 135))
        self.assertIsNone(w.take(owner=2))

    def test_phases_and_frequency(self):
        self.assertEqual(pulses("REAR", rear_ms=1500), (1500000,))
        self.assertFalse(pulses("REAR", rear_ms=1500, cancel_us=1499999))
        for sync in ("FRONT", "HSS", "TEST", "PREFLASH"):
            self.assertEqual(pulses(sync), (0,))
            self.assertFalse(pulses(sync, cancel_us=0))
        for n, hz in product(range(1, 41), range(1, 101)):
            seq = pulses("MULTI", times=n, hz=hz)
            self.assertEqual(len(seq), n)
            for i, t in enumerate(seq):
                self.assertLessEqual(abs(t * hz - i * 1000000) * 2, hz)
            self.assertEqual(
                pulses("MULTI", times=n, hz=hz, cancel_us=seq[-1]), seq[:-1]
            )
        for args in (dict(hz=True), dict(times=41), dict(hz=0), dict(cancel_us=-1)):
            with self.assertRaises(ValueError):
                pulses("MULTI", **args)


if __name__ == "__main__":
    unittest.main()
