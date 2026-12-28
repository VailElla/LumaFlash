"""V1mid identities, model isolation and the two public CI supplements."""

import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "keypatch"))
import devices
import firmware_cache
import target_identity


class V1midTests(unittest.TestCase):
    def test_models_are_distinct(self):
        sources = json.loads((ROOT / "studio/official_sources.json").read_text())
        modules = [devices.load("v1mid" + mount) for mount in "sfn"]
        self.assertEqual(len({m.SPEC.file_sha256 for m in modules}), 3)
        for mount, mod in zip("SFN", modules):
            with self.subTest(mount=mount):
                spec, info = mod.SPEC, mod.DEVICE
                identity = target_identity.identify(info)
                self.assertTrue(identity["matched"])
                self.assertEqual(identity["mount"], mount)
                self.assertEqual(spec.file_sha256, sources[info["id"]]["sha256"])
                self.assertEqual(spec.embedded_name, sources[info["id"]]["expected_filename"])
                self.assertEqual(spec.file_size, spec.payload_size + len(spec.embedded_name) + 26)
                for other in modules:
                    if other is not mod:
                        self.assertFalse(target_identity.identify(
                            dict(info, sha256=other.SPEC.file_sha256))["matched"])
                with self.assertRaises(ValueError):
                    mod.apply(bytes(spec.file_size), 0x5261)

    def test_vendor_member_and_hash(self):
        name = next(n for n in firmware_cache.V1MID if "V1midS" in n)
        data = b"synthetic V1mid S"
        digest = hashlib.sha256(data).hexdigest()

        def package(content):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("Godox_Firmware_V1midS_V1.00/V1midS_V1.00.bin", content)
            buf.seek(0)
            return buf

        with patch("urllib.request.urlopen", side_effect=[package(b"wrong"), package(data)]):
            self.assertEqual(firmware_cache.vendor_image(name, digest), data)
        with patch("urllib.request.urlopen", side_effect=[package(b"wrong"), io.BytesIO(b"bad")]):
            with self.assertRaises(ValueError):
                firmware_cache.vendor_image(name, digest)

    def test_cache_only_supplements_missing_allowlisted_inputs(self):
        ordinary = {"existing.bin": hashlib.sha256(b"existing").hexdigest()}
        extra = {n: hashlib.sha256(n.encode()).hexdigest() for n in firmware_cache.V1MID}
        with tempfile.TemporaryDirectory() as tmp, patch.object(firmware_cache.build, "configure"), \
                patch.object(firmware_cache.build, "expected") as expected, \
                patch.object(firmware_cache, "vendor_image", side_effect=lambda n, _: n.encode()) as fetch:
            root = Path(tmp)
            cache = root / "inputs.lfc"
            dest = root / "out"
            (root / "existing.bin").write_bytes(b"existing")

            def run(action, folder, **kwargs):
                with patch.dict(os.environ, FIRMWARE_CACHE_KEY="01" * 32):
                    firmware_cache.run(action, folder, cache, **kwargs)

            expected.return_value = ordinary
            run("seal", root)
            expected.return_value = ordinary | extra
            with self.assertRaises(ValueError):
                run("restore", dest)
            expected.return_value = ordinary | extra | {"other.bin": "0" * 64}
            with self.assertRaises(ValueError):
                run("restore", dest, fetch_v1mid=True)
            fetch.assert_not_called()
            self.assertFalse(dest.exists())
            expected.return_value = ordinary | extra
            run("restore", dest, fetch_v1mid=True)
            self.assertEqual(fetch.call_count, 2)
            for name in extra:
                self.assertEqual((dest / name).read_bytes(), name.encode())
