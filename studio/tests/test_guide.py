"""Exercise the everyday UI endpoints without access to any physical device."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest.mock import MagicMock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "studio"), str(ROOT / "keypatch"), str(ROOT)]
import server
import guide
from flasher import engine, local_patch, online, proto_g3
from flasher.tests.test_catalog_flash import _Clock, _TimedHid
from flasher.godox_flash import main as flash_cli
from flasher.usb_transport import DeviceInfo
from studio.tests.test_api import jrequest


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def sample():
    return struct.pack("<II", 0x20008000, 0x08020101) + bytes(2040)


def companion_catalogs(row):
    common = dict(schema=1, count=1, version="26.12.29.4", commit="a" * 40)
    changes = dict(common, distribution=local_patch.DISTRIBUTION, pairing="D789", targets=[row])
    image = {k: v for k, v in row.items() if k not in ("patch", "lumasync")}
    image.update(url="https://example.org/image.bin", pairing_plan={"source": image["sha256"]})
    if "lumasync" in row:
        image["linked"] = dict(filename=row["filename"][:-4] + "_LumaSync.bin",
                               size=row["size"], sha256=row["lumasync"]["sha256"], url="https://example.org/panel.bin")
    return dict(common, pairing="D789", profile="author-default", targets=[image]), changes


PATCH_RELEASE = "https://github.com/VailElla/LumaFlash/releases/download/release-2026.12.29.4/"


class GuideHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        import fw_fetcher
        source = Path(cls.tmp.name) / "sample.json"
        source.write_text(json.dumps({"x3pron": {"urls": ["https://example.invalid/n"]}}))
        shared = {k: (v, f"https://example.invalid/{k}") for k, v in
                  {"ad100proii": 357004, "ad600bm_g3": 53100, "v860iin_g3": 80736}.items()}
        guide.models.cache_clear()
        cls.addClassCleanup(guide.models.cache_clear)
        for attr, value in (("SOURCES_PATH", str(source)), ("_sources_cache", (None, {})),
                            ("_PUBLIC_INPUTS", shared), ("BASELINES", {"it32": "https://example.invalid/base"})):
            guard = patch.object(fw_fetcher, attr, value)
            guard.start()
            cls.addClassCleanup(guard.stop)
        cls.httpd = server.make_server("127.0.0.1", 0, builds_dir=cls.tmp.name)
        cls.port = cls.httpd.server_address[1]
        cls.worker = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.worker.join(5)
        cls.tmp.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = patch.dict(os.environ, {"LUMAFLASH_CACHE_DIR": temp.name})
        config.start()
        self.addCleanup(config.stop)
        for name in ("scan_devices", "open_device_transport"):
            guard = patch.object(engine, name, side_effect=AssertionError("Physical USB is forbidden"))
            guard.start()
            self.addCleanup(guard.stop)
        self.manager = self.httpd.get_flasher_manager()
        self.dev = DeviceInfo("only", "G3", 0x0483, 0x572B, "mock", "mock://only", "Test",
                              hardware_key="socket-1")
        self.fw = guide.inspect_firmware(sample(), filename="AD200pro_V1.60.bin")

    def post(self, op, body, status=200):
        code, doc, _, _ = jrequest(self.port, "/api/guide/" + op, "POST", body)
        self.assertEqual(code, status, doc)
        self.assertEqual(doc["ok"], status == 200)
        return doc

    def selection(self):
        with patch.object(guide, "prepare", return_value=(self.fw, "Test", False)):
            file = self.post("prepare", {"id": "ad200"})
        return {"id": "ad200", "token": file["token"]}

    def finish(self, result):
        for _ in range(100):
            job = self.manager.get_job(result["job"])
            if job.status in ("done", "cancelled", "error"):
                self.assertEqual(job.status, "done", job.error)
                return job
            time.sleep(0.02)
        self.fail("job did not terminate")

    def test_offline_start_has_no_reverse_dns_dependency(self):
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected name lookup")):
            with server.make_server("127.0.0.1", 0, builds_dir=self.tmp.name) as httpd:
                self.assertEqual(httpd.server_name, "127.0.0.1")
                self.assertEqual(httpd.server_port, httpd.server_address[1])
                self.assertGreater(httpd.server_port, 0)

    def test_original_reference_is_evidence_only_and_keeps_all_matching_targets(self):
        sha256 = self.fw.sha256
        ordinary = guide.devices.load("ad200").DEVICE
        other = guide.devices.load("ad200a").DEVICE
        with patch.object(self.httpd, "guide_session", side_effect=AssertionError("unexpected preparation")), \
                patch.object(self.manager, "list_devices", side_effect=AssertionError("unexpected USB")), \
                patch.dict(ordinary, sha256=sha256):
            single = self.post("identify-original", {"sha256": sha256})
            self.assertEqual(set(single), {"ok", "matches"})
            self.assertEqual([row["id"] for row in single["matches"]], ["ad200"])
            self.assertEqual(single["matches"][0]["version"], guide.models()["ad200"]["version"])
            with patch.dict(other, sha256=sha256):
                shared = self.post("identify-original", {"sha256": sha256})
                self.assertEqual({row["id"] for row in shared["matches"]}, {"ad200", "ad200a"})
            empty = self.post("identify-original", {"sha256": "0" * 64})
            self.assertEqual(empty["matches"], [])
            self.post("identify-original", {"sha256": sha256, "id": "ad200"}, 400)
            self.post("identify-original", {"sha256": "incorrect"}, 400)

    def test_original_reference_does_not_supply_device_or_write_confirmation(self):
        ordinary = guide.devices.load("ad200").DEVICE
        with patch.dict(ordinary, sha256=self.fw.sha256), \
                patch.object(self.manager, "list_devices", return_value=[self.dev]), \
                patch.object(self.manager, "start_job") as start:
            self.assertEqual(self.post("identify-original", {"sha256": self.fw.sha256})["matches"][0]["id"], "ad200")
            self.post("flash", {"id": "ad200", "token": self.fw.sha256,
                                "confirmed": True, "model": "AD200 Pro"}, 400)
            legitimate = self.selection()
            checked = self.post("connect", legitimate)
            self.assertTrue(checked["manual"])
            self.post("flash", {**legitimate, "confirmation": checked["confirmation"],
                                "confirmed": False, "model": "AD200 Pro"}, 400)
            start.assert_not_called()

    def test_models_and_controls(self):
        code, doc, _, _ = jrequest(self.port, "/api/guide/models")
        self.assertEqual(code, 200)
        rows = {row["id"]: row for row in doc["models"]}
        self.assertEqual(rows.keys(), guide.target_identity.TARGETS.keys())
        self.assertEqual({k for k, r in rows.items() if r["panel"]}, guide.features.X3_PRO)
        self.assertEqual({k for k, r in rows.items() if r["continuous"]},
                         guide.features.X3_PRO | guide.features.BUTTON_MODULE)
        for did in guide.features.BUTTON_MODULE:
            help_text = rows[did]["continuous"]
            self.assertIn(help_text, rows[did]["standardHelp"])
            for word in ("MENU" if did in guide.features.XPRO_II else "C.Fn", "SET", "BIND", "L1–L4"):
                self.assertIn(word, help_text)
        self.assertEqual({k for k, r in rows.items() if not r["local"]}, guide.features.V100 | {"it32"})
        self.assertNotEqual(rows["ad200"]["board"], rows["ad200a"]["board"])
        self.assertNotEqual(rows["x2ts"]["board"], rows["x2ts_v1"]["board"])
        self.assertEqual(rows["x1rc"]["role"], "接收器")
        self.assertEqual(rows["x1rc_g1"]["name"], rows["x1rc"]["name"])
        self.assertNotEqual(rows["x1rc_g1"]["board"], rows["x1rc"]["board"])
        self.assertEqual(rows["ad200a"]["name"], "AD200 Pro")
        self.assertEqual(rows["ad100proii"]["name"], "AD100 Pro II")
        for device in rows.values():
            self.assertNotRegex(device["name"], r"\(G[123]\)|\(VerA\)")

    def test_catalog_keeps_new_boards_out_of_older_bundles(self):
        import fw_official_feed

        library = MagicMock()
        library.active.catalog.targets = {"v1midn": {}}
        with patch.object(fw_official_feed, "library", return_value=library), \
                patch.object(guide, "pack_path", return_value=Path(__file__)), \
                patch.object(guide, "_bundle", return_value=(b"", {"targets": [{"id": "v1midn"}]})):
            code, doc, _, _ = jrequest(self.port, "/api/guide/models")
            self.assertEqual(code, 200)
            self.assertEqual(doc["bundledTargets"], ["v1midn"])
            self.assertEqual(doc["libraryTargets"], ["v1midn"])
            self.assertTrue({"v1midc", "v1midf", "v1mido", "v1mids"} <= {r["id"] for r in doc["models"] if r["local"]})
            with patch("fw_fetcher._safe_target_path", return_value=Path(self.tmp.name) / "missing"), \
                    patch.object(guide, "_automatic_input", return_value=(b"verified", False)) as fetch:
                self.assertEqual(guide._practice_original(guide.target("v1midf"), download=True), b"verified")
                self.assertEqual(fetch.call_args.args[1]["base_sha256"], guide.devices.load("v1midf").DEVICE["sha256"])

    def test_picker_preserves_hardware_identity(self):
        rows = guide.models()
        self.assertEqual(len({r["family"] for r in rows.values()}), 40)
        for family, count in {"X2T": 10, "X1R": 6, "X3": 6, "X3 Pro": 5, "AD200 Pro": 2,
                              "iT32": 2, "iT32R": 1, "V860II": 6, "V860III": 5}.items():
            self.assertEqual(sum(r["family"] == family for r in rows.values()), count, family)
        for name in ("luxmaster", "it32", "ad360iin", "v100c"):
            self.assertEqual(rows[name]["category"], "机顶闪")
        for name in ("ad100proii", "ad200a", "p2400", "ad600bm_g3"):
            self.assertEqual(rows[name]["category"], "独立闪光灯")

    def test_auto_verifies_cached_inputs_and_downloads(self):
        row = guide.target("it32")
        raw = sample()
        digest = local_patch.sha(raw)
        spec = dict(base_sha256=digest, base_size=len(raw), base_name="it32.bin", base_kind="baseline")
        with patch.dict(os.environ, {"LUMAFLASH_BASELINES": str(guide.cache_dir())}), patch.object(
                online, "download", return_value=raw) as fetch:
            self.assertEqual(guide._automatic_input(row, spec), (raw, False))
            self.assertEqual(guide._automatic_input(row, spec), (raw, True))
            fetch.assert_called_once()
            (guide.cache_dir() / "inputs" / digest).write_bytes(bytes(len(raw)))
            fetch.return_value = bytes(len(raw))
            with self.assertRaisesRegex(ValueError, "不符"):
                guide._automatic_input(row, spec)
        self.post("prepare", dict(id="it32", mode="auto", data=encoded(raw)), 400)

    def test_public_files_are_bound_to_three_exact_revisions(self):
        import fw_fetcher

        expected = {"ad100proii": 357004, "ad600bm_g3": 53100, "v860iin_g3": 80736}
        self.assertEqual({k for k, r in guide.models().items() if r["shared_input"]}, set(expected))
        self.assertFalse(expected.keys() & fw_fetcher.get_sources().keys())
        self.assertEqual(len({url for _, url in fw_fetcher._PUBLIC_INPUTS.values()}), 3)
        for name, size in expected.items():
            with self.subTest(name=name):
                length, url = fw_fetcher._PUBLIC_INPUTS[name]
                self.assertEqual(length, size)
                self.assertTrue(url == f"https://example.invalid/{name}")
                self.assertIsNone(fw_fetcher.get_source_info(name)["official_url"])
                self.assertTrue(fw_fetcher.get_source_info(name)["fetchable"])
                with patch("urllib.request.build_opener", side_effect=AssertionError("no request")):
                    with self.assertRaises(ValueError):
                        fw_fetcher.download_public_input(name, "0" * 64, size)
                    with self.assertRaises(ValueError):
                        fw_fetcher.download_public_input(name, guide.devices.load(name).DEVICE["sha256"], size + 1)
        for name in ("ad100", "ad600m", "v860iin"):
            self.assertFalse(fw_fetcher.has_public_input(name))
            with self.assertRaises(ValueError):
                fw_fetcher.download_public_input(name, "0" * 64, 128)

    def test_public_share_transport_and_verified_cache(self):
        import fw_fetcher

        name = "ad600bm_g3"
        root = guide.cache_dir()
        row = guide.target(name)
        size, url = fw_fetcher._PUBLIC_INPUTS[name]
        raw = b"x" * size
        digest = local_patch.sha(raw)
        spec = dict(base_kind="device", base_sha256=digest, base_size=size)
        response = MagicMock(status=200, length=size)
        response.read.return_value = raw
        with patch.object(fw_fetcher, "REPO", str(root)), patch.dict(guide.devices.load(name).DEVICE,
                sha256=digest), patch("urllib.request.build_opener") as build:
            build.return_value.open.return_value.__enter__.return_value = response
            self.assertEqual(guide._automatic_input(row, spec), (raw, False))
            build.return_value.open.assert_called_once_with(url, timeout=15.0)
            response.read.assert_called_once_with(size + 1)
            self.assertEqual(guide._automatic_input(row, spec), (raw, True))
            self.assertEqual(build.call_count, 1)
            cache = root / "inputs" / digest
            cache.write_bytes(bytes(size))
            self.assertEqual(guide._automatic_input(row, spec), (raw, False))
            self.assertEqual(cache.read_bytes(), raw)
            self.assertIsNot(build.call_args_list[0].args[1].cookiejar, build.call_args_list[1].args[1].cookiejar)
            result = fw_fetcher.fetch_one(name)
            self.assertEqual(result["source"], "onedrive")
            self.assertNotIn("url", result)
            self.assertEqual((root / result["path"]).read_bytes(), raw)
            self.assertEqual(fw_fetcher.fetch_one(name)["status"], "already_ready")
            self.assertEqual(build.call_count, 3)
            response.read.return_value = bytes(size)
            self.assertEqual(fw_fetcher.fetch_one(name, force=True)["status"], "failed")
            self.assertEqual((root / result["path"]).read_bytes(), raw)

    def test_public_share_failures_do_not_fall_through_or_poison_the_cache(self):
        import fw_fetcher

        name = "v860iin_g3"
        root = guide.cache_dir()
        row = guide.target(name)
        size, _ = fw_fetcher._PUBLIC_INPUTS[name]
        digest = guide.devices.load(name).DEVICE["sha256"]
        spec = dict(base_kind="device", base_sha256=digest, base_size=size)
        with patch.object(fw_fetcher, "REPO", str(root)), patch.object(
                fw_fetcher, "_download_to_temp", side_effect=AssertionError("wrong source")), patch(
                "urllib.request.build_opener") as build:
            for status, length, body in ((200, None, b"<html>login</html>"), (200, size, bytes(size)),
                                         (200, size, bytes(size - 1)), (200, None, bytes(size + 1)),
                                         (200, size + 1, b""), (403, size, b"")):
                with self.subTest(status=status, length=length, actual=len(body)):
                    response = MagicMock(status=status, length=length)
                    response.read.return_value = body
                    build.return_value.open.return_value.__enter__.return_value = response
                    with self.assertRaisesRegex(ValueError, "OneDrive"):
                        guide._automatic_input(row, spec)
                    if length == size + 1 or status != 200:
                        response.read.assert_not_called()
                    self.assertFalse((root / "inputs" / digest).exists())
            build.return_value.open.side_effect = OSError("private redirect details")
            error = fw_fetcher.fetch_one(name)
            self.assertFalse(error["ok"])
            self.assertIn("OneDrive", error["error"])
            self.assertNotIn("private redirect", str(error))
            self.assertFalse((root / "inputs" / digest).exists())

    def test_public_share_rejects_unexpected_redirects(self):
        import fw_fetcher

        handler = fw_fetcher._ShareRedirect()
        req = urllib.request.Request("https://example.invalid/example")
        for url in ("http://onedrive.live.com/other", "https://onedrive.live.com.example.com/file",
                    "https://example.com/", "https://x@onedrive.live.com/", "https://onedrive.live.com:81/"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                handler.redirect_request(req, None, 302, "", {}, url)
        valid = "https://onedrive.live.com/file"
        self.assertEqual(handler.redirect_request(req, None, 302, "", {}, valid).full_url, valid)

    def test_n_shoe_revisions_are_exact_and_mount_bound(self):
        import fw_fetcher
        row = guide.target("x3pron")
        spec = dict(base_kind="device", base_size=1939048, base_sha256=local_patch.X3_PRO_SOURCES["x3pron"].digest)
        # A same-sized file is never sufficient, including a file in the cache.
        folder = guide.cache_dir() / "inputs"
        folder.mkdir()
        (folder / guide._N_CURRENT).write_bytes(bytes(1938720))
        with patch.object(fw_fetcher, "REPO", str(guide.cache_dir())), patch.object(
                fw_fetcher, "_download_to_temp", side_effect=OSError) as fetch:
            with self.assertRaises(ValueError):
                guide._automatic_input(row, spec)
            self.assertTrue(fetch.called)
        for name in ("x3pron", "x3pros"):
            with self.assertRaises(ValueError):
                guide._build(guide.target(name), bytes(1938720), panel=False)
        for mode in ("offline", "online"):
            self.post("prepare", dict(id="x3pron", mode=mode), 400)

    def test_signed_app_offline_inputs_require_exact_digest(self):
        import fw_fetcher
        root = guide.cache_dir()
        row = guide.target("ad100proii")
        raw = b"test local media"
        digest = local_patch.sha(raw)
        spec = dict(base_kind="device", base_size=len(raw), base_sha256=digest)
        path = root / "LumaFlash-Inputs" / digest
        path.parent.mkdir()
        for platform, exe in (("darwin", "LumaFlash.app/Contents/MacOS/LumaFlash"), ("win32", "LumaFlash.exe")):
            with patch.object(sys, "platform", platform), patch.object(sys, "executable", str(root / exe)), patch.object(
                    sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", str(root / "bundle"), create=True), patch.object(
                    fw_fetcher, "REPO", str(root)), patch.object(fw_fetcher, "get_sources", return_value={}):
                path.write_bytes(raw)
                self.assertEqual(guide._automatic_input(row, spec), (raw, True))
                path.write_bytes(bytes(len(raw)))
                with self.assertRaisesRegex(ValueError, "公开下载源"):
                    guide._automatic_input(row, spec)

    def test_ttl_requires_explicit_mount_and_version(self):
        import x3pro_native_ttl as ttl
        for name, mode, value in [("x3pros", "auto", True), ("x3pron", "file", True), ("x3pron", "auto", 1)]:
            with self.assertRaisesRegex(ValueError, "双芯片 TTL"):
                guide.prepare(dict(id=name, mode=mode, nativeTtl=value))
        old = ttl.get_spec("x3pron")
        current = ttl.get_spec("x3pron", source_sha=ttl._N_CURRENT_WORK_SHA)
        self.assertEqual(current.hs_spec.hs_img_size, 21792)
        self.assertEqual(old.hs_spec.hs_img_size, 22120)
        self.assertIs(ttl.get_spec("x3pron"), old)
        self.assertIs(ttl.get_spec("x3pros", source_sha=ttl._N_CURRENT_WORK_SHA), ttl.get_spec("x3pros"))
        for spec in (old, current):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                ttl._build_hotshoe_regions(spec, bytes(1939048))
        self.assertEqual(len({digest for outputs in (guide._N_OUTPUTS, guide._N_TTL_OUTPUTS)
                              for pair in outputs.values() for digest in pair}), 8)

    def test_n_output_identity_distinguishes_current_and_historical_images(self):
        current = set()
        for ttl, outputs in ((False, guide._N_OUTPUTS), (True, guide._N_TTL_OUTPUTS)):
            for variants in outputs.values():
                for panel, digest in zip((False, True), variants):
                    # The normalized hash alone is never an accepted file.
                    self.assertIsNone(guide._n_saved_output(digest, b""))
                    current.add(digest)
        legacy = guide._N_HISTORICAL_OUTPUTS
        # Include the four earlier linked images alongside the pre-motion builds.
        self.assertEqual((len(current), len(legacy)), (8, 52))
        for ttl in (False, True):
            for panel, count in ((False, 10), (True, 16)):
                self.assertEqual(list(legacy.values()).count((ttl, panel)), count)
        self.assertTrue(current.isdisjoint(legacy))
        for digest, (ttl, panel) in legacy.items():
            self.assertEqual(guide._n_saved_output(digest, b""), (ttl, panel, True))
        self.assertIsNone(guide._n_saved_output("0" * 64, b""))

    def test_n_shoe_preservation_and_working_length(self):
        mod = guide.devices.load("x3pron")
        for size in guide._N_INPUTS.values():
            data = bytes(guide._N_SHOE) + bytes([37]) * (size - guide._N_SHOE)
            for panel in (False, True):
                def apply(spec, device, raw, key, options):
                    self.assertEqual(options, {"native_ttl": False, "led_mgr": panel})
                    self.assertEqual(len(raw), mod.SPEC.image_size)
                    self.assertEqual(local_patch.sha(raw), spec.sha256)
                    return b"X" + raw[1:], []
                pos = guide._N_VERSION_OFFSETS[False, panel]
                version = mod.x3pro_family.version_text()
                data = data[:pos] + version + data[pos + len(version):]
                expected = b"X" + data[1:]
                pair = [None, None]
                pair[panel] = guide._n_digest(expected, False, panel)
                with patch.object(mod.x3pros_group, "apply_device", side_effect=apply), patch.dict(
                        guide._N_OUTPUTS, {local_patch.sha(data): pair}):
                    output, checks = guide._n_image(mod, data, panel)
                    self.assertEqual(output, expected)
                    self.assertTrue(all(ok for ok, _ in checks))
                    self.assertEqual(guide._n_saved_output(local_patch.sha(expected), expected), (False, panel, False))
                    for i in (0, pos, pos + len(version) - 1, len(expected) - 1):
                        bad = bytearray(expected)
                        bad[i] ^= 1
                        self.assertIsNone(guide._n_saved_output(local_patch.sha(bad), bad))
                    pair[panel] = "0" * 64
                    self.assertFalse(guide._n_image(mod, data, panel)[1][0][0])
                with patch.object(mod.x3pros_group, "apply_device", return_value=(bytes(mod.SPEC.image_size), [])):
                    with self.assertRaisesRegex(ValueError, "热靴"):
                        guide._n_image(mod, data, panel)

    def test_practice_roles_without_firmware_or_usb(self):
        from sim.firmware_store import FirmwareStore

        rows = guide.models()
        senders = {k for k, row in rows.items() if row["transmitter"]}
        receivers = {k for k, row in rows.items() if row["receiver"]}
        self.assertEqual(senders | receivers, set(rows))
        self.assertEqual((len(senders), len(receivers)), (102, 91))
        self.assertEqual({k: rows[k]["groups"] for k in senders if rows[k]["groups"] != "ABCDE"},
                         {"it32": "ABCD", "it32r": "ABCD", "it32_wz": "ABC", "v860iin_g3": "ABC"})
        pairs = {(name, "ad200") for name in senders}
        pairs.update(("x3pros", name) for name in receivers)
        with patch.object(FirmwareStore, "get_original", side_effect=AssertionError("unexpected firmware read")):
            for tx, rx in sorted(pairs):
                with self.subTest(sender=tx, receiver=rx):
                    last = rows[tx]["groups"][-1]
                    scene = dict(trigger=tx, lamp=rx, group=last, power="1/32",
                                 sendChannel=32, receiveChannel=32)
                    result = guide.simulate(scene)
                    self.assertTrue(result["received"])
                    self.assertEqual(result["fired"], not rows[rx]["relay"])
                    self.assertEqual((result["group"], result["power"]), (last, "1/32"))
                    if last != "E":
                        with self.assertRaises(ValueError):
                            guide.simulate({**scene, "group": "E"})
                    self.assertFalse(guide.simulate({**scene, "receiveChannel": 1})["received"])

    def test_pairing_source_conflicts_stop_before_preparation(self):
        import fw_official_feed
        with patch.object(guide, "_input", side_effect=AssertionError("file decoded")), \
                patch.object(fw_official_feed, "prepare", side_effect=AssertionError("loader started")), \
                patch.object(guide, "_offline", side_effect=AssertionError("delta loaded")), \
                patch.object(online, "OnlineFirmware", side_effect=AssertionError("network started")):
            for body in (
                dict(mode="local", pairingProfile="full-default", data="bad"),
                dict(mode="panel", pairingProfile="custom", pairingKey="A17C"),
                dict(mode="offline", pairingProfile="file-as-is"),
                dict(mode="online", pairingKey="A17C"),
                dict(mode="online", pairingProfile="local-package", pairingKey="A17C"),
                dict(mode="file", pairingProfile="local-package", data="bad"),
                dict(mode="full", pairingProfile="local-package"),
                dict(mode="full", pairingProfile="custom"),
                dict(mode="full", pairingProfile="full-default", pairingKey="A17C"),
                dict(mode="full", pairingProfile=None),
            ):
                with self.subTest(mode=body["mode"], profile=body.get("pairingProfile")):
                    result = self.post("prepare", {"id": "ad200", **body}, 400)
                    self.assertIn("配对", result["error"])
                    self.assertNotIn("token", result)
                    self.assertNotIn("A17C", json.dumps(result))

    def test_complete_default_and_explicit_custom_only_use_the_verified_full_source(self):
        import fw_official_feed
        from flasher import pairing

        row = guide.target("ad200")
        library = MagicMock()
        snapshot = library.active
        snapshot.catalog.targets = {row["id"]: {**row, "input_version": row["version"],
            "input_sha256": guide.devices.load(row["id"]).DEVICE["sha256"]}}
        snapshot.catalog.version = "test"
        snapshot.select.return_value = self.fw
        with patch.object(fw_official_feed, "library", return_value=library), \
                patch.object(online, "OnlineFirmware", side_effect=AssertionError("unexpected internet")):
            for profile, params, expected in (
                ("full-default", {}, f"{pairing.PUBLIC:04X}"),
                ("custom", {"pairingKey": "A17C"}, "A17C"),
            ):
                result = self.post("prepare", dict(id=row["id"], mode="full", pairingProfile=profile, **params))
                snapshot.select.assert_called_with(row["id"], False, expected)
                self.assertEqual(result["pairingProfile"], profile)
                self.assertEqual(result["digest"], self.fw.sha256)
                self.assertNotIn("A17C", json.dumps(result))
            self.post("prepare", dict(id=row["id"], mode="full", pairingProfile="custom", pairingKey="bad"), 400)
            self.assertEqual(snapshot.select.call_count, 2)

    def test_lightweight_full_source_requires_its_declared_profile_without_changing_mirror(self):
        import fw_official_feed
        from flasher import pairing

        row = guide.target("ad200")
        source = guide.devices.load(row["id"]).DEVICE["sha256"]
        output = self.fw.raw_bytes
        manifest = dict(schema=1, count=1, version="26.12.29.4", commit="a" * 40,
                        profile="author-default", pairing=f"{pairing.PUBLIC:04X}", targets=[{
                            **row, "model": row["name"], "input_version": row["version"],
                            "input_sha256": source,
                            "filename": self.fw.filename, "size": len(output), "sha256": self.fw.sha256,
                            "path": self.fw.filename, "url": "https://example.invalid/verified-native.bin",
                            "pairing_plan": {"source": self.fw.sha256},
                        }])
        downloads = []
        def fetch(url, _limit):
            if url == online.DEFAULT_SOURCE:
                return json.dumps(manifest).encode()
            self.assertEqual(url, PATCH_RELEASE + "LumaFlash-Firmware-26.12.29.4.zip")
            downloads.append(url)
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as z:
                z.writestr(self.fw.filename, output)
            return data.getvalue()
        client = online.OnlineFirmware(guide.cache_dir(), fetch)
        mirror = "https://example.invalid/user-mirror.json"
        client.preference.write_text(mirror)
        choice = dict(id=row["id"], mode="full", pairingProfile="full-default")
        with patch.object(fw_official_feed, "library", return_value=None), \
                patch.object(online, "OnlineFirmware", return_value=client), \
                patch.object(self.manager, "start_job") as start:
            old_pairing = manifest.pop("pairing")
            response = self.post("prepare", choice, 400)
            self.assertNotIn("token", response)
            self.assertFalse(downloads)
            self.assertFalse(guide._receipt(row, self.fw.sha256).exists())
            manifest["pairing"] = old_pairing
            good = self.post("prepare", choice)
            self.assertEqual(good["digest"], self.fw.sha256)
            self.assertEqual(good["pairingProfile"], "full-default")
            self.assertEqual(len(downloads), 1)

            # Re-read the same official lane when offline, without changing a mirror.
            with patch.object(client, "fetch", side_effect=OSError("offline")):
                self.assertTrue(self.post("prepare", choice)["offline"])
            self.assertEqual(client.preference.read_text(), mirror)

            # A cache read is not a new authority for the published declaration.
            cache = client.cache / (hashlib.sha256(online.DEFAULT_SOURCE.encode()).hexdigest() + ".json")
            before = cache.read_bytes()
            try:
                manifest.pop("pairing")
                cache.write_bytes(json.dumps(manifest).encode())
                with self.assertRaisesRegex(ValueError, "对应的更新包版本"):
                    client.load(online.DEFAULT_SOURCE, row["id"], self.fw.sha256, official=True)
            finally:
                cache.write_bytes(before)
            start.assert_not_called()

    def test_ready_token_requires_the_same_profile_before_save_scan_or_write(self):
        device = guide.devices.load("ad200").DEVICE
        with patch.dict(device, sha256=self.fw.sha256), \
                patch.object(guide, "_build", return_value=self.fw) as build:
            local = self.post("prepare", dict(mode="local", id="ad200",
                pairingProfile="local-package", data=encoded(sample())))
        build.assert_called_once()
        choice = dict(id="ad200", token=local["token"], pairingProfile=local["pairingProfile"])
        with patch.object(self.manager, "list_devices", side_effect=AssertionError("unexpected scan")) as scan, \
                patch.object(self.manager, "start_job", side_effect=AssertionError("unexpected write")) as start:
            for operation in ("save", "connect", "rehearse", "flash"):
                for wrong in ({}, {"pairingProfile": "full-default"}, {"pairingProfile": "custom"},
                              {"pairingProfile": "local-package", "pairingKey": "A17C"}):
                    result = self.post(operation, {"id": "ad200", "token": choice["token"], **wrong}, 400)
                    self.assertIn("配对", result["error"])
                    self.assertNotIn("A17C", json.dumps(result))
            scan.assert_not_called()
            start.assert_not_called()
        code, _, data, _ = jrequest(self.port, "/api/guide/save", "POST", choice)
        self.assertEqual((code, data), (200, sample()))
        self.finish(self.post("rehearse", choice))

    def test_files_remain_bound_to_the_model_and_expire(self):
        choice = self.selection()
        self.post("rehearse", {**choice, "id": "ad200a"}, 400)
        self.post("save", {**choice, "id": "x2ts"}, 400)
        code, _, data, _ = jrequest(self.port, "/api/guide/save", "POST", choice)
        self.assertEqual((code, data), (200, sample()))
        session = self.httpd.guide_session()
        session.lookup(choice).expires = 0
        self.post("save", choice, 400)
        self.post("rehearse", choice, 400)

    def test_rehearsal_is_virtual_even_with_a_connected_device(self):
        with patch.object(self.manager, "list_devices", side_effect=AssertionError("a rehearsal cannot scan")):
            result = self.post("rehearse", {**self.selection(), "force": True, "dry_run": False})
            self.assertTrue(result["simulated"])
            job = self.finish(result)
            self.assertEqual(job.device["backend"], "dry_run")

    def test_explicit_confirm_reprobe_and_single_use_with_bootloader(self):
        choice = self.selection()
        clock = _Clock()
        tx = _TimedHid(clock, v2_mode=False, device_id="")
        with patch.object(self.manager, "list_devices", return_value=[self.dev]) as scan, \
                patch.object(engine, "open_device_transport", return_value=tx) as opened, \
                patch.object(proto_g3, "time", clock):
            check = self.post("connect", choice)
            self.assertTrue(check["manual"])
            choice.update(confirmation=check["confirmation"], model="AD200 Pro")
            for flag in (False, "yes", 1):
                self.post("flash", {**choice, "confirmed": flag}, 400)
            self.post("flash", {**choice, "model": "AD200 Pro A", "confirmed": True}, 400)
            opened.assert_not_called()
            result = self.post("flash", {**choice, "confirmed": True})
            self.assertFalse(result["simulated"])
            self.finish(result)
            self.assertEqual(scan.call_count, 2)
            for call in scan.call_args_list:
                self.assertEqual(call.kwargs, dict(probe_g3=True, force_probe=True, allow_cached=False))
            self.assertEqual(tx.reconstructed_flash(self.fw.payload_size), self.fw.payload)
            self.post("flash", {**choice, "confirmed": True}, 400)
            opened.assert_called_once()

    def test_x3_legacy_status_over_http_and_cli(self):
        # Synthetic status frames, not a capture from a physical X3.
        class Legacy(_TimedHid):
            def _enqueue_resp(self, cmd, payload=b""):
                status = b"Godox"
                if cmd == 5:
                    index = len(self.blocks) - 1
                    if fault == "changed" and index == 1:
                        status = b""
                    if fault == "numbered" and index == 0:
                        status = b""
                    if fault == "bank" and index == 256:
                        cmd = 0x25
                if fault == "setup" and cmd == 3:
                    status += b"!"
                super()._enqueue_resp(cmd, status)

        rows = [guide.target("x3" + mount) for mount in "csnfol"]
        for row in rows:
            self.assertEqual((row["generation"], row["container"]), ("G3", False))
        image = sample() + bytes(range(256)) * 3982 + b"tail"
        path = Path(self.tmp.name) / rows[0]["base"]
        path.write_bytes(image)
        fw = guide.inspect_firmware(path)
        self.assertEqual(fw.format_id, "G3_RAW_BIN")
        for fault in ("http", "cli", "setup", "changed", "numbered", "bank"):
            clock = _Clock()
            tx = Legacy(clock, v2_mode=False, device_id="")
            with self.subTest(case=fault), patch.object(proto_g3, "time", clock), \
                    patch.object(engine, "open_device_transport", return_value=tx):
                if fault == "http":
                    with patch.object(guide, "prepare", return_value=(fw, "X3-C", False)):
                        token = self.post("prepare", {"id": "x3c"})["token"]
                    choice = dict(id="x3c", token=token)
                    with patch.object(self.manager, "list_devices", return_value=[self.dev]) as scan:
                        check = self.post("connect", choice)
                        self.assertTrue(check["manual"])
                        self.finish(self.post("flash", dict(choice, confirmed=True,
                            model=rows[0]["name"], confirmation=check["confirmation"])))
                        self.assertEqual(scan.call_count, 2)
                elif fault == "cli":
                    with patch("flasher.godox_flash.scan_devices", return_value=[self.dev]), \
                            patch("sys.stdout", io.StringIO()):
                        self.assertEqual(flash_cli(["flash", str(path)]), 0)
                else:
                    progress = []
                    with self.assertRaises(proto_g3.G3ProtocolError):
                        engine.flash_firmware(fw, self.dev, transport=tx, progress_cb=progress.append)
                    expected = {"setup": 0, "changed": 1, "numbered": 1, "bank": 256}[fault]
                    self.assertEqual(progress[-1].done_bytes, expected * 1024)
                    continue
                self.assertGreaterEqual(tx.probe_count, 2)
                self.assertTrue(tx.saw_presync_zero and tx.prepared and tx.started)
                self.assertEqual(tx.reconstructed_flash(len(image)), image)

    def test_unavailable_driver_differs_from_missing_device(self):
        choice = self.selection()
        with patch.object(self.manager, "list_devices", return_value=[]), \
                patch.object(self.manager, "scan_warnings", []):
            self.assertIn("没有找到", self.post("connect", choice, 400)["error"])
            self.manager.scan_warnings.append("G3 unavailable")
            self.assertIn("驱动", self.post("connect", choice, 400)["error"])

    def test_protocol_errors_keep_the_write_gate_and_show_useful_version_evidence(self):
        from dataclasses import replace
        choice = self.selection()
        cases = (
            (replace(self.dev, protocol="G2"), "设备和固件的升级方式不一致。", "设备说明中的升级方式"),
            (replace(self.dev, g3_v2=True, g3_device_id="AD200PRO"), "这台设备返回的硬件版本不符。", "本机升级记录")
        )
        with patch.object(self.manager, "start_job") as start:
            for device, prefix, hint in cases:
                with self.subTest(prefix=prefix), patch.object(self.manager, "list_devices", return_value=[device]):
                    doc = self.post("connect", choice, 400)
                    self.assertEqual(set(doc), {"ok", "error", "detail"})
                    self.assertEqual(doc["error"], doc["detail"])
                    self.assertTrue(doc["error"].startswith(prefix) and doc["error"].endswith("。"))
                    self.assertIn(hint, doc["error"])
                    self.assertNotIn("贴纸", doc["error"])
            start.assert_not_called()

    def test_ambiguous_devices_or_swaps_are_blocked(self):
        from dataclasses import replace
        choice = self.selection()
        swap = replace(self.dev, hardware_key="socket-2")
        with patch.object(self.manager, "list_devices", side_effect=[
                [self.dev, swap], [replace(self.dev, protocol="G2")],
                [replace(self.dev, g3_v2=True, g3_device_id="AD200PRO")], [self.dev], [swap]]), \
                patch.object(self.manager, "start_job") as start:
            for _ in range(3):
                self.post("connect", choice, 400)
            check = self.post("connect", choice)
            choice.update(confirmation=check["confirmation"], model="AD200 Pro", confirmed=True, force=True)
            self.assertIn("设备已经变化", self.post("flash", choice, 400)["error"])
            start.assert_not_called()

    def test_packaged_download_index_is_model_bound_and_offline(self):
        row = guide.target("ad200")
        body = dict(mode="file", id="ad200", filename=row["base"], data=encoded(sample()), pairingProfile="file-as-is")
        record = dict(pairing="D789", version="test", targets={"ad200": dict(
            input_sha256=guide.devices.load("ad200").DEVICE["sha256"], size=len(sample()),
            format=self.fw.format_id, sha256=self.fw.sha256)})
        with tempfile.TemporaryDirectory() as root, patch.object(sys, "_MEIPASS", root, create=True), \
                patch.object(online, "OnlineFirmware", side_effect=AssertionError("unexpected network")):
            index = Path(root) / "studio/firmware_release.json"
            index.parent.mkdir()
            self.post("prepare", body, 400)
            index.write_text(json.dumps(record))
            result = self.post("prepare", body)
            self.assertIn("D789", result["name"])
            self.assertEqual(self.fw.sha256, result["digest"])
            self.assertEqual(result["pairingProfile"], "file-as-is")
            self.post("prepare", dict(body, id="ad200a"), 400)
            self.post("prepare", dict(body, data=encoded(sample()[:-1] + b"x")), 400)
            record["targets"]["ad200"]["input_sha256"] = "f" * 64
            index.write_text(json.dumps(record))
            self.post("prepare", body, 400)

    def test_reimport_keeps_standard_help_only_for_verified_unified_images(self):
        from fw_official_feed import downloaded_label
        with tempfile.TemporaryDirectory() as root, patch.object(sys, "_MEIPASS", root, create=True):
            index = Path(root) / "studio/firmware_release.json"
            index.parent.mkdir()
            for did in guide.features.BUTTON_MODULE | guide.features.X3_PRO:
                row = guide.target(did)
                source = guide.devices.load(did).DEVICE["sha256"]
                entry = dict(input_sha256=source, size=self.fw.file_size,
                             format=self.fw.format_id, sha256=self.fw.sha256)
                for version, unified in (("26.12.29.3", False), ("26.12.29.4", True)):
                    index.write_text(json.dumps(dict(pairing="D789", version=version, targets={did: entry})))
                    details = {}
                    _, label = guide._existing(row, sample(), self.fw.filename, details=details)
                    self.assertEqual("LumaSync" in label, unified, did)
                    self.assertEqual(details, {"standardHelp": row["standardHelp"]} if unified else {}, did)
                details = {}
                self.assertIsNone(downloaded_label(row, self.fw, "f" * 64, details=details))
                self.assertFalse(details)
                if did in guide.features.BUTTON_MODULE:
                    index.unlink()
                    receipt = guide._receipt(row, self.fw.sha256)
                    receipt.parent.mkdir(parents=True, exist_ok=True)
                    receipt.write_bytes(b"panel")
                    guide._existing(row, sample(), self.fw.filename, details=details)
                    self.assertEqual(details, {"standardHelp": row["continuous"]})

    def test_full_downloads_import_without_receipts(self):
        # The native regression stage runs before packaging. Exercise the pinned
        # registry there, then replay every actual file in the release workflow.
        if not os.getenv("LUMAFLASH_FULL_TREE"):
            from types import SimpleNamespace
            from fw_official_feed import downloaded_label

            record = json.loads((ROOT / "scripts/firmware/release.json").read_bytes())
            self.assertEqual(record["targets"].keys(), guide.models().keys())
            for target, item in record["targets"].items():
                row = guide.target(target)
                source = guide.devices.load(target).DEVICE["sha256"]
                self.assertNotIn("linked", item)
                for field in ["sha256"]:
                    fw = SimpleNamespace(sha256=item[field], file_size=item["size"], format_id=item["format"])
                    label = downloaded_label(row, fw, source)
                    self.assertIsNotNone(label, target)
                    self.assertEqual("LumaSync" in label, bool(row["continuous"]))
            return
        tree = Path(os.environ["LUMAFLASH_FULL_TREE"])
        doc = json.loads((tree / "manifest.json").read_bytes())
        count = 0
        with patch.object(guide, "pack_path", return_value=guide.cache_dir() / "absent.zip"), \
                patch.object(online, "OnlineFirmware", side_effect=AssertionError("unexpected network")):
            for row in doc["targets"]:
                for img in (row, row.get("linked")):
                    if not img:
                        continue
                    with self.subTest(target=row["id"], image=img["filename"]):
                        raw = (tree / img["path"]).read_bytes()
                        fw, label, _ = guide.prepare(dict(mode="file", id=row["id"], filename=img["filename"],
                                                         data=encoded(raw)))
                        self.assertEqual(fw.raw_bytes, raw)
                        self.assertEqual(fw.sha256, img["sha256"])
                        self.assertIn("D789", label)
                        self.assertEqual("LumaSync" in label, bool(guide.features.continuous_help(row["id"])))
                        if row["id"] == "x3pron":
                            self.assertIn("热靴改动", label)
                        count += 1
        self.assertEqual(count, 129)

    def test_reject_forged_files_and_web_origins(self):
        for mode, file in (("file", sample()), ("panel", sample()), ("local", sample())):
            self.post("prepare", dict(id="ad200", mode=mode, filename="AD200pro_V1.60.bin",
                                       data=encoded(file)), 400)
        self.post("prepare", {"id": "x3pros", "mode": "panel", "data": "?"}, 400)
        self.post("prepare", {"id": "x3pros", "mode": "panel", "data": encoded(sample())}, 400)
        code, _, _, _ = jrequest(self.port, "/api/guide/flash", "POST", {},
                                  headers={"Origin": "https://example.org"})
        self.assertEqual(code, 403)

    def test_practice_identification_does_not_prepare_a_flash_job(self):
        body = dict(id="ad200", filename=self.fw.filename, data=encoded(sample()), mode="online")
        device = guide.devices.load("ad200").DEVICE
        with patch.object(self.httpd, "guide_session", side_effect=AssertionError("session access")), \
                patch.object(guide, "_online", side_effect=AssertionError("online access")):
            with patch.dict(device, sha256=self.fw.sha256):
                result = self.post("practice-profile", body)
                self.assertEqual(result["firmware"], "original")
                self.assertNotIn("token", result)
                token = result["imageToken"]
                table = self.httpd.practice_files
                self.assertEqual(table.lookup(token, "ad200", "original").image, sample())
                for model, mode in (("ad200a", "original"), ("ad200", "patched")):
                    with self.assertRaises(ValueError):
                        table.lookup(token, model, mode)
                with patch("sim.practice.time.monotonic", return_value=float("inf")):
                    with self.assertRaises(ValueError):
                        table.lookup(token, "ad200", "original")
            receipt = guide._receipt(guide.target("ad200"), self.fw.sha256)
            receipt.parent.mkdir(parents=True, exist_ok=True)
            receipt.write_text("local", encoding="ascii")
            identified = self.post("practice-profile", body)
            self.assertEqual(identified["firmware"], "patched")
            self.assertNotIn("imageToken", identified)
            self.post("practice-profile", dict(body, id="ad200a"), 400)
            self.post("practice-profile", dict(body, data=encoded(sample() + b"x")), 400)

    def test_same_model_uses_independent_selected_images(self):
        from sim.practice import Selection
        from sim.tier3_model import ProtocolModelNode
        files = self.httpd.practice_files
        sender = dict(model="x3pros", channel=1, radioId=0, firmware="original")
        lamp = dict(sender, model="ad300", group="A")
        images = [b"first", b"second"]
        lamps = [dict(lamp, imageToken=files.remember(Selection(
            "ad300", "original", data, hashlib.sha256(data).hexdigest()))) for data in images]
        seen = []

        def adapter(name, model, store, **kwargs):
            seen.append(store.get_image(model, "original")[0])
            node = ProtocolModelNode(name, model, store, **kwargs)
            node.sync_from_firmware = False
            return node

        scene = dict(sender=sender, lamps=lamps + [lamp], powers={"A": "1/8"})
        with patch("sim.practice.Tier2UnicornNode", side_effect=adapter):
            result = self.post("simulate", scene)
        self.assertEqual(seen, images)
        self.assertEqual([r["execution"] for r in result["lamps"]], ["fallback", "fallback", "model"])
        self.assertEqual(result["sender"]["execution"], "model")
        self.post("simulate", dict(scene, lamps=[dict(lamps[0], model="ad100")]), 400)
        self.post("simulate", dict(scene, lamps=[dict(lamp, imageToken="missing")]), 400)

    def test_windows_practice_preserves_file_identity_in_private_pipes(self):
        import practice_worker
        from sim.practice import Selection, Selections
        files = Selections()
        scene = dict(model="ad200", firmware="original", channel=5, radioId=12, group="A")
        sender = dict(model="x3pros", firmware="original", channel=5, radioId=12)
        images = [b"one", b"two"]
        items = [Selection("ad200", "original", data, local_patch.sha(data)) for data in images]
        lamps = [dict(scene, imageToken=files.remember(item), filename="never-send.bin") for item in items]
        body = dict(sender=sender, lamps=lamps, powers={"A": "1/8"})
        result = dict(simulated=True, sender=dict(execution="model"),
                      lamps=[dict(execution="radio", digest=item.digest) for item in items])
        root = guide.cache_dir()
        with patch.object(sys, "platform", "win32"), patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "_MEIPASS", str(root), create=True), \
                patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True), \
                patch.object(practice_worker.subprocess, "run") as run:
            run.return_value.stdout = json.dumps(result).encode()
            self.assertEqual(guide.simulate(body, files), result)
            args, options = run.call_args
            self.assertEqual(args[0][0], str(root / "LumaFlashSim.exe"))
            self.assertIn("-I", args[0])
            self.assertNotIn("shell", options)
            header, raw = options["input"].split(b"\n", 1)
            self.assertEqual(raw, b"onetwo")
            self.assertEqual(json.loads(header), [dict(sender=sender, lamps=[scene, scene], powers=body["powers"]),
                                                  [[1, 3], [2, 3]]])
            self.assertNotIn("imageToken", str(run.call_args))
            self.assertNotIn("never-send.bin", str(run.call_args))
            run.reset_mock()
            with self.assertRaises(ValueError):
                guide.simulate(dict(body, lamps=[dict(lamps[0], model="ad100")]), files)
            with self.assertRaises(ValueError):
                guide.simulate(dict(body, lamps=[dict(scene, imageToken="expired")]), files)
            self.assertEqual(guide.simulate(dict(body, lamps=[scene]), files)["lamps"][0]["execution"], "model")
            run.assert_not_called()

    def test_windows_practice_fault_falls_back_without_retrying_native_code(self):
        import practice_worker
        from sim.practice import Selection, Selections
        files = Selections()
        image = Selection("ad200", "original", b"demo", local_patch.sha(b"demo"))
        sender = dict(model="x3pros", firmware="original", channel=1, radioId=0)
        lamp = dict(sender, model="ad200", group="A")
        body = dict(sender=sender, lamps=[dict(lamp, imageToken=files.remember(image)), dict(lamp, group="B")],
                    powers={"A": "1/8"})
        with patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True), \
                patch.object(practice_worker.subprocess, "run") as run, \
                patch("sim.practice.SelectedStore.get_image", side_effect=AssertionError("native retry")):
            for err in (subprocess.CalledProcessError(1, "sim"), subprocess.TimeoutExpired("sim", 90),
                        FileNotFoundError(), None):
                run.side_effect = err
                run.return_value.stdout = b"{}"
                result = practice_worker.simulate_isolated(body, files, guide.cache_dir())
                self.assertEqual(result["sender"]["execution"], "model")
                self.assertEqual([r["execution"] for r in result["lamps"]], ["fallback", "model"])
                self.assertEqual(result["lamps"][0]["digest"], image.digest)
                self.assertEqual([r["power"] for r in result["lamps"]], ["1/8", None])
            self.assertEqual(run.call_count, 4)

    def test_shared_rig(self):
        from sim.firmware_store import FirmwareStore

        sender = dict(model="x3pros", channel=32, radioId=99, firmware="original")
        lamp = dict(sender, model="ad200", group="A")
        bank = {"A": "1/8", "B": "1/32"}
        lamps = [lamp, dict(lamp, group="B"), dict(lamp, group="C"),
                 dict(lamp, channel=1), dict(lamp, radioId=0),
                 dict(lamp, firmware="paired"), dict(lamp, model="x1rc")]
        scene = dict(sender=sender, lamps=lamps, powers=bank)
        with patch.object(FirmwareStore, "get_original", side_effect=AssertionError("firmware read")):
            result = self.post("simulate", scene)["lamps"]
            self.assertEqual([r["power"] for r in result], ["1/8", "1/32", None, None, None, None, "1/8"])
            self.assertEqual([r["reason"] for r in result[2:5]], ["已收到关组指令", "频道不同", "无线 ID 不同"])
            self.assertTrue(result[-1]["received"] and not result[-1]["fired"])
            paired = dict(scene, sender=dict(sender, firmware="paired"))
            isolated = self.post("simulate", paired)["lamps"]
            # Selecting wireless ID 99 does not select the legacy ID=99 build.
            self.assertFalse(isolated[0]["fired"])
            self.assertTrue(isolated[5]["fired"])
            self.assertFalse(self.post("simulate", scene)["lamps"][5]["fired"])
        for change in (dict(lamps=[]), dict(lamps=[lamp] * 33), dict(lamps=[None]),
                       dict(lamps=[dict(lamp, localPower="2/1")]),
                       dict(lamps=[dict(lamp, model="x3pros")]), dict(lamps=[dict(lamp, group="F")]),
                       dict(sender=dict(sender, radioId=False)), dict(sender=dict(sender, channel=33)),
                       dict(sender=dict(sender, firmware="unknown")), dict(powers={}),
                       dict(powers={"A": "2/1"}), dict(sender=dict(sender, model="it32"), powers={"E": "1/8"})):
            self.post("simulate", dict(scene, **change), 400)

    def test_rig_model_coverage(self):
        sender = dict(model="x3pros", channel=1, radioId=0, firmware="original")
        lamp = dict(sender, model="ad200", group="A")
        bank = {"A": "1/8", "B": "1/32"}
        for model, row in guide.models().items():
            if row["transmitter"]:
                with self.subTest(sender=model):
                    # Start every head in M. Disabled rows must be silenced by
                    # a received OFF frame, while untouched rows keep local M.
                    scene = dict(sender=dict(sender, model=model), powers=bank,
                                 lamps=[dict(lamp, group=g, localPower="1/4") for g in "ABCDE"])
                    for g, result in zip("ABCDE", guide.simulate(scene)["lamps"], strict=True):
                        controlled = g in row["groups"]
                        self.assertEqual(result["controlled"], controlled)
                        self.assertEqual(result["power"], bank.get(g) if controlled else "1/4")
                        self.assertEqual(result["fired"], g in bank or not controlled)
        for mode in ("original", "patched", "paired"):
            lamps = [dict(lamp, model=k, firmware=mode) for k, r in guide.models().items() if r["receiver"]]
            for start in range(0, len(lamps), 32):
                batch = lamps[start:start + 32]
                scene = dict(sender=dict(sender, firmware=mode), powers=bank, lamps=batch)
                result = guide.simulate(scene)["lamps"]
                self.assertEqual([r["power"] for r in result], ["1/8"] * len(batch))

    def test_virtual_channel_and_invalid_controls(self):
        args = dict(trigger="x3pros", lamp="ad200a", group="C", power="1/32",
                    sendChannel=2, receiveChannel=2)
        match = self.post("simulate", args)
        self.assertEqual((match["simulated"], match["fired"], match["power"]), (True, True, "1/32"))
        self.assertFalse(self.post("simulate", {**args, "sendChannel": 4})["fired"])
        relay = self.post("simulate", {**args, "lamp": "x1rc"})
        self.assertTrue(relay["relay"] and relay["received"])
        self.assertFalse(relay["fired"])
        self.assertTrue(self.post("simulate", {**args, "lamp": "p2400"})["fired"])
        for change in ({"sendChannel": True}, {"receiveChannel": 33}, {"group": "F"},
                       {"trigger": "ad200"}, {"lamp": "x1tc"}, {"power": "1/0"}):
            self.post("simulate", {**args, **change}, 400)

    def test_offline_archive_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / guide.PACK
            p.write_bytes(b"not a package")
            with patch.object(guide, "pack_path", return_value=p):
                self.post("prepare", {"id": "ad200", "mode": "offline"}, 400)

    def test_panel_is_explicit_and_rehearsable_for_both_release_paths(self):
        base = struct.pack("<II", 0x20004000, 0x08020101) + bytes(2040)
        normal, linked = base[:-1] + b"\x01", base[:-1] + b"\x02"
        delta = local_patch.encode(base, normal)
        panel = local_patch.encode(base, linked)
        info = guide.models()["x3pros"]
        spec = dict(base_size=len(base), base_name=info["base"], base_kind="device",
                    base_sha256=local_patch.sha(base), filename="x3pros.lfp", format="LFP1",
                    size=len(delta), sha256=local_patch.sha(delta))
        row = dict(id="x3pros", model=info["name"], mount="S", input_version=info["version"],
                   source=info["base"], catalog_matched=True,
                   filename="x3pros.bin", input_sha256=local_patch.sha(base), patch=spec,
                   generation="G3", sha256=local_patch.sha(normal), size=len(normal),
                   lumasync=dict(format="LFP1", data=encoded(panel),
                                 sha256=local_patch.sha(linked), patch_sha256=local_patch.sha(panel)))
        full, doc = companion_catalogs(row)
        with tempfile.TemporaryDirectory() as cache:
            backup = Path(cache) / "backup.zip"
            with zipfile.ZipFile(backup, "w") as z:
                z.writestr("manifest.json", json.dumps(doc))
                z.writestr("patches/x3pros.lfp", delta)
            def fetch(url, limit):
                if url == online.DEFAULT_SOURCE:
                    return json.dumps(full).encode()
                if url == PATCH_RELEASE + "LumaFlash-patches.json":
                    return json.dumps(doc).encode()
                self.assertEqual(url, PATCH_RELEASE + "LumaFlash-26.12.29.4.zip")
                return backup.read_bytes()
            client = online.OnlineFirmware(cache, fetch)
            source = local_patch.X3_PRO_SOURCES["x3pros"]._replace(size=len(base), digest=local_patch.sha(base))
            with patch.dict(local_patch.X3_PRO_SOURCES, {"x3pros": source}), \
                    patch.dict(guide.devices.load("x3pros").DEVICE, {"sha256": local_patch.sha(base)}), \
                    patch.object(guide, "pack_path", return_value=backup), \
                    patch.object(guide, "PACK_SHA", local_patch.sha(backup.read_bytes())), \
                    patch.object(online, "OnlineFirmware", side_effect=lambda _: client):
                with patch.object(guide, "_automatic_input", return_value=(base, True)):
                    auto = self.post("prepare", dict(id="x3pros", mode="auto", panel=True))
                    self.assertEqual(auto["digest"], local_patch.sha(linked))
                    self.assertTrue(auto["offline"])
                    self.post("rehearse", dict(id="x3pro", token=auto["token"]), 400)
                # Parallel editions remain import-only, never a standard online candidate.
                self.post("prepare", dict(id="x3pros", mode="online", panel=True, pairingProfile="local-package"), 400)
                for mode in ("offline",):
                    args = dict(id="x3pros", mode=mode, panel=True, pairingProfile="local-package")
                    need = self.post("prepare", args)["required"]
                    self.assertEqual(need["base_size"], spec["base_size"])
                    self.assertNotIn("base_sha256", need)
                    self.assertNotIn("base_name", need)
                    if mode == "online":
                        self.assertEqual(need["revision"], local_patch.sha(linked))
                        self.post("prepare", dict(args, revision=row["sha256"], data=encoded(base)), 400)
                    self.post("prepare", dict(args, data=encoded(normal)), 400)
                    selected = self.post("prepare", dict(args, data=encoded(base), revision=need.get("revision")))
                    self.assertEqual(selected["digest"], local_patch.sha(linked))
                    self.assertIn("LumaSync", selected["name"])
                    self.finish(self.post("rehearse", dict(id="x3pros", token=selected["token"],
                                                       pairingProfile="local-package")))
                    ordinary = self.post("prepare", dict(args, data=encoded(base), panel=False))
                    self.assertEqual(ordinary["digest"], local_patch.sha(normal))
                    self.assertNotIn("LumaSync", ordinary["name"])
                    self.assertIn("普通版", ordinary["name"])
                    imported = self.post("prepare", dict(id="x3pros", mode="file", data=encoded(normal)))
                    self.assertIn("普通版", imported["name"])
                    self.assertNotIn("LumaSync", imported["name"])
                guide._receipt(row, local_patch.sha(linked)).unlink()
                reopened = self.post("prepare", dict(id="x3pros", mode="file", data=encoded(linked)))
                self.assertIn("LumaSync", reopened["name"])
                row.pop("lumasync")
                self.post("prepare", dict(id="x3pros", mode="online", panel=True), 400)
        for values in [dict(id="ad200", panel=True), dict(id="x3pros", panel="false")]:
            self.post("prepare", dict(values, mode="online"), 400)

    def _ad200_catalogs(self):
        raw = bytearray(sample())
        raw[-1] = 1
        output = sample()
        base = bytes(raw)
        digest = hashlib.sha256(output).hexdigest()
        change = local_patch.encode(base, output)
        info = guide.models()["ad200"]
        patch_info = dict(base_size=len(base), base_name=info["base"], base_kind="device",
                          base_sha256=local_patch.sha(base), filename="ad200.lfp", format="LFP1",
                          size=len(change), sha256=local_patch.sha(change))
        row = dict(id="ad200", model=info["name"], mount=info["mount"], input_version=info["version"],
                   filename="AD200pro.bin", input_sha256=local_patch.sha(base), patch=patch_info,
                   generation="G3", sha256=digest, size=len(output))
        full, doc = companion_catalogs(row)
        return full, doc, base, output, change

    def test_online_manifest_binding_and_local_file_never_uploaded(self):
        full, doc, base, output, change = self._ad200_catalogs()
        digest = local_patch.sha(output)
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("patches/ad200.lfp", change)
        urls = []

        def fetch(url, limit):
            urls.append(url)
            if url == online.DEFAULT_SOURCE:
                return json.dumps(full).encode()
            if url == PATCH_RELEASE + "LumaFlash-patches.json":
                return json.dumps(doc).encode()
            self.assertEqual(url, PATCH_RELEASE + "LumaFlash-26.12.29.4.zip")
            return data.getvalue()

        with tempfile.TemporaryDirectory() as cache:
            client = online.OnlineFirmware(cache, fetch)
            mirror = "https://example.org/selected-mirror.json"
            client.preference.write_text(mirror)
            self._online_import(client, doc, digest, output, base, urls)
            self.assertEqual(client.preference.read_text(), mirror)
            self.assertEqual(set(urls), {online.DEFAULT_SOURCE, PATCH_RELEASE + "LumaFlash-patches.json",
                                         PATCH_RELEASE + "LumaFlash-26.12.29.4.zip"})

    def test_patch_catalog_stays_bound_to_the_official_release(self):
        full, doc, *_ = self._ad200_catalogs()
        row = doc["targets"][0]
        sources = {online.DEFAULT_SOURCE: full, PATCH_RELEASE + "LumaFlash-patches.json": doc}
        with tempfile.TemporaryDirectory() as cache:
            client = online.OnlineFirmware(cache, lambda url, limit: json.dumps(sources[url]).encode())
            self.assertFalse(client.patch_catalog()["offline"])
            for mismatch in (dict(commit=None), dict(pairing="A17C"), dict(version="demo")):
                with self.subTest(mismatch=mismatch), patch.dict(full, mismatch):
                    with self.assertRaisesRegex(ValueError, "完整固件清单"):
                        client.patch_catalog()
            for mismatch in (dict(version="27.1.3.1"), dict(commit="d" * 40), dict(pairing="A17C"),
                             dict(targets=[dict(row, board="other")]), dict(targets=[dict(row, mount="N")]),
                             dict(targets=[dict(row, sha256="f" * 64)])):
                with self.subTest(mismatch=mismatch), patch.dict(doc, mismatch):
                    with self.assertRaisesRegex(ValueError, "不匹配"):
                        client.patch_catalog()
            # An invalid release must not replace the previously verified catalog.
            with patch.object(client, "fetch", side_effect=OSError("offline")):
                cached = client.patch_catalog()
                self.assertTrue(cached["offline"])
                self.assertEqual(cached["version"], doc["version"])
            # A new full release may become visible before the corresponding ZIP.
            with patch.dict(full, version="27.1.4"):
                def during_publish(url, limit):
                    if url == online.DEFAULT_SOURCE:
                        return json.dumps(full).encode()
                    self.fail("A mismatched version must stop before downloading its companion")
                with patch.object(client, "fetch", side_effect=during_publish):
                    with self.assertRaisesRegex(ValueError, "版本与清单不符"):
                        client.patch_catalog()

    def _online_import(self, client, doc, digest, output, base, urls):
        with \
                patch.dict(guide.devices.load("ad200").DEVICE, {"sha256": local_patch.sha(base)}), \
                patch.object(online, "OnlineFirmware", side_effect=lambda _: client):
            from flasher.online import _parse
            _parse(json.dumps(doc).encode())
            args = dict(id="ad200", mode="online")
            required = self.post("prepare", args)["required"]
            self.assertEqual(required["revision"], digest)
            self.post("prepare", {**args, "data": encoded(output), "revision": digest}, 400)
            self.post("prepare", {**args, "data": encoded(base), "revision": "bad"}, 400)
            result = self.post("prepare", {**args, "data": encoded(base), "revision": digest})
            self.assertEqual(result["digest"], digest)
            reopen = dict(id="ad200", mode="file", filename="AD200pro.bin", data=encoded(output))
            self.assertEqual(self.post("prepare", reopen)["digest"], digest)
            # A packaged desktop app also has an offline bundle. Here it has
            # a different input revision, even though the output hash agrees.
            row = doc["targets"][0]
            older = {**row, "patch": {**row["patch"], "base_sha256": "f" * 64}}
            with patch.object(guide, "pack_path", return_value=Path(__file__)), \
                    patch.object(guide, "_bundle", return_value=(b"", {"targets": [older]})):
                self.assertEqual(self.post("prepare", reopen)["digest"], digest)
                guide._receipt(row, digest).unlink()
                self.post("prepare", reopen, 400)
            self.post("prepare", {**reopen, "id": "ad200a"}, 400)
            self.post("prepare", {**reopen, "data": encoded(output[:-1] + b"\x7f")}, 400)
            self.assertTrue(urls)


if __name__ == "__main__":
    unittest.main()
