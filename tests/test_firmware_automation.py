"""Offline publication tests. All Git transports are local and GitHub calls are simulated."""
import json
import os
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import firmware_ci as ci
from firmware import archive
import publish_firmware as pub


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.old = dict(version="26.12.28", pairing="D789", targets={"a": {"sha256": "old"}})
        self.new = dict(self.old, targets={"a": {"sha256": "new", "category": "c",
                                                  "family": "f", "directory": "d"}})
        self.bumped = dict(self.new, version=ci.bump(self.old["version"]))

    def check(self, current, **kwargs):
        return ci.check_record(self.old, current, archive.json_bytes(current), **kwargs)

    def test_output_names_and_standalone_summaries(self):
        source = Path("P2400_fixture_V2.7.bin")
        self.assertEqual(pub.build.output_stem(source, "p2400", "2026.12.30"),
                         "P2400_V2.7_LumaFlash_p2400_2026.12.30")
        self.assertTrue(pub.build.output_stem(source, "p2400", "2026.12.30", historical=True)
                        .startswith(source.stem + "_"))
        self.assertFalse(set(pub.full.INFO_FIELDS) & {"source", "base", "input_sha256"})

    def test_distribution_names_keep_protocol_model_boundaries(self):
        from flasher.firmware_probe import g3_device_id_matches_text
        for key, model, filename in (("it30pros", "iT30ProS", "iT30ProS_V1.07.bin"),
                                     ("it32_wz", "iT32", "iT32_V1.18_WZ.bin"),
                                     ("x2tc", "X2TC", "X2TC_Z02_V1.01.bin")):
            name = pub.build.output_stem(Path(filename), key, "2026.12.30") + ".bin"
            self.assertTrue(g3_device_id_matches_text(model, name))
            self.assertFalse(g3_device_id_matches_text(model + "X", name))

        for key, source, marker in (("it32_wz", "iT32_V1.18_WZ.bin", "_WZ"),
                                    ("ad200a", "AD200pro_V1.60_VerA.bin", "_VerA")):
            stem = pub.build.output_stem(Path(source), key, "2026.12.30")
            self.assertTrue(stem.split("_LumaFlash_")[0].endswith(marker))

    def test_approved_device_identifiers_are_exact_and_positional(self):
        check = pub.full.compat.exposure.check_image
        data = bytes(0xF751F) + b"V100S      \x14\x1e"
        check("v100s", data)
        for changed in (data[:-1], data + b"Godox", b" " + data, data.lower(), bytes(len(data))):
            with self.assertRaises(ValueError):
                check("v100s", changed)
        for text in (b"Godox", "Godox".encode("utf-16le")):
            with self.assertRaises(ValueError):
                check("v100_single", text)

    def test_source_labels_do_not_include_historical_name_digests(self):
        compat = pub.full.compat
        self.assertFalse(set(compat.TARGET_FIELDS) & {"components", "base", "variants"})
        self.assertEqual(set(compat.SOURCE_REFS) | set(compat.patch.X3_PRO_SOURCES),
                         set(pub.build.registry()))
        for key, alias in compat.SOURCE_REFS.items():
            self.assertEqual("device-" + key, compat.public_source(key, alias))
            with self.assertRaises(ValueError):
                compat.public_source(key, "other.bin")
        with self.assertRaises(ValueError):
            compat.public_source("demo", "Demo input.bin")
        self.assertEqual(compat.base_hint("demo", Path("Demo input.bin")), "demo.bin")
        for key, spec in compat.patch.X3_PRO_SOURCES.items():
            self.assertEqual(spec.filename, compat.public_source(key, spec.filename))
            self.assertEqual(spec.filename, compat.base_hint(key, Path(spec.filename)))

    def test_pairing_migration_requires_all_variants(self):
        previous = dict(self.old, pairing=pub.pairing.PREVIOUS,
                        targets={"a": {"sha256": "old", "linked": "paired"}})
        current = dict(self.old, pairing=pub.pairing.DEFAULT,
                       targets={"a": {"sha256": "new", "linked": "new-linked"}})
        self.assertEqual(ci.decide(previous, current), "propose")
        with self.assertRaises(ValueError):
            ci.decide(current, previous)
        for partial in ({"sha256": "old", "linked": "new-linked"},
                        {"sha256": "new", "linked": "paired"}, {"sha256": "new"}):
            with self.assertRaises(ValueError):
                ci.decide(previous, dict(current, targets={"a": partial}))

    def test_source_and_version_pr(self):
        self.assertEqual(self.check(self.new), "propose")
        self.assertEqual(self.check(self.bumped, version_pr=True, changed_files={str(ci.RECORD)}), "publish")
        self.assertEqual(self.check(dict(self.old, version=self.bumped["version"]),
                                    version_pr=True, changed_files={str(ci.RECORD)}), "publish")
        for row in (self.old, self.new,
                    dict(self.bumped, version="26.12.28.3")):
            with self.assertRaises(ValueError):
                self.check(row, version_pr=True)
        with self.assertRaises(ValueError):
            ci.check_record(self.old, self.new, archive.json_bytes(self.old))
        with self.assertRaises(ValueError):
            self.check(self.bumped, changed_files={str(ci.RECORD), "keypatch/common.py"})
        with self.assertRaises(ValueError):
            self.check(self.new, changed_files={str(ci.RECORD)})

    def test_date_migration_is_record_only_and_preserves_all_metadata(self):
        old = dict(self.old, version="2026.12.28.1")
        self.assertLess(pub.version_key(old["version"]), pub.version_key(self.old["version"]))
        self.assertEqual(ci.check_record(old, self.old, archive.json_bytes(self.old),
                         version_pr=True, changed_files={str(ci.RECORD)}), "publish")
        with self.assertRaises(ValueError):
            ci.decide(old, dict(self.old, targets={"a": {"sha256": "old", "plan": "changed"}}))
        for changed in ({"sha256": "new"}, {"sha256": "old", "linked": "new"},
                        {"sha256": "new", "plan": "new"}):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "migration"):
                ci.decide(old, dict(self.old, targets={"a": changed}))
        with self.assertRaises(ValueError):
            ci.decide(self.old, old)
        with self.assertRaises(ValueError):
            ci.check_record(old, self.old, archive.json_bytes(self.old), changed_files={"README.md"})

    def test_calendar_rollover_and_same_day_revisions(self):
        self.assertEqual(ci.source_day(1798409660), date(2026, 12, 28))
        self.assertEqual(ci.bump("26.12.28"), "26.12.28.1")
        self.assertEqual(ci.bump("26.12.28.9"), "26.12.28.10")
        self.assertEqual(ci.bump("26.12.28.2", date(2027, 1, 3)), "27.1.3")
        self.assertEqual(ci.bump("2026.12.30.1"), "26.12.30.2")
        self.assertEqual(ci.bump("2026.12.30.1", date(2026, 12, 31)), "26.12.31")
        tomorrow = dict(self.new, version="26.12.29")
        self.assertEqual(self.check(tomorrow, source_date=date(2026, 12, 29)), "publish")
        with self.assertRaises(ValueError):
            self.check(tomorrow, source_date=date(2026, 12, 28))
        # Later commits on main must not move an existing proposal to a new day.
        self.assertEqual(self.check(tomorrow, source_date=date(2026, 12, 30)), "publish")
        with tempfile.TemporaryDirectory() as tmp:
            proposal = Path(tmp) / "proposal"
            candidate = dict(tomorrow, targets={"a": dict(tomorrow["targets"]["a"], sha256="rebuilt")})
            ci.proposal(self.old, self.new, "a" * 40, proposal, date(2026, 12, 29), candidate=candidate)
            self.assertEqual(json.loads((proposal / "release.json").read_bytes()), candidate)
        for invalid in ("26.2.29", "26.13.1", "26.1.01", "26.1.1.0", "26.1.1.01", "26.1.1-beta"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                pub.version_key(invalid)

    def test_metadata_cannot_propose_but_linked_changes_can(self):
        for field, action in (("directory", "unchanged"), ("linked", "propose")):
            row = dict(self.old["targets"]["a"], **{field: "changed"})
            self.assertEqual(self.check(dict(self.old, targets={"a": row})), action)

    def test_resume_only_the_exact_snapshot_after_a_partial_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            previous, output = root / "manifest.json", root / "output"
            saved = root / "release.json"
            current = dict(self.old, commit="a" * 40, source_date=1798409660)
            saved.write_bytes(archive.json_bytes(self.old))
            with (mock.patch.object(ci, "verify", return_value=current),
                  mock.patch.object(ci, "record", return_value=self.old),
                  mock.patch.object(ci, "RECORD", saved),
                  mock.patch.object(ci.subprocess, "check_output", return_value=current["commit"]),
                  mock.patch.object(sys, "argv", ["ci", tmp, "--previous", str(previous), "--output", str(output)])):
                previous.write_bytes(archive.json_bytes(dict(current, commit="b" * 40)))
                ci.main()
                previous.write_bytes(archive.json_bytes(current))
                ci.main()
            self.assertEqual(output.read_text().splitlines(), ["action=unchanged", "action=resume"])


class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.tree = self.root / "tree"
        self.tree.mkdir()
        self.doc = {"version": "2026.12.28.1", "commit": "a" * 40, "source_date": 1798409660}
        (self.tree / "manifest.json").write_bytes(archive.json_bytes(self.doc))

    def test_bundle_must_match_tree_and_subset(self):
        name = "manifest.json"
        files = pub.hashes(self.tree)
        bundle = self.root / "category.zip"
        pub.full.bundle({name: (self.tree / name).read_bytes()}, bundle.name, self.root)
        pub.verify_bundle(bundle, self.tree, files)
        with self.assertRaises(ValueError):
            pub.verify_bundle(bundle, self.tree, {})
        (self.tree / name).write_bytes(b"modified")
        with self.assertRaises(ValueError):
            pub.verify_bundle(bundle, self.tree, files)

    def test_full_archive_readme_guides_selection_and_recovery(self):
        text = pub.full.readme(dict(self.doc, version="26.12.28.1", count=127, targets=[])).decode()
        for hint in ("型号、卡口、升级协议和基版", "SHA-256", "备份回退固件", "供电稳定",
                     "请勿写入 ZIP、JSON", "刷入 X3 Pro N 会改写热靴固件", "关闭双芯片 TTL"):
            self.assertIn(hint, text)

    def test_one_page_links_every_platform_and_category(self):
        title, notes = pub.release_page("release-27.1.3", self.doc["commit"])
        self.assertIn("27.1.3", title)
        for text in ("Windows-x64.exe", "macOS-arm64.dmg", "Android.apk", "LumaFlash-27.1.3.zip",
                     "LumaFlash-Firmware-27.1.3.zip", "LumaFlash-release.json",
                     "SHA256SUMS", "D789", "X3 Pro N", *pub.full.contract.FULL_CATEGORIES):
            self.assertIn(text, notes)
        self.assertNotIn("/releases/tag/", notes)
        self.assertIn("X3 Pro N 会改写热靴固件", notes)
        self.assertIn("切勿写入 ZIP、清单或 .lfp", notes)
        for tag in ("apps-27.1.3", "fw-27.1.3", "v27.1.3", "release-2027.1.3"):
            with self.assertRaises(ValueError):
                pub.release_page(tag, self.doc["commit"])

    def replay(self, existing, *, corrupt=False, extra=False, advanced=False, stale=None):
        tag, source = "release-27.1.3", self.doc["commit"]
        (self.tree / "missing").write_bytes(b"extra")
        present = {"manifest.json"} if existing == "draft" else set(pub.hashes(self.tree))
        actions = []

        def gh(*args):
            if args[0] == "git":
                self.assertEqual(args[:2], ("git", "ls-remote"))
                if args[-1] == "refs/heads/main":
                    return "b" * 40 if advanced and "download" in actions else source
                return ""
            self.assertEqual(args[:2], ("gh", "release"))
            action = args[2]
            actions.append(action)
            if action == "list":
                rows = [dict(tagName=tag, isDraft=existing == "draft")] if existing else []
                if stale:
                    rows.append(dict(tagName=stale, isDraft=False))
                return json.dumps(rows)
            self.assertEqual(args[3], tag)
            if action == "create":
                self.assertIn("--draft", args)
                self.assertIn(source, args)
            elif action == "view":
                return json.dumps(dict(assets=[dict(name=k) for k in present | ({"other"} if extra else set())],
                                       targetCommitish=source))
            elif action == "download":
                for name in present:
                    data = b"wrong" if corrupt else (self.tree / name).read_bytes()
                    (Path(args[-1]) / name).write_bytes(data)
            elif action == "upload":
                self.assertEqual(args[6:], (self.tree / "missing",))
                present.add("missing")
            elif action == "edit":
                self.assertEqual(args[6:8], ("--draft=false", "--latest"))
                title, notes = pub.release_page(tag, source)
                self.assertEqual(args[8:], ("--title", title, "--notes", notes))
                self.assertNotIn("/apps-", notes)
            else:
                self.fail(args)

        with mock.patch.object(pub, "run", side_effect=gh):
            pub.release(tag, self.tree, commit=source)
        return actions

    def test_compatibility_page_mirrors_only_the_verified_feed(self):
        from flasher import app_release
        version = "26.12.31"
        signed = {t: app_release.Asset(version, t, 1, "f" * 64)
                  for t in ("Windows-x64", "macOS-arm64", "Android", "Studio")}
        names = [app_release.MANIFEST, *(a.name for a in signed.values())]
        for name in names:
            (self.tree / name).write_bytes(name.encode())
        uploaded = {}

        def upload(tag, folder, commit, data, title, notes, *, latest=True):
            self.assertEqual(commit, self.doc["commit"])
            uploaded[tag] = (latest, pub.hashes(folder))

        with mock.patch.object(pub, "run", side_effect=[self.doc["commit"], "[]", "", ""]), \
                mock.patch.object(app_release, "verify", return_value=signed) as verify, \
                mock.patch.object(pub, "_upload", side_effect=upload):
            pub.release("release-" + version, self.tree, commit=self.doc["commit"], compat_apps=True)
        verify.assert_called_once_with(app_release.MANIFEST.encode(), version)
        self.assertEqual(uploaded["release-" + version], (True, pub.hashes(self.tree)))
        self.assertEqual(uploaded["apps-" + version], (False, {k: pub.hashes(self.tree)[k] for k in names}))

    def test_new_draft_resume_and_public_idempotence(self):
        self.assertEqual(self.replay(None), ["list", "create", "download", "edit"])
        self.assertEqual(self.replay("draft"), ["list", "view", "download", "upload", "download", "edit"])
        self.assertEqual(self.replay("public"), ["list", "download"])

    def test_never_replace_draft_assets_or_publish_an_outdated_snapshot(self):
        for key, error in (("extra", "Unexpected draft"), ("corrupt", "Different draft assets"),
                           ("advanced", "Main advanced")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, error):
                self.replay("draft", **{key: True})
        for tag in ("release-2027.1.4", "apps-27.1.3", "fw-27.1.3", "v27.1.3.1"):
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, "rollback"):
                self.replay("draft", stale=tag)


class CacheTests(unittest.TestCase):
    def test_authenticated_restore_does_not_leave_partial_files(self):
        try:
            import firmware_cache as cache
        except ModuleNotFoundError as exc:
            if exc.name == "cryptography":
                self.skipTest("The firmware workflow installs cryptography")
            raise
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cache.build, "configure"):
            root = Path(tmp)
            source, blob, restored = root / "source", root / "cache", root / "restored"
            source.mkdir()
            hashes = {}
            for name in ("a", "b"):
                data = name.encode()
                (source / name).write_bytes(data)
                hashes[name] = archive.sha(data)

            def run(action, directory):
                with (mock.patch.dict(os.environ, FIRMWARE_CACHE_KEY="11" * 32),
                      mock.patch.object(cache.build, "expected", return_value=hashes)):
                    cache.run(action, directory, blob)

            run("seal", source)
            run("restore", restored)
            self.assertEqual(pub.hashes(restored), hashes)
            hashes["b"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                run("restore", root / "bad")
            self.assertFalse((root / "bad").exists())
