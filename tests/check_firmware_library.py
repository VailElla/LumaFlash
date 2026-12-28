"""Compare two reviewed public releases offline, using a disposable test certificate only."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
from unittest.mock import patch

from check_packaged_updates import fixture_key, ROOT
from scripts import package_firmware_library as package
from flasher import app_release, engine, firmware_library as lib, library_updates as updates


def run(base, folder):
    folder.mkdir(parents=True)
    previous, pin = package.reviewed(base)
    current = lib.Embedded()
    current.verify_all(personalize=True)
    (folder / "base.json").write_text(json.dumps(pin), encoding="utf8")
    shutil.copyfile(base, folder / "base.zip")
    with tempfile.TemporaryDirectory() as tmp:
        store, password, fingerprint = fixture_key(Path(tmp))
        args = ["library", "sign", "--base", str(base), "--folder", str(folder / "release"),
                "--keystore", str(store), "--alias", "test"]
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
    tag = updates.PREFIX + version
    index = [{"draft": False, "prerelease": False, "tag_name": tag, "assets": [{"name": updates.MANIFEST}]}]
    files = {updates.DOWNLOAD + tag + "/" + p.name: p for p in release.iterdir()}
    paths = []

    def fetch(url, limit):
        paths.append(url)
        data = json.dumps(index).encode() if url == app_release.INDEX else files[url].read_bytes()
        assert len(data) <= limit
        return data

    with patch.object(app_release, "SIGNER", fingerprint), tempfile.TemporaryDirectory() as tmp, \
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
        with patch.object(fw_official_feed, "library", return_value=restarted), \
                patch.object(guide, "cache_dir", return_value=cache):
            for (name, panel), row in current.catalog.images.items():
                fw, label, offline = guide.prepare(dict(id=name, panel=panel, mode="full", pairingKey="A17C"))
                assert offline and version in label and fw.raw_bytes == current.select(name, panel, "A17C").raw_bytes
                result = engine.flash_firmware(fw, guide.rehearsal(fw), dry_run=True,
                                               expected_g3_v2=row["container"])
                assert result["dry_run"] and result["bytes_written"] == fw.payload_size
                changed += previous.catalog.images[name, panel]["sha256"] != row["sha256"]
        assert len(list(cache.glob("*.fw"))) == changed
        print("Validated", len(current.catalog.images), "offline rehearsals,", changed,
              "changed images,", app.status()["size"], "bytes transferred plus signature")
    print("Use LUMAFLASH_LIBRARY_TEST=" + str(folder.resolve()) + " for the Android replay")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    run(args.base, args.output)
