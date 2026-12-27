"""Rerun follow-up scenarios with a native sync adapter for every Studio node.

Individual actions may be modeled. Dedicated board tests check actual handlers.
"""
import unittest

from verify_all_model_workflows import FirmwareStudio
import test_workflow_followup as followup


class FirmwareFollowup(followup.Followup):
    manager_class = FirmwareStudio


if __name__ == "__main__":
    unittest.main(verbosity=2)
