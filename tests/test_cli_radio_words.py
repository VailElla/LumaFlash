"""Console copy should show Chinese roles without changing machine data."""
from argparse import Namespace
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import runpy
from types import SimpleNamespace
import unittest


# Some firmware tests intentionally put keypatch/ before the package root.
cli = SimpleNamespace(**runpy.run_path(str(Path(__file__).resolve().parents[1] / "keypatch/keypatch.py")))


class RadioWords(unittest.TestCase):
    def test_registered_device_help_labels_and_exact_physical_aliases(self):
        self.assertEqual(len(cli.devs.DEVICE_IDS), 129)
        for device in cli.devs.DEVICE_IDS:
            with self.subTest(device=device):
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(cli.cmd_info(Namespace(device=device)), 0)
                lines = output.getvalue().splitlines()
                aliases = [line for line in lines if line.startswith("机身菜单对照")]
                display = "\n".join(line for line in lines if line not in aliases)
                path = r"(?:C\.Fn|KEY) → TTL TX（机身字样）"
                if device in ("x2tc", "xpro2c"):
                    self.assertIn(("C.Fn" if device == "x2tc" else "KEY") + " → TTL TX（机身字样）", display)
                if device in cli.feature_catalog.XPRO | cli.feature_catalog.XPRO_II | cli.feature_catalog.X2T | cli.feature_catalog.DOT:
                    display = re.sub(path, "", display)
                self.assertNotRegex(display, r"(?<![A-Za-z0-9_])(?:RX|TX|TX_ID)(?![A-Za-z_])")
                self.assertNotRegex(display, r"TTL(?:Proto|协议|发送)|TTL (?:Proto\b|发送)")
                if device in ("x2tc", "xpro2c", "v1c"):
                    self.assertTrue(any("TTL 发射 = TTL TX" in line for line in aliases))
                elif device in ("tt350s", "v350s"):
                    self.assertTrue(any("TTL 发射 = tL" in line and "TTL 接收 = rL" in line
                                        for line in aliases))
                elif device in ("v100s", "x3c", "it32_wz", "ad200proii_mask"):
                    self.assertFalse(aliases)

    def test_patch_log_localizes_only_descriptions(self):
        record = {"desc":"TTL TX / TTL RX；TTL Proto、TTL协议；TX ID 2；RX_FIFO",
                  "before":"dead", "after":"beef"}
        output = StringIO()
        with redirect_stdout(output):
            cli._print_patch_log([record])
        self.assertIn("TTL 发射 / TTL 接收；TTL 协议、TTL 协议；机位编号 2；RX_FIFO", output.getvalue())
        self.assertIn("dead", output.getvalue())
        self.assertIn("beef", output.getvalue())
        self.assertIn("TTL TX", record["desc"])
