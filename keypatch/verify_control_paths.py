"""Require native sync for the current path and local lamp workflows."""
import unittest

from verify_all_model_workflows import FirmwareStudio
import test_control_paths as controls
import test_local_pulse as lamp


class FirmwarePaths(controls.Paths):
    manager_class = FirmwareStudio


class FirmwareLocalPulse(lamp.LocalPulse):
    manager_class = FirmwareStudio


if __name__ == "__main__":
    unittest.main(verbosity=2)
