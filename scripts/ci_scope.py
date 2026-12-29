"""Select checks from the complete Git tree delta, never from PR titles or labels."""

from __future__ import annotations

import argparse
from fnmatch import fnmatchcase
import os
import re
import subprocess

# Keep the desktop/Android update protocol and release fixtures tested together.
APP = (
    "android_flasher/*", "flasher/*", "studio/*", "ble_bridge/*",
    "keypatch/*", "devices/*.py", "scripts/firmware/release.json",
    "scripts/build_flasher_exe.py", "scripts/package_app_updates.py",
    "scripts/SignAppUpdate.java", "scripts/package_firmware_library.py",
    "scripts/prepare_release_apps.py", "scripts/check_macos.sh",
    "tests/*updates.py", "tests/check_firmware_library.py", "requirements.txt",
    ".github/workflows/release.yml", "scripts/unified_release_workflow.py", "scripts/release_handoff.py", "tests/check_unified_release.py",
)
FIRMWARE = (
    "keypatch/*", "devices/*", "flasher/*", "scripts/firmware/*",
    "scripts/firmware*.py", "scripts/*release.py", "scripts/publish_firmware.py",
    "scripts/prepare_release_apps.py",
    "scripts/check_compliance.py", "tests/test_firmware_automation.py",
    "studio/guide.py", "studio/static/home.js",
    "studio/fw_official_feed.py", "studio/static/fw_official.js",
    "studio/tests/probe_fw_official.mjs", "studio/tests/test_guide.py",
    "requirements*.txt", ".github/workflows/release.yml", "scripts/unified_release_workflow.py", "scripts/release_handoff.py", "tests/check_unified_release.py",
)
POLICY = {".github/workflows/scope.yml", "scripts/ci_scope.py", "tests/test_ci_scope.py"}
FULL = {"code", "apps", "firmware", "docs"}


def classify(path: str) -> set[str]:
    # Markdown under packaged resource roots may be application data.
    if path.endswith(".md") and not path.startswith((
        "studio/static/", "android_flasher/app/src/", "android_trigger/app/src/",
        "keypatch/devices/", "keypatch/families/", "ble_bridge/protocols/",
    )):
        return {"docs", "code"} if path == "docs/MODEL-WORKFLOWS.md" else {"docs"}
    if path in POLICY:
        return FULL
    if path == "scripts/check_downloads.py":
        return {"code", "docs"}
    checks = {"code"}
    # fnmatchcase '*' also spans directory separators.
    for name, patterns in (("apps", APP), ("firmware", FIRMWARE)):
        if any(fnmatchcase(path, pattern) for pattern in patterns):
            checks.add(name)
    return checks


def plan(event: str, base: str) -> set[str]:
    if event not in {"pull_request", "push"} or not re.fullmatch("[0-9a-f]{40}", base):
        return FULL
    if base == "0" * 40:
        return FULL
    try:
        # Checkout uses the synthetic merge commit on PRs. Compare it to its
        # actual base, and use the entire before..after range on main pushes.
        if event == "pull_request" and subprocess.check_output(
            ["git", "rev-parse", "HEAD^1"], text=True
        ).strip() != base:
            return FULL
        raw = subprocess.check_output([
            "git", "diff", "--raw", "-z", "--no-renames", "--no-ext-diff", base, "HEAD", "--",
        ])
    except subprocess.CalledProcessError:
        return FULL
    # No rename detection: a move out of a build input must still select that build.
    fields = iter(raw.split(b"\0")[:-1])
    checks = set()
    for meta, filename in zip(fields, fields, strict=True):
        old, new = meta[1:].split()[:2]
        if {old, new} - {b"100644", b"100755", b"000000"}:
            return FULL
        checks.update(classify(os.fsdecode(filename)))
    return checks or FULL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True)
    parser.add_argument("--base", default="")
    args = parser.parse_args()
    checks = plan(args.event, args.base)
    for name in sorted(FULL):
        print(f"{name}={str(name in checks).lower()}")


if __name__ == "__main__":
    main()
