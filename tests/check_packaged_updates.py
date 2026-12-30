"""Exercise a fixture or a signed public release in a private slot, without USB or a UI."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, pkcs12

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "keypatch")]
from flasher import app_release, app_updates, firmware_library, library_updates, release_contract as contract
from scripts import package_app_updates
from scripts.build_flasher_exe import DESKTOP_VERSION


def published_asset(version, target):
    app_release.version_key(version)
    tag = (contract.PREFIX if contract.version_key(version) >= contract.version_key(contract.FIRST_UNIFIED)
           else "apps-") + version
    root = contract.DOWNLOAD + tag + "/"
    url = root + app_release.MANIFEST
    signed = app_release.get(url, app_release.MANIFEST_LIMIT)
    asset = app_release.verify(signed, version)[target]
    return asset, signed, root + asset.name


def published_catalog(version):
    """Obtain expected image and custom KEY digests independently of the installed client."""
    app_release.version_key(version)
    base = firmware_library.Embedded().catalog
    url = f"{library_updates.DOWNLOAD}{library_updates.PREFIX}{version}/{library_updates.MANIFEST}"
    full = f"{library_updates.DOWNLOAD}fw-{version}/manifest.json"
    if contract.version_key(version) >= contract.version_key(contract.FIRST_UNIFIED):
        root = contract.DOWNLOAD + contract.PREFIX + contract.published_version(version) + "/"
        url, full = root + contract.LIBRARY_MANIFEST, root + contract.FULL_MANIFEST
    meta = library_updates.verify(app_release.get(url, app_release.MANIFEST_LIMIT), version)
    assert base.digest in meta["deltas"] and app_release.version_key(version) > app_release.version_key(base.version)
    raw = app_release.get(full, firmware_library.MAX_CATALOG)
    return firmware_library.Catalog.parse(raw, version, meta["manifest"], base)


def fixture_key(folder):
    store = folder / "test.p12"
    password = secrets.token_hex(24)
    subprocess.run(["keytool", "-genkeypair", "-keyalg", "RSA", "-keysize", "2048", "-alias", "test",
                    "-validity", "1", "-dname", "CN=OfflineUpdateTest", "-storetype", "PKCS12",
                    "-keystore", str(store), "-storepass:env", "LUMAFLASH_STORE_PASSWORD"],
                   check=True, env=dict(os.environ, LUMAFLASH_STORE_PASSWORD=password))
    _, cert, _ = pkcs12.load_key_and_certificates(store.read_bytes(), password.encode())
    spki = cert.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return store, password, hashlib.sha256(spki).hexdigest()


def client(port):
    origin = f"http://127.0.0.1:{port}"

    def request(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(origin + path, data=data, headers={
            "Content-Type": "application/json", "Origin": origin, "X-LumaFlash-App": "update"})
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)

    return request


def check_online(request, topic, timeout):
    """One bounded retry for shared runner quotas, through the unmodified installed client."""
    for attempt in range(2):
        info = request(topic + "/check", {})
        end = time.monotonic() + timeout
        while info["state"] in {"idle", "checking", "downloading", "verifying"} and time.monotonic() < end:
            time.sleep(.25)
            info = request(topic)
        retry = info.get("retrySeconds", 0)
        if attempt or info["state"] not in {"limited", "failed"} or not 0 < retry <= 600:
            return info
        print("Waiting for the advertised rate limit before a single retry", retry, flush=True)
        time.sleep(retry + 1)


def download_application(port, previous):
    """The previous published program, including its own trust root, must do the download."""
    info = check_online(client(port), "/api/app/update", 150)
    assert info["current"] == previous and info["state"] == "ready" and not info["hot"], info
    assert info["version"] == DESKTOP_VERSION, info
    print("Previous published application staged the new native package", info)


def replay_library(port, *, stage=None, activate=None):
    """Cold, offline selection and dry-run through the installed client's actual API."""
    origin = f"http://127.0.0.1:{port}"
    request = client(port)
    info = request("/api/library")
    if not firmware_library.embedded_path().is_file():
        assert not info["enabled"] and not stage and not activate
        return
    spec = firmware_library.pin()
    assert info["current"] == spec["version"]
    if stage:
        info = check_online(request, "/api/library", 90)
        assert info["state"] == "ready" and info["version"] == stage and info["current"] == spec["version"], info
        print("Downloaded verified public data before restart", info)
        return
    seed = firmware_library.Embedded()
    if activate:
        assert info["state"] == "ready" and info["version"] == activate.version, info
        info = request("/api/library/activate", {})
        assert info["current"] == activate.version
        rows = list(activate.targets.values())
        single = activate.single
        print("Activated public library after offline restart", activate.version)
    else:
        assert info["state"] == "idle"
        rows = list(seed.catalog.targets.values())
        single = seed.catalog.single
    with urllib.request.urlopen(origin + "/api/library/source", timeout=15) as response:
        firmware_library.checked(response.read(), spec["sourceSha256"], spec["sourceSize"])
    catalog = request("/api/guide/models")
    supported = {r["id"] for r in catalog["models"]}
    targets = {r["id"] for r in rows}
    assert targets <= supported
    # The shared edition is selectable, but does not add a physical target or seed image.
    if single:
        assert single["id"] == catalog["v100Single"]["id"] and single["id"] not in supported
        targets.add(single["id"])
    assert targets == set(catalog["libraryTargets"])
    assert {"v1midf", "v1midn", "v1mids"} <= set(catalog["libraryTargets"])
    if {"v1midc", "v1mido"} & set(catalog["libraryTargets"]):
        assert {"v1midc", "v1mido"} <= set(catalog["libraryTargets"])
    count = 0
    for row in rows + ([single] if single else []):
        for panel in (False, True) if "linked" in row else (False,):
            entry = row["linked"] if panel else row
            name = row["id"]
            body = dict(id=name, mode="full", panel=panel)
            normal = request("/api/guide/prepare", body)
            # Older pinned archives contain a different source pairing.
            # The application must return the selected D789 image, not the seed bytes.
            expected = entry["sha256"] if activate else seed.select(name, panel).sha256
            assert normal["offline"] and normal["digest"] == expected, name
            prepared = request("/api/guide/prepare", dict(body, pairingKey="2867"))
            assert prepared["offline"] and prepared["digest"] == entry["pairing_plan"]["test_sha256"], name
            result = request("/api/guide/rehearse", dict(id=name, token=prepared["token"]))
            assert result["simulated"]
            for _ in range(100):
                job = request("/api/flasher/status/" + result["job"])["job"]
                if job["status"] == "done":
                    break
                assert job["status"] not in ("error", "cancelled"), (name, job["error"])
                time.sleep(.02)
            assert job["status"] == "done" and job["result"]["dry_run"], name
            count += 1
    assert info["images"] == len(rows) + sum("linked" in row for row in rows)
    assert count == info["images"] + bool(single)
    print("Offline packaged selector, custom KEY and rehearsal verified for", count, "images")


