"""Compare the host's receipt contract with independent detached operation."""

import unittest

import feature_catalog as catalog
from verify_settings import act, node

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
