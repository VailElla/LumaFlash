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

    def pair(self, tx, rx):
        self.add("master", tx, wireless_mode="TX", shoot_mode="ALL",
                 selected_groups=["A", "B"], groups_state={
                     "A": {"mode": "M", "power": "1/8"}, "B": {"mode": "OFF"}},
                 **({"mount": "S"} if tx in catalog.X5 else {}))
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
