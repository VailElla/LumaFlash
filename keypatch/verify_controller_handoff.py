"""Rotate native ALL transmitters on the same two powered receiver CPUs."""

from __future__ import annotations

import unittest
from itertools import product

import feature_catalog as catalog
import verify_hss as h
import verify_key_sync as keys
import verify_trigger_sync as touch
from dfuse import unpack_dfu
from exposure import choose_measurement
from families import shoot_x3
from native_shots import shutters
from shutter_replay import interrupt
from verify_panel_ui import _image
from verify_trigger_contact import advance


def packets(frames):
    return tuple(bytes.fromhex(f) for f in frames)


def keyed(did, image, linear, high, modes, shoot=1):
    shot = keys.Shot(did, image, linear, modes, shoot)
    return packets(shot.prepare(high, phase="late"))


def receivers(image):
    for group in (10, 11):
        lamp = h._Receiver(image, group=group, trace_hss=True, trace_regular=True)
        # D5 21 stops a separate timer after the main pulse (verify_key_sync).
        lamp.u.mem_write(0x20000924, (0x2000E300).to_bytes(4, "little"))
        yield lamp


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = _image("ad200proii_mask")
        n = keys.image("xpro2n")
        cls.off_a = keyed("xpro2n", n, 0, 0, (2, 1))
        cls.off_b = keyed("xpro2n", n, 0, 0, (1, 2))

    def deliver(self, lamps, frames, high, modes, elapsed=500):
        # Deliver duplicates and trailing updates too, but judge metering at
        # the first D5. XPro II N can send another B9 *after* the pulse.
        edge = next(i for i, p in enumerate(frames) if p in (b"\xd5", b"\xd5\x19"))
        for address, (lamp, mode) in enumerate(zip(lamps, modes, strict=True), 10):
            advance(lamp, elapsed)
            h._put(lamp.u, 0x20000048, 1)  # recharge only; retain profile, power, mode and FIFO
            before = len(lamp.branches)
            for p in frames[:edge]:
                self.assertIsNone(lamp.feed(p))
            state = lamp.state()
            if mode == "TTL":
                value = choose_measurement(frames[:edge], address=address, standard_only=False)
                self.assertIsNotNone(value)
                self.assertEqual(state[1] & 3, 0)
                self.assertEqual(state[4], value[1])
            elif mode != "OFF":
                self.assertEqual(state[1] & 3, 1)
                self.assertEqual(h._byte(lamp.u, h.ad.RAM_M_POWER), mode)
            for p in frames[edge:]:
                lamp.feed(p)
            expected = [] if mode == "OFF" else ["HSS" if high else "REG"]
            self.assertEqual(lamp.branches[before:], expected, (address, state, frames))

    def test_all_transmitters_after_mute(self):
        lamps = tuple(receivers(self.image))
        for did in sorted(catalog.TX):
            for slot in range(7) if did in catalog.X5 else (4,):
                with self.subTest(device=did, slot=slot):
                    rows = shutters(did, all_shoot=True, slot=slot)
                    for high, frames in enumerate(rows):
                        self.deliver(lamps, self.off_a, 0, ("OFF", 50))
                        self.deliver(lamps, frames, high, ("TTL", "OFF"))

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
            for linear, rejected in product((0, 1), (False, True)):
                with self.subTest(device=did, linear=linear, rejected=rejected):
                    radio = touch.setup(did, image, linear, ("M", "OFF"))
                    lamps = tuple(receivers(self.image))
                    clock = shoot_x3._clock(did)
                    frame = touch.camera_frame(radio, 0, "M", "OFF")
                    radio.u.mem_write(clock, (0xFFFFFFF0).to_bytes(4, "little"))
                    radio.feed(early(did))
                    for packet in radio.raw:
                        for lamp in lamps:
                            self.assertIsNone(lamp.feed(packet))
                    if rejected:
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
                    else:
                        radio.feed(b"\xb7\0\xb8")
                        for packet in radio.raw:
                            for lamp in lamps:
                                self.assertIsNone(lamp.feed(packet))
                    # Another camera reverses A/B. The first photographer
                    # returns inside the early window, across timer wrap.
                    self.deliver(lamps, self.off_a, 0, ("OFF", 50), elapsed=16)
                    radio.u.mem_write(clock, (20).to_bytes(4, "little"))
                    frames = packets(touch.replay(radio, frame, "first")["frames"])
                    self.deliver(lamps, frames, 0, (33, "OFF"), elapsed=20)


def early(did):
    return b"\xb3\0\xb4" if did in ("x3n", "x3pron") else b"\xb8\0\xb9"


class Snapshot(unittest.TestCase):
    def test_n_meter_slots(self):
        for did in ("x3n", "x3pron"):
            image = _image(did)
            for linear, restricted in product((0, 1), repeat=2):
                with self.subTest(device=did, linear=linear, restricted=restricted):
                    radio = touch.setup(did, image, linear, ("TTL",) * 5)
                    if not radio.tx:
                        h._put(radio.u, 0x200000AB, restricted)
                    count = 5 if did == "x3n" and linear and not restricted else 3
                    props = radio.feed(early(did))
                    self.assertEqual([g for g, k, v in props if (k, v) == (0xB1, 0)],
                                     list(range(10, 10 + count)))
                    main = radio.feed(touch.camera_frame(radio, 0))
                    self.assertFalse([g for g, k, v in main if (k, v) == (0xB1, 0)])
                    if did == "x3n" and linear and restricted:
                        radio.feed(early(did))
                        h._put(radio.u, 0x200000AB, 0)
                        main = radio.feed(touch.camera_frame(radio, 0))
                        self.assertEqual([g for g, k, v in main if (k, v) == (0xB1, 0)],
                                         list(range(10, 15)))

    def test_snapshot_validity(self):
        for did in sorted(shoot_x3.SITES):
            image = _image(did)
            for event in ("unchanged", "checksum", "channel", "id", "protocol", "row", "shoot"):
                with self.subTest(device=did, event=event):
                    radio = touch.setup(did, image, 1, ("M", "OFF"))
                    frame = touch.camera_frame(radio, 0, "M", "OFF")
                    before = radio.feed(early(did))
                    self.assertIn((10, 0xBC, 33), before)
                    if event == "checksum":
                        radio.feed(frame[:-1] + bytes([frame[-1] ^ 1]))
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
                    after = radio.feed(frame)
                    power = 42 if event == "row" else 33
                    self.assertEqual([v for g, k, v in after if (g, k) == (10, 0xBC)],
                                     [] if event == "unchanged" else [power])


if __name__ == "__main__":
    unittest.main()
