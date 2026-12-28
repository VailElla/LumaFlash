"""Catalogue-wide proof of simulated preset applicability and operation.

A registered slot count can describe a device-menu operation without offering
save/recall through the simulator API. Keep the two kinds of evidence separate.
"""
from collections import Counter
import unittest

import test_model_workflows as workflows
import devices
import feature_catalog as catalog
from studio.sim.manager import SimError


class SimPresetCoverage(unittest.TestCase):
    def test_registered_roles_and_presets(self):
        registered = set(devices.DEVICE_IDS)
        self.assertEqual(registered, catalog.ALL)
        coverage = Counter()
        preset_actions = {"save_scene", "load_scene"}
        for model in sorted(registered):
            roles = ("TX", "RX") if model in catalog.DUAL else ("TX",) if model in catalog.TX else ("RX",)
            for role in roles:
                for firmware in ("patched", "original"):
                    with self.subTest(model=model, role=role, firmware=firmware):
                        is_controller = firmware == "patched" and role == "TX"
                        capacity = catalog.SLOTS.get(model)
                        direct = is_controller and model in catalog.SCENE_PAGES
                        studio = workflows.ModelStudio()
                        try:
                            row = studio.add_node({"device_id": model, "node_id": "master", "group": "A",
                                                   "firmware_mode": firmware, "wireless_mode": role,
                                                   "mode": "M", "key_enabled": False})["node"]
                            actions = preset_actions.intersection(row["supported_actions"])
                            self.assertEqual(actions, preset_actions if direct else set())
                            caps = studio._get_node("master").build_caps
                            if not is_controller or not capacity:
                                coverage["not_applicable"] += 1
                                continue
                            self.assertEqual(caps["preset_capacity"], capacity)
                            self.assertEqual(caps["preset_slots"], list(range(1, capacity + 1)))
                            if direct:
                                coverage["save_recall_verified"] += 1
                                self._save_recall(studio, capacity)
                            else:
                                # Menu capacity is not evidence of a supported simulator action.
                                coverage["device_menu_declaration_only"] += 1
                            if deps := catalog.SLOT_DEPS.get(model):
                                closed = studio.update_node_config("master", {"options": dict.fromkeys(deps, False)})["node"]
                                caps = studio._get_node("master").build_caps
                                self.assertEqual(caps["preset_capacity"], capacity)
                                self.assertEqual(caps["preset_slots"], [])
                                self.assertFalse(preset_actions.intersection(closed["supported_actions"]))
                                coverage["build_disabled_verified"] += 1
                        finally:
                            studio.close()
        self.assertEqual(coverage, {"save_recall_verified": 60, "device_menu_declaration_only": 40,
                                    "not_applicable": 278, "build_disabled_verified": 17})

    def _save_recall(self, studio, slot):
        def configure(power):
            return studio.update_node_config("master", {"groups_state": {"A": {"mode": "M", "power": power}}})

        configure("1/8")
        with self.assertRaises(SimError):
            studio.node_action("master", "save_scene", {"slot": slot + 1})
        saved = studio.node_action("master", "save_scene", {"slot": slot})
        self.assertEqual(saved["node"]["scene_slots_used"], [slot])
        self.assertFalse(saved["frames"])
        configure("1/16")
        recalled = studio.node_action("master", "load_scene", {"slot": slot})
        self.assertEqual(recalled["node"]["groups_state"]["A"]["power"], "1/8")
        self.assertFalse(recalled["frames"])
