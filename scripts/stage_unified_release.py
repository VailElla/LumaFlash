"""Assemble one verified, local Release directory. No upload, signing, tags or workflow."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

from flasher import app_payload, app_release, library_updates
from flasher import release_contract as contract
from scripts import package_app_updates

RENAME = {
    "app": {"SHA256SUMS": "App-SHA256SUMS"},
    "full": {"manifest.json": contract.FULL_MANIFEST, "SHA256SUMS": "Firmware-SHA256SUMS"},
    "patch": {"manifest.json": contract.PATCH_MANIFEST, "SHA256SUMS": "Patches-SHA256SUMS"},
    "library": {},
}


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def published_asset(row, name, path):
    """Match an exact local archive against the first-party release asset entry."""
    if not isinstance(row, dict) or not isinstance(row.get("assets"), list):
        raise ValueError(f"No published asset listing for {name}")
    matches = [a for a in row["assets"] if isinstance(a, dict) and a.get("name") == name]
    if len(matches) != 1:
        raise ValueError(f"Missing or duplicate published asset: {name}")
    asset, = matches
    url = f"{contract.DOWNLOAD}{row['tag_name']}/{name}"
    sha = asset.get("digest")
    size = asset.get("size")
    if (not isinstance(sha, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", sha)
            or type(size) is not int or size <= 0 or asset.get("browser_download_url") != url
            or path.is_symlink() or not path.is_file() or path.stat().st_size != size
            or digest(path) != sha[7:]):
        raise ValueError(f"Local installer does not match published asset: {name}")
    return {"url": url, "name": name, "bytes": size, "sha256": sha[7:]}


def assets(channel, folder, version):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"Expected a real {channel} directory")
    checked = {}
    seen = set()
    for file in folder.iterdir():
        name = RENAME[channel].get(file.name, file.name)
        if (file.is_symlink() or not file.is_file() or file.stat().st_size <= 0
                or not contract.NAME.fullmatch(name) or name.casefold() in seen
                or name in {contract.DESCRIPTOR, "SHA256SUMS"}):
            raise ValueError(f"Duplicate or invalid {channel} asset: {name}")
        seen.add(name.casefold())
        checked[name] = file
    required = contract.producer_files(version)[channel]
    if not required.issubset(checked):
        raise ValueError(f"Missing {channel} assets: {sorted(required - checked.keys())}")
    return checked


def sumfile(mapping):
    return "".join(f"{sha}  {name}\n" for name, sha in sorted(mapping.items())).encode("ascii")


def validate_apps(app, inventory, version):
    manifest = app_payload.read_file(app / contract.APP_MANIFEST, app_release.MANIFEST_LIMIT)
    values = package_app_updates.verify_files(app, version, manifest)
    listed = {asset.name for asset in values.values()}
    signed = {f"LumaFlash-{version}-{n}" for n in ("Windows-x64.exe", "macOS-arm64.zip", "Android.apk")}
    if (not signed.issubset(listed) or
            set(inventory) != listed | {contract.APP_MANIFEST, "App-SHA256SUMS", "NOTICES.txt",
                                       f"LumaFlash-{version}-macOS-arm64.dmg"}):
        raise ValueError("Unexpected or missing signed application payloads")
    checks = {path.name: digest(path) for name, path in inventory.items() if name != "App-SHA256SUMS"}
    if (app / "SHA256SUMS").read_bytes() != sumfile(checks):
        raise ValueError("Original application checksums differ")


def validate_library(folder, inventory, version, manifest_sha256):
    library_version = contract.firmware_version(version)
    envelope = app_payload.read_file(folder / contract.LIBRARY_MANIFEST, app_release.MANIFEST_LIMIT)
    body = library_updates.verify(envelope, library_version)
    if body["manifest"] != manifest_sha256:
        raise ValueError("Signed offline library differs from full firmware")
    allowed = {contract.LIBRARY_MANIFEST}
    for base, row in body["deltas"].items():
        name = library_updates.delta_name(library_version, base)
        allowed.add(name)
        file = inventory.get(name)
        if file is None or file.stat().st_size != row["size"] or digest(file) != row["sha256"]:
            raise ValueError(f"Invalid library delta: {name}")
    if set(inventory) != allowed:
        raise ValueError("Unexpected offline library asset")


def qualify(app, firmware, patches, library, version, source):
    from scripts import publish_firmware

    full = firmware / "assets"
    inventory = {role: assets(role, folder, version) for role, folder in (
        ("app", app), ("full", full), ("patch", patches))}
    validate_apps(app, inventory["app"], version)
    manifest = publish_firmware.verify(firmware)
    if (manifest["version"] != contract.firmware_version(version)
            or manifest["commit"] != source):
        raise ValueError("Application version and firmware snapshot do not match")
    publish_firmware.verify_legacy(patches, manifest)
    if library is not None:
        inventory["library"] = assets("library", library, version)
        validate_library(library, inventory["library"], version, digest(full / "manifest.json"))
    return inventory


def stage(plan, inputs, output):
    """Place complete assets into a new directory only after all checks passed."""
    if plan["mode"] != "unified" or plan["tag"] != contract.PREFIX + plan["version"]:
        raise ValueError("Invalid unified release plan")
    if output.exists() or output.is_symlink():
        raise FileExistsError("Release staging directory already exists")
    if not {"app", "full", "patch"}.issubset(inputs) or set(inputs) - set(RENAME):
        raise ValueError("Missing or unexpected release section")
    rows = {}
    different_names = set()
    with tempfile.TemporaryDirectory(prefix=".unified-release-", dir=output.parent) as scratch:
        path = Path(scratch) / "assets"
        path.mkdir()
        for role, group in sorted(inputs.items()):
            if not contract.producer_files(plan["version"])[role].issubset(group):
                raise ValueError(f"Missing {role} assets")
            for name, source in sorted(group.items()):
                if (not contract.NAME.fullmatch(name) or name.casefold() in different_names
                        or name in {contract.DESCRIPTOR, "SHA256SUMS"}
                        or source.is_symlink() or not source.is_file() or source.stat().st_size <= 0):
                    raise ValueError(f"Duplicate or invalid release asset: {name}")
                different_names.add(name.casefold())
                if contract.private_check(name) and name not in contract.required(plan["version"])[role]:
                    # The root inventory covers every download. ZIPs retain their member checksums.
                    continue
                if role in {"full", "patch"} and name.endswith("-SHA256SUMS"):
                    # Rename only the external manifest entry. The original
                    # checksum file and original paths remain inside each ZIP.
                    target = RENAME[role]["manifest.json"].encode("ascii")
                    data = source.read_bytes()
                    if data.count(b"  manifest.json\n") != 1:
                        raise ValueError("Expected exactly one original manifest checksum")
                    (path / name).write_bytes(data.replace(b"  manifest.json\n", b"  " + target + b"\n"))
                else:
                    shutil.copyfile(source, path / name)
                copied = path / name
                rows[name] = {"section": role, "size": copied.stat().st_size, "sha256": digest(copied)}
        descriptor = {"schema": contract.SCHEMA, "tag": plan["tag"], "version": plan["version"],
                      "source": plan["source"], "assets": rows}
        data = json.dumps(descriptor, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        (path / contract.DESCRIPTOR).write_bytes(data)
        sums = {name: row["sha256"] for name, row in rows.items()}
        sums[contract.DESCRIPTOR] = digest(path / contract.DESCRIPTOR)
        (path / "SHA256SUMS").write_bytes(sumfile(sums))
        path.rename(output)
    return descriptor
