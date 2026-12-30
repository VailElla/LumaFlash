"""Rebuild all images from committed generated modules on hosted workers without the native SDKs."""
import argparse
import os
from pathlib import Path

import firmware_release as release
import subprocess
import sys
from firmware import archive, build, rebuild, regression


def compile_images(version, inputs, output, jobs):
    local = output / "offline" / archive.valid_version(version)
    local.mkdir(parents=True)
    release.tool_path()
    with release.snapshot() as (root, commit, date):
        required = release.prepare(inputs, root)
        # Release images alone do not exercise the desktop's preserve-shoe
        # builds or their pinned digests. A skipped replay also fails the gate.
        suite = "flasher.tests.test_catalog_flash.TestCatalogFlash.test_x3pron_shoe_and_panel_variants"
        log = rebuild.checked([sys.executable, "-B", "-m", "unittest", suite], cwd=root)
        regression.counts(log, suite)
        rows = build.build(root, local / "firmware", version, jobs, None)
        archive.package(local, dict(schema=archive.SCHEMA, version=version, commit=commit, source_date=date,
                                    profile="shared-default", pairing="D789", count=len(rows), targets=rows,
                                    inputs=required, build_mode="committed-modules"))
    return local


if __name__ == "__main__":
    # Never send a traceback with input or build paths to automated logs.
    import sys
    sys.excepthook = lambda kind, value, tb: print(
        f"Build failed ({kind.__name__})", file=sys.stderr)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--denylist", type=Path, default=os.environ.get("LOCAL_DENYLIST_FILE"))
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    dest, source = args.output.resolve(), args.inputs.resolve()
    local = compile_images(args.version, source, dest, args.jobs)
    # The compiler imports devices from a disposable checkout. Package in fresh
    # processes so lazy module imports cannot refer back to a deleted snapshot.
    common = ["--inputs", source] + (["--denylist", args.denylist] if args.denylist else [])
    subprocess.run([sys.executable, "scripts/public_release.py", "build", local,
                    "--output", dest / "legacy", *common], check=True)
    subprocess.run([sys.executable, "scripts/full_release.py", local, dest / "full", *common], check=True)
