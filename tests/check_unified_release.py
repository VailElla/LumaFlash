"""Offline release rehearsal with real snapshot bytes and disposable signed app fixtures."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from flasher import app_payload, app_release, firmware_library, library_updates, online, release_contract as c
from scripts import package_app_updates, package_firmware_library, preview_unified_release as preview
from scripts import stage_unified_release as staging, unified_release_workflow as workflow


def main(snapshot, seed):
    full = snapshot / "full/assets"
    manifest = (full / "manifest.json").read_bytes()
    doc = json.loads(manifest)
    short = doc["version"]
    version = c.normalized(short)
    changes = snapshot / "legacy" / short
    secret = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = secret.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

    def signed(data, domain):
        signature = secret.sign(domain + data, padding.PKCS1v15(), hashes.SHA256())
        return json.dumps({key: base64.b64encode(value).decode("ascii") for key, value in
                           (("key", public), ("signed", data), ("signature", signature))}).encode()

    with tempfile.TemporaryDirectory() as temp, patch.object(app_release, "SIGNER", hashlib.sha256(public).hexdigest()):
        root = Path(temp)
        app, receipts, staged = root / "app", root / "receipts", root / "staged"
        app.mkdir()
        receipts.mkdir()
        for target in ("Windows-x64.exe", "macOS-arm64.zip", "macOS-arm64.dmg", "Android.apk"):
            header = b"MZ" if target.endswith(".exe") else b"PK"
            (app / f"LumaFlash-{version}-{target}").write_bytes(header + b" non-installable test fixture " + target.encode())
        (app / "NOTICES.txt").write_text("Offline tests only")
        payload = package_app_updates.metadata(app, version, False)
        (app / c.APP_MANIFEST).write_bytes(signed(payload, app_release.DOMAIN))
        (app / "SHA256SUMS").write_bytes(staging.sumfile({p.name: staging.digest(p) for p in app.iterdir()}))
        folders = {"app": app, "full": full, "patch": changes}
        if seed:
            library = root / "library"
            library.mkdir()
            folders["library"] = library
            base = firmware_library.Embedded()
            path = full / firmware_library.filename(short)
            current = firmware_library.Embedded(path, dict(version=short, size=path.stat().st_size,
                sha256=staging.digest(path), manifest=firmware_library.sha(manifest)))
            body = package_firmware_library.build(current, [base], library)
            envelope = signed(body, library_updates.DOMAIN)
            (library / c.LIBRARY_MANIFEST).write_bytes(envelope)
            release = library_updates.verify(envelope, short)
            delta = (library / library_updates.delta_name(short, base.catalog.digest)).read_bytes()
            migrated = library_updates.reconstruct(base, release, delta, lambda *_: None)
            assert migrated.raw == manifest and len(migrated.images) == doc["count"]
            print(f"Library migration {len(base.catalog.images)} -> {len(migrated.images)} verified")
        scope = workflow.scope(version, doc["commit"], doc["commit"], "offline", "archive", seed)
        for role in workflow.lanes(seed):
            workflow.collect(scope, role, folders[workflow.CHANNEL[role]], receipts / role)
        result = workflow.assemble(scope, None, None, receipts, staged)
        assert not result["published"] and result["decision"] == "blocked-no-verified-bridge"
        fixture = preview.Fixture(staged)
        for platform in workflow.PLATFORMS:
            entry, = app_release.candidate_releases(fixture.index, "2000.1.1", platform)
            envelope = fixture.fetch(entry.url(c.APP_MANIFEST), app_release.MANIFEST_LIMIT)
            asset = app_release.verify(envelope, version)[platform]
            app_payload.checked(fixture.fetch(entry.url(asset.name), asset.size), asset)
        client = online.OnlineFirmware(root / "cache")
        client.fetch = lambda url, limit: fixture.index if url == c.INDEX else fixture.fetch(url, limit)
        images, patches = client.catalog(online.DEFAULT_SOURCE), client.patch_catalog()
        assert client.official_catalog() == images
        assert len(images["targets"]) == len(patches["targets"]) == doc["count"]
        assert all("linked" not in row and "lumasync" not in row for catalog in (images, patches)
                   for row in catalog["targets"])
        for row in images["targets"]:
            if row["id"].startswith("x3pro"):
                fw = client.load(images["source"], row["id"], row["sha256"], official=True)
                assert fw.sha256 == row["sha256"]
        def offline(url, limit):
            raise OSError("offline")

        client.fetch = offline
        assert client.official_catalog() == dict(images, offline=True)
        assert client.patch_catalog() == dict(patches, offline=True)
        print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("--seed", action="store_true", help="Also exercise the pinned offline library migration")
    args = cli.parse_args()
    main(args.snapshot, args.seed)
