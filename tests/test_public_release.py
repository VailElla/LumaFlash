"""Synthetic tests for the distributable archive, independent of device inputs."""

import base64
import copy
from http.client import HTTPResponse, IncompleteRead
import io
from pathlib import Path
import re
import ssl
import struct
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError, URLError
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import public_release as release
from firmware import archive
from flasher import local_patch as patch
from flasher.firmware_probe import pack_g3_v2_container
from flasher.online import OnlineFirmware, _parse, download


class ReleaseDownloadTests(unittest.TestCase):
    url = "https://updates.example/releases/latest/download/manifest.json"

    @staticmethod
    def response(body, length=None):
        header = f"Content-Length: {length}\r\n" if length is not None else ""
        wire = f"HTTP/1.1 200 OK\r\n{header}Connection: close\r\n\r\n".encode() + body
        sock = mock.Mock()
        sock.makefile.return_value = io.BytesIO(wire)
        response = HTTPResponse(sock)
        response.begin()
        return response

    @mock.patch("flasher.online.urllib.request.build_opener")
    def test_bounded_http_response_read_rejects_early_eof(self, opener):
        get = opener.return_value.open
        for name, body in (("manifest.json", b'{"schema":1}'), ("changes.zip", b"PK\x03\x04data")):
            with self.subTest(name=name):
                get.reset_mock()
                first = self.response(body[:2], len(body))
                second = self.response(body, len(body))
                get.side_effect = [first, second]
                url = self.url.replace("manifest.json", name)
                self.assertEqual(download(url, len(body)), body)
                self.assertEqual(get.call_count, 2)
                self.assertTrue(first.closed and second.closed)

    @mock.patch("flasher.online.urllib.request.build_opener")
    def test_real_responses_obey_bounds_and_retry_budget(self, opener):
        get = opener.return_value.open
        get.side_effect = [self.response(b"x", 4) for _ in range(3)]
        with self.assertRaises(IncompleteRead):
            download(self.url, 4)
        self.assertEqual(get.call_count, 3)
        for length, body in ((5, b"x"), (None, b"12345")):
            get.reset_mock()
            get.side_effect = [self.response(body, length)]
            with self.assertRaises(ValueError):
                download(self.url, 4)
            self.assertEqual(get.call_count, 1)
        get.side_effect = [self.response(b"data")]
        self.assertEqual(download(self.url, 4), b"data")

    @mock.patch("flasher.online.urllib.request.build_opener")
    def test_interrupted_get_restarts_with_no_partial_bytes(self, opener):
        partial = mock.MagicMock()
        partial.__enter__.return_value.status = 200
        partial.__enter__.return_value.length = None
        partial.__enter__.return_value.read.side_effect = IncompleteRead(b"stale")
        valid = mock.MagicMock()
        valid.__enter__.return_value.status = 200
        valid.__enter__.return_value.length = 5
        valid.__enter__.return_value.read.return_value = b"fresh"
        get = opener.return_value.open
        get.side_effect = [URLError(ssl.SSLEOFError()), partial, valid]
        self.assertEqual(download(self.url, 5), b"fresh")
        self.assertEqual(get.call_args_list, [mock.call(self.url, timeout=15)] * 3)
        partial.__exit__.assert_called_once()
        valid.__enter__.return_value.read.assert_called_once_with(6)

    @mock.patch("flasher.online.urllib.request.build_opener")
    def test_fail_closed_on_permanent_errors_and_limit_disconnects(self, opener):
        get = opener.return_value.open
        for error, attempts in (
            (ConnectionResetError(), 3),
            (URLError(ssl.SSLCertVerificationError()), 1),
            (HTTPError(self.url, 403, "denied", {}, None), 1),
            (TimeoutError(), 1),
        ):
            with self.subTest(error=repr(error)):
                get.reset_mock()
                get.side_effect = error
                with self.assertRaises(type(error)):
                    download(self.url, 4)
                self.assertEqual(get.call_count, attempts)
        get.reset_mock()
        get.side_effect = None
        get.return_value.__enter__.return_value.status = 200
        get.return_value.__enter__.return_value.length = None
        get.return_value.__enter__.return_value.read.return_value = b"large"
        with self.assertRaises(ValueError):
            download(self.url, 4)
        self.assertEqual(get.call_count, 1)


