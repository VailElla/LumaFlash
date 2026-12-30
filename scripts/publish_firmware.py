#!/usr/bin/env python3
"""Verify firmware inputs and publish only a complete, approved single-page release."""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from urllib.parse import quote
import zipfile

from firmware import archive, build
from firmware.versions import bump, source_day, version_key
import full_release as full
from flasher import firmware_library, pairing, release_contract as contract

REPO = "VailElla/LumaFlash"
REMOTE = "https://github.com/" + REPO + ".git"


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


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


def historical_input(commit, key):
    """Read an already tag-verified device declaration without importing old code."""
    if not re.fullmatch("[a-f0-9]{40}", commit) or not build.TARGET.fullmatch(key):
        raise ValueError("Invalid historical source coordinate")
    raw = subprocess.check_output(
        ["git", "--no-replace-objects", "show", f"{commit}:keypatch/devices/{key}.py"],
        cwd=full.ROOT, stderr=subprocess.DEVNULL)
    fields = {"image", "filename", "fw_filename"}
    names = set()

    def add(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(Path(node.value).name)

    for node in ast.walk(ast.parse(raw)):
        if isinstance(node, ast.keyword) and node.arg in fields:
            add(node.value)
        elif isinstance(node, ast.Dict):
            for name, value in zip(node.keys, node.values):
                if isinstance(name, ast.Constant) and name.value in fields:
                    add(value)
        elif isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "IMAGE_NAME" for target in node.targets):
            add(node.value)
    if len(names) != 1:
        raise ValueError(f"Missing or ambiguous historical input declaration for {key}")
    return names.pop()


