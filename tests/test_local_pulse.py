"""Keep the local lamp switch independent of wireless edits and exposure."""
import unittest

import test_model_workflows as first
import feature_catalog as c
from studio.sim.manager import SimError
from studio.sim import modeling


class LocalPulse(unittest.TestCase):
    manager_class = first.ModelStudio
    add = first.Workflows.add
    controller = first.Workflows.controller
    shoot = first.Workflows.shoot

    def setUp(self):
        self.studio = self.manager_class()
        self.addCleanup(self.studio.close)

    def check_release(self, did):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        initial = self.add("lamp", did, group="A", power="1/8", modeling_lamp=False)
        self.assertIn("toggle_led_flash_mode", initial["supported_actions"])
        self.assertFalse(initial["led_flash_mode"])
        armed = act("lamp", "toggle_led_flash_mode", {"enabled": True})
        self.assertFalse(armed["frames"])
        self.assertEqual(armed["node"]["modeling_lamp"], did in c.STUDIO_KEY)
        self.assertTrue(armed["node"]["led_flash_mode"])
        self.assertEqual(armed["node"]["led_pulse_ticks"], 16)
        self.assertIsNone(armed["node"]["led_pulse_ms"])
        if did in c.STUDIO_KEY:
            if did in modeling.THREE:
                self.assertEqual(armed["node"]["led_target_slot"], 1)
            self.shoot("send_raw", hex="A90AD300")
        self.assertEqual(self.shoot()["led_pulse_count"], 0)
        self.shoot("send_raw", hex="A90AD301")
        got = self.shoot("send_raw", hex="A90AD12D")
        self.assertEqual((got["modeling_lamp"], got["led_saved_dim"], got["led_live_dim"]),
                         (True, 45, 0))
        self.assertEqual(got["led_target_slot"], modeling.slot(did, 45))
        count = 0
        for action in ("test_fire", "shutter_fire"):
            for ready, protected in ((False, False), (True, True), (True, False)):
                cfg("lamp", {"head_ready": ready, "protected": protected})
                out = self.shoot(action)
                count += int(ready and not protected)
                self.assertEqual((out["led_pulse_count"], out["led_live_dim"]), (count, 0))
                if count:
                    self.assertEqual(out["led_last_restore_dim"], 45)
                    self.assertEqual(out["led_last_restore_slot"], modeling.slot(did, 45))
        changed = self.shoot("send_raw", hex="A90AD155")
        self.assertEqual(changed["led_last_restore_slot"], modeling.slot(did, 45))
        self.assertEqual(changed["led_target_slot"], modeling.slot(did, 85))
        self.assertTrue(self.shoot("send_raw", hex="A90BD300")["modeling_lamp"])
        self.assertFalse(self.shoot("send_raw", hex="A90AD300")["modeling_lamp"])
        self.assertEqual(self.shoot()["led_pulse_count"], count)
        off = act("lamp", "reboot_node")["node"]
        self.assertFalse(off["led_flash_mode"])
        # Restart clears the switch. The Studio session keeps the
        # recorded events and their actual digital settings until reset.
        self.assertEqual(off["led_last_restore_slot"], modeling.slot(did, 45))
        self.assertEqual(off["led_pulse_count"], count)
        for packet in ("A90AD301", "A90AD602"):
            self.assertFalse(self.shoot("send_raw", hex=packet)["led_flash_mode"])
        self.assertFalse(self.shoot("led_control", group="A", flash_mode=True)["led_flash_mode"])
        cfg("lamp", {"led_flash_mode": True})
        disabled = cfg("lamp", {"options": {"led_flash_mode": False}})["node"]
        self.assertFalse(disabled["led_flash_mode"])
        self.assertNotIn("toggle_led_flash_mode", disabled["supported_actions"])
        with self.assertRaises(SimError):
            act("lamp", "toggle_led_flash_mode", {"enabled": True})
        self.assertIsNone(act("lamp", "reset")["node"]["led_last_restore_slot"])

    def test_release(self):
        for did in sorted(c.LOCAL_PULSE - modeling.LOCAL_STEP):
            with self.subTest(device=did):
                try:
                    self.controller("x3pros")
                    self.check_release(did)
                finally:
                    self.studio.close()

    def test_three_local_steps(self):
        self.assertLessEqual(modeling.LOCAL_STEP, c.LOCAL_PULSE)
        act, cfg = self.studio.node_action, self.studio.update_node_config
        for did in sorted(modeling.LOCAL_STEP):
            with self.subTest(device=did):
                try:
                    self.controller("x3pros")
                    self.add("lamp", did, group="A", power="1/8", modeling_lamp=False)
                    for _ in range(3):
                        act("lamp", "cycle_modeling_step")
                    armed = act("lamp", "toggle_led_flash_mode", {"enabled": True})["node"]
                    self.assertEqual((armed["led_target_slot"], armed["led_pulse_ticks"]), (1, 400))
                    self.assertIsNone(armed["led_pulse_ms"])
                    count = 0
                    for step in (1, 2, 3):
                        self.shoot("send_raw", hex="A90AD300")
                        self.assertEqual(self.shoot()["led_pulse_count"], count)
                        self.shoot("send_raw", hex="A90AD301")
                        for packet in ("A90AD12D", "A90AD600", "A90BD300"):
                            info = self.shoot("send_raw", hex=packet)
                            self.assertTrue(info["led_flash_mode"])
                            self.assertEqual((info["led_target_slot"], info["led_live_dim"]), (step, 0))
                        for action in ("test_fire", "shutter_fire"):
                            for ready, protect in ((False, False), (True, True), (True, False)):
                                cfg("lamp", {"head_ready": ready, "protected": protect})
                                out = self.shoot(action)
                                count += int(ready and not protect)
                                self.assertEqual((out["led_pulse_count"], out["led_live_dim"]), (count, 0))
                                self.assertIsNone(out["led_last_restore_dim"])
                            self.assertEqual(out["led_last_restore_slot"], step)
                        here = act("lamp", "cycle_modeling_step")["node"]
                        self.assertEqual(here["led_flash_mode"], step != 3)
                    self.assertFalse(here["modeling_lamp"])
                    act("lamp", "toggle_led_flash_mode", {"enabled": True})
                    self.assertFalse(act("lamp", "reboot_node")["node"]["led_flash_mode"])
                    cfg("lamp", {"options": {"led_flash_mode": False}})
                    with self.assertRaises(SimError):
                        act("lamp", "toggle_led_flash_mode", {"enabled": True})
                finally:
                    self.studio.close()


if __name__ == "__main__":
    unittest.main()
