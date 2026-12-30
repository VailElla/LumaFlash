"""Replay Studio workflows through the RF bus without loading local firmware."""
from __future__ import annotations

import csv
import io
import json
from itertools import count
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "keypatch"))

import devices
import exposure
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
    manager_class = ModelStudio

    def setUp(self):
        self.studio = self.manager_class()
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
                    self.assertIn("toggle_anti_replay", lamp["supported_actions"])
                    for name in ("master", "lamp"):
                        edit(name, {"key_enabled": True, "anti_replay": True})
                    act("master", "set_tx_id", {"tx_id": 3})
                    restored = act("master", "reboot_node")["node"]
                    self.assertEqual(restored["tx_id"], 3)
                    out = act("master", "shutter_fire")
                    self.assertEqual(out["nodes"][1]["flash_count"], 1)
                    self.assertEqual({f["anti_replay"] for f in out["frames"]}, {True})
                    accepted = [f for f in out["frames"] if f["deliveries"][0]["status"] == "accepted"]
                    expected = ["A90AB101", "A90ABC1E", "A90BBCFF", "D5190000"]
                    if tx == "it32_wz":
                        expected = ["A950B300", "A90AB101", "A90ABC1E", "A90BB101", "A90BBCFF",
                                    "A950B200", "A950B402", "D5190000"]
                    self.assertEqual([f["plaintext_hex"] for f in accepted], expected)
                    self.assertEqual(len(out["frames"]), len(expected))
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

    def test_group_picker_retains_saved_addresses(self):
        for tx in sorted(catalog.IT30 | catalog.V100):
            with self.subTest(master=tx):
                self.controller(tx, selected_groups=list("AE09"),
                                groups_state={"A": {"mode": "M"}, "E": {"mode": "M", "power": "1/32"}})
                self.add("lamp", "ad200proii_mask", group="E")
                act = self.studio.node_action
                before = self.shoot()
                self.assertEqual((before["power"], before["flash_count"]), ("1/32", 1))
                draft = act("master", "preview_groups", {"groups": ["A"]})
                self.assertEqual(draft["action_result"]["retained" if tx in catalog.V100 else "archived"], ["0", "9"])
                act("master", "cancel_groups")
                self.assertEqual(self.shoot()["flash_count"], 2)
                act("master", "preview_groups", {"groups": ["A", "E", "F"]})
                act("master", "confirm_groups")
                restored = act("master", "reboot_node")["node"]
                self.assertEqual(restored["saved_groups"], list("AEF09"))
                self.assertEqual(restored["groups_state"]["E"]["power"], "1/32")
                self.assertEqual(self.shoot()["flash_count"], 3)
                self.studio.close()

    def test_one_after_multi_and_transmitter_restart(self):
        for tx in sorted(catalog.TX):
            with self.subTest(master=tx):
                try:
                    self.controller(tx, shoot_mode="ONE")
                    self.add("lamp", "ad200proii_mask", group="A")
                    self.assertEqual(self.shoot("multi_fire", times=3, hz=4)["flash_count"], 3)
                    for on in (False, True):
                        self.studio.node_action("master", "set_powered", {"on": on})
                    for count in (4, 5):
                        out = self.studio.node_action("master", "shutter_fire")
                        lamp = out["nodes"][1]
                        self.assertEqual((lamp["mode"], lamp["flash_count"]), ("M", count))
                        if tx != "it32_wz":
                            payloads = [f["payload_hex"] for f in out["frames"]]
                            self.assertEqual("A90ABC1E" in payloads, count == 4)
                            self.assertEqual(payloads[-1], "D5190000")
                finally:
                    self.studio.close()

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
                single = tx in catalog.MENU_ZOOM
                self.assertEqual("set_zoom" in master["supported_actions"], tx in ZOOM or single)
                act = self.studio.node_action
                try:
                    if tx not in ZOOM and not single:
                        with self.assertRaises(SimError):
                            act("master", "set_zoom", {"group": "A", "zoom_mm": 105})
                        continue
                    frames = act("master", "set_zoom", {"group": "B", "zoom_mm": 24})["frames"]
                    self.assertEqual([p["payload_hex"] for p in frames], ["A90BB218"] if single else [])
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

    def test_receiver_deadlines_use_burst_time(self):
        # Deliberately advance the host clock beyond the complete receive
        # window on every read. Dispatch time cannot invalidate one burst.
        lamps = {"ad100", "ad200", "ad400", "v1c", "tt350n", "it32"}
        for rx in lamps:
            self.add(rx, rx, group="A")
        for tx in ("xpro2c", "x2tc", "x1tn", "x3proo", "v1c"):
            self.controller(tx, ttl_protocol="linear", selected_groups=["A"],
                            groups_state={"A": {"mode": "TTL"}})
            for event, args in (("hss_fire", {"e5": {"A": 152}, "b9": {"A": 67}}),
                                ("multi_fire", {"times": 4, "hz": 12})):
                with self.subTest(master=tx, event=event), patch.object(exposure, "time") as clock:
                    clock.monotonic_ns.side_effect = count(0, 300_000_000)
                    out = self.studio.node_action("master", event, args)
                    self.assertEqual(len({f["now_ms"] for f in out["frames"]}), 1)
                    self.assertEqual({d["node_id"] for d in out["frames"][-1]["deliveries"]
                                      if d["effect"] == "flash"}, lamps)
            self.studio.remove_node("master")

    def test_separate_packets_still_expire(self):
        self.controller("xpro2c")
        self.add("lamp", "ad400", group="A")
        for burst in (("A950B300", "A90AB100", "A90AE598", "A950B402", "D5190000"),
                      ("A950B300", "A950B102", "A90ABD28", "A950BE04", "A950BF0C", "A950B402", "D5190000")):
            for elapsed in (250, 251):
                with self.subTest(burst=burst, elapsed=elapsed):
                    for i, raw in enumerate(burst):
                        now = (0xFFFFFFF0 + (elapsed if i >= len(burst) - 2 else 0)) & 0xFFFFFFFF
                        out = self.studio.node_action("master", "send_raw", {"hex": raw, "now_ms": now})
                        self.assertEqual(out["frames"][0]["now_ms"], now)
                    last = out["frames"][0]["deliveries"][0]
                    self.assertEqual(last["effect"], "flash" if elapsed == 250 else "none")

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
                        readings = {"meter_ev": {"A": -2}} if mode == "TTL" else {}
                        if tx == "it32_wz" and mode == "TTL":
                            # Standard EV alone cannot supply a native B9
                            # on this board. An empty bracket stays dark.
                            self.assertEqual(self.shoot(**readings)["flash_count"], count - 1)
                            readings.update(b9={"A": 67}, fec_included=["A"])
                        lamp = self.shoot(**readings)
                        self.assertEqual((lamp["mode"], lamp["power"], lamp["flash_count"]),
                                         (mode, power, count), event)
                        if tx == "it32_wz" and mode == "TTL":
                            sample = lamp["last_measurement"]
                            self.assertEqual((sample["source"], sample["value"], sample["applied_fec"]),
                                             ("B9", 67, 0))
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

    def test_mixed_light_modes_and_group_restores(self):
        for tx in sorted(catalog.MODELING_REMOTE):
            for order in ("AB", "BA"):
                with self.subTest(master=tx, order=order):
                    try:
                        self.controller(tx, groups_state={g: {"mode": "M"} for g in "AB"})
                        self.add("lamp", "ad200proii_mask", group="A")
                        self.add("other", "ad300proii", group="B")
                        for g in order:
                            self.shoot("led_control", group=g, on=True, dim=23 if g == "A" else 57,
                                       flash_mode=g == "A")
                        edit = self.studio.node_action("master", "led_control", {"group": "ALL", "dim": 55})
                        frames = [f["payload_hex"] for f in edit["frames"]]
                        self.assertIn("A90BD137", frames)
                        self.assertFalse(any(f.startswith(("A950", "A90A")) for f in frames))
                        self.assertEqual([(n["led_flash_mode"], n["led_live_dim"]) for n in edit["nodes"][1:]],
                                         [(True, 0), (False, 55)])
                        shot = self.studio.node_action("master", "shutter_fire")
                        self.assertEqual([(n["led_pulse_count"], n["led_last_restore_dim"])
                                          for n in shot["nodes"][1:]], [(1, 55), (0, 0)])
                        self.shoot("toggle_led_flash_mode", group="ALL", enabled=True)
                        for g in order:
                            pending = self.studio.node_action("master", "led_control",
                                                              {"group": g, "dim": 31 if g == "A" else 67})
                            self.assertFalse(pending["frames"])
                        restore = self.studio.node_action("master", "toggle_led_flash_mode",
                                                          {"group": "ALL", "enabled": False})
                        self.assertEqual([n["led_live_dim"] for n in restore["nodes"][1:]], [31, 67])
                        bank = restore["node"]["groups_state"]
                        self.assertEqual([bank[g]["led_dim"] for g in "AB"], [31, 67])
                        both = self.studio.node_action("master", "led_control", {"group": "ALL", "dim": 29})
                        self.assertEqual([f["payload_hex"] for f in both["frames"]], ["A950D600", "A950D11D"])
                    finally:
                        self.studio.close()

    def test_native_linear_headers_and_standard_lamp(self):
        for did in sorted(catalog.X3 | catalog.X3_PRO | {"v100f", "v100o"}):
            with self.subTest(target=did):
                self.controller(did, ttl_protocol="linear", selected_groups=["A"],
                                groups_state={"A": {"mode": "TTL"}})
                self.add("lamp", "ad200proii_mask", group="A", ttl_receive="standard")
                fallback = did in {"v100f", "v100o"}
                for i, (event, header) in enumerate((("shutter_fire", "3D"), ("hss_fire", "25")), 1):
                    shot = self.studio.node_action("master", event, {"e5": {"A": 152}, "b9": {"A": 67}})
                    frames = [f["payload_hex"] for f in shot["frames"]]
                    self.assertLess(frames.index("A950E1" + header), frames.index(f"A950B30{i-1}"))
                    self.assertEqual("A90AB943" in frames, fallback)
                    lamp = next(n for n in shot["nodes"] if n["node_id"] == "lamp")
                    self.assertEqual(lamp["flash_count"], i if fallback else 0)
                    if fallback:
                        self.assertEqual(lamp["last_measurement"]["source"], "B9")
                    else:
                        self.assertIsNone(lamp["last_measurement"])
                self.studio.update_node_config("lamp", {"ttl_receive": "auto"})
                lamp = self.shoot(e5={"A": 152}, b9={"A": 67})
                self.assertEqual(lamp["last_measurement"]["source"], "E5")
                self.studio.remove_node("lamp")
                self.studio.remove_node("master")

    def test_receive_preference(self):
        self.add("master", "it30pros", wireless_mode="TX", shoot_mode="ALL", ttl_protocol="linear",
                 selected_groups=["A"], groups_state={"A": {"mode": "TTL"}})
        for did in sorted(catalog.RX):
            with self.subTest(target=did):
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
        # Pro exposes the complete 16-address bank. X3 hides 0 and 4–9.
        self.add("master", "x3pros")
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

    def test_x3_panel_rejects_hidden_manual_groups(self):
        for tx in sorted(catalog.X3 | catalog.X3_PRO):
            with self.subTest(master=tx):
                if tx in catalog.X3:
                    with self.assertRaises(ValueError):
                        self.add("master", tx, group=0)
                node = self.add("master", tx)
                visible = "ABCDEF123" if tx in catalog.X3 else "ABCDEF0123456789"
                self.assertEqual(node["selected_groups"], list(visible))
                for g in "ABCDEF0123456789":
                    if g in visible:
                        out = self.studio.node_action("master", "set_power", {"group": g, "power": "1/8"})
                        self.assertEqual(out["frames"][-1]["payload_hex"], f"A90{g}BC1E")
                        continue
                    before = self.studio.update_node_config("master", {})["node"]
                    for action in ("set_power", "set_group_power", "set_group_mode", "touch_cycle_mode"):
                        with self.assertRaises(SimError):
                            self.studio.node_action("master", action, {"group": g, "power": "1/8", "mode": "M"})
                    for change in ({"group": g}, {"selected_groups": ["A", g]},
                                   {"groups_state": {g: {"mode": "M"}}}):
                        with self.assertRaises(ValueError):
                            self.studio.update_node_config("master", change)
                    after = self.studio.update_node_config("master", {})["node"]
                    for field in ("group", "mode", "power", "groups_state", "selected_groups", "tx_count"):
                        self.assertEqual(before[field], after[field], (tx, g, field))
                    raw = f"A90{g}BC1E"
                    direct = self.studio.node_action("master", "send_raw", {"hex": raw})
                    self.assertEqual([f["payload_hex"] for f in direct["frames"]], [raw])
                self.studio.remove_node("master")

    def test_standalone_lights_leave_modeling_independent(self):
        for tx in sorted(catalog.TX):
            with self.subTest(master=tx):
                try:
                    master = self.controller(tx)
                    self.assertEqual(master["standalone_lights"], tx in catalog.X3_PRO)
                    self.assertEqual(master["has_bluetooth"], tx in catalog.X3_PRO | catalog.X2T | catalog.XPRO_II)
                    if tx not in catalog.MODELING_REMOTE:
                        self.assertNotIn("led_control", master["supported_actions"])
                        with self.assertRaises(SimError):
                            self.studio.node_action("master", "led_control", {"group": "A", "on": True})
                        continue
                    self.add("lamp", "ad300", group="A")
                    for enabled in (False, True, False):
                        self.studio.update_node_config("master", {"options": {"led_mgr": enabled}})
                        boot = self.studio.node_action("master", "reboot_node")
                        self.assertFalse(boot["frames"])
                        self.assertEqual(boot["node"]["standalone_lights"], enabled)
                        lamp = self.shoot("led_control", group="A", on=True, dim=55, cct=4800)
                        self.assertEqual((lamp["modeling_lamp"], lamp["led_cct"]), (True, 5000))
                        self.assertFalse(self.shoot("led_control", group="A", on=False)["modeling_lamp"])
                finally:
                    self.studio.close()

    def test_local_bicolor_without_radio(self):
        self.assertEqual(catalog.MODELING_CCT, D8)
        for did in sorted(D8):
            with self.subTest(lamp=did):
                self.add("lamp", did)
                act = self.studio.node_action
                for kelvin, old, pro in ((1800, 3000, 2800), (3200, 3000, 3200), (3300, 3500, 3300),
                                         (4800, 5000, 4800), (6500, 6000, 6000)):
                    expected = old if did == "ad300" else pro
                    off = act("lamp", "led_control", {"on": False, "cct": kelvin, "dim": 40})
                    self.assertFalse(off["frames"])
                    self.assertEqual((off["node"]["led_live_dim"], off["node"]["led_cct"]), (0, expected))
                    on = act("lamp", "led_control", {"on": True})
                    self.assertFalse(on["frames"])
                    self.assertEqual((on["node"]["led_live_dim"], on["node"]["led_cct"]), (40, expected))
                    restored = self.studio.update_node_config("lamp", {"led_cct": kelvin})["node"]
                    self.assertEqual(restored["led_cct"], expected)
                    self.assertEqual((restored["tx_count"], restored["flash_count"]), (0, 0))
                if did == "ad300":
                    self.assertIn("toggle_led_flash_mode", restored["supported_actions"])
                    armed = act("lamp", "toggle_led_flash_mode", {"enabled": True})
                    self.assertFalse(armed["frames"])
                    self.assertEqual((armed["node"]["led_live_dim"], armed["node"]["led_cct"]), (0, 6000))
                    disabled = self.studio.update_node_config(
                        "lamp", {"options": {"led_flash_mode": False}})["node"]
                    self.assertNotIn("toggle_led_flash_mode", disabled["supported_actions"])
                    with self.assertRaises(SimError):
                        act("lamp", "led_control", {"on": False, "cct": 3300, "flash_mode": True})
                    unchanged = self.studio.update_node_config("lamp", {})["node"]
                    self.assertEqual((unchanged["modeling_lamp"], unchanged["led_cct"]), (True, 6000))
                else:
                    off = act("lamp", "led_control", {"on": False, "flash_mode": True})["node"]
                    self.assertEqual((off["modeling_lamp"], off["led_live_dim"]), (False, 0))
                self.studio.remove_node("lamp")

    def test_brightness_driver_slots_and_switch_order(self):
        self.controller("x3pros")
        for did in sorted(D8):
            self.add(did, did, group="A")
        act = self.studio.node_action
        for on in (False, True):
            for value in range(101):
                for did in D8:
                    self.studio.update_node_config(did, {"modeling_lamp": on, "led_dim": 65})
                out = act("master", "send_raw", {"hex": f"A90AD1{value:02X}"})
                for lamp in out["nodes"][1:]:
                    did = lamp["device_id"]
                    slot = (max(value - 1, 0) // 10 if did == "ad300" else
                            value if value >= 10 else 65)
                    enabled = value != 0 if did == "ad200proii_mask" else on
                    self.assertEqual((lamp["led_target_slot"], lamp["modeling_lamp"]),
                                     (slot, enabled), (did, on, value))
        for change in ({"on": False, "dim": 40}, {"global_on": False, "dim": 60},
                       {"on": False, "flash_mode": False, "dim": 45}):
            out = act("master", "led_control", {"group": "A", **change})
            self.assertEqual(out["frames"][-1]["payload_hex"], "A90AD300")
            self.assertTrue(all(not n["modeling_lamp"] and n["led_live_dim"] == 0
                                for n in out["nodes"][1:]))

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

    def test_g3_panel_write_extent_without_local_images(self):
        # A small change in the contact ISR can move the padded output
        # into another erase/write block. Catch it in source-only CI.
        import hashlib
        from families import g3_panel
        from flasher.proto_g3 import G3_BLOCK_SIZE

        info = devices.load("v860iin_g3").DEVICE
        source = ROOT / "devices/v860iin_g3/controls/panel.S"
        from families import ad600bm_groups_code as groups
        shared = source.with_name("groups.S").read_bytes()
        self.assertEqual(hashlib.sha256(source.read_bytes() + shared).hexdigest(), g3_panel.asm.SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(shared).hexdigest(), groups.SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(groups.CODE).hexdigest(), groups.SHA256)
        ad = devices.load("ad600bm_g3").DEVICE
        self.assertEqual(ad["out_size"], 55340)
        self.assertLessEqual(ad["base"] + 55 * G3_BLOCK_SIZE, 0x0801E000)
        self.assertEqual(hashlib.sha256(g3_panel.asm.CODE).hexdigest(), g3_panel.asm.SHA256)
        self.assertEqual(80736 + g3_panel.SIZE, info["out_size"])
        folder = ROOT / "devices/shared/m0_dial"
        src = b"".join((folder / f).read_bytes() for f in (
            "entry.S", "dial.c", "../dial_menu.h", "../lamp_sequence.h",
            "../mode_link/codec.h", "../mode_link/dot.h", "../tcm.h", "../scene_fields.h"))
        self.assertEqual(hashlib.sha256(src).hexdigest(), g3_panel.dial.SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(g3_panel.dial.CODE).hexdigest(), g3_panel.dial.SHA256)
        self.assertEqual(info["out_size"], 89920)
        extent = (info["out_size"] + G3_BLOCK_SIZE - 1) // G3_BLOCK_SIZE * G3_BLOCK_SIZE
        self.assertEqual(extent, 88 * G3_BLOCK_SIZE)
        self.assertEqual(info["base"] + extent, 0x08019000)
        self.assertLessEqual(info["base"] + extent, g3_panel.LIMIT)


