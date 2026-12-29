import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flasher import godox_flash as cli
from flasher import local_reference as reference


class LocalReference(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "Z01-original.bin"
        self.path.write_bytes(b"registered fixture for reference only")
        self.digest = hashlib.sha256(self.path.read_bytes()).hexdigest()

    def _report(self):
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            patch.object(cli, "inspect_firmware", side_effect=AssertionError("not a format inspection")),
            patch.object(cli, "scan_devices", side_effect=AssertionError("not a USB command")),
            patch.object(cli, "flash_firmware", side_effect=AssertionError("not a write command")),
        ):
            status = cli.main(["inspect", "--catalog", str(self.path), "--json"])
        self.assertEqual(status, 0)
        return json.loads(out.getvalue())

    def test_unknown_file_does_not_guess_from_name_or_inspect_a_device(self):
        with patch.object(reference.target_identity.devices, "load", side_effect=AssertionError("unknown hash")):
            output = self._report()
        self.assertEqual(output, {"scope": "file", "matches": [], "notice": reference.NOTICE})

    def _catalog(self, ids, *, inconsistent=False):
        target = reference.target_identity
        pins = {did: target.Target("V1.02 Test5", "C", "Test5 增强底包", "G3", self.digest) for did in ids}
        modules = {did: SimpleNamespace(DEVICE={
            "id": did, "model": "Fixture " + did, "image": "fixed.bin",
            "sha256": "0" * 64 if inconsistent else self.digest,
        }) for did in ids}
        return (patch.dict(target.TARGETS, pins, clear=True),
                patch.object(target.devices, "DEVICE_IDS", ids),
                patch.object(target.devices, "load", side_effect=modules.__getitem__))

    def test_multiple_pin_matches_preserve_all_reference_hints_and_provenance(self):
        p1, p2, p3 = self._catalog(["board-one", "board-two"])
        with p1, p2, p3:
            result = self._report()
        self.assertEqual([row["id"] for row in result["matches"]], ["board-one", "board-two"])
        self.assertTrue(all(row["board"] == "Test5 增强底包" and row["version"] == "V1.02 Test5"
                            for row in result["matches"]))
        self.assertNotIn(str(self.path), repr(result))
        self.assertNotIn(self.digest, repr(result))

    def test_rejects_inconsistent_registered_metadata(self):
        p1, p2, p3 = self._catalog(["board-one"], inconsistent=True)
        with p1, p2, p3, self.assertRaisesRegex(ValueError, "固件目录条目"):
            reference.catalog_reference(self.path)

    def test_same_digest_cannot_hide_the_wrong_catalog_target(self):
        p1, p2, p3 = self._catalog(["board-one", "board-two"])
        with p1, p2, p3 as load:
            modules = {did: load(did) for did in ["board-one", "board-two"]}
            load.side_effect = lambda _: modules["board-two"]
            with self.assertRaisesRegex(ValueError, "固件目录条目"):
                reference.catalog_reference(self.path)

    def test_regular_file_and_size_limits(self):
        with self.assertRaisesRegex(ValueError, "本机上的"):
            reference.catalog_reference(self.path.parent)
        self.path.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "为空"):
            reference.catalog_reference(self.path)
        with self.path.open("wb") as stream:
            stream.truncate(reference.MAX_REFERENCE_BYTES)
        self.assertEqual(reference.catalog_reference(self.path), [])
        with self.path.open("ab") as stream:
            stream.write(b"x")
        with self.assertRaisesRegex(ValueError, "16 MiB"):
            reference.catalog_reference(self.path)
