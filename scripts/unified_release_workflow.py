#!/usr/bin/env python3
"""Collect and verify one release. Only publish --execute can write a GitHub Release."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from flasher import app_release
from flasher import release_contract as contract
from scripts import preview_unified_release as preview
from scripts import stage_unified_release as staging

SCHEMA = "lumaflash-release-rehearsal-2"
BRIDGE_SCHEMA = "lumaflash-bridge-replay-2"
PLATFORMS = ("Android", "Windows-x64", "macOS-arm64")
APP_LANES = {"android", "app-feed", "macos", "windows"}
CHANNEL = {**dict.fromkeys(APP_LANES, "app"), "full": "full", "patch": "patch", "library": "library"}


def document(path, limit=256 * 1024):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError(f"Missing or invalid local evidence: {path.name}")
    return json.loads(path.read_bytes(), object_pairs_hook=contract.pairs)


def regular_directory(path):
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f"Expected package directory: {path.name}")
    return path


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode() + b"\n"


def lanes(include_library):
    return sorted(CHANNEL if include_library else CHANNEL.keys() - {"library"})


def scope(version, source, latest, run, provenance, include_library):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", run):
        raise ValueError("Invalid same-run ID")
    return {"version": version, "source": source, "latest": latest, "run": run,
            "provenance": provenance, "library": include_library}


def candidate_plan(scope, bridge=None):
    # Optional migration evidence is for historical replays only.
    version, source, latest = (scope[name] for name in ("version", "source", "latest"))
    if not all(isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{40}", sha) for sha in (source, latest)):
        raise ValueError("Invalid source revision")
    if source != latest:
        raise ValueError("Main advanced; stage the exact new source")
    if version != contract.normalized(version):
        raise ValueError("Expected one canonical version")
    if scope["provenance"] == "archive":
        if bridge is not None:
            raise ValueError("Historical artifacts cannot prove a published bridge")
    elif scope["provenance"] != "same-run":
        raise ValueError("Unknown release provenance")
    elif bridge is not None and (not isinstance(bridge, str) or not bridge.startswith("apps-")
          or bridge[5:] != contract.published_version(bridge[5:])
          or contract.version_key(bridge[5:]) >= contract.version_key(version)):
        raise ValueError("Invalid historical migration tag")
    return {"mode": "unified", "source": source, "tag": contract.PREFIX + version, "version": version}


def asset_owner(section, name, version):
    if section != "app":
        if section not in {"full", "patch", "library"}:
            raise ValueError("Unknown artifact section")
        return section
    root = "LumaFlash-" + version + "-"
    if name == root + "Windows-x64.exe":
        return "windows"
    if name in {root + suffix for suffix in ("macOS-arm64.dmg", "macOS-arm64.zip", "macOS-x86_64.zip")}:
        return "macos"
    if name == root + "Android.apk":
        return "android"
    if name in {"App-SHA256SUMS", "NOTICES.txt", contract.APP_MANIFEST,
                root + "Studio.zip", root + "Linux-x64", root + "Linux-arm64"}:
        return "app-feed"
    raise ValueError(f"Unknown application artifact: {name}")


def lane_files(scope, role, source):
    if role not in lanes(scope["library"]):
        raise ValueError(f"Unexpected package role: {role}")
    section = CHANNEL[role]
    version = scope["version"]
    entries = {}
    names = set()
    for item in source.iterdir():
        name = staging.RENAME[section].get(item.name, item.name)
        if (item.is_symlink() or not item.is_file() or item.stat().st_size <= 0
                or not contract.NAME.fullmatch(name) or name.casefold() in names):
            raise ValueError(f"Duplicate or invalid producer asset: {name}")
        names.add(name.casefold())
        if asset_owner(section, name, version) == role:
            entries[name] = item
    required = {name for name in contract.producer_files(version)[section]
                if asset_owner(section, name, version) == role}
    if not required.issubset(entries):
        raise ValueError(f"Missing {role} producer assets: {sorted(required - entries.keys())}")
    return entries


def metadata(entries):
    return {name: {"input": file.name, "size": file.stat().st_size, "sha256": staging.digest(file)}
            for name, file in sorted(entries.items())}


def full_tree_manifest(root):
    regular_directory(root)
    checks = {}
    for item in root.rglob("*"):
        if item.is_symlink() or not (item.is_dir() or item.is_file()):
            raise ValueError("Invalid private full-firmware verification tree")
        if item.is_file():
            rel = item.relative_to(root).as_posix()
            if rel.casefold() in checks:
                raise ValueError("Duplicate file in private verification tree")
            checks[rel.casefold()] = {"path": rel, "size": item.stat().st_size, "sha256": staging.digest(item)}
    if not {"manifest.json", "sha256sums"}.issubset(checks):
        raise ValueError("Missing full-firmware verification tree")
    return checks


def collect(scope, role, source, dest):
    candidate_plan(dict(scope, provenance="archive"), None)
    source = regular_directory(source)
    entries = lane_files(scope, role, source)
    if not entries:
        raise ValueError(f"Missing package role: {role}")
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"Artifact destination already exists: {dest.name}")
    with tempfile.TemporaryDirectory(prefix=".package-lane-", dir=dest.parent) as directory:
        batch = Path(directory) / "result"
        payloads = batch / "assets"
        payloads.mkdir(parents=True)
        for name, item in entries.items():
            if item.is_symlink():
                raise ValueError(f"Unexpected package link: {name}")
            shutil.copyfile(item, payloads / item.name)
        snapshot = {name: payloads / item.name for name, item in entries.items()}
        original_tree = source.parent / "tree"
        tree = None
        if role == "full":
            tree = full_tree_manifest(original_tree)
            shutil.copytree(original_tree, batch / "tree")
            if tree != full_tree_manifest(batch / "tree"):
                raise ValueError("Private full-firmware verification tree changed")
        (batch / "receipt.json").write_bytes(encode({"schema": SCHEMA, "role": role,
                                                  "scope": scope, "assets": metadata(snapshot), "tree": tree}))
        batch.rename(dest)


def restore(scope, inputs, into):
    regular_directory(inputs)
    expected_roles = set(lanes(scope["library"]))
    found = {entry.name for entry in inputs.iterdir()}
    if expected_roles != found:
        raise ValueError(f"Missing or unexpected package roles: {sorted(expected_roles ^ found)}")
    folders = {"app": into / "app", "full": into / "full" / "assets",
               "patch": into / "patch" / contract.firmware_version(scope["version"])}
    if scope["library"]:
        folders["library"] = into / "library"
    for folder in folders.values():
        folder.mkdir(parents=True)
    globally_seen = set()
    for role in sorted(expected_roles):
        lane = regular_directory(inputs / role)
        expected_lane = {"receipt.json", "assets"} | ({"tree"} if role == "full" else set())
        if set(p.name for p in lane.iterdir()) != expected_lane:
            raise ValueError(f"Unexpected package lane contents: {role}")
        body = document(lane / "receipt.json", 1024 * 1024)
        if (not isinstance(body, dict) or body.keys() != {"schema", "role", "scope", "assets", "tree"}
                or body["schema"] != SCHEMA or body["role"] != role or body["scope"] != scope
                or not isinstance(body["assets"], dict) or not body["assets"]):
            raise ValueError(f"Unmatched source, version or CI run: {role}")
        if role == "full":
            tree = lane / "tree"
            if full_tree_manifest(tree) != body["tree"]:
                raise ValueError("Private full-firmware tree differs from receipt")
            restored_tree = folders["full"].parent / "tree"
            shutil.copytree(tree, restored_tree)
            if full_tree_manifest(restored_tree) != body["tree"]:
                raise ValueError("Private full-firmware tree changed during staging")
        elif body["tree"] is not None:
            raise ValueError(f"Unexpected verification tree: {role}")
        payloads = regular_directory(lane / "assets")
        local = {}
        for item in payloads.iterdir():
            section = CHANNEL[role]
            name = staging.RENAME[section].get(item.name, item.name)
            if (item.is_symlink() or not item.is_file() or not contract.NAME.fullmatch(item.name)
                    or name.casefold() in globally_seen or asset_owner(section, name, scope["version"]) != role):
                raise ValueError(f"Invalid, misplaced or duplicate package asset: {name}")
            globally_seen.add(name.casefold())
            local[name] = item
        if metadata(local) != body["assets"]:
            raise ValueError(f"Package bytes do not match the producer receipt: {role}")
        received = {}
        for name, item in local.items():
            destination = folders[CHANNEL[role]] / item.name
            if destination.exists():
                raise ValueError(f"Conflicting package input: {item.name}")
            shutil.copyfile(item, destination)
            received[name] = destination
        if metadata(received) != body["assets"]:
            raise ValueError(f"Package changed during staging: {role}")
    return folders


def bridge_replay(tag, plan, evidence):
    """Check captured first-party listing and exact app replay evidence, not an assertion of a tag."""
    if plan["mode"] != "unified" or not tag.startswith("apps-"):
        raise ValueError("Invalid bridge tag")
    version = tag.removeprefix("apps-")
    if version != contract.published_version(version):
        raise ValueError("Expected a canonical legacy app tag")
    regular_directory(evidence)
    listing = evidence / "first-page.json"
    index = document(listing, 2 * 1024 * 1024)
    if not isinstance(index, list) or len(index) > 30:
        raise ValueError("Expected the actual first page used by legacy clients")
    proof = document(evidence / "replay.json")
    if (not isinstance(proof, dict) or proof.keys() != {"schema", "tag", "origin", "index_sha256", "manifest_sha256",
            "stable_revision", "targets"} or proof["schema"] != BRIDGE_SCHEMA or proof["tag"] != tag
            or proof["origin"] != contract.INDEX or proof["index_sha256"] != staging.digest(listing)
            or not isinstance(proof["stable_revision"], str) or not re.fullmatch(r"[a-f0-9]{40}", proof["stable_revision"])
            or not isinstance(proof["targets"], dict) or proof["targets"].keys() != set(PLATFORMS)):
        raise ValueError("Incomplete archived-client replay or listing evidence")
    candidates = [row for row in index if isinstance(row, dict) and row.get("tag_name") == tag]
    if (len(candidates) != 1 or candidates[0].get("target_commitish") != proof["stable_revision"]
            or not isinstance(candidates[0].get("published_at"), str) or not candidates[0]["published_at"]):
        raise ValueError("Bridge is not a unique published app on the first page")
    release_row, = candidates
    names = contract._asset_names(release_row.get("assets"))
    folders = regular_directory(evidence / "app")
    envelope = folders / contract.APP_MANIFEST
    if envelope.is_symlink() or not envelope.is_file() or not 0 < envelope.stat().st_size <= app_release.MANIFEST_LIMIT:
        raise ValueError("No signed bridge app manifest")
    if proof["manifest_sha256"] != staging.digest(envelope) or contract.APP_MANIFEST not in names:
        raise ValueError("Bridge manifest does not match captured replay")
    signed = app_release.verify(envelope.read_bytes(), version)
    manual = {}
    for platform, row in sorted(proof["targets"].items()):
        if (not isinstance(row, dict) or row.keys() != {"from", "old_selected", "manual_url", "manual_sha256", "bridge_sha256", "sees_unified"}
                or row["old_selected"] != tag or row["sees_unified"] != plan["tag"]
                or contract.version_key(row["from"]) >= contract.version_key(version)):
            raise ValueError(f"Old-to-bridge-to-unified replay is missing for {platform}")
        asset = signed.get(platform)
        if asset is None or asset.name not in names:
            raise ValueError(f"Bridge lacks signed asset: {platform}")
        eligible = [release for release in contract.releases(listing.read_bytes(), row["from"], "apps-", accept_unified=False)
                    if contract.APP_MANIFEST in release.names and f"LumaFlash-{release.version}-{platform}{app_release.SUFFIXES[platform]}" in release.names]
        newest = next(iter(contract.sort_releases(eligible)), None)
        if newest is None or newest.tag != tag:
            raise ValueError(f"Bridge cannot be reached by old clients: {platform}")
        package = folders / asset.name
        if (package.is_symlink() or not package.is_file() or package.stat().st_size != asset.size
                or staging.digest(package) != asset.sha256 or row["bridge_sha256"] != asset.sha256):
            raise ValueError(f"Bridge bytes do not match signed release: {platform}")
        manual_name = (f"LumaFlash-{version}-macOS-arm64.dmg" if platform == "macOS-arm64" else asset.name)
        installer = staging.published_asset(release_row, manual_name, folders / manual_name)
        if row["manual_url"] != installer["url"] or row["manual_sha256"] != installer["sha256"]:
            raise ValueError(f"Manual installer replay does not match published asset: {platform}")
        manual[platform] = installer
    return {"tag": tag, "platforms": sorted(proof["targets"]), "manual_installers_verified": manual}


def verify_staged(path, plan):
    fixture = preview.Fixture(path)
    if any(fixture.document[k] != plan[k] for k in ("tag", "version", "source")):
        raise ValueError("Staged release disagrees with validated plan")
    actual = {}
    for name, row in fixture.document["assets"].items():
        asset = path / name
        checksum = staging.digest(asset)
        if asset.stat().st_size != row["size"] or checksum != row["sha256"]:
            raise ValueError(f"Invalid final staged asset: {name}")
        actual[name] = checksum
    actual[contract.DESCRIPTOR] = staging.digest(path / contract.DESCRIPTOR)
    if (path / "SHA256SUMS").read_bytes() != staging.sumfile(actual):
        raise ValueError("Final staged checksum inventory differs")
    return len(actual)


def assemble(scope, bridge, evidence, inputs, output):
    plan = candidate_plan(scope, bridge)
    decision = None
    if (bridge is None) != (evidence is None):
        raise ValueError("Provide both historical migration inputs or neither")
    if evidence is not None:
        decision = bridge_replay(bridge, plan, evidence)
    if output.exists() or output.is_symlink():
        raise ValueError("Staged release destination already exists")
    with tempfile.TemporaryDirectory(prefix=".release-workflow-", dir=output.parent) as directory:
        scratch = Path(directory)
        folders = restore(scope, inputs, scratch)
        inventory = staging.qualify(folders["app"], folders["full"].parent, folders["patch"],
                                    folders.get("library"), plan["version"], plan["source"])
        target = scratch / "staged"
        manifest = staging.stage(plan, inventory, target)
        checksum_count = verify_staged(target, plan)
        target.rename(output)
    return {"mode": "dry-run", "decision": "assembly-verified" if scope["provenance"] == "same-run" else "archive-only",
            "bridge": decision, "version": plan["version"], "source": plan["source"], "tag": plan["tag"],
            "run": scope["run"], "roles": lanes(scope["library"]), "staged_assets": len(manifest["assets"]),
            "verified_checksums": checksum_count, "published": False}


def publish(result, output, handoff=None, *, compat_apps=False):
    from scripts import publish_firmware as publisher
    from scripts.build_flasher_exe import DESKTOP_VERSION

    if (result["decision"] != "assembly-verified"
            or result["version"] != DESKTOP_VERSION
            or result["source"] != publisher.run("git", "rev-parse", "HEAD")
            or publisher.run("git", "status", "--porcelain")):
        raise ValueError("Only the clean, reviewed same-run version can publish")
    verify_staged(output, result)
    from scripts import release_handoff
    release_handoff.verify(handoff, result, output, remote=True)
    manifest = document(output / contract.FULL_MANIFEST, 1024 * 1024)
    if publisher.version_key(manifest["version"])[0] > publisher.source_day(manifest["source_date"]):
        raise ValueError("Future release date")
    if publisher.record(manifest) != document(ROOT / "scripts/firmware/release.json"):
        raise ValueError("Firmware differs from the reviewed record")
    publisher.release(result["tag"], output, commit=result["source"], compat_apps=compat_apps)


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    common = argparse.ArgumentParser(add_help=False)
    for name in ("version", "source", "latest", "run"):
        common.add_argument("--" + name, required=True)
    common.add_argument("--provenance", choices=("archive", "same-run"), required=True)
    common.add_argument("--include-library", action="store_true")
    action = cli.add_subparsers(dest="command", required=True)
    produce = action.add_parser("collect", parents=[common])
    produce.add_argument("--role", choices=sorted(CHANNEL), required=True)
    produce.add_argument("--input", type=Path, required=True)
    produce.add_argument("--output", type=Path, required=True)
    for name in ("assemble", "run", "publish"):
        consumer = action.add_parser(name, parents=[common])
        consumer.add_argument("--input", type=Path, required=True)
        consumer.add_argument("--output", type=Path, required=True)
        if name == "publish":
            consumer.add_argument("--execute", action="store_true")
            consumer.add_argument("--compat-apps", action="store_true",
                                  help="Mirror the same signed feed for clients predating short release tags")
            consumer.add_argument("--handoff", type=Path, required=True)
        consumer.add_argument("--bridge")
        consumer.add_argument("--bridge-evidence", type=Path)
    return cli


def main():
    args = parser().parse_args()
    plan_scope = scope(args.version, args.source, args.latest, args.run, args.provenance, args.include_library)
    if args.command == "collect":
        collect(plan_scope, args.role, args.input, args.output)
    elif args.command in {"assemble", "publish"}:
        if args.command == "publish" and args.provenance != "same-run":
            raise ValueError("Publication requires same-run receipts")
        result = assemble(plan_scope, args.bridge, args.bridge_evidence, args.input, args.output)
        if args.command == "publish" and args.compat_apps:
            from scripts import publish_firmware as publisher
            result["compatibility"] = {"tag": "apps-" + args.version,
                                       "assets": publisher.compatibility_files(args.output, args.version)}
        if args.command == "publish" and not args.execute:
            from scripts import release_handoff
            release_handoff.verify(args.handoff, result, args.output)
        if args.command == "publish" and args.execute:
            publish(result, args.output, args.handoff, compat_apps=args.compat_apps)
            result.update(mode="unified", published=True)
        print(encode(result).decode(), end="")
    else:
        pending = lanes(args.include_library)
        mapping = {"app": "app", "full": "full/assets", "patch": "patch", "library": "library"}
        with tempfile.TemporaryDirectory(prefix=".release-workers-", dir=args.output.parent) as temporary:
            receipts = Path(temporary)
            with ThreadPoolExecutor(max_workers=len(pending)) as workers:
                tasks = [workers.submit(collect, plan_scope, role, args.input / mapping[CHANNEL[role]], receipts / role)
                         for role in pending]
                for task in tasks:
                    task.result()
            print(encode(assemble(plan_scope, args.bridge, args.bridge_evidence, receipts, args.output)).decode(), end="")


if __name__ == "__main__":
    main()