def verify_catalog(doc, tree, files, *, published=None):
    build.configure(full.ROOT)
    sys.path.insert(0, str(full.ROOT / "studio"))
    import guide

    import target_identity
    models, devices = guide.models(), build.registry()
    paths = full.menu_paths(models)
    targets = archive.table(doc)
    forbidden = set(build.expected().values())
    # Publication always needs the whole registry. For an already published
    # library, its source record pins the board set and its tag pins the README.
    if published is None:
        required, readme = devices.keys(), None
    else:
        reviewed, readme = published
        required = reviewed.keys()
        paths = {key: item["directory"] for key, item in reviewed.items()}
    historical = published is not None and any("linked" in r for r in targets.values())
    editions = set(full.compat.patch.PANEL_MOUNTS) if historical else set()
    if (targets.keys() != required or not required <= devices.keys() or models.keys() != devices.keys()
            or {k for k, r in targets.items() if "linked" in r} != editions
            or forbidden.intersection(files.values())):
        raise ValueError("Unexpected device set, linked edition or original input")
    expected = {"manifest.json", "README.md", "SHA256SUMS"}
    seen = set()
    for key, row in targets.items():
        device, model = devices[key], models[key]
        src = Path(device["image"])
        comparable = firmware_library.current_labels(row) if published else row
        if published and comparable is not row:
            comparable["name"] = target_identity.display_model(row["name"])
        old_fields = published is not None and "base" in row
        menu = full.MENU if old_fields else tuple(k for k in full.MENU if k != "base")
        source = row["source"]
        if old_fields:
            # Read only the old tag's exact declaration. No historical name table
            # or name digests are needed by current builds or clients.
            expected_source = historical_input(doc["commit"], key)
            src = Path(source)
            if src.name != source or row["base"] != source:
                raise ValueError(f"Historical input mismatch for {key}")
            menu = tuple(k for k in menu if k != "base")
        else:
            expected_source = full.compat.public_source(key, src.name)
        if not old_fields and set(row) != {*full.compat.TARGET_FIELDS, *menu, "directory", "path",
                                           "format", "url", "pairing_plan"}:
            raise ValueError(f"Unexpected distribution metadata for {key}")
        if (row["input_sha256"] != device["sha256"] or source != expected_source
                or row["input_version"] != model["version"] or not row["catalog_matched"]
                or comparable["model"] != target_identity.display_model(device["model"]) or row["kind"] != device["kind"]
                or row["directory"] != paths[key]
                or any(comparable[k] != model[k] for k in (*menu, "generation"))):
            raise ValueError(f"Target differs from Studio: {key}")
        legacy_info = published is not None and full.v100_catalog.FIELD not in doc
        stem = build.output_stem(src, key, doc["version"], historical=legacy_info or (old_fields and key != "p2400"))
        for linked, image in ((False, row), (True, row.get("linked"))):
            if image is None:
                continue
            directory = paths[key] + ("/LumaSync联动" if linked else "")
            filename = stem + ("_LumaSync" if linked else "") + src.suffix.lower()
            name = directory + "/" + filename
            url = (f"https://raw.githubusercontent.com/{REPO}/fw-{doc['version']}/{quote(name)}"
                   if historical else full.archive_url(doc["version"]))
            digest = image["sha256"]
            if (image["path"] != name or image["filename"] != filename or image["url"] != url
                    or files.get(name) != digest or digest in seen):
                raise ValueError(f"Unexpected image, URL or hash for {key}")
            seen.add(digest)
            data = (tree / name).read_bytes()
            if published is None:
                full.compat.exposure.check_image(key, data)
            fw = full.compat.inspect_firmware(data, filename=filename)
            plan = image["pairing_plan"]
            if (len(data) != image["size"] or not fw.valid or fw.from_zip
                    or fw.protocol != row["generation"] or fw.format_id != image["format"]
                    or fw.g3_is_v2_container != model["container"] or not fw.flash_segments(fw.protocol)
                    or (fw.protocol == "G3" and not fw.arm_vector_ok) or plan["source"] != digest
                    or pairing.rewrite(fw, plan, pairing.PROBE, source=pairing.parse(doc["pairing"])).sha256 != plan["test_sha256"]):
                raise ValueError(f"Invalid D789 image or pairing record for {key}")
            fields = ("id", *full.MENU, "generation", "input_sha256") if legacy_info else full.INFO_FIELDS
            info = {k: row[k] for k in fields}
            info.update({k: image[k] for k in ("filename", "size", "sha256", "path", "format", "url")},
                        release=doc["version"], commit=doc["commit"], pairing=doc["pairing"],
                        edition=("LumaSync 联动试用版" if linked else "普通版") if historical else "标准版")
            metadata = directory + "/info.json"
            if (tree / metadata).read_bytes() != archive.json_bytes(info):
                raise ValueError(f"Incorrect metadata for {key}")
            expected.update((name, metadata))
    catalog = full.v100_catalog
    single = doc.get(catalog.FIELD)
    if published is None:
        readme = full.readme(doc)
        if not single:
            raise ValueError("Missing the V100 single-contact edition")
    if single:
        catalog.validate(doc)
        path = single["path"]
        metadata = catalog.FOLDER + "/info.json"
        base = (tree / targets[catalog.REFERENCE]["path"]).read_bytes()
        fw = catalog.materialize(single, base)
        if published is None:
            full.compat.exposure.check_image(single["id"], fw.raw_bytes)
        probe = catalog.materialize(single, base, "2867")
        if (fw.sha256 in seen or files.get(path) != fw.sha256 or fw.raw_bytes != (tree / path).read_bytes()
                or probe.sha256 != single["pairing_plan"]["test_sha256"]
                or (tree / metadata).read_bytes() != full.v100_single.info(doc)):
            raise ValueError("Unexpected V100 single-contact file, metadata or pairing plan")
        expected.update((path, metadata))
        seen.add(fw.sha256)
    if (len(seen) != len(required) + len(editions) + int(bool(single))
            or files.keys() != expected or (tree / "README.md").read_bytes() != readme):
        raise ValueError("Unexpected publication tree")


def record(doc):
    rows = {}
    for row in doc["targets"]:
        fields = ("category", "family", "directory", "input_sha256", "sha256", "size", "format")
        data = {k: row[k] for k in fields}
        data["plan"] = archive.sha(archive.json_bytes(row["pairing_plan"]))
        single = doc.get(full.v100_catalog.FIELD)
        if single and row["id"] in single["outputs"]:
            data["single_contact"] = single["sha256"]
            data["single_contact_plan"] = archive.sha(archive.json_bytes(single["pairing_plan"]))
        if "linked" in row:
            data["linked"] = row["linked"]["sha256"]
            data["linked_plan"] = archive.sha(archive.json_bytes(row["linked"]["pairing_plan"]))
        rows[row["id"]] = data
    result = {"version": doc["version"], "pairing": doc["pairing"], "targets": rows}
    if "segment_offset" in doc:
        if type(doc["segment_offset"]) is not int or doc["segment_offset"] != -1:
            raise ValueError("Invalid segment display correction")
        result["segment_offset"] = -1
    return result


