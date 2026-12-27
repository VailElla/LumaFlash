"""Rebuild all images from committed generated modules on hosted workers without the native SDKs."""
import argparse
import os
from pathlib import Path

import firmware_release as release
import subprocess
import sys
from firmware import archive, build


def compile_images(version, inputs, output, jobs):
    local = output / "offline" / archive.valid_version(version)
    local.mkdir(parents=True)
    release.tool_path()
    with release.snapshot() as (root, commit, date):
        required = release.prepare(inputs, root)
        rows = build.build(root, local / "firmware", version, jobs, None)
        archive.package(local, dict(schema=archive.SCHEMA, version=version, commit=commit, source_date=date,
                                    profile="shared-default", pairing="6B21", count=len(rows), targets=rows,
                                    inputs=required, build_mode="committed-modules"))
    return local


if __name__ == "__main__":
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
