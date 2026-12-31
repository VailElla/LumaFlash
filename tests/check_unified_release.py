"""Offline release rehearsal with real snapshot bytes and disposable signed app fixtures."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from flasher import app_payload, app_release, firmware_library, library_updates, online, release_contract as c, v100_catalog
from scripts import package_app_updates, package_firmware_library, preview_unified_release as preview, public_release
from scripts import stage_unified_release as staging, unified_release_workflow as workflow


def main(snapshot, seed, inputs=None, check_apps=False):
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
        scope = workflow.scope(version, doc["commit"], doc["commit"], "offline", "same-run", seed)
        for role in workflow.lanes(seed):
            workflow.collect(scope, role, folders[workflow.CHANNEL[role]], receipts / role)
        result = workflow.assemble(scope, None, None, receipts, staged)
        assert not result["published"] and result["decision"] == "assembly-verified"
        fixture = preview.Fixture(staged)
        if check_apps:
            from scripts import prepare_release_apps as apps

            # A candidate shared this version string but its image hashes differ.
            # Only the published brand files should be identified as this release.
            previous = json.loads(apps.package.git("show", "refs/tags/release-2026.12.30.1:scripts/firmware/release.json"))
            assert previous["version"] == "2026.12.30.1"
            assert v100_catalog.image.PREVIOUS == {
                key: previous["targets"][key]["sha256"] for key in v100_catalog.image.MODELS
            }, "V100 recovery files must match the published release"

            before, after = root / "before", root / "after"
            apps.prepare(snapshot, before)
            # Simulate a tag on the tested commit and a later, documentation-only main.
            git = apps.package.git

            def advanced_main(*args, **kwargs):
                tag = f"refs/tags/{result['tag']}^{{commit}}"
                if args in (("rev-parse", "--verify", tag), ("rev-parse", tag)):
                    return result["source"].encode()
                if args == ("rev-parse", "HEAD"):
                    return b"f" * 40
                return git(*args, **kwargs)

            # Only replace tag resolution and HEAD in the replay entry point. The
            # archive verifier still checks this unpublished rebuild with real Git.
            with patch.object(apps, "package", wraps=apps.package) as package, \
                    patch.object(apps.app_release, "get", fixture.fetch):
                package.git.side_effect = advanced_main
                apps.published(after, result["tag"], result["source"])
            for name in ("changes", "studio", "android_flasher"):
                assert apps.publisher.hashes(before / name) == apps.publisher.hashes(after / name), name
            print("Application inputs match before and after simulated publication")
        if seed:
            updates = library_updates.Updates(root / "updates", base, fetch=fixture.fetch)
            ready = updates._download()
            assert ready and ready.catalog.raw == manifest
            assert set(ready.catalog.images) == {(row["id"], False) for row in doc["targets"]}
            for digest in current.by_digest:
                assert ready.image(digest) == current.image(digest)
            if single := doc.get(v100_catalog.FIELD):
                for key in ("D789", "2867"):
                    assert ready.select(single["id"], key=key).raw_bytes == current.select(single["id"], key=key).raw_bytes
            print(f"Library migration {len(base.catalog.images)} -> {len(ready.catalog.images)} verified")
        for platform in workflow.PLATFORMS:
            entry, = app_release.candidate_releases(fixture.index, "2000.1.1", platform)
            envelope = fixture.fetch(entry.url(c.APP_MANIFEST), app_release.MANIFEST_LIMIT)
            asset = app_release.verify(envelope, version)[platform]
            app_payload.checked(fixture.fetch(entry.url(asset.name), asset.size), asset)
        client = online.OnlineFirmware(root / "cache")
        client.fetch = fixture.fetch
        images, patches = client.catalog(online.DEFAULT_SOURCE), client.patch_catalog()
        assert client.official_catalog() == images
        entries = list(doc["targets"])
        if single := doc.get(v100_catalog.FIELD):
            entries.append(single)
        assert len(images["targets"]) == len(patches["targets"]) == len(entries)
        assert {row["id"] for row in images["targets"]} == {row["id"] for row in entries}
        assert all("linked" not in row and "lumasync" not in row for catalog in (images, patches)
                   for row in catalog["targets"])
        if c.version_key(version) > c.version_key(c.FIRST_UNIFIED):
            assert not any(c.private_check(p.name) or "-" + c.normalized(version, short=False) in p.name
                           for p in staged.iterdir())
        if inputs:
            from firmware.build import expected

            directory = root / short
            directory.mkdir()
            for name in c.required(version)["patch"]:
                shutil.copyfile(staged / name, directory / name)
            if not (directory / "Patches-SHA256SUMS").exists():
                shutil.copyfile(staged / "SHA256SUMS", directory / "SHA256SUMS")
            public_release.verify(directory, inputs)
            paths = {sha: name for name, sha in expected().items()}
        changes_by_id = {row["id"]: row for row in patches["targets"]}
        for row in entries:
            target = row["id"]
            fw = client.load(images["source"], target, row["sha256"], official=True)
            assert fw.raw_bytes == (snapshot / "full/tree" / row["path"]).read_bytes(), target
            change = changes_by_id[target]
            assert fw.sha256 == change["sha256"], target
            if inputs:
                reference = changes_by_id[v100_catalog.REFERENCE] if row is single else change
                source, _ = public_release.base_file(reference, inputs, paths)
                rebuilt = client.load(patches["source"], target, change["sha256"], base=source.read_bytes())
                assert rebuilt.raw_bytes == fw.raw_bytes, target
                if row is single:
                    output = root / "contact.bin"
                    public_release.apply_one(directory / f"LumaFlash-{short}.zip", target, source, output)
                    assert output.read_bytes() == fw.raw_bytes
        print(f"Verified {len(entries)} full downloads and matching patch digests"
              + (" with CLI and client reconstruction" if inputs else ""))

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
    cli.add_argument("--inputs", type=Path, help="Verify staged CLI and client patches against local inputs")
    cli.add_argument("--check-apps", action="store_true", help="Compare build pins for the current HEAD snapshot")
    args = cli.parse_args()
    main(args.snapshot, args.seed, args.inputs, args.check_apps)
