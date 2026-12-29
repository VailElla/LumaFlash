"""Settings lifecycle, including cold creation, old records and a fresh model on restore."""
from __future__ import annotations

import itertools
import json
import unittest

import feature_catalog as catalog
import feature_config
import radio_settings as radio
from verify_settings import act, node

import devices
from studio.sim.manager import StudioSimManager
from studio.sim.rf_bus import VirtualRFBus


class Wireless(unittest.TestCase):
    def test_preference_products_and_new_device_restore(self):
        for did in devices.DEVICE_IDS:
            raw = devices.load(did).DEVICE
            row = feature_config.project(raw)
            caps = row["capabilities"]
            tx = ("standard", "linear") if "tx" in caps["ttl_menu"] else ("standard",)
            rx = ("auto", "standard") if "rx" in caps["ttl_menu"] else ("auto",)
            for send, receive in itertools.product(tx, rx):
                with self.subTest(did=did, send=send, receive=receive):
                    n = node(did, channel=31, rf_id=73, key_enabled=False)
                    self.assertEqual((n.ttl_protocol, n.ttl_receive), ("standard", "auto"))
                    n.configure({"ttl_protocol": send, "ttl_receive": receive})
                    if caps["radio"]["ar_selectable"]:
                        n.configure({"anti_replay": True})
                    if caps["radio"]["tx_slot"]:
                        n.configure({"tx_id": 3})
                    expected = n.snapshot()
                    record = json.loads(json.dumps(expected["radio_record"]))
                    self.assertEqual(set(record["values"]), radio.FIELDS)
                    self.assertNotIn("key", record["values"])
                    restored = node(did)
                    restored.configure({"radio_record": record})
                    act(restored, "reboot_node")
                    self.assertEqual(restored.snapshot()["radio_state"], expected["radio_state"])
                    self.assertEqual((restored.channel, restored.rf_id), (31, 73))
                    self.assertEqual((restored.ttl_protocol, restored.ttl_receive), (send, receive))
                    self.assertEqual(restored.radio_state()["pairing_mode"], "ordinary")
                    restored.configure({"key_enabled": True})
                    self.assertEqual((restored.ttl_protocol, restored.ttl_receive), (send, receive))
                    self.assertEqual(restored.radio_state()["pairing_mode"],
                                     caps["radio"]["ar"] if caps["radio"]["ar_selectable"] else "paired")
                    act(restored, "reset")
                    self.assertEqual((restored.ttl_protocol, restored.ttl_receive), ("standard", "auto"))
                    self.assertFalse(restored.key_enabled or restored.anti_replay)

    def test_upgrade_missing_fields_and_wrong_target_are_atomic(self):
        n = node("it32_wz")
        identity = n.profile["identity"]
        old = {"target_id": "it32_wz", "input_sha256": identity["input_sha256"],
               "ttl_receive": "standard", "key_enabled": False, "rf_id": 48}
        n.configure({"radio_record": old})
        self.assertEqual((n.ttl_protocol, n.ttl_receive, n.rf_id), ("standard", "standard", 48))
        saved = n.snapshot()["radio_record"]
        for bad in (node("it32").snapshot()["radio_record"], dict(old, input_sha256="0" * 64),
                    dict(old, ttl_receive="invalid"), dict(saved, schema=3), dict(old, channel=33),
                    dict(old, key_enabled="false"), dict(old, anti_replay=1), dict(old, tx_id=True),
                    dict(old, key="not accepted"), dict(old, last_meter=1), dict(old, channel=1.1)):
            with self.assertRaises(ValueError):
                n.configure({"label": "wrong", "radio_record": bad})
            self.assertEqual(n.snapshot()["radio_record"], saved)
            self.assertNotEqual(n.label, "wrong")

    def test_native_fo_cycle_and_explicit_optical_simulation(self):
        for did in ("tt685f", "tt685o", "v860iif", "v860iio"):
            for firmware in ("original", "patched"):
                n = node(did, firmware_mode=firmware, wireless_mode="ONCAM")
                for role in ("TX", "RX", "ONCAM"):
                    act(n, "cycle_wireless_mode")
                    self.assertEqual(n.wireless_mode, role, (did, firmware))
                for role in ("OPT_TX", "OPT_RX"):
                    act(n, "cycle_wireless_mode", mode=role)
                    self.assertEqual(n.wireless_mode, role)
                    act(n, "cycle_sync_mode")
                    self.assertEqual(n.wireless_mode, "TX")

    def test_hide_restore_and_other_roles(self):
        for did in sorted(catalog.DUAL):
            with self.subTest(device=did):
                n = node(did, channel=29, rf_id=57, group="B", key_enabled=False)
                n.configure({"ttl_protocol": "linear", "ttl_receive": "standard"})
                if did not in catalog.OPTICAL_SKIP:
                    self.assertNotIn("set_hide_optical", n.supported_actions())
                    with self.assertRaises(ValueError):
                        act(n, "toggle_hide_optical")
                    with self.assertRaises(ValueError):
                        n.configure({"hide_optical": True})
                    record = n.snapshot()["radio_record"]
                    record["values"]["hide_optical"] = True
                    with self.assertRaises(ValueError):
                        n.configure({"radio_record": record})
                    continue
                all_roles = n.wireless_mode_choices()
                self.assertEqual(all_roles, radio.MODES)
                for role in all_roles:
                    n.configure({"wireless_mode": role})
                    before = n.snapshot()["radio_record"]["values"]
                    self.assertFalse(n.perform_action("set_hide_optical", {"enabled": True})["tx_burst"])
                    expected = role.removeprefix("OPT_")
                    self.assertEqual(n.wireless_mode, expected)
                    self.assertEqual(n.wireless_mode_choices(), ("ONCAM", "TX", "RX"))
                    record = n.snapshot()["radio_record"]
                    self.assertEqual(record["values"], dict(before, hide_optical=True, wireless_mode=expected))
                    restored = node(did)
                    restored.configure({"radio_record": record})
                    self.assertTrue(restored.hide_optical)
                    self.assertEqual(restored.wireless_mode, expected)
                    n.configure({"firmware_mode": "original"})
                    self.assertFalse(n.hide_optical)
                    self.assertNotIn("set_hide_optical", n.supported_actions())
                    n.configure({"firmware_mode": "patched"})
                    self.assertTrue(n.hide_optical)
                    for _ in range(3):
                        act(n, "cycle_wireless_mode")
                        self.assertFalse(n.wireless_mode.startswith("OPT_"))
                    self.assertEqual(n.wireless_mode, expected)
                    act(n, "toggle_hide_optical")
                    self.assertEqual(n.wireless_mode_choices(), all_roles)
                    self.assertEqual(n.wireless_mode, expected)
                    self.assertEqual(n.snapshot()["radio_record"]["values"], dict(before, wireless_mode=expected))
                    self.assertEqual(n.group, "B")
                with self.assertRaises(ValueError):
                    act(n, "set_hide_optical", enabled="false")
                self.assertFalse(n.hide_optical)

    def test_temporarily_disabled_codec_and_ordinary_mode(self):
        for did in catalog.DUAL:
            n = node(did)
            n.configure({"ttl_protocol": "linear", "ttl_receive": "standard"})
            n.configure({"key_enabled": False, "wireless_mode": "RX"})
            self.assertEqual(n.snapshot()["active_ttl_protocol"], "linear")
            self.assertEqual(n.snapshot()["active_ttl_receive"], "standard")
            n.configure({"wireless_mode": "TX"})
            record = n.snapshot()["radio_record"]
            n.configure({"firmware_mode": "original"})
            self.assertEqual(n.snapshot()["active_ttl_protocol"], "standard")
            n.configure({"firmware_mode": "patched"})
            self.assertEqual(n.snapshot()["radio_record"], record)
            for key in ("native_ttl", "tx_gr_scroll"):
                if key not in {o["id"] for o in n.available_options}:
                    continue
                other = node(did, options={key: False})
                other.configure({"radio_record": record})
                act(other, "power_cycle")
                self.assertEqual(other.snapshot()["radio_record"], record)
                other.configure({"options": {key: True}})
                self.assertEqual(other.snapshot()["active_ttl_protocol"], "linear")
                self.assertEqual(other.ttl_receive, "standard")

    def test_legacy_id_mode_keeps_ordinary_id_and_selections(self):
        n = node("x3pros", rf_id=37, anti_replay=True, tx_id=3)
        n.configure({"ttl_protocol": "linear"})
        # This compatibility test exercises the explicit stock-only image.
        n.configure({"options": {"mode": "id99", "id99_ttl": False}})
        self.assertEqual(n.rf_id, 37)
        self.assertTrue(n.is_anti_replay_active())
        self.assertIn("touch_key_mode", n.supported_actions())
        self.assertIn("set_tx_id", n.supported_actions())
        self.assertEqual(n.snapshot()["active_ttl_protocol"], "standard")
        n.configure({"single_contact": True})
        self.assertEqual(act(n, "contact_fire")["payload_hex"], "D5090000")
        n.configure({"single_contact": False, "rf_id": 99})
        act(n, "power_cycle")
        self.assertEqual(n.rf_id, 99)
        self.assertEqual(len(n.perform_action("test_fire", {})["tx_burst"]), 1)
        n.configure({"anti_replay": False})
        self.assertEqual(len(n.perform_action("test_fire", {})["tx_burst"]), 1)
        n.configure({"key_enabled": False})
        self.assertEqual(len(n.perform_action("test_fire", {})["tx_burst"]), 2)
        n.configure({"anti_replay": True})
        n.configure({"rf_id": 65})
        n.configure({"key_enabled": True})
        n.configure({"options": {"mode": "keybtn"}})
        self.assertEqual(n.snapshot()["active_ttl_protocol"], "standard")
        n.configure({"options": {"native_ttl": True}})
        self.assertEqual((n.rf_id, n.tx_id), (65, 3))
        self.assertTrue(n.is_anti_replay_active())
        self.assertEqual(n.snapshot()["active_ttl_protocol"], "linear")
        n.configure({"options": {"anti_replay": False}})
        self.assertFalse(n.is_anti_replay_active())
        self.assertTrue(n.anti_replay)
        n.configure({"options": {"anti_replay": True}})
        self.assertTrue(n.is_anti_replay_active())

    def test_x1r_authenticated_receive(self):
        for did in catalog.G1_RELAY:
            with self.subTest(device=did):
                bus = VirtualRFBus()
                tx = node("x1t" + did[3], anti_replay=True)
                tx.node_id = "tx"
                rx = node(did, anti_replay=True)
                frame = bus.broadcast(tx, tx.channel, tx.sync_word, bytes.fromhex("D5090001"), [rx])
                self.assertEqual(frame["pktlen"], 12)
                self.assertEqual(frame["deliveries"][0]["effect"], "flash")
                for tamper, status in ((False, "blocked_replay"), (True, "blocked_mac")):
                    result = bus.replay_attack([rx], frame_seq=frame["seq"], tamper=tamper)
                    self.assertEqual(result["triggered_count"], 0)
                    self.assertEqual(result["frame"]["deliveries"][0]["status"], status)

    def test_x3pros_legacy_ttl_help_and_selection_round_trip(self):
        n = node("x3pros", options={"mode": "id99"})
        self.assertEqual(n.snapshot()["active_ttl_protocol"], "standard")
        self.assertTrue(n.snapshot()["radio_state"]["selectable"]["tx"])
        n.configure({"ttl_protocol": "linear"})
        for opts, active in (({"mode": "id99"}, "linear"),
                             ({"mode": "id99", "touch_ui": False}, "linear"),
                             ({"mode": "id99", "id99_ttl": True}, "linear"),
                             ({"mode": "id99", "id99_ttl": False}, "standard"),
                             ({"mode": "id99", "id99_ttl": True, "native_ttl": False}, "standard"),
                             ({"mode": "keybtn", "native_ttl": True}, "linear")):
            n.configure({"options": opts})
            snap = n.snapshot()
            self.assertEqual(snap["ttl_protocol"], "linear")  # stored choice
            self.assertEqual(snap["active_ttl_protocol"], active)
            self.assertEqual(snap["radio_state"]["selectable"]["tx"], active == "linear")
            self.assertEqual("无线 ID 99" in snap["switch_label"], opts["mode"] == "id99")

    def test_legacy_radio_limits(self):
        n = node("ad100proii", anti_replay=True)
        self.assertTrue(n.is_anti_replay_active())
        n.configure({"options": {"anti_replay": False}})
        self.assertFalse(n.is_anti_replay_active())
        self.assertNotIn("toggle_anti_replay", n.supported_actions())
        n.configure({"options": {"anti_replay": True}})
        self.assertTrue(n.is_anti_replay_active())
        for did in catalog.G1_RELAY:
            n = node(did, anti_replay=True)
            self.assertTrue(n.is_anti_replay_active())
            self.assertEqual(n.snapshot()["radio_state"]["pairing_mode"], "full")
        n = node("ad100proii", options={"key_menu14": False})
        self.assertFalse(n.key_enabled)
        with self.assertRaises(ValueError):
            n.configure({"key_enabled": True})
        self.assertNotIn("toggle_key", n.supported_actions())
        self.assertTrue(n.build_caps["ttl_menu"]["rx"]["enabled"])

    def test_disabled_entries_do_not_advertise_or_trigger_the_old_shortcuts(self):
        for did, raw in self.devices_for_touch_switch():
            row = feature_config.project(raw, {"touch_ui": False, "anti_replay": False})
            info = row["capabilities"]["radio"]
            self.assertTrue(info["touch_hardware"])
            self.assertFalse(info["touch_key"])
            self.assertEqual(info["modes"], ["ordinary", "paired"])
            self.assertIsNone(info["alarm"])
            self.assertNotIn("触摸", info["entry"])
            if did in catalog.X3 | catalog.X3_PRO:
                self.assertTrue(info["long_press"])
            n = node(did, options={"touch_ui": False, "anti_replay": False})
            self.assertNotIn("touch_key_mode", n.supported_actions())
            for action in ("touch_key_mode", "toggle_anti_replay"):
                with self.assertRaises(ValueError):
                    act(n, action)

    @staticmethod
    def devices_for_touch_switch():
        for did in catalog.TOUCH:
            raw = devices.load(did).DEVICE
            if any(s["id"] == "touch_ui" for s in raw.get("options", ())):
                yield did, raw

    def test_manager_creates_an_atomic_record(self):
        manager = StudioSimManager()
        spec = {"device_id": "it32_wz", "node_id": "new", "tx_id": 2, "ttl_receive": "standard",
                "ttl_protocol": "linear", "channel": 9, "rf_id": 19, "key_enabled": False}
        with self.assertRaises(ValueError):
            manager.add_node(dict(spec, wireless_mode="invalid"))
        saved = manager.add_node(spec)["node"]["radio_record"]
        manager.remove_node("new")
        restored = manager.add_node({"device_id": "it32_wz", "node_id": "restored", "radio_record": saved})
        self.assertEqual(restored["node"]["radio_record"], saved)
        self.assertEqual(saved["values"]["ttl_receive"], "standard")
        self.assertEqual(saved["values"]["tx_id"], 2)
        manager.remove_node("restored")


if __name__ == "__main__":
    unittest.main()