def affected(previous, current):
    a, b = previous["targets"], current["targets"]
    # Metadata stays covered by the exact local rebuild check. Version bumps and
    # catalog-only edits must not recursively propose more firmware releases.
    return {k: b.get(k) or a[k] for k in sorted(a.keys() | b.keys())
            if k not in a or k not in b or a[k]["sha256"] != b[k]["sha256"]
            or a[k].get("linked") != b[k].get("linked")
            or a[k].get("single_contact") != b[k].get("single_contact")}


def validate_pairing(previous, current):
    """The one-way migration must rebuild every ordinary and linked image."""
    if previous["pairing"] == current["pairing"]:
        return
    a, b = previous["targets"], current["targets"]
    if (previous["pairing"] != pairing.PREVIOUS or current["pairing"] != pairing.DEFAULT
            or not a or a.keys() != b.keys() or any(
                a[k]["sha256"] == b[k]["sha256"]
                or ("linked" in a[k]) != ("linked" in b[k])
                or ("linked" in a[k] and a[k]["linked"] == b[k]["linked"]) for k in a)):
        raise ValueError("Published pairing profile differs without a complete migration")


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
    if (previous["pairing"] != current["pairing"] or (not affected(previous, current)
            and previous["targets"] != current["targets"])
            or current["version"] != bump(previous["version"], day)):
        raise ValueError("Expected one calendar increment and matching release records")


