"""The source download must exactly match the embedded firmware's Git snapshot."""
from __future__ import annotations

import io
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch
import zipfile

from scripts import package_firmware_library as package


class FirmwareSources(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        repository = patch.object(package, "REPO", self.root)
        repository.start()
        self.addCleanup(repository.stop)
        self.git("init", "-q")

    def git(self, *args, data=None):
        return subprocess.check_output(["git", *args], cwd=self.root, input=data).decode().strip()

    def entry(self, name, data, mode="100644"):
        oid = self.git("hash-object", "-w", "--stdin", data=data)
        self.git("update-index", "--add", "--cacheinfo", mode, oid, name)

    def snapshot(self):
        tree = self.git("write-tree")
        return self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                        "-c", "commit.gpgSign=false", "commit-tree", tree, "-m", "local test snapshot")

    def test_complete_source_and_executable_flags_come_only_from_the_reviewed_commit(self):
        files = {"devices/example/main.c": b"int main() {return 0;}\n",
                 "studio/guide.py": b"MODELS = []\n",
                 "ble_bridge/bridge.c": b"int ready = 1;\n",
                 "tests/replay.py": b"assert True\n",
                 "tools/install.sh": b"#!/bin/sh\nexit 0\n",
                 ".gitattributes": b"tests/* export-ignore\n",
                 "start.bat": b"echo Test\r\n"}
        for name, data in files.items():
            self.entry(name, data, "100755" if name.endswith(".sh") else "100644")
        revision = self.snapshot()
        self.entry("studio/guide.py", b"unreviewed = True\n")
        (self.root / "untracked.bin").write_bytes(b"untracked")
        raw = package.sources(revision)
        self.assertEqual(raw, package.sources(revision))
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(set(files) | {"SOURCE_COMMIT.txt"}, set(archive.namelist()))
            self.assertEqual(revision + "\n", archive.read("SOURCE_COMMIT.txt").decode())
            for name, data in files.items():
                self.assertEqual(data, archive.read(name))
            self.assertEqual(0o100755, archive.getinfo("tools/install.sh").external_attr >> 16)

    def test_reserved_name_symlink_secret_path_and_binary_are_rejected(self):
        for name, data, mode in [("source_commit.txt", b"other", "100644"),
                                 ("linked", b"example", "120000"),
                                 ("devices/test/.env", b"value", "100644"),
                                 ("image.txt", b"not\x00text", "100644")]:
            with self.subTest(name=name):
                self.git("read-tree", "--empty")
                self.entry(name, data, mode)
                with self.assertRaises(ValueError):
                    package.sources(self.snapshot())
