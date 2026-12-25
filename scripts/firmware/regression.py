"""Run independent offline suites from an isolated checkout. A skip is a failed release gate."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .rebuild import checked

TOOLS = (
    "flasher/tests/test_flasher.py",
    "studio/tests/test_ai_studio.py",
    "studio/tests/test_ai_update.py",
    "studio/tests/test_api.py",
    "studio/tests/test_sim_api.py",
    "ble_bridge/tests/test_e2e.py",
)


def counts(log: str, suite: str) -> int:
    if suite.endswith("verify_x3_usb_trigger.py"):
        match = re.search(r"Verification Summary: (\d+)/(\d+) PASS", log)
    elif suite.endswith("verify_x3pro_led_prog.py"):
        match = re.search(r"PASS = (\d+) / (\d+), FAIL = 0\b", log)
    else:
        match = re.search(r"^Ran (\d+) tests? in ", log, re.M)
        if not re.search(r"^OK\s*$", log, re.M) or re.search(r"^OK \(", log, re.M):
            match = None
    if not match or int(match[1]) < 1 or (len(match.groups()) > 1 and match[1] != match[2]):
        raise RuntimeError(f"{suite}: failed, skipped or empty checks\n{log[-1000:]}")
    return int(match[1])


def run(root: Path, inputs: Path, jobs: int) -> dict:
    python = [sys.executable, "-B"]
    os.environ["PYTHON"] = sys.executable
    suites = sorted(p.relative_to(root).as_posix() for p in (root / "keypatch").glob("verify_*.py"))
    if not suites:
        raise RuntimeError("Missing firmware test suite")

    def suite(script):
        if script.endswith("verify_ttl_matrix.py"):
            # Its composite suites are already separate entries here.
            out = checked(
                [*python, "-m", "unittest", "-v", "verify_ttl_matrix.Inventory"], cwd=root / "keypatch"
            )
        elif script.endswith("verify_x3_usb_trigger.py"):
            out = checked([*python, "-m", "keypatch.verify_x3_usb_trigger"], cwd=root)
        else:
            out = checked([*python, script], cwd=root)
        return script, counts(out, script)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        firmware = dict(pool.map(suite, suites))
    print("Firmware suites:", len(firmware), "checks:", sum(firmware.values()), flush=True)
    # Studio tests share a local port. The bridge replay consumes the temporary LED build above.
    tools = dict(suite(name) for name in TOOLS)
    for script in ("verify.py", "verify_c.py"):
        checked([*python, "research/x3pro_gc150/" + script], cwd=root)
    checked(["node", "--check", "studio/static/app.js"], cwd=root)
    probes = sorted((root / "studio/tests").glob("probe_*.mjs"))
    for probe in probes:
        checked(["node", probe], cwd=root)
    print("Desktop and bridge tests:", sum(tools.values()), "UI probes:", len(probes), flush=True)
    result = checked([*python, "scripts/check_feature_builds.py", inputs, "--json"], cwd=root)
    clients = json.loads(result)
    if not clients.get("new"):
        raise ValueError("Missing default cross-client results")
    print("Studio, command line and Android engine cases:", sum(clients.values()), flush=True)
    return dict(
        firmware=firmware,
        tools=tools,
        probes=[p.name for p in probes],
        clients=clients,
        bridge_compilers=[
            name for name in ("riscv32-esp-elf-gcc", "xtensa-esp32s3-elf-gcc") if shutil.which(name)
        ],
    )
