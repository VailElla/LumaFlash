#!/usr/bin/env python3
"""Build the complete local firmware catalog. No download, USB access, upload or live update."""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path

from firmware import archive, build, rebuild, regression
from firmware.catalog import render_catalog

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUTS = ROOT / ".local/inputs"
DEFAULT_OUTPUT = ROOT / ".artifacts/firmware"


def tool_path():
    tools = ROOT / ".local/tools"
    paths = [
        tools / sub
        for sub in ("bin", "gcc/bin", "ziglang", "riscv32-esp-elf/bin", "xtensa-esp32s3-elf/bin")
    ]
    paths.extend(
        [
            Path(sys.executable).parent,
            Path(sys.prefix)
            / "lib"
            / f"python{sys.version_info.major}.{sys.version_info.minor}/site-packages/ziglang",
        ]
    )
    os.environ["PATH"] = os.pathsep.join([*(str(p) for p in paths if p.is_dir()), os.environ["PATH"]])
    for var in (
        "PYTHONOPTIMIZE",
        "PYTHONPATH",
        "PYTHONHOME",
        "GODOX_AR_SECRET",
        "OPENFLASH_ACTIVE_CONTENT",
        "GODOX_DATA_DIR",
        "OPENFLASH_DATA_DIR",
        "LUMAFLASH_BASELINES",
        "LUMAFLASH_INPUT_REGISTRY",
    ):
        os.environ.pop(var, None)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=ROOT)


@contextmanager
def snapshot():
    """Compile and test the exact commit, never a folder containing old generated output."""
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise RuntimeError(
            "Source tree has uncommitted changes. Commit the intended sources before building."
        )
    revision = git("rev-parse", "HEAD").decode().strip()
    commit_date = int(git("show", "-s", "--format=%ct", revision))
    with tempfile.TemporaryDirectory(prefix="lumaflash-source-") as temp:
        root = Path(temp).resolve()
        with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", revision))) as bundle:
            if any(not (f.isfile() or f.isdir()) for f in bundle):
                raise ValueError("Source snapshot contains a link or special file")
            bundle.extractall(root, filter="data")
        previous = Path.cwd()
        try:
            os.chdir(root)
            build.configure(root)
            yield root, revision, commit_date
        finally:
            os.chdir(previous)


def prepare(inputs: Path, root: Path):
    required = build.expected()
    build.check_inputs(inputs, required, root)
    print(f"Checked {len(required)} inputs for {len(build.registry())} targets", flush=True)
    return required


def release(args):
    version = archive.valid_version(args.version)
    output = args.output
    destination = output / version
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"{version} exists. Published local versions are immutable.")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    existing = archive.history(output)
    previous = existing[0] if existing else None
    if args.compare:
        previous = archive.verify(output / args.compare, args.compare)
    with (
        snapshot() as (root, revision, source_date),
        tempfile.TemporaryDirectory(dir=output, prefix=".stage-") as temp,
    ):
        # Keep the archive transaction outside the source checkout. A failed job never appears in the index.
        stage = Path(temp) / version
        stage.mkdir()
        inputs = prepare(args.inputs, root)
        source = rebuild.rebuild(root, root, args.jobs)
        rows = build.build(root, stage / "firmware", version, args.jobs, args.expect_images)
        results = regression.run(root, root, args.jobs, {row["id"]: row["sha256"] for row in rows})
        manifest = {
            "schema": archive.SCHEMA,
            "version": version,
            "commit": revision,
            "source_date": source_date,
            "profile": "shared-default",
            "pairing": f"{build.PUBLIC_KEY:04X}",
            "count": len(rows),
            "targets": rows,
            "inputs": inputs,
            "rebuild": source,
            "regression": results,
            "matched_reference": args.expect_images is not None,
        }
        if previous:
            manifest["comparison"] = archive.compare(previous, manifest)
        archive.package(stage, manifest)
        archive.verify(stage, version, build.registry())
        # Re-read the archive in case another process completed while this one was building.
        with catalog_lock(output):
            other = archive.history(output)
            if destination.exists() or destination.is_symlink():
                raise FileExistsError(version)
            page = render_catalog([manifest, *other], output, staged=stage)
            update_page(output, page, stage=stage)
    print(f"Verified local release {destination.name} and catalog")


@contextmanager
def catalog_lock(root: Path):
    marker = root / ".catalog-lock"
    marker.mkdir()
    try:
        yield
    finally:
        marker.rmdir()


