"""Offline application updater tests. Only ephemeral keys and synthetic devices."""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from flasher import app_payload as payload, app_release as release, app_updates as updates
from flasher.engine import FlasherManager
from scripts.package_app_updates import core_id, studio_archive, verify_files


def sha(data):
    return hashlib.sha256(data).hexdigest()


def row(target, data, core=""):
    info = {"sha256": sha(data), "size": len(data)}
    if target == "Studio":
        info["core"] = core
    return info


def entry(version, *targets):
    names = [release.MANIFEST] + [release.Asset(version, t, 0, "").name for t in targets]
    return {"tag_name": "apps-" + version, "draft": False, "prerelease": False,
            "assets": [{"name": n, "browser_download_url": "https://invalid.example/evil"} for n in names]}


def zip_bytes(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for key, data in files.items():
            archive.writestr(key, data)
    return stream.getvalue()


class AppUpdates(unittest.TestCase):
    current = "2026.12.28.2"
    version = "26.12.28.10"
    target = "Windows-x64"
    core = "c" * 64

    @classmethod
    def setUpClass(cls):
        cls.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.key = cls.private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        cls.ui = studio_archive()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = updates.Updates(self.root, self.target, self.current, self.core)
        self.enterContext(patch.object(release, "SIGNER", sha(self.key)))

    def sign(self, assets, version=None, domain=release.DOMAIN):
        body = json.dumps({"schema": "lumaflash-apps-1", "version": version or self.version,
                           "assets": assets}).encode()
        sig = self.private.sign(domain + body, padding.PKCS1v15(), hashes.SHA256())
        return json.dumps({k: base64.b64encode(value).decode()
                           for k, value in (("key", self.key), ("signed", body), ("signature", sig))}).encode()

    def feed(self, files, *, version=None, core=None, bad=None, app=None):
        version = version or self.version
        envelope = self.sign({t: row(t, data, core or self.core) for t, data in files.items()}, version)
        base = release.DOWNLOAD + version + "/"
        responses = {release.INDEX: json.dumps([entry(version, *files)]).encode(),
                     base + release.MANIFEST: envelope}
        for target, data in files.items():
            responses[release.Asset(version, target, 0, "").url] = bad if bad is not None else data
        with patch.object(release, "get", side_effect=lambda url, limit: responses[url]) as get:
            (app or self.app)._run()
        return [call.args[0] for call in get.call_args_list]

    def test_only_supported_newer_non_preview_application_tag(self):
        items = [entry(self.version, self.target), entry("2026.12.28.9", self.target),
                 entry("2026.12.28.11", "Android"), entry("2027.02.29", self.target),
                 {**entry("2027.01.01", self.target), "draft": True},
                 {**entry("2027.02.01", self.target), "prerelease": True},
                 {**entry("2030.01.01", self.target), "assets": []},
                 {**entry("2030.01.01", self.target), "tag_name": "fw-2030.01.01"}]
        self.assertEqual(release.candidates(json.dumps(items).encode(), self.current, self.target),
                         [self.version, "2026.12.28.9"])
        self.assertEqual(release.candidates(json.dumps(items).encode(), self.version, self.target), [])
        self.assertEqual(release.version_key("26.1.1"), release.version_key("2026.01.01"))
        for bad in ("26.02.29", "26.1.1.01", "2026.12.32", "26.1.1.-1", "26.1.1/evil", "26.1.1\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                release.version_key(bad)

    def test_short_release_takes_priority_over_identical_compatibility_entry(self):
        from flasher import release_contract as contract
        installed, version = "2026.12.30.1", "26.12.31.1"
        names = set().union(*(contract.required(version)[role] for role in ("app", "full", "patch")))
        names.update({contract.DESCRIPTOR, "SHA256SUMS"})
        alias = entry(version, "Windows-x64", "macOS-arm64", "Android")
        unified = {**alias, "tag_name": "release-" + version, "assets": [{"name": n} for n in sorted(names)]}
        for target in ("Windows-x64", "macOS-arm64", "Android"):
            for rows in ([alias, unified], [unified, alias], [alias]):
                listing = json.dumps(rows).encode()
                selected, = release.candidate_releases(listing, installed, target)
                self.assertEqual(selected.tag, ("release-" if unified in rows else "apps-") + version)
                self.assertEqual(release.candidates(listing, "20" + version, target), [])
        self.assertEqual(contract.published_version("26.12.30.1"), installed)

    def test_unified_tag_download_uses_same_signed_native_slot(self):
        from flasher import release_contract as contract
        version = "2026.12.30"
        data = b"MZ" + b"exact application payload"
        asset = release.Asset(version, self.target, len(data), sha(data))
        names = set().union(*(contract.required(version)[role] for role in ("app", "full", "patch")))
        names.update({contract.DESCRIPTOR, "SHA256SUMS"})
        tag = contract.PREFIX + version
        unified = {**entry(version, self.target), "tag_name": tag, "assets": [{"name": n} for n in sorted(names)]}
        index = json.dumps([unified, entry("2026.12.29", self.target)]).encode()
        base = contract.DOWNLOAD + tag + "/"
        signed = self.sign({self.target: row(self.target, data)}, version)
        responses = {release.INDEX: index, base + release.MANIFEST: signed, base + asset.name: data}
        with patch.object(release, "get", side_effect=lambda url, limit: responses[url]) as get:
            self.app._run()
            self.assertEqual([call.args[0] for call in get.call_args_list],
                             [release.INDEX, base + release.MANIFEST, base + asset.name])
        self.assertEqual(self.app.status()["state"], "ready")
        self.assertEqual(self.app.status()["version"], version)
        self.assertEqual(next(self.app._cached(self.target))[0], asset)

    def test_https_exact_hosts_and_bounded_downloads(self):
        good = "https://release-assets.githubusercontent.com/a?token=test"
        self.assertEqual(release._trusted(good), good)
        for bad in ("http://github.com/x", "https://github.com.example/x", "https://github.com:23/x",
                    "https://user@github.com/x", "file:///tmp/x", "https://evil.example@github.com/x",
                    "https://api.github.com/something"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                release._trusted(bad)
        for length, data in ((99, b"a"), (2, b"a"), (None, b"abcd")):
            with patch.object(urllib.request, "build_opener") as opener:
                response = opener.return_value.open.return_value.__enter__.return_value
                response.status, response.length = 200, length
                response.read.return_value = data
                with self.assertRaises(ValueError):
                    release.get(good, 3)

    def test_quota_pause_honors_both_headers_and_does_not_retry_early(self):
        error = urllib.error.HTTPError(release.INDEX, 403, "rate limit", {
            "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "200", "Retry-After": "75"}, None)
        with patch.object(updates.time, "time", return_value=100), \
                patch.object(release, "get", side_effect=error) as get:
            self.app._run()
            self.assertEqual(self.app.status()["state"], "limited")
            self.assertEqual(self.app.status()["retrySeconds"], 101)
            self.app.check()
            self.assertEqual(get.call_count, 1)
        self.assertEqual(release.retry_at(urllib.error.HTTPError(release.INDEX, 403, "", {}, None), 100), 0)
        self.assertEqual(release.retry_at(urllib.error.HTTPError(release.INDEX, 429, "", {}, None), 100), 161)
        self.assertEqual(release.retry_at(urllib.error.HTTPError(
            release.INDEX, 429, "", {"Retry-After": "150"}, None), 100), 251)

    def test_signed_domain_key_tag_schema_and_size(self):
        assets = {self.target: row(self.target, b"MZ")}
        valid = self.sign(assets)
        self.assertEqual(release.verify(valid, self.version)[self.target].size, 2)
        for invalid in (
            self.sign(assets, domain=b""), self.sign(assets, version="26.12.28.11"),
            self.sign({}), self.sign({"../": assets[self.target]}),
            self.sign({self.target: {**assets[self.target], "url": "https://invalid.example"}}),
            self.sign({"Studio": row("Studio", self.ui, "unknown")}),
            self.sign({self.target: {"size": True, "sha256": "a" * 64}}),
            self.sign({self.target: {"size": 200 * release.MIB, "sha256": "a" * 64}}),
            self.sign({self.target: {"size": 1, "sha256": "AA" * 32}}),
            valid.replace(b'"key":', b'"key":"a", "key":'), b"x" * (release.MANIFEST_LIMIT + 1),
            *[json.dumps({**json.loads(valid), name: "AAAA"}).encode()
              for name in ("key", "signed", "signature")],
        ):
            with self.assertRaises(ValueError):
                release.verify(invalid, self.version)
        with patch.object(release, "SIGNER", "0" * 64), self.assertRaises(ValueError):
            release.verify(valid)

    def test_release_builder_and_archive_contract(self):
        envelope = self.sign({"Studio": row("Studio", self.ui, self.core)})
        asset = release.verify(envelope)["Studio"]
        (self.root / asset.name).write_bytes(self.ui)
        self.assertEqual(verify_files(self.root, self.version, envelope)["Studio"], asset)
        (self.root / asset.name).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            verify_files(self.root, self.version, envelope)
        self.assertEqual(set(payload.studio_files(self.ui)), payload.STATIC_FILES)
        (self.root / "studio/static").mkdir(parents=True)
        (self.root / "studio/server.py").write_bytes(b"base")
        first = core_id(self.root)
        (self.root / "studio/static/home.js").write_bytes(b"new UI")
        self.assertEqual(core_id(self.root), first)
        for name in ("favicon.svg", "favicon-dark.svg", "favicon-mono.svg"):
            (self.root / "studio/static" / name).write_bytes(b"new app icon")
            self.assertNotEqual(core_id(self.root), first)
            first = core_id(self.root)
        (self.root / "studio/server.py").write_bytes(b"new backend")
        self.assertNotEqual(core_id(self.root), first)

    def test_hot_refresh_is_atomic_idle_only_and_persistent(self):
        calls = self.feed({"Studio": self.ui, self.target: b"MZ"})
        self.assertTrue(calls[-1].endswith("-Studio.zip"))
        self.assertEqual(self.app.status()["state"], "ready")
        self.assertIsNone(self.app.files)
        manager = FlasherManager()
        manager._active_job_id = "simulated-write"
        with self.assertRaises(RuntimeError):
            self.app.refresh(manager)
        self.assertIsNone(self.app.files)
        manager._active_job_id = None
        self.app.refresh(manager)
        self.assertEqual(self.app.current, self.version)
        self.assertEqual(self.app.files["home.js"], payload.studio_files(self.ui)["home.js"])
        second = updates.Updates(self.root, self.target, self.current, self.core)
        self.assertFalse(second.boot([]))
        self.assertEqual(second.files, self.app.files)
        changed = updates.Updates(self.root, self.target, self.current, "d" * 64)
        self.assertFalse(changed.boot([]))
        self.assertIsNone(changed.files)

    def test_incompatible_newer_studio_does_not_hide_usable_native_release(self):
        newer, older = "2026.12.28.4", "2026.12.28.3"
        index = [entry(older, self.target), entry(newer, "Studio")]
        base = release.DOWNLOAD + older + "/"
        responses = {
            release.INDEX: json.dumps(index).encode(),
            release.DOWNLOAD + newer + "/" + release.MANIFEST:
                self.sign({"Studio": row("Studio", self.ui, "f" * 64)}, newer),
            base + release.MANIFEST: self.sign({self.target: row(self.target, b"native")}, older),
            base + f"LumaFlash-{older}-Windows-x64.exe": b"native",
        }
        with patch.object(release, "get", side_effect=lambda url, limit: responses[url]):
            self.app._run()
        self.assertEqual(self.app.status()["version"], older)
        self.assertFalse(self.app.status()["hot"])

    def test_damaged_cached_hot_update_cannot_activate(self):
        self.feed({"Studio": self.ui})
        (self.root / sha(self.ui) / "payload.zip").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.app.refresh(FlasherManager())
        self.assertIsNone(self.app.files)
        self.assertFalse(self.app.boot([]))
        self.assertEqual(self.app.current, self.current)
        self.assertEqual(self.app.status()["state"], "failed")
        self.feed({"Studio": self.ui})
        self.app.refresh(FlasherManager())
        self.assertEqual(self.app.current, self.version)

    def test_native_slot_preserves_last_working_version_and_prunes_older_releases(self):
        self.feed({self.target: b"first"}, version="2026.12.28.3")
        for old, new, data in [("2026.12.28.3", "2026.12.28.4", b"second"),
                               ("2026.12.28.4", "2026.12.28.5", b"third")]:
            running = updates.Updates(self.root, self.target, old, self.core)
            self.feed({self.target: data}, app=running, version=new)
            self.assertEqual(running.status()["version"], new)
        self.assertFalse((self.root / sha(b"first")).exists())
        (self.root / sha(b"third") / "LumaFlash.exe").write_bytes(b"changed")
        with patch.object(updates, "_launch", return_value=True) as launch:
            self.assertTrue(self.app.boot([]))
            launch.assert_called_once_with(self.root / sha(b"second") / "LumaFlash.exe", [],
                                           "2026.12.28.4", self.root)

    def test_slower_download_cannot_overwrite_a_newer_release_from_another_instance(self):
        other = updates.Updates(self.root, self.target, self.current, self.core)
        started, finish = threading.Event(), threading.Event()

        def prepare(app, version, data):
            envelope = self.sign({self.target: row(self.target, data)}, version)
            return app._prepare(release.verify(envelope)[self.target], envelope)

        def fetch(url, limit):
            if ".3-Windows" in url:
                started.set()
                self.assertTrue(finish.wait(5))
                return b"first"
            return b"second"

        with patch.object(release, "get", side_effect=fetch), ThreadPoolExecutor(max_workers=1) as worker:
            slow = worker.submit(prepare, self.app, "2026.12.28.3", b"first")
            self.assertTrue(started.wait(5))
            try:
                winner = prepare(other, "2026.12.28.4", b"second")
            finally:
                finish.set()
            self.assertEqual(slow.result(timeout=5), winner)
        self.assertEqual(next(self.app._cached(self.target))[0].version, "2026.12.28.4")
        self.assertFalse((self.root / sha(b"first")).exists())

    def test_an_older_running_window_keeps_its_slot_during_repair_and_cleanup(self):
        target = "Linux-x64"
        self.feed({target: b"ELF"}, version="2026.12.28.3",
                  app=updates.Updates(self.root, target, self.current, self.core))
        exe = self.root / sha(b"ELF") / "LumaFlash"
        (self.root / "studio").mkdir()
        (self.root / "studio/app_build.json").write_text(json.dumps({"version": "2026.12.28.3", "core": self.core}))
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", self.root, create=True), \
                patch.object(sys, "executable", str(exe)), patch.object(updates, "_root", return_value=self.root):
            running = updates.from_bundle()
        with running._running:
            marker = exe.parent / ".DS_Store"
            marker.write_bytes(b"added by another app")
            repairing = updates.Updates(self.root, target, self.current, self.core)
            self.feed({target: b"ELF"}, version="2026.12.28.3", app=repairing)
            self.assertEqual(repairing.status()["state"], "failed")
            self.assertTrue(marker.is_file())
            self.assertFalse(list(self.root.glob("damaged-*")))
            marker.unlink()
            for revision in (4, 5):
                app = updates.Updates(self.root, target, f"2026.12.28.{revision - 1}", self.core)
                self.feed({target: bytes([revision])}, version=f"2026.12.28.{revision}", app=app)
            self.assertEqual(exe.read_bytes(), b"ELF")

    def test_two_running_readers_block_repair_until_both_exit(self):
        digest = sha(b"MZ")
        with payload.slot_lock(self.root, digest, shared=True):
            with payload.slot_lock(self.root, digest, shared=True):
                with self.assertRaises(OSError):
                    payload.slot_lock(self.root, digest, shared=False)
            with self.assertRaises(OSError):
                payload.slot_lock(self.root, digest, shared=False)
        with payload.slot_lock(self.root, digest, shared=False):
            with self.assertRaises(OSError):
                payload.slot_lock(self.root, digest, shared=True)

    def test_concurrent_identical_payloads_reuse_the_first_valid_slot(self):
        # Both instances have downloaded the ZIP before acquiring the publisher lock.
        for core in (self.core, "d" * 64):
            app = updates.Updates(self.root, self.target, self.current, core)
            envelope = self.sign({"Studio": row("Studio", self.ui, core)})
            asset = release.verify(envelope)["Studio"]
            with updates._publisher(self.root):
                self.assertEqual(app._publish(asset, envelope, self.ui), asset)
            self.assertEqual(next(app._cached("Studio"))[0], asset)
        self.assertFalse(list(self.root.glob("damaged-*")))

    def test_distinct_cores_keep_separate_studio_pointers(self):
        other = updates.Updates(self.root, self.target, self.current, "d" * 64)
        self.feed({"Studio": self.ui}, core=other.core, app=other)
        self.feed({"Studio": self.ui}, version="26.12.28.5")
        self.assertEqual(next(other._cached("Studio"))[0].version, self.version)
        self.assertEqual(next(self.app._cached("Studio"))[0].version, "26.12.28.5")
        for revision in (6, 7):
            files = payload.studio_files(self.ui)
            files["home.js"] += f"\n// revision {revision}".encode()
            running = updates.Updates(self.root, self.target, f"26.12.28.{revision - 1}", self.core)
            self.feed({"Studio": zip_bytes(files)}, version=f"26.12.28.{revision}", app=running)
        self.assertEqual(next(other._cached("Studio"))[0].version, self.version)

    def test_offline_failure_and_no_supported_asset_keep_bundled_application(self):
        with patch.object(release, "get", side_effect=TimeoutError):
            self.app._run()
        self.assertEqual(self.app.status()["state"], "failed")
        self.feed({"Studio": self.ui}, core="e" * 64)
        self.assertEqual(self.app.status()["state"], "current")
        self.assertFalse(self.app.boot([]))
        self.assertIsNone(self.app.files)
        self.assertFalse(list(self.root.iterdir()))

    def test_native_only_on_next_launch_and_only_if_still_authentic(self):
        calls = self.feed({"Studio": self.ui, self.target: b"MZ"}, core="d" * 64)
        self.assertEqual(calls[-1], release.DOWNLOAD + self.version + "/LumaFlash-" + self.version + "-Windows-x64.exe")
        self.assertFalse(self.app.status()["hot"])
        with patch.object(updates, "_launch", return_value=True) as launch:
            self.assertFalse(self.app.boot([], handoff=True))
            launch.assert_not_called()
            self.assertTrue(self.app.boot(["--view", "home"]))
            executable = self.root / sha(b"MZ") / "LumaFlash.exe"
            launch.assert_called_once_with(executable, ["--view", "home"], self.version, self.root)
            executable.write_bytes(b"ZZ")
            self.assertFalse(self.app.boot([]))
            self.assertEqual(launch.call_count, 1)
            executable.write_bytes(b"MZ")
            (executable.parent / "sidecar.dll").write_bytes(b"unexpected")
            self.assertFalse(self.app.boot([]))
            self.assertEqual(launch.call_count, 1)

    def test_reject_incomplete_bytes_no_partial_activation_and_no_downgrade(self):
        for bad in (b"M", b"MZextra", b"xx"):
            self.feed({self.target: b"MZ"}, bad=bad)
            self.assertEqual(self.app.status()["state"], "failed")
            self.assertFalse(list(self.root.iterdir()))
        self.feed({self.target: b"MZ"})
        prior = (self.root / (self.target + ".json")).read_bytes()
        self.feed({self.target: b"MZ2"}, version="26.12.28.9")
        self.assertEqual((self.root / (self.target + ".json")).read_bytes(), prior)
        with patch.object(updates, "_launch", side_effect=OSError("blocked")):
            self.assertFalse(self.app.boot([]))
        newest = updates.Updates(self.root, self.target, self.version, self.core)
        with patch.object(updates, "_launch") as launch:
            self.assertFalse(newest.boot([]))
            launch.assert_not_called()

    def test_linux_path_and_pyinstaller_independent_restart(self):
        app = updates.Updates(self.root, "Linux-x64", self.current, self.core)
        self.feed({"Linux-x64": b"ELF"}, app=app)
        exe = self.root / sha(b"ELF") / "LumaFlash"
        exe.chmod(0o600)
        with patch.object(updates.subprocess, "Popen") as spawn:
            def acknowledge():
                ticket = spawn.call_args.kwargs["env"]["LUMAFLASH_START_TICKET"]
                updates.startup_receipt(self.root, ticket)()
                return 0
            spawn.return_value.wait.side_effect = lambda **kw: acknowledge()
            self.assertTrue(app.boot([]))
            self.assertTrue(os.access(exe, os.X_OK))
            env = spawn.call_args.kwargs["env"]
            self.assertEqual(env["PYINSTALLER_RESET_ENVIRONMENT"], "1")
            self.assertEqual(env["LUMAFLASH_START_VERSION"], self.version)
        self.assertFalse(list(self.root.glob("launch-*")))
        with patch.object(os, "access", return_value=False):
            self.feed({"Linux-x64": b"ELF"}, app=app)
        self.assertEqual(app.status()["state"], "failed")
        self.feed({"Linux-x64": b"ELF"}, app=app)
        self.assertEqual(app.status()["state"], "ready")

    def test_child_liveness_is_never_startup_confirmation(self):
        self.feed({self.target: b"MZ"})
        with patch.object(updates.subprocess, "Popen") as spawn:
            child = spawn.return_value
            child.wait.side_effect = [subprocess.TimeoutExpired("fixture", .2)] * 27 + [1]
            self.assertFalse(self.app.boot([]))
            self.assertEqual(child.wait.call_count, 28)
            child.kill.assert_not_called()
            child.terminate.assert_not_called()
            child.wait.side_effect = [0]
            self.assertFalse(self.app.boot([]))
        self.assertFalse(list(self.root.glob("launch-*")))
        for token in ("", "../file", "launch-../file", "launch-12345678"):
            with self.assertRaises(ValueError):
                updates.startup_receipt(self.root, token)

    def test_zip_rejects_unknown_resources_links_and_escape(self):
        for extra in ("extra.py", "../escape.js", "home.html/../escape"):
            data = zip_bytes({**payload.studio_files(self.ui), extra: b"oops"})
            with self.assertRaises(ValueError):
                payload.studio_files(data)
        link = zipfile.ZipInfo("home.html")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        files = payload.studio_files(self.ui)
        del files["home.html"]
        with self.assertRaises(ValueError):
            payload.studio_files(zip_bytes({**files, link: b"outside"}))
        link = zipfile.ZipInfo("LumaFlash.app/Contents/lib")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for content in ({"LumaFlash.app/../escape": b"x"}, {link: b"../../escape"},
                        {"LumaFlash.app/Contents/MacOS/LumaFlash": b"data",
                         link: b"MacOS", "LumaFlash.app/Contents/lib/injected": b"x"}):
            data = zip_bytes(content)
            asset = release.Asset(self.version, "macOS-arm64", len(data), sha(data))
            with self.assertRaises(ValueError):
                payload.stage(self.root, asset, data)
            self.assertFalse(list(self.root.iterdir()))

    def test_loopback_http_refresh_requires_exact_origin_and_idle_manager(self):
        from studio import server

        with server.make_server("127.0.0.1", 0, builds_dir=str(self.root)) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            origin = f"http://127.0.0.1:{httpd.server_port}"
            url = origin + "/api/app/update"
            headers = {"Origin": origin, "X-LumaFlash-App": "update"}

            def post(request_headers):
                req = urllib.request.Request(url + "/refresh", headers=request_headers, method="POST")
                with urllib.request.urlopen(req, timeout=3) as response:
                    return json.load(response)

            try:
                started = threading.Event()
                httpd.app_started = started.set
                with urllib.request.urlopen(url, timeout=3) as response:
                    self.assertFalse(json.load(response)["enabled"])
                self.assertFalse(started.is_set())
                with urllib.request.urlopen(origin + "/api/app/ping", timeout=3) as response:
                    self.assertTrue(json.load(response)["ok"])
                self.assertTrue(started.wait(1))
                httpd.app_updates = self.app
                self.feed({"Studio": self.ui})
                for bad in ({}, {"Origin": origin}, {**headers, "Origin": "http://127.0.0.1:1"},
                            {**headers, "Origin": "https://elsewhere.example"}):
                    with self.assertRaises(urllib.error.HTTPError) as exc:
                        post(bad)
                    self.assertEqual(exc.exception.code, 403)
                manager = httpd.get_flasher_manager()
                manager._active_job_id = "simulated-write"
                with self.assertRaises(urllib.error.HTTPError) as exc:
                    post(headers)
                self.assertEqual(exc.exception.code, 409)
                manager._active_job_id = None
                self.assertEqual(post(headers)["current"], self.version)
                with urllib.request.urlopen(origin + "/static/home.js", timeout=3) as response:
                    self.assertEqual(response.read(), self.app.files["home.js"])
            finally:
                httpd.shutdown()
                thread.join(5)
