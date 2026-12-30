import base64
import hashlib
import io
import json
import struct
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from flasher import DeviceInfo, flash_firmware
from flasher import local_patch
from flasher.firmware_probe import pack_g3_v2_container
from flasher.online import OnlineFirmware
from flasher.tests.test_flasher import MockG3HidDevice


class OnlineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.url = "https://mirror.example/releases/manifest.json"
        self.payload = struct.pack("<II", 0x20004000, 0x08004101) + bytes(2040)
        self.rows = []
        self.files = {}
        for name in ("AD200Pro", "X2TS"):
            image = pack_g3_v2_container(self.payload, name + "_BoardB.bin")
            row = dict(id=name, model=name, filename=name + "_Z02.bin", generation="G3",
                       sha256=hashlib.sha256(image).hexdigest(), size=len(image))
            if name == "X2TS":
                row["url"] = "files/X2T.bin"
                self.files["https://mirror.example/releases/files/X2T.bin"] = image
            else:
                out = io.BytesIO()
                with zipfile.ZipFile(out, "w") as archive:
                    archive.writestr("firmware/" + row["filename"], image)
                self.files["https://mirror.example/releases/LumaFlash-demo.zip"] = out.getvalue()
            self.rows.append(row)
        self.client = OnlineFirmware(self.root, self.fetch)

    def fetch(self, url, limit):
        if url == self.url:
            return json.dumps(dict(schema=1, count=2, version="demo", targets=self.rows)).encode()
        return self.files[url]

    def load(self, row):
        return self.client.load(self.url, row["id"], row["sha256"])

    def test_manual_board_selection_writes_payload_and_offline_cache(self):
        self.assertFalse(self.client.catalog(self.url)["offline"])
        for row in self.rows:
            name = row["id"]
            fw = self.load(row)
            tx = MockG3HidDevice(v2_mode=True, device_id=name)
            dev = DeviceInfo("g3:0", "G3", 0x0483, 0x572B, "mock", "mock://g3", "USB",
                             g3_v2=True, g3_device_id=name)
            flash_firmware(fw, dev, force=True, transport=tx)
            self.assertEqual(self.payload, tx.reconstructed_flash(len(self.payload)))
        self.client.fetch = unittest.mock.Mock(side_effect=OSError("offline"))
        self.assertTrue(self.client.catalog()["offline"])
        self.assertEqual(self.load(self.rows[0]).payload, self.payload)
        self.client.fetch.assert_called_once()

    def test_default_pairing_checks_the_selected_image_binding(self):
        row, other = self.rows
        row["pairing_plan"] = dict(source=row["sha256"])
        self.client.catalog(self.url)
        self.assertTrue(self.load(row).valid)
        self.assertTrue(self.load(other).valid)
        row["pairing_plan"]["source"] = other["sha256"]
        self.client.catalog(self.url)
        with self.assertRaisesRegex(ValueError, "配对记录"):
            self.load(row)

    def test_mirror_cannot_pass_off_unconverted_images_as_defaults(self):
        from flasher import pairing
        doc = json.loads(self.fetch(self.url, 0))
        doc["pairing"] = pairing.PREVIOUS
        self.client.fetch = lambda url, limit: json.dumps(doc).encode()
        self.client.catalog(self.url)
        with self.assertRaisesRegex(ValueError, "配对记录"):
            self.load(self.rows[1])

    def test_another_mount_cannot_reuse_the_cached_full_image_and_its_plan(self):
        row = self.rows[1]
        row.update(id="x2tn", mount="N", board="Z01", pairing_plan=dict(source=row["sha256"]))
        self.client.catalog(self.url)
        self.assertTrue(self.load(row).valid)
        for change in (dict(id="x2tc", mount="C"), dict(board="Z02"), dict(input_sha256="1" * 64)):
            with self.subTest(change=change), patch.dict(row, change):
                self.client.catalog(self.url)
                with patch.object(self.client, "fetch", side_effect=OSError("offline")):
                    with self.assertRaisesRegex(OSError, "offline"):
                        self.load(row)
        self.client.catalog(self.url)
        with patch.object(self.client, "fetch", side_effect=OSError("offline")):
            self.assertTrue(self.load(row).valid)

    def test_bad_download_corrupt_cache_invalid_format_and_source(self):
        row = self.rows[1]
        self.client.catalog(self.url)
        self.load(row)
        cache, = self.root.glob("*.fw")
        bad = bytes(row["size"])
        cache.write_bytes(bad)
        self.files["https://mirror.example/releases/files/X2T.bin"] = bad
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.load(row)
        row["sha256"] = hashlib.sha256(bad).hexdigest()
        self.client.catalog(self.url)
        with self.assertRaisesRegex(ValueError, "格式"):
            self.load(row)
        with self.assertRaises(ValueError):
            self.client.catalog("file:///manifest.json")

    def studio(self):
        from studio.server import make_server
        server = make_server("127.0.0.1", 0, str(self.root / "builds"))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def post(route, **body):
            url = f"http://127.0.0.1:{server.server_port}/api/flasher/{route}"
            req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as response:
                return json.load(response)

        return server, post

    def test_studio_download_returns_a_flash_token(self):
        server, post = self.studio()
        with patch("flasher.online.OnlineFirmware", return_value=self.client):
            catalog = post("catalog", source=self.url)
            row = catalog["targets"][0]
            result = post("download", source=catalog["source"], id=row["id"], sha256=row["sha256"])
            self.assertEqual(server.get_flasher_firmware(result["token"]).payload, self.payload)

    def test_studio_local_input_required_before_issuing_a_token(self):
        server, post = self.studio()
        output = self.files["https://mirror.example/releases/files/X2T.bin"]
        base = bytearray(output)
        base[712] ^= 25
        changes = local_patch.encode(bytes(base), output)
        spec = dict(filename="x2ts.lfp", format="LFP1", sha256=local_patch.sha(changes),
                    size=len(changes), base_name="X2T.bin", base_kind="device",
                    base_size=len(base), base_sha256=local_patch.sha(base))
        row = dict(self.rows[1], id="x2ts", patch=spec, input_sha256=local_patch.sha(base))
        del row["url"]
        meta = dict(schema=1, count=1, version="demo", targets=[row],
                    distribution=local_patch.DISTRIBUTION)
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as package:
            package.writestr("patches/x2ts.lfp", changes)
        requests = []

        def fetch(url, limit):
            requests.append(url)
            return {self.url: json.dumps(meta).encode(),
                    "https://mirror.example/releases/LumaFlash-demo.zip": data.getvalue()}[url]

        self.client.fetch = fetch
        with patch("flasher.online.OnlineFirmware", return_value=self.client):
            catalog = post("catalog", source=self.url)
            args = dict(source=catalog["source"], id="x2ts", sha256=row["sha256"])
            first = post("download", **args)
            self.assertNotIn("token", first)
            self.assertEqual(first["base_required"], {"base_size": len(base), "base_kind": "device"})
            self.assertNotIn(local_patch.sha(base), json.dumps(catalog))
            self.assertNotIn("X2T.bin", json.dumps(catalog))
            with self.assertRaises(urllib.error.HTTPError):
                post("download", **args, base=base64.b64encode(output).decode())
            with self.assertRaises(urllib.error.HTTPError):
                post("download", **args, base="invalid.")
            result = post("download", **args, base=base64.b64encode(base).decode())
            self.assertEqual(server.get_flasher_firmware(result["token"]).payload, self.payload)
            self.assertEqual(requests, [self.url, "https://mirror.example/releases/LumaFlash-demo.zip"])
            meta["pairing"] = "A17C"
            self.client.catalog(self.url)
            with self.assertRaisesRegex(ValueError, "配对记录"):
                self.load(row)
