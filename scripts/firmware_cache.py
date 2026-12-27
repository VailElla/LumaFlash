#!/usr/bin/env python3
"""Seal only declared inputs, or restore an authenticated CI cache outside the checkout."""
import argparse
import io
import os
from pathlib import Path
import secrets
import tempfile
import zipfile

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from firmware import build

CONTEXT = b"LumaFlash CI inputs 1"


def run(action, inputs, cache):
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
                if sorted(z.namelist()) != sorted(hashes):
                    raise ValueError("CI cache and registry differ")
                for name, digest in hashes.items():
                    data = z.read(name)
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
    args = parser.parse_args()
    run(args.action, args.inputs, args.cache)
