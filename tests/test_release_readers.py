"""End-to-end dry-run seams that never open network, launch an app or use USB."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from flasher import online
from flasher import release_contract as c
from flasher.firmware_probe import pack_g3_v2_container
from scripts import ai_studio, preview_unified_release as preview

VERSION = "2026.12.31"
FW = VERSION
TAG = c.PREFIX + VERSION
SOURCE = "a" * 40
BRIDGE = "apps-2026.12.30"


def output(row):
    return json.dumps(row).encode()


def item(tag, names):
    return {"tag_name": tag, "draft": False, "prerelease": False, "assets": [{"name": n} for n in sorted(names)]}


class Rollout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.package = {}
        for role, required in c.required(VERSION).items():
            if role == "library":
                continue
            folder = self.root / role
            folder.mkdir()
            self.package[role] = {}
            for name in required:
                path = folder / name
                path.write_bytes(b"e" * 64 + b"  manifest.json\n" if name.endswith("SHA256SUMS") else name.encode())
                self.package[role][name] = path
        self.image = pack_g3_v2_container(struct.pack("<II", 0x20004000, 0x08004101) + bytes(2040),
                                          "AD200Pro_BoardB.bin")
        self.digest = hashlib.sha256(self.image).hexdigest()
        self.member = "外拍灯/AD200Pro/AD200Pro_Z02.bin"
        self.row = dict(id="ad200pro", model="AD200 Pro", filename="AD200Pro_Z02.bin", generation="G3",
                        sha256=self.digest, size=len(self.image), path=self.member,
                        url=f"https://raw.githubusercontent.com/VailElla/LumaFlash/fw-{FW}/old.bin",
                        pairing_plan=dict(source=self.digest))
        self.full = dict(schema=1, profile="author-default", count=1, version=FW, pairing="D789",
                         commit=SOURCE, targets=[self.row])
        self.package["full"][c.FULL_MANIFEST].write_bytes(output(self.full))
        self.package["full"][f"LumaFlash-Firmware-{FW}.zip"].write_bytes(self.zip({self.member: self.image}))
        self.dryrun = self.root / "single-release"
        self.dryrun.mkdir()
        rows = {}
        for role, group in self.package.items():
            for name, source in group.items():
                data = source.read_bytes()
                (self.dryrun / name).write_bytes(data)
                rows[name] = dict(section=role, size=len(data), sha256=hashlib.sha256(data).hexdigest())
        desc = dict(schema=c.SCHEMA, tag=TAG, version=VERSION, source=SOURCE, assets=rows)
        (self.dryrun / c.DESCRIPTOR).write_bytes(output(desc))
        (self.dryrun / "SHA256SUMS").write_text("Fixture: only selected asset digests are exercised by the reader.")

    def zip(self, parts):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            for name, data in parts.items():
                archive.writestr(name, data)
        return out.getvalue()

    def test_verified_full_image_comes_from_sibling_zip_not_old_tag(self):
        fixture = preview.Fixture(self.dryrun)
        fw = online.OnlineFirmware(self.root / "cache", fixture.fetch, release_listing=lambda: fixture.index)
        res = fw.catalog(online.DEFAULT_SOURCE)
        self.assertEqual(res["version"], FW)
        data = fw.load(res["source"], self.row["id"], self.digest)
        self.assertTrue(data.valid)
        self.assertEqual(data.sha256, self.digest)
        prefix = f"{c.DOWNLOAD}{TAG}/"
        self.assertEqual(fixture.requests, [prefix + c.FULL_MANIFEST, prefix + f"LumaFlash-Firmware-{FW}.zip"])
        self.assertFalse(fw.preference.exists())
        # A verified image remains usable without a network call.
        fw.fetch = lambda *_: self.fail("Offline image cache should not fetch")
        self.assertEqual(fw.load(res["source"], self.row["id"], self.digest).sha256, self.digest)

    def test_custom_and_listing_outage_preserve_original_transport(self):
        calls = []
        def reply(url, limit):
            calls.append(url)
            return output(self.full)

        mirror = "https://untouched.example/manifest.json"
        client = online.OnlineFirmware(self.root / "custom", reply,
                                       release_listing=lambda: self.fail("Do not touch discovery for a custom mirror"))
        self.assertEqual(client.catalog(mirror)["source"], mirror)
        self.assertEqual(client.catalog()["source"], mirror)
        self.assertEqual(calls, [mirror, mirror])
        def unavailable():
            raise OSError("offline")
        self.full["version"] = "26.12.29.4"
        legacy = online.OnlineFirmware(self.root / "legacy", reply, release_listing=unavailable)
        self.assertEqual(legacy.catalog(online.DEFAULT_SOURCE)["source"], online.DEFAULT_SOURCE)

    def test_cold_and_cached_discovery_never_use_parallel_or_old_pairing(self):
        def offline():
            raise OSError("no listing")
        for i, listing in enumerate((None, offline, lambda: b"[]", lambda: output([item("apps-2026.12.29.3", [])]))):
            calls = []
            doc = dict(self.full, version="26.12.29.4")
            def fetch(url, limit):
                calls.append(url)
                return output(doc)
            client = online.OnlineFirmware(self.root / str(i), fetch, release_listing=listing)
            client.preference.write_text(online.RETIRED_SOURCE)
            for read in (client.catalog, client.official_catalog):
                self.assertEqual(read()["source"], online.PINNED.url(c.FULL_MANIFEST))
            self.assertEqual(set(calls), {online.DEFAULT_SOURCE})
            doc["pairing"] = "D798"
            with self.assertRaises(ValueError):
                client.official_catalog()
            doc["pairing"] = "D789"
            client.fetch = lambda *_: offline()
            self.assertTrue(client.official_catalog()["offline"])
            self.assertNotIn(online.RETIRED_SOURCE, calls)
            with self.assertRaises(OSError):
                client.patch_catalog()
        with self.assertRaises(ValueError):
            online._check_standard(dict(self.full, targets=[dict(self.row, linked={})] * 5))

    def test_duplicate_or_traversing_full_members_do_not_become_images(self):
        bad = dict(self.row, path="外拍灯/../" + self.row["filename"])
        old_doc = dict(self.full, targets=[bad])
        tag_url = f"{c.DOWNLOAD}{TAG}/{c.FULL_MANIFEST}"
        broken = online.OnlineFirmware(self.root / "bad",
            lambda url, limit: output(old_doc) if url == tag_url else self.fail("Do not download an invalid member"))
        broken.catalog(tag_url)
        with self.assertRaisesRegex(ValueError, "路径"):
            broken.load(tag_url, bad["id"], self.digest)
        parts = {self.member: self.image, self.member.lower(): self.image}
        duplicate = online.OnlineFirmware(self.root / "duplicate",
            lambda url, limit: output(self.full) if url == tag_url else self.zip(parts))
        duplicate.catalog(tag_url)
        with self.assertRaisesRegex(ValueError, "重复"):
            duplicate.load(tag_url, self.row["id"], self.digest)

    def test_release_cli_default_and_old_client_bootstrap_without_startup(self):
        edge = self.root / "legacy.json"
        bridge_assets = {c.APP_MANIFEST, *("LumaFlash-2026.12.30-" + n for n in
                       ("Windows-x64.exe", "macOS-arm64.zip", "Android.apk"))}
        # A pre-bridge client does not parse a malformed unified row (or
        # consider it newer), even after the default route gains support.
        edge.write_bytes(output([item(TAG, []), item(BRIDGE, bridge_assets)]))
        options = ai_studio.parser().parse_args(["release-info", "--fixture", str(self.dryrun), "--device",
            self.row["id"], "--old-index", str(edge), "--current", "2026.12.29"])
        result = ai_studio.execute(options)
        self.assertEqual((result["tag"], result["selected"]["id"], result["old_client_app_tag"]),
                         (TAG, self.row["id"], BRIDGE))
        self.assertFalse(result["published"])
        self.assertTrue(result["old_client_needs_manual_bridge"])  # Historical app, not a proven bridge.
        options.bridge_tag = BRIDGE
        self.assertFalse(ai_studio.execute(options)["old_client_needs_manual_bridge"])
        edge.write_bytes(output([item(TAG, [])]))
        result = ai_studio.execute(options)
        self.assertTrue(result["old_client_needs_manual_bridge"])
        self.assertIsNone(result["old_client_app_tag"])
