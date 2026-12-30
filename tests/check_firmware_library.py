"""Replay a compatible pair offline, then install the app's seed over the same cache."""
from __future__ import annotations

import argparse
import gc
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
from unittest.mock import patch
import zipfile

from check_packaged_updates import fixture_key, ROOT
from scripts import package_firmware_library as package
from flasher import app_release, engine, firmware_library as lib, library_updates as updates, release_contract as contract
from flasher.file_lock import slot_lock

# The first release with a new hardware roster has no compatible predecessor.
# Keep the real 49-image replay independent of the seed packaged by today's app.
HISTORY = (
    ("26.12.28", "7bd89db9628e918fee99dfcd27778a07a64c7ad2e0c281e570f10d6c89ad30ff"),
    ("26.12.28.1", "2fe078247b7532306b812d6c1fb206aec716df2d0a61755cbc64beae83ce25cb"),
)


def historical_pair(scratch):
    paths = []
    for version, digest in HISTORY:
        name = lib.filename(version)
        path = ROOT / "changes" / name
        if path.is_file():
            lib.checked(lib.read(path, lib.MAX_PACKAGE), digest)
        else:
            path = scratch / name
            data = app_release.get(f"{updates.DOWNLOAD}fw-{version}/{name}", lib.MAX_PACKAGE)
            path.write_bytes(lib.checked(data, digest))
        paths.append(path)
    return paths


def write_default_digests(bundle, folder):
    """Share independent desktop output hashes with the native Android replay."""
    expected = {image["sha256"]: bundle.select(name, panel).sha256
                for (name, panel), image in bundle.catalog.images.items()}
    assert len(expected) == len(bundle.catalog.images)
    (folder / (bundle.catalog.digest + ".defaults.json")).write_text(
        json.dumps(expected, sort_keys=True), encoding="utf8")


def verify_installation(cache, old, folder):
    installed = lib.Embedded()
    installed.verify_all(personalize=True)
    write_default_digests(installed, folder)
    commit = json.loads(installed.catalog.raw)["commit"]
    paths = package.git("ls-tree", "--name-only", "--full-tree", "-rz", commit).decode().rstrip("\0").split("\0")
    with zipfile.ZipFile(lib.source_path()) as source:
        assert source.read("SOURCE_COMMIT.txt").decode().strip() == commit
        assert sorted(source.namelist()) == sorted([*paths, "SOURCE_COMMIT.txt"])
        assert source.testzip() is None
    print("Verified complete project source for the bundled firmware:", commit, len(paths), "files")
    if old.catalog.images.keys() != installed.catalog.images.keys():
        try:
            package.delta(old, installed)
        except lib.UpgradeRequired:
            pass
        else:
            raise AssertionError("Hardware changes require a full app upgrade")
    client = updates.Updates(cache, installed)
    assert client.active is installed and client.status()["state"] == "idle"
    (folder / "installed.json").write_text(json.dumps(lib.pin()), encoding="utf8")
    shutil.copyfile(lib.embedded_path(), folder / "installed.zip")
    print("Verified fresh application seed after update over old cache:", len(installed.catalog.images))


def reject_modified_release(current, folder, *, historical):
    """A checksum over attacker-selected members is insufficient when rotating a pin."""
    for extra in (True, False):
        changed = folder / lib.filename(current.catalog.version)
        with zipfile.ZipFile(changed, "w") as archive:
            hashes = {}
            for item in current.archive.infolist():
                if item.filename == "SHA256SUMS":
                    continue
                data = current.archive.read(item)
                if not extra and item.filename == "manifest.json":
                    doc = json.loads(data)
                    doc["targets"][0].update(model="AD200 Pro", board="Z02")
                    data = json.dumps(doc).encode()
                hashes[item.filename] = lib.sha(data)
                package.add(archive, item.filename, data, compress=True)
            if extra:
                hashes["stray.bin"] = lib.sha(b"not an allowed member")
                package.add(archive, "stray.bin", b"not an allowed member")
            package.add(archive, "SHA256SUMS", package.release_archive.checksums(hashes))
        try:
            package.reviewed(changed)
        except ValueError as error:
            if historical:
                assert "published tag" in str(error)
            else:
                expected = "Unexpected publication tree" if extra else "Target differs from Studio:"
                assert str(error).startswith(expected), str(error)
        else:
            raise AssertionError("Accepted an altered package")


