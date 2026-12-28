"""Compare the host's receipt contract with independent detached operation."""

import unittest

import antireplay
import feature_catalog as catalog
from verify_settings import act, node

from studio.sim import protocol
from studio.sim.manager import StudioSimManager


class Dock(unittest.TestCase):
    def test_connection_and_journal(self):
        count = 0
        for d in sorted(catalog.X5):
            n = node(d, wireless_mode="TX", key_enabled=False)
            n.configure(
                dict(
                    single_contact=True,
                    selected_groups=list("ABCD"),
                    rf_id=15,
                    channel=3,
                    groups_state={
                        "A": dict(mode="M", power="1/8"),
                        "B": dict(mode="M", power="1/32"),
                        "C": dict(mode="OFF"),
                        "D": dict(mode="M", power="1/64"),
                    },
                )
            )
            last = 0
            for part in n.profile["identity"]["components"]:
                digest = part["sha256"]
                count += 1
                with self.subTest(device=d, slot=part["id"]):
                    with self.assertRaises(ValueError):
                        act(n, "x5_connect", sha256=digest[:-1])
                    connect = act(n, "x5_connect", sha256=digest)["dock"]
                    self.assertIsNone(connect["saved"])
                    self.assertGreater(connect["session"], last)
                    last = connect["session"]
                    self.assertEqual(act(n, "contact_fire")["ignored"], "unconfirmed")
                    self.assertFalse(
                        act(n, "x5_sync", interrupt="before_write")["dock"]["confirmed"]
                    )
                    act(n, "x5_detach")
                    self.assertEqual(act(n, "x5_fire")["ignored"], "no_record")
                    act(n, "x5_connect", sha256=digest)
                    out = n.perform_action("x5_sync")
                    self.assertFalse(n.perform_action("x5_sync")["tx_burst"])
                    levels = [
                        30,
                        50,
                        255,
                        255 if d == "it32_wz" and part["mount"] != "C" else 60,
                    ]
                    self.assertEqual(out["result"]["dock"]["saved"]["levels"], levels)
                    self.assertEqual(out["result"]["dock"]["display"], "X5 M OK")
                    self.assertEqual(
                        [
                            f["payload"][3]
                            for f in out["tx_burst"]
                            if f["payload"][2] == 188
                        ],
                        levels,
                    )
                    self.assertEqual(act(n, "contact_fire")["local_pulses_us"], [0])
                    act(n, "x5_reboot")
                    self.assertEqual(act(n, "contact_fire")["ignored"], "unconfirmed")
                    n.configure(
                        {"channel": 13, "groups_state": {"A": {"power": "1/2"}}}
                    )
                    failed = act(n, "x5_sync", interrupt="readback")["dock"]
                    self.assertFalse(failed["confirmed"])
                    self.assertEqual(failed["saved"]["levels"], levels)
                    act(n, "x5_detach")
                    out = n.perform_action("x5_fire", {"closed": True})
                    self.assertEqual(out["transmitter"].channel, 3)
                    self.assertEqual(out["result"]["local_pulses_us"], [])
                    self.assertEqual(out["tx_burst"][-1]["payload"].hex(), "d509")
                    self.assertEqual(
                        act(n, "x5_fire", closed=True)["ignored"], "duplicate"
                    )
                    self.assertFalse(
                        n.perform_action("x5_fire", {"closed": False})["tx_burst"]
                    )
                    act(n, "x5_connect", sha256=digest)
                    for fault in ("before_ack", "corrupt_ack"):
                        check = act(n, "x5_sync", interrupt=fault)["dock"]
                        self.assertFalse(check["confirmed"])
                        self.assertEqual(check["saved"]["channel"], 13)
                        self.assertEqual(check["saved"]["levels"][0], 10)
                        self.assertEqual(
                            act(n, "contact_fire")["ignored"], "unconfirmed"
                        )
                    self.assertTrue(act(n, "x5_sync")["dock"]["confirmed"])
                    n.configure({"single_contact": False})
                    self.assertEqual(n.snapshot()["x5_link"]["display"], "X5 OFF?")
                    self.assertEqual(act(n, "x5_sync")["dock"]["display"], "X5 OFF")
                    act(n, "x5_detach")
                    self.assertEqual(
                        act(n, "x5_fire", closed=True)["ignored"], "digital_only"
                    )
                    act(n, "x5_fire", closed=False)
                    self.assertEqual(act(n, "x5_fire")["source"], "detached_digital")
                    n.configure(
                        {
                            "channel": 3,
                            "single_contact": True,
                            "groups_state": {"A": {"power": "1/8"}},
                        }
                    )
        self.assertEqual(count, 21)

    def test_on_camera_only(self):
        for d in catalog.X5:
            n = node(d, wireless_mode="ONCAM")
            n.configure({"single_contact": True})
            for part in n.profile["identity"]["components"]:
                act(n, "x5_connect", sha256=part["sha256"])
                self.assertFalse(n.perform_action("x5_sync")["tx_burst"])
                self.assertEqual(act(n, "contact_fire")["local_pulses_us"], [0])
                act(n, "x5_detach")
                self.assertEqual(act(n, "x5_fire")["ignored"], "local_only")

    def test_it32r_detached_ar_and_slot(self):
        bus = StudioSimManager()
        self.addCleanup(bus.close)
        radio = dict(channel=17, rf_id=51, key_enabled=True)
        bus.add_node(dict(
            device_id="it32r", node_id="host", wireless_mode="TX", **radio,
            anti_replay=True, selected_groups=list("ABDF"),
            groups_state={g: dict(mode="M", power="1/32") for g in "ABDF"},
        ))
        host = bus._get_node("host")
        for receiver, ar in (("key", False), ("secure", True)):
            bus.add_node(dict(
                device_id="it32r", node_id=receiver, wireless_mode="RX", **radio,
                anti_replay=ar, group="B", key=host.key,
            ))
        parts = host.profile["identity"]["components"]
        self.assertEqual(len(parts), 7)
        sync = protocol.encode_private_sync(host.key, 51)
        fires = 0
        for part in parts:
            for slot in range(4):
                for center in (True, False):
                    with self.subTest(module=part["id"], slot=slot, center=center):
                        bus.update_node_config("host", dict(
                            tx_id=slot, single_contact=center,
                            shoot_mode="ONE" if center else "ALL",
                        ))
                        bus.node_action("host", "x5_connect", {"sha256": part["sha256"]})
                        attached = bus.node_action("host", "x5_sync")["frames"]
                        self.assertEqual(len(attached), 8 if center else 0)
                        for f in attached:
                            self.assertTrue(f["anti_replay"])
                            self.assertEqual(f["ar_tx_id"], slot)
                        bus.node_action("host", "x5_detach")
                        bus.node_action("host", "x5_reboot")
                        counter = host.ar_ctr
                        out = bus.node_action("host", "x5_fire")
                        self.assertTrue(host.is_anti_replay_active())
                        self.assertEqual((host.tx_id, host.ar_ctr), (slot, counter))
                        frames = out["frames"]
                        for f in frames:
                            self.assertEqual(f["tx_node_id"], "host." + part["id"])
                            self.assertEqual(f["sync"], sync)
                            self.assertTrue(f["anti_replay"])
                            self.assertTrue(f["white_data"])
                            self.assertEqual(f["ar_tx_id"], slot)
                            self.assertGreater(f["ar_ctr"], counter)
                        expected = ["A9507B00", "A90AB101", "A90ABC32", "A90BB101", "A90BBC32"]
                        if center:
                            expected.extend(["A90CB101", "A90CBCFF"])
                        expected.extend(["A90DB101", "A90DBC32", "D5090000" if center else "D5190000"])
                        payloads = [antireplay.unpack_secure_frame(
                            host.key, bytes.fromhex(f["payload_hex"]), channel=17, rf_id=51)
                            for f in frames]
                        self.assertTrue(all(p["ok"] for p in payloads))
                        self.assertEqual([p["payload4"].hex().upper() for p in payloads], expected)
                        fires += 1
                        nodes = {n["node_id"]: n for n in out["nodes"]}
                        self.assertEqual(nodes["key"]["flash_count"], 0)
                        self.assertEqual(nodes["secure"]["flash_count"], fires)

    def test_host_and_another_lamp(self):
        bus = StudioSimManager()
        self.addCleanup(bus.close)
        for d in catalog.X5:
            with self.subTest(device=d):
                spec = dict(
                    device_id=d,
                    node_id=d,
                    wireless_mode="TX",
                    channel=17,
                    rf_id=51,
                    key_enabled=False,
                    single_contact=True,
                    selected_groups=["B"],
                    group="B",
                    groups_state={"B": {"mode": "M", "power": "1/32"}},
                )
                bus.add_node(spec)
                bus.add_node(
                    dict(
                        device_id="ad200proii_mask",
                        node_id=d + "-peer",
                        group="B",
                        channel=17,
                        rf_id=51,
                        key_enabled=False,
                    )
                )
                n = bus._get_node(d)
                part = n.profile["identity"]["components"][3]
                bus.node_action(d, "x5_connect", {"sha256": part["sha256"]})
                bus.node_action(d, "x5_sync")
                bus.node_action(d, "x5_detach")
                bus.update_node_config(
                    d, {"wireless_mode": "RX", "groups_state": {"B": {"power": "1/2"}}}
                )
                out = bus.node_action(d, "x5_fire")
                self.assertEqual(out["frames"][-1]["tx_node_id"], d + "." + part["id"])
                by_id = {n["node_id"]: n for n in out["nodes"]}
                for receiver in (d, d + "-peer"):
                    self.assertEqual(by_id[receiver]["flash_count"], 1)
                    self.assertEqual(by_id[receiver]["power"], "1/32")
                bus.update_node_config(d, {"channel": 19})
                out = bus.node_action(d, "x5_fire")
                by_id = {n["node_id"]: n for n in out["nodes"]}
                self.assertEqual(by_id[d]["flash_count"], 1)
                self.assertEqual(by_id[d + "-peer"]["flash_count"], 2)


if __name__ == "__main__":
    unittest.main()
