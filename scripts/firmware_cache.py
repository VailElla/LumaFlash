#!/usr/bin/env python3
"""Seal only declared inputs, or restore an authenticated CI cache outside the checkout."""
import argparse
import io
import os
from pathlib import Path
import secrets
import tempfile
import urllib.request
import zipfile

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from firmware import build

CONTEXT = b"LumaFlash CI inputs 1"
V1MID = {f"devices/v1mid{m.lower()}/firmware/V1mid{m}_app.bin": m for m in "CSFO"}


def vendor_image(name, digest):
    """Fetch only the four public V1mid packages added after the pinned CI cache."""
    stem = f"Godox_Firmware_V1mid{V1MID[name]}_V1.00"
    for host in ("www.godox.com", "www.godox.com.cn"):
        try:
            with urllib.request.urlopen(f"https://{host}/Downloads/{stem}.zip", timeout=30) as response:
                raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                continue
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                info = z.getinfo(f"{stem}/V1mid{V1MID[name]}_V1.00.bin")
                if info.file_size > 1_000_000:
                    continue
                data = z.read(info)
                if build.sha(data) == digest:
                    return data
        except (OSError, KeyError, zipfile.BadZipFile):
            continue
    raise ValueError(f"No matching vendor image for {name}")


def cached_members(z, hashes):
    """Resolve the former device filenames only within the same target directory."""
    members = {}
    by_folder = {Path(n).parent: n for n in hashes if n.startswith("devices/")}
    for member in z.namelist():
        path = Path(member)
        name = member if member in hashes else by_folder.get(path.parent)
        if (not name or name in members or path.as_posix() != member
                or path.suffix != Path(name).suffix):
            raise ValueError("CI cache and registry differ")
        # Only the registered name is ever written. The caller authenticates
        # the content against its pinned SHA-256 before writing.
        members[name] = member
    return members


def run(action, inputs, cache, *, fetch_v1mid=False):
    cipher = AESGCM(bytes.fromhex(os.environ.pop("FIRMWARE_CACHE_KEY")))
    build.configure(Path(__file__).resolve().parents[1])
    hashes = build.expected()
    if any(Path(name).is_absolute() or ".." in Path(name).parts or "\\" in name for name in hashes):
        raise ValueError("Invalid input path")
    if action == "seal":
        build.check_inputs(inputs, hashes)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for name, digest in sorted(hashes.items()):
                data = (inputs / name).read_bytes()
                if build.sha(data) != digest:
                    raise ValueError("Input changed during staging")
                z.writestr(name, data)
        nonce = secrets.token_bytes(12)
        with cache.open("xb") as stream:
            stream.write(nonce + cipher.encrypt(nonce, buf.getvalue(), CONTEXT))
    else:
        raw = cache.read_bytes()
        buf = io.BytesIO(cipher.decrypt(raw[:12], raw[12:], CONTEXT))
        if inputs.exists() or inputs.is_symlink():
            raise FileExistsError(inputs)
        # Failed validation must not leave a partial plaintext input directory.
        with tempfile.TemporaryDirectory(dir=inputs.parent) as tmp:
            stage = Path(tmp) / "verified"
            stage.mkdir(mode=0o700)
            with zipfile.ZipFile(buf) as z:
                members = cached_members(z, hashes)
                missing = set(hashes) - members.keys()
                if missing and not (fetch_v1mid and missing <= V1MID.keys()):
                    raise ValueError("CI cache and registry differ")
                for name, digest in hashes.items():
                    data = vendor_image(name, digest) if name in missing else z.read(members[name])
                    if build.sha(data) != digest:
                        raise ValueError("Input digest mismatch")
                    path = stage / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("xb") as stream:
                        stream.write(data)
            build.check_inputs(stage, hashes)
            stage.rename(inputs)
    print(f"{action}: {len(hashes)} verified inputs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["seal", "restore"])
    parser.add_argument("inputs", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--fetch-v1mid", action="store_true",
                        help="Allow missing V1mid C/S/F/O inputs to come from the vendor during restore")
    args = parser.parse_args()
    run(args.action, args.inputs, args.cache, fetch_v1mid=args.fetch_v1mid)