class BundledReleaseTests(unittest.TestCase):
    def test_clients_use_the_same_verified_update(self):
        root = Path(__file__).resolve().parents[1]
        android = root / "android_flasher/app"
        desktop = (root / "studio/guide.py").read_text(encoding="utf-8")
        gradle = (android / "build.gradle.kts").read_text(encoding="utf-8")
        activity = (android / "src/main/java/io/github/vailella/lumaflash/flasher/MainActivity.kt").read_text(
            encoding="utf-8"
        )
        home = (root / "studio/static/home.html").read_text(encoding="utf-8")
        version, = re.findall(r'^PACK = "LumaFlash-([0-9.]+)\.zip"$', desktop, re.MULTILINE)
        digest, = re.findall(r'^PACK_SHA = "([0-9a-f]{64})"$', desktop, re.MULTILINE)
        archive = f"LumaFlash-{version}.zip"
        self.assertIn(f'rootProject.file("../changes/{archive}")', gradle)
        self.assertIn(f'check(digest == "{digest}")', gradle)
        self.assertIn(f'const val CHANGE_PACK = "{archive}"', activity)
        self.assertIn(version, home)
        control_ids = re.findall(r'\bid="([^"]+)"', home)
        self.assertEqual(len(control_ids), len(set(control_ids)))
        for old in ("standard", "panel", "autoPanel", "panelChoice"):
            self.assertNotIn(old, control_ids)
        self.assertIn('id="file" aria-pressed="true">已有完整固件', home)
        self.assertIn('id="make" aria-pressed="false">制作增强固件', home)
        self.assertIn("校验通过后自动进入第 3 步", home)

    def test_x3_pro_input_bindings_match_the_device_registry_and_android(self):
        from firmware.build import configure, registry
        configure(release.ROOT)
        import devices
        import target_identity
        catalog = registry()
        android = (release.ROOT / "android_flasher/app/src/main/java/io/github/vailella/"
                   "lumaflash/flasher/LocalPatch.kt").read_text(encoding="utf-8")
        self.assertEqual(set(patch.X3_PRO_SOURCES), {k for k in catalog if k.startswith("x3pro")})
        for name, source in patch.X3_PRO_SOURCES.items():
            record = catalog[name]
            identity = target_identity.identify(record)
            self.assertEqual(source, (
                identity["mount"], record["model"], identity["input_version"], Path(record["image"]).name,
                devices.load(name).SPEC.image_size, record["sha256"]))
            kotlin = (f'"{name}" to X3ProSource("{source.mount}", "{source.model}", "{source.version}", '
                      f'"{source.filename}", {source.size}, "{source.digest}")')
            self.assertIn(kotlin, " ".join(android.split()))


class LocalPatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        body = struct.pack("<II", 0x20004000, 0x08004101) + bytes(2040)
        self.image = pack_g3_v2_container(body, "AD200Pro.bin")
        source = bytearray(self.image)
        source[11] ^= 0x80
        source[81:85] = bytes.fromhex("103264ab")
        self.base = bytes(source)
        self.delta = patch.encode(self.base, self.image)
        self.spec = dict(format="LFP1", filename="ad200.lfp", size=len(self.delta),
                         sha256=patch.sha(self.delta), base_name="AD200 Pro.bin", base_kind="device",
                         base_size=len(self.base), base_sha256=patch.sha(self.base))
        self.row = dict(id="ad200", model="AD200 Pro", filename="ad200.bin", size=len(self.image),
                        sha256=patch.sha(self.image), input_sha256=patch.sha(self.base),
                        generation="G3", checks=1, patch=self.spec)
        self.doc = dict(schema=1, distribution=patch.DISTRIBUTION, targets=[self.row], version="demo", count=1)
        self.url = "https://example.org/releases/manifest.json"
        self.bundle = self.root / "LumaFlash-demo.zip"
        self.make_zip()

    def make_zip(self, extra=None):
        files = {"patches/" + self.spec["filename"]: self.delta, "manifest.json": archive.json_bytes(self.doc)}
        files["SHA256SUMS"] = archive.checksums({k: patch.sha(v) for k, v in files.items()})
        if extra:
            files.update(extra)
        with zipfile.ZipFile(self.bundle, "w") as z:
            for name, content in files.items():
                z.writestr(name, content)

    def test_unchanged_bytes_are_absent_and_runs_are_canonical(self):
        pos = patch.HEADER.size
        self.assertEqual(self.delta[pos:pos+9], struct.pack("<II", 11, 1) + b"\x80")
        self.assertEqual(self.delta[pos+9:pos+17], struct.pack("<II", 81, 4))
        self.assertEqual(len(self.delta), pos + 21)
        self.assertNotIn(self.base, self.delta)
        self.assertNotIn(self.image, self.delta)
        self.assertEqual(patch.apply(self.row, self.delta, self.base), self.image)
        with self.assertRaises(ValueError):
            patch.encode(self.base, self.base)

    def panel_fixture(self, name="x3pros", mount="S"):
        self.base = struct.pack("<II", 0x20004000, 0x08020101) + bytes(2040)
        self.image = self.base[:-1] + b"\x02"
        self.delta = patch.encode(self.base, self.image)
        linked = self.base[:-1] + b"\x03"
        changes = patch.encode(self.base, linked)
        source = patch.X3_PRO_SOURCES[name]._replace(digest=patch.sha(self.base), size=len(self.base))
        binding = mock.patch.dict(patch.X3_PRO_SOURCES, {name: source})
        binding.start()
        self.addCleanup(binding.stop)
        self.spec.update(filename=name + ".lfp", size=len(self.delta), base_name=source.filename,
                         base_size=len(self.base), base_sha256=patch.sha(self.base), sha256=patch.sha(self.delta))
        self.row.update(id=name, model=source.model, mount=mount, input_sha256=patch.sha(self.base),
                        catalog_matched=True, input_version=source.version, source=source.filename,
                        size=len(self.image), filename=name + ".bin", sha256=patch.sha(self.image),
                        lumasync=dict(format=patch.FORMAT, sha256=patch.sha(linked),
                                      data=base64.b64encode(changes).decode(), patch_sha256=patch.sha(changes)))
        self.make_zip()
        return linked

    def test_historical_panel_labels_bind_exact_mount_and_version(self):
        for name, source in patch.X3_PRO_SOURCES.items():
            self.assertTrue(patch._matches_source(source, source.filename))
            old = f"X3pro_{source.mount}_{source.version.lower()}_app.bin"
            self.assertTrue(patch._matches_source(source, old))
            for wrong in (old.upper(), old.replace("_v", "_v0"), old.replace("_app", "_other"),
                          old.replace(f"_{source.mount}_", "_Z_")):
                self.assertFalse(patch._matches_source(source, wrong), name)

    def test_repacked_s_input_cannot_be_relabelled_as_another_mount(self):
        self.panel_fixture()
        for name, source in patch.X3_PRO_SOURCES.items():
            if name == "x3pros":
                continue
            # Even the size and all visible names agree. Only the trusted input digest differs.
            replacement = source._replace(size=len(self.base))
            with self.subTest(target=name), mock.patch.dict(patch.X3_PRO_SOURCES, {name: replacement}):
                self.row.update(id=name, model=source.model, mount=source.mount, source=source.filename,
                                input_version=source.version, filename=name + ".bin")
                self.spec.update(filename=name + ".lfp", base_name=source.filename)
                self.make_zip()
                base = self.root / source.filename
                base.write_bytes(self.base)
                for panel in (True, False):
                    output = self.root / f"wrong-{name}-{panel}.bin"
                    with self.assertRaisesRegex(ValueError, "X3 Pro"):
                        release.apply_one(self.bundle, name, base, output, panel=panel)
                    self.assertFalse(output.exists())
                with self.assertRaisesRegex(ValueError, "X3 Pro"):
                    _parse(archive.json_bytes(self.doc))

    def test_all_mounts_explicit_assembly_preserves_standard_and_member_count(self):
        for name, mount in patch.PANEL_MOUNTS.items():
            with self.subTest(name=name):
                linked = self.panel_fixture(name, mount)
                doc, files = release.unpack(self.bundle)
                self.assertEqual(doc["count"], 1)
                self.assertEqual(len(files), 3)
                source = self.root / "input.bin"
                source.write_bytes(self.base)
                for panel, expected in [(False, self.image), (True, linked)]:
                    output = self.root / f"{name}-{panel}.bin"
                    release.apply_one(self.bundle, name, source, output, panel=panel)
                    self.assertEqual(output.read_bytes(), expected)

    def test_panel_metadata_must_bind_to_target_base_and_distinct_result(self):
        self.panel_fixture()
        for attrs in [dict(mount="C"), dict(generation="G2"), dict(lumasync=None),
                      dict(input_sha256="1"*64), dict(id="ad200", patch={**self.spec,"filename":"ad200.lfp"})]:
            with self.subTest(attrs=attrs), self.assertRaises(ValueError):
                _parse(archive.json_bytes({**self.doc, "targets":[{**self.row, **attrs}]}))
        for changes in [dict(data="bad+"), dict(data="!"*131073), dict(format="unknown"),
                        dict(sha256=self.row["sha256"]), dict(sha256="a"*64),
                        dict(patch_sha256="a"*64), dict(url="https://example.org/other")]:
            row = {**self.row, "lumasync": {**self.row["lumasync"], **changes}}
            with self.subTest(fields=list(changes)), self.assertRaises(ValueError):
                _parse(archive.json_bytes({**self.doc, "targets":[row]}))

    def test_linked_download_never_aliases_normal_cache_or_sends_input(self):
        linked = self.panel_fixture()
        def fetch(url, limit):
            if url == self.url:
                return archive.json_bytes(self.doc)
            self.assertEqual(url, self.url.replace("manifest.json", self.bundle.name))
            return self.bundle.read_bytes()
        client = OnlineFirmware(self.root, fetch)
        row, = client.catalog(self.url)["targets"]
        self.assertEqual(row["lumasync"], {"sha256": patch.sha(linked)})
        args = self.url, row["id"]
        self.assertEqual(client.load(*args, row["sha256"], base=self.base).sha256, patch.sha(self.image))
        with self.assertRaises(patch.LocalBaseRequired):
            client.load(*args, patch.sha(linked), panel=True)
        with self.assertRaises(ValueError):
            client.load(*args, row["sha256"], panel=True)
        with self.assertRaises(ValueError):
            client.load(*args, patch.sha(linked))
        with self.assertRaises(ValueError):
            client.load(*args, patch.sha(linked), panel=True, base=self.image)
        self.assertEqual(client.load(*args, patch.sha(linked), panel=True, base=self.base).sha256, patch.sha(linked))
        def offline(*args):
            raise OSError("offline")
        client.fetch = offline
        with self.assertRaises(OSError):
            client.catalog()
        self.assertTrue(client.catalog(self.url)["offline"])
        self.assertEqual(client.load(*args, patch.sha(linked), panel=True).raw_bytes, linked)
        self.assertEqual(client.load(*args, row["sha256"]).raw_bytes, self.image)
        self.row.pop("lumasync")
        client.fetch = fetch
        client.catalog(self.url)
        with self.assertRaisesRegex(ValueError, "没有对应的联动版"):
            client.load(*args, patch.sha(linked), panel=True)

    def test_cached_image_digest_must_match_the_change_header(self):
        # Two equal-sized images are already cached. Only one belongs to the selected patch.
        other = pack_g3_v2_container(struct.pack("<II", 0x20004000, 0x08004101) + bytes(2039) + b"\x01",
                                     "AD200Pro.bin")
        self.assertEqual(len(other), len(self.image))
        client = OnlineFirmware(self.root, lambda url, _: archive.json_bytes(self.doc))
        for image in (self.image, other):
            (self.root / (patch.sha(image) + ".fw")).write_bytes(image)
        (self.root / (patch.sha(self.delta) + ".lfp")).write_bytes(self.delta)
        client.catalog(self.url)
        self.assertEqual(client.load(self.url, "ad200", self.row["sha256"]).raw_bytes, self.image)
        self.row["sha256"] = patch.sha(other)
        client.catalog(self.url)
        with self.assertRaisesRegex(ValueError, "与目标不匹配"):
            client.load(self.url, "ad200", patch.sha(other))

    def test_growth_padding_and_truncation(self):
        for result in (self.image + b"\xff\xff\x00\x81", self.image[:-18]):
            row = copy.deepcopy(self.row)
            data = patch.encode(self.base, result)
            row.update(size=len(result), sha256=patch.sha(result))
            row["patch"].update(size=len(data), sha256=patch.sha(data))
            self.assertEqual(patch.apply(row, data, self.base), result)

    def test_wrong_base_bad_change_digest_or_bad_result(self):
        with self.assertRaises(ValueError):
            patch.apply(self.row, self.delta, bytes(len(self.base)))
        with self.assertRaises(ValueError):
            patch.apply(self.row, self.delta[::-1], self.base)
        corrupt = self.delta[:-1] + b"\x01"
        self.spec.update(sha256=patch.sha(corrupt))
        with self.assertRaisesRegex(ValueError, "合成"):
            patch.apply(self.row, corrupt, self.base)

    def test_bounds_overlap_adjacent_and_zero_rejected_even_with_matching_patch_hash(self):
        head = self.delta[:patch.HEADER.size]
        def run(offset, value):
            return struct.pack("<II", offset, len(value)) + value
        invalid = [b"x" * 7, run(0, b""), run(0, b"\0"), run(0xffffffff, b"a"),
                   run(0, b"ab") + run(1, b"c"), run(0, b"ab") + run(2, b"c"),
                   run(9, b"abc")[:-1], run(15, b"a") + b"xx", run(len(self.image), b"a")]
        for body in invalid:
            data = head + body
            self.spec.update(size=len(data), sha256=patch.sha(data))
            with self.subTest(body=body), self.assertRaises(ValueError):
                patch.apply(self.row, data, self.base)

    def test_manifest_refuses_downgrades_unsafe_paths_and_cross_target_changes(self):
        for change in [dict(filename="../ad200.lfp"), dict(filename="other.lfp"), dict(base_name="../../a.bin"),
                       dict(size=True), dict(base_size=-1), dict(format="script"), dict(base_kind="baseline"),
                       dict(base_sha256="x"*64)]:
            bad = copy.deepcopy(self.doc)
            bad["targets"][0]["patch"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                _parse(archive.json_bytes(bad))
        for bad in (dict(self.doc,distribution="unknown"), dict(self.doc,distribution=None),
                    dict(self.doc,targets=[dict(self.row,url="https://example.org/a.lfp")])):
            with self.assertRaises(ValueError):
                _parse(archive.json_bytes(bad))

    def test_download_requires_local_input_and_reuses_verified_changes_offline(self):
        def fetch(url, limit):
            if url == self.url:
                return archive.json_bytes(self.doc)
            self.assertEqual(url, self.url.replace("manifest.json", self.bundle.name))
            return self.bundle.read_bytes()
        client = OnlineFirmware(self.root, fetch)
        self.assertFalse(client.catalog(self.url)["offline"])
        args = self.url, "ad200", self.row["sha256"]
        with self.assertRaises(patch.LocalBaseRequired) as needed:
            client.load(*args)
        self.assertEqual(needed.exception.expected["base_sha256"], patch.sha(self.base))
        self.assertFalse(list(self.root.glob("*.fw")))
        self.assertEqual((self.root/(patch.sha(self.delta)+".lfp")).read_bytes(), self.delta)
        def offline(*args):
            raise OSError("offline")
        client.fetch = offline
        self.assertTrue(client.catalog()["offline"])
        with self.assertRaises(ValueError):
            client.load(*args, base=self.image)
        self.assertFalse(list(self.root.glob("*.fw")))
        self.assertEqual(client.load(*args, base=self.base).sha256, self.row["sha256"])
        self.assertTrue(client.load(*args).valid)
        with self.assertRaises(ValueError):
            client.load(*args, base=self.image)
        self.assertNotIn(self.base, [f.read_bytes() for f in self.root.glob("*.fw")])

    def test_apply_verifies_all_members_and_does_not_overwrite(self):
        source = self.root / "base.bin"
        source.write_bytes(self.base)
        output = self.root / "result.bin"
        release.apply_one(self.bundle, "ad200", source, output)
        self.assertEqual(output.read_bytes(), self.image)
        with self.assertRaises(FileExistsError):
            release.apply_one(self.bundle, "ad200", source, output)
        with self.assertRaises(ValueError):
            release.apply_one(self.bundle, "ad200", source, self.root/"wrong.dfu")
        for extra in ({"firmware/image.bin": self.image}, {"SHA256SUMS": b"wrong"},
                      {"patches/ad200.lfp": bytes(len(self.delta))}):
            self.make_zip(extra)
            with self.assertRaises(ValueError):
                release.unpack(self.bundle)
