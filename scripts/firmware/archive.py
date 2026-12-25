"""Integrity-checked immutable local releases. Never uploads or flashes an image."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path

from .build import EXTENSIONS, TARGET
from .rebuild import sha

SCHEMA = 1
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,55}\Z")
HASH = re.compile("[a-f0-9]{64}")


def valid_version(value: str) -> str:
    if (
        not isinstance(value, str)
        or not VERSION.fullmatch(value)
        or ".." in value
        or value.endswith(".")
    ):
        raise ValueError(f"Invalid version: {value!r}")
    return value


def json_bytes(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_components(row: dict) -> None:
    """Historical manifests without part lists are still readable.

    Validate the relationships recorded at build time, independently of
    which revision of the hardware registry happens to be installed now.
    """
    if "components" not in row:
        return
    parts = row["components"]
    name, mount = row["id"], row.get("mount")
    if not isinstance(parts, list) or not parts or not isinstance(mount, str) or not mount:
        raise ValueError(f"Invalid component list for {name}")
    slots, hashes = set(), set()
    for part in parts:
        if not isinstance(part, dict) or part.get("host") != name:
            raise ValueError(f"Invalid component host for {name}")
        slot, digest = part.get("id"), part.get("sha256")
        if (not isinstance(slot, str) or not slot or slot in slots
                or not isinstance(digest, str) or not HASH.fullmatch(digest) or digest in hashes
                or not part.get("mount") or part["mount"] not in mount.split("/")):
            raise ValueError(f"Invalid or ambiguous component for {name}")
        slots.add(slot)
        hashes.add(digest)


def table(manifest: dict) -> dict[str, dict]:
    if not isinstance(manifest, dict) or not manifest:
        raise ValueError("Invalid release manifest")
    rows = manifest.get("targets")
    by_id, files = {}, set()
    if (
        not isinstance(rows, list)
        or not rows
        or len(rows) != manifest.get("count")
        or manifest.get("schema") != SCHEMA
    ):
        raise ValueError("Invalid manifest header or target count")
    valid_version(manifest.get("version") or "")
    for row in rows:
        if not isinstance(row, dict) or not row:
            raise ValueError("Invalid target record")
        name, filename = row.get("id"), row.get("filename")
        if not isinstance(name, str) or not TARGET.fullmatch(name) or name in by_id:
            raise ValueError("Invalid or duplicate target")
        if (
            not isinstance(filename, str)
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", filename)
            or filename.casefold() in files
            or Path(filename).suffix not in EXTENSIONS
        ):
            raise ValueError(f"Invalid or duplicate filename for {name}")
        if any(
            not isinstance(row.get(key), str) or not HASH.fullmatch(row[key])
            for key in ("sha256", "input_sha256")
        ) or any(type(row.get(key)) is not int or row[key] <= 0 for key in ("size", "checks")):
            raise ValueError(f"Invalid verification record for {name}")
        check_components(row)
        files.add(filename.casefold())
        by_id[name] = row
    return by_id


def compare(before: dict, after: dict) -> dict:
    old, new = table(before), table(after)
    common = sorted(old.keys() & new.keys())
    different = [name for name in common if old[name]["sha256"] != new[name]["sha256"]]
    changes = {}
    for name in common:
        fields = [
            field
            for field in (
                "input_sha256",
                "options",
                "sha256",
                "size",
                "model",
                "source",
                "board",
                "mount",
                "generation",
                "input_version",
                "catalog_matched",
                "components",
                "kind",
            )
            if old[name].get(field) != new[name].get(field)
        ]
        if fields:
            changes[name] = {f: [old[name].get(f), new[name].get(f)] for f in fields}
    old_inputs, new_inputs = before.get("inputs", {}), after.get("inputs", {})
    return {
        "before": before["version"],
        "after": after["version"],
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
        "changed": different,
        "unchanged": len(common) - len(different),
        "details": changes,
        "inputs": {
            path: [old_inputs.get(path), new_inputs.get(path)]
            for path in sorted(old_inputs.keys() | new_inputs.keys())
            if old_inputs.get(path) != new_inputs.get(path)
        },
    }


def bundle_name(version: str) -> str:
    return f"LumaFlash-{valid_version(version)}.zip"


def payloads(manifest: dict) -> dict[str, str]:
    pairs = {"firmware/" + row["filename"]: row["sha256"] for row in table(manifest).values()}
    pairs["manifest.json"] = sha(json_bytes(manifest))
    return dict(sorted(pairs.items()))


def checksums(files: dict[str, str]) -> bytes:
    return "".join(f"{value}  {name}\n" for name, value in sorted(files.items())).encode()


def package(folder: Path, manifest: dict) -> None:
    files = payloads(manifest)
    (folder / "manifest.json").write_bytes(json_bytes(manifest))
    (folder / "SHA256SUMS").write_bytes(checksums(files))
    name = bundle_name(manifest["version"])
    with zipfile.ZipFile(folder / name, "x") as archive:
        for key in sorted([*files, "SHA256SUMS"]):
            # Fixed metadata keeps the archive independent of file mtimes, permissions and timezone.
            info = zipfile.ZipInfo(key, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(
                info, (folder / key).read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    (folder / (name + ".sha256")).write_bytes(checksums({name: file_sha(folder / name)}))


def verify(folder: Path, version: str, expected_ids=None) -> dict:
    name = bundle_name(version)
    root_files = {"firmware", "manifest.json", "SHA256SUMS", name, name + ".sha256"}
    if folder.is_symlink() or any(p.is_symlink() for p in folder.iterdir()):
        raise ValueError("Links are not valid release entries")
    if {p.name for p in folder.iterdir()} != root_files:
        raise ValueError(f"Missing or unexpected release file in {version}")
    manifest = json.loads((folder / "manifest.json").read_bytes())
    rows = table(manifest)
    if manifest["version"] != version:
        raise ValueError("Version and directory disagree")
    if expected_ids is not None and set(rows) != set(expected_ids):
        raise ValueError("Registry and manifest have different targets")
    files = payloads(manifest)
    if {p.name for p in (folder / "firmware").iterdir()} != {r["filename"] for r in rows.values()}:
        raise ValueError("Unexpected or missing output")
    for row in rows.values():
        path = folder / "firmware" / row["filename"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size != row["size"]:
            raise ValueError(f"Wrong output size or type: {row['id']}")
    expected = checksums(files)
    if (folder / "SHA256SUMS").read_bytes() != expected:
        raise ValueError("Invalid checksum list")
    if (folder / (name + ".sha256")).read_bytes() != checksums({name: file_sha(folder / name)}):
        raise ValueError("Archive SHA-256 mismatch")
    files["SHA256SUMS"] = sha(expected)
    with zipfile.ZipFile(folder / name) as bundle:
        if sorted(bundle.namelist()) != sorted(files):
            raise ValueError("Archive has duplicate, missing or unexpected entries")
        for key, digest in files.items():
            path = folder / key
            member = bundle.getinfo(key)
            if member.external_attr >> 16 != 0o100644:
                raise ValueError(f"Unexpected archive file type or mode: {key}")
            if path.stat().st_size != member.file_size:
                raise ValueError(f"Unexpected archived size: {key}")
            if file_sha(path) != digest or sha(bundle.read(key)) != digest:
                raise ValueError(f"Content mismatch: {key}")
    return manifest


def history(root: Path) -> list[dict]:
    versions = [verify(p, p.name) for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
    return sorted(versions, key=lambda m: (m["source_date"], m["version"]), reverse=True)
