"""Exercise explicit manual preset capture and recall on the virtual bus."""
import unittest

import test_model_workflows as first
import test_workflow_followup as second
import devices
import feature_catalog as c
import target_identity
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

    def test_contact_latch_does_not_lock_presets_after_restart_or_exit(self):
        for did in sorted(c.SCENE_PAGES.keys() - {"it32_wz"}):
            with self.subTest(device=did):
                try:
                    self.controller(did, single_contact=True, shoot_mode="ONE")
                    self.act("save_scene", slot=1)
                    for restart in (True, False):
                        self.assertTrue(self.act("contact_fire", closed=True)["frames"])
                        self.assertFalse(self.act("contact_fire", closed=True)["frames"])
                        with self.assertRaises(SimError):
                            self.act("load_scene", slot=1)
                        if restart:
                            self.act("set_powered", on=False)
                            self.act("set_powered", on=True)
                            self.act("load_scene", slot=1)
                        self.studio.update_node_config("master", {"single_contact": False})
                        self.act("load_scene", slot=1)
                        self.act("save_scene", slot=1)
                        self.studio.update_node_config("master", {"single_contact": True})
                finally:
                    self.studio.close()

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

    def test_mixed_recall_checks_the_live_controller_before_changing_any_row(self):
        for did in sorted(c.MIXED_BANKS):
            with self.subTest(device=did):
                try:
                    self.controller(did, group="A", groups_state={
                        "A": {"mode": "M", "power": "1/4"}, "B": {"mode": "TTL"},
                    })
                    self.act("save_scene", slot=1)
                    cfg = self.studio.update_node_config
                    before = cfg("master", {"single_contact": True, "groups_state": {
                        "A": {"mode": "M", "power": "1/16"}, "B": {"mode": "OFF"},
                    }})["node"]
                    with self.assertRaises(SimError):
                        self.act("load_scene", slot=1)
                    after = cfg("master", {})["node"]
                    for key in ("groups_state", "selected_groups", "tx_count", "scene_slots_used"):
                        self.assertEqual(after[key], before[key])
                    self.act("save_scene", slot=2)
                    self.assertTrue(self.act("load_scene", slot=2)["node"]["single_contact"])
                    cfg("master", {"single_contact": False})
                    restored = self.act("load_scene", slot=1)["node"]
                    self.assertEqual(restored["groups_state"]["B"]["mode"], "TTL")
                    self.assertEqual(restored["groups_state"]["A"]["power"], "1/4")
                    if did in c.TRIGGERS:
                        self.assertEqual(restored["power"], "1/4")
                finally:
                    self.studio.close()

    def test_recall_rejects_unavailable_ttl_rows(self):
        for did in sorted(c.X1T):
            with self.subTest(device=did):
                try:
                    self.controller(did, selected_groups=list("ABCD"),
                                    groups_state={"D": {"mode": "TTL"}})
                    self.act("save_scene", slot=1)
                    cfg = self.studio.update_node_config
                    cfg("master", {"three_group_limit": True, "groups_state": {"D": {"mode": "OFF"}}})
                    with self.assertRaises(SimError):
                        self.act("load_scene", slot=1)
                    self.assertEqual(cfg("master", {})["node"]["groups_state"]["D"]["mode"], "OFF")
                    cfg("master", {"three_group_limit": False})
                    self.assertEqual(self.act("load_scene", slot=1)["node"]["groups_state"]["D"]["mode"], "TTL")
                finally:
                    self.studio.close()

    def test_wide_preset_capacity_does_not_enable_extra_groups(self):
        for did in sorted(c.SHORT_SURVEY):
            with self.subTest(device=did):
                try:
                    initial = self.add("master", did, shoot_mode="ALL")
                    self.assertEqual([g for g, row in initial["groups_state"].items()
                                      if row["mode"] != "OFF"], list("ABCDE"))
                    self.add("letter", "ad200proii_mask", group="F")
                    self.add("number", "tt350s", group="9")
                    self.act("save_scene", slot=1)
                    self.assertEqual([n["flash_count"] for n in self.act("shutter_fire")["nodes"][1:]], [0, 0])
                    self.act("set_group_mode", group="F", mode="M")
                    numeric = "9" in c.MIXED_BANKS[did]
                    if numeric:
                        self.act("set_group_mode", group="9", mode="M")
                    lit = [1, int(numeric)]
                    self.assertEqual([n["flash_count"] for n in self.act("shutter_fire")["nodes"][1:]], lit)
                    self.act("load_scene", slot=1)
                    self.assertEqual([n["flash_count"] for n in self.act("shutter_fire")["nodes"][1:]], lit)
                finally:
                    self.studio.close()

    def test_recall_drops_old_tcm_readings_even_when_the_row_stays_ttl(self):
        for did in sorted(c.MIXED_BANKS):
            with self.subTest(device=did):
                try:
                    self.controller(did, group="A", groups_state={"A": {"mode": "TTL", "ttl_comp": -1}})
                    self.act("save_scene", slot=1)
                    self.studio.update_node_config("master", {"groups_state": {"A": {"ttl_comp": 0}}})
                    self.act("shutter_fire", meter_ev={"A": -2})
                    restored = self.act("load_scene", slot=1)["node"]
                    if did in c.TRIGGERS:
                        self.assertEqual(restored["mode"], "TTL")
                    self.assertFalse(self.act("tcm_convert")["action_result"]["converted"])
                    self.act("shutter_fire", meter_ev={"A": -2})
                    fresh = self.act("tcm_convert")["action_result"]["converted"]
                    self.assertEqual([(row["group"], row["power"]) for row in fresh], [("A", "1/8")])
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

    def test_dock_change_retires_pending_edits_and_wz_zoom_overrides(self):
        for did in sorted(c.X5):
            parts = target_identity.identify(devices.load(did).DEVICE)["components"]
            for part in parts:
                with self.subTest(device=did, component=part["id"]):
                    try:
                        previous = "S" if part["mount"] == "C" else "C"
                        self.controller(did, mount=previous, zoom_mm=35, options={"led_mgr": True})
                        self.act("set_zoom", source="menu", group="A", zoom_mm=105)
                        self.act("preview_head", group="A", field="dim", value=25)
                        self.act("preview_light", group="A", field="on", value=True)
                        self.act("store_light_step", slot=1)
                        self.act("x5_connect", sha256=part["sha256"])
                        for action in ("confirm_head", "confirm_light", "run_lights"):
                            with self.assertRaises(SimError, msg=action):
                                self.act(action)
                        if did == "it32_wz":
                            zoom = [p for p in second.payloads(self.act("shutter_fire")) if p[4:6] == "B2"]
                            self.assertEqual(zoom, ["A950B223"])
                    finally:
                        self.studio.close()

    def test_detached_x5_does_not_share_the_host_editor(self):
        for did in sorted(c.X5):
            for part in target_identity.identify(devices.load(did).DEVICE)["components"]:
                with self.subTest(device=did, component=part["id"]):
                    try:
                        self.controller(did, mount=part["mount"], zoom_mm=35, options={"led_mgr": True})
                        self.act("x5_connect", sha256=part["sha256"])
                        self.act("set_zoom", source="menu", group="A", zoom_mm=105)
                        self.act("x5_sync")
                        self.act("x5_detach")
                        separate = second.payloads(self.act("x5_fire"))
                        self.assertTrue(separate)
                        if did == "it32_wz":
                            self.assertNotIn("A90AB269", separate)
                            self.assertEqual(second.payloads(self.act("shutter_fire"))[-3], "A90AB269")
                        cfg = self.studio.update_node_config
                        module = cfg("master", {"x5_sha256": part["sha256"]})["node"]
                        self.assertIsNone(module["led_live_dim"])
                        for action, params in (
                            ("toggle_modeling", {}),
                            ("preview_head", dict(group="A", field="dim", value=25)),
                            ("preview_light", dict(group="A", field="on", value=True)),
                            ("save_scene", dict(slot=1)),
                        ):
                            self.assertNotIn(action, module["supported_actions"])
                            with self.assertRaises(SimError):
                                self.act(action, **params)
                        with self.assertRaises(SimError):
                            self.act("set_zoom", source="menu", group="A", zoom_mm=105)
                        if did in c.IT32:
                            # The separate host zoom bank still works independently.
                            self.assertIn("set_zoom", module["supported_actions"])
                            self.assertEqual(second.payloads(self.act("set_zoom", group="A", zoom_mm=70)),
                                             ["A90AB246"])
                        else:
                            self.assertNotIn("set_zoom", module["supported_actions"])
                        host = cfg("master", {"mount": part["mount"]})["node"]
                        self.assertIn("preview_head", host["supported_actions"])
                        self.assertIn("set_zoom", host["supported_actions"])
                    finally:
                        self.studio.close()


if __name__ == "__main__":
    unittest.main()