def smoke(app, home, *, stage=None, activate=None, upgrade_from=None):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    popen = subprocess.Popen
    children = []

    def record(args, **kwargs):
        proc = popen(args, **kwargs)
        if "--no-open" in args:
            children.append(proc)
        return proc

    try:
        online = stage or upgrade_from
        proxy = (os.getenv("https_proxy") or os.getenv("HTTPS_PROXY", "")) if online else "http://127.0.0.1:1"
        with patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home),
                        LUMAFLASH_CACHE_DIR=str(home / "empty-cache"), HTTPS_PROXY=proxy, https_proxy=proxy,
                        GODOX_DATA_DIR=str(home / "data")), patch.object(subprocess, "Popen", record):
            assert app.boot(["--no-open", "--port", str(port)])
        assert len(children) == 1
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/app/update", timeout=2) as response:
                    status = json.load(response)
                break
            except OSError:
                if children[0].poll() is not None:
                    raise
                time.sleep(.2)
        else:
            raise TimeoutError("The packaged app did not start")
        assert status["enabled"] and status["current"] == (upgrade_from or DESKTOP_VERSION) and status["state"] == "idle"
        if upgrade_from:
            download_application(port, upgrade_from)
            return
        # Both TTL option screens, the update control and the original artwork must match.
        for path, resource in (("/advanced", "index.html"), ("/static/practice.js", "practice.js"),
                               ("/static/app_updates.js", "app_updates.js"), ("/favicon.svg", "favicon.svg"),
                               ("/static/lights.svg", "lights.svg")):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
                assert response.read() == (ROOT / "studio/static" / resource).read_bytes(), resource
        from studio import artwork
        for name in artwork.WEB:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/{name}", timeout=5) as response:
                assert response.read() == artwork.web_icon(name), name
        print("Validated headless handoff and packaged UI:", status)
        replay_library(port, stage=stage, activate=activate)
    finally:
        for proc in children:
            if proc.poll() is None:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=True)
                else:
                    proc.terminate()
                proc.wait(timeout=15)


