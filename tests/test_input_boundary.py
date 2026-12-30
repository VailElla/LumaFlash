"""Local enrollment material may never become a source or application asset."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

from scripts import build_flasher_exe as desktop
from scripts.check_compliance import check_blob, safe_path
from scripts.firmware import rebuild
from scripts.firmware import exposure as release_exposure
import identity_output as exposure


class InputBoundary(unittest.TestCase):
    def test_renamed_enrollment_is_blocked_in_sources_resources_and_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("input-registry/foo", "studio/official_sources.json"):
                with self.assertRaises(ValueError):
                    safe_path(name)
            for row in ({"expected_filename": "input.bin", "urls": ["https://example.invalid/"]},
                        {"path": "devices/sample/firmware/file.bin", "sha256": "a" * 64},
                        {"shared": {}, "pages": {}, "baselines": {}},
                        {"sample_1.bin": "sample_app.bin"}):
                data = json.dumps({"test": row}).encode()
                resources = root / "resources"
                resources.mkdir(exist_ok=True)
                (resources / "data.txt").write_bytes(data)
                with ZipFile(root / "sources.zip", "w") as archive:
                    archive.writestr("assets/data.txt", data)
                with self.subTest(fields=list(row)):
                    with self.assertRaises(ValueError):
                        check_blob("data.txt", data, ())
                    with self.assertRaises(ValueError):
                        desktop.check_resources([resources])
                    with self.assertRaises(ValueError):
                        desktop.check_source_archive(root / "sources.zip")

    def test_failed_child_process_keeps_exit_code_without_paths_or_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "exited 7") as error:
                rebuild.checked([sys.executable, "-c", "import sys;print(sys.argv);sys.exit(7)",
                                 str(Path(tmp) / "private-fixture")], cwd=Path(tmp))
            self.assertNotIn(tmp, str(error.exception))
            self.assertNotIn("private-fixture", str(error.exception))

    def test_identity_fields_are_exact_including_terminators_and_descriptor_type(self):
        for name, pos, value, delta in (
                ("it32", exposure._SHOE["it32"], b"GODOX V100S\x14", -1),
                ("luxmaster", 0x392CF, b"\x0c\x03" + "Godox".encode("utf-16le"), 1),
                ("x3f", exposure._USB["x3f"], b"Godox\0", -1)):
            with self.subTest(name=name):
                raw = bytearray(0xD0000)
                entries = [(pos, value)]
                if name == "luxmaster":
                    entries.append((0x393D1, b"\x14\x03" + "Godox_IAP".encode("utf-16le")))
                if name == "x3f":
                    entries.extend([(pos + 0x74, value), (pos + 0xA0, b"Godox_IAP\0")])
                for off, block in entries:
                    raw[off:off + len(block)] = block
                exposure.check_previous(name, raw)
                with self.assertRaises(ValueError):
                    release_exposure.check_image(name, raw)
                raw[pos + delta % len(value)] ^= 1
                with self.assertRaises(ValueError):
                    exposure.check_previous(name, raw)
