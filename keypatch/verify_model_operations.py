"""Bridge real Studio edits to the registered firmware entry points.

Require the radio sync function for every image. Studio manual edits use
native X3 adapters. Native camera fixtures drive every TTL transmitter.
Stored detents, relay flags and digital gate edges do not measure light.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import devices
import feature_catalog as catalog
import feature_config
import verify_direct_ev as ev
import verify_x3pro_panel as x3p
import verify_hss as hss
from exposure import choose_measurement
from families import proii_rx
from native_shots import shutters
from verify_dual_manual import Pack, RX
from verify_hss import _original
from verify_manual_gate import LinearOutput, LOCAL
from verify_manual_receive import expected, paths
from verify_panel_ui import _image
from studio.sim.manager import StudioSimManager

X3 = catalog.X3 | catalog.X3_PRO
KEY = 0x5261
IDENT = 37


def controller(did):
    return dict(device_id=did, node_id="master", channel=12, rf_id=IDENT, key_enabled=False,
                wireless_mode="TX", shoot_mode="ALL", selected_groups=["A", "B"],
                groups_state={"A": {"mode": "M", "power": "1/8"}, "B": {"mode": "OFF"}},
                **({"mount": "S"} if did in catalog.X5 else {}))


class Operations(unittest.TestCase):
    def setUp(self):
        self.studio = StudioSimManager(default_key=KEY)
        self.addCleanup(self.studio.close)

    def native(self, spec):
        _original(spec["device_id"])
        node = self.studio.add_node(spec)["node"]
        self.assertLess(node["tier"], 3, (spec["device_id"], node.get("fallback_reason")))
        self.assertNotEqual(node["exec_mode"], "protocol_model")
        self.assertEqual(node["sync_word"], 50024 // (IDENT + 1))
        return node

    def test_radio_on_off_without_fallback(self):
        for did in sorted(devices.DEVICE_IDS):
            with self.subTest(target=did):
                self.native(dict(device_id=did, node_id="unit", key_enabled=False, rf_id=IDENT))
                for enabled in (True, False):
                    n = self.studio.node_action("unit", "toggle_key", {"enabled": enabled})["node"]
                    self.assertLess(n["tier"], 3)
                    self.assertEqual(n["sync_word"], KEY ^ IDENT if enabled else 50024 // (IDENT + 1))
                self.studio.remove_node("unit")

    def capture(self, did):
        node = self.native(controller(did))
        try:
            for action, params, frames, level in (
                ("shutter_fire", {}, ["A90AB101", "A90ABC1E", "A90BBCFF", "D5190000"], 30),
                ("set_group_mode", {"group": "A", "mode": "OFF"}, ["A90ABCFF"], 255),
                ("set_group_power", {"group": "A", "power": "1/32"}, ["A90AB101", "A90ABC32"], 50),
                ("set_group_power", {"group": "A", "power": "1/1024"}, ["A90ABC64"], 100),
                ("set_group_mode", {"group": "A", "mode": "OFF"}, ["A90ABCFF"], 255),
                ("set_group_mode", {"group": "A", "mode": "M"}, ["A90AB101", "A90ABC64"], 100),
                ("shutter_fire", {}, ["D5190000"], 100),
            ):
                result = self.studio.node_action("master", action, params)
                actual = result["frames"]
                if did == "it32_wz" and action == "shutter_fire":
                    if level == 30:
                        frames = ["A950B300", "A90AB101", "A90ABC1E", "A90BB101", "A90BBCFF",
                                  "A950B200", "A950B402", "D5190000"]
                    else:
                        frames = ["A90AB101", "A90BB101", "A950B300", "A90ABC64", "A950B402", "D5190000"]
                self.assertEqual([f["payload_hex"] for f in actual], frames, (did, action))
                self.assertTrue(all(f["sync"] == node["sync_word"] for f in actual))
                if did in X3:
                    self.assertEqual({f["uc_source"] for f in actual}, {node["exec_mode"]})
                yield [bytes.fromhex(f["payload_hex"])[1:] for f in actual
                       if f["payload_hex"].startswith("A9")], level
                if action == "shutter_fire":
                    self.studio.update_node_config("master", {"shoot_mode": "ONE"})
        finally:
            self.studio.remove_node("master")

    @staticmethod
    def relay_pins(path):
        """Supply the GPIO and down-counter reached by WZ main preparation."""
        u = path.cpu
        writes = []
        if path.device not in ("x1rc", "x1rn", "xr"):
            return writes
        if path.device == "xr":
            pins = 0x40010C10
            u.mem_map(0x40010000, 8192)
            u.mem_map(0xE000E000, 4096)
            u.mem_write(0x20000008, (1).to_bytes(4, "little"))

            def clock(cpu, _, addr, *args):
                current = int.from_bytes(cpu.mem_read(addr, 4), "little")
                cpu.mem_write(addr, ((current - 1) & 0xFFFFFF).to_bytes(4, "little"))

            u.hook_add(UC_HOOK_MEM_READ, clock, begin=0xE000E018, end=0xE000E018)
        else:
            pins = 0x50000418
            u.mem_map(0x50000000, 4096)
        u.hook_add(UC_HOOK_MEM_WRITE, lambda cpu, t, addr, size, value, _: writes.append((addr, value)),
                   begin=pins, end=pins + 16)
        return writes

    def test_edit_to_native_slots(self):
        # Keep each receiver alive across controller changes to expose stale
        # state. Preserve every emitted A9 including B OFF and the M preamble.
        edits = {d: list(self.capture(d)) for d in sorted(catalog.TX)}
        for rx in sorted(catalog.RX | catalog.MANUAL):
            image = _image(rx)
            if rx == "p2400":
                pack = Pack(image)
                for tx, steps in edits.items():
                    for frames, level in steps:
                        for args in frames:
                            pack.call(RX, *args)
                        self.assertEqual(pack.values(), (level, 255, 0, 0), (tx, rx, frames))
                continue
            handlers = list(paths(rx, image))
            self.assertTrue(handlers, rx)
            for path in handlers:
                pins = self.relay_pins(path)
                for tx, steps in edits.items():
                    for frames, level in steps:
                        for args in frames:
                            # Keep the actual GPIO program and delay loops.
                            # X1R-N alone counts down 10,000 iterations.
                            timed = args[1] == 0xB4 and rx in ("x1rc", "x1rn", "xr", "x1rc_g1")
                            pins.clear()
                            path.send(*args, budget=250_000 if timed else None)
                            if timed and rx != "x1rc_g1":
                                count = {"x1rc": 8, "x1rn": 2, "xr": 46}[rx]
                                self.assertEqual(len(pins), count, (tx, rx, args))
                        context = (tx, rx, hex(path.entry), frames)
                        self.assertEqual(path.read(path.power), expected(rx, level), context)
                        if path.mute is not None:
                            self.assertEqual(path.read(path.mute), int(level == 255), context)

    def test_x3_fifo_limits(self):
        # Give the real TX routine an out-of-range request. Echoing the
        # original bytes into Studio would incorrectly pass ordinary edits.
        for did in sorted(X3):
            for settings, floor, boost in (({}, 100, True),
                                           ({"min_power": "8192"}, 130, True),
                                           ({"min_power": "stock", "overdrive_level": "off"}, 90, False)):
                with self.subTest(target=did, options=settings):
                    self.native(dict(controller(did), options=settings))
                    try:
                        self.studio.node_action("master", "toggle_key", {"enabled": True})
                        node = self.studio._get_node("master")
                        # Independent KEY has one addressed setup transmission.
                        # A second ordinary copy would also update unpaired lights.
                        for group in range(16):
                            frame = bytes([0xA9, group, 0xBC, 30])
                            packets = node.build_tx_burst(frame, kind="prop")
                            hidden = did in catalog.X3 and group in (0, 4, 5, 6, 7, 8, 9)
                            expected_frame = frame[:3] + b"\xff" if hidden else frame
                            self.assertEqual([p["payload"] for p in packets], [expected_frame], group)
                        for requested, actual in ((30, 30), (100, min(100, floor)), (130, floor),
                                                  (254, 254 if boost else 0), (255, 255)):
                            frame = bytes([0xA9, 10, 188, requested])
                            packets = node.build_tx_burst(frame, kind="prop")
                            self.assertEqual([p["sync"] for p in packets], [KEY ^ IDENT])
                            self.assertEqual([p["payload"] for p in packets], [frame[:3] + bytes([actual])])
                    finally:
                        self.studio.remove_node("master")

    def test_x3_ordinary_fifo_power_ladder(self):
        # Default ordinary mode, no pairing or protected-path configuration.
        # The controller must honor its own lower bound independently of the
        # group's address, while leaving the OFF sentinel distinct from full.
        floors = (("stock", 90), ("512", 90), ("1024", 100),
                  ("2048", 110), ("4096", 120), ("8192", 130))
        for did in sorted(X3):
            for minimum, floor in floors:
                for boost in ("off", "1.1", "1.3"):
                    with self.subTest(target=did, minimum=minimum, boost=boost):
                        pick = feature_config.power_axis(devices.load(did).DEVICE, "min_power", minimum)
                        self.assertEqual(pick["actual"], "512" if minimum == "stock" else minimum)
                        self.assertTrue(pick["patch"])
                        settings = {**pick["patch"], "overdrive_level": boost}
                        info = self.native(dict(controller(did), options=settings))
                        node = self.studio._get_node("master")
                        try:
                            values = dict.fromkeys((0, 1, floor - 1, floor, floor + 1,
                                                    129, 130, 131, 253, 254, 255))
                            for group in (3, 4, 10, 15):
                                for code in values:
                                    if group == 4 and did in catalog.X3:
                                        applied = 255
                                    elif code <= 130:
                                        applied = min(code, floor)
                                    elif code == 254:
                                        applied = 254 if boost != "off" else 0
                                    else:
                                        applied = 255
                                    payload = bytes((0xA9, group, 0xBC, code))
                                    output = node.build_tx_burst(payload, kind="prop")
                                    self.assertEqual(
                                        [(p["payload"], p["sync"]) for p in output],
                                        [(bytes((0xA9, group, 0xBC, applied)), info["sync_word"])],
                                        (group, code),
                                    )
                        finally:
                            self.studio.remove_node("master")

    def test_x3pro_ordinary_all_step_preserves_relative_levels(self):
        modes = ((True, 130, "1/8192", 254, "1.1/1"), (False, 90, "1/512", 0, "1/1"))
        for did in sorted(catalog.X3_PRO):
            for extended, low, low_power, high, high_power in modes:
                settings = {"min_power": "8192" if extended else "stock",
                            "overdrive_level": "1.1" if extended else "off"}
                image = x3p.build(did, **settings)
                for direction, edge, edge_power in ((1, high, high_power), (-1, low, low_power)):
                    for flags in (0xC0, 0x80, 0x40):
                        with self.subTest(target=did, extended=extended, direction=direction, flags=flags):
                            blocked = flags == 0xC0
                            native = hss._Transmitter(did, image)
                            x3p.set_limits(native, extended, extended)
                            x3p.group(native, 0, 40)
                            x3p.group(native, 1, edge, flags)
                            x3p.call(native, x3p.ENTRIES["panel_all"], direction)
                            expected = 40 if blocked else 40 - direction
                            self.assertEqual(hss._byte(native.u, native.native.g_groups + 1), expected)
                            self.assertEqual(hss._byte(native.u, native.native.g_groups + 11), edge)

                            mode = "M" if flags & 0x40 else "OFF"
                            spec = dict(controller(did), options=settings,
                                        selected_groups=["A", "B"] if flags & 0x80 else ["A"],
                                        groups_state={"A": {"mode": "M", "power": "1/16"},
                                                      "B": {"mode": mode, "power": edge_power}})
                            self.native(spec)
                            try:
                                result = self.studio.node_action("master", "all_power_step", {"step": direction})
                                state = result["node"]["groups_state"]
                                self.assertEqual(state["A"]["power_tenths"], 90 - expected)
                                self.assertEqual(state["B"]["mode"], mode)
                                self.assertEqual(state["B"]["power"], edge_power)
                                self.assertEqual(len(result["frames"]), 0 if blocked else 1)
                                self.assertEqual(result["action_result"]["updated_groups"], [] if blocked else ["A"])
                            finally:
                                self.studio.remove_node("master")

    def test_blocked_ordinary_all_step_keeps_pending_exposure(self):
        spec = dict(controller("x3pros"), groups_state={
            "A": {"mode": "TTL"},
            "B": {"mode": "M", "power": "1.1/1"},
        })
        self.native(spec)
        act = self.studio.node_action
        try:
            start = act("master", "begin_exposure", {"now_ms": 50})["node"]
            seq = start["pending_shot"]
            self.assertIsNotNone(seq)
            blocked = act("master", "all_power_step", {"step": 1, "now_ms": 51})
            self.assertEqual(blocked["frames"], [])
            self.assertEqual(blocked["action_result"]["updated_groups"], [])
            for field in ("groups_state", "pending_shot", "exposure_phase", "tx_count"):
                self.assertEqual(blocked["node"][field], start[field], field)
            cancel = act("master", "cancel_exposure", {"sequence": seq, "now_ms": 52})
            self.assertTrue(cancel["action_result"]["cancelled"])

            second = act("master", "begin_exposure", {"now_ms": 53})["node"]
            seq = second["pending_shot"]
            self.assertIsNotNone(seq)
            changed = act("master", "all_power_step", {"step": -1, "now_ms": 54})
            self.assertEqual(changed["action_result"]["updated_groups"], ["A", "B"])
            self.assertEqual(changed["node"]["groups_state"]["B"]["power"], "1/1")
            self.assertIsNone(changed["node"]["pending_shot"])
            stale = act("master", "cancel_exposure", {"sequence": seq, "now_ms": 55})
            self.assertFalse(stale["action_result"]["cancelled"])
        finally:
            self.studio.remove_node("master")

    def ad200_gate(self, image, packets, group, high, standard, silent):
        edge = next(i for i, p in enumerate(packets) if p[0] == 0xD5)
        self.assertIn(packets[edge - 1], (b"\xa9P\xb4\x02", b"\xa9\x0a\xb4\x02"))
        # Start with a known profile. Settings bursts in the trace may
        # then select a different camera via C0.
        unit = hss._Receiver(image, group=group, ttl=True, brand_id=3,
                             trace_hss=True, trace_regular=not high)
        if b"\xd5\x21" in packets:
            # D5 21 stops a separate timer (verify_key_sync).
            unit.u.mem_write(0x20000924, (0x2000E300).to_bytes(4, "little"))
        if standard:
            hss._put(unit.u, hss.ad.RAM_NTTL_STATE + 5, proii_rx.STANDARD)
        for packet in packets[:edge]:
            self.assertIsNone(unit.feed(packet), packet)
        value = choose_measurement(packets[:edge], address=group, standard_only=standard)
        if silent:
            self.assertIsNone(value)
            self.assertEqual(unit.state()[4], 0)
        else:
            self.assertEqual(value, (0xB9 if standard else 0xE5, unit.state()[4]))
        for packet in packets[edge:]:
            unit.feed(packet)
        self.assertEqual(unit.branches, [] if silent else ["HSS" if high else "REG"])
        self.assertEqual(unit.gates, [] if silent or high else [True, False])
        if not high and not silent:
            self.assertEqual(len(unit.widths), 1)
            self.assertGreater(unit.widths[0], 0)
        self.assertEqual(unit.enabled, [1, 0] if high and not silent else [])
        if high and not silent:
            self.assertTrue(unit.compares and all(unit.compares))
        return value

    def test_native_shutter_to_gate(self):
        """Deliver every native packet through the same AD200 Pro II radio ISR."""
        image = _image("ad200proii_mask")
        for tx in sorted(catalog.TX):
            _original(tx)
            for high, packets in enumerate(shutters(tx)):
                # These are shutter traces only. D2 is a Studio request,
                # E6 an idle display update on the paired iT32 controllers.
                # Neither should be folded into these other TTL shutters.
                if tx not in catalog.X5:
                    self.assertFalse([p.hex() for p in packets if len(p) == 4 and p[0] == 0xA9
                                      and p[2] in (0xD2, 0xE6)], (tx, high))
                for standard in (False, True):
                    with self.subTest(tx=tx, high=high, standard=standard):
                        self.ad200_gate(image, packets, 10, high, standard, standard and tx in X3)

    def test_studio_metering_groups_to_gate(self):
        """Keep distinct A/B readings and a muted C on the same Studio shutter."""
        image = _image("ad200proii_mask")
        for tx in sorted(catalog.TX):
            self.native(dict(controller(tx), ttl_protocol="linear", selected_groups=list("ABC"),
                             groups_state={g: {"mode": "OFF" if g == "C" else "TTL"} for g in "ABC"}))
            try:
                for high, action in enumerate(("shutter_fire", "hss_fire")):
                    out = self.studio.node_action("master", action,
                                                  {"e5": {"A": 152, "B": 168}, "b9": {"A": 67, "B": 100}})
                    packets = [bytes.fromhex(f["payload_hex"]) for f in out["frames"]]
                    for group, e5, b9 in ((10, 152, 67), (11, 168, 100), (12, None, None)):
                        for standard in (False, True):
                            with self.subTest(tx=tx, high=high, group=group, standard=standard):
                                silent = group == 12 or (standard and tx in X3)
                                value = self.ad200_gate(image, packets, group, high, standard, silent)
                                if not silent:
                                    self.assertEqual(value, (0xB9, b9) if standard else (0xE5, e5))
            finally:
                self.studio.remove_node("master")

    def test_native_metering_to_gate(self):
        """Run all captured A9 records through B4, then invoke the release routine."""
        self.assertEqual(set(LOCAL), catalog.IT30 | {"it32_wz"})
        for rx in LOCAL:
            unit = LinearOutput(rx)
            for tx in sorted(catalog.TX):
                for high, packets in enumerate(shutters(tx)):
                    with self.subTest(tx=tx, rx=rx, high=high):
                        edge = next(i for i, p in enumerate(packets) if p[0] == 0xD5)
                        self.assertIn(packets[edge - 1], (b"\xa9P\xb4\x02", b"\xa9\x0a\xb4\x02"))
                        unit.check_shot(self, high, packets[:edge])

    @staticmethod
    def levels(frames):
        """Main metering records for A only. Exclude other groups and D5 cleanup."""
        for packet in frames:
            if packet[0] == 0xD5:
                break
            if packet[:2] in (b"\xa9P", b"\xa9\x0a") and packet[2] in (0xE0, 0xE1, 0xB3, 0xB9, 0xE5):
                yield packet

    def linear_shots(self, tx):
        spec = dict(controller(tx), ttl_protocol="linear", selected_groups=["A"],
                    groups_state={"A": {"mode": "TTL"}})
        node = self.native(spec)
        try:
            for high, packets in enumerate(shutters(tx)):
                # Compare the Studio metering substream to real native
                # shutter packets, including out-of-display-range E5 bytes.
                levels = list(self.levels(packets))
                value, = [p[3] for p in levels if p[:3] == b"\xa9\x0a\xe5"]
                legacy = [p[3] for p in levels if p[:3] == b"\xa9\x0a\xb9"]
                self.assertEqual(len(legacy), int(tx not in X3), tx)
                params = {"e5": {"A": value}, "b9": {"A": legacy[0] if legacy else 67}}
                event = "hss_fire" if high else "shutter_fire"
                out = self.studio.node_action("master", event, params)
                actual = [bytes.fromhex(f["payload_hex"]) for f in out["frames"]]
                self.assertEqual(list(self.levels(actual)), levels, (tx, event))
                self.assertEqual(actual[-2:], [b"\xa9P\xb4\x02", b"\xd5\x19\0\0"])
                self.assertIn(bytes((0xA9, 80, 0xB3, high)), levels)
                yield high, levels, value

            # The next normal Studio shot must clear HSS state on the
            # same receiver. A supplied B9 must not invent an X3 fallback.
            out = self.studio.node_action("master", "shutter_fire", {"e5": {"A": 160}, "b9": {"A": 67}})
            frames = [bytes.fromhex(f["payload_hex"]) for f in out["frames"]]
            mount = node["ttl_limits"]["mount"]
            family = 6 if tx in {"v1p", "x2tp"} else "CSNFOLP".index(mount) + 1
            marker = f"a950e0{family}0"
            body = ["a950b300", "a90ab943", "a90ae5a0", "a950b402", "d5190000"]
            if tx in X3:
                body.remove("a90ab943")
            if tx in X3 | {"v100f", "v100o"}:
                body[:0] = [marker, "a950e13d"]
            else:
                body.insert(2 if tx in catalog.DOT else 1, marker)
            expected = (["a950b300", "a90ab100", "a950b200", *body[1:]]
                        if tx == "it32_wz" else ["a90ab100", *body])
            self.assertEqual([f.hex() for f in frames], expected, tx)
            yield 0, frames[:-2], 160
        finally:
            self.studio.remove_node("master")

    def test_linear_to_native_slots(self):
        """Replay native metering records, stopping before B4 releases a lamp."""
        edits = {tx: list(self.linear_shots(tx)) for tx in sorted(catalog.TX)}
        self.assertEqual(ev._RECEIVERS, catalog.RX)
        for rx in sorted(catalog.RX):
            image = _image(rx)
            handlers = (ev._avr(rx, image) if rx in ev.avr_direct.RX else
                        ev._thumb(rx, _original(rx), image))
            count = 0
            for receive in handlers:
                count += 1
                for tx, shots in edits.items():
                    for high, frames, value in shots:
                        # Start with an explicit non-linear camera profile.
                        # It must not leak into the subsequent E5 selection.
                        receive(80, 0xC0, 3)
                        for raw in frames:
                            energy, profile = receive(*raw[1:])
                            if raw[2] == 0xB9:
                                self.assertEqual(energy, raw[3], (tx, rx, high, raw))
                        if rx in ev._COMPACT:
                            expected_slot = ev.compact_direct._slot(rx[-1], high, value)
                            self.assertEqual(energy, expected_slot, (tx, rx, high, value))
                        else:
                            self.assertEqual((energy, profile), (value, 1), (tx, rx, high, value))
            self.assertGreater(count, 0, rx)


if __name__ == "__main__":
    unittest.main(verbosity=2)