def run(tmp):
    target = app_updates.platform_name()
    assert target, "Unsupported runner architecture"
    if sys.platform == "darwin":
        source = ROOT / "dist" / f"LumaFlash-macOS-{platform.machine().lower()}.zip"
    else:
        source = ROOT / "dist" / ("LumaFlash.exe" if sys.platform == "win32" else "LumaFlash")
    folder = tmp / "release"
    folder.mkdir()
    name = app_release.Asset(DESKTOP_VERSION, target, 0, "").name
    shutil.copyfile(source, folder / name)
    store, password, pin = fixture_key(tmp)
    args = ["package_app_updates", "sign", DESKTOP_VERSION, str(folder), "--studio",
            "--keystore", str(store), "--alias", "test"]
    # Patch only this Python test process. The executable retains its release pin.
    with patch.object(app_release, "SIGNER", pin), patch.object(sys, "argv", args), \
            patch.dict(os.environ, LUMAFLASH_STORE_PASSWORD=password, LUMAFLASH_KEY_PASSWORD=password):
        package_app_updates.main()
    envelope = (folder / app_release.MANIFEST).read_bytes()
    try:
        app_release.verify(envelope)
    except ValueError:
        pass
    else:
        raise AssertionError("Production trust must reject the fixture signer")

    index = [{"draft": False, "prerelease": False, "tag_name": "apps-" + DESKTOP_VERSION,
              "assets": [{"name": file.name} for file in folder.iterdir()]}]
    files = {app_release.DOWNLOAD + DESKTOP_VERSION + "/" + file.name: file for file in folder.iterdir()}

    def fetch(url, limit):
        data = json.dumps(index).encode() if url == app_release.INDEX else files[url].read_bytes()
        assert len(data) <= limit
        return data

    with patch.object(app_release, "SIGNER", pin), patch.object(app_release, "get", fetch):
        home = tmp / "home"
        with patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home)):
            app = app_updates.Updates(app_updates._root(target), target, "2020.01.01", "0" * 64)
        app._run()
        assert app.status()["state"] == "ready" and not app.status()["hot"]
        smoke(app, home)
        (app.root / (target + ".json")).write_bytes(envelope[:-1] + b"!")
        assert not app.boot(["--no-open"]), "Refuse a modified cached manifest"
        print("Verified signed release and fallback for", target)


def run_published(tmp, previous):
    """Manual post-release check. Keep the compiled-in trust root and use fresh public assets."""
    assert app_release.version_key(previous) < app_release.version_key(DESKTOP_VERSION)
    target = app_updates.platform_name()
    asset, signed, url = published_asset(DESKTOP_VERSION, target)
    home = tmp / "home"
    with patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home)):
        app = app_updates.Updates(app_updates._root(target), target, previous, "0" * 64)
    version = os.getenv("LUMAFLASH_TEST_PUBLISHED_LIBRARY")
    if version:
        # An older application release may still have a compatible data feed.
        # Exercise that release directly, independent of later app releases.
        assert app._prepare(asset, signed, url=url) == asset
    else:
        old, manifest, old_url = published_asset(previous, target)
        installer = app_updates.Updates(app.root, target, "2000.01.01", "0" * 64)
        assert installer._prepare(old, manifest, url=old_url) == old
        if (contract.version_key(previous) <= contract.version_key(contract.FIRST_UNIFIED)
                < contract.version_key(DESKTOP_VERSION)):
            # The old installer's inventory requires retired names. Verify the one-time
            # direct upgrade, preserving its signed slot for rollback.
            assert app._prepare(asset, signed, url=url) == asset
            print("Verified direct migration from the historical inventory", previous)
        else:
            smoke(installer, home, upgrade_from=previous)
        assert app._pointer(target).read_bytes() == signed
        assert app._pointer(target, previous=True).read_bytes() == manifest
    smoke(app, home)
    print("Verified public download, signature and launch", asset.name, asset.sha256)
    if version:
        expected = published_catalog(version)
        smoke(app, home, stage=version)
        smoke(app, home, activate=expected)


if __name__ == "__main__":
    work = Path(tempfile.mkdtemp())
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--published":
            run_published(work, contract.published_version(sys.argv[2]))
        elif len(sys.argv) == 1:
            run(work)
        else:
            raise SystemExit("Expected [--published PREVIOUS_VERSION]")
    finally:
        # A Windows one-file bootloader can retain its image mapping briefly
        # after taskkill reports the process tree terminated. Still require a
        # clean workspace and propagate persistent locks or unrelated errors.
        for attempt in range(51):
            try:
                shutil.rmtree(work)
                break
            except PermissionError:
                if sys.platform != "win32" or attempt == 50:
                    raise
                time.sleep(.2)
