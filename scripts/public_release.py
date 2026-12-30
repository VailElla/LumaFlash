#!/usr/bin/env python3
"""Package only local changes for distribution, or rebuild one image from a checked local file."""

from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from flasher import local_patch as patch
from flasher.firmware_probe import inspect_firmware
from flasher.online import _parse
from flasher import v100_catalog
from firmware import archive, exposure, v100_single

BASELINES = {"it32", "v100c", "v100n", "v100s", "v100o", "v100f"}
PUBLIC_FIELDS = ("schema", "version", "commit", "profile", "pairing", "count", "source_date")
TARGET_FIELDS = ("id", "model", "kind", "generation", "mount", "board", "source", "input_version",
                 "input_sha256", "catalog_matched", "filename", "sha256", "size", "checks")
MAX_ZIP = 32 * 1024 * 1024


# Current storage aliases only. Never carry a digest of a historical filename.
SOURCE_REFS = json.loads((ROOT / "scripts/firmware/source_refs.json").read_bytes())


def public_source(key, filename):
    pinned = patch.X3_PRO_SOURCES.get(key)
    alias = pinned.filename if pinned else SOURCE_REFS.get(key)
    if not alias or filename != alias:
        raise ValueError(f"Unknown input alias for {key}")
    return alias if pinned else "device-" + key


def base_hint(key, path):
    return path.name if key in patch.X3_PRO_SOURCES or key in BASELINES else key + path.suffix.lower()


def limited(path: Path, limit: int = patch.LIMIT) -> bytes:
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError(f"Invalid file size for {path.name}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input exceeds size limit")
    return data


def check_image(row: dict, data: bytes):
    fw = inspect_firmware(data, filename=row["filename"])
    if (not fw.valid or fw.from_zip or fw.protocol != row["generation"] or fw.sha256 != row["sha256"]
            or (fw.protocol == "G3" and not fw.arm_vector_ok)):
        raise ValueError(f"Image verification failed for {row['id']}")


def base_file(row: dict, inputs: Path, paths: dict[str, str]) -> tuple[Path, str]:
    if row["id"] in BASELINES:
        return inputs / "baselines" / (row["id"] + ".bin"), "baseline"
    return inputs / paths[row["input_sha256"]], "device"


