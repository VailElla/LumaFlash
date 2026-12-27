"""Keep the local lamp switch independent of wireless edits and exposure."""
import unittest

import test_model_workflows as first
import feature_catalog as c
from studio.sim.manager import SimError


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
        self.assertFalse(armed["frames"] or armed["node"]["modeling_lamp"])
        self.assertTrue(armed["node"]["led_flash_mode"])
        self.assertEqual(self.shoot()["led_pulse_count"], 0)
        self.shoot("send_raw", hex="A90AD301")
        got = self.shoot("send_raw", hex="A90AD12D")
        self.assertEqual((got["modeling_lamp"], got["led_saved_dim"], got["led_live_dim"]),
                         (True, 45, 0))
        count = 0
        for action in ("test_fire", "shutter_fire"):
            for ready, protected in ((False, False), (True, True), (True, False)):
                cfg("lamp", {"head_ready": ready, "protected": protected})
                out = self.shoot(action)
                count += int(ready and not protected)
                self.assertEqual((out["led_pulse_count"], out["led_live_dim"]), (count, 0))
                if count:
                    self.assertEqual(out["led_last_restore_dim"], 45)
        self.assertTrue(self.shoot("send_raw", hex="A90BD300")["modeling_lamp"])
        self.assertFalse(self.shoot("send_raw", hex="A90AD300")["modeling_lamp"])
        self.assertEqual(self.shoot()["led_pulse_count"], count)
        off = act("lamp", "reboot_node")["node"]
        self.assertFalse(off["led_flash_mode"])
        for packet in ("A90AD301", "A90AD602"):
            self.assertFalse(self.shoot("send_raw", hex=packet)["led_flash_mode"])
        self.assertFalse(self.shoot("led_control", group="A", flash_mode=True)["led_flash_mode"])
        cfg("lamp", {"led_flash_mode": True})
        disabled = cfg("lamp", {"options": {"led_flash_mode": False}})["node"]
        self.assertFalse(disabled["led_flash_mode"])
        self.assertNotIn("toggle_led_flash_mode", disabled["supported_actions"])
        with self.assertRaises(SimError):
            act("lamp", "toggle_led_flash_mode", {"enabled": True})

    def test_release(self):
        for did in sorted(c.LOCAL_PULSE):
            with self.subTest(device=did):
                try:
                    self.controller("x3pros")
                    self.check_release(did)
                finally:
                    self.studio.close()


if __name__ == "__main__":
    unittest.main()
