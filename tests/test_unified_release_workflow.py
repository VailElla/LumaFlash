"""Fail-closed offline release orchestration tests; never perform publication."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from flasher import app_release, release_contract as c
from scripts import stage_unified_release as staging, unified_release_workflow as workflow
from scripts import prepare_release_apps as apps

VERSION = "2026.12.31"
SOURCE = "a" * 40
BRIDGE = "apps-2026.12.30"


class ReleaseWorkflow(unittest.TestCase):
    def test_build_copy_pins_both_clients_without_changing_the_source_archive(self):
        tree = self.root / "copy"
        android = "android_flasher/app/"
        activity = android + "src/main/java/io/github/vailella/lumaflash/flasher/MainActivity.kt"
        gradle = android + "build.gradle.kts"
        for name in ("studio/firmware_library.json", "studio/guide.py", "studio/static/home.html",
                     activity, gradle):
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(apps.ROOT / name, tree / name)
        version = "27.1.1"
        spec = {"version": version, "sourceSha256": "a" * 64}
        pack, digest = f"LumaFlash-{version}.zip", "b" * 64
        apps.bind(tree, spec, pack, digest)
        self.assertEqual(json.loads((tree / "studio/firmware_library.json").read_bytes()), spec)
        for name in ("studio/guide.py", gradle, activity):
            self.assertIn(pack, (tree / name).read_text(encoding="utf8"))
        for name in ("studio/guide.py", gradle):
            self.assertIn(digest, (tree / name).read_text(encoding="utf8"))
        self.assertIn(version, (tree / "studio/static/home.html").read_text(encoding="utf8"))
        with (tree / activity).open("a", encoding="utf8") as stream:
            stream.write(pack)
        with self.assertRaisesRegex(ValueError, "Expected one package reference"):
            apps.bind(tree, spec, pack, digest)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.scope = workflow.scope(VERSION, SOURCE, SOURCE, "ci-fixture-5-1", "archive", True)
        self.products = self.root / "products"
        self.receipts = self.root / "receipts"
        self.receipts.mkdir()
        subdir = {"app": "app", "full": "full/assets", "patch": "patch", "library": "library"}
        self.groups = {}
        for section, names in c.required(VERSION).items():
            group = self.products / subdir[section]
            group.mkdir(parents=True)
            self.groups[section] = group
            for name in names:
                original = next((old for old, renamed in staging.RENAME[section].items() if renamed == name), name)
                data = b"a" * 64 + b"  manifest.json\n" if original == "SHA256SUMS" else name.encode()
                (group / original).write_bytes(data)

        tree = self.products / "full" / "tree"
        tree.mkdir()
        (tree / "manifest.json").write_bytes(b"full tree")
        (tree / "SHA256SUMS").write_bytes(b"fixture checksums")

    def produce(self, scope=None):
        scope = scope if scope is not None else self.scope
        for role in workflow.lanes(scope["library"]):
            workflow.collect(scope, role, self.groups[workflow.CHANNEL[role]], self.receipts / role)

    def bridge_fixture(self):
        evidence = self.root / "bridge"
        packages = evidence / "app"
        packages.mkdir(parents=True)
        manifest = packages / c.APP_MANIFEST
        manifest.write_bytes(b"inert test metadata")
        known = {}
        targets = {}
        asset_version = BRIDGE.removeprefix("apps-")
        for platform in workflow.PLATFORMS:
            payload = platform.encode()
            sha = hashlib.sha256(payload).hexdigest()
            asset = app_release.Asset(asset_version, platform, len(payload), sha)
            known[platform] = asset
            (packages / asset.name).write_bytes(payload)
            manual = asset.name
            installer_sha = sha
            if platform == "macOS-arm64":
                manual = asset.name.removesuffix(".zip") + ".dmg"
                data = b"not the signed ZIP"
                (packages / manual).write_bytes(data)
                installer_sha = hashlib.sha256(data).hexdigest()
            targets[platform] = {"from": "2026.12.28.6", "old_selected": BRIDGE,
                                 "manual_url": f"{c.DOWNLOAD}{BRIDGE}/{manual}",
                                 "manual_sha256": installer_sha,
                                 "bridge_sha256": sha, "sees_unified": f"release-{VERSION}"}
        listing = [{"tag_name": BRIDGE, "draft": False, "prerelease": False, "target_commitish": SOURCE,
                    "published_at": "2026-12-30T09:00:00Z",
                    "assets": [{"name": p.name, "size": p.stat().st_size,
                                "browser_download_url": f"{c.DOWNLOAD}{BRIDGE}/{p.name}",
                                "digest": "sha256:" + staging.digest(p)} for p in sorted(packages.iterdir())]}]
        index = evidence / "first-page.json"
        index.write_bytes(workflow.encode(listing))
        proof = {"schema": workflow.BRIDGE_SCHEMA, "tag": BRIDGE, "origin": c.INDEX,
                 "index_sha256": staging.digest(index), "manifest_sha256": staging.digest(manifest),
                 "stable_revision": SOURCE, "targets": targets}
        (evidence / "replay.json").write_bytes(workflow.encode(proof))
        return evidence, known, listing, proof

    def test_archived_packaging_all_seven_lanes_is_never_cutover_and_verifies_exact_sums(self):
        self.produce()
        staged = self.root / "one"
        # Stage/receipt files are real fixture bytes; separate integration
        # rehearsal verifies the real pinned app/firmware/library validators.
        def qualify(app, full, patches, library, version, source):
            self.assertEqual((version, source), (VERSION, SOURCE))
            return {name: staging.assets(name, path, VERSION) for name, path in (
                ("app", app), ("full", full / "assets"), ("patch", patches), ("library", library))}
        with patch.object(staging, "qualify", side_effect=qualify) as check:
            result = workflow.assemble(self.scope, None, None, self.receipts, staged)
            check.assert_called_once()
        self.assertEqual(result["decision"], "blocked-no-verified-bridge")
        self.assertEqual(result["staged_assets"], 19)
        self.assertEqual(result["verified_checksums"], 20)
        self.assertEqual(result["roles"], workflow.lanes(True))
        self.assertFalse(result["published"])
        (staged / "NOTICES.txt").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "Invalid final staged asset"):
            workflow.verify_staged(staged, workflow.candidate_plan(self.scope, None))

    def test_missing_optional_when_declared_and_unexpected_library_both_block(self):
        self.produce()
        shutil.rmtree(self.receipts / "library")
        with self.assertRaisesRegex(ValueError, "Missing or unexpected package roles.*library"):
            workflow.assemble(self.scope, None, None, self.receipts, self.root / "one")
        workflow.collect(self.scope, "library", self.groups["library"], self.receipts / "library")
        with self.assertRaisesRegex(ValueError, "Missing or unexpected package roles.*library"):
            workflow.assemble(dict(self.scope, library=False), None, None, self.receipts, self.root / "one")
        self.assertFalse((self.root / "one").exists())

    def test_mixed_run_unexpected_role_and_modified_assets_fail_before_assembly(self):
        self.produce()
        target = self.receipts / "full" / "receipt.json"
        initial = target.read_bytes()
        target.write_bytes(initial.replace(b"ci-fixture-5-1", b"ci-fixture-6-1"))
        with self.assertRaisesRegex(ValueError, "Unmatched source, version or CI run"):
            workflow.assemble(self.scope, None, None, self.receipts, self.root / "mixed")
        target.write_bytes(initial)
        (self.receipts / "full" / "assets" / "manifest.json").write_bytes(b"new manifest")
        with self.assertRaisesRegex(ValueError, "bytes do not match"):
            workflow.assemble(self.scope, None, None, self.receipts, self.root / "modified")
        other = self.receipts / "full" / "assets" / "notices.txt"
        other.write_bytes(b"duplicate")
        with self.assertRaisesRegex(ValueError, "duplicate package asset"):
            workflow.assemble(self.scope, None, None, self.receipts, self.root / "duplicate")
        for name in ("mixed", "modified", "duplicate"):
            self.assertFalse((self.root / name).exists())

    def test_independent_producer_can_submit_only_its_own_files(self):
        private = self.root / "windows-built"
        private.mkdir()
        name = f"LumaFlash-{VERSION}-Windows-x64.exe"
        (private / name).write_bytes(b"window installer")
        workflow.collect(self.scope, "windows", private, self.receipts / "windows")
        body = workflow.document(self.receipts / "windows" / "receipt.json")
        self.assertEqual(set(body["assets"]), {name})
        with self.assertRaisesRegex(ValueError, "Missing macos producer assets"):
            workflow.collect(self.scope, "macos", private, self.receipts / "macos")

    def test_firmware_private_tree_must_match_receipt_and_never_becomes_public_asset(self):
        self.produce()
        (self.receipts / "full" / "tree" / "manifest.json").write_bytes(b"different input")
        with self.assertRaisesRegex(ValueError, "tree differs from receipt"):
            workflow.assemble(self.scope, None, None, self.receipts, self.root / "output")
        self.assertFalse((self.root / "output").exists())

    def test_new_source_does_not_prepare_old_assembly_and_bare_bridge_does_not_unlock(self):
        changed = dict(self.scope, latest="b" * 40)
        with self.assertRaisesRegex(ValueError, "Main advanced"):
            workflow.assemble(changed, BRIDGE, None, self.receipts, self.root / "stale")
        same_run = dict(self.scope, provenance="same-run")
        with self.assertRaisesRegex(ValueError, "requires an earlier published bridge"):
            workflow.assemble(same_run, None, None, self.receipts, self.root / "none")
        with self.assertRaisesRegex(ValueError, "old-client bridge replay is required"):
            workflow.assemble(same_run, BRIDGE, None, self.receipts, self.root / "none")
        self.assertFalse((self.root / "none").exists())

    def test_visible_signed_bridge_needs_old_automatic_and_manual_replays_everywhere(self):
        evidence, known, listing, proof = self.bridge_fixture()
        plan = workflow.candidate_plan(dict(self.scope, provenance="same-run"), BRIDGE)
        with patch.object(app_release, "verify", return_value=known) as verify:
            self.assertEqual(workflow.bridge_replay(BRIDGE, plan, evidence)["platforms"], sorted(workflow.PLATFORMS))
            verify.assert_called_once_with(b"inert test metadata", "2026.12.30")
            old_android = proof["targets"]["Android"].copy()
            proof["targets"]["Android"]["sees_unified"] = None
            (evidence / "replay.json").write_bytes(workflow.encode(proof))
            with self.assertRaisesRegex(ValueError, "replay is missing for Android"):
                workflow.bridge_replay(BRIDGE, plan, evidence)
            proof["targets"]["Android"] = old_android
            proof["targets"]["Android"]["manual_url"] = "https://example.invalid/bridge.apk"
            (evidence / "replay.json").write_bytes(workflow.encode(proof))
            with self.assertRaisesRegex(ValueError, "Manual installer replay.*Android"):
                workflow.bridge_replay(BRIDGE, plan, evidence)

    def test_manual_mac_dmg_must_be_present_and_independently_match_the_published_attachment(self):
        evidence, known, listing, proof = self.bridge_fixture()
        plan = workflow.candidate_plan(dict(self.scope, provenance="same-run"), BRIDGE)
        name = known["macOS-arm64"].name.removesuffix(".zip") + ".dmg"
        dmg = evidence / "app" / name
        good = dmg.read_bytes()
        with patch.object(app_release, "verify", return_value=known):
            replay = workflow.bridge_replay(BRIDGE, plan, evidence)
            verify = replay["manual_installers_verified"]["macOS-arm64"]
            self.assertEqual(verify["name"], name)
            self.assertEqual(verify["sha256"], staging.digest(dmg))
            dmg.unlink()
            with self.assertRaisesRegex(ValueError, "does not match published asset: .*dmg"):
                workflow.bridge_replay(BRIDGE, plan, evidence)
            dmg.write_bytes(good[:-1] + b"z")
            with self.assertRaisesRegex(ValueError, "does not match published asset: .*dmg"):
                workflow.bridge_replay(BRIDGE, plan, evidence)
            dmg.write_bytes(good)
            mac = proof["targets"]["macOS-arm64"]
            mac["manual_url"] = mac["manual_url"].removesuffix(".dmg") + ".zip"
            mac["manual_sha256"] = mac["bridge_sha256"]
            (evidence / "replay.json").write_bytes(workflow.encode(proof))
            with self.assertRaisesRegex(ValueError, "Manual installer replay.*macOS-arm64"):
                workflow.bridge_replay(BRIDGE, plan, evidence)

    def test_bridge_must_be_on_list_not_draft_and_unique(self):
        evidence, known, listing, proof = self.bridge_fixture()
        plan = workflow.candidate_plan(dict(self.scope, provenance="same-run"), BRIDGE)
        for wrong, error in (([], "not a unique published app"),
                             ([dict(listing[0], draft=True)], "cannot be reached"),
                             (listing * 2, "not a unique published app"),
                             ([{"tag_name": "not-active"}] * 30 + listing, "actual first page")):
            file = evidence / "first-page.json"
            file.write_bytes(workflow.encode(wrong))
            proof["index_sha256"] = staging.digest(file)
            (evidence / "replay.json").write_bytes(workflow.encode(proof))
            with (patch.object(app_release, "verify", return_value=known), self.assertRaisesRegex(ValueError, error)):
                workflow.bridge_replay(BRIDGE, plan, evidence)

    def test_archive_never_claims_bridge_and_same_run_rejects_unverified_tag(self):
        for bad in ("apps-26.12.30", "apps-2026.12.31", "release-2026.12.30", None):
            with self.subTest(bridge=bad), self.assertRaises(ValueError):
                workflow.candidate_plan(dict(self.scope, provenance="same-run"), bad)
        with self.assertRaisesRegex(ValueError, "Historical artifacts cannot prove"):
            workflow.assemble(self.scope, BRIDGE, None, self.receipts, self.root / "archive")
        self.assertFalse((self.root / "archive").exists())

    def test_single_ci_workflow_has_no_release_writes_or_macos_runner(self):
        root = Path(__file__).resolve().parents[1] / ".github/workflows"
        for previous in ("firmware.yml", "app-updates.yml"):
            self.assertFalse((root / previous).exists())
        text = (root / "release.yml").read_text()
        for job in ("packaged", "android", "rebuild"):
            self.assertEqual(text.count("\n  " + job + ":"), 1)
        for forbidden in ("contents: write", "gh release", "--execute", "macos-"):
            self.assertNotIn(forbidden, text.lower())
        self.assertIn("tests/check_unified_release.py", text)
        self.assertEqual(text.count("uses: actions/download-artifact@"), 2)
        self.assertEqual(text.count("python scripts/prepare_release_apps.py --published release-build"), 2)
        self.assertEqual(text.count("python scripts/prepare_release_apps.py \""), 2)
        self.assertIn("--check-apps", text)
        self.assertIn("path: release-build/dist/LumaFlash.exe", text)
        self.assertIn("path: release-build/android_flasher/app/build/outputs/apk/release/", text)

    def test_no_upload_without_actual_bridge_or_same_revision(self):
        with self.assertRaisesRegex(ValueError, "verified bridge"):
            workflow.publish(dict(decision="blocked-no-verified-bridge"), self.root)
