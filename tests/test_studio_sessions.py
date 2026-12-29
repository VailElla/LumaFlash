"""Studio scene replacement and creation through the public simulator routes."""
import unittest
from unittest.mock import patch

from test_model_workflows import SimError, StudioSimManager
from studio.sim.router import handle_sim_request


class StudioSessions(unittest.TestCase):
    def setUp(self):
        self.manager = StudioSimManager(protocol_only=True)
        self.addCleanup(self.manager.close)

    def post(self, path, **body):
        status, result, _ = handle_sim_request(self.manager, "POST", "/api/sim/" + path, body=body)
        self.assertEqual(status, 200)
        return result

    def test_initial_lens_and_power_reach_receiver(self):
        self.post("nodes", node_id="tx", device_id="x3c", group="A", key_enabled=False,
                  zoom_mm=50, power_tenths=30)
        self.post("nodes", node_id="rx", device_id="v1s", group="A", key_enabled=False)
        self.post("nodes/tx/action", action="set_zoom", zoom_mm=0)
        self.post("nodes/tx/action", action="sync_all_groups")
        lamp = self.post("nodes/tx/action", action="shutter_fire")["nodes"][1]
        self.assertEqual((lamp["zoom_mm"], lamp["power"], lamp["flash_count"]), (50, "1/64", 1))

    def test_invalid_lens_never_publishes_node(self):
        with self.assertRaises(SimError) as error:
            self.post("nodes", device_id="x3c", zoom_mm=201)
        self.assertEqual(error.exception.status, 400)
        self.assertEqual(self.manager.studio_state()["nodes"], [])

    def test_x3_compatibility_preset_respects_key_toggle(self):
        preset = self.post("preset", preset="dual_compat", key="0x5A3C")
        tx = preset["nodes"][0]
        self.assertEqual(tx["rf_id"], 99)
        self.assertFalse(tx["key_enabled"])
        shot = self.post("nodes/x3c-dual/action", action="shutter_fire")
        self.assertEqual([n["flash_count"] for n in shot["nodes"]], [0, 1, 1, 1])
        self.post("nodes/x3c-dual/config", key_enabled=True)
        shot = self.post("nodes/x3c-dual/action", action="shutter_fire")
        self.assertEqual([n["flash_count"] for n in shot["nodes"]], [0, 2, 1, 1])

    def test_failed_scene_preserves_live_nodes_and_log(self):
        self.post("preset", preset="dual_compat", key="0x5A3C")
        self.post("nodes/x3c-dual/action", action="shutter_fire")
        before = self.manager.studio_state()
        self.assertTrue(before["rf_recent"])
        load = self.manager.store.get_module

        def missing(device):
            return None if device == "ad300" else load(device)

        with patch.object(self.manager.store, "get_module", side_effect=missing):
            with self.assertRaises(SimError):
                self.post("preset", preset="full_studio", key="0xD789")
        after = self.manager.studio_state()
        for field in ("active_preset", "default_key", "rf_recent", "rf_stats"):
            self.assertEqual(after[field], before[field])
        shot = self.post("nodes/x3c-dual/action", action="shutter_fire")
        self.assertEqual([n["flash_count"] for n in shot["nodes"]], [0, 2, 2, 2])
        scene = self.post("preset", preset="full_studio", key="0xD789")
        self.assertEqual(len(scene["nodes"]), 8)
        self.assertEqual(scene["rf_stats"]["buffered"], 0)
