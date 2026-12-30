"""Exercise the everyday Studio route and the real G3 writer on five virtual lamps.

Supply --image and --previous-library to replay actual review and historical
files. Without arguments the complete offline regression uses the source build
and the five pinned RC9 baselines. No USB enumeration or connection is allowed.
"""
from __future__ import annotations

import base64
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "studio"), str(ROOT / "keypatch"), str(ROOT), str(ROOT / "scripts")]
import devices
import guide
import server
import v100_image
from firmware_release import DEFAULT_INPUTS
from families import v100_single
from flasher import engine, proto_g3
from flasher.tests.test_catalog_flash import _Clock, _TimedHid
from flasher.usb_transport import DeviceInfo
from studio.tests.test_api import jrequest

IMAGE = PREVIOUS = None


def upload(raw, name="unlisted-nightly.bin", target="v100"):
    return dict(id=target, mode="file", filename=name, pairingProfile="file-as-is",
                data=base64.b64encode(raw).decode("ascii"))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def replay_library(previous):
    """Read the actual local files for each end of an upgrade and recovery."""
    inputs = Path(os.environ.get("GODOX_DATA_DIR") or DEFAULT_INPUTS)
    before, restore = {}, {}
    with zipfile.ZipFile(previous) as z:
        rows = {r["id"]: r for r in json.loads(z.read("manifest.json"))["targets"]}
        for did in v100_image.MODELS:
            row = rows[did]
            raw = z.read(row["path"])
            if len(raw) != row["size"] or sha(raw) != row["sha256"]:
                raise ValueError("Historical library file damaged")
            before[did] = raw
            device = devices.load(did).DEVICE
            restore[did] = (inputs / device["image"]).read_bytes()
            if sha(restore[did]) != device["sha256"]:
                raise ValueError("Unexpected recovery fixture")
    return before, restore


class Desktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not __debug__:
            raise RuntimeError("The G3 protocol simulator requires assertions")
        inputs = Path(os.environ.get("GODOX_DATA_DIR") or DEFAULT_INPUTS)
        if not (inputs / devices.load("v100c").DEVICE["image"]).is_file() and IMAGE is None:
            raise unittest.SkipTest("No V100 inputs")
        with patch.dict(os.environ, {"LUMAFLASH_BASELINES": str(inputs / "baselines")}):
            built = v100_single.build(inputs)
            cls.custom = v100_single.build(inputs, 0xA17C)
        cls.image = IMAGE.read_bytes() if IMAGE else built
        if cls.image != built:
            raise ValueError("The supplied file is not the reviewed build")
        if PREVIOUS:
            cls.before, cls.stock = replay_library(PREVIOUS)
        else:
            with patch.dict(os.environ, {"LUMAFLASH_BASELINES": str(inputs / "baselines")}):
                cls.before = v100_single.sources(inputs)
            cls.stock = {d: (inputs / devices.load(d).DEVICE["image"]).read_bytes() for d in v100_image.MODELS}
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.httpd = server.make_server("127.0.0.1", 0, builds_dir=cls.tmp.name)
        cls.port = cls.httpd.server_port
        cls.worker = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.worker.join(5)

    def setUp(self):
        for guard in (patch.dict(os.environ, {"LUMAFLASH_CACHE_DIR": self.tmp.name}),
                      patch.object(engine, "scan_devices", side_effect=AssertionError("No USB")),
                      patch.object(engine, "open_device_transport", side_effect=AssertionError("No USB")),
                      patch.object(guide.online, "download", side_effect=AssertionError("No network"))):
            guard.start()
            self.addCleanup(guard.stop)
        self.manager = self.httpd.get_flasher_manager()
        self.dev = DeviceInfo("one", "G3", 0x0483, 0x572B, "mock", "mock://only", "HID", hardware_key="port")

    def post(self, op, obj, status=200):
        code, doc, _, _ = jrequest(self.port, "/api/guide/" + op, "POST", obj)
        self.assertEqual(code, status, doc)
        self.assertEqual(doc["ok"], status == 200)
        return doc

    def prepare(self, raw, name="unlisted-nightly.bin"):
        item = self.post("prepare", upload(raw, name))
        self.assertEqual(item["digest"], sha(raw))
        self.assertEqual(item["size"], len(raw))
        self.assertEqual(item.get("singleContact", False), v100_image.detected(raw))
        choice = dict(id="v100", token=item["token"], pairingProfile=item["pairingProfile"])
        code, _, saved, _ = jrequest(self.port, "/api/guide/save", "POST", choice)
        self.assertEqual(code, 200)
        self.assertEqual(sha(saved), sha(raw))
        return choice

    def finish(self, result, status="done"):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = self.manager.get_job(result["job"])
            if job.status in ("done", "error", "cancelled"):
                self.assertEqual(job.status, status, job.error)
                return job
            time.sleep(0.01)
        self.fail("Studio job did not finish")

    def transfer(self, choice, device, raw):
        clock = _Clock()
        tx = _TimedHid(clock)
        with patch.object(engine, "scan_devices", return_value=[device]) as scan, \
                patch.object(engine, "open_device_transport", return_value=tx) as opened, \
                patch.object(proto_g3, "time", clock):
            confirmed = self.post("connect", choice)
            opened.assert_not_called()
            request = dict(choice, confirmation=confirmed["confirmation"], model=v100_image.TITLE)
            self.post("flash", request, 400)
            opened.assert_not_called()
            result = self.post("flash", dict(request, confirmed=True))
            self.assertFalse(result["simulated"])
            job = self.finish(result)
            self.assertEqual(job.result["bytes_written"], len(raw))
            self.assertEqual(scan.call_count, 2)
            self.assertTrue(all(call.kwargs["force_probe"] for call in scan.call_args_list))
            opened.assert_called_once()
            self.assertGreaterEqual(tx.probe_count, 2)
            self.assertTrue(tx.prepared and tx.started)
            self.assertEqual(len(tx.blocks), (len(raw) + 1023) // 1024)
            self.assertEqual(sha(tx.reconstructed_flash(len(raw))), sha(raw))
            self.post("flash", dict(request, confirmed=True), 400)
        return len(tx.blocks)

    def test_upgrade_and_restore(self):
        code, doc, _, _ = jrequest(self.port, "/api/guide/models")
        self.assertEqual(code, 200)
        self.assertEqual(doc["v100Single"], guide.target("v100"))
        self.assertFalse(doc["v100Single"]["mount"] or doc["v100Single"]["board"])
        for did in v100_image.MODELS:
            with self.subTest(model=did):
                # The lamp's body is fixed throughout each round. The Legacy
                # transport has no A1. Product and cached model hints vary.
                saved = self.before[did]
                dev = replace(self.dev, id=did, hardware_key="port-" + did)
                stale = replace(dev, g3_device_id="other", product_string="other")
                old = self.transfer(self.prepare(saved), stale, saved)
                blocks = []
                for hint in ("", did.upper(), "V100F" if did != "v100f" else "V100C", "other"):
                    named = replace(dev, product_string=hint, g3_device_id=hint)
                    choice = self.prepare(self.image, IMAGE.name if IMAGE else v100_single.FILENAME)
                    virtual = self.post("rehearse", choice)
                    self.assertTrue(virtual["simulated"])
                    self.assertEqual(self.finish(virtual).device["backend"], "dry_run")
                    blocks.append(self.transfer(choice, named, self.image))
                self.assertEqual(blocks, [992] * 4)
                restored = self.transfer(self.prepare(self.stock[did]), stale, self.stock[did])
                again = self.transfer(self.prepare(saved), dev, saved)
                self.assertEqual(old, again)
                self.assertEqual(restored, (len(self.stock[did]) + 1023) // 1024)
                print(json.dumps(dict(id=did, single=sha(self.image), blocks=blocks, recovery=True)), flush=True)

    def test_offline_custom_and_damage(self):
        choice = self.prepare(self.custom, "custom-version-beta.bin")
        self.transfer(choice, self.dev, self.custom)
        for did in v100_image.MODELS:
            self.assertEqual(self.post("prepare", upload(self.image, "renamed.bin", did))["digest"], sha(self.image))
        for pos in (0, v100_image.CALL, v100_image.OFFSET, v100_image.DIGEST, -1):
            broken = bytearray(self.image)
            broken[pos] ^= 1
            self.post("prepare", upload(broken), 400)
        for raw in (self.image[:-1], self.image[:v100_image.OFFSET], self.image + b"\xff",
                    self.image[:1024], guide.inspect_firmware(self.image).payload[:256] + bytes(2048)):
            self.post("prepare", upload(raw), 400)
        self.post("prepare", upload(self.image, target="v1midc"), 400)
        self.post("prepare", dict(upload(self.image), pairingKey="A17C"), 400)

    def test_protocol_and_device_change_before_erase(self):
        choice = self.prepare(self.image)
        for bad in (replace(self.dev, g3_v2=True, g3_device_id="V100"),
                    replace(self.dev, protocol="G2"), replace(self.dev, driver_status="error"),
                    replace(self.dev, pid=0x0000)):
            with patch.object(engine, "scan_devices", return_value=[bad]):
                self.post("connect", choice, 400)
        with patch.object(engine, "scan_devices", return_value=[self.dev, self.dev]):
            self.post("connect", choice, 400)
        changed = replace(self.dev, hardware_key="different port")
        with patch.object(engine, "scan_devices", side_effect=[[self.dev], [changed]]):
            proof = self.post("connect", choice)
            self.post("flash", dict(choice, confirmation=proof["confirmation"],
                                    model=v100_image.TITLE, confirmed=True), 400)
        clock = _Clock()
        tx = _TimedHid(clock, v2_mode=True, device_id="V100")
        with patch.object(engine, "scan_devices", return_value=[self.dev]), \
                patch.object(engine, "open_device_transport", return_value=tx), \
                patch.object(proto_g3, "time", clock):
            proof = self.post("connect", choice)
            result = self.post("flash", dict(choice, confirmation=proof["confirmation"],
                                            model=v100_image.TITLE, confirmed=True))
            self.finish(result, "error")
            self.assertFalse(tx.prepared or tx.started or tx.blocks)

    def test_interrupted_write_requires_fresh_confirmation(self):
        class Fault(_TimedHid):
            def _enqueue_resp(self, cmd, payload=b""):
                # At the first bank boundary neither 05 nor 15 is returned.
                super()._enqueue_resp(0x55 if len(self.blocks) == 257 else cmd, payload)

        choice = self.prepare(self.image)
        clock = _Clock()
        tx = Fault(clock)
        with patch.object(engine, "scan_devices", return_value=[self.dev]), \
                patch.object(engine, "open_device_transport", return_value=tx) as opened, \
                patch.object(proto_g3, "time", clock):
            proof = self.post("connect", choice)
            request = dict(choice, confirmation=proof["confirmation"], model=v100_image.TITLE, confirmed=True)
            self.finish(self.post("flash", request), "error")
            self.assertEqual(len(tx.blocks), 257)
            self.post("flash", request, 400)
            opened.assert_called_once()
        self.assertEqual(self.transfer(self.prepare(self.image), self.dev, self.image), 992)


if __name__ == "__main__":
    for flag in ("--image", "--previous-library"):
        if flag in sys.argv:
            pos = sys.argv.index(flag)
            path = Path(sys.argv[pos + 1])
            if flag == "--image":
                IMAGE = path
            else:
                PREVIOUS = path
            del sys.argv[pos:pos + 2]
    unittest.main()