def update_page(output: Path, content: str, *, stage: Path | None = None):
    """Publish a verified release and roll it back if the index cannot be replaced."""
    with tempfile.TemporaryDirectory(dir=output, prefix=".index-") as temp:
        tmp = Path(temp) / "index.html"
        tmp.write_text(content, encoding="utf-8")
        if stage is not None:
            destination = output / stage.name
            stage.rename(destination)
        try:
            tmp.replace(output / "index.html")
        except OSError:
            if stage is not None:
                destination.rename(stage)
            raise


def main():
    if not __debug__ or sys.version_info < (3, 12):
        raise SystemExit("Use Python 3.12 or later with assertions enabled")
    tool_path()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("inputs", "sources", "regress", "build", "verify", "compare", "catalog"):
        cmd = sub.add_parser(name)
        if name in ("inputs", "sources", "regress", "build"):
            cmd.add_argument("--inputs", type=Path, default=DEFAULT_INPUTS)
        if name in ("sources", "regress", "build"):
            cmd.add_argument("--jobs", type=int, default=min(5, os.cpu_count() or 1))
        if name in ("build", "verify", "compare", "catalog"):
            cmd.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
        if name in ("build", "verify"):
            cmd.add_argument("version", type=archive.valid_version)
        if name == "verify":
            cmd.add_argument(
                "--denylist",
                type=Path,
                default=os.environ.get("LOCAL_DENYLIST_FILE"),
                help="Also check verified release files against local text rules",
            )
        if name == "build":
            cmd.add_argument(
                "--compare", type=archive.valid_version, help="Use this local version for the report"
            )
            cmd.add_argument(
                "--expect-images", type=Path, help="Require exact reference files named by target ID"
            )
        if name == "inputs":
            cmd.add_argument(
                "--list",
                action="store_true",
                help="List required paths and hashes without reading images",
            )
        if name == "compare":
            cmd.add_argument("before", type=archive.valid_version)
            cmd.add_argument("after", type=archive.valid_version)
    args = parser.parse_args()
    if getattr(args, "jobs", 1) < 1:
        parser.error("--jobs must be positive")
    for name in ("output", "inputs", "expect_images"):
        value = getattr(args, name, None)
        if value is not None:
            setattr(args, name, value.expanduser().resolve())
    if args.command == "inputs":
        sys.path.insert(0, str(ROOT / "keypatch"))
        required = build.expected()
        if args.list:
            print(archive.checksums(required).decode(), end="")
        else:
            build.check_inputs(args.inputs, required)
            print(f"Verified {len(required)} files for {len(build.registry())} targets")
    elif args.command in ("sources", "regress"):
        with snapshot() as (root, _, _):
            prepare(args.inputs, root)
            if args.command == "sources":
                rebuild.rebuild(root, root, args.jobs)
            else:
                regression.run(root, root, args.jobs)
    elif args.command == "build":
        release(args)
    elif args.command == "verify":
        folder = args.output / args.version
        manifest = archive.verify(folder, args.version)
        if args.denylist:
            from check_compliance import rules

            audit_release(folder, manifest, rules(args.denylist))
        print(f"Verified {manifest['count']} targets, archive and checksums for {args.version}")
    elif args.command == "compare":
        print(
            json.dumps(
                archive.compare(
                    archive.verify(args.output / args.before, args.before),
                    archive.verify(args.output / args.after, args.after),
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
    elif args.command == "catalog":
        with catalog_lock(args.output):
            versions = archive.history(args.output)
            update_page(args.output, render_catalog(versions, args.output))
        print("Generated index.html")


def audit_release(folder: Path, manifest: dict, terms: tuple[str, ...]):
    """The ZIP entries are already verified byte-for-byte against these files."""
    from check_compliance import check_bytes, check_text

    bundle = archive.bundle_name(manifest["version"])
    check_text(bundle, terms)
    files = [*archive.payloads(manifest), "SHA256SUMS", bundle + ".sha256"]
    for name in files:
        check_text(name, terms)
        data = (folder / name).read_bytes()
        try:
            check_bytes(data, terms)
            if not name.startswith("firmware/"):
                check_text(data.decode(), terms)
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
    print(f"Checked {len(files)} local files against {len(terms)} text rules")


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        RuntimeError,
        OSError,
        subprocess.CalledProcessError,
        zipfile.BadZipFile,
    ) as exc:
        sys.exit(f"Operation failed ({type(exc).__name__})")
