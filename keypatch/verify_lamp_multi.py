"""Re-enter the physical lamp controller, then feed its packets to two lamps."""

import unittest
from itertools import product

import verify_segment_sync as seg
import verify_speedlite_sync as speed
from verify_multi import Pair, Train, check_pair, h
from verify_panel_ui import _image

MODELS = tuple(seg.INPUT) + tuple(speed.MODELS)
LEGACY_C = ("tt350c", "v350c", "v1c", "v1proc", "v860iiic")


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
    def test_unfinished_preparation_before_legacy_multi(self):
        from verify_settings import node, protocol

        rx = _image("ad200proii_mask")
        for did in LEGACY_C:
            factory = seg.Digital if did in seg.INPUT else speed.Digital
            frames, _ = shoot(factory(did), 0, "late", 1)
            self.assertNotIn("a950b300", frames)
            for prefix in (["a950b408"], ["a950b300", "a90ae598"]):
                pair = Pair(rx)
                for unit in pair.units:
                    unit.feed(*prefix)
                native = pair.play(frames, interval_ms=500)
                for group, unit in zip("AB", native, strict=True):
                    model = node("ad200proii_mask", group=group, mode="M")
                    for i, raw in enumerate(prefix + frames):
                        model.on_rf_receive(dict(
                            payload_hex=raw, seq=i, tx_label=did, pktlen=len(raw) // 2,
                            now_ms=500 if i >= len(prefix) else 0,
                            sync_hex="", decoded=protocol.decode_frame(raw)))
                    with self.subTest(device=did, prefix=prefix, group=group):
                        self.assertEqual(len(unit["widths"]), 5 if group == "A" else 0)
                        self.assertEqual(model.flash_count, len(unit["widths"]))

    def test_lost_ttl_release_before_legacy_multi(self):
        from native_shots import shutters

        rx = _image("ad200proii_mask")
        trains = {}
        for did in LEGACY_C:
            factory = seg.Digital if did in seg.INPUT else speed.Digital
            trains[did] = shoot(factory(did), 0, "late", 1)[0]
        for first, linear in product(("x3s", "x3n", "x3pro", "xproc", "xpro2n", "x2tc"), (0, 1)):
            for high, trace in enumerate(shutters(first, all_shoot=True, linear=linear)):
                edge = next(i for i, p in enumerate(trace) if p in (b"\xd5", b"\xd5\x19"))
                # Lose B4, or lose only D5. In the latter case a fast
                # one-byte FIFO can consume the first A9 of the new bank.
                ready = trace.index(bytes.fromhex("a950b402"), 0, edge)
                for stop, delay, did in product((ready, edge), (250, 251), trains):
                    with self.subTest(first=first, high=high, linear=linear, stop=stop, delay=delay, next=did):
                        pair = Pair(rx)
                        for unit in pair.units:
                            unit.feed(*trace[:stop])
                        active, off = pair.play(trains[did], interval_ms=delay)
                        self.assertEqual((len(active["widths"]), active["hz"], active["level"]), (5, 7, 40))
                        self.assertEqual(off["widths"], [])

    def deliver_property(self, lamp, radio, frame):
        from unicorn.arm_const import UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP

        if radio is None:
            lamp.feed(frame)
            return
        h.ad._call(lamp.u, lamp.r.end, radio, dict(enumerate(bytes.fromhex(frame)[1:])))
        self.assertEqual(lamp.u.reg_read(PC), lamp.r.end)
        self.assertEqual(lamp.u.reg_read(SP), 0x1000E000)

    def test_both_radios_require_a_fresh_bank(self):
        from verify_trigger_contact import advance

        ad = h.ad
        rx = _image("ad200proii_mask")
        train = shoot(seg.Digital("tt350c"), 0, "late", 1)[0][:-1]
        cases = {
            "complete": train,
            "mode only": train[:2],
            "missing mode": [p for p in train if p != "a950b102"],
            "lost mode and power": train[:1] + train[3:],
            "lost both modes and power": [p for p in train if p[4:6] not in ("b1", "bd")],
            "lost header through power": train[3:],
            "missing power": [p for p in train if p[4:6] != "bd"],
            "missing count": [p for p in train if p[4:6] != "be"],
            "missing rate": [p for p in train if p[4:6] != "bf"],
            "other group": [p.replace("a90abd", "a90bbd") for p in train],
            "off": [p.replace("a90abd28", "a90abdff") for p in train],
            "missing B4": train[:-1],
            "expired": train,
            "changed ID": train,
            "cancelled": train + ["a950b400"],
        }
        for radio, armed, delay, name in product((ad.RF1_RX_FN, ad.RF2_RX_FN), (0, 1), (10, 500), cases):
            with self.subTest(radio=hex(radio), armed=armed, delay=delay, fault=name):
                lamp = Train(rx)
                # An old, usable Multi power must not survive a change
                # to TTL followed by loss of the next bank's group.
                lamp.prepare(3, 9, 60)
                lamp.feed("d519")
                self.assertEqual(len(lamp.finish()), 3)
                advance(lamp.r, 500)
                h._put(lamp.u, 0x20000048, 1)
                lamp.feed("a950b300", "a90ab100", "a90ab944")
                if armed:
                    lamp.feed("a950b402")
                advance(lamp.r, delay)
                for frame in cases[name]:
                    if frame == "a950b402":
                        if name == "expired":
                            advance(lamp.r, 251)
                        if name == "changed ID":
                            h._put(lamp.u, ad.RAM_RF_ID, h._byte(lamp.u, ad.RAM_RF_ID) ^ 1)
                    self.deliver_property(lamp, radio, frame)
                lamp.calculate()
                lamp.feed("d519", "d519")
                self.assertEqual(len(lamp.finish()) - 3, 5 if name == "complete" else 0)

    def test_lost_profile_and_group_off_after_unfinished_train(self):
        from verify_multi import replay
        from verify_settings import node
        from verify_trigger_contact import advance

        rx = _image("ad200proii_mask")
        for did in LEGACY_C:
            factory = seg.Digital if did in seg.INPUT else speed.Digital
            shots = [shoot(factory(did), owner, "late", 1)[0] for owner in (0, 1)]
            for group, cut in product((0, 1), (1, 2)):
                old = shots[group][:-cut]
                full = shots[1 - group]
                off = f"a9{group + 10:02x}bdff"
                self.assertIn(off, full)
                damaged = [p for p in full if p not in ("a950c001", off)]
                for frames in (full, damaged, full[4:]):
                    with self.subTest(device=did, group=group, cut=cut, frames=frames):
                        model = node("ad200proii_mask", group="AB"[group], mode="M")
                        self.assertEqual(replay(model, old + frames, "one")[0], 0)
                        for radio in (None, h.ad.RF1_RX_FN, h.ad.RF2_RX_FN):
                            lamp = Train(rx, group=group + 10)
                            lamp.feed(*old)
                            advance(lamp.r, 10)
                            for frame in frames[:-1]:
                                self.deliver_property(lamp, radio, frame)
                            lamp.calculate()
                            lamp.feed("d519", "d519")
                            self.assertFalse(lamp.finish(), radio)
                            # A complete bank can take over immediately.
                            advance(lamp.r, 10)
                            lamp.feed(*shots[group][:-1])
                            lamp.calculate()
                            lamp.feed("d519")
                            self.assertEqual(len(lamp.finish()), 3 if group else 5)

    def test_interrupted_x3_meter_cannot_release_an_old_train(self):
        from native_shots import shutters
        from verify_multi import replay
        from verify_settings import node
        from verify_trigger_contact import advance

        rx = _image("ad200proii_mask")
        full = shoot(seg.Digital("tt350c"), 0, "late", 1)[0]
        self.assertEqual(full[1:3], ["a950b102", "a90abd28"])
        for linear, high, missing in product((0, 1), (0, 1), ((), (1, 2), (1, 2, 7))):
            with self.subTest(linear=linear, high=high, missing=missing):
                trace = shutters("x3s", all_shoot=True, linear=linear)[high]
                edge = next(i for i, p in enumerate(trace) if p[0] == 0xD5)
                prefix = [p.hex() for p in trace[:edge]]
                frames = [p for i, p in enumerate(full) if i not in missing]
                lamp = Train(rx)
                lamp.prepare(3, 9, 60)
                lamp.feed("d519")
                self.assertEqual(len(lamp.finish()), 3)
                advance(lamp.r, 500)
                h._put(lamp.u, 0x20000048, 1)
                lamp.feed(*prefix)
                advance(lamp.r, 10)
                lamp.feed(*frames[:-1])
                lamp.calculate()
                lamp.feed(frames[-1])
                row = lamp.result()
                self.assertEqual(len(row["widths"]) - 3, 0 if missing else 5)
                if not missing:
                    self.assertEqual(row["level"], 40)
                model = node("ad200proii_mask", group="A", mode="M")
                self.assertEqual(replay(model, prefix + frames, "cam")[0], 0 if missing else 5)

    def test_partial_train_cannot_supply_the_next_one(self):
        from verify_multi import replay
        from verify_settings import node

        rx = _image("ad200proii_mask")
        full = shoot(seg.Digital("tt350c"), 0, "late", 1)[0]
        for cut, missing in product((1, 2), ("b1", "bd", "be", "bf", "b4", None)):
            with self.subTest(cut=cut, missing=missing):
                prefix = full[:-cut]
                frames = [p for p in full if p[4:6] != missing]
                model = node("ad200proii_mask", group="A", mode="M")
                pair = Pair(rx)
                for lamp in pair.units:
                    lamp.feed(*prefix)
                active, muted = pair.play(frames, interval_ms=10)
                self.assertEqual(len(active["widths"]), 0 if missing else 5)
                self.assertEqual(muted["widths"], [])
                pulses, _ = replay(model, prefix + frames, "one")
                self.assertEqual(pulses, len(active["widths"]))

    def test_handoff(self):
        rx = _image("ad200proii_mask")
        for d in MODELS:
            with self.subTest(device=d):
                for row in rotation(d, rx):
                    check(row)


if __name__ == "__main__":
    unittest.main()
