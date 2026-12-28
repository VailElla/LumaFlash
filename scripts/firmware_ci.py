#!/usr/bin/env python3
"""Verify build records and plan a version PR from the published firmware manifest."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess

from firmware import archive
from firmware.versions import bump, source_day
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


def affected(previous, current):
    a, b = previous["targets"], current["targets"]
    # Metadata stays covered by the exact local rebuild check. Version bumps and
    # catalog-only edits must not recursively propose more firmware releases.
    return {k: b.get(k) or a[k] for k in sorted(a.keys() | b.keys())
            if k not in a or k not in b or a[k]["sha256"] != b[k]["sha256"]
            or a[k].get("linked") != b[k].get("linked")}


def proposal(previous, current, commit, directory, day):
    changed = affected(previous, current)
    version = bump(previous["version"], day)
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


def decide(previous, current, *, source_date=None):
    if previous["pairing"] != current["pairing"]:
        raise ValueError("Published pairing profile differs")
    changes = affected(previous, current)
    if current["version"] == previous["version"]:
        return "propose" if changes else "unchanged"
    # One name-only migration. Even a change to an input hash or pairing plan
    # must go through the regular source PR and image comparison.
    if previous["version"] == "2026.12.28.1" and current["version"] == "26.12.28":
        if current != dict(previous, version="26.12.28"):
            raise ValueError("Calendar migration must preserve the entire firmware record")
        return "publish"
    if changes and current["version"] == bump(previous["version"], source_date):
        return "publish"
    raise ValueError(f"Expected unchanged version or a single release increment with new images. Run {FIX}")


def check_record(previous, current, saved, *, version_pr=False, changed_files=None, source_date=None):
    action = decide(previous, current, source_date=source_date)
    if version_pr and action != "publish":
        raise ValueError("Version PR must contain exactly the next version and changed images")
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
    # A record PR may be reviewed or merged after midnight. Use the
    # source commit on main, not the later synthetic merge timestamp.
    if changed_files == {str(RECORD)}:
        day = source_day(int(subprocess.check_output(
            ["git", "show", "-s", "--format=%ct", args.base], text=True)))
    action = check_record(previous, current, RECORD.read_bytes(), source_date=day,
                          version_pr=args.version_pr, changed_files=changed_files)
    # An atomic branch/tag push may have completed before the release upload failed.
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
