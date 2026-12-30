#!/usr/bin/env python3
"""Verify a snapshot against its reviewed base record and plan the next calendar version."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
import json
from pathlib import Path
import re
import subprocess

import firmware_release as release
from firmware import archive, build
from firmware.versions import bump, source_day
from publish_firmware import REPO, affected, record, validate_increment, validate_pairing, verify

RECORD = Path("scripts/firmware/release.json")
FIX = "python scripts/firmware_ci.py .artifacts/snapshot/full --record"


def _candidate_target(job):
    # Always run in a fresh interpreter. The caller already imported the
    # current catalog while verifying the snapshot.
    import common
    import devices
    import display_version
    from firmware.pairing_plan import build_image
    from flasher.firmware_probe import inspect_firmware

    root, version, offset, row = job
    name = row["id"]
    if (display_version.RELEASE != version or display_version.SEGMENT_OFFSET != offset
            or "linked" in row):
        raise ValueError(f"{name}: unexpected release source or edition")
    mod = devices.load(name)
    raw = common.checked_source(mod.DEVICE, (root / mod.DEVICE["image"]).read_bytes())
    options = common.normalize_options(mod.DEVICE, {})
    image, _ = mod.apply(raw, build.PUBLIC_KEY, options=options)
    build.display_check.verify(name, mod, build.call_sites.payload(mod, image))
    reference = inspect_firmware(image, filename=row["filename"])
    fw, plan = build_image(reference, name, root)
    if not fw.valid or fw.format_id != row["format"] or not fw.flash_segments(row["generation"]):
        raise ValueError(f"{name}: invalid candidate image")
    if name == "v100o":
        # The shared edition is encoded against the newly built O image.
        (root / "firmware").mkdir(exist_ok=True)
        (root / "firmware" / Path(row["filename"]).name).write_bytes(image)
    return dict(row, sha256=fw.sha256, size=len(image), pairing_plan=plan)


def _candidate_single(root, candidate):
    from firmware import v100_single
    v100_single.build(candidate, root, root)
    return candidate["v100_single"]


def candidate_record(doc, version, inputs, jobs):
    """Recompute image and pairing digests with the next record in an isolated checkout."""
    inputs = inputs.resolve()
    with release.snapshot() as (root, commit, _):
        if commit != doc["commit"]:
            raise ValueError("Source changed during proposal")
        import display_version
        saved = record(doc)
        next_doc = dict(doc, version=version)
        next_doc.pop("segment_offset", None)
        offset = display_version.next_offset(saved, version)
        if offset:
            next_doc["segment_offset"] = offset
        (root / RECORD).write_bytes(archive.json_bytes(record(next_doc)))
        build.check_inputs(inputs, build.expected(), root)
        with ProcessPoolExecutor(max_workers=jobs, mp_context=multiprocessing.get_context("spawn"),
                                 initializer=build.configure, initargs=(root,)) as workers:
            targets = list(workers.map(_candidate_target, ((root, version, offset, row) for row in doc["targets"])))
            next_doc["targets"] = targets
            if "v100_single" in next_doc:
                next_doc["v100_single"] = workers.submit(_candidate_single, root, next_doc).result()
        candidate = record(next_doc)
        unchanged = saved["targets"].keys() - affected(saved, candidate).keys()
        if unchanged:
            raise ValueError(f"Release does not change the display for {sorted(unchanged)}")
        return candidate


def proposal(previous, current, commit, directory, day, *, candidate):
    changed = affected(previous, current)
    version = bump(previous["version"], day)
    if candidate["version"] != version or candidate["targets"].keys() != current["targets"].keys():
        raise ValueError("Unexpected firmware candidate")
    if not changed:
        raise ValueError("No firmware changes")
    labels = sorted({r["category"] + " / " + r["family"] for r in changed.values()})
    title = f"LumaFlash {version} · " + "、".join(labels[:3])
    if len(labels) > 3:
        title += f" 等 {len(labels)} 个型号"
    lines = [f"[Source commit](https://github.com/{REPO}/commit/{commit})", "",
             f"Verified {len(changed)} changed firmware targets for {version}.", "",
             *[f"- {row['directory']} ({key})" for key, row in changed.items()], "",
             "Review independently. Merging does not publish. Assemble and verify all platforms before release."]
    directory.mkdir()
    (directory / "title").write_text(title)
    (directory / "body").write_text("\n".join(lines) + "\n")
    (directory / "release.json").write_bytes(archive.json_bytes(candidate))
    print(title)
    print("\n".join(lines))


def decide(previous, current, *, source_date=None):
    validate_pairing(previous, current)
    changes = affected(previous, current)
    if current["version"] == previous["version"]:
        return "propose" if changes else "unchanged"
    validate_increment(previous, current, source_date)
    return "publish"


def check_record(previous, current, saved, *, version_pr=False, changed_files=None, source_date=None):
    action = decide(previous, current, source_date=source_date)
    if version_pr and action != "publish":
        raise ValueError("Version PR must contain exactly the next calendar version")
    # Carry only the collision correction explicitly computed from the
    # preceding release, regardless of the historical year width.
    if all(re.match(r"^(?:20)?[0-9]{2}\.", d["version"]) for d in (previous, current)):
        import display_version
        expected = (display_version.next_offset(previous, current["version"])
                    if action == "publish" else previous.get("segment_offset", 0))
        if current.get("segment_offset", 0) != expected:
            raise ValueError("Unexpected segment mapping for release")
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
    parser.add_argument("--inputs", type=Path, default=release.DEFAULT_INPUTS)
    parser.add_argument("--jobs", type=int, default=4)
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
        candidate = candidate_record(doc, bump(previous["version"], day), args.inputs, args.jobs)
        proposal(previous, current, doc["commit"], args.full.parent / "proposal", day, candidate=candidate)
    print(f"Firmware action: {action}")
    if args.output:
        with args.output.open("a") as out:
            print("action=" + action, file=out)


if __name__ == "__main__":
    main()
