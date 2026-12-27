"""Studio battery displays, sampled independently at the board thresholds."""
import unittest

import test_model_workflows as first
import feature_catalog as c
from families import button_power
from studio.sim.manager import SimError


class Buttons(unittest.TestCase):
    manager_class = first.ModelStudio
    add = first.Workflows.add
    controller = first.Workflows.controller

    def setUp(self):
        self.studio = self.manager_class()
        self.addCleanup(self.studio.close)

    def sample(self, value, periods=1):
        out = self.studio.node_action("master", "battery_sample", {"adc": value, "periods": periods})
        self.assertFalse(out.get("tx_burst"))
        return out["action_result"]

    def test_power(self):
        self.assertEqual(set(button_power.LEVEL), c.BATTERY_BARS)
        for did in sorted(c.TRIGGERS):
            with self.subTest(device=did):
                try:
                    initial = self.controller(did)
                    active = "battery_sample" in initial["supported_actions"]
                    if did not in c.BATTERY_BARS | c.X1T:
                        self.assertFalse(active)
                        with self.assertRaises(SimError):
                            self.sample(300)
                        continue
                    self.assertTrue(active)
                    for bad, duration in ((-1, 1), (4096, 1), (1.5, 1), (True, 2), (0, 0), (1, 65536)):
                        with self.assertRaises(SimError):
                            self.sample(bad, duration)
                    if did in c.BATTERY_BARS:
                        with self.assertRaises(SimError):
                            self.studio.node_action("master", "battery_sample", {"samples": [0, 0, 0, 0]})
                        for bar, edge in enumerate(button_power.thresholds(did), 1):
                            self.assertEqual(self.sample(edge - 1)["bars"], bar - 1)
                            self.assertEqual(self.sample(edge)["bars"], bar)
                        self.assertTrue(self.sample(0)["low_blink"])
                        self.assertFalse(self.sample(4095)["low_blink"])
                    else:
                        self.check_warning(did)
                    after = self.studio.update_node_config("master", {})["node"]
                    for field in ("radio_record", "tx_count", "groups_state", "options"):
                        self.assertEqual(after[field], initial[field])
                finally:
                    self.studio.close()

    def check_warning(self, did):
        arm = did in ("x1tf", "x1to")
        low, high = (592, 632) if arm else (1925, 1925)
        def series(**params):
            reply = self.studio.node_action("master", "battery_sample", params)
            self.assertFalse(reply.get("tx_burst"))
            return reply["action_result"]

        for bad in (None, [], [1, 2, 3], [1, 2, 3, 4, 5], [1, True, 0, 3],
                    [4096, 2, 3, 4], [-1, 0, 3, 4], "1234"):
            with self.assertRaises(SimError):
                series(samples=bad)
        with self.assertRaises(SimError):
            series(samples=[1, 2, 3, 4], adc=2)
        cases = (([0, 1, 7, 4095], 1), ([591, 0, 592, 4095], 147), ([633, 631, 0, 4095], 158)) if arm else (
            ([0, 150, 166, 4095], 1), ([4095, 1924, 0, 1925], 3519), ([1925, 4095, 1926, 0], 3521))
        for samples, expected in cases:
            result = series(samples=samples)
            self.assertEqual(result["monitor_code"], expected)
            self.assertEqual(result["monitor_display"], f"{expected:04d}")
            self.assertEqual((result["low_threshold"], result["recovery_threshold"]),
                             (148, 158) if arm else (3520, 3520))
        self.assertEqual(self.sample(low - 1, 200)["pending_periods"], 200)
        self.assertEqual(self.sample(low)["pending_periods"], 0)
        self.assertFalse(self.sample(low - 1, 200)["low_blink"])
        on = self.sample(low - 1)
        self.assertTrue(on["low_blink"])
        self.assertIsNone(on["bars"])
        self.assertTrue(self.sample(high - 1, 201)["low_blink"])
        if arm:
            self.assertTrue(self.sample(high, 200)["low_blink"])
        self.assertFalse(self.sample(high)["low_blink"])


if __name__ == "__main__":
    unittest.main()
