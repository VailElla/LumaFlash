"""Replay Studio workflows through the RF bus without loading local firmware."""
from __future__ import annotations

import csv
import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "keypatch"))

import devices
import feature_catalog as catalog
import feature_evidence
import target_identity
from studio.sim.manager import SimError, StudioSimManager
from studio.sim.tier3_model import ProtocolModelNode

D8 = {"ad300", "ad200proii_mask", "ad300proii", "ad400proii", "ad600proii"}
ZOOM = catalog.TRIGGERS | catalog.V480 | catalog.IT32 | catalog.IT30 | catalog.V100


class ModelStudio(StudioSimManager):
    def _instantiate_node(self, node_id, device_id, kwargs):
        return ProtocolModelNode(node_id, device_id, self.store, **kwargs)


class Workflows(unittest.TestCase):
    def setUp(self):
        self.studio = ModelStudio()
        self.addCleanup(self.studio.close)

    def add(self, name, did, **settings):
        return self.studio.add_node(dict(node_id=name, device_id=did, key_enabled=False,
                                         channel=32, rf_id=98, **settings))["node"]

    def test_record_and_failed_edit(self):
        for did in sorted(devices.DEVICE_IDS):
            with self.subTest(target=did):
                original = self.add(did, did)
                paired = self.studio.update_node_config(did, {"key_enabled": True})["node"]
                self.assertTrue(paired["key_enabled"])
                self.studio.update_node_config(did, {"key_enabled": False})
                for field, bad in (("channel", 0), ("channel", 33), ("rf_id", -1),
                                   ("rf_id", 100), ("head_ready", "false")):
                    with self.assertRaises(ValueError):
                        self.studio.update_node_config(did, {"label": "discard", field: bad})
                after = self.studio.node_action(did, "reboot_node")["node"]
                self.assertEqual(after["label"], original["label"])
                self.assertEqual(after["radio_record"], original["radio_record"])
                record = json.loads(json.dumps(after["radio_record"]))
                self.studio.update_node_config(did, {"channel": 1, "rf_id": 0})
                restored = self.studio.update_node_config(did, {"radio_record": record})["node"]
                self.assertEqual((restored["channel"], restored["rf_id"]), (32, 98))
                self.studio.remove_node(did)

    def shoot(self, action="shutter_fire", **params):
        out = self.studio.node_action("master", action, params)
        self.assertTrue(out["frames"])
        return next(n for n in out["nodes"] if n["node_id"] == "lamp")

    def controller(self, tx, **changes):
        settings = dict(wireless_mode="TX", shoot_mode="ALL", selected_groups=["A", "B"],
                        groups_state={"A": {"mode": "M", "power": "1/8"}, "B": {"mode": "OFF"}})
        if tx in catalog.X5:
            settings["mount"] = "S"
        return self.add("master", tx, **{**settings, **changes})

    def pair(self, tx, rx):
        self.controller(tx)
        self.add("lamp", rx, group="A")
        edit = self.studio.update_node_config
        for change, status in (({"channel": 1}, "blocked_channel"),
                               ({"channel": 32, "rf_id": 0}, "blocked_sync"),
                               ({"rf_id": 98, "muted": True}, "muted")):
            edit("lamp", change)
            out = self.studio.node_action("master", "shutter_fire")
            self.assertEqual({f["deliveries"][0]["status"] for f in out["frames"]}, {status})
            self.assertEqual(out["nodes"][1]["rx_count"], 0)
        edit("lamp", {"muted": False})
        if rx in catalog.DUAL or rx == "luxmaster":
            for role in (("ONCAM",) if rx == "luxmaster" else ("ONCAM", "TX", "OPT_RX", "OPT_TX")):
                edit("lamp", {"wireless_mode": role})
                self.assertEqual(self.shoot()["rx_count"], 0)
            edit("lamp", {"wireless_mode": "RX"})
        for change, mode, count in (({}, "M", 1), ({"group": "B"}, "OFF", 1),
                                    ({"group": "A", "head_ready": False}, "M", 1),
                                    ({"head_ready": True, "protected": True}, "M", 1),
                                    ({"protected": False}, "M", 2)):
            edit("lamp", change)
            lamp = self.shoot()
            self.assertEqual((lamp["flash_count"], lamp["mode"], lamp["power"]), (count, mode, "1/8"))
        if rx in catalog.MANUAL:
            return
        edit("master", {"ttl_protocol": "linear", "groups_state": {"A": {"mode": "TTL"}}})
        for command, ev, count, byte in (("shutter_fire", -2, 3, 176), ("multi_fire", None, 6, None),
                                         ("shutter_fire", -3, 7, 168), ("hss_fire", -4, 8, 160)):
            params = {"meter_ev": {"A": ev}} if ev is not None else {"times": 3, "hz": 4}
            lamp = self.shoot(command, **params)
            self.assertEqual(lamp["flash_count"], count)
            if byte is None:
                self.assertEqual(lamp["mode"], "MULTI")
                self.assertIsNone(lamp["last_measurement"])
            else:
                sample = lamp["last_measurement"]
                self.assertEqual((lamp["mode"], sample["source"], sample["value"]), ("TTL", "E5", byte))

        # A forced HSS shot cannot be reused as a front-curtain reading.
        self.assertFalse(self.studio.node_action("master", "tcm_convert")["frames"])
        self.shoot(meter_ev={"A": -2})
        converted = self.studio.node_action("master", "tcm_convert")
        self.assertEqual([r["group"] for r in converted["action_result"]["converted"]], ["A"])
        self.assertEqual(converted["nodes"][1]["power"], "1/4")
        self.assertFalse(self.studio.node_action("master", "tcm_convert")["frames"])

    def test_each_radio_role(self):
        self.assertEqual(set(devices.DEVICE_IDS), catalog.TX | catalog.RX | catalog.MANUAL)
        pairs = {(d, "ad200proii_mask") for d in catalog.TX}
        pairs.update(("x3s", d) for d in catalog.RX | catalog.MANUAL)
        for tx, rx in sorted(pairs):
            with self.subTest(tx=tx, rx=rx):
                try:
                    self.pair(tx, rx)
                finally:
                    self.studio.close()

    def test_slot_to_delivery_and_return_to_ordinary(self):
        pairs = {(d, "ad200proii_mask") for d in catalog.TX}
        pairs.update(("x3pros", d) for d in catalog.RX | catalog.MANUAL)
        for tx, rx in sorted(pairs):
            with self.subTest(master=tx, receiver=rx):
                try:
                    master = self.controller(tx)
                    lamp = self.add("lamp", rx, group="A")
                    self.assertIn("set_tx_id", master["supported_actions"])
                    edit = self.studio.update_node_config
                    act = self.studio.node_action
                    full = rx != "ad100proii"
                    if not full:
                        self.assertNotIn("toggle_anti_replay", lamp["supported_actions"])
                        with self.assertRaises(ValueError):
                            edit("lamp", {"anti_replay": True})
                    for name in ("master", "lamp"):
                        edit(name, {"key_enabled": True, "anti_replay": full})
                    act("master", "set_tx_id", {"tx_id": 3})
                    restored = act("master", "reboot_node")["node"]
                    self.assertEqual(restored["tx_id"], 3)
                    out = act("master", "shutter_fire")
                    self.assertEqual(out["nodes"][1]["flash_count"], 1)
                    self.assertEqual({f["anti_replay"] for f in out["frames"]}, {full})
                    accepted = [f for f in out["frames"] if f["deliveries"][0]["status"] == "accepted"]
                    self.assertEqual([f["plaintext_hex"] for f in accepted],
                                     ["A90AB101", "A90ABC1E", "A90BBCFF", "D5190000"])
                    if full:
                        self.assertEqual(len(out["frames"]), 4)
                        self.assertEqual({f["ar_tx_id"] for f in accepted}, {3})
                    for name in ("master", "lamp"):
                        edit(name, {"key_enabled": False})
                    out = act("master", "shutter_fire")
                    self.assertFalse(any(f["anti_replay"] for f in out["frames"]))
                    self.assertEqual(out["nodes"][1]["flash_count"], 2)
                    self.assertEqual(out["node"]["tx_id"], 3)
                finally:
                    self.studio.close()

    def test_dial_and_build_change_reach_one_once(self):
        for tx in sorted(catalog.TRIGGERS):
            with self.subTest(master=tx):
                try:
                    self.controller(tx, group="A")
                    self.add("lamp", "ad200proii_mask", group="A")
                    self.assertEqual(self.shoot()["power"], "1/8")
                    self.studio.update_node_config("master", {"shoot_mode": "ONE"})
                    act = self.studio.node_action
                    for direction, power in (("power_down", "1/16"), ("power_up", "1/8")):
                        dial = act("master", direction, {"step": 10})
                        self.assertFalse(dial["frames"])
                        self.assertEqual(dial["node"]["power"], power)
                        self.assertFalse(act("master", "shutter_fire", {"ready": False})["frames"])
                        self.assertEqual(self.shoot()["power"], power)
                        self.assertEqual([f["payload_hex"] for f in act("master", "shutter_fire")["frames"]],
                                         ["D5190000"])
                    if tx in catalog.X3 | catalog.X3_PRO:
                        self.shoot("set_group_power", group="A", power="1/1024")
                        self.studio.update_node_config("master", {"options": {"min_power": "stock"}})
                        with self.assertRaises(SimError):
                            act("master", "set_power_bounds", {"min_power": "1/1024"})
                        self.assertEqual(self.shoot()["power"], "1/512")
                        self.assertEqual([f["payload_hex"] for f in act("master", "shutter_fire")["frames"]],
                                         ["D5190000"])
                finally:
                    self.studio.close()

    def test_rejected_edits_preserve_state(self):
        before = self.controller("x3s", group="A")
        for action, params in (("set_group_mode", {"group": "A", "mode": "bad"}),
                               ("set_sync_mode", {"sync_mode": "bad"}),
                               ("toggle_led_flash_mode", {"enabled": "false"}),
                               ("set_multi_params", {"times": 11, "hz": "bad"})):
            with self.assertRaises(SimError):
                self.studio.node_action("master", action, params)
            after = self.studio.update_node_config("master", {})["node"]
            for key in ("mode", "sync_mode", "multi_times", "multi_hz", "groups_state",
                        "led_flash_mode", "tx_count"):
                self.assertEqual(before[key], after[key], (action, key))

    def test_local_release_and_status_panel(self):
        for did in sorted(catalog.LAMPS):
            with self.subTest(device=did):
                self.add("lamp", did, mode="M", power="1/8")
                act = self.studio.node_action
                adjusted = act("lamp", "power_down", {"step": 10})
                self.assertFalse(adjusted["frames"])
                self.assertEqual(adjusted["node"]["power"], "1/16")
                for change, count in (({}, 1), ({"protected": True}, 1),
                                      ({"protected": False, "head_ready": False}, 1),
                                      ({"head_ready": True}, 2)):
                    self.studio.update_node_config("lamp", change)
                    out = act("lamp", "test_flash")
                    self.assertFalse(out["frames"])
                    self.assertEqual(out["node"]["flash_count"], count)
                    screen, _ = self.studio.node_screen("lamp")
                    status = screen["status_panel"]
                    self.assertEqual((status["power"], status["flash_count"]), ("1/16", count))
                self.studio.remove_node("lamp")

    def test_contact_on_bus_and_detached_x5(self):
        count = 0
        for tx in sorted(catalog.TX):
            parts = target_identity.identify(devices.load(tx).DEVICE)["components"] if tx in catalog.X5 else [None]
            for part in parts:
                with self.subTest(master=tx, component=part and part["id"]):
                    try:
                        self.controller(tx, shoot_mode="ONE", single_contact=True)
                        self.add("lamp", "ad200proii_mask", group="A")
                        act = self.studio.node_action
                        if part:
                            count += 1
                            act("master", "x5_connect", {"sha256": part["sha256"]})
                            self.assertFalse(act("master", "contact_fire")["frames"])
                            self.assertFalse(act("master", "x5_sync", {"interrupt": "before_ack"})["frames"])
                            self.assertFalse(act("master", "contact_fire")["frames"])
                            self.assertTrue(act("master", "x5_sync")["action_result"]["dock"]["confirmed"])
                        else:
                            self.shoot("sync_all_groups")
                        out = act("master", "contact_fire", {"closed": True})
                        self.assertEqual([f["payload_hex"] for f in out["frames"]], ["D5090000"])
                        self.assertEqual((out["nodes"][1]["power"], out["nodes"][1]["flash_count"]), ("1/8", 1))
                        for held in (True, False):
                            self.assertFalse(act("master", "contact_fire", {"closed": held})["frames"])
                        if part:
                            act("master", "x5_detach")
                            act("master", "x5_reboot")
                            out = act("master", "x5_fire", {"closed": True})
                            self.assertEqual(out["action_result"]["source"], "detached_center")
                            self.assertEqual(out["frames"][-1]["payload_hex"], "D509")
                            self.assertFalse(act("master", "x5_fire", {"closed": True})["frames"])
                        else:
                            out = act("master", "contact_fire", {"closed": True})
                        self.assertEqual(out["nodes"][1]["flash_count"], 2)
                    finally:
                        self.studio.close()
        self.assertEqual(count, 21)

    def test_zoom_projection_on_bus(self):
        for rx in sorted(catalog.RX | catalog.MANUAL):
            self.add(rx, rx, group="A")
        for tx in sorted(catalog.TX):
            with self.subTest(master=tx):
                master = self.controller(tx)
                self.assertEqual("set_zoom" in master["supported_actions"], tx in ZOOM)
                act = self.studio.node_action
                try:
                    if tx not in ZOOM:
                        with self.assertRaises(SimError):
                            act("master", "set_zoom", {"group": "A", "zoom_mm": 105})
                        continue
                    self.assertFalse(act("master", "set_zoom", {"group": "B", "zoom_mm": 24})["frames"])
                    out = act("master", "set_zoom", {"group": "A", "zoom_mm": 105})
                    frame, = out["frames"]
                    self.assertEqual(frame["payload_hex"], "A90AB269")
                    self.assertEqual(len(frame["deliveries"]), len(catalog.RX | catalog.MANUAL))
                    for delivery in frame["deliveries"]:
                        rx = delivery["device_id"]
                        expected = catalog.zoom_target(rx, 105)
                        self.assertEqual(delivery["effect"], "none" if expected is None else "zoom", rx)
                        self.assertEqual(delivery["detail"]["target_byte"], expected, rx)
                        self.assertIsNone(delivery["detail"]["actual_mm"], rx)
                    self.assertFalse(any(n["flash_count"] for n in out["nodes"]))
                finally:
                    self.studio.remove_node("master")

    def test_every_manual_pair(self):
        # Leave all receivers running while the controller changes. Each
        # controller swaps the enabled group, so stale OFF state is observable.
        receivers = sorted(catalog.RX | catalog.MANUAL)
        for i, did in enumerate(receivers):
            self.add(did, did, group="AB"[i % 2])
        for index, tx in enumerate(sorted(catalog.TX)):
            self.add("master", tx, wireless_mode="TX", shoot_mode="ALL",
                     selected_groups=["A", "B"], **({"mount": "S"} if tx in catalog.X5 else {}))
            for group, other, power in (("A", "B", "1/8"), ("B", "A", "1/4")):
                self.studio.update_node_config("master", {"groups_state": {
                    group: {"mode": "M", "power": power}, other: {"mode": "OFF"}}})
                out = self.studio.node_action("master", "shutter_fire")
                nodes = {n["node_id"]: n for n in out["nodes"]}
                for i, rx in enumerate(receivers):
                    with self.subTest(master=tx, receiver=rx, active=group):
                        lamp = nodes[rx]
                        fired = group == "B" or i % 2 == 0
                        self.assertEqual(lamp["flash_count"], index + int(fired))
                        if "AB"[i % 2] == group:
                            self.assertEqual((lamp["mode"], lamp["power"]), ("M", power))
                        else:
                            self.assertEqual(lamp["mode"], "OFF")
            self.studio.remove_node("master")

    def test_every_linear_pair(self):
        # Leave each lamp on the same bus across controller changes. Check
        # delivery, measurement selection, conversion and the next release.
        receivers = sorted(catalog.RX)
        for rx in receivers:
            self.add(rx, rx, group="A")
        for i, tx in enumerate(sorted(catalog.TX)):
            self.controller(tx, ttl_protocol="linear", selected_groups=["A"],
                            groups_state={"A": {"mode": "TTL"}})
            for j, (event, params, source, value) in enumerate((
                ("shutter_fire", {"meter_ev": {"A": -2}}, "E5", 176),
                ("hss_fire", {"e5": {"A": 152}, "b9": {"A": 67}}, "E5", 152),
                ("shutter_fire", {"e5": {"A": 160}}, "E5", 160),
                ("shutter_fire", {}, None, None),
            )):
                if j == 3:
                    converted = self.studio.node_action("master", "tcm_convert")
                    self.assertEqual([f["payload_hex"] for f in converted["frames"]],
                                     ["A90AB101", "A90ABC28"], tx)
                    self.assertFalse(self.studio.node_action("master", "tcm_convert")["frames"], tx)
                    self.studio.update_node_config("master", {"shoot_mode": "ONE"})
                out = self.studio.node_action("master", event, params)
                last = out["frames"][-1]
                self.assertEqual(last["payload_hex"], "D5190000")
                self.assertEqual({d["node_id"] for d in last["deliveries"] if d["effect"] == "flash"},
                                 set(receivers), (tx, event))
                nodes = {n["node_id"]: n for n in out["nodes"]}
                for rx in receivers:
                    lamp = nodes[rx]
                    context = (tx, rx, event, params)
                    self.assertEqual(lamp["flash_count"], i * 4 + j + 1, context)
                    sample = lamp["last_measurement"]
                    if source:
                        self.assertEqual(lamp["mode"], "TTL", context)
                        self.assertIsNotNone(sample, context)
                        self.assertEqual((sample["source"], sample["value"], sample["applied_fec"]),
                                         (source, value, 0), context)
                    else:
                        self.assertIsNone(sample, context)
                        self.assertEqual((lamp["mode"], lamp["power"]), ("M", "1/16"), context)
            self.studio.remove_node("master")

    def test_live_group_controls_and_recovery(self):
        for tx in sorted(catalog.TX):
            with self.subTest(master=tx):
                try:
                    master = self.controller(tx)
                    self.add("lamp", "ad200proii_mask", group="A")
                    self.assertIn("set_group_power", master["supported_actions"])
                    self.assertEqual(self.shoot()["flash_count"], 1)
                    self.shoot("set_group_mode", group="A", mode="OFF")
                    self.assertEqual(self.shoot()["flash_count"], 1)
                    self.studio.update_node_config("master", {"shoot_mode": "ONE"})
                    for event, params, mode, power, count in (
                        ("set_group_power", {"power": "1/32"}, "M", "1/32", 2),
                        ("set_group_mode", {"mode": "OFF"}, "OFF", "1/32", 2),
                        ("set_group_mode", {"mode": "M"}, "M", "1/32", 3),
                        ("all_power_step", {"step": 10}, "M", "1/16", 4),
                        ("set_group_mode", {"mode": "OFF"}, "OFF", "1/16", 4),
                        ("set_group_ev", {"ev": 1}, "TTL", "1/16", 5),
                        ("set_group_mode", {"mode": "M"}, "M", "1/16", 6),
                    ):
                        out = self.studio.node_action("master", event, {"group": "A", **params})
                        if tx in catalog.DUAL:
                            self.assertEqual(out["node"]["power"], master["power"])
                        if event == "all_power_step":
                            self.assertEqual(out["action_result"]["updated_groups"], ["A"])
                        lamp = self.shoot(**({"meter_ev": {"A": -2}} if mode == "TTL" else {}))
                        self.assertEqual((lamp["mode"], lamp["power"], lamp["flash_count"]),
                                         (mode, power, count), event)
                    if tx in catalog.DUAL:
                        self.studio.update_node_config("master", {"wireless_mode": "RX"})
                        for action in ("set_group_mode", "set_group_power", "all_power_step", "sync_all_groups"):
                            with self.assertRaises(SimError):
                                self.studio.node_action("master", action, {"group": "A"})
                finally:
                    self.studio.close()

    def test_remote_light_control(self):
        for tx in sorted(catalog.MODELING_REMOTE):
            with self.subTest(master=tx):
                try:
                    master = self.controller(tx)
                    self.assertIn("led_control", master["supported_actions"])
                    self.add("lamp", "ad200proii_mask", group="A")
                    other = self.add("other", "ad300proii", group="B")
                    lamp = self.shoot("led_control", group="A", on=True, dim=45, cct=3800)
                    self.assertEqual((lamp["modeling_lamp"], lamp["led_live_dim"], lamp["led_cct"]),
                                     (True, 45, 3800))
                    lamp = self.shoot("led_control", group="A", flash_mode=True)
                    self.assertEqual((lamp["led_flash_mode"], lamp["led_live_dim"]), (True, 0))
                    lamp = self.shoot()
                    self.assertEqual((lamp["led_pulse_count"], lamp["led_live_dim"]), (1, 0))
                    lamp = self.shoot("led_control", group="A", flash_mode=False)
                    self.assertEqual((lamp["led_flash_mode"], lamp["led_live_dim"]), (False, 45))
                    lamp = self.shoot("led_control", group="A", on=False)
                    self.assertEqual((lamp["modeling_lamp"], lamp["led_live_dim"]), (False, 0))
                    after = self.studio.update_node_config("other", {})["node"]
                    for field in ("modeling_lamp", "led_flash_mode", "led_pulse_count", "led_dim", "led_cct"):
                        self.assertEqual(after[field], other[field], field)
                finally:
                    self.studio.close()

    def test_lighting_keeps_distinct_levels(self):
        self.controller("x3pros", groups_state={g: {"mode": "M"} for g in "AB"})
        self.add("lamp", "ad200proii_mask", group="A")
        self.add("second", "ad300proii", group="B")
        self.shoot("led_control", group="A", flash_mode=True, dim=23)
        self.shoot("led_control", group="B", flash_mode=True, dim=57)
        self.shoot("led_control", group="ALL", cct=3800)
        first = self.studio.node_action("master", "shutter_fire")
        self.assertEqual([(n["led_last_restore_dim"], n["led_pulse_count"]) for n in first["nodes"][1:]],
                         [(23, 1), (57, 1)])
        self.shoot("led_control", group="B", flash_mode=False)
        # A flash-mode level is deferred until the shutter.
        delayed = self.studio.node_action("master", "led_control", {"group": "A", "dim": 80})
        self.assertFalse(delayed["frames"])
        second = self.studio.node_action("master", "shutter_fire")
        self.assertEqual([(n["led_live_dim"], n["led_last_restore_dim"], n["led_pulse_count"])
                          for n in second["nodes"][1:]], [(0, 80, 2), (57, 57, 1)])
        self.shoot("led_control", group="A", on=False)
        self.assertEqual(self.shoot()["led_pulse_count"], 2)

    def test_receive_preference(self):
        self.add("master", "it30pros", wireless_mode="TX", shoot_mode="ALL", ttl_protocol="linear",
                 selected_groups=["A"], groups_state={"A": {"mode": "TTL"}})
        for did in sorted(catalog.RX):
            with self.subTest(target=did):
                if did in catalog.RELAY:
                    with self.assertRaises(ValueError):
                        self.add("lamp", did, group="A", ttl_receive="standard")
                    self.add("lamp", did, group="A")
                    lamp = self.shoot(e5={"A": 152}, b9={"A": 67})
                    self.assertEqual(lamp["last_measurement"]["source"], "E5")
                    self.studio.remove_node("lamp")
                    continue
                self.add("lamp", did, group="A", ttl_receive="standard")
                lamp = self.shoot(e5={"A": 152}, b9={"A": 67})
                self.assertEqual(lamp["last_measurement"]["source"], "B9")
                self.assertEqual(lamp["last_measurement"]["value"], 67)
                self.assertEqual(self.shoot(e5={"A": 168})["flash_count"], 1)
                self.studio.update_node_config("lamp", {"ttl_receive": "auto"})
                lamp = self.shoot(e5={"A": 168})
                self.assertEqual(lamp["flash_count"], 2)
                self.assertEqual(lamp["last_measurement"]["value"], 168)
                self.studio.remove_node("lamp")

    def test_group_addresses(self):
        self.add("master", "x3s")
        for did in sorted(catalog.RX | catalog.MANUAL):
            with self.subTest(target=did):
                self.add("lamp", did)
                for address in range(16):
                    self.studio.update_node_config("lamp", {"group": f"{address:X}", "power": "1/16"})
                    other = self.shoot("set_power", group=f"{(address + 1) % 16:X}", power="1/8")
                    self.assertEqual(other["power"], "1/16")
                    same = self.shoot("set_power", group=f"{address:X}", power="1/8")
                    self.assertEqual(same["power"], "1/8")
                self.studio.remove_node("lamp")

    def test_lighting_edit_is_atomic(self):
        original = self.add("master", "x3pros")
        for bad in ({"cct": "bad"}, {"dim": True}, {"on": "false"},
                    {"global_on": 1}, {"flash_mode": "off"}, {"dim": []}):
            with self.subTest(bad=bad):
                with self.assertRaises(SimError):
                    self.studio.node_action("master", "led_control", {"on": True, "dim": 12, **bad})
                current = self.studio.update_node_config("master", {})["node"]
                for key in ("modeling_lamp", "led_dim", "led_saved_dim", "led_cct", "tx_count"):
                    self.assertEqual(current[key], original[key])

        self.add("lamp", "ad300", group="A")
        lamp = self.shoot("led_control", group="A", on=True, dim="42", cct="4800")
        self.assertEqual((lamp["modeling_lamp"], lamp["led_dim"], lamp["led_cct"]), (True, 42, 5000))

    def test_modeling_temperature(self):
        self.add("master", "x3pros")
        for did in sorted(D8):
            self.add(did, did, group="A")
        for address, code in (("0B", 40), ("0A", 17), ("0A", 18), ("0A", 32),
                              ("0A", 33), ("50", 47), ("50", 48), ("0A", 100),
                              # Distinguish an ignored 101 from a clamp to 6000 K.
                              ("0A", 40), ("0A", 101)):
            out = self.studio.node_action("master", "send_raw", {"hex": f"A9{address}D8{code:02X}"})
            for lamp in out["nodes"][1:]:
                did = lamp["device_id"]
                with self.subTest(target=did, address=address, code=code):
                    steps = range(30, 61, 5) if did == "ad300" else range(28, 61)
                    expected = (56 if address == "0B" or code == 17 else
                                40 if code == 101 else min(steps, key=lambda k: abs(k - code)))
                    self.assertEqual(lamp["led_cct"], expected * 100)
                    self.assertFalse(lamp["modeling_lamp"])
                    self.assertEqual(lamp["flash_count"], 0)

    def test_inventory(self):
        self.assertEqual(LEDGER.read_text(encoding="utf-8"), inventory())


