"""Drive Studio lamp programs with the local firmware adapters enabled."""
import unittest

from verify_all_model_workflows import FirmwareStudio
import test_lamp_steps as steps


class FirmwarePrograms(steps.LampSteps):
    manager_class = FirmwareStudio


if __name__ == "__main__":
    unittest.main()
