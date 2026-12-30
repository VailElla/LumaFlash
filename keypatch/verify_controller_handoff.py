"""Rotate native ALL transmitters on the same two powered receiver CPUs."""

from __future__ import annotations

import unittest
from itertools import product

import feature_catalog as catalog
import verify_direct_ev as ev
import verify_hss as h
import verify_key_sync as keys
import verify_receiver_groups as groups_rx
import verify_trigger_sync as touch
from dfuse import unpack_dfu
from exposure import choose_measurement
from families import proii_rx, shoot_x3
from native_shots import shutters
from shutter_replay import interrupt
from verify_panel_ui import _image
from verify_shoot import early_frame
from verify_trigger_contact import advance


def packets(frames):
    return tuple(bytes.fromhex(f) for f in frames)


def keyed(did, image, linear, high, modes, shoot=1):
    shot = keys.Shot(did, image, linear, modes, shoot)
    return packets(shot.prepare(high, phase="late"))


def traces(*, meter_b=False):
    for did in sorted(catalog.TX):
        for slot in range(7) if did in catalog.X5 else (4,):
            for linear in (1, 0):
                rows = shutters(did, all_shoot=True, slot=slot, linear=linear, meter_b=meter_b)
                for high, frames in enumerate(rows):
                    yield did, slot, linear, high, frames


def first_edge(frames):
    return next(i for i, p in enumerate(frames) if p in (b"\xd5", b"\xd5\x19"))


