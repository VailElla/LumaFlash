"""Repeat scene and lens edits using the firmware-backed Studio nodes."""
import unittest

from verify_all_model_workflows import FirmwareStudio
import test_manual_banks as banks


class FirmwareManual(banks.ManualBanks):
    manager_class = FirmwareStudio


if __name__ == "__main__":
    unittest.main()
