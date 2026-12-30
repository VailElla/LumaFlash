#!/usr/bin/env python3
"""Prepare audited offline resources or sign an incremental release. No uploads."""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import zipfile

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "keypatch"), str(REPO / "scripts")]

from flasher import app_release, firmware_library as lib, library_updates as updates, local_patch, release_contract, pairing
from check_compliance import MAX_BYTES, check_blob, check_text, rules, safe_path
from firmware import archive as release_archive
from publish_firmware import record, verify_catalog


def git(*args, data=None):
    command = ["git", "--no-replace-objects", *args]
    if data is None:
        return subprocess.check_output(command, cwd=REPO)
    # On macOS a large cat-file batch can block while both processes are
    # writing to pipes. Give Git a seekable list of object IDs instead.
    with tempfile.TemporaryFile() as source:
        source.write(data)
        source.seek(0)
        return subprocess.check_output(command, stdin=source, cwd=REPO)


def add(archive, name, data, *, compress=False, executable=False):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = (0o100755 if executable else 0o100644) << 16
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED)


def sources(commit):
    """Archive exact source blobs, including the Studio registry and firmware regression tests."""
    entries = []
    names = {"source_commit.txt"}
    restriction = os.environ.get("LOCAL_DENYLIST_FILE")
    terms = rules(Path(restriction) if restriction else None)
    for row in git("ls-tree", "-rz", "--full-tree", commit).split(b"\0"):
        if not row:
            continue
        header, raw_name = row.split(b"\t", 1)
        mode, kind, oid = header.split()
        name = raw_name.decode("utf-8")
        safe_path(name)
        check_text(name, terms)
        if mode not in {b"100644", b"100755"} or kind != b"blob" or name.casefold() in names:
            raise ValueError("Unexpected source entry")
        names.add(name.casefold())
        entries.append((name, oid, mode == b"100755"))

    # Read the commit, never the working tree. This also avoids platform-specific
    # checkout filters, archive substitutions and line endings on Windows.
    objects = io.BytesIO(git("cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid, _ in entries)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        add(archive, "SOURCE_COMMIT.txt", (commit + "\n").encode())
        for name, oid, executable in entries:
            found, kind, size = objects.readline().split()
            if found != oid or kind != b"blob" or int(size) > MAX_BYTES:
                raise ValueError("Unexpected source object")
            data = objects.read(int(size))
            if len(data) != int(size) or objects.read(1) != b"\n":
                raise ValueError("Incomplete source object")
            check_blob(name, data, terms)
            add(archive, name, data, executable=executable)
    if not entries or objects.read(1) or out.tell() > lib.MAX_PACKAGE:
        raise ValueError("Unexpected source archive size")
    return out.getvalue()


def reviewed(path):
    raw = lib.read(path, lib.MAX_PACKAGE)
    with lib.verified_zip(raw) as z:
        manifest = lib.member(z, "manifest.json", lib.MAX_CATALOG)
    doc = json.loads(manifest)
    spec = {"version": doc["version"], "sha256": lib.sha(raw), "size": len(raw),
            "manifest": lib.sha(manifest)}
    bundle = lib.Embedded(path, spec)
    if path.name != lib.filename(spec["version"]):
        raise ValueError("Unexpected firmware package name")
    commit = doc["commit"]
    git("merge-base", "--is-ancestor", commit, "HEAD")
    published = json.loads(git("show", commit + ":scripts/firmware/release.json"))
    if record(doc) != published:
        raise ValueError("Image hashes or pairing plans differ from the reviewed release")
    verify_published_tree(bundle.archive, doc, published["targets"])
    return bundle, spec


def verify_published_tree(archive, doc, reviewed_targets):
    """Match every member against both the publication tag and the Studio registry."""
    version = doc["version"]
    app_release.version_key(version)
    if any(not stat.S_ISREG(entry.external_attr >> 16) for entry in archive.infolist()):
        raise ValueError("Only regular published files may ship")
    files = {name: lib.sha(archive.read(name)) for name in archive.namelist()}
    sums = archive.read("SHA256SUMS")
    if sums != release_archive.checksums({k: v for k, v in files.items() if k != "SHA256SUMS"}):
        raise ValueError("Firmware package checksum mismatch")
    if not any("linked" in row for row in doc["targets"]):
        tag = release_contract.PREFIX + release_contract.published_version(version)
        if (git("rev-parse", "HEAD").decode().strip() != doc["commit"]
                and git("rev-parse", f"refs/tags/{tag}^{{commit}}").decode().strip() != doc["commit"]):
            raise ValueError("Unified release tag and reviewed source differ")
        if git("rev-parse", "HEAD").decode().strip() == doc["commit"]:
            verify_catalog(doc, zipfile.Path(archive), files)
        else:
            # Original paths and release notes belong to the immutable published snapshot.
            readme = archive.read("README.md")
            if (version == "26.12.29.4" and
                    lib.sha(readme) != "a3dcb8a6930e734cfb81da5c72793e6c7f8bbff9bd2c256ddcee4498d4607564"):
                raise ValueError("Published release notes differ")
            verify_catalog(doc, zipfile.Path(archive), files, published=(reviewed_targets, readme))
        return
    if sums != git("show", f"refs/tags/fw-{version}:SHA256SUMS"):
        raise ValueError("Firmware package differs from the published tag or contains extra members")
    # Still check every historical board, image, pairing plan and metadata file
    # against the current registry without extracting archive-controlled names.
    readme = git("show", f"refs/tags/fw-{version}:README.md")
    verify_catalog(doc, zipfile.Path(archive), files, published=(reviewed_targets, readme))


def prepare(path, *, print_pin=False):
    bundle, spec = reviewed(path)
    source = sources(json.loads(bundle.catalog.raw)["commit"])
    spec.update(sourceSize=len(source), sourceSha256=lib.sha(source))
    if print_pin:
        print(json.dumps(spec, indent=2))
        return
    if spec != lib.pin():
        raise ValueError("Expected the complete package and source pinned in studio/firmware_library.json")
    target = lib.source_path()
    if target.is_file() and target.read_bytes() != source:
        raise ValueError("A different source archive already exists")
    if not target.exists():
        with target.open("xb") as stream:
            stream.write(source)
    print(f'Verified {len(bundle.catalog.images)} images with pairing plans and {target.name}')


def paired_changes(bundle, raw):
    """Compose two XOR deltas without needing or recovering a device input.

    The immutable seed archive predates the common profile. Authenticate the
    old result against the matching full build before changing its mask.
    """
    with zipfile.ZipFile(io.BytesIO(raw)) as source:
        doc = json.loads(source.read("manifest.json"))
        if doc["version"] != bundle.catalog.version or doc["commit"] != json.loads(bundle.catalog.raw)["commit"]:
            raise ValueError("Bundled packages must come from the same release")
        files = {}
        for row in doc["targets"]:
            name = "patches/" + row["patch"]["filename"]
            for panel in ([True, False] if "lumasync" in row else [False]):
                entry, delta = local_patch.panel_variant(row) if panel else (row, source.read(name))
                info = local_patch.verify_patch(entry, delta)
                before = bundle.select(row["id"], panel, doc["pairing"])
                after = bundle.select(row["id"], panel)
                if before.sha256 != entry["sha256"] or before.file_size != after.file_size:
                    raise ValueError("Bundled change file does not match the full edition")
                mask = bytearray(before.file_size)
                pos = local_patch.HEADER.size
                while pos < len(delta):
                    start, size = local_patch.RUN.unpack_from(delta, pos)
                    pos += local_patch.RUN.size
                    if not size or start + size > len(mask) or pos + size > len(delta):
                        raise ValueError("Invalid bundled change range")
                    mask[start:start+size] = delta[pos:pos+size]
                    pos += size
                diff = bytes(a ^ b for a, b in zip(before.raw_bytes, after.raw_bytes))
                header = local_patch.HEADER.pack(b"LFP1", info["base_size"], after.file_size,
                                                  bytes.fromhex(info["base_sha256"]), bytes.fromhex(after.sha256))
                updated = header + local_patch.encode(mask, diff)[local_patch.HEADER.size:]
                if panel:
                    row["lumasync"].update(sha256=after.sha256, patch_sha256=lib.sha(updated),
                                           data=base64.b64encode(updated).decode("ascii"))
                else:
                    row["sha256"] = after.sha256
                    info.update(size=len(updated), sha256=lib.sha(updated))
                    local_patch.verify_patch(row, updated)
                    files[name] = updated
    doc["pairing"] = pairing.DEFAULT
    files["manifest.json"] = release_archive.json_bytes(doc)
    files["SHA256SUMS"] = release_archive.checksums({k: lib.sha(v) for k, v in files.items()})
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        for name, data in sorted(files.items()):
            add(archive, name, data)
    return result.getvalue()


def download_pinned():
    """Explicit build step. Never discover input names or digests from a network response."""
    sys.path.insert(0, str(REPO / "studio"))
    from guide import PACK, PACK_SHA
    spec = lib.pin()
    version = spec["version"]
    tag = release_contract.PREFIX + release_contract.published_version(version)
    for name, digest in ((lib.filename(version), spec["sha256"]), (PACK, PACK_SHA)):
        target = REPO / "changes" / name
        target.parent.mkdir(exist_ok=True)
        raw = (lib.read(target, lib.MAX_PACKAGE) if target.exists() else
               app_release.get(updates.DOWNLOAD + tag + "/" + name, lib.MAX_PACKAGE))
        lib.checked(raw, digest)
        if not target.exists():
            with target.open("xb") as stream:
                stream.write(raw)


def delta(base, current):
    out = io.BytesIO()
    new = current.catalog
    lib.Catalog.parse(new.raw, new.version, new.digest, base.catalog)
    with zipfile.ZipFile(out, "w") as archive:
        add(archive, "manifest.json", new.raw, compress=True)
        for key, row in sorted(new.images.items()):
            old = base.catalog.images[key]["sha256"]
            if old == row["sha256"]:
                continue
            data = current.image(row["sha256"])
            try:
                edit = local_patch.encode(base.image(old), data)
            except ValueError:
                add(archive, updates.edit_path(key) + ".fw", data, compress=True)
            else:
                add(archive, updates.edit_path(key) + ".lfp", edit, compress=True)
    if len(out.getvalue()) > lib.MAX_PACKAGE:
        raise ValueError("Firmware delta exceeds the size limit")
    return out.getvalue()


def build(current, bases, folder):
    if not 1 <= len(bases) <= 32:
        raise ValueError("Supply one to 32 reviewed base versions")
    catalog = current.catalog
    body = dict(schema=updates.SCHEMA, version=catalog.version, engine=lib.ENGINE,
                manifest=catalog.digest, deltas={})
    for base in bases:
        digest = base.catalog.digest
        if updates.version_key(base.catalog.version) >= updates.version_key(catalog.version):
            raise ValueError("A delta must move forward")
        raw = delta(base, current)
        body["deltas"][digest] = {"size": len(raw), "sha256": lib.sha(raw)}
        updates.reconstruct(base, body, raw, lambda *_: None)
        name = updates.delta_name(catalog.version, digest)
        with (folder / name).open("xb") as stream:
            stream.write(raw)
        print(f"{name}  {len(raw)} bytes  {lib.sha(raw)}")
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("ascii")


def verify_files(folder, current, bases, envelope):
    meta = updates.verify(envelope, current.catalog.version)
    if (meta["manifest"] != current.catalog.digest or
            set(meta["deltas"]) != {base.catalog.digest for base in bases}):
        raise ValueError("Signed manifest does not match the supplied versions")
    for base in bases:
        name = updates.delta_name(meta["version"], base.catalog.digest)
        raw = lib.read(folder / name, lib.MAX_PACKAGE)
        updates.reconstruct(base, meta, raw, lambda *_: None)
        print("Verified", name)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("operation", choices=("pin", "prepare", "build", "sign", "verify"))
    cli.add_argument("--current", type=Path, default=lib.embedded_path())
    cli.add_argument("--base", action="append", type=Path, default=[])
    cli.add_argument("--folder", type=Path)
    cli.add_argument("--download", action="store_true", help="Fetch the two pinned public archives before prepare")
    cli.add_argument("--keystore", type=Path)
    cli.add_argument("--alias")
    args = cli.parse_args()
    if args.download:
        if args.operation != "prepare" or args.current != lib.embedded_path():
            cli.error("--download is only available for the pinned prepare operation")
        download_pinned()
    if args.operation in ("pin", "prepare"):
        return prepare(args.current, print_pin=args.operation == "pin")
    if not args.base or not args.folder:
        cli.error("Supply --base for each supported version and --folder for output")
    current = reviewed(args.current)[0]
    bases = [reviewed(path)[0] for path in args.base]
    output = args.folder / updates.MANIFEST
    if args.operation == "verify":
        return verify_files(args.folder, current, bases, lib.read(output, app_release.MANIFEST_LIMIT))
    if args.operation == "sign" and (not args.keystore or not args.alias):
        cli.error("Signing requires --keystore and --alias")
    args.folder.mkdir(parents=True, exist_ok=False)
    data = build(current, bases, args.folder)
    if args.operation == "sign":
        with tempfile.TemporaryDirectory() as tmp:
            signed = Path(tmp) / updates.MANIFEST
            subprocess.run(["java", str(REPO / "scripts/SignAppUpdate.java"), str(args.keystore),
                            args.alias, data.decode("ascii"), str(signed), "library"], check=True)
            envelope = signed.read_bytes()
        verify_files(args.folder, current, bases, envelope)
        with output.open("xb") as stream:
            stream.write(envelope)


if __name__ == "__main__":
    # Never send a traceback with input or build paths to automated logs.
    import sys
    sys.excepthook = lambda kind, value, tb: print(
        f"Build failed ({kind.__name__})", file=sys.stderr)
    main()
