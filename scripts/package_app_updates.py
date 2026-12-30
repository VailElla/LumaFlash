#!/usr/bin/env python3
"""Build and verify application update assets offline. Never upload or publish."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from flasher import app_payload, app_release


def core_id(root=REPO):
    """Allow UI-only refreshes only across identical desktop runtime sources."""
    patterns = (
        "requirements.txt", "scripts/build_flasher_exe.py", "scripts/firmware/release.json",
        # These masters also supply the native launcher and the packaged PNG/ICO files.
        "studio/static/favicon*.svg",
        "flasher/*.py", "flasher/*.m", "studio/*.py", "studio/*.json", "studio/sim/**/*.py",
        "keypatch/*.py", "keypatch/devices/**/*.py", "keypatch/families/**/*.py",
        "ble_bridge/*.py", "ble_bridge/protocols/**/*.py", "devices/**/*.py",
    )
    digest = hashlib.sha256()
    paths = {p.relative_to(root).as_posix() for pattern in patterns for p in root.glob(pattern)}
    for name in sorted(paths):
        data = (root / name).read_bytes().replace(b"\r\n", b"\n")
        if name == "scripts/build_flasher_exe.py":
            data = re.sub(rb'^DESKTOP_VERSION = "[0-9.]+"$', b"", data, flags=re.MULTILINE)
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def studio_archive(root=REPO):
    stream = io.BytesIO()
    static = root / "studio/static"
    if {p.name for p in static.iterdir() if p.is_file() and not p.name.startswith(".")} != app_payload.STATIC_FILES:
        raise ValueError("Review the Studio resource allowlist before publishing")
    with zipfile.ZipFile(stream, "w") as archive:
        for name in sorted(app_payload.STATIC_FILES):
            file = static / name
            if file.is_symlink():
                raise ValueError("Unexpected Studio symlink")
            archive.writestr(zipfile.ZipInfo(name), file.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    data = stream.getvalue()
    app_payload.studio_files(data)
    return data


def metadata(folder, version, include_studio):
    app_release.version_key(version)
    rows = {}
    for target in app_release.SUFFIXES:
        asset = app_release.Asset(version, target, 0, "")
        file = folder / asset.name
        if target == "Studio":
            if not include_studio:
                continue
            from scripts.build_flasher_exe import DESKTOP_VERSION
            if DESKTOP_VERSION != version:
                raise ValueError("Desktop version must match the release tag")
            data = studio_archive()
            if file.exists() and file.read_bytes() != data:
                raise ValueError("A different Studio archive already exists")
            if not file.exists():
                with file.open("xb") as out:
                    out.write(data)
        elif not file.exists():
            continue
        data = app_payload.read_file(file, 192 * app_release.MIB)
        prefix = {"Windows-x64": b"MZ", "Linux-x64": b"\x7fELF", "Linux-arm64": b"\x7fELF"}.get(target, b"PK")
        if not data.startswith(prefix):
            raise ValueError(f"Unexpected package type for {target}")
        rows[target] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        if target == "Studio":
            rows[target]["core"] = core_id()
    if not rows:
        raise ValueError("No application files for this version")
    return json.dumps({"schema": "lumaflash-apps-1", "version": version, "assets": rows},
                      sort_keys=True, separators=(",", ":")).encode("ascii")


def verify_files(folder, version, envelope):
    assets = app_release.verify(envelope, version)
    for asset in assets.values():
        data = app_payload.checked(app_payload.read_file(folder / asset.name, asset.size), asset)
        if asset.target == "Studio":
            app_payload.studio_files(data)
        print(f"{asset.sha256}  {asset.name}")
    return assets


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("operation", choices=("sign", "verify"))
    cli.add_argument("version")
    cli.add_argument("folder", type=Path, help="Release directory with final versioned packages")
    cli.add_argument("--studio", action="store_true", help="Include a hot Studio update from this source")
    cli.add_argument("--keystore", type=Path)
    cli.add_argument("--alias")
    args = cli.parse_args()
    app_release.version_key(args.version)
    output = args.folder / app_release.MANIFEST
    if args.operation == "verify":
        verify_files(args.folder, args.version, app_payload.read_file(output, app_release.MANIFEST_LIMIT))
        return
    if not args.keystore or not args.alias:
        cli.error("sign requires --keystore and --alias")
    if output.exists():
        cli.error("Manifest already exists. Use a fresh release directory.")
    data = metadata(args.folder, args.version, args.studio)
    # The key stays inside the JDK keystore API. Never send passwords as arguments.
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / "manifest.json"
        subprocess.run(["java", str(REPO / "scripts/SignAppUpdate.java"),
                        str(args.keystore), args.alias, data.decode("ascii"), str(result)], check=True)
        signed = result.read_bytes()
    verify_files(args.folder, args.version, signed)
    with output.open("xb") as out:
        out.write(signed)
    from scripts.stage_unified_release import digest, sumfile
    with (args.folder / "SHA256SUMS").open("xb") as out:
        out.write(sumfile({p.name: digest(p) for p in args.folder.iterdir() if p.name != "SHA256SUMS"}))


if __name__ == "__main__":
    main()
