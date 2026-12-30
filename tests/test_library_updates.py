"""No network or device access. Sign synthetic catalogs and G3 payloads with an ephemeral key."""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import gc
import io
import json
import os
from pathlib import Path
import struct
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

from flasher import app_release, app_updates, engine, firmware_library as lib, library_updates as updates
from flasher.file_lock import slot_lock
from scripts import package_firmware_library as package


def archive(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def bundle(root, version, revision, modify=None, *, targets=("ad100", "ad200"), site=512):
    files, rows = {}, []
    for i, name in enumerate(targets):
        image = bytearray(struct.pack("<II", 0x20004000, 0x08004101) + bytes(2040))
        image[50] = revision if i == 0 else 99 + i
        image[512:516] = struct.pack("<HH", 0xD789, 0xD789)
        digest = lib.sha(image)
        filename = f"demo_LumaFlash_{name}_{version}.bin"
        path = "images/" + filename
        files[path] = bytes(image)
        image[site:site + 2] = struct.pack("<H", 0x2867)
        rows.append(dict(id=name, model=name, mount="", board="", container=False, family=name,
                         generation="G3", kind="flash", category="test", catalog_matched=True,
                         input_sha256="c" * 64, input_version="V1.1", format="G3_RAW_BIN", source="a.bin",
                         size=len(image), filename=filename, path=path, sha256=digest,
                         pairing_plan=dict(source=digest, sites=[[site, "sync"]], test_sha256=lib.sha(image))))
    if modify:
        modify(rows)
    raw = json.dumps(dict(schema=1, count=len(rows), profile="author-default", pairing="D789",
                          commit="a" * 40, version=version, targets=rows)).encode()
    data = archive(dict(files, **{"manifest.json": raw}))
    path = root / lib.filename(version)
    path.write_bytes(data)
    return lib.Embedded(path, dict(version=version, manifest=lib.sha(raw), sha256=lib.sha(data), size=len(data)))


class LibraryUpdates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.key = cls.private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "private"
        # Keep the OS-level barrier real and shared with our subprocess, without
        # treating another test suite or a desktop owned by this account as ours.
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root)))
        self.enterContext(patch.object(app_release, "SIGNER", lib.sha(self.key)))
        self.seed = bundle(self.root, "26.12.28", 1)
        self.next = bundle(self.root, "26.12.28.1", 2)
        self.last = bundle(self.root, "26.12.28.2", 3)
        self.manager = engine.FlasherManager()
        self.client = updates.Updates(self.cache, self.seed, self.fetch)
        self.requests = []
        self.publish(self.seed, self.next)

    def tearDown(self):
        # Windows will not unlink a live reader lease. Release our client's snapshots
        # before TemporaryDirectory tries to remove the fixture cache.
        self.client = None
        # HTTPError tracebacks can retain the rejected candidate in a reference cycle.
        gc.collect()
        for lease in self.cache.rglob(".use-*"):
            with slot_lock(lease.parent, lease.name.removeprefix(".use-"), shared=False):
                pass

    def sign(self, body, domain=updates.DOMAIN):
        data = json.dumps(body).encode()
        signature = self.private.sign(domain + data, padding.PKCS1v15(), hashes.SHA256())
        return json.dumps({k: base64.b64encode(v).decode() for k, v in (
            ("key", self.key), ("signed", data), ("signature", signature))}).encode()

    def publish(self, before, after, *, raw=None, engine_version=lib.ENGINE):
        v, base = after.catalog.version, before.catalog.digest
        raw = package.delta(before, after) if raw is None else raw
        self.body = dict(schema=updates.SCHEMA, version=v, manifest=after.catalog.digest, engine=engine_version,
                         deltas={base: {"sha256": lib.sha(raw), "size": len(raw)}})
        self.prefix = updates.DOWNLOAD + updates.PREFIX + v + "/"
        self.asset = self.prefix + updates.delta_name(v, base)
        self.catalog = self.prefix + updates.MANIFEST
        self.index = [dict(tag_name=updates.PREFIX + v, draft=False, prerelease=False,
                           assets=[dict(name=updates.MANIFEST, browser_download_url="https://invalid.invalid/")])]
        self.files = {app_release.INDEX: json.dumps(self.index).encode(),
                      self.catalog: self.sign(self.body), self.asset: raw}

    def fetch(self, url, limit):
        self.requests.append(url)
        data = self.files[url]
        self.assertLessEqual(len(data), limit)
        return data

    def test_unified_tag_preserves_signed_incremental_library_and_activation(self):
        from flasher import release_contract as contract
        self.seed = bundle(self.root, "2026.12.30.1", 1)
        self.next = bundle(self.root, "26.12.31.1", 2)
        self.client = updates.Updates(self.cache, self.seed, self.fetch)
        self.publish(self.seed, self.next)
        version = self.next.catalog.version
        tag = contract.PREFIX + version
        names = set().union(*(contract.required(version)[role] for role in ("app", "full", "patch")))
        asset_name = updates.delta_name(self.next.catalog.version, self.seed.catalog.digest)
        names.update({contract.DESCRIPTOR, "SHA256SUMS", updates.MANIFEST, asset_name})
        self.index.append(dict(tag_name=tag, draft=False, prerelease=False,
                               assets=[dict(name=name) for name in sorted(names)]))
        prefix = contract.DOWNLOAD + tag + "/"
        self.files = {app_release.INDEX: json.dumps(self.index).encode(),
                      prefix + updates.MANIFEST: self.files[self.catalog],
                      prefix + asset_name: self.files[self.asset]}
        self.client._run()
        self.assertEqual(self.client.status()["state"], "ready")
        self.assertEqual(self.requests, [app_release.INDEX, prefix + updates.MANIFEST, prefix + asset_name])
        self.assertEqual(self.client.active.catalog.digest, self.seed.catalog.digest)
        self.client.activate(self.manager)
        self.assertEqual(self.client.active.catalog.digest, self.next.catalog.digest)

    def restart(self):
        return updates.Updates(self.cache, self.seed, self.fetch)

    def stage(self):
        self.client._run()
        self.assertEqual(self.client.status()["state"], "ready")

    def test_startup_workers_share_only_the_listing_and_manual_check_is_fresh(self):
        app = app_updates.Updates(self.root / "apps", "Windows-x64", "2026.12.28.4", "0" * 64)
        startup = app_release.StartupIndex()
        barrier = threading.Barrier(2, timeout=10)

        def start(client):
            barrier.wait()
            client._run(startup)

        with patch.object(app_release, "get", self.fetch), ThreadPoolExecutor(2) as pool:
            list(pool.map(start, [app, self.client]))
            self.assertEqual(app.status()["state"], "current")
            self.assertEqual(self.client.status()["state"], "ready")
            self.assertEqual(self.requests, [app_release.INDEX, self.catalog, self.asset])
            app._run()
            self.assertEqual(self.requests.count(app_release.INDEX), 2)

    def test_shared_startup_failure_preserves_the_seed_and_can_be_retried(self):
        startup = app_release.StartupIndex()
        index = self.files.pop(app_release.INDEX)
        self.client._run(startup)
        self.files[app_release.INDEX] = index
        app = app_updates.Updates(self.root / "apps", "Windows-x64", "2026.12.28.4", "0" * 64)
        with patch.object(app_release, "get", self.fetch):
            app._run(startup)
        self.assertEqual(self.requests, [app_release.INDEX])
        self.assertIs(self.client.active, self.seed)
        self.assertEqual(self.client.status()["state"], "failed")
        self.assertEqual(app.status()["state"], "failed")
        self.stage()
        self.assertEqual(self.requests.count(app_release.INDEX), 2)

    def test_custom_key_first_run_without_network_and_cache_is_immutable(self):
        normal = self.client.active.select("ad100")
        custom = self.client.active.select("ad100", key="A17C")
        self.assertEqual(custom.payload[512:514], b"\x7c\xa1")
        self.assertNotEqual(custom.sha256, normal.sha256)
        self.assertEqual(self.client.active.select("ad100").raw_bytes, normal.raw_bytes)
        with self.assertRaises(ValueError):
            self.client.active.select("ad100", key="FFFF")
        with self.assertRaises(KeyError):
            self.client.active.select("ad100", panel=True)
        self.assertFalse(self.cache.exists())
        self.assertEqual(self.requests, [])

    def test_increment_only_and_offline_resume_after_restart(self):
        self.stage()
        self.assertEqual(self.requests, [app_release.INDEX, self.catalog, self.asset])
        with lib.verified_zip(self.files[self.asset]) as z:
            self.assertEqual(set(z.namelist()), {"edits/ad100.lfp", "manifest.json"})
        self.assertEqual(len(list(self.cache.glob("*.fw"))), 1)
        self.assertIs(self.client.active, self.seed)
        restored = self.restart()
        self.assertEqual(restored.status()["state"], "ready")
        restored.activate(self.manager)
        self.assertEqual(self.restart().active.catalog.digest, self.next.catalog.digest)
        self.assertEqual(restored.active.select("ad100").raw_bytes, self.next.select("ad100").raw_bytes)
        self.assertEqual(restored.active.select("ad200").raw_bytes, self.seed.select("ad200").raw_bytes)
        self.assertEqual(len(self.requests), 3)

    def test_pairing_only_update_needs_no_image_and_changes_future_custom_selections(self):
        before = self.seed.select("ad100", key="A17C")
        corrected = bundle(self.root, "26.12.28.3", 1, site=514)
        self.publish(self.seed, corrected)
        with lib.verified_zip(self.files[self.asset]) as archive:
            self.assertEqual(archive.namelist(), ["manifest.json"])
        self.stage()
        self.client.activate(self.manager)
        self.assertFalse(list(self.cache.glob("*.fw")))
        active = self.restart().active
        self.assertEqual(active.select("ad100").raw_bytes, self.seed.select("ad100").raw_bytes)
        self.assertEqual(before.payload[512:516], struct.pack("<HH", 0xA17C, 0xD789))
        self.assertEqual(active.select("ad100", key="A17C").payload[512:516], struct.pack("<HH", 0xD789, 0xA17C))

    def test_disconnect_corruption_or_disk_failure_never_changes_active(self):
        data = self.files[self.asset]
        for bad in (data[:-1], bytes(len(data))):
            self.files[self.asset] = bad
            self.client._run()
            self.assertEqual(self.client.status()["state"], "failed")
            self.assertIs(self.restart().active, self.seed)
        self.files[self.asset] = data
        with patch.object(self.client, "fetch", side_effect=OSError("no route")):
            self.client._run()
        self.assertIs(self.client.active, self.seed)
        with patch.object(updates, "_save", side_effect=OSError("disk full")):
            self.client._run()
        self.assertIs(self.restart().active, self.seed)
        self.stage()
        with patch.object(updates, "_save", side_effect=OSError("power loss")), self.assertRaises(OSError):
            self.client.activate(self.manager)
        self.assertIs(self.restart().active, self.seed)
        self.client.activate(self.manager)
        self.assertEqual(self.restart().active.catalog.version, self.next.catalog.version)

    def test_expanded_app_seed_supersedes_old_active_and_ready_then_accepts_its_own_delta(self):
        self.stage()
        self.client.activate(self.manager)
        self.publish(self.next, self.last)
        self.stage()
        targets = ("ad100", "ad200", "v1midc", "v1midn", "v1mids", "v1midf", "v1mido")
        installed = bundle(self.root, "26.12.28.3", 4, targets=targets)
        future = bundle(self.root, "26.12.28.4", 5, targets=targets)
        with self.assertRaises(lib.UpgradeRequired):
            package.delta(self.last, installed)
        self.publish(installed, future)
        self.requests.clear()
        upgraded = updates.Updates(self.cache, installed, self.fetch)
        self.assertIs(upgraded.active, installed)
        self.assertEqual(upgraded.status()["state"], "idle")
        self.assertEqual(self.requests, [])
        old = self.restart()
        self.assertEqual(old.status()["version"], self.last.catalog.version)
        old.activate(self.manager)
        old._run()
        self.assertEqual(old.status()["state"], "upgrade")
        self.assertNotIn(self.asset, self.requests)
        self.assertEqual(old.active.catalog.digest, self.last.catalog.digest)

        upgraded._run()
        upgraded.activate(self.manager)
        reboot = updates.Updates(self.cache, installed, self.fetch)
        self.assertEqual(reboot.active.catalog.digest, future.catalog.digest)
        for name in targets:
            self.assertEqual(reboot.active.select(name, key="2867").raw_bytes,
                             future.select(name, key="2867").raw_bytes)

    def test_old_desktop_cannot_displace_an_expanded_seeds_ready_or_active_update(self):
        from studio import fw_official_feed, guide

        targets = ("ad100", "ad200", "v1midc", "v1midn", "v1mids", "v1midf", "v1mido")
        installed = bundle(self.root, "26.12.28.3", 4, targets=targets)
        future = bundle(self.root, "26.12.28.4", 5, targets=targets)
        # Released desktops still write directly into libraries-v1, even after
        # a new copy of the app has started. Simulate their late responses.
        old = updates.Updates(self.cache / "libraries-v1", self.seed, self.fetch)

        def reopen():
            with patch.dict(sys.modules, guide=guide), patch.object(guide, "cache_dir", return_value=self.cache), \
                    patch.object(lib, "embedded_path", return_value=self.root / lib.filename(installed.catalog.version)), \
                    patch.object(lib, "Embedded", return_value=installed), patch.object(fw_official_feed, "_libraries", {}):
                client = fw_official_feed.library()
                client.fetch = self.fetch
                return client

        self.publish(installed, future)
        reopen()._run()
        self.publish(self.seed, self.next)
        old._run()
        old.activate(self.manager)
        current = reopen()
        self.assertEqual(current.status()["version"], future.catalog.version)
        current.activate(self.manager)
        del current
        self.publish(self.next, self.last)
        old._run()
        old.activate(self.manager)
        self.assertEqual(reopen().active.catalog.digest, future.catalog.digest)

    def test_same_seed_with_an_incompatible_engine_uses_an_independent_cache(self):
        from studio import fw_official_feed, guide

        with patch.dict(sys.modules, guide=guide), patch.object(guide, "cache_dir", return_value=self.cache), \
                patch.object(lib, "embedded_path", return_value=self.root / lib.filename(self.seed.catalog.version)), \
                patch.object(lib, "Embedded", return_value=self.seed), patch.object(fw_official_feed, "_libraries", {}):
            current = fw_official_feed.library()
            current.fetch = self.fetch
            current._run()
            old_pointer = (current.root / "ready.json").read_bytes()
            new_engine = lib.ENGINE + 1
            with patch.object(lib, "ENGINE", new_engine), patch.object(updates, "ENGINE", new_engine):
                newer = fw_official_feed.library()
                self.assertNotEqual(current.root, newer.root)
                self.publish(self.seed, self.last, engine_version=new_engine)
                newer.fetch = self.fetch
                newer._run()
                newer.activate(self.manager)
                self.assertEqual(newer.active.catalog.digest, self.last.catalog.digest)
            self.assertEqual((current.root / "ready.json").read_bytes(), old_pointer)
            current.activate(self.manager)
            self.assertEqual(current.active.catalog.digest, self.next.catalog.digest)

    def test_signature_domain_version_engine_and_index(self):
        for key in ("draft", "prerelease"):
            self.assertIsNone(updates.latest(json.dumps([dict(self.index[0], **{key: True})]), "26.12.27"))
        self.assertIsNone(updates.latest(json.dumps(self.index), "2026.12.28.1"))
        for data in (self.sign(self.body, app_release.DOMAIN), b"{}", self.sign(dict(self.body, version="26.12.27")),
                     self.sign(dict(self.body, engine=True))):
            self.files[self.catalog] = data
            self.client._run()
            self.assertEqual(self.client.status()["state"], "failed")
            self.assertNotIn(self.asset, self.requests)
        self.publish(self.seed, self.next, engine_version=lib.ENGINE + 1)
        self.client._run()
        self.assertEqual(self.client.status()["state"], "upgrade")
        self.assertNotIn(self.asset, self.requests)
        self.publish(self.next, self.last)
        self.client._run()
        self.assertEqual(self.client.status()["state"], "upgrade")
        self.assertIs(self.client.active, self.seed)

    def test_reject_signed_wrong_board_pairing_wrong_base_or_extra_members(self):
        raw = self.files[self.asset]
        with lib.verified_zip(raw) as z:
            files = {name: z.read(name) for name in z.namelist()}
        for changes in ({"board": "another"}, {"mount": "N"}, {"input_sha256": "2" * 64}):
            bad = bundle(self.root, "26.12.29", 2, lambda rows, fields=changes: rows[0].update(fields))
            with self.assertRaises(lib.UpgradeRequired):
                package.delta(self.seed, bad)
        corrupt = bundle(self.root, "26.12.29", 2,
                         lambda rows: rows[1]["pairing_plan"].update(test_sha256="3" * 64))
        self.publish(self.seed, corrupt)
        self.client._run()
        self.assertEqual(self.client.status()["state"], "failed")
        wrong = package.delta(self.next, self.last)
        with lib.verified_zip(wrong) as z:
            mismatched = z.read("edits/ad100.lfp")
        for extra in ({"edits/ad100.lfp": mismatched}, {"../unexpected": b"bad"},
                      {"code.py": b"bad"}, {"Edits/ad100.lfp": b"bad"}):
            self.publish(self.seed, self.next, raw=archive({**files, **extra}))
            self.client._run()
            self.assertEqual(self.client.status()["state"], "failed")
        self.assertIs(self.restart().active, self.seed)

    def test_flash_interlock_and_snapshot_are_stable_while_staging(self):
        started, finish = threading.Event(), threading.Event()
        fw = self.client.active.select("ad100", key="A17C")
        from studio import guide
        original = engine.flash_firmware

        def running(selected, *args, **kwargs):
            self.assertIs(selected, fw)
            started.set()
            self.assertTrue(finish.wait(10))
            return original(selected, *args, **kwargs)

        with patch.object(engine, "flash_firmware", running), ThreadPoolExecutor() as pool:
            job = self.manager.start_job(fw, guide.rehearsal(fw), dry_run=True)
            self.assertTrue(started.wait(5))
            try:
                pool.submit(self.stage).result(timeout=5)
                with self.assertRaises(RuntimeError):
                    self.client.activate(self.manager)
                self.assertIs(self.client.active, self.seed)
                self.assertFalse((self.cache / "active.json").exists())
            finally:
                finish.set()
            for _ in range(100):
                if job.status == "done":
                    break
                threading.Event().wait(.01)
            self.assertEqual(job.status, "done", job.error)
        self.client.activate(self.manager)
        self.assertEqual(fw.sha256, self.seed.select("ad100", key="A17C").sha256)
        self.assertNotEqual(fw.sha256, self.client.active.select("ad100", key="A17C").sha256)

    def test_http_activation_requires_local_origin_and_an_idle_device(self):
        from studio import server
        import fw_official_feed

        self.stage()
        with server.make_server("127.0.0.1", 0, builds_dir=str(self.root)) as httpd, \
                patch.object(fw_official_feed, "library", new=lambda: self.client):
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            origin = f"http://127.0.0.1:{httpd.server_port}"
            headers = {"Origin": origin, "X-LumaFlash-App": "update"}

            def activate(fields):
                req = urllib.request.Request(origin + "/api/library/activate", method="POST", headers=fields)
                with urllib.request.urlopen(req, timeout=3) as response:
                    return json.load(response)

            try:
                for bad in ({}, {"Origin": origin}, {**headers, "Origin": "https://invalid.example"}):
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        activate(bad)
                    self.assertEqual(error.exception.code, 403)
                manager = httpd.get_flasher_manager()
                manager._active_job_id = "simulated"
                with self.assertRaises(urllib.error.HTTPError) as error:
                    activate(headers)
                self.assertEqual(error.exception.code, 409)
                self.assertIs(self.client.active, self.seed)
                manager._active_job_id = None
                self.assertEqual(activate(headers)["current"], self.next.catalog.version)
            finally:
                httpd.shutdown()
                thread.join()

    def test_revalidate_cache_rollback_and_reject_replay(self):
        self.stage()
        output = next(self.cache.glob("*.fw"))
        output.write_bytes(b"tamper")
        with self.assertRaises(ValueError):
            self.client.activate(self.manager)
        self.stage()
        self.client.activate(self.manager)
        self.publish(self.next, self.last)
        self.stage()
        self.client.activate(self.manager)
        self.publish(self.seed, self.next)
        self.client._run()
        self.assertEqual(self.client.status()["state"], "current")
        self.assertEqual(self.client.active.catalog.digest, self.last.catalog.digest)
        (self.cache / "active.json").write_bytes(b"tamper")
        self.assertEqual(self.restart().active.catalog.digest, self.next.catalog.digest)
        (self.cache / "previous.json").write_bytes(b"tamper")
        self.assertIs(self.restart().active, self.seed)

    def test_repair_same_signed_version_without_restarting_again(self):
        self.stage()
        self.client.activate(self.manager)
        next(self.cache.glob("*.fw")).write_bytes(b"interrupted")
        self.client = self.restart()
        self.assertIs(self.client.active, self.seed)
        self.stage()
        self.client.activate(self.manager)
        self.assertEqual(self.client.active.catalog.digest, self.next.catalog.digest)
        self.assertEqual(self.client.active.select("ad100").sha256, self.next.select("ad100").sha256)

    def test_late_response_does_not_rollback_ready(self):
        slower = self.restart()
        self.publish(self.seed, self.last)
        self.stage()
        self.publish(self.seed, self.next)
        slower._run()
        self.assertEqual(self.restart().status()["version"], self.last.catalog.version)
        self.client.activate(self.manager)
        self.assertEqual(self.restart().active.catalog.digest, self.last.catalog.digest)

    def test_cross_process_device_barrier(self):
        self.stage()
        file = self.root / "demo.bin"
        file.write_bytes(self.seed.select("ad100").raw_bytes)
        script = ("from flasher import engine\n"
                  "from flasher.firmware_probe import inspect_firmware\n"
                  "from studio.guide import rehearsal\n"
                  "import sys\n"
                  "def pause(progress):\n"
                  "    if progress.stage == 'write':\n"
                  "        print('busy', flush=True)\n"
                  "        input()\n"
                  "fw = inspect_firmware(sys.argv[1])\n"
                  "engine.flash_firmware(fw, rehearsal(fw), dry_run=True, progress_cb=pause)")
        with subprocess.Popen([sys.executable, "-c", "import sys;sys.path.insert(0,'keypatch')\n" + script, str(file)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), "busy")
                with self.assertRaises(RuntimeError):
                    self.client.activate(self.manager)
                self.assertFalse((self.cache / "active.json").exists())
            finally:
                process.communicate("\n", timeout=10)
        self.assertEqual(process.returncode, 0)
        self.client.activate(self.manager)
        self.assertEqual(self.client.active.catalog.digest, self.next.catalog.digest)

    def test_cleanup_preserves_readers_and_bounds_storage_after_they_exit(self):
        self.stage()
        self.client.activate(self.manager)
        old = self.restart().active
        (self.cache / "unrelated.fw").write_bytes(b"mine")
        prior = self.next
        for n in range(2, 9):
            current = bundle(self.root, f"26.12.28.{n}", n + 1)
            self.publish(prior, current)
            self.stage()
            self.client.activate(self.manager)
            prior = current
            if n == 4:
                self.assertEqual(old.select("ad100").sha256, self.next.select("ad100").sha256)
                del old
        self.assertEqual(len(list(self.cache.glob("?" * 64 + ".fw"))), 2)
        self.assertEqual(len(list(self.cache.glob("?" * 64 + ".json"))), 2)
        self.assertEqual((self.cache / "unrelated.fw").read_bytes(), b"mine")
        (self.cache / "active.json").write_bytes(b"corrupt")
        self.assertEqual(self.restart().active.catalog.version, "26.12.28.7")
