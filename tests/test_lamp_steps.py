"""Exercise confirmed single-property edits and bounded in-memory playback."""
import unittest

import test_model_workflows as first
import test_workflow_followup as second
import feature_catalog as c
from studio.sim.manager import SimError


class LampSteps(unittest.TestCase):
    manager_class = first.ModelStudio
    add = first.Workflows.add
    controller = first.Workflows.controller
    shoot = first.Workflows.shoot

    def setUp(self):
        self.studio = self.manager_class()
        self.addCleanup(self.studio.close)

    def act(self, action, expected=(), **params):
        out = self.studio.node_action("master", action, params)
        self.assertEqual(second.payloads(out), list(expected))
        return out

    def head(self, group, field, value):
        return self.act("preview_head", group=group, field=field, value=value)

    def put(self, slot, group, field, value, gap=1):
        self.act("preview_light", group=group, field=field, value=value)
        self.act("store_light_step", slot=slot, gap=gap)

    def test_head(self):
        for did in sorted(c.HEAD_EDITOR):
            with self.subTest(board=did):
                try:
                    current = self.controller(did)
                    self.add("lamp", "ad300proii", group="A")
                    self.assertIn("preview_head", current["supported_actions"])
                    for enabled in (False, True):
                        self.studio.update_node_config("master", {"options": {"led_mgr": enabled}})
                        for group, field, value in (("A", "dim", 9), ("ALL", "dim", 35),
                                                    ("A", "cct", 2600), ("A", "cct", 4201)):
                            with self.assertRaises(SimError):
                                self.head(group, field, value)
                        self.head("A", "on", True)
                        self.act("cancel_head")
                        with self.assertRaises(SimError):
                            self.act("confirm_head")
                        self.head("A", "on", True)
                        self.act("confirm_head", ["A90AD301"])
                        self.head("A", "dim", 55)
                        self.act("confirm_head", ["A90AD600", "A90AD137"])
                        self.head("A", "cct", 3900)
                        self.act("confirm_head", ["A90AD827"])
                        self.head("B", "cct", 4000)
                        lamp = self.act("confirm_head", ["A90BD828"])["nodes"][1]
                        self.assertEqual((lamp["modeling_lamp"], lamp["led_dim"], lamp["led_cct"]),
                                         (True, 55, 3900))
                        self.head("A", "on", False)
                        self.act("confirm_head", ["A90AD300"])
                finally:
                    self.studio.close()

    def test_program(self):
        for did in sorted(c.LAMP_STEPS):
            with self.subTest(board=did):
                try:
                    n = self.controller(did)
                    self.add("lamp", "ad300proii", group="A")
                    self.assertNotIn("run_lights", n["supported_actions"])
                    with self.assertRaises(SimError):
                        self.act("run_lights")
                    cfg = self.studio.update_node_config
                    n = cfg("master", {"options": {"led_mgr": True}})["node"]
                    self.assertIn("run_lights", n["supported_actions"])
                    with self.assertRaises(SimError):
                        self.act("store_light_step", slot=1)
                    if did in c.IT30 | c.V100 | c.V480:
                        self.act("preview_light", group="A", field="flash_cct", value=5600)
                        with self.assertRaises(SimError):
                            self.act("store_light_step", slot=1)
                        self.act("cancel_light")
                    self.put(1, "A", "on", True)
                    self.put(3, "B", "cct", 4000, 2)
                    with self.assertRaises(SimError):
                        self.act("run_lights")
                    self.put(2, "A", "dim", 25, 2)
                    self.put(4, "A", "on", False)
                    for slot, gap in ((0, 1), (1, 0), (True, 1), (5, 2), (2, 100)):
                        with self.assertRaises(SimError):
                            self.act("store_light_step", slot=slot, gap=gap)
                    self.act("run_lights", ["A90AD301"])
                    for delay, payload in ((100, "A90AD119"), (200, "A90BD828"), (200, "A90AD300")):
                        self.act("step_lights", periods=delay - 1)
                        out = self.act("step_lights", [payload])
                    self.assertFalse(out["nodes"][1]["modeling_lamp"])
                    self.assertFalse(out["action_result"]["program"]["playing"])
                    self.act("step_lights", periods=1000)
                    for stop in ("stop_lights", "run_lights", "cancel_light"):
                        self.act("run_lights", ["A90AD301"])
                        self.act(stop)
                        self.act("step_lights", periods=500)
                    self.act("clear_light_step", slot=2)
                    with self.assertRaises(SimError):
                        self.act("run_lights")
                    self.act("reboot_node")
                    with self.assertRaises(SimError):
                        self.act("run_lights")
                    cfg("master", {"options": {"led_mgr": False}})
                    with self.assertRaises(SimError):
                        self.act("preview_light", group="A", field="on", value=True)
                finally:
                    self.studio.close()

    def test_addresses_on_standalone_page(self):
        # Choosing a group to edit in a flash preset, and picking a light
        # from the independent program page, use different address lists.
        for did in sorted(c.LAMP_STEPS):
            groups = ("ABCDEF0123456789" if did in c.BUTTON_MODULE else
                      "ABCDEF123" if did in c.IT30 | c.V100 else
                      "ABCDE" if did == "v480c" else "ABCD" if did in c.V480 else "ABCDEF")
            with self.subTest(device=did):
                try:
                    self.controller(did)
                    self.studio.update_node_config("master", {"options": {"led_mgr": True}})
                    self.add("lamp", "ad300proii", group="F")
                    for code, group in enumerate("0123456789ABCDEF"):
                        if group not in groups:
                            with self.assertRaises(SimError, msg=(did, group)):
                                self.act("preview_light", group=group, field="on", value=True)
                            continue
                        self.put(1, group, "on", True)
                        frame = f"A9{code:02X}D301"
                        out = self.act("run_lights", [frame])
                        self.assertEqual(out["nodes"][1]["modeling_lamp"], group == "F")
                        self.act("confirm_light", [frame])
                        self.act("preview_light", group=group, field="on", value=False)
                        off = self.act("confirm_light", [frame[:-2] + "00"])
                        self.assertFalse(off["nodes"][1]["modeling_lamp"])
                finally:
                    self.studio.close()


if __name__ == "__main__":
    unittest.main()
