#!/usr/bin/env python3
"""Verify a snapshot against its reviewed base record and plan the next calendar version."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess

from firmware import archive
from firmware.versions import bump, source_day
from publish_firmware import REPO, affected, record, validate_increment, verify

RECORD = Path("scripts/firmware/release.json")
FIX = "python scripts/firmware_ci.py .artifacts/snapshot/full --record"


def proposal(previous, current, commit, directory, day):
    changed = affected(previous, current)
    version = bump(previous["version"], day)
    if not changed:
        raise ValueError("No firmware changes")
    labels = sorted({r["category"] + " / " + r["family"] for r in changed.values()})
    title = f"LumaFlash 20{version} · " + "、".join(labels[:3])
    if len(labels) > 3:
        title += f" 等 {len(labels)} 个型号"
    lines = [f"[Source commit](https://github.com/{REPO}/commit/{commit})", "",
             f"Verified {len(changed)} changed firmware targets for {version}.", "",
             *[f"- {row['directory']} ({key})" for key, row in changed.items()], "",
             "Review independently. Merging does not publish. Assemble and verify all platforms before release."]
    directory.mkdir()
    (directory / "title").write_text(title)
    (directory / "body").write_text("\n".join(lines) + "\n")
    (directory / "release.json").write_bytes(archive.json_bytes(dict(current, version=version)))
    print(title)
    print("\n".join(lines))


def decide(previous, current, *, source_date=None):
    if previous["pairing"] != current["pairing"]:
        raise ValueError("Published pairing profile differs")
    changes = affected(previous, current)
    if current["version"] == previous["version"]:
        return "propose" if changes else "unchanged"
    validate_increment(previous, current, source_date)
    return "publish"


def check_record(previous, current, saved, *, version_pr=False, changed_files=None, source_date=None):
    action = decide(previous, current, source_date=source_date)
    if version_pr and action != "publish":
        raise ValueError("Version PR must contain exactly the next calendar version")
    # Both the source PR and the subsequent version-only PR must match their rebuild.
    if saved != archive.json_bytes(current):
        raise ValueError(f"Outdated firmware record. Rebuild the snapshot, then run {FIX}")
    if action == "publish" and changed_files is not None and changed_files != {str(RECORD)}:
        raise ValueError("A firmware version increment must change only the release record")
    if action == "propose" and changed_files == {str(RECORD)}:
        raise ValueError("A record-only change cannot propose another version PR")
    return action


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("full", type=Path)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--base-record", type=Path)
    parser.add_argument("--base", help="PR base or previous main commit")
    parser.add_argument("--version-pr", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    doc = verify(args.full)
    current = record(doc)
    if args.record:
        RECORD.write_bytes(archive.json_bytes(current))
        return
    if doc["commit"] != subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip():
        raise ValueError("Snapshot does not belong to this checkout")
    published = None
    if args.simulate:
        previous = record(doc)
        previous["targets"]["ad100"]["sha256"] = "0" * 64
    elif args.base_record:
        previous = json.loads(args.base_record.read_bytes())
    elif args.previous:
        published = json.loads(args.previous.read_bytes())
        previous = record(published)
    else:
        raise ValueError("Expected a published manifest or --simulate")
    changed_files = None
    if args.base:
        if not re.fullmatch("[a-f0-9]{40}", args.base):
            raise ValueError("Invalid base revision")
        changed_files = set(subprocess.check_output(
            ["git", "diff", "--name-only", "-z", args.base, "HEAD"], text=True).split("\0")) - {""}
    day = source_day(doc["source_date"])
    action = check_record(previous, current, RECORD.read_bytes(), source_date=day,
                          version_pr=args.version_pr, changed_files=changed_files)
    # Identify an identical prior snapshot without performing any remote operation.
    if action == "unchanged" and published == doc:
        action = "resume"
    if action == "propose":
        proposal(previous, current, doc["commit"], args.full.parent / "proposal", day)
    print(f"Firmware action: {action}")
    if args.output:
        with args.output.open("a") as out:
            print("action=" + action, file=out)


if __name__ == "__main__":
    main()
