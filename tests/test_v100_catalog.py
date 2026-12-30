"""Offline release contract. These are synthetic records, never device firmware."""
from __future__ import annotations

import base64
import copy
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from flasher import firmware_library as library, local_patch, online, pairing
from flasher import release_contract as contract, v100_catalog as catalog
from flasher.firmware_probe import inspect_firmware, v100_image
from flasher.local_patch import sha


def archive(items):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as target:
        for name, data in items.items():
            target.writestr(name, data)
    return buf.getvalue()


def encode(doc):
    return json.dumps(doc).encode()


def plan(data):
    fw = inspect_firmware(data, filename="test.bin")
    result = dict(source=sha(data), sites=[[512, "sync"]])
    result["test_sha256"] = pairing.rewrite(fw, result, pairing.PROBE).sha256
    return result


def fixtures(version):
    rows, files, patches = [], {}, {}
    # Use a different, tiny reference for every target. The offline catalog and
    # the compatibility source must agree about *which* reference they expand.
    for i, name in enumerate(v100_image.MODELS):
        data = bytearray(struct.pack("<II", 0x20004000, 0x08008101) + b"\xff" * 4088)
        data[100] = i
        data[512:514] = struct.pack("<H", pairing.PUBLIC)
        filename = f"test_LumaFlash_{name}_{version}.bin"
        path = "images/" + filename
        files[path] = bytes(data)
        rows.append(dict(id=name, model=name.upper(), generation="G3", family="V100", kind="flash",
                         container=False, mount=name[-1].upper(), board="", format="G3_RAW_BIN",
                         input_version="test", input_sha256=sha(b"fixture-" + name.encode()),
                         category="test", source=name + ".bin", catalog_matched=True,
                         size=len(data), sha256=sha(data), pairing_plan=plan(data), filename=filename, path=path))
    doc = dict(schema=1, targets=rows, version=version, count=len(rows), profile="author-default",
               pairing=pairing.DEFAULT, commit="3" * 40)
    row = catalog.metadata(rows, version)
    single = bytearray(b"\xff" * v100_image.SIZE)
    single[:len(v100_image.VECTORS)] = v100_image.VECTORS
    single[v100_image.CALL:v100_image.CALL + 4] = v100_image.LINK
    single[512:514] = struct.pack("<H", pairing.PUBLIC)
    v100_image.stamp(single)
    ref = next(r for r in rows if r["id"] == catalog.REFERENCE)
    delta = local_patch.encode(files[ref["path"]], single)
    row.update(sha256=sha(single), pairing_plan=plan(single),
               delta_sha256=sha(delta), delta=base64.b64encode(delta).decode())
    doc[catalog.FIELD] = row
    files[row["path"]] = bytes(single)
    files["manifest.json"] = encode(doc)
    changes = copy.deepcopy(doc)
    changes["distribution"] = local_patch.DISTRIBUTION
    base = b"\xff" * 4096
    for item in changes["targets"]:
        mask = local_patch.encode(base, files[item["path"]])
        name = item["id"] + ".lfp"
        patches["patches/" + name] = mask
        item["patch"] = dict(format=local_patch.FORMAT, filename=name, size=len(mask), sha256=sha(mask),
                             base_name="test.bin", base_kind="baseline", base_size=len(base), base_sha256=sha(base))
    return doc, files, changes, patches, base


class SingleCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.version = "26.12.30.2"
        cls.doc, cls.files, cls.changes, cls.patches, cls.base = fixtures(cls.version)
        cls.single = cls.doc[catalog.FIELD]
        cls.image = cls.files[cls.single["path"]]
        cls.entry = contract.Release(contract.PREFIX + cls.version, cls.version,
                                     frozenset((contract.FULL_MANIFEST, contract.PATCH_MANIFEST)))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def embedded(self, items):
        path = self.root / "library"
        raw = archive(items)
        path.write_bytes(raw)
        return library.Embedded(path, dict(version=self.version, sha256=sha(raw), size=len(raw),
                                          manifest=sha(items["manifest.json"])))

    def test_full_and_incremental_inventory(self):
        lib = self.embedded(self.files)
        lib.verify_all(personalize=True)
        self.assertEqual(set(v100_image.MODELS), set(lib.catalog.targets))
        self.assertEqual(len(lib.catalog.images), 5)
        self.assertEqual(lib.select("v100").raw_bytes, self.image)
        paired = lib.select("v100", key="A17C")
        self.assertNotEqual(paired.sha256, self.single["sha256"])
        v100_image.validate(paired.raw_bytes)
        with self.assertRaises(ValueError):
            lib.select("v100", panel=True)
        legacy = self.doc.copy()
        del legacy[catalog.FIELD]
        old = self.embedded({**self.files, "manifest.json": encode(legacy)})
        with self.assertRaises(ValueError):
            old.select("v100")
        next_catalog = library.Catalog.parse(lib.catalog.raw, self.version, lib.catalog.digest, old.catalog)
        self.assertEqual(next_catalog.images.keys(), old.catalog.images.keys())
        self.assertEqual(next_catalog.single, self.single)
        self.assertNotIn("inputs", self.single)
        self.assertEqual(self.single["outputs"], {r["id"]: r["sha256"] for r in self.doc["targets"]})
        for target in self.doc["targets"]:
            self.assertNotIn(target["input_sha256"].encode(), encode(self.single))

    def test_full_file_and_delta_are_both_required(self):
        files = self.files.copy()
        path = self.single["path"]
        del files[path]
        with self.assertRaises(ValueError):
            self.embedded(files)
        files[path] = self.image[:-1] + b"\x00"
        with self.assertRaises(ValueError):
            self.embedded(files)
        row = self.single.copy()
        delta = bytearray(base64.b64decode(row["delta"]))
        delta[-1] ^= 1
        row.update(delta=base64.b64encode(delta).decode(), delta_sha256=sha(delta))
        with self.assertRaises(ValueError):
            self.embedded({**self.files, "manifest.json": encode({**self.doc, catalog.FIELD: row})})

    def test_changed_source_origin_reference_and_labels(self):
        for field, value in (("url", "https://example.org/other"), ("path", "../test.bin"), ("board", "C"),
                             ("mount", "O"), ("extra", 1), ("reference", self.doc["targets"][0]["sha256"]),
                             ("delta", "AA=="), ("inputs", {}), ("outputs", {}), ("container", 0), ("sha256", "0" * 64)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                online._parse(encode({**self.doc, catalog.FIELD: {**self.single, field: value}}))
        for i in range(5):
            damaged = copy.deepcopy(self.doc)
            damaged["targets"][i]["sha256"] = "f" * 64
            with self.subTest(index=i), self.assertRaises(ValueError):
                online._parse(encode(damaged))
        with self.assertRaises(ValueError):
            catalog.materialize(self.single, self.files[self.doc["targets"][0]["path"]])
        with self.assertRaises(ValueError):
            online._check_companion(self.doc, {**self.changes, catalog.FIELD: None})

    def test_online_full_and_compatibility_sources(self):
        full = self.entry.url(contract.FULL_MANIFEST)
        patches = self.entry.url(contract.PATCH_MANIFEST)
        urls = {full: encode(self.doc), patches: encode(self.changes),
                self.single["url"]: archive(self.files),
                patches.rsplit("/", 1)[0] + f"/LumaFlash-{self.version}.zip": archive(self.patches)}

        def fetch(url, limit):
            self.assertLessEqual(len(urls[url]), limit)
            return urls[url]

        online_reader = online.OnlineFirmware(self.root / "cache", fetch=fetch)
        for change in (False, True):
            entries = online_reader.unified_catalog(self.entry, patches=change)
            self.assertEqual([r["id"] for r in entries["targets"]], [*v100_image.MODELS, "v100"])
            source = entries["source"]
            args = source, "v100", self.single["sha256"]
            if change:
                with self.assertRaises(local_patch.LocalBaseRequired):
                    online_reader.load(*args)
            options = dict(base=self.base) if change else dict(official=True)
            result = online_reader.load(*args, **options)
            self.assertTrue(result.valid and result.v100_single)
            self.assertEqual(result.raw_bytes, self.image)
            self.assertEqual(online_reader.load(*args, pairing_key="2867", **options).sha256,
                             self.single["pairing_plan"]["test_sha256"])
            with self.assertRaises(ValueError):
                online_reader.load(*args, panel=True, **options)
            with self.assertRaises(ValueError):
                online_reader.load(source, "v100", "0" * 64, **options)
        with self.assertRaises(ValueError):
            online_reader.load(patches, "v100", self.single["sha256"], base=self.base[:-1])
        online_reader.fetch = lambda *_: self.fail("unexpected network access")
        for source in (full, patches):
            self.assertEqual(online_reader.load(source, "v100", self.single["sha256"]).raw_bytes, self.image)


if __name__ == "__main__":
    unittest.main()
