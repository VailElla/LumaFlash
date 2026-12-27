"""Bridge real Studio edits to the registered firmware entry points.

Require the radio sync function for every image. Only X3 and X3 Pro A9
senders below use a native TX adapter. All A9 receive handlers run on the
target CPU emulator. Stored detents and relay flags do not measure light.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import devices
import feature_catalog as catalog
import verify_direct_ev as ev
from verify_dual_manual import Pack, RX
from verify_hss import _original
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
                for tx, steps in edits.items():
                    for frames, level in steps:
                        for args in frames:
                            path.send(*args)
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
                        for requested, actual in ((30, 30), (100, min(100, floor)), (130, floor),
                                                  (254, 254 if boost else 0), (255, 255)):
                            frame = bytes([0xA9, 10, 188, requested])
                            packets = node.build_tx_burst(frame, kind="prop")
                            self.assertEqual([p["sync"] for p in packets], [KEY ^ IDENT, 50024 // (IDENT + 1)])
                            self.assertEqual([p["payload"] for p in packets], [frame[:3] + bytes([actual])] * 2)
                    finally:
                        self.studio.remove_node("master")

    def test_linear_to_native_slots(self):
        """Replay the captured preparation, stopping before B4 releases a lamp."""
        edits = {}
        for tx in sorted(catalog.TX):
            spec = dict(controller(tx), ttl_protocol="linear", selected_groups=["A"],
                        groups_state={"A": {"mode": "TTL"}})
            node = self.native(spec)
            edits[tx] = []
            for event, value in (("shutter_fire", 176), ("hss_fire", 152), ("shutter_fire", 160)):
                high = event == "hss_fire"
                out = self.studio.node_action("master", event, {"e5": {"A": value}, "b9": {"A": 67}})
                frames = [bytes.fromhex(f["payload_hex"]) for f in out["frames"]]
                mount = node["ttl_limits"]["mount"]
                family = {"C": 1, "S": 2, "N": 3, "F": 4, "O": 5, "L": 6, "P": 7}[mount]
                if tx in {"v1p", "x2tp"}:
                    family = 6
                marker = f"a950e0{family}{int(high)}"
                body = [f"a950b30{int(high)}", "a90ab943", f"a90ae5{value:02x}", "a950b402", "d5190000"]
                if tx in X3:
                    body[:0] = [marker, "a950e125" if high else "a950e13d"]
                else:
                    body.insert(2 if tx in catalog.DOT else 1, marker)
                self.assertEqual([f.hex() for f in frames], ["a90ab100", *body], (tx, event))
                edits[tx].append((high, frames[:-2], value))
            self.studio.remove_node("master")

        self.assertEqual(ev._RECEIVERS, catalog.RX)
        for rx in sorted(catalog.RX):
            original, image = _original(rx), _image(rx)
            handlers = (ev._avr(rx, image) if rx in ev.avr_direct.RX else
                        ev._thumb(rx, original, image))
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
                                self.assertEqual(energy, 67, (tx, rx, high, raw))
                        if rx in ev._COMPACT:
                            expected_slot = ev.compact_direct._slot(rx[-1], high, value)
                            self.assertEqual(energy, expected_slot, (tx, rx, high, value))
                        else:
                            self.assertEqual((energy, profile), (value, 1), (tx, rx, high, value))
            self.assertGreater(count, 0, rx)


if __name__ == "__main__":
    unittest.main(verbosity=2)
