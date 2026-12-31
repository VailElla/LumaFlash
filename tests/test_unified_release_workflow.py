"""Fail-closed offline release orchestration tests; never perform publication."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from flasher import app_release, release_contract as c
from scripts import stage_unified_release as staging, unified_release_workflow as workflow
from scripts import prepare_release_apps as apps, release_handoff as handoff

VERSION = "26.12.31"
SOURCE = "a" * 40
BRIDGE = "apps-2026.12.30"


class ReleaseWorkflow(unittest.TestCase):
    def test_build_copy_pins_both_clients_without_changing_the_source_archive(self):
        tree = self.root / "copy"
        android = "android_flasher/app/"
        activity = android + "src/main/java/io/github/vailella/lumaflash/flasher/MainActivity.kt"
        gradle = android + "build.gradle.kts"
        for name in ("studio/firmware_library.json", "studio/guide.py", "studio/static/home.html",
                     "studio/static/messages.json", activity, gradle):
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
        catalog = json.loads((tree / "studio/static/messages.json").read_bytes())
        self.assertEqual(catalog[f"用随附更新包制作 · {version}"], f"Build from bundled update · {version}")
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
        for section, names in c.producer_files(VERSION).items():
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
        self.assertEqual(result["decision"], "archive-only")
        self.assertEqual(result["staged_assets"], 15)
        self.assertEqual(result["verified_checksums"], 16)
        self.assertEqual(result["roles"], workflow.lanes(True))
        self.assertFalse(result["published"])
        (staged / "NOTICES.txt").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "Invalid final staged asset"):
            workflow.verify_staged(staged, workflow.candidate_plan(self.scope, None))

    def test_second_regular_release_has_one_year_and_one_inventory_without_bridge(self):
        scope = dict(self.scope, provenance="same-run")
        self.produce(scope)
        staged = self.root / "second"
        def qualify(app, full, patches, library, version, source):
            return {name: staging.assets(name, path, version) for name, path in (
                ("app", app), ("full", full / "assets"), ("patch", patches), ("library", library))}
        with patch.object(workflow, "bridge_replay", side_effect=AssertionError("legacy listing")), \
                patch.object(staging, "qualify", side_effect=qualify):
            result = workflow.assemble(scope, None, None, self.receipts, staged)
        self.assertEqual(result["decision"], "assembly-verified")
        self.assertIsNone(result["bridge"])
        self.assertFalse(result["published"])
        names = {p.name for p in staged.iterdir()}
        self.assertEqual({n for n in names if "SHA256" in n or n.endswith(".sha256")}, {"SHA256SUMS"})
        self.assertFalse(any("-2026." in n or "apps-" in n for n in names))
        self.assertTrue(set.union(*c.required(VERSION).values()) <= names)
        self.assertEqual(workflow.verify_staged(staged, result), len(names) - 1)

    def test_published_replay_pins_tag_commit_not_later_documentation_head(self):
        tag = "release-" + VERSION
        later = "b" * 40
        def git(*args):
            if args == ("rev-parse", "--verify", "refs/tags/" + tag + "^{commit}"):
                return SOURCE.encode()
            if args == ("show", SOURCE + ":scripts/firmware/release.json"):
                return workflow.encode(dict(version=VERSION))
            self.fail(f"Replay must not inspect the later HEAD: {args}")
        descriptor = dict(schema=c.SCHEMA, version=VERSION, tag=tag, source=SOURCE, assets={})
        with patch.object(apps.package, "git", side_effect=git), patch.object(apps.app_release, "get") as get:
            with self.assertRaisesRegex(ValueError, "does not resolve"):
                apps.published(self.root / "after", tag, later)
            get.assert_not_called()
            get.return_value = workflow.encode(dict(descriptor, source=later))
            with self.assertRaisesRegex(ValueError, "descriptor"):
                apps.published(self.root / "after", tag, SOURCE)
            get.side_effect = [workflow.encode(descriptor), OSError("reached tagged ZIP")]
            with self.assertRaisesRegex(OSError, "reached tagged ZIP"):
                apps.published(self.root / "after", tag, SOURCE)
            self.assertEqual(get.call_args.args[0], c.DOWNLOAD + tag + "/LumaFlash-Firmware-" + VERSION + ".zip")

    def test_handoff_binds_all_artifacts_and_run_before_local_signing(self):
        root = self.root / "ci"
        fw = root / ("LumaFlash-Firmware-" + SOURCE)
        for folder in (fw / "full/assets", fw / "legacy" / VERSION):
            folder.mkdir(parents=True)
            (folder / "manifest.json").write_bytes(workflow.encode(dict(commit=SOURCE, version=VERSION)))
        for role, name in (("Windows", "LumaFlash.exe"), ("Android", "app-release-unsigned.apk")):
            folder = root / f"LumaFlash-{role}-{SOURCE}"
            folder.mkdir()
            (folder / name).write_bytes(b"fixture")
        with zipfile.ZipFile(folder / name, "w") as unsigned:
            unsigned.writestr("classes.dex", b"program")
        receipt = handoff.inputs(root, "42", SOURCE)
        (root / "handoff.json").write_bytes(workflow.encode(receipt))
        self.assertEqual(handoff.checked(root, "42", SOURCE), receipt)
        with self.assertRaisesRegex(ValueError, "changed"):
            handoff.checked(root, "43", SOURCE)
        output = self.root / "staged"
        output.mkdir()
        app = "LumaFlash-" + VERSION + "-"
        (output / (app + "Windows-x64.exe")).write_bytes(b"fixture")
        apk = output / (app + "Android.apk")
        with zipfile.ZipFile(apk, "w") as signed:
            signed.writestr("classes.dex", b"program")
            signed.writestr("META-INF/SIGNER.RSA", b"signature")
        for label in (c.FULL_MANIFEST, c.PATCH_MANIFEST):
            shutil.copyfile(fw / "full/assets/manifest.json", output / label)
        mac = {}
        for ext in ("zip", "dmg"):
            path = output / (app + "macOS-arm64." + ext)
            path.write_bytes(ext.encode())
            mac[ext] = handoff.digest(path)
        (self.root / "mac-verification.json").write_bytes(workflow.encode(dict(run="42", source=SOURCE, files=mac)))
        with patch.object(handoff, "fetch", return_value=receipt), patch.object(
                handoff.subprocess, "check_output", return_value="Signer #1 public key SHA-256 digest: " + app_release.SIGNER
        ) as signing:
            handoff.verify(root, receipt, output, remote=True)
            signing.assert_called_once_with(["apksigner", "verify", "--verbose", "--print-certs", apk], text=True)
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "macOS"):
            handoff.verify(root, receipt, output)
        with zipfile.ZipFile(apk, "a") as signed:
            signed.writestr("extra.dex", b"unreviewed")
        with self.assertRaisesRegex(ValueError, "Android"):
            handoff.verify(root, receipt, output)
        (folder / name).write_bytes(b"substituted")
        with self.assertRaisesRegex(ValueError, "changed"):
            handoff.checked(root, "42", SOURCE)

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
        self.assertEqual(workflow.candidate_plan(same_run)["tag"], "release-" + VERSION)
        with self.assertRaisesRegex(ValueError, "both historical migration inputs"):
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
        for bad in ("apps-26.12.30", "apps-2026.12.31", "release-2026.12.30"):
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
        for diagnostic in ("tail -40", "logcat -d", "dumpsys activity"):
            self.assertNotIn(diagnostic, text)
        for phase in ("prepare", "install"):
            self.assertIn(f'> "$RUNNER_TEMP/update-{phase}.log" 2>&1; then', text)
        self.assertIn("default: false", text.split("local_android_replay:", 1)[1].split("published_from:", 1)[0])
        self.assertEqual(text.count("inputs.local_android_replay"), 1)
        emulator = text.split("Confirm the actual system update", 1)[1].split("working-directory:", 1)[0]
        for condition in ("!(github.event_name == 'workflow_dispatch' && inputs.local_android_replay",
                          "inputs.windows_asset && inputs.published_from == ''", "github.ref == 'refs/heads/main'",
                          "github.repository == 'VailElla/LumaFlash'", "github.actor == github.repository_owner"):
            self.assertIn(condition, emulator)
        self.assertIn("tests/check_unified_release.py", text)
        self.assertIn('git worktree add --detach "$RUNNER_TEMP/proposed-source"', text)
        self.assertIn('snapshot="$RUNNER_TEMP/proposed-snapshot"', text)
        self.assertLess(text.index("--version-pr"), text.index("tests/check_unified_release.py"))
        self.assertEqual(text.count("uses: actions/download-artifact@"), 3)
        rebuild, handoff = text.split("\n  rebuild:\n", 1)[1].split("\n  handoff:\n", 1)
        gate, upload = rebuild.split("id: distributions", 1)
        pr_apps = "github.event_name == 'pull_request' && needs.scope.outputs.apps == 'true'"
        self.assertIn(pr_apps, gate)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", gate)
        self.assertIn(pr_apps, upload)
        self.assertIn("retention-days: ${{ inputs.windows_asset && 7 || 1 }}", upload)
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.windows_asset", handoff)
        self.assertIn("github.ref == 'refs/heads/main'", handoff)
        self.assertEqual(text.count('python scripts/prepare_release_apps.py --published --tag "$TAG" --commit "$COMMIT" release-build'), 2)
        self.assertEqual(text.count("python scripts/prepare_release_apps.py \""), 2)
        for job in ("packaged", "android"):
            body = text.split("\n  " + job + ":\n", 1)[1].split("\n\n  ", 1)[0]
            self.assertIn("if: env.APP_TREE == '.'\n        run: python scripts/package_firmware_library.py prepare --download", body)
            replay = body.index("python tests/check_firmware_library.py --download-history")
            self.assertLess(body.index("python scripts/prepare_release_apps.py --published"), replay)
            self.assertEqual(body[replay:].splitlines()[1], "        working-directory: ${{ env.APP_TREE }}")
        self.assertIn("--check-apps", text)
        self.assertIn("path: release-build/dist/LumaFlash.exe", text)
        self.assertIn("path: release-build/android_flasher/app/build/outputs/apk/release/", text)

    def test_no_upload_without_same_run_or_same_revision(self):
        with self.assertRaisesRegex(ValueError, "reviewed same-run"):
            workflow.publish(dict(decision="archive-only"), self.root)
