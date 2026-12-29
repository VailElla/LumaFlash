"""Offline publication tests. All Git transports are local and GitHub calls are simulated."""
import json
from datetime import date
import os
from pathlib import Path
import subprocess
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
        for row in (self.old, self.new, dict(self.old, version=self.bumped["version"]),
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
        tomorrow = dict(self.new, version="26.12.29")
        self.assertEqual(self.check(tomorrow, source_date=date(2026, 12, 29)), "publish")
        with self.assertRaises(ValueError):
            self.check(tomorrow, source_date=date(2026, 12, 28))
        # Later commits on main must not move an existing proposal to a new day.
        self.assertEqual(self.check(tomorrow, source_date=date(2026, 12, 30)), "publish")
        with tempfile.TemporaryDirectory() as tmp:
            proposal = Path(tmp) / "proposal"
            ci.proposal(self.old, self.new, "a" * 40, proposal, date(2026, 12, 29))
            self.assertEqual(json.loads((proposal / "release.json").read_bytes()), tomorrow)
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

    def test_download_pages_separate_installers_images_and_patches(self):
        source = self.doc["commit"]
        for version in ("2026.12.28.1", "27.1.3"):
            title, notes = pub.release_page("fw-" + version, source)
            compat_title, compat_notes = pub.release_page("v" + version, source)
            catalog = pub.full.readme(dict(version=version, commit=source, count=127, targets=[])).decode()
            self.assertIn("127 个版本", catalog)
            self.assertIn("设备固件", title)
            self.assertIn("兼容差分包", compat_title)
            for page in (notes, compat_notes, catalog):
                self.assertIn(f"https://github.com/{pub.REPO}/releases/latest", page)
            self.assertIn("/tree/fw-" + version, notes)
            self.assertIn(f"LumaFlash-Firmware-{version}.zip", notes)
            self.assertIn("D789", notes)
            self.assertIn("X3 Pro N", notes)
            self.assertIn("/commit/" + source, notes)
            self.assertIn("/releases/tag/fw-" + version, compat_notes)
            self.assertIn(f"LumaFlash-{version}.zip", compat_notes)
            self.assertIn("D789", compat_notes)
            self.assertIn("底包", compat_notes)
            self.assertIn(".lfp", compat_notes)
        with self.assertRaises(ValueError):
            pub.release_page("apps-2026.12.28.4", source)

    def test_new_pages_keep_their_tags_and_never_replace_latest_or_edit_public_releases(self):
        for tag, source in (("fw-27.1.3", None), ("v27.1.3", self.doc["commit"])):
            title, notes = pub.release_page(tag, self.doc["commit"])
            for existing in (False, True):
                def gh(*args):
                    if args[2] == "list":
                        return json.dumps([dict(tagName=tag, isDraft=False)] if existing else [])
                    self.assertEqual(args[3], tag)
                    if args[2] == "download":
                        (Path(args[-1]) / "manifest.json").write_bytes((self.tree / "manifest.json").read_bytes())
                    elif args[2] == "create":
                        self.assertIn("--draft", args)
                        self.assertEqual(args[args.index("--title") + 1], title)
                        self.assertEqual(args[args.index("--notes") + 1], notes)
                    elif args[2] == "edit":
                        self.assertEqual(args[-2:], ("--draft=false", "--latest=false"))
                    else:
                        self.fail(args)

                with mock.patch.object(pub, "run", side_effect=gh) as run:
                    pub.release(tag, self.tree, title, notes, commit=source)
                self.assertEqual([call.args[2] for call in run.call_args_list],
                                 ["list", "download"] if existing else ["list", "create", "download", "edit"])

    @mock.patch.dict(os.environ, GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_GLOBAL=os.devnull)
    def test_atomic_snapshot_and_retry(self):
        remote = self.root / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        with (mock.patch.object(pub, "REMOTE", str(remote)),
              mock.patch.object(pub, "latest", return_value="old-latest"),
              mock.patch.object(pub, "verify", return_value=self.doc),
              mock.patch.object(pub, "release") as release):
            release.side_effect = RuntimeError("interrupted upload")
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                pub.publish(self.root, execute=True)
            first = pub.refs()
            tip = first[pub.BRANCH]
            self.assertEqual(first["refs/tags/fw-" + self.doc["version"]], tip)
            self.assertEqual(pub.run("git", "show", "-s", "--format=%P", tip, cwd=remote), "")
            release.side_effect = None
            pub.publish(self.root, execute=True)
            self.assertEqual(pub.refs(), first)
            (self.tree / "extra").write_bytes(b"different tree")
            with self.assertRaisesRegex(ValueError, "replace a release tag"):
                pub.publish(self.root, execute=True)
            self.doc["version"] = "26.12.29"
            with self.assertRaisesRegex(ValueError, "Future firmware date"):
                pub.publish(self.root, execute=True)
            self.assertEqual(pub.refs(), first)
            self.doc["version"] = "26.12.28"
            with mock.patch.object(pub, "record", side_effect=[
                dict(version="2026.12.28.1", targets={"a": "old"}),
                dict(version="26.12.28", targets={"a": "new"}),
            ]), self.assertRaisesRegex(ValueError, "migration"):
                pub.publish(self.root, execute=True)
            self.assertEqual(pub.refs(), first)
            self.doc["version"] = "2026.12.28.0"
            with self.assertRaisesRegex(ValueError, "rollback"):
                pub.publish(self.root, execute=True)
            self.assertEqual(pub.refs(), first)

    def test_draft_retry_fills_only_missing_assets_and_preserves_latest(self):
        (self.tree / "missing").write_bytes(b"extra")
        for tag, source in (("fw-test", None), ("v-test", self.doc["commit"])):
            present = {"manifest.json"}
            edits = []

            def gh(*args):
                self.assertEqual(args[:2], ("gh", "release"))
                action = args[2]
                if action == "list":
                    return json.dumps([dict(tagName=tag, isDraft=True)])
                if action == "view":
                    return json.dumps(dict(assets=[dict(name=k) for k in present], targetCommitish=source))
                if action == "download":
                    for name in present:
                        (Path(args[-1]) / name).write_bytes((self.tree / name).read_bytes())
                elif action == "upload":
                    self.assertEqual(args[6:], (self.tree / "missing",))
                    present.add("missing")
                elif action == "edit":
                    edits.append(args[-2:])
                else:
                    self.fail(action)

            with mock.patch.object(pub, "run", side_effect=gh):
                pub.release(tag, self.tree, "title", "notes", commit=source)
            self.assertEqual(edits, [("--draft=false", "--latest=false")])

    def test_mismatched_draft_is_never_published(self):
        with mock.patch.object(pub, "run", side_effect=[
                '[{"tagName":"fw-test","isDraft":true}]', '{"assets":[{"name":"other"}]}']) as run:
            with self.assertRaisesRegex(ValueError, "Unexpected draft"):
                pub.release("fw-test", self.tree, "title", "notes")
            self.assertEqual(run.call_count, 2)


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
