"""Offline policy tests, including exact replay of the download-only PR's path set."""

from contextlib import chdir
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import check_downloads as downloads, ci_scope as scope


class ScopeTests(unittest.TestCase):
    def test_download_only(self):
        for path in (
            "README.md", "android_flasher/README.md", "flasher/ONLINE.md",
            "docs/USAGE.zh-CN.md", "docs/PUBLIC_RELEASE.md",
            *(f"docs/readme/README.{lang}.md" for lang in
              ("de", "en", "es", "fr", "ja", "ko", "pt-BR", "ru", "zh-TW")),
            "devices/ad100/docs/说明.md", "keypatch/README.md", "studio/API.md",
        ):
            with self.subTest(path=path):
                self.assertEqual(scope.classify(path), {"docs"})

    def test_shared_and_release_inputs(self):
        for path in ("keypatch/devices/ad100.py", "devices/ad100/controls/rebuild.py",
                     "studio/guide.py", "studio/static/home.js", "flasher/pairing.py",
                     "requirements.txt", "scripts/firmware/release.json", ".github/workflows/release.yml",
                     "scripts/unified_release_workflow.py", "scripts/prepare_release_apps.py",
                     "tests/check_unified_release.py"):
            with self.subTest(path=path):
                self.assertEqual(scope.classify(path), {"code", "apps", "firmware"})
        for path in ("scripts/firmware/build.py", "devices/ad100/controls/menu.c",
                     "scripts/full_release.py", "scripts/publish_firmware.py",
                     "scripts/check_compliance.py", "scripts/firmware_cache.py"):
            with self.subTest(path=path):
                self.assertEqual(scope.classify(path), {"code", "firmware"})
        for path in ("android_flasher/app/build.gradle.kts", "scripts/build_flasher_exe.py",
                     "tests/check_android_updates.py", "studio/static/app_updates.js",
                     "studio/static/file.md", "ble_bridge/protocols/file.md",
                     "android_flasher/app/src/main/assets/file.md"):
            with self.subTest(path=path):
                self.assertEqual(scope.classify(path), {"code", "apps"})
        self.assertEqual(scope.classify("docs/MODEL-WORKFLOWS.md"), {"code", "docs"})
        self.assertEqual(scope.classify("docs/ttl-groups.csv"), {"code"})
        self.assertEqual(scope.classify("scripts/ci_scope.py"), scope.FULL)

    def test_dispatch_and_missing_range(self):
        self.assertEqual(scope.plan("workflow_dispatch", "a" * 40), scope.FULL)
        self.assertEqual(scope.plan("push", "0" * 40), scope.FULL)
        self.assertEqual(scope.plan("pull_request", ""), scope.FULL)

    def test_offline_library_inputs(self):
        self.assertEqual(scope.classify("docs/OFFLINE_LIBRARY.md"), {"docs"})
        for path in (
            "flasher/firmware_library.py", "flasher/library_updates.py", "flasher/file_lock.py",
            "flasher/engine.py", "flasher/local_patch.py", "studio/fw_official_feed.py",
            "studio/firmware_library.json", "studio/static/library_updates.js",
            "scripts/package_firmware_library.py", "tests/check_firmware_library.py",
            "tests/test_library_updates.py",
        ):
            with self.subTest(path=path):
                self.assertIn("apps", scope.classify(path))

    def test_git_range(self):
        def git(*args):
            return subprocess.check_output(["git", *args], text=True).strip()

        def commit():
            git("add", "-A")
            git("-c", "user.name=CI", "-c", "user.email=ci@example.org",
                "commit", "--no-gpg-sign", "-qm", "fixture")
            return git("rev-parse", "HEAD")

        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            git("init", "-q")
            Path("flasher").mkdir()
            source = Path("flasher/engine.py")
            source.write_text("source")
            base = commit()
            self.assertEqual(scope.plan("push", base), scope.FULL)
            source.rename("zzz.md")
            for i in range(305):
                Path(f"aaa-{i}.md").touch()
            middle = commit()
            self.assertEqual(scope.plan("pull_request", base), scope.FULL)
            Path("说明.md").touch()
            commit()
            self.assertEqual(scope.plan("pull_request", middle), {"docs"})
            self.assertEqual(scope.plan("pull_request", base), scope.FULL)
            self.assertEqual(scope.plan("push", base), scope.FULL)


class DownloadTests(unittest.TestCase):
    def test_library_release_and_manifest(self):
        tag = "library-26.12.28.1"
        manifest = "LumaFlash-library.json"
        page = downloads.PREFIX + f"tag/{tag}"
        asset = downloads.PREFIX + f"download/{tag}/{manifest}"
        self.assertEqual(downloads.links(f"[Library]({page})"), {tag: set()})
        self.assertEqual(downloads.links(f"{page} {asset}"), {tag: {manifest}})
        for invalid in ("library-26.12", "library-26.12.28.1-beta", "libraries-26.12.28.1"):
            with self.subTest(tag=invalid), self.assertRaises(ValueError):
                downloads.links(downloads.PREFIX + "tag/" + invalid)

    def test_release_metadata(self):
        tag = "apps-2026.12.28.4"
        url = downloads.PREFIX + f"download/{tag}/app.apk"
        text = f'[download]({url}) <a href="{url}">APK</a> {downloads.PREFIX}tag/{tag}'
        self.assertEqual(downloads.links(text + " " + downloads.PREFIX + "latest"), {tag: {"app.apk"}})
        with self.assertRaises(ValueError):
            downloads.links(text.replace("/download/", "/downlod/", 1))
        release = dict(tag_name=tag, draft=False, prerelease=False,
                       assets=[dict(name="app.apk", size=100, state="uploaded")])
        downloads.verify(tag, {"app.apk"}, release)
        for change in (dict(tag_name="other"), dict(draft=True), dict(prerelease=True),
                       dict(assets=[]), dict(assets=[dict(name="app.apk", size=0, state="uploaded")])):
            with self.assertRaises(ValueError):
                downloads.verify(tag, {"app.apk"}, release | change)

    def test_reject_invalid_release_paths(self):
        for path in ("download/apps-2026.12.28", "tag/../other", "download/fw-26.12.28/a/b"):
            with self.assertRaises(ValueError):
                downloads.links(downloads.PREFIX + path)