LEDGER = ROOT / "docs" / "model-workflows.csv"


def inventory():
    """List partial workflow coverage separately from unexercised applicable codes."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["目标 ID", "型号", "输入版本", "卡口", "板型", "协议模型流程", "部分覆盖功能码",
                     "本套未覆盖的适用功能码", "实机"])
    for did in sorted(devices.DEVICE_IDS):
        target = target_identity.TARGETS[did]
        scenarios = ["设置"]
        partial = {"A12", "B03"}
        if did in catalog.TX:
            scenarios.append("主控")
            partial.update(("A01", "A03", "A05", "A14", "B01"))
        if did in catalog.RX:
            scenarios.append("转接" if did in catalog.RELAY else "接收")
            partial.update(("A02", "A04"))
        if did in catalog.MANUAL:
            scenarios.append("手动接收")
        if did in catalog.DUAL or did == "luxmaster":
            scenarios.append("切换角色")
        if did in D8:
            scenarios.append("调色")
            partial.add("C05")
        if did == "x3pros":
            scenarios.append("灯光编辑")
            partial.update(("C02", "C03"))
        applicable = {k for k, v in feature_evidence.assessments(did).items() if v != "不适用"}
        writer.writerow([did, devices.load(did).DEVICE["model"], target.version, target.mount,
                         target.board, " ".join(scenarios), " ".join(sorted(partial)),
                         " ".join(sorted(applicable - partial)), "未测"])
    return out.getvalue()


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        LEDGER.write_text(inventory(), encoding="utf-8")
    else:
        unittest.main()
