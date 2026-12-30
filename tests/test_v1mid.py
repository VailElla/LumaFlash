"""V1mid identities, model isolation and the four public CI supplements."""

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
from flasher import firmware_probe
import firmware_cache
import target_identity


class V1midTests(unittest.TestCase):
    def test_models_are_distinct(self):
        modules = [devices.load("v1mid" + mount) for mount in "cnsfo"]
        self.assertEqual(len({m.SPEC.file_sha256 for m in modules}), 5)
        for mount, mod in zip("CNSFO", modules):
            with self.subTest(mount=mount):
                spec, info = mod.SPEC, mod.DEVICE
                identity = target_identity.identify(info)
                self.assertTrue(identity["matched"])
                self.assertEqual(identity["mount"], mount)
                self.assertEqual(spec.file_sha256, target_identity.TARGETS[info["id"]].sha256)
                self.assertEqual(spec.embedded_name, f"V1mid{mount}_{identity['input_version']}.bin")
                self.assertEqual(spec.file_size, spec.payload_size + len(spec.embedded_name) + 26)
                for other in modules:
                    if other is not mod:
                        self.assertFalse(target_identity.identify(
                            dict(info, sha256=other.SPEC.file_sha256))["matched"])
                with self.assertRaises(ValueError):
                    mod.apply(bytes(spec.file_size), 0x5261)

    def test_matching_firmware_requires_the_reported_mount(self):
        inputs = Path(os.environ.get("GODOX_DATA_DIR") or ROOT / ".local/inputs")
        modules = [devices.load("v1mid" + m) for m in "cnsfo"]
        if not all((inputs / mod.DEVICE["image"]).is_file() for mod in modules):
            self.skipTest("Local V1mid inputs required")
        for mod in modules:
            path = inputs / mod.DEVICE["image"]
            original = path.read_bytes()
            image = mod.apply(original, 0xD789)[0]
            expected = bytearray(original[0xA8000:mod.SPEC.payload_size])
            if mod.DEVICE["id"] == "v1mids":
                # Only the 13-byte model frame and wire checksum differ on S.
                start = 0xB751F - 0xA8000
                expected[start:start + 13] = b"V100S      \x14\x1e"
            self.assertEqual(expected, image[0xA8000:mod.SPEC.payload_size])
            for other in modules:
                with self.subTest(image=mod.DEVICE["id"], hardware=other.DEVICE["id"]):
                    hardware = firmware_probe.extract_model_stem(other.SPEC.embedded_name)
                    # Renaming the outer file cannot override the G3 container.
                    fw = firmware_probe.inspect_firmware(image, filename=other.SPEC.embedded_name)
                    self.assertEqual(firmware_probe.g3_device_id_matches_firmware(hardware, fw), other is mod)
                    if other is not mod:
                        with self.assertRaises(ValueError):
                            other.apply(original, 0xD789)

    def test_vendor_member_and_hash(self):
        def package(mount, content):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                stem = f"V1mid{mount}_V1.00"
                z.writestr(f"Godox_Firmware_{stem}/{stem}.bin", content)
            buf.seek(0)
            return buf

        for name, mount in firmware_cache.V1MID.items():
            with self.subTest(mount=mount):
                data = f"synthetic V1mid {mount}".encode()
                digest = hashlib.sha256(data).hexdigest()
                other = "C" if mount != "C" else "O"
                with patch("urllib.request.urlopen", side_effect=[
                        package(other, data), package(mount, data)]) as fetch:
                    self.assertEqual(firmware_cache.vendor_image(name, digest), data)
                    self.assertEqual(fetch.call_count, 2)
                with patch("urllib.request.urlopen", side_effect=[
                        package(mount, b"wrong"), io.BytesIO(b"bad")]):
                    with self.assertRaises(ValueError):
                        firmware_cache.vendor_image(name, digest)

    def test_cache_rename_keeps_device_and_container_boundaries(self):
        name = "devices/sample/firmware/sample_app.bin"
        old = "devices/sample/firmware/sample_v1.bin"

        def members(*names):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for item in names:
                    z.writestr(item, b"fixture")
                return firmware_cache.cached_members(z, {name: "0" * 64})

        self.assertEqual(members(old), {name: old})
        for names in ((old, name), (old.replace("sample/", "other/"),),
                      (old + ".dfu",), ("../" + old,)):
            with self.assertRaises(ValueError):
                members(*names)

    def test_cache_only_supplements_missing_allowlisted_inputs(self):
        self.assertEqual(set(firmware_cache.V1MID.values()), set("CSFO"))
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
            self.assertEqual(fetch.call_count, 4)
            for name in extra:
                self.assertEqual((dest / name).read_bytes(), name.encode())