def run(base, folder, current_path, *, install=False):
    folder.mkdir(parents=True)
    # A later change to the download instructions must not reject an older,
    # tag-verified package or silently replace its README. A current HEAD
    # build must still be checked against its own README generator.
    with patch("full_release.readme", side_effect=AssertionError("Used the current README template")):
        previous, pin = package.reviewed(base)
    current = package.reviewed(current_path)[0]
    historical = any("linked" in row for row in json.loads(current.catalog.raw)["targets"])
    current.verify_all(personalize=True)
    write_default_digests(current, folder)
    (folder / "base.json").write_text(json.dumps(pin), encoding="utf8")
    shutil.copyfile(base, folder / "base.zip")
    with tempfile.TemporaryDirectory() as tmp:
        reject_modified_release(current, Path(tmp), historical=historical)
        store, password, fingerprint = fixture_key(Path(tmp))
        args = ["library", "sign", "--base", str(base), "--current", str(current_path),
                "--folder", str(folder / "release"), "--keystore", str(store), "--alias", "test"]
        with patch.object(app_release, "SIGNER", fingerprint), patch.object(sys, "argv", args), \
                patch.dict(os.environ, LUMAFLASH_STORE_PASSWORD=password, LUMAFLASH_KEY_PASSWORD=password):
            package.main()

    release = folder / "release"
    envelope = (release / updates.MANIFEST).read_bytes()
    try:
        updates.verify(envelope)
    except ValueError:
        pass
    else:
        raise AssertionError("A fixture signer must never be accepted in production")
    version = current.catalog.version
    if historical:
        tag, names = updates.PREFIX + version, {updates.MANIFEST}
    else:
        tag = contract.PREFIX + contract.published_version(version)
        names = {contract.DESCRIPTOR, "SHA256SUMS", *(p.name for p in release.iterdir())}
        for role in ("app", "full", "patch"):
            names.update(contract.required(version)[role])
    index = [{"draft": False, "prerelease": False, "tag_name": tag, "assets": [{"name": n} for n in sorted(names)]}]
    files = {updates.DOWNLOAD + tag + "/" + p.name: p for p in release.iterdir()}
    paths = []

    def fetch(url, limit):
        paths.append(url)
        data = json.dumps(index).encode() if url == app_release.INDEX else files[url].read_bytes()
        assert len(data) <= limit
        return data

    with patch.object(app_release, "SIGNER", fingerprint), tempfile.TemporaryDirectory() as tmp, \
            patch.dict(os.environ, LOCALAPPDATA=tmp), \
            patch.object(socket, "create_connection", side_effect=AssertionError("Unexpected network")), \
            patch.object(engine, "open_device_transport", side_effect=AssertionError("Unexpected USB")):
        cache = Path(tmp)
        app = updates.Updates(cache, previous, fetch)
        app._run()
        assert app.status()["state"] == "ready" and len(paths) == 3
        assert app.active is previous
        app.activate(engine.FlasherManager())
        assert app.active.catalog.digest == current.catalog.digest
        restarted = updates.Updates(cache, previous, fetch)
        assert restarted.active.catalog.digest == current.catalog.digest
        sys.path.insert(0, str(ROOT / "studio"))
        import guide
        import fw_official_feed
        changed = 0
        with patch.object(fw_official_feed, "library", new=lambda client=restarted: client), \
                patch.object(guide, "cache_dir", return_value=cache):
            for (name, panel), row in current.catalog.images.items():
                request = dict(id=name, panel=panel, mode="full", pairingKey="A17C")
                if "linked" in current.catalog.targets[name]:
                    # These historical variants are available only through explicit archive selection.
                    try:
                        guide.prepare(request)
                    except ValueError as exc:
                        assert "标准固件库" in str(exc)
                    else:
                        raise AssertionError("Historical variant appeared in the default guide")
                    fw = restarted.active.select(name, panel, "A17C")
                else:
                    fw, label, offline = guide.prepare(request)
                    assert offline and version in label
                assert fw.raw_bytes == current.select(name, panel, "A17C").raw_bytes
                result = engine.flash_firmware(fw, guide.rehearsal(fw), dry_run=True,
                                               expected_g3_v2=row["container"])
                assert result["dry_run"] and result["bytes_written"] == fw.payload_size
                changed += previous.catalog.images[name, panel]["sha256"] != row["sha256"]
        assert len(list(cache.glob("*.fw"))) == changed
        print("Validated", len(current.catalog.images), "offline rehearsals,", changed,
              "changed images,", app.status()["size"], "bytes transferred plus signature")
        if install:
            assert changed == 49 and len(current.catalog.images) == 130
            verify_installation(cache, current, folder)
        del app, restarted  # Close reader leases before removing the temporary cache on Windows.
        gc.collect()
        for lease in cache.glob(".use-*"):
            with slot_lock(cache, lease.name.removeprefix(".use-"), shared=False):
                pass
    print("Use LUMAFLASH_LIBRARY_TEST=" + str(folder.resolve()) + " for the Android replay")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("base", nargs="?", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--current", type=Path, help="Compatible target archive, defaults to the embedded library")
    cli.add_argument("--download-history", action="store_true",
                     help="Fetch missing pinned test archives and exercise a full application upgrade")
    args = cli.parse_args()
    if args.download_history:
        if args.base or args.current:
            cli.error("--download-history uses its own pinned pair")
        with tempfile.TemporaryDirectory() as tmp:
            base, current = historical_pair(Path(tmp))
            run(base, args.output, current, install=True)
    elif args.base:
        run(args.base, args.output, args.current or lib.embedded_path())
    else:
        cli.error("Supply a base archive or --download-history")
