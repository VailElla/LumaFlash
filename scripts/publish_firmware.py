#!/usr/bin/env python3
"""Publish one parentless firmware snapshot, preserving all prior release tags and source history."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from firmware import archive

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


def verify(folder):
    tree, assets = folder / "tree", folder / "assets"
    manifest = (tree / "manifest.json").read_bytes()
    doc = json.loads(manifest)
    version = doc["version"]
    if not re.fullmatch(r"\d{4}\.\d\d\.\d\d\.\d+", version) or doc["pairing"] != "D798":
        raise ValueError("Unexpected firmware version or profile")
    files = hashes(tree)
    expected = {"manifest.json", "README.md", "SHA256SUMS"}
    for row in doc["targets"]:
        for image in (row, row.get("linked")):
            if not image:
                continue
            name = image["path"]
            if files.get(name) != image["sha256"] or image["sha256"] == row["input_sha256"]:
                raise ValueError(f"Not a verified enhanced image: {row['id']}")
            expected.update((name, str(Path(name).with_name("info.json"))))
    if (len(expected) != 263 or files.keys() != expected or (assets / "manifest.json").read_bytes() != manifest
            or any(p.is_symlink() for p in folder.rglob("*"))):
        raise ValueError("Unexpected publication tree")
    files.pop("SHA256SUMS")
    if (tree / "SHA256SUMS").read_bytes() != archive.checksums(files):
        raise ValueError("Tree checksum mismatch")
    names = {f"LumaFlash-Firmware-{version}{s}.zip" for s in
             ("", "-triggers", "-speedlights", "-receivers", "-strobes")}
    sums = hashes(assets)
    sums.pop("SHA256SUMS")
    if sums.keys() != names | {"manifest.json"} or (assets / "SHA256SUMS").read_bytes() != archive.checksums(sums):
        raise ValueError("Unexpected release assets")
    return doc


def release(tag, folder, notes, *, legacy=False, commit=None):
    # Releases are immutable. A retry can reuse an identically staged asset set.
    command = ["gh", "release"]
    data = json.loads(run(*command, "list", "-R", REPO, "--limit", "100", "--json", "tagName,isDraft"))
    existing = next((r for r in data if r["tagName"] == tag), None)
    if not existing:
        target = ["--target", commit] if legacy else ["--verify-tag"]
        run(*command, "create", tag, "-R", REPO, "--draft", *target, "--title", "LumaFlash " + tag,
            "--notes", notes, *sorted(folder.iterdir()))
    with tempfile.TemporaryDirectory() as tmp:
        run(*command, "download", tag, "-R", REPO, "--dir", tmp)
        if hashes(Path(tmp)) != hashes(folder):
            raise ValueError(f"Release assets differ for {tag}")
    if not existing or existing["isDraft"]:
        run(*command, "edit", tag, "-R", REPO, "--draft=false", "--latest=" + str(legacy).lower())
    print(f"Verified https://github.com/{REPO}/releases/tag/{tag}")


def publish(folder, *, execute=False, legacy=None):
    doc = verify(folder)
    version = doc["version"]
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
        print(f"Parentless tree {tree}, {len(git('ls-tree', '-r', commit).splitlines())} files")
        if not execute:
            return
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
            if tuple(map(int, old["version"].split("."))) >= tuple(map(int, version.split("."))):
                raise ValueError("Refusing a firmware rollback")
        if before != commit:
            git("push", "--atomic", "--force-with-lease=" + BRANCH + ":" + before,
                REMOTE, commit + ":" + BRANCH, commit + ":" + tag_ref)
        after = refs()
        if after.get(BRANCH) != commit or after.get(tag_ref) != commit:
            raise RuntimeError("Remote firmware snapshot differs")
    release(tag, folder / "assets",
            "完整增强固件 · 40 个型号 · 125 个版本 · 5 个 LumaSync 联动试用版。默认配对 KEY 为 D798。"
            "下载后先校验并解压，选择对应硬件版本。X3 Pro N 两版均改写热靴。"
            f"\n\n[目录和使用说明](https://github.com/{REPO}/tree/{tag}) · "
            f"[源码](https://github.com/{REPO}/commit/{doc['commit']})")
    if legacy:
        release("v" + version, legacy / version, "Compatibility changes for local assembly (6B21).",
                legacy=True, commit=doc["commit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--legacy", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    publish(args.folder.resolve(), execute=args.execute, legacy=args.legacy)
