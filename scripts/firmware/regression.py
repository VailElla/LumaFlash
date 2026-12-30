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
    "flasher/tests/test_catalog_flash.py",
    "flasher/tests/test_online.py",
    "studio/tests/test_ai_studio.py",
    "studio/tests/test_ai_update.py",
    "studio/tests/test_api.py",
    "studio/tests/test_guide.py",
    "studio/tests/test_v100_single.py",
    "studio/tests/test_live_practice.py",
    "studio/tests/test_sim_api.py",
    "ble_bridge/tests/test_e2e.py",
    "tests/test_model_workflows.py",
    "tests/test_workflow_followup.py",
    "tests/test_device_controls.py",
    "tests/test_control_paths.py",
    "tests/test_local_pulse.py",
    "tests/test_button_power.py",
    "tests/test_lamp_steps.py",
    "tests/test_manual_banks.py",
    "tests/test_preset_preview.py",
    "tests/check_preset_x3.py",
)


def counts(log: str, suite: str) -> int:
    if suite.endswith("verify_x3_usb_trigger.py"):
        match = re.search(r"Verification Summary: (\d+)/(\d+) PASS", log)
    elif suite.endswith("verify_x3pro_led_prog.py"):
        match = re.search(r"PASS = (\d+) / (\d+), FAIL = 0\b", log)
    else:
        match = re.search(r"^Ran (\d+) tests? in ", log, re.MULTILINE)
        if not re.search(r"^OK\s*$", log, re.MULTILINE) or re.search(r"^OK \(", log, re.MULTILINE):
            match = None
    if not match or int(match[1]) < 1 or (len(match.groups()) > 1 and match[1] != match[2]):
        raise RuntimeError(f"{suite}: failed, skipped or empty checks\n{log[-1000:]}")
    return int(match[1])


def check_clients(report: dict, expected: dict[str, str]) -> dict:
    clients, defaults = report["counts"], report["defaults"]
    if not expected or clients.get("new") != len(expected) or defaults != expected:
        changed = sorted(
            k for k in defaults.keys() | expected.keys() if defaults.get(k) != expected.get(k)
        )
        raise ValueError(f"Default client builds differ from the release: {changed}")
    return clients


def run(root: Path, inputs: Path, jobs: int, expected: dict[str, str] | None = None) -> dict:
    python = [sys.executable, "-B"]
    os.environ["PYTHON"] = sys.executable
    compilers = ["riscv32-esp-elf-gcc", "xtensa-esp32s3-elf-gcc"]
    for name in compilers:
        if not shutil.which(name):
            raise FileNotFoundError(f"Bridge tests require {name} on PATH")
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
        elif script.startswith("flasher/tests/"):
            out = checked([*python, "-m", "unittest", script], cwd=root)
        else:
            out = checked([*python, script], cwd=root)
        return script, counts(out, script)

    # These drive the native displays and radio queues in isolated processes.
    # Each harness binds the selected board's symbols when it imports them.
    from feature_catalog import IT30, V100

    def gr_layout(device):
        script = "tests/check_gr_pages.py" if device in IT30 else "tests/check_v100_gr_pages.py"
        out = checked([*python, script, "--inputs", inputs, "--device", device], cwd=root)
        if out.splitlines().count(f"{device}: Gr phase 3 replay passed") != 1:
            raise RuntimeError(f"{device}: missing strict Gr result\\n{out[-1000:]}")
        return device, ["default", "led_mgr"]

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        firmware = dict(pool.map(suite, suites))
        pages = dict(pool.map(gr_layout, sorted(IT30 | V100)))
    print("Gr page replays:", len(pages), "devices, default and led_mgr", flush=True)
    print("Firmware suites:", len(firmware), "checks:", sum(firmware.values()), flush=True)
    # Studio tests share a local port. The bridge replay consumes the temporary LED build above.
    tools = dict(suite(name) for name in TOOLS)
    for script in ("verify.py", "verify_c.py"):
        checked([*python, "research/x3pro_gc150/" + script], cwd=root)
    checked(["node", "--check", "studio/static/app.js"], cwd=root)
    checked(["node", "--check", "studio/static/home.js"], cwd=root)
    checked(["node", "--check", "studio/static/practice.js"], cwd=root)
    probes = sorted((root / "studio/tests").glob("probe_*.mjs"))
    if not probes:
        raise RuntimeError("Missing Studio UI probes")
    for probe in probes:
        checked(["node", probe], cwd=root)
    print("Desktop, bridge and preset tests:", sum(tools.values()), "UI probes:", len(probes), flush=True)
    result = checked([*python, "scripts/check_feature_builds.py", inputs, "--report"], cwd=root)
    report = json.loads(result)
    clients = check_clients(report, report["defaults"] if expected is None else expected)
    print("Studio, command line and Android engine cases:", sum(clients.values()), flush=True)
    return {
        "firmware": firmware,
        "gr_pages": pages,
        "tools": tools,
        "probes": [p.name for p in probes],
        "clients": clients,
        "bridge_compilers": compilers,
        "tools_used": {
            name: checked([name, "--version"], cwd=root).splitlines()[0]
            for name in ("node", "cc", *compilers)
        },
    }