LEDGER = ROOT / "docs" / "model-workflows.csv"


def workflow_evidence(did):
    """Scopes of specific checks, independent of the results of any one run."""
    scenarios = ["设置", "无线切换"]
    native = ["同步字"]
    observed = []
    partial = {"A12", "A13", "B03"}
    if did in catalog.TX:
        scenarios.extend(("主控", "组编辑", "机位", "单触点", "TCM"))
        native.extend(("快门发包", "机位"))
        observed.extend(("发包至AD200ProII门控", "测光至iT30Pro及WZ门控"))
        partial.update(("A01", "A03", "A14", "B01", "B02", "B07", "B13"))
        if did in catalog.TCM_GROUP | catalog.TCM_BANK:
            partial.add("A05")
    if did in catalog.RX:
        scenarios.append("转接" if did in catalog.RELAY else "测光接收")
        native.append("测光接收")
        observed.append("测光槽")
        partial.update(("A02", "A04"))
    if did in catalog.RX | catalog.MANUAL:
        scenarios.append("手动接收")
        native.append("手动接收")
        observed.append("双路功率槽" if did == "p2400" else "手动功率槽")
    if did in catalog.RELAY:
        native.append("静音位")
        partial.add("A11")
    else:
        # Includes the 1/256 clamp on ad600bm_g3.
        partial.add("A06")
    if did in catalog.LAMPS:
        scenarios.append("本机试闪")
    if did in catalog.DUAL or did == "luxmaster":
        scenarios.append("切换角色")
    if did in catalog.DUAL:
        scenarios.append("光控开关或拒绝")
        partial.add("B08")
    if did in ZOOM:
        scenarios.append("逐组变焦")
        partial.add("B09")
    if did in catalog.SLOTS and did not in catalog.SCENE_PAGES:
        scenarios.append(f"预览{catalog.SLOTS[did]}槽")
        partial.add("B06")
    if did in catalog.IT30 | catalog.V100 | catalog.V480 | catalog.X5:
        native.append("本机测光")
        observed.append("灯头计算")
    if did in catalog.IT30 | catalog.V100:
        scenarios.append("选组重启")
        native.append("Gr页面")
        partial.update(("B04", "B11", "C13"))
    if did in catalog.V100:
        partial.add("B10")
    if did in catalog.V480 | catalog.X5:
        native.append("触控滑条")
        partial.add("C13")
    if did in catalog.X5:
        scenarios.append("合体与拆分")
        native.extend(("组件联动", "补偿回显"))
        partial.update(("B12", "B14"))
    if did == "it32r":
        native.append("休眠唤醒")
        partial.add("C14")
    if did in catalog.IT30 | {"it32_wz", "ad200proii_mask"}:
        native.extend(("手动普通及高速", "测光主闪"))
        observed.append("本机GPIO与定时器")
        partial.add("A09")
    if did in catalog.IT30 | {"it32_wz"}:
        observed.append("线性测光表索引")
    if did == "ad200proii_mask":
        partial.update(("A08", "A10"))
    if did == "p2400":
        native.append("双路预算")
        partial.add("A10")
    if did in catalog.MODELING_REMOTE:
        scenarios.extend(("灯光编辑", "独立灯具开关"))
        partial.update(("C02", "C03", "C06"))
    if did in {"ad200proii_mask", "ad300proii"}:
        scenarios.append("造型灯脉冲")
        partial.add("C01")
    if did in D8:
        scenarios.append("本机及无线调色")
        native.append("亮度与D8接收")
        observed.append("造型灯档位")
        partial.update(("C04", "C05"))
    if did in catalog.X3 | catalog.X3_PRO:
        native.extend(("功率边界", "触控", "频道扫描", "灯光编程"))
        observed.append("射频FIFO")
        partial.update(("A07", "A10", "C08", "C12", "C13"))
    if did in catalog.X3:
        native.extend(("单组调节", "旧组", "USB回调"))
        partial.update(("B05", "B11", "C09"))
    if did in catalog.X3_PRO:
        native.extend(("预设存储", "信息页电量", "灯光调色", "蓝牙串口命令"))
        observed.append("串口回执至灯端档位")
        partial.update(("C07", "C10", "C11"))
    return scenarios, native, observed, partial


def inventory():
    """List partial workflow coverage separately from unexercised applicable codes."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["目标 ID", "型号", "输入版本", "卡口", "板型", "协议模型流程", "本地固件回放",
                     "输出观察点", "首轮部分覆盖功能码", "转入第二轮的适用功能码"])
    for did in sorted(devices.DEVICE_IDS):
        target = target_identity.TARGETS[did]
        scenarios, native, observed, partial = workflow_evidence(did)
        applicable = {k for k, v in feature_evidence.assessments(did).items() if v != "不适用"}
        if not partial <= applicable or not observed:
            raise ValueError((did, sorted(partial - applicable), observed))
        writer.writerow([did, devices.load(did).DEVICE["model"], target.version, target.mount,
                         target.board, " ".join(scenarios), " ".join(native), " ".join(observed),
                         " ".join(sorted(partial)), " ".join(sorted(applicable - partial))])
    return out.getvalue()


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        LEDGER.write_text(inventory(), encoding="utf-8")
    else:
        unittest.main()
