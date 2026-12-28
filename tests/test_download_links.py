"""Keep first-install links on one published app version, independent of build versions."""
from pathlib import Path
import re
import unittest

from flasher.app_release import version_key

ROOT = Path(__file__).resolve().parents[1]
RELEASES = "https://github.com/VailElla/LumaFlash/releases"


class DownloadLinks(unittest.TestCase):
    def test_installers_match_the_release_link_on_the_homepage(self):
        home = (ROOT / "README.md").read_text(encoding="utf-8")
        versions = re.findall(r"\]\(" + re.escape(RELEASES) + r"/tag/apps-([0-9.]+)\)", home)
        self.assertEqual(len(set(versions)), 1, "Link to one app release on the homepage")
        version = versions[0]
        version_key(version)
        tag = f"{RELEASES}/tag/apps-{version}"
        stem = f"{RELEASES}/download/apps-{version}/LumaFlash-{version}-"
        apk = stem + "Android.apk"
        installers = {tag, apk, stem + "Windows-x64.exe", stem + "macOS-arm64.dmg"}
        readmes = [ROOT / "README.md", *(ROOT / "docs/readme").glob("README.*.md")]
        checksums = f"{RELEASES}/download/apps-{version}/SHA256SUMS"
        expected = {page: installers | {checksums} for page in readmes}
        expected[ROOT / "docs/USAGE.zh-CN.md"] = installers
        expected[ROOT / "android_flasher/README.md"] = {tag, apk}
        expected[ROOT / "flasher/ONLINE.md"] = {tag}
        expected[ROOT / "docs/PUBLIC_RELEASE.md"] = installers
        for page, links in expected.items():
            with self.subTest(page=page.relative_to(ROOT)):
                urls = re.findall(r"\]\(([^)]+)\)", page.read_text(encoding="utf-8"))
                actual = {url for url in urls if "/releases/tag/apps-" in url
                          or "/releases/download/apps-" in url}
                self.assertEqual(actual, links)