def verify(folder):
    tree, assets = folder / "tree", folder / "assets"
    if folder.is_symlink() or any(p.is_symlink() or not (p.is_dir() or p.is_file()) for p in folder.rglob("*")):
        raise ValueError("Only regular files and directories may be published")
    manifest = (tree / "manifest.json").read_bytes()
    doc = full.online._parse(manifest)
    version = doc["version"]
    version_key(version)
    if (doc["pairing"] != "D789"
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
    if (set(old) != {*full.compat.PUBLIC_FIELDS, "distribution", "targets", full.v100_catalog.FIELD}
            or old["commit"] != doc["commit"] or old["version"] != doc["version"]
            or old.get(full.v100_catalog.FIELD) != doc.get(full.v100_catalog.FIELD)
            or old["pairing"] != "D789" or old["profile"] != "shared-default"
            or rows.keys() != archive.table(doc).keys()):
        raise ValueError("Compatibility bundle does not belong to this snapshot")
    for row in doc["targets"]:
        compat = rows[row["id"]]
        target = row["id"]
        pinned = full.compat.patch.X3_PRO_SOURCES.get(target)
        expected = pinned.filename if pinned else target + Path(row["filename"]).suffix
        if (set(compat) != {*full.compat.TARGET_FIELDS, "patch"}
                or set(compat["patch"]) != {"format", "filename", "base_kind", "base_name", "base_size",
                                            "base_sha256", "size", "sha256"}
                or compat["patch"]["base_name"] != expected
                or any(compat[k] != row[k] for k in full.compat.TARGET_FIELDS)
                or compat.get("lumasync", {}).get("sha256") != row.get("linked", {}).get("sha256")
                or ("lumasync" in compat) != ("linked" in row)):
            raise ValueError(f"Wrong compatibility target: {row['id']}")


def release_page(tag, source):
    version = tag.removeprefix(contract.PREFIX)
    if tag != contract.PREFIX + contract.normalized(version) or not re.fullmatch("[a-f0-9]{40}", source):
        raise ValueError("Invalid unified tag or source")
    firmware = contract.firmware_version(version)
    url = contract.DOWNLOAD + tag + "/"
    app = url + "LumaFlash-" + version + "-"
    fw = f"LumaFlash-Firmware-{firmware}"
    categories = " · ".join(f"[{category}]({url}{fw}-{slug}.zip)"
                            for category, (slug, _) in full.CATEGORIES.items())
    return f"LumaFlash {version}", f"""## 安装应用
[Windows x64]({app}Windows-x64.exe) · [macOS Apple 芯片]({app}macOS-arm64.dmg) · [Android]({app}Android.apk)

## 设备固件
[完整镜像]({url}{fw}.zip) · {categories}

完整镜像与差分包的默认配对 KEY 为 D789。解压后核对型号、卡口、协议和基版。**X3 Pro N 会改写热靴固件。**
[兼容差分包]({url}LumaFlash-{firmware}.zip) 需匹配包内清单的底包摘要。
切勿写入 ZIP、清单或 .lfp。

## 变更与校验
X3 Pro 五个卡口的标准固件包含 LumaSync 与常亮灯管理。[构建源码](https://github.com/{REPO}/commit/{source})
[总清单]({url}{contract.DESCRIPTOR}) · [SHA-256]({url}SHA256SUMS)
旧版无法自动更新时，直接安装本页应用。核对下载文件的 SHA-256。应用自动更新使用签名清单和对应平台包，macOS 自动更新使用 ZIP。"""


def compatibility_files(folder, version):
    """Mirror only the signed application feed, never a second firmware catalog."""
    from flasher import app_release
    signed = app_release.verify((folder / contract.APP_MANIFEST).read_bytes(), version)
    return [contract.APP_MANIFEST, *(asset.name for asset in signed.values())]


def release(tag, folder, *, commit, compat_apps=False):
    title, notes = release_page(tag, commit)
    if run("git", "ls-remote", REMOTE, "refs/heads/main").split()[0] != commit:
        raise ValueError("Main advanced since verification")
    # Only fill missing assets of an interrupted draft. Never clobber existing assets.
    command = ["gh", "release"]
    data = json.loads(run(*command, "list", "-R", REPO, "--limit", "1000", "--json", "tagName,isDraft"))
    version = tag.removeprefix(contract.PREFIX)
    requested = contract.version_key(version)
    alias = "apps-" + version if compat_apps else None
    for name in filter(None, (tag, alias)):
        ref = run("git", "ls-remote", REMOTE, "refs/tags/" + name)
        if ref and ref.split()[0] != commit:
            raise ValueError("Refusing to replace an existing tag")
    for row in data:
        other = row["tagName"]
        if row["isDraft"] or other in (tag, alias):
            continue
        # Keep rollback protection for historical tags without requiring any such tag.
        for prefix in (contract.PREFIX, "apps-", "fw-", "v"):
            if other.startswith(prefix):
                try:
                    previous = contract.version_key(other[len(prefix):])
                except ValueError:
                    if prefix == contract.PREFIX:
                        raise
                    continue
                if previous >= requested:
                    raise ValueError("Refusing a unified release rollback")
    if alias:
        # Only the first short-year version needs an apps-only entry. Old readers
        # ignore a short release-* tag before looking at its signed manifest.
        with tempfile.TemporaryDirectory() as tmp:
            for name in compatibility_files(folder, version):
                shutil.copyfile(folder / name, Path(tmp) / name)
            _upload(tag, folder, commit, data, title, notes)
            _upload(alias, Path(tmp), commit, data, title + " · 应用更新兼容入口",
                    f"[完整发布页](https://github.com/{REPO}/releases/tag/{tag})", latest=False)
    else:
        _upload(tag, folder, commit, data, title, notes)


def _upload(tag, folder, commit, data, title, notes, *, latest=True):
    command = ["gh", "release"]
    existing = next((r for r in data if r["tagName"] == tag), None)
    if not existing:
        target = ["--target", commit]
        run(*command, "create", tag, "-R", REPO, "--draft", *target, "--title", title,
            "--notes", notes, *sorted(folder.iterdir()))
    elif existing["isDraft"]:
        draft = json.loads(run(*command, "view", tag, "-R", REPO, "--json", "assets,targetCommitish"))
        if draft["targetCommitish"] != commit:
            raise ValueError(f"Different draft source for {tag}")
        present = {item["name"] for item in draft["assets"]}
        wanted = hashes(folder)
        if len(present) != len(draft["assets"]) or not present <= wanted.keys():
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
        if run("git", "ls-remote", REMOTE, "refs/heads/main").split()[0] != commit:
            raise ValueError("Main advanced during upload; leaving the draft private")
        run(*command, "edit", tag, "-R", REPO, "--draft=false", "--latest" if latest else "--latest=false",
            "--title", title, "--notes", notes)
    print(f"Verified https://github.com/{REPO}/releases/tag/{tag}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify a snapshot offline. Use unified_release_workflow.py to assemble.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--legacy", type=Path, required=True)
    args = parser.parse_args()
    doc = verify(args.folder)
    verify_legacy(args.legacy / doc["version"], doc)
    print(f"Verified complete and compatibility firmware for {doc['version']}")