def receivers(image, standard=False):
    for group in (10, 11):
        lamp = h._Receiver(image, group=group, trace_hss=True, trace_regular=True)
        # D5 21 stops a separate timer after the main pulse (verify_key_sync).
        lamp.u.mem_write(0x20000924, (0x2000E300).to_bytes(4, "little"))
        if standard:
            h._put(lamp.u, h.ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
        yield lamp


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = _image("ad200proii_mask")
        n = keys.image("xpro2n")
        cls.off_a = keyed("xpro2n", n, 0, 0, (2, 1))
        cls.off_b = keyed("xpro2n", n, 0, 0, (1, 2))

    def deliver(self, lamps, frames, high, modes, elapsed=500, standard=False):
        # Deliver duplicates and trailing updates too, but judge metering at
        # the first D5. XPro II N can send another B9 *after* the pulse.
        edge = first_edge(frames)
        for address, (lamp, mode) in enumerate(zip(lamps, modes, strict=True), 10):
            advance(lamp, elapsed)
            h._put(lamp.u, 0x20000048, 1)  # recharge only; retain profile, power, mode and FIFO
            before = len(lamp.branches)
            for p in frames[:edge]:
                self.assertIsNone(lamp.feed(p))
            state = lamp.state()
            if mode in ("TTL", "no sample"):
                value = choose_measurement(frames[:edge], address=address, standard_only=standard)
                self.assertEqual(state[1] & 3, 0)
                if mode == "no sample":
                    self.assertIsNone(value)
                    self.assertEqual(state[2], 0)  # stale power may remain, but the gate must stay closed
                else:
                    self.assertIsNotNone(value)
                    self.assertEqual(state[4], value[1])
            elif mode != "OFF":
                self.assertEqual(state[1] & 3, 1)
                self.assertEqual(h._byte(lamp.u, h.ad.RAM_M_POWER), mode)
            for p in frames[edge:]:
                lamp.feed(p)
            expected = [] if mode in ("OFF", "no sample") else ["HSS" if high else "REG"]
            self.assertEqual(lamp.branches[before:], expected, (address, state, frames))

    def test_linear_tcm_from_native_shutters(self):
        """Capture on each TX, convert in Studio, replay on two live emulated receivers."""
        from exposure import Target
        from verify_shooting import act, transmit

        sources = (catalog.DOT | catalog.COMPACT | catalog.AVR |
                   catalog.X1T | catalog.X2T | {"v860iin_g3"})
        self.assertEqual(len(sources), 55)
        self.assertLessEqual(sources, catalog.TCM_GROUP | catalog.TCM_BANK)
        for did, meter_b in product(sorted(sources), (False, True)):
            group = "B" if meter_b else "A"
            address = 10 + meter_b
            rows = shutters(did, all_shoot=True, slot=4, linear=1, meter_b=meter_b)
            for high, frames in enumerate(rows):
                with self.subTest(device=did, group=group, high=high):
                    edge = first_edge(frames)
                    command, raw = choose_measurement(frames[:edge], address=address, standard_only=False)
                    self.assertEqual(command, 0xE5)
                    self.assertIn(bytes((0xA9, address, command, raw)), frames[:edge])
                    # Some segment transmitters also emit a B9 FF disabled marker.
                    other = choose_measurement(frames[:edge], address=21 - address, standard_only=False)
                    self.assertIn(other, (None, (0xB9, 0xFF)))
                    n = transmit(did, selected_groups=[group], ttl_protocol="linear",
                                 sync_mode="HSS" if high else "FRONT",
                                 groups_state={group: {"mode": "TTL", "ttl_comp": 1}})
                    seq = act(n, "prepare_exposure", e5={group: raw}, now_ms=0)["sequence"]
                    self.assertFalse(act(n, "tcm_convert", group=group)["converted"])
                    act(n, "shutter_fire", sequence=seq, now_ms=1)
                    out = act(n, "tcm_convert", group=group)
                    self.assertEqual(out["native_paths"], {"local": False,
                                     "groups": "individual" if did in catalog.X2T else "bank"})
                    self.assertEqual([r["group"] for r in out["converted"]], [group])
                    mode, power = packets(out["payloads_hex"])
                    code = Target.linear(raw).manual()
                    self.assertEqual(mode, bytes((0xA9, address, 0xB1, 1)))
                    self.assertEqual(power, bytes((0xA9, address, 0xBC, code)))
                    self.assertFalse(act(n, "tcm_convert", group=group)["converted"])

                    # Reuse the actual preparation, sync selector and release on
                    # both receiver CPUs. Substitute only the metered group.
                    manual = []
                    for p in frames:
                        if p[:2] == bytes((0xA9, address)) and p[2] in (0xB1, 0xB9, 0xE5):
                            if mode not in manual:
                                manual.extend((mode, power))
                        else:
                            manual.append(p)
                    modes = (code, "OFF")
                    if meter_b:
                        a = next(p[3] for p in frames[:edge] if p[:3] == b"\xa9\x0a\xbc")
                        modes = (a, code)
                    self.deliver(tuple(receivers(self.image)), manual, high, modes)

    def test_all_transmitters_after_mute(self):
        for standard in (False, True):
            lamps = tuple(receivers(self.image, standard))
            for did, slot, linear, high, frames in traces():
                with self.subTest(device=did, slot=slot, linear=linear, high=high, standard=standard):
                    self.deliver(lamps, self.off_a, 0, ("OFF", 50))
                    missing = standard and linear and did in shoot_x3.SITES
                    self.deliver(lamps, frames, high, ("no sample" if missing else "TTL", "OFF"),
                                 standard=standard)

    def test_b_meter_after_a_ttl_b_off(self):
        previous = keyed("xpro2n", keys.image("xpro2n"), 1, 0, (0, 2))
        for standard in (False, True):
            lamps = tuple(receivers(self.image, standard))
            for did, slot, linear, high, frames in traces(meter_b=True):
                with self.subTest(device=did, slot=slot, linear=linear, high=high, standard=standard):
                    self.deliver(lamps, previous, 0, ("TTL", "OFF"), standard=standard)
                    powers = {p[3] for p in frames[:first_edge(frames)] if p[:3] == b"\xa9\x0a\xbc"}
                    self.assertEqual(len(powers), 1)
                    level = powers.pop()
                    self.assertNotEqual(level, 255)
                    missing = standard and linear and did in shoot_x3.SITES
                    self.deliver(lamps, frames, high, (level, "no sample" if missing else "TTL"),
                                 standard=standard)

    def test_all_transmitters_after_lost_fast_main(self):
        from verify_release import radio_ticks

        # The XPro II N arms a one-byte HSS receive on both groups, but
        # loses its D5. The next controller may start with B3 itself.
        previous = keyed("xpro2n", keys.image("xpro2n"), 1, 1, (0, 1))
        setup = previous[:first_edge(previous)]
        lamps = tuple(receivers(self.image))
        for did, slot, linear, high, frames in traces():
            with self.subTest(device=did, slot=slot, linear=linear, high=high):
                for lamp in lamps:
                    advance(lamp, 500)
                    h._put(lamp.u, 0x20000048, 1)
                    for packet in setup:
                        self.assertIsNone(lamp.feed(packet))
                    self.assertEqual(lamp.length, 1)
                    radio_ticks(lamp, 100)
                    self.assertEqual((lamp.length, lamp.state()[2]), (4, 0))
                self.deliver(lamps, frames, high, ("TTL", "OFF"))

    def test_all_receiver_slots_after_mute(self):
        # Pass *both* groups through each native address filter. Preserve
        # the short per-board TTL arrays independently of the wire ID.
        for address in (10, 11):
            with self.subTest(address=address):
                self.check_receiver_slots(address)

    def test_studio_proii_mixed_groups_on_both_radios(self):
        from families.proii_direct import MANUAL_LEVEL
        from verify_studio_round import RadioLamp, models

        # Retain both CPUs across changes of camera, protocol, sync and
        # group table. The true first D5 can precede redundant metadata.
        shots = [(*row, meter_b) for meter_b in (False, True) for row in traces(meter_b=meter_b)]
        for device, image, radio, rev in models():
            for standard in (False, True):
                lamps = [RadioLamp(device, image, radio, rev, standard, address) for address in (10, 11)]
                for did, slot, linear, high, frames, meter_b in shots:
                    edge = first_edge(frames)
                    bank = frames[:edge]
                    for address, lamp in enumerate(lamps, 10):
                        context = (device, radio, rev, standard, did, slot, linear, high, address, meter_b)
                        lamp.advance(100)
                        for packet in bank:
                            self.assertFalse(lamp.receive(packet), context)
                        out = lamp.receive(frames[edge])
                        command = 26 if high else 10
                        if address == 10 + meter_b:
                            value = choose_measurement(bank, address=address, standard_only=standard)
                            self.assertEqual(h._byte(lamp.u, lamp.mode) & 3, 0, context)
                            expected = []
                            if value:
                                profile = 1 if value[0] == 0xE5 else next(
                                    p[3] for p in reversed(bank) if p[:3] == b"\xa9\x50\xc0")
                                expected = [(command, value[1], profile)]
                            self.assertEqual(out, expected, context)
                        else:
                            level = next(p[3] for p in reversed(bank)
                                         if p[:3] == bytes((0xA9, address, 0xBC)))
                            self.assertEqual(h._byte(lamp.u, 0x20000000 + MANUAL_LEVEL[device]), level, context)
                            self.assertEqual([pulse[0] for pulse in out], [] if level == 255 else [command], context)
                        self.assertEqual(lamp.command, 0, context)
                        for packet in frames[edge + 1:]:
                            self.assertFalse(lamp.receive(packet), context)
                        self.assertFalse(lamp.receive(b"\xd5\x19"), context)

    def test_ad200_channel_prefixed_radio(self):
        from verify_release import RadioOne

        for standard in (False, True):
            lamps = tuple(RadioOne(self.image, group=address) for address in (10, 11))
            for lamp in lamps:
                lamp.u.mem_write(0x20000924, (0x2000E300).to_bytes(4, "little"))
                if standard:
                    h._put(lamp.u, h.ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
            for meter_b in (False, True):
                for did, slot, linear, high, frames in traces(meter_b=meter_b):
                    with self.subTest(standard=standard, device=did, slot=slot, high=high, meter_b=meter_b):
                        missing = standard and linear and did in shoot_x3.SITES
                        ttl = "no sample" if missing else "TTL"
                        modes = (ttl, "OFF")
                        if meter_b:
                            level = next(p[3] for p in reversed(frames[:first_edge(frames)])
                                         if p[:3] == b"\xa9\x0a\xbc")
                            modes = (level, ttl)
                        self.deliver(lamps, frames, high, modes, elapsed=71, standard=standard)

    def check_receiver_slots(self, address):
        rows = []
        for did, slot, linear, high, frames in traces(meter_b=address == 11):
            pre = frames[:first_edge(frames)]
            props = [p[1:] for p in pre if len(p) == 4 and p[0] == 0xA9 and p[1] in (10, 11, 80)
                     and p[2] in (0xC0, 0xB1, 0xBC, 0xB3, 0xB9, 0xE0, 0xE1, 0xE5)]
            tag, value = choose_measurement(pre, address=address, standard_only=False)
            self.assertEqual(tag, 0xE5 if linear else 0xB9)
            profile = 1 if linear else next(v for g, k, v in reversed(props) if (g, k) == (80, 0xC0))
            rows.append(((did, slot, linear, high), props, value, profile))
        for rx in sorted(catalog.RX):
            image = _image(rx)
            handlers = (groups_rx.avr(rx, image) if rx in ev.avr_direct.RX else
                        groups_rx.thumb(rx, h._original(rx), image))
            count = 0
            for _, index, receive in handlers:
                if index != address - 10:
                    continue
                count += 1
                for context, props, value, profile in rows:
                    _, _, linear, high = context
                    slot = ev.compact_direct._slot(rx[-1], high, value) if linear and rx in ev._COMPACT else value
                    # Two successive cameras can have identical metering
                    # bytes. Make a dropped B9/E5 observable in that case.
                    receive(80, 0xC0, 2)
                    old, _ = receive(address, 0xB9, 73 if slot != 73 else 74)
                    self.assertNotEqual(old, slot, (rx, count, context))
                    receive(address, 0xB1, 1)
                    receive(address, 0xBC, 255)
                    for prop in props:
                        actual = receive(*prop)
                    if rx in ev._COMPACT:
                        self.assertEqual(actual[0], slot, (rx, count, context))
                    else:
                        self.assertEqual(actual, (value, profile), (rx, count, context))
            self.assertGreater(count, 0, rx)

    def test_two_metered_rows_after_manual_and_off(self):
        lamps = tuple(receivers(self.image))
        for did in sorted(catalog.X3 | catalog.X3_PRO | catalog.X2T | catalog.XPRO | catalog.XPRO_II):
            image = keys.image(did)
            for linear, high in product((0, 1), repeat=2):
                with self.subTest(device=did, linear=linear, high=high):
                    if did in shoot_x3.SITES:
                        radio = touch.setup(did, image, linear, ("TTL", "TTL"))
                        frame = touch.camera_frame(radio, high)
                        frames = packets(touch.replay(radio, frame, "late")["frames"])
                    else:
                        frames = keyed(did, image, linear, high, (0, 0))
                    self.deliver(lamps, self.off_b, 0, (50, "OFF"))
                    self.deliver(lamps, frames, high, ("TTL", "TTL"))

    def test_early_ttl_agrees_with_studio(self):
        from verify_settings import node, protocol

        for did in sorted(shoot_x3.SITES):
            image = _image(did)
            for linear, high in product((0, 1), repeat=2):
                with self.subTest(device=did, linear=linear, high=high):
                    radio = touch.setup(did, image, linear, ("TTL", "OFF"))
                    frame = touch.camera_frame(radio, high, "TTL", "OFF")
                    radio.feed(early_frame(did))
                    early = tuple(radio.raw)
                    main = packets(touch.replay(radio, frame, "late")["frames"])
                    lamps = tuple(receivers(self.image))
                    self.deliver(lamps, self.off_a, 0, ("OFF", 50))
                    self.deliver(lamps, early + main, high, ("TTL", "OFF"))
                    for group in "AB":
                        model = node("ad200proii_mask", group=group, mode="M")
                        for owner, frames in (("previous", self.off_a), (did, early + main)):
                            for i, packet in enumerate(frames):
                                raw = packet.hex()
                                model.on_rf_receive(dict(
                                    payload_hex=raw, seq=i, pktlen=len(packet), tx_label=owner,
                                    now_ms=10, sync_hex="", decoded=protocol.decode_frame(raw)))
                        self.assertEqual(model.mode, "TTL" if group == "A" else "OFF")
                        self.assertEqual(model.flash_count, 1)
                        if group == "A":
                            value = choose_measurement(main[:first_edge(main)], address=10, standard_only=False)
                            self.assertEqual(model.last_measurement["value"], value[1])

    def test_c_mount_profile_and_optional_builds(self):
        for did in ("xproc", "xpro2c", "x2tc", "x2tc_v1", "x2tc_z01"):
            for options in ({"usb_trigger": True}, {"native_ttl": False, "anti_replay": False}):
                image = _image(did, **options)
                if image.startswith(b"DfuSe"):
                    image = unpack_dfu(image)["payload"]
                for high, shoot in product((0, 1), (0, 1, 2)):
                    with self.subTest(device=did, options=options, high=high, shoot=shoot):
                        frames = keyed(did, image, 0, high, (0, 0), shoot)
                        for group in (10, 11):
                            select = bytes([0xA9, group, 0xB1, 0])
                            self.assertEqual(frames.count(select), int(shoot == 1))
                            if shoot == 1:
                                meter = next(i for i, p in enumerate(frames)
                                             if p[:3] == bytes([0xA9, group, 0xB9]))
                                self.assertLess(frames.index(select), meter)
                                self.assertLess(frames.index(b"\xa9P\xc0\x01"), meter)
                        if shoot == 1:
                            lamps = tuple(receivers(self.image))
                            self.deliver(lamps, self.off_a, 0, ("OFF", 50))
                            self.deliver(lamps, frames, high, ("TTL", "TTL"))

    def test_cancelled_snapshot_before_controller_rotation(self):
        for did in sorted(shoot_x3.SITES):
            image = _image(did)
            for linear, event in product((0, 1), ("cancel", "busy", "bad meter", "bad retry", "valid retry")):
                with self.subTest(device=did, linear=linear, event=event):
                    radio = touch.setup(did, image, linear, ("M", "OFF"))
                    lamps = tuple(receivers(self.image))
                    clock = shoot_x3._clock(did)
                    frame = touch.camera_frame(radio, 0, "M", "OFF")
                    radio.u.mem_write(clock, (0xFFFFFFF0).to_bytes(4, "little"))
                    def prepare(data):
                        radio.feed(data)
                        for packet in radio.raw:
                            for lamp in lamps:
                                self.assertIsNone(lamp.feed(packet))

                    early = early_frame(did)
                    prepare(early)
                    if event == "busy":
                        # A rejected IRQ closes PREPARING before the
                        # checksum handler gets to discard the bad frame.
                        busy = touch.busy_flag(radio)
                        h._put(radio.u, busy, 1)
                        radio.feed(frame[:-1])
                        interrupt(radio.u, radio.fire, 0x2003FF00)
                        self.assertFalse(radio.raw)
                        radio.feed(bytes([frame[-1] ^ 1]))
                        h._put(radio.u, busy, 0)
                        self.assertFalse(radio.raw)
                    elif event == "cancel":
                        prepare(b"\xb7\0\xb8")
                    # Another camera reverses A/B. The first photographer
                    # returns inside the early window, across timer wrap.
                    self.deliver(lamps, self.off_a, 0, ("OFF", 50), elapsed=16)
                    if event in ("bad retry", "valid retry"):
                        radio.u.mem_write(clock, (19).to_bytes(4, "little"))
                        prepare(early[:-1] + bytes([early[-1] ^ int(event == "bad retry")]))
                    elif event == "bad meter":
                        meter = touch.preflash_frame(did)
                        prepare(meter[:-1] + bytes([meter[-1] ^ 1]))
                    radio.u.mem_write(clock, (20).to_bytes(4, "little"))
                    frames = packets(touch.replay(radio, frame, "first")["frames"])
                    self.deliver(lamps, frames, 0, (33, "OFF"), elapsed=20)
                    self.assertEqual(frames.count(b"\xa9\x0a\xbc\x21"), 1)

    def test_another_camera_fires_between_metering_and_main(self):
        # No cancellation, edit or checksum error on the first camera.
        # A local snapshot cannot tell whether its receivers still own it.
        for did in sorted(shoot_x3.SITES):
            image = _image(did)
            for linear, high, modes in product((0, 1), (0, 1), (
                ("TTL", "OFF"), ("M", "OFF"), ("TTL", "TTL"), ("OFF", "TTL"),
            )):
                with self.subTest(device=did, linear=linear, high=high, modes=modes):
                    radio = touch.setup(did, image, linear, modes)
                    frame = touch.camera_frame(radio, high, *modes)
                    clock = shoot_x3._clock(did)
                    radio.u.mem_write(clock, (0xFFFFFFF0).to_bytes(4, "little"))
                    radio.feed(early_frame(did))
                    early = tuple(radio.raw)
                    radio.u.mem_write(clock, (55).to_bytes(4, "little"))
                    main = packets(touch.replay(radio, frame, "first")["frames"])
                    expected = tuple(33 if mode == "M" else mode for mode in modes)
                    for interleaved in (False, True):
                        lamps = tuple(receivers(self.image))
                        if interleaved:
                            for lamp in lamps:
                                for packet in early:
                                    self.assertIsNone(lamp.feed(packet))
                        if modes[0] == "OFF":
                            self.deliver(lamps, self.off_b, 0, (50, "OFF"), elapsed=25)
                        else:
                            self.deliver(lamps, self.off_a, 0, ("OFF", 50), elapsed=25)
                        self.deliver(lamps, main if interleaved else early + main,
                                     high, expected, elapsed=46)


class Snapshot(unittest.TestCase):
    def test_c_meter_slots_follow_visible_bank(self):
        for did in ("xproc", "xpro2c", "x2tc", "x2tc_v1", "x2tc_z01"):
            image = keys.image(did)
            widths = (3, 6, 16) if did.startswith("x2t") else (5, 16)
            for width, linear, high in product(widths, (0, 1), (0, 1)):
                with self.subTest(device=did, width=width, linear=linear, high=high):
                    shot = keys.Shot(did, image, linear)
                    shot.visible = width
                    shot.u.mem_write(shot.cfg - 64 + 10, bytes([0, 0, 0, 0, 0, 1]))
                    frames = packets(shot.prepare(high, phase="late"))
                    groups = list(range(10, 10 + min(width, 5)))
                    self.assertEqual([p[1] for p in frames if p[2:] == b"\xb1\0"], groups)
                    for key in (0xB9, 0xE5):
                        actual = [p[1] for p in frames if len(p) == 4 and p[2] == key]
                        self.assertEqual(actual, groups if linear or key == 0xB9 else [])

    def test_cancel_keeps_queued_one_edit(self):
        from verify_x3_updates import change, enable, row

        for did in sorted(shoot_x3.SITES):
            with self.subTest(device=did):
                radio = touch.setup(did, _image(did), 1, ("M", "OFF"), shoot=0)
                enable(radio)
                row(radio, 0, 100)
                change(radio, False)  # native range edit queues A at 90
                radio.feed(b"\xb7\0\xb8")
                frame = touch.camera_frame(radio, 0, "M", "OFF")
                for expected in ([90], []):
                    props = radio.feed(frame)
                    self.assertEqual([v for g, k, v in props if (g, k) == (10, 0xBC)], expected)

    def test_n_meter_slots(self):
        for did in ("x3n", "x3pron"):
            image = _image(did)
            for linear, restricted in product((0, 1), repeat=2):
                with self.subTest(device=did, linear=linear, restricted=restricted):
                    radio = touch.setup(did, image, linear, ("TTL",) * 5)
                    if not radio.tx:
                        h._put(radio.u, 0x200000AB, restricted)
                    count = 5 if did == "x3n" and linear and not restricted else 3
                    props = radio.feed(early_frame(did))
                    self.assertEqual([g for g, k, v in props if (k, v) == (0xB1, 0)],
                                     list(range(10, 10 + count)))
                    main = radio.feed(touch.camera_frame(radio, 0))
                    self.assertEqual([g for g, k, v in main if (k, v) == (0xB1, 0)],
                                     list(range(10, 10 + count)))
                    if did == "x3n" and linear and restricted:
                        radio.feed(early_frame(did))
                        h._put(radio.u, 0x200000AB, 0)
                        main = radio.feed(touch.camera_frame(radio, 0))
                        self.assertEqual([g for g, k, v in main if (k, v) == (0xB1, 0)],
                                         list(range(10, 15)))

    def test_main_refresh_uses_current_settings(self):
        for did in sorted(shoot_x3.SITES):
            image = _image(did)
            for event in ("unchanged", "meter", "expired", "checksum", "channel", "id", "protocol", "row", "shoot"):
                with self.subTest(device=did, event=event):
                    radio = touch.setup(did, image, 1, ("M", "OFF"))
                    frame = touch.camera_frame(radio, 0, "M", "OFF")
                    clock = shoot_x3._clock(did)
                    radio.u.mem_write(clock, (0xFFFFFFF0).to_bytes(4, "little"))
                    before = radio.feed(early_frame(did))
                    self.assertIn((10, 0xBC, 33), before)
                    if event == "checksum":
                        radio.feed(frame[:-1] + bytes([frame[-1] ^ 1]))
                    elif event == "meter":
                        radio.feed(touch.preflash_frame(did))
                    elif event in ("channel", "id"):
                        base = radio.s.settings if radio.tx else radio.s.channel_ram
                        field = base + int(event == "id")
                        h._put(radio.u, field, h._byte(radio.u, field) ^ 1)
                    elif event == "protocol":
                        from x3pro_native_ttl import TTL_PROTO_RAM

                        field = TTL_PROTO_RAM if radio.tx else radio.s.save_shadow_ram + 0x6F
                        h._put(radio.u, field, 0)
                        # The shoe follows the new protocol. Pro correctly
                        # rejects a BA frame while in standard mode.
                        radio.direct = 0
                        frame = touch.camera_frame(radio, 0, "M", "OFF")
                    elif event == "row":
                        h._put(radio.u, shoot_x3._config(radio.s)[3] + 1, 42)
                    elif event == "shoot":
                        self.assertEqual(radio.choose(0), 0)
                        self.assertEqual(radio.choose(1), 1)
                    elapsed = 250 if event == "expired" else 249
                    radio.u.mem_write(clock, (elapsed - 16).to_bytes(4, "little"))
                    after = radio.feed(frame)
                    power = 42 if event == "row" else 33
                    self.assertEqual([v for g, k, v in after if (g, k) == (10, 0xBC)], [power])


if __name__ == "__main__":
    unittest.main()
