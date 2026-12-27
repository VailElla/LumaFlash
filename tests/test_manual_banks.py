"""Exercise explicit manual preset capture and recall on the virtual bus."""
import unittest

import test_model_workflows as first
import test_workflow_followup as second
import feature_catalog as c
from studio.sim.manager import SimError


class ManualBanks(unittest.TestCase):
    manager_class = first.ModelStudio
    add = first.Workflows.add
    controller = first.Workflows.controller

    def setUp(self):
        self.studio = self.manager_class()
        self.addCleanup(self.studio.close)

    def act(self, name, **params):
        out = self.studio.node_action("master", name, params)
        if name in ("save_scene", "load_scene"):
            self.assertFalse(out["frames"])
        return out

    def test_four_mixed_banks(self):
        for did, layout in sorted(c.MIXED_BANKS.items()):
            with self.subTest(device=did):
                try:
                    self.controller(did, selected_groups=list("ABC"))
                    self.add("left", "ad200proii_mask", group="A")
                    self.add("right", "tt350s", group="B")
                    cfg = self.studio.update_node_config
                    for invalid in (0, 5, "1", True):
                        with self.assertRaises(SimError):
                            self.act("save_scene", slot=invalid)
                    for slot in range(1, 5):
                        cfg("master", {"groups_state": {
                            "A": {"mode": "M", "power": f"1/{2**slot}"},
                            "B": {"mode": "OFF"},
                            "C": {"mode": "TTL", "ttl_comp": -1.0},
                        }})
                        self.act("save_scene", slot=slot)
                    for slot in range(4, 0, -1):
                        cfg("master", {"groups_state": {
                            "A": {"mode": "OFF"}, "B": {"mode": "M", "power": "1/32"},
                            "C": {"mode": "M", "ttl_comp": 0},
                        }})
                        result = self.act("load_scene", slot=slot)["node"]
                        state = result["groups_state"]
                        self.assertEqual(result["selected_groups"], list("ABCDE" if did in c.DOT_SURVEY else layout))
                        self.assertEqual(state["A"]["power"], f"1/{2**slot}")
                        self.assertEqual(state["B"]["mode"], "OFF")
                        self.assertEqual((state["C"]["mode"], state["C"]["ttl_comp"]), ("TTL", -1))
                        shot = self.act("shutter_fire")
                        self.assertIn(f"A90ABC{slot*10:02X}", second.payloads(shot))
                        self.assertEqual(shot["nodes"][1]["power"], f"1/{2**slot}")
                        self.assertEqual(shot["nodes"][2]["flash_count"], 0)
                    if did in c.DOT_SURVEY:
                        cfg("master", {"selected_groups": list(layout)})
                        with self.assertRaises(SimError):
                            self.act("load_scene", slot=1)
                        cfg("master", {"groups_state": {"9": {"mode": "M", "power": "1/2"}}})
                        self.act("save_scene", slot=1)
                        cfg("master", {"groups_state": {"9": {"mode": "OFF"}}})
                        restored = self.act("load_scene", slot=1)["node"]
                        self.assertEqual(restored["groups_state"]["9"]["mode"], "M")
                        self.assertEqual(restored["selected_groups"], list(layout))
                    self.act("reset")
                    cfg("master", {"wireless_mode": "TX", "mode": "M"})
                    with self.assertRaises(SimError):
                        self.act("load_scene", slot=1)
                finally:
                    self.studio.close()

    def test_three_banks(self):
        for did in sorted(c.MANUAL_BANKS):
            with self.subTest(device=did):
                try:
                    initial = self.controller(did)
                    self.assertIn("save_scene", initial["supported_actions"])
                    self.assertIn("load_scene", initial["supported_actions"])
                    self.add("left", "ad200proii_mask", group="A")
                    self.add("right", "tt350s", group="B")
                    for slot in (0, 4, "1", False):
                        with self.assertRaises(SimError):
                            self.act("save_scene", slot=slot)
                    with self.assertRaises(SimError):
                        self.act("load_scene", slot=1)
                    cfg = self.studio.update_node_config
                    scenes = (("1/8", "1/32"), ("1/32", None), ("1/8", "1/4"))
                    for slot, (a, b) in enumerate(scenes, 1):
                        cfg("master", {"groups_state": {
                            "A": {"mode": "M", "power": a},
                            "B": {"mode": "M", "power": b} if b else {"mode": "OFF"},
                        }})
                        out = self.act("save_scene", slot=slot)
                        self.assertEqual(out["action_result"]["occupied"], list(range(1, slot + 1)))
                    cfg("master", {"channel": 2})
                    result = self.act("reboot_node")["node"]
                    self.assertEqual(result["scene_slots_used"], [1, 2, 3])
                    self.assertEqual(self.act("load_scene", slot=1)["node"]["channel"], 2)
                    cfg("master", {"channel": 32})
                    for slot, (a, b) in enumerate(scenes, 1):
                        cfg("master", {"groups_state": {"A": {"power": "1/2"}}})
                        self.act("load_scene", slot=slot)
                        shot = self.act("shutter_fire")
                        sent = second.payloads(shot)
                        self.assertIn("A90ABC" + {"1/8": "1E", "1/32": "32"}[a], sent)
                        self.assertIn("A90BBC" + {None: "FF", "1/32": "32", "1/4": "14"}[b], sent)
                        self.assertEqual(shot["nodes"][1]["power"], a)
                        if b:
                            self.assertEqual(shot["nodes"][2]["power"], b)
                    cfg("master", {"groups_state": {"A": {"mode": "TTL"}}})
                    for name in ("save_scene", "load_scene"):
                        with self.assertRaises(SimError):
                            self.act(name, slot=1)
                    cfg("master", {"wireless_mode": "RX"})
                    with self.assertRaises(SimError):
                        self.act("load_scene", slot=1)
                    self.act("reset")
                    after = cfg("master", {"wireless_mode": "TX", "mode": "M",
                                           "groups_state": {"A": {"mode": "M"}}})["node"]
                    self.assertEqual(after["scene_slots_used"], [])
                    with self.assertRaises(SimError):
                        self.act("load_scene", slot=1)
                finally:
                    self.studio.close()

    def test_recall_retires_rows_absent_when_saved(self):
        for did, layout in sorted(c.MANUAL_BANKS.items()):
            with self.subTest(device=did):
                try:
                    self.controller(did, selected_groups=["A"],
                                    groups_state={"A": {"mode": "M", "power": "1/4"}})
                    self.add("lamp", "tt350s", group="B")
                    self.act("save_scene", slot=1)
                    self.studio.update_node_config("master", {
                        "selected_groups": ["A", "B"], "groups_state": {"B": {"mode": "M", "power": "1/8"}},
                    })
                    first_hit = self.act("shutter_fire")["nodes"][1]["flash_count"]
                    self.assertGreater(first_hit, 0)
                    self.assertEqual(self.act("load_scene", slot=1)["node"]["selected_groups"], list(layout))
                    shot = self.act("shutter_fire")
                    self.assertIn("A90BBCFF", second.payloads(shot))
                    self.assertEqual(shot["nodes"][1]["flash_count"], first_hit)
                finally:
                    self.studio.close()

    def test_wz_presets_follow_the_remote_row_count(self):
        self.controller("it32_wz", mount="C", selected_groups=list("ABCD"),
                        groups_state={"A": {"mode": "TTL", "ttl_comp": -1},
                                      "B": {"mode": "OFF"}, "C": {"mode": "OFF"},
                                      "D": {"mode": "M", "power": "1/4"}})
        self.act("save_scene", slot=2)
        cfg = self.studio.update_node_config
        cfg("master", {"mount": "S", "selected_groups": list("ABC"),
                       "groups_state": {"A": {"mode": "M"}, "D": {"mode": "OFF"}}})
        with self.assertRaises(SimError):
            self.act("load_scene", slot=2)
        self.assertEqual(cfg("master", {})["node"]["groups_state"]["A"]["mode"], "M")
        self.act("save_scene", slot=1)
        cfg("master", {"mount": "C"})
        self.assertEqual(self.act("reboot_node")["node"]["scene_slots_used"], [1, 2])
        with self.assertRaises(SimError):
            self.act("load_scene", slot=1)
        restored = self.act("load_scene", slot=2)["node"]["groups_state"]
        self.assertEqual((restored["A"]["mode"], restored["A"]["ttl_comp"]), ("TTL", -1))
        self.assertEqual((restored["D"]["mode"], restored["D"]["power"]), ("M", "1/4"))

    def test_dock_menu_keeps_the_native_camera_path(self):
        for did in sorted(c.X5):
            for mount, order in (("S", "BCA"), ("C", "BCDA")):
                with self.subTest(device=did, mount=mount):
                    try:
                        self.controller(did, mount=mount, zoom_mm=35)
                        cfg = self.studio.update_node_config
                        for group, mm, packet in (("A", 105, "A90AB269"), ("B", 135, "A90BB287")):
                            out = self.act("set_zoom", source="menu", group=group, zoom_mm=mm)
                            self.assertEqual(second.payloads(out), [packet])
                        if did in c.IT32:
                            self.assertEqual(second.payloads(self.act("set_zoom", group="ALL", zoom_mm=70)),
                                             ["A90AB246"])
                            continue
                        expected = {"A": "A90AB269", "B": "A90BB287", "C": "A90CB223", "D": "A90DB223"}
                        for g in order:
                            self.assertEqual(second.payloads(self.act("shutter_fire"))[-3:],
                                             [expected[g], "A950B402", "D5190000"])
                        cfg("master", {"channel": 2})
                        self.assertEqual(second.payloads(self.act("shutter_fire"))[-3], "A950B223")
                    finally:
                        self.studio.close()

    def test_direct_zoom(self):
        for did, groups in sorted(c.MENU_ZOOM.items()):
            with self.subTest(device=did):
                try:
                    self.controller(did)
                    self.add("left", "tt350s", group="A")
                    self.add("right", "v1s", group="B")
                    for group, mm in (("ALL", 50), ("0", 50), ("A", 54), ("A", True)):
                        with self.assertRaises(SimError):
                            self.act("set_zoom", group=group, zoom_mm=mm)
                    for i, g in enumerate(groups):
                        out = self.act("set_zoom", group=g, zoom_mm=105)
                        self.assertEqual(second.payloads(out), [f"A9{10+i:02X}B269"])
                        if not i:
                            self.assertEqual([n["zoom_mm"] for n in out["nodes"][1:]], [105, 0])
                    self.assertEqual(second.payloads(self.act("set_zoom", group="A", zoom_mm=0)),
                                     ["A90AB200"])
                    zoom = [p for p in second.payloads(self.act("shutter_fire")) if p[4:6] == "B2"]
                    self.assertEqual(zoom, ["A90AB200"] if did == "it32_wz" else [])
                finally:
                    self.studio.close()


if __name__ == "__main__":
    unittest.main()
