"""Repeat the Studio workflows with the local firmware adapters enabled.

Every node must execute a native sync routine. Other operations may still
use protocol models. The native packet and output checks live separately
in verify_model_operations.py.
"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

import test_model_workflows as workflows
from studio.sim.manager import StudioSimManager


class FirmwareStudio(StudioSimManager):
    def _instantiate_node(self, node_id, device_id, kwargs):
        node = super()._instantiate_node(node_id, device_id, kwargs)
        if node.tier >= 3 or node.exec_mode == "protocol_model":
            node.close()
            raise AssertionError((device_id, node.fallback_reason))
        return node


class FirmwareWorkflows(workflows.Workflows):
    manager_class = FirmwareStudio


if __name__ == "__main__":
    unittest.main(verbosity=2)
