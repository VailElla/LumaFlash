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


class RadioOne(h._Receiver):
    """Run the AD200 Pro II channel-prefixed radio through its native IRQ."""

    def __init__(self, image, *, group=10):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR as LR
        from unicorn.arm_const import UC_ARM_REG_PC as PC
        from unicorn.arm_const import UC_ARM_REG_R0 as R0
        from unicorn.arm_const import UC_ARM_REG_R1 as R1
        from unicorn.arm_const import UC_ARM_REG_R5 as R5

        super().__init__(image, ttl=True, group=group, trace_hss=True, trace_regular=True)
        self.bits = []
        h._put(self.u, 0x200009C4, 6)  # RF1 channel mirror

        def packet(cpu, pc, size, unused):
            assert cpu.reg_read(R1) == 5
            self.reads.append(5)
            cpu.mem_write(cpu.reg_read(R0), (b"\x06" + self.frame).ljust(5, b"\0")[:5])
            cpu.reg_write(PC, cpu.reg_read(LR) | 1)

        def pin(cpu, pc, size, unused):
            shift = cpu.reg_read(R5) - 1
            assert 0 <= shift <= 7
            self.bits.append(shift)
            value = (self.frame[0] >> shift) & 1
            cpu.mem_write(0x40020810, (value << 10).to_bytes(4, "little"))

        def deselect(cpu, pc, size, unused):
            cpu.mem_write(0x40020810, bytes(4))

        for pc, fn in ((0x08017120, packet), (0x08017240, pin), (0x08017368, deselect)):
            self.u.hook_add(UC_HOOK_CODE, fn, begin=pc, end=pc)

    def feed(self, frame, *, busy=False):
        from unicorn.arm_const import UC_ARM_REG_PC as PC
        from unicorn.arm_const import UC_ARM_REG_SP as SP

        self.frame = frame
        self.bits.clear()
        self.u.mem_write(0x40020810, (int(busy) << 10).to_bytes(4, "little"))
        n = len(self.branches)
        ad._call(self.u, self.end, 0x08016EA4)
        assert self.u.reg_read(PC) == self.end and self.u.reg_read(SP) == 0x1000E000
        if self.bits:
            assert self.bits == list(range(7, -1, -1))
            self.reads.append(1)
        return self.branches[n] if len(self.branches) > n else None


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
    def test_rf1_fast_byte_and_recovery(self):
        image = _image("ad200proii_mask")
        for value in range(256):
            lamp = RadioOne(image)
            profile = (2, 4, 5, 7)[value % 4]
            for frame in (f"a950c00{profile}", "a950b301", "a90ab100", "a90ab958", "a950b402"):
                self.assertIsNone(lamp.feed(bytes.fromhex(frame)))
            self.assertEqual(lamp.state()[2], 26)
            self.assertEqual(lamp.feed(bytes([value])), "HSS" if value == 0xD5 else None)
            self.assertEqual(lamp.reads[-1], 1)
            self.assertEqual(lamp.state()[2], 0)
            self.assertIsNone(lamp.feed(b"\xd5\x19"))
            self.assertEqual(lamp.reads[-1], 5)
            if value != 0xD5:
                self.assertFalse(lamp.enabled or lamp.gates)
                for frame in ("a950c003", "a950b300", "a90ab100", "a90ab944", "a950b402"):
                    self.assertIsNone(lamp.feed(bytes.fromhex(frame)))
                self.assertEqual(lamp.feed(b"\xd5\x19"), "REG")

    def test_rf1_lost_main_and_address_change(self):
        image = _image("ad200proii_mask")
        for event in ("busy", "timeout", ad.RAM_RF_GROUP, ad.RAM_RF_CH, ad.RAM_RF_ID):
            with self.subTest(event=event):
                lamp = RadioOne(image)
                for frame in ("a950c002", "a950b301", "a90ab100", "a90ae598", "a950b402"):
                    self.assertIsNone(lamp.feed(bytes.fromhex(frame)))
                self.assertEqual(lamp.state()[2], 26)
                if isinstance(event, int):
                    h._put(lamp.u, event, h._byte(lamp.u, event) ^ 1)
                if event == "timeout":
                    radio_ticks(lamp, 100)
                self.assertIsNone(lamp.feed(b"\xd5", busy=event == "busy"))
                if event == "busy":
                    self.assertFalse(lamp.bits)
                if isinstance(event, int):
                    h._put(lamp.u, event, h._byte(lamp.u, event) ^ 1)
                self.assertEqual(lamp.state()[2], 0)
                self.assertIsNone(lamp.feed(b"\xd5\x19"))
                self.assertFalse(lamp.enabled or lamp.gates)

    def test_cases(self):
        self.assertEqual(len(list(matrix(_image("ad200proii_mask")))), 308)

    def test_broadcast_preflash_replaces_prior_energy_without_arming_a_main(self):
        image = _image("ad200proii_mask")
        for high, sample, fresh in product((0, 1), ("a90ab966", "a90ae598"), (False, True)):
            with self.subTest(high=high, sample=sample, fresh=fresh):
                unit = receiver(image, high)
                unit.feed(sample, "a950b944")
                if fresh:
                    unit.feed("a90ab985")
                unit.feed("a950b402")
                if fresh:
                    self.assertEqual(unit.r.state()[4], 0x85)
                    self.assertEqual(release(unit), "HSS" if high else "REG")
                else:
                    rejected(unit)

    def test_lost_ttl_mode_cannot_fire_an_earlier_manual_power(self):
        image = _image("ad200proii_mask")
        for high, standard, prefix, meter in product(
                (0, 1), (False, True), (False, True),
                (("a90ab958",), ("a90ae584",), ("a90ab958", "a90ae584"))):
            with self.subTest(high=high, standard=standard, prefix=prefix, meter=meter):
                unit = receiver(image, 0, ttl=False, standard=standard)
                unit.feed("a90ab101", "a90abc1f", "a950b402")
                self.assertEqual(release(unit), "REG")
                h._put(unit.u, 0x20000048, 1)
                unit.r.gates.clear()
                unit.feed("a950c002")
                if prefix:
                    unit.feed(*meter, f"a950b30{high}")
                else:
                    unit.feed(f"a950b30{high}", *meter)
                unit.feed("a950b402")
                rejected(unit)
                self.assertEqual(h._byte(unit.u, ad.RAM_M_POWER), 31)
                # The conflict belongs to one bank. ONE can still use
                # the saved manual level when the next shot has no meter.
                unit.feed("a950b300", "a950b402")
                self.assertEqual(release(unit), "REG")

    def test_new_camera_profile_retires_an_armed_manual_main(self):
        image = _image("ad200proii_mask")
        for high, profile in product((0, 1), range(1, 8)):
            unit = receiver(image, high, ttl=False)
            unit.feed("a90ab101", "a90abc1f", "a950b402", f"a950c00{profile}")
            rejected(unit)
            unit.feed("a950b300", "a90ab101", "a90abc21", "a950b402")
            self.assertEqual(release(unit), "REG")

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
            if cmd == "a950b400":
                # With just A9 in the FIFO even a cancel is
                # indistinguishable from a change of camera scale.
                u.feed("a950b301", "a90ab955", "a950b402")
                rejected(u)
                u.feed(f"a950c0{profile:02x}")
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

    def test_property_during_a_temporary_address_change(self):
        from unicorn.arm_const import UC_ARM_REG_PC as PC
        from unicorn.arm_const import UC_ARM_REG_PRIMASK as MASK
        from unicorn.arm_const import UC_ARM_REG_SP as SP

        image = _image("ad200proii_mask")
        for radio, high, field, armed, props in product(
            (ad.RF1_RX_FN, ad.RF2_RX_FN), (0, 1), ad.GROUP_SITES, (False, True),
            (("b999",), ("e591",), ("bc43",), ("b101", "bc43")),
        ):
            with self.subTest(radio=hex(radio), high=high, field=hex(field), armed=armed, props=props):
                ttl = props[0] != "bc43"
                unit = receiver(image, high, profile=3, ttl=ttl)
                unit.feed("a90ab944" if ttl else "a90abc19")
                if armed:
                    unit.feed("a950b402")
                saved = h._byte(unit.u, field)
                h._put(unit.u, field, saved ^ 1)
                group = h._byte(unit.u, ad.RAM_RF_GROUP)
                for prop in props:
                    key, value = bytes.fromhex(prop)
                    mask = unit.u.reg_read(MASK)
                    ad._call(unit.u, unit.r.end, radio, {0: group, 1: key, 2: value})
                    self.assertEqual(unit.u.reg_read(PC), unit.r.end)
                    self.assertEqual(unit.u.reg_read(SP), 0x1000E000)
                    self.assertEqual(unit.u.reg_read(MASK), mask)
                h._put(unit.u, field, saved)
                if not armed:
                    unit.feed("a950b402")
                rejected(unit)
                unit.feed("a950b300", "a90ab100", "a90ab955", "a950b402")
                self.assertEqual(unit.r.state()[4], 0x55)
                self.assertEqual(release(unit), "REG")

    def test_temporary_address_change_inside_the_n_prefix(self):
        image = _image("ad200proii_mask")
        for high, field, split in product((0, 1), ad.GROUP_SITES, range(3)):
            with self.subTest(high=high, field=hex(field), split=split):
                unit = Train(None, rx=h._Receiver(
                    image, group=10, brand_id=2, ttl=True, trace_hss=True, trace_regular=True,
                ))
                unit.feed("a950c002")
                saved = h._byte(unit.u, field)
                for i, prop in enumerate(("b100", "b958", "e584")):
                    h._put(unit.u, field, saved ^ int(split == i))
                    group = h._byte(unit.u, ad.RAM_RF_GROUP)
                    unit.feed(f"a9{group:02x}{prop}")
                h._put(unit.u, field, saved)
                unit.feed(f"a950b30{high}", "a950b402")
                rejected(unit)
                unit.feed("a950c002", "a90ab100", "a90ab958", "a90ae584", f"a950b30{high}", "a950b402")
                self.assertEqual(release(unit), "HSS" if high else "REG")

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

    def test_first_packet_during_fast_wait_is_not_a_new_header(self):
        image = _image("ad200proii_mask")
        for profile, delay, settings in product(
            (2, 4, 5, 7), (0, 99, 100), (
                ("a90ab100", "a90ab944"), ("a90ab100", "a90ae598"), ("a90ab101", "a90abc30"),
            ),
        ):
            with self.subTest(profile=profile, delay=delay, settings=settings):
                unit = receiver(image, 1, profile)
                unit.feed("a90ab100", "a90ab934", "a950b402")
                radio_ticks(unit.r, delay)
                unit.feed("a950b300")
                # At one byte the receiver saw A9 only. Later parameters
                # cannot recover the missing sync value from that byte.
                self.assertEqual(unit.r.reads[-1], 1 if delay < 100 else 4)
                unit.feed("a950c003", *settings, "a950b402")
                if delay < 100:
                    rejected(unit)
                    unit.feed("a950b300", "a950c003", *settings, "a950b402")
                self.assertEqual(release(unit), "REG")
                self.assertFalse(unit.r.enabled)

    def test_truncated_profile_cannot_reuse_the_previous_scale(self):
        image = _image("ad200proii_mask")
        for profile, standard, linear, high in product((2, 4, 5, 7), (0, 1), (0, 1), (0, 1)):
            with self.subTest(profile=profile, standard=standard, linear=linear, high=high):
                unit = receiver(image, 1, profile, standard=standard)
                unit.feed("a90ab100", "a90ab944", "a950b402", "a950c003")
                self.assertEqual(unit.r.reads[-1], 1)
                frames = ["a90ab100", "a90ab966"]
                if linear:
                    frames.append("a90ae598")
                    if high:
                        frames.append("a950c001")
                frames.append("a950b402")
                unit.feed(f"a950b30{high}", *frames)
                result = "HSS" if high else "REG"
                if linear and not standard:
                    self.assertEqual(unit.r.state()[4], 0x98)
                    self.assertEqual(release(unit), result)
                else:
                    rejected(unit)
                # An intact profile and a fresh round always recover.
                h._put(unit.u, 0x20000048, 1)
                widths = len(unit.r.widths)
                compares = len(unit.r.compares)
                unit.feed("a950c003", f"a950b30{high}", "a90ab100", "a90ab966", "a950b402")
                self.assertEqual(release(unit), result)
                clean = receiver(image, high, 3, standard=standard)
                clean.feed("a90ab100", "a90ab966", "a950b402")
                self.assertEqual(release(clean), result)
                self.assertEqual(unit.r.widths[widths:], clean.r.widths)
                self.assertEqual(unit.r.compares[compares:], clean.r.compares)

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

    def test_late_off_revokes_only_the_addressed_sample(self):
        image = _image("ad200proii_mask")
        for high, sample, event in product(
            (0, 1), (("a90ab944",), ("a90ae598",), ("a90ab944", "a90ae598")),
            ("fallback", "off", "armed off", "other", "new ttl", "new m"),
        ):
            with self.subTest(high=high, sample=sample, event=event):
                unit = receiver(image, high, profile=3)
                unit.feed("a90ab100", "a90abcff", *sample)
                if event == "off":
                    unit.feed("a90abcff")
                unit.feed("a950b402")
                if event in ("armed off", "other", "new ttl", "new m"):
                    unit.feed({"armed off": "a90abcff", "other": "a90bbcff",
                               "new ttl": "a90ab100", "new m": "a90ab101"}[event])
                if event in ("fallback", "other"):
                    self.assertEqual(release(unit), "HSS" if high else "REG")
                else:
                    rejected(unit)
                    unit.feed("a950b300", "a90ab100", "a90ab966", "a950b402")
                    self.assertEqual(release(unit), "REG")

    def test_new_profile_cannot_reinterpret_a_pending_sample(self):
        image = _image("ad200proii_mask")
        for prior, profile, armed in product(
            (("a90ab944",), ("a90ae598",), ("a90ab944", "a90ae598"), ("a90ae598", "a90ab944")),
            range(1, 8), (0, 1)
        ):
            with self.subTest(prior=prior, profile=profile, armed=armed):
                unit = receiver(image, 1, profile=3)
                unit.feed("a90ab100", *prior)
                if armed:
                    unit.feed("a950b402")
                unit.feed(f"a950c0{profile:02x}")
                if not armed:
                    unit.feed("a950b402")
                if profile == 1 and "a90ae598" in prior and not armed:
                    # The Direct EV high-speed tail intentionally
                    # selects the full packet without changing energy.
                    self.assertEqual(release(unit), "HSS")
                else:
                    rejected(unit)
                h._put(unit.u, 0x20000048, 1)
                unit.feed("a950b300", "a90ab100", "a90ab966", "a950b402")
                self.assertEqual(unit.r.state()[4], 0x66)
                self.assertEqual(release(unit), "REG")

    def test_new_settings_between_b4_and_d5(self):
        image = _image("ad200proii_mask")
        for high, ttl, standard, event in product(
            (0, 1), (0, 1), (0, 1), (
                ("a90ab930",), ("a950b930",), ("a90ae598",), ("a90abc30",),
                ("a90abcff", "a90abc30"), ("a90bb930",), ("a950e501",), ("a950b402",),
            ),
        ):
            with self.subTest(high=high, ttl=ttl, standard=standard, event=event):
                unit = receiver(image, high, profile=3, ttl=ttl, standard=standard)
                unit.feed("a90ab944" if ttl else "a90abc19", "a950b402", *event)
                # XPro II N can send B9 after its own D5. An already
                # armed lamp cannot consume that new energy on an old
                # edge. Masks, other groups and ignored E5s are inert.
                if event[0] in ("a90bb930", "a950e501", "a950b402") or (
                    standard and event[0] == "a90ae598"
                ):
                    self.assertEqual(release(unit), "HSS" if high else "REG")
                    continue
                rejected(unit)
                unit.feed("a950b300", "a90ab100", "a90ab966", "a950b402")
                self.assertEqual(unit.r.state()[4], 0x66)
                self.assertEqual(release(unit), "REG")

    def test_mode_change_cannot_inherit_an_earlier_sample(self):
        image = _image("ad200proii_mask")
        for high, sample, mode in product((0, 1), ("a90ab944", "a90ae598"), ("a90ab100", "a90ab101")):
            with self.subTest(high=high, sample=sample, mode=mode):
                unit = receiver(image, high, profile=3)
                unit.feed(sample, mode, "a950b402")
                rejected(unit)
                unit.feed("a950b300", "a90ab100", "a90ab966", "a950b402")
                self.assertEqual(release(unit), "REG")

    def test_updated_direct_energy_needs_a_fresh_b4_without_extending_the_window(self):
        image = _image("ad200proii_mask")
        for high, elapsed in product((0, 1), (0, 250, 251)):
            with self.subTest(high=high, elapsed=elapsed):
                unit = receiver(image, high)
                unit.feed("a90ae578", "a950b402")
                advance(unit.r, elapsed)
                unit.feed("a90ae598")
                rejected(unit)
                unit.feed("a950b402")
                if elapsed > 250:
                    rejected(unit)
                    continue
                self.assertEqual(release(unit), "HSS" if high else "REG")
                clean = receiver(image, high)
                clean.feed("a90ae598", "a950b402")
                self.assertEqual(release(clean), "HSS" if high else "REG")
                self.assertEqual(unit.r.widths, clean.r.widths)
                self.assertEqual(unit.r.compares, clean.r.compares)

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
