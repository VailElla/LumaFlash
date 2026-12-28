#!/usr/bin/env python3
"""Publish one parentless firmware snapshot, preserving all prior release tags and source history."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import quote
import zipfile

from firmware import archive, build
from firmware.versions import bump, source_day, version_key
import full_release as full
from flasher import pairing

REPO = "VailElla/LumaFlash"
REMOTE = "https://github.com/" + REPO + ".git"
BRANCH = "refs/heads/firmware"


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def refs():
    return {line.split()[1]: line.split()[0] for line in run(
        "git", "ls-remote", "--refs", REMOTE, BRANCH, "refs/tags/fw-*").splitlines()}


def hashes(root):
    return {p.relative_to(root).as_posix(): archive.file_sha(p) for p in root.rglob("*") if p.is_file()}


def verify_bundle(path, tree, files):
    """Each ZIP must contain just its part of the verified tree, with its own checksum list."""
    sums = archive.checksums(files)
    with zipfile.ZipFile(path) as z:
        if sorted(z.namelist()) != sorted([*files, "SHA256SUMS"]):
            raise ValueError(f"Unexpected archive members in {path.name}")
        for entry in z.infolist():
            name = entry.filename
            expected = sums if name == "SHA256SUMS" else (tree / name).read_bytes()
            if (not stat.S_ISREG(entry.external_attr >> 16) or entry.file_size != len(expected)
                    or z.read(entry) != expected):
                raise ValueError(f"Archive differs from tree: {name}")


def verify_catalog(doc, tree, files, *, published=None):
    build.configure(full.ROOT)
    sys.path.insert(0, str(full.ROOT / "studio"))
    import guide

    models, devices = guide.models(), build.registry()
    paths = full.menu_paths(models)
    targets = archive.table(doc)
    forbidden = set(build.expected().values())
    # Publication always needs the whole registry. For an already published
    # library, its source record pins the board set and its tag pins the README.
    required, readme = (devices.keys(), None) if published is None else published
    if (targets.keys() != required or not required <= devices.keys() or models.keys() != devices.keys()
            or {k for k, r in targets.items() if "linked" in r} != set(full.compat.patch.PANEL_MOUNTS)
            or forbidden.intersection(files.values())):
        raise ValueError("Unexpected device set, linked edition or original input")
    expected = {"manifest.json", "README.md", "SHA256SUMS"}
    seen = set()
    for key, row in targets.items():
        device, model = devices[key], models[key]
        src = Path(device["image"])
        if (row["input_sha256"] != device["sha256"] or row["source"] != src.name
                or row["input_version"] != model["version"] or not row["catalog_matched"]
                or row["model"] != device["model"] or row["kind"] != device["kind"]
                or row["directory"] != paths[key]
                or any(row[k] != model[k] for k in (*full.MENU, "generation"))):
            raise ValueError(f"Target differs from Studio: {key}")
        stem = f"{src.stem.replace(' ', '_')}_LumaFlash_{key}_{doc['version']}"
        for linked, image in ((False, row), (True, row.get("linked"))):
            if image is None:
                continue
            directory = paths[key] + ("/LumaSync联动" if linked else "")
            filename = stem + ("_LumaSync" if linked else "") + src.suffix.lower()
            name = directory + "/" + filename
            url = f"https://raw.githubusercontent.com/{REPO}/fw-{doc['version']}/{quote(name)}"
            digest = image["sha256"]
            if (image["path"] != name or image["filename"] != filename or image["url"] != url
                    or files.get(name) != digest or digest in seen):
                raise ValueError(f"Unexpected image, URL or hash for {key}")
            seen.add(digest)
            data = (tree / name).read_bytes()
            fw = full.compat.inspect_firmware(data, filename=filename)
            plan = image["pairing_plan"]
            if (len(data) != image["size"] or not fw.valid or fw.from_zip
                    or fw.protocol != row["generation"] or fw.format_id != image["format"]
                    or fw.g3_is_v2_container != model["container"] or not fw.flash_segments(fw.protocol)
                    or (fw.protocol == "G3" and not fw.arm_vector_ok) or plan["source"] != digest
                    or pairing.rewrite(fw, plan, pairing.PROBE).sha256 != plan["test_sha256"]):
                raise ValueError(f"Invalid D798 image or pairing record for {key}")
            info = {k: row[k] for k in ("id", *full.MENU, "generation", "input_sha256")}
            info.update({k: image[k] for k in ("filename", "size", "sha256", "path", "format", "url")},
                        release=doc["version"], commit=doc["commit"], pairing=doc["pairing"],
                        edition="LumaSync 联动试用版" if linked else "普通版")
            metadata = directory + "/info.json"
            if (tree / metadata).read_bytes() != archive.json_bytes(info):
                raise ValueError(f"Incorrect metadata for {key}")
            expected.update((name, metadata))
    if published is None:
        readme = full.readme(doc)
    if (len(seen) != len(required) + len(full.compat.patch.PANEL_MOUNTS)
            or files.keys() != expected or (tree / "README.md").read_bytes() != readme):
        raise ValueError("Unexpected publication tree")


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


def validate_increment(previous, current, as_of):
    # Compare full build records on the one name-only migration. This must
    # guard direct publication just as strictly as the workflow planner.
    day, _, _ = version_key(current["version"])
    if as_of is not None and day > as_of:
        raise ValueError("Future firmware date")
    if previous["version"] == "2026.12.28.1" and current["version"] == "26.12.28":
        if current != dict(previous, version="26.12.28"):
            raise ValueError("Calendar migration must preserve the entire firmware record")
        return
    if (previous["pairing"] != current["pairing"] or not affected(previous, current)
            or current["version"] != bump(previous["version"], day)):
        raise ValueError("Expected a single release increment with changed images")


def verify(folder):
    tree, assets = folder / "tree", folder / "assets"
    if folder.is_symlink() or any(p.is_symlink() or not (p.is_dir() or p.is_file()) for p in folder.rglob("*")):
        raise ValueError("Only regular files and directories may be published")
    manifest = (tree / "manifest.json").read_bytes()
    doc = full.online._parse(manifest)
    version = doc["version"]
    version_key(version)
    if (doc["pairing"] != "D798"
            or doc["profile"] != "author-default" or not re.fullmatch("[a-f0-9]{40}", doc["commit"])
            or len(manifest) > full.online.MIB or (assets / "manifest.json").read_bytes() != manifest):
        raise ValueError("Unexpected firmware version or profile")
    files = hashes(tree)
    verify_catalog(doc, tree, files)
    files.pop("SHA256SUMS")
    if (tree / "SHA256SUMS").read_bytes() != archive.checksums(files):
        raise ValueError("Tree checksum mismatch")
    prefix = f"LumaFlash-Firmware-{version}"
    names = {prefix + ".zip"}
    verify_bundle(assets / (prefix + ".zip"), tree, files)
    for category, (slug, _) in full.CATEGORIES.items():
        name = f"{prefix}-{slug}.zip"
        names.add(name)
        verify_bundle(assets / name, tree, {p: h for p, h in files.items() if p.startswith(category + "/")})
    sums = hashes(assets)
    sums.pop("SHA256SUMS")
    if sums.keys() != names | {"manifest.json"} or (assets / "SHA256SUMS").read_bytes() != archive.checksums(sums):
        raise ValueError("Unexpected release assets")
    return doc


def verify_legacy(folder, doc):
    full.compat.verify(folder, None)
    old = json.loads((folder / "manifest.json").read_bytes())
    rows = archive.table(old)
    if (old["commit"] != doc["commit"] or old["version"] != doc["version"]
            or old["pairing"] != "6B21" or old["profile"] != "shared-default"
            or rows.keys() != archive.table(doc).keys()):
        raise ValueError("Compatibility bundle does not belong to this snapshot")
    for row in doc["targets"]:
        compat = rows[row["id"]]
        if (any(compat[k] != row[k] for k in ("filename", "input_sha256", "generation", "board", "mount"))
                or ("lumasync" in compat) != ("linked" in row)):
            raise ValueError(f"Wrong compatibility target: {row['id']}")


def latest():
    return run("gh", "release", "view", "-R", REPO, "--json", "tagName", "--jq", ".tagName")


def check_legacy_tag(version, source):
    tag = "refs/tags/v" + version
    rows = run("git", "ls-remote", REMOTE, tag, tag + "^{}")
    remote = {line.split()[1]: line.split()[0] for line in rows.splitlines()}
    if remote and remote.get(tag + "^{}", remote.get(tag)) != source:
        raise ValueError("Compatibility tag belongs to another commit")


def release(tag, folder, notes, *, commit=None):
    # Only fill missing assets of an interrupted draft. Never clobber existing assets.
    command = ["gh", "release"]
    data = json.loads(run(*command, "list", "-R", REPO, "--limit", "1000", "--json", "tagName,isDraft"))
    existing = next((r for r in data if r["tagName"] == tag), None)
    if not existing:
        target = ["--target", commit] if commit else ["--verify-tag"]
        run(*command, "create", tag, "-R", REPO, "--draft", *target, "--title", "LumaFlash " + tag,
            "--notes", notes, *sorted(folder.iterdir()))
    elif existing["isDraft"]:
        draft = json.loads(run(*command, "view", tag, "-R", REPO, "--json", "assets,targetCommitish"))
        if commit and draft["targetCommitish"] != commit:
            raise ValueError(f"Different draft source for {tag}")
        present = {item["name"] for item in draft["assets"]}
        wanted = hashes(folder)
        if not present <= wanted.keys():
            raise ValueError(f"Unexpected draft assets for {tag}")
        missing = wanted.keys() - present
        if missing:
            if present:
                with tempfile.TemporaryDirectory() as tmp:
                    run(*command, "download", tag, "-R", REPO, "--dir", tmp)
                    if hashes(Path(tmp)) != {n: wanted[n] for n in present}:
                        raise ValueError(f"Different draft assets for {tag}")
            run(*command, "upload", tag, "-R", REPO, *(folder / n for n in sorted(missing)))
    with tempfile.TemporaryDirectory() as tmp:
        run(*command, "download", tag, "-R", REPO, "--dir", tmp)
        if hashes(Path(tmp)) != hashes(folder):
            raise ValueError(f"Release assets differ for {tag}")
    if not existing or existing["isDraft"]:
        run(*command, "edit", tag, "-R", REPO, "--draft=false", "--latest=false")
    print(f"Verified https://github.com/{REPO}/releases/tag/{tag}")


def publish(folder, *, execute=False, legacy=None):
    doc = verify(folder)
    version = doc["version"]
    if version_key(version)[0] > source_day(doc["source_date"]):
        raise ValueError("Future firmware date")
    if legacy:
        verify_legacy(legacy / version, doc)
    tag = "fw-" + version
    tag_ref = "refs/tags/" + tag
    with tempfile.TemporaryDirectory() as tmp:
        def git(*args):
            return run("git", *args, cwd=tmp)
        git("init", "-q", "-b", "firmware")
        git("config", "user.name", "LumaFlash firmware")
        git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
        git("config", "core.autocrlf", "false")
        git("--work-tree", str(folder / "tree"), "add", "-f", "-A")
        tree = git("write-tree")
        commit = git("commit-tree", tree, "-m", "Publish complete firmware " + version)
        entries = git("ls-tree", "-rz", commit).rstrip("\0").split("\0")
        paths = sorted(p for p in (folder / "tree").rglob("*") if p.is_file())
        objects = git("hash-object", "--no-filters", "--", *paths).splitlines()
        expected = [f"100644 blob {oid}\t{p.relative_to(folder / 'tree').as_posix()}"
                    for oid, p in zip(objects, paths, strict=True)]
        if sorted(entries) != sorted(expected):
            raise ValueError("Staged bytes, file set or modes differ from the verified tree")
        print(f"Parentless tree {tree}, {len(entries)} files")
        if not execute:
            return
        previous_latest = latest()
        if legacy:
            check_legacy_tag(version, doc["commit"])
        remote = refs()
        before = remote.get(BRANCH, "")
        if tag_ref in remote:
            commit = remote[tag_ref]
            git("fetch", "-q", "--no-tags", REMOTE, tag_ref)
            if git("rev-parse", commit + "^{tree}") != tree or git("show", "-s", "--format=%P", commit):
                raise ValueError("Refusing to replace a release tag")
        if before and before != commit:
            git("fetch", "-q", "--no-tags", REMOTE, BRANCH)
            old = json.loads(git("show", before + ":manifest.json"))
            if (tag_ref not in remote and git("rev-parse", before + "^{tree}") == tree
                    and not git("show", "-s", "--format=%P", before)):
                commit = before
            elif version_key(old["version"]) >= version_key(version):
                raise ValueError("Refusing a firmware rollback")
            else:
                validate_increment(record(old), record(doc), source_day(doc["source_date"]))
        if before != commit or tag_ref not in remote:
            git("push", "--atomic", "--force-with-lease=" + BRANCH + ":" + before,
                REMOTE, commit + ":" + BRANCH, commit + ":" + tag_ref)
        after = refs()
        if after.get(BRANCH) != commit or after.get(tag_ref) != commit:
            raise RuntimeError("Remote firmware snapshot differs")
    release(tag, folder / "assets",
            "完整增强固件 · 40 个型号 · 127 个版本 · 5 个 LumaSync 联动试用版。默认配对 KEY 为 D798。"
            "下载后先校验并解压，选择对应硬件版本。X3 Pro N 两版均改写热靴。"
            f"\n\n[目录和使用说明](https://github.com/{REPO}/tree/{tag}) · "
            f"[源码](https://github.com/{REPO}/commit/{doc['commit']})")
    if legacy:
        release("v" + version, legacy / version, "Compatibility changes for local assembly (6B21).",
                commit=doc["commit"])
    if latest() != previous_latest:
        raise RuntimeError("Latest release changed during publication")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--legacy", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    publish(args.folder.resolve(), execute=args.execute, legacy=args.legacy)