def build(local: Path, output: Path, inputs: Path, denylist: Path | None):
    from check_compliance import check_bytes, check_text, rules

    terms = rules(denylist)
    version = archive.valid_version(local.name)
    original = archive.verify(local, version)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if original["commit"] != revision or subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise ValueError("Build a fresh local release from the clean current commit first")
    if original["profile"] != "shared-default" or original["pairing"] != "D789":
        raise ValueError("Only the public regression profile can be packaged")
    from firmware.build import configure, expected, registry

    configure(ROOT)
    hashes = expected()
    devices = registry()
    if original["inputs"] != hashes or set(archive.table(original)) != set(devices):
        raise ValueError("Input hashes or targets differ from this source revision")
    paths = {sha: name for name, sha in hashes.items()}
    public = {k: original[k] for k in PUBLIC_FIELDS}
    public.update(distribution=patch.DISTRIBUTION, targets=[])
    content = {}
    for target in original["targets"]:
        row = {k: target[k] for k in TARGET_FIELDS}
        device = devices[row["id"]]
        if (row["input_sha256"] != device["sha256"] or row["source"] != Path(device["image"]).name
                or not row["catalog_matched"]):
            raise ValueError(f"Different device input for {row['id']}")
        row["source"] = public_source(row["id"], row["source"])
        source, kind = base_file(row, inputs, paths)
        expected_hash = hashes[source.relative_to(inputs).as_posix()]
        base = limited(source)
        if patch.sha(base) != expected_hash:
            raise ValueError(f"Incorrect local input for {row['id']}")
        image = limited(local / "firmware" / row["filename"])
        check_image(row, image)
        exposure.check_image(row["id"], image)
        delta = patch.encode(base, image)
        filename = row["id"] + ".lfp"
        row["patch"] = {
            "format": patch.FORMAT, "filename": filename,
            "base_kind": kind, "base_name": base_hint(row["id"], source),
            "base_size": len(base), "base_sha256": expected_hash,
            "size": len(delta), "sha256": patch.sha(delta),
        }
        if patch.apply(row, delta, base) != image:
            raise ValueError(f"Change file did not reproduce {row['id']}")
        content["patches/" + filename] = delta
        public["targets"].append(row)
    v100_single.build(public, local, inputs)
    content["manifest.json"] = archive.json_bytes(public)
    if len(content["manifest.json"]) > 1024 * 1024:
        raise ValueError("Release manifest exceeds the client limit")
    _parse(content["manifest.json"])
    content["SHA256SUMS"] = archive.checksums({k: patch.sha(v) for k, v in content.items()})
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = output / version
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"Output already exists for {version}")
    name = archive.bundle_name(version)
    check_text(name, terms)
    with tempfile.TemporaryDirectory(dir=output, prefix=".stage-") as temp:
        stage = Path(temp) / version
        stage.mkdir()
        with zipfile.ZipFile(stage / name, "x") as z:
            for key, data in sorted(content.items()):
                check_text(key, terms)
                check_bytes(data, terms)
                if not key.startswith("patches/"):
                    check_text(data.decode(), terms)
                    (stage / key).write_bytes(data)
                entry = zipfile.ZipInfo(key, (1980, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        sidecar = archive.checksums({name: archive.file_sha(stage / name)})
        check_text(sidecar.decode(), terms)
        (stage / (name + ".sha256")).write_bytes(sidecar)
        verify(stage, inputs)
        stage.rename(dest)
    print(f"Packaged {len(public['targets'])} standard change files in {name}")


def unpack(path: Path) -> tuple[dict, dict[str, bytes]]:
    with zipfile.ZipFile(io.BytesIO(limited(path, MAX_ZIP))) as z:
        if not 3 <= len(z.infolist()) <= 256 or sum(x.file_size for x in z.infolist()) > 64 * 1024 * 1024:
            raise ValueError("Unsupported archive size")
        if any(x.file_size <= 0 or x.file_size > patch.LIMIT for x in z.infolist()):
            raise ValueError("Member size out of range")
        if z.getinfo("manifest.json").file_size > 1024 * 1024:
            raise ValueError("Manifest too large")
        raw = z.read("manifest.json")
        doc = _parse(raw)
        if doc.get("distribution") != patch.DISTRIBUTION:
            raise ValueError("Expected a local-input release")
        rows = archive.table(doc)
        wanted = {"patches/" + r["patch"]["filename"] for r in rows.values()}
        if (len(z.namelist()) != len(wanted) + 2 or
                set(z.namelist()) != wanted | {"manifest.json", "SHA256SUMS"}):
            raise ValueError("Unexpected or duplicate archive members")
        payload = {"manifest.json": raw}
        for row in rows.values():
            member = "patches/" + row["patch"]["filename"]
            data = z.read(member)
            patch.verify_patch(row, data)
            payload[member] = data
        sums = z.read("SHA256SUMS")
        if sums != archive.checksums({k: patch.sha(v) for k, v in payload.items()}):
            raise ValueError("Archive checksums do not match")
        payload["SHA256SUMS"] = sums
    return doc, payload


def verify(folder: Path, inputs: Path | None):
    name = archive.bundle_name(folder.name)
    unified = (folder / "LumaFlash-patches.json").exists()
    manifest = "LumaFlash-patches.json" if unified else "manifest.json"
    checksums = "Patches-SHA256SUMS" if unified else "SHA256SUMS"
    root_inventory = unified and (folder / "SHA256SUMS").exists()
    required = {name, manifest, "SHA256SUMS"} if root_inventory else {name, name + ".sha256", manifest, checksums}
    if ({p.name for p in folder.iterdir()} != required
            or any(p.is_symlink() or not p.is_file() for p in folder.iterdir())):
        raise ValueError("Unexpected or missing release files")
    if root_inventory:
        sums = limited(folder / "SHA256SUMS").splitlines()
        for file in (name, manifest):
            expected = archive.checksums({file: archive.file_sha(folder / file)}).strip()
            if [line for line in sums if line.endswith(b"  " + file.encode())] != [expected]:
                raise ValueError("Bundle digest mismatch")
    elif limited(folder / (name + ".sha256")) != archive.checksums({name: archive.file_sha(folder / name)}):
        raise ValueError("Bundle digest mismatch")
    doc, content = unpack(folder / name)
    sums = content["SHA256SUMS"].replace(b"  manifest.json\n", b"  " + manifest.encode() + b"\n")
    if (doc["version"] != folder.name or limited(folder / manifest) != content["manifest.json"]
            or (not root_inventory and limited(folder / checksums) != sums)):
        raise ValueError("External release metadata differs from the ZIP")
    if inputs:
        from firmware.build import configure, expected, registry

        configure(ROOT)
        hashes = expected()
        paths = {sha: key for key, sha in hashes.items()}
        devices = registry()
        if set(archive.table(doc)) != set(devices):
            raise ValueError("Different target set")
        for row in doc["targets"]:
            spec = row["patch"]
            path, kind = base_file(row, inputs, paths)
            if (row["input_sha256"] != devices[row["id"]]["sha256"]
                    or spec["base_kind"] != kind or spec["base_name"] != base_hint(row["id"], path)
                    or row["source"] != public_source(row["id"], Path(devices[row["id"]]["image"]).name)
                    or set(row) != {*TARGET_FIELDS, "patch"}
                    or spec["base_sha256"] != hashes[path.relative_to(inputs).as_posix()]):
                raise ValueError("Different local input definition")
            base = limited(path)
            result = patch.apply(row, content["patches/" + spec["filename"]], base)
            check_image(row, result)
            exposure.check_image(row["id"], result)
            if row["id"] == v100_catalog.REFERENCE and v100_catalog.FIELD in doc:
                v100_catalog.materialize(doc[v100_catalog.FIELD], result, "2867")
            if "lumasync" in row:
                variant, changes = patch.panel_variant(row)
                result = patch.apply(variant, changes, base)
                check_image(variant, result)
    options = sum("lumasync" in r for r in doc["targets"])
    print(f"Verified {doc['count']} change files and {options} LumaSync options" + (" and all local images" if inputs else ""))


def apply_one(bundle: Path, target: str, base: Path, output: Path, *, panel: bool | None = None):
    doc, content = unpack(bundle)
    single = target == v100_catalog.image.TARGET and v100_catalog.FIELD in doc
    row = archive.table(doc).get(v100_catalog.REFERENCE if single else target)
    if not row:
        raise ValueError("Unknown target")
    if panel or (panel is None and "lumasync" in row):
        row, changes = patch.panel_variant(row)
    else:
        changes = content["patches/" + row["patch"]["filename"]]
    result = patch.apply(row, changes, limited(base))
    check_image(row, result)
    if single:
        row = doc[v100_catalog.FIELD]
        result = v100_catalog.materialize(row, result).raw_bytes
    if output.suffix.lower() != Path(row["filename"]).suffix.lower():
        raise ValueError("Use the same file extension as the catalog image")
    with output.open("xb") as file:
        file.write(result)
    print(f"Verified {target} SHA-256 {row['sha256']}")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    create = sub.add_parser("build")
    create.add_argument("local", type=Path, help="Verified local image release directory")
    create.add_argument("--output", type=Path, default=ROOT / ".artifacts/public")
    create.add_argument("--inputs", type=Path, default=ROOT / ".local/inputs")
    create.add_argument("--denylist", type=Path, default=os.environ.get("LOCAL_DENYLIST_FILE"))
    check = sub.add_parser("verify")
    check.add_argument("folder", type=Path, help="Directory containing the ZIP, patch manifest and SHA256SUMS")
    check.add_argument("--inputs", type=Path, help="Also reconstruct every target in memory")
    apply = sub.add_parser("apply")
    apply.add_argument("bundle", type=Path)
    apply.add_argument("target", help="Target ID in manifest.json")
    apply.add_argument("base", type=Path, help="Matching device file or external baseline")
    apply.add_argument("output", type=Path, help="New local output path")
    args = cli.parse_args()
    if args.action == "build":
        build(args.local.resolve(), args.output.resolve(), args.inputs.resolve(), args.denylist)
    elif args.action == "verify":
        verify(args.folder.resolve(), args.inputs.resolve() if args.inputs else None)
    else:
        apply_one(args.bundle, args.target, args.base, args.output)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
        sys.exit(f"Operation failed ({type(exc).__name__})")
