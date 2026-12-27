#!/usr/bin/env python3
"""Verify build records and plan a version PR from the published firmware manifest."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess

from firmware import archive
from publish_firmware import REPO, verify

RECORD = Path("scripts/firmware/release.json")
FIX = "python scripts/firmware_ci.py .artifacts/snapshot/full --record"


def record(doc):
    rows = {}
    for row in doc["targets"]:
        fields = ("category", "family", "directory", "input_sha256", "sha256", "size", "format")
        data = {k: row[k] for k in fields}
        data["plan"] = archive.sha(archive.json_bytes(row["pairing_plan"]))
        if "linked" in row:
            data["linked"] = row["linked"]["sha256"]
            data["linked_plan"] = archive.sha(archive.json_bytes(row["linked"]["pairing_plan"]))
        rows[row["id"]] = data
    return {"version": doc["version"], "pairing": doc["pairing"], "targets": rows}


def bump(version):
    if not re.fullmatch(r"\d{4}\.\d\d\.\d\d\.\d+", version):
        raise ValueError("Invalid firmware version")
    prefix, counter = version.rsplit(".", 1)
    return prefix + "." + str(int(counter) + 1)


def affected(previous, current):
    a, b = previous["targets"], current["targets"]
    return {k: b.get(k) or a[k] for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)}


def proposal(previous, current, commit, directory):
    changed = affected(previous, current)
    version = bump(previous["version"])
    if not changed:
        raise ValueError("No firmware changes")
    labels = sorted({r["category"] + " / " + r["family"] for r in changed.values()})
    title = f"Firmware {version} · " + "、".join(labels[:3])
    if len(labels) > 3:
        title += f" 等 {len(labels)} 个型号"
    lines = [f"[Source commit](https://github.com/{REPO}/commit/{commit})", "",
             f"Verified {len(changed)} changed firmware targets for {version}.", "",
             *[f"- {row['directory']} ({key})" for key, row in changed.items()], "",
             "Review independently and merge after CI. The merge publishes the verified snapshot."]
    directory.mkdir()
    (directory / "title").write_text(title)
    (directory / "body").write_text("\n".join(lines) + "\n")
    (directory / "release.json").write_bytes(archive.json_bytes(dict(current, version=version)))
    print(title)
    print("\n".join(lines))


def decide(previous, current):
    changes = affected(previous, current)
    if current["version"] == previous["version"]:
        return "propose" if changes else "unchanged"
    if current["version"] == bump(previous["version"]) and changes:
        return "publish"
    raise ValueError(f"Expected unchanged version or a single release increment with new images. Run {FIX}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("full", type=Path)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    doc = verify(args.full)
    current = record(doc)
    if args.record:
        RECORD.write_bytes(archive.json_bytes(current))
        return
    if RECORD.read_bytes() != archive.json_bytes(current):
        raise ValueError(f"Outdated firmware record. Rebuild the snapshot, then run {FIX}")
    if doc["commit"] != subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip():
        raise ValueError("Snapshot does not belong to this checkout")
    if args.simulate:
        previous = record(doc)
        previous["targets"]["ad100"]["sha256"] = "0" * 64
    elif args.previous:
        previous = record(json.loads(args.previous.read_bytes()))
    else:
        raise ValueError("Expected a published manifest or --simulate")
    action = decide(previous, current)
    if action == "propose":
        proposal(previous, current, doc["commit"], args.full.parent / "proposal")
    print(f"Firmware action: {action}")
    if args.output:
        with args.output.open("a") as out:
            print("action=" + action, file=out)


if __name__ == "__main__":
    main()
