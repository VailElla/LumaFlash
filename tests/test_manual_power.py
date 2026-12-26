"""Check the freestanding panel rule against the shared radio contract."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "keypatch"))
from radio_values import MAX_ATTENUATION, OFF, resolve_power


class ManualPower(unittest.TestCase):
    def test_all_bytes_on_all_floors(self):
        code = r"""
#include <stdio.h>
#include "manual_power.h"
int main(void) {
    for (unsigned floor = 0; floor <= LF_LOWEST; ++floor)
        for (int od = 0; od <= 1; ++od)
            for (unsigned v = 0; v < 256; ++v) {
                putchar(lf_manual(v, floor, od));
                putchar(lf_in_range(v, floor, od));
            }
    return ferror(stdout);
}
"""
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "manual"
            subprocess.run([shutil.which("cc") or "cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-I", ROOT / "devices/shared", "-o", binary, "-xc", "-"],
                           input=code, text=True, check=True)
            actual = subprocess.check_output([binary])
        self.assertEqual(len(actual), (MAX_ATTENUATION + 1) * 2 * 256 * 2)
        rows = iter(actual)
        for floor in range(MAX_ATTENUATION + 1):
            for od in (False, True):
                for v in range(256):
                    try:
                        expected = resolve_power(v, floor=floor, overdrive=od).effective
                    except ValueError:
                        # The final firmware filter fails closed on reserved BC bytes.
                        expected = OFF
                    self.assertEqual((next(rows), next(rows)),
                                     (expected, v == expected and v != OFF), (floor, od, v))


if __name__ == "__main__":
    unittest.main()
