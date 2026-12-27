"""Repeat the third-pass Studio checks with native sync on every node."""

import unittest

from verify_all_model_workflows import FirmwareStudio
import test_device_controls as controls


class FirmwareControls(controls.Controls):
    manager_class = FirmwareStudio


if __name__ == "__main__":
    unittest.main(verbosity=2)
