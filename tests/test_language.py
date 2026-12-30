"""Desktop language policy and signed WebUI catalog checks."""
import json
from html.parser import HTMLParser
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from flasher import language
from flasher.app_payload import STATIC_FILES


class LanguageTests(TestCase):
    def test_detection(self):
        for tag in ("zh", "ZH-TW", "zh-Hans", "zh_HK", "", None):
            self.assertEqual(language.resolve(None, tag), "zh")
            self.assertEqual(language.resolve("en", tag), "en")
        for tag in ("en", "en-US", "ko-KR", "fr", "de", "ja-JP", "xx"):
            self.assertEqual(language.resolve(None, tag), "en")
            self.assertEqual(language.resolve("zh", tag), "zh")

    def test_windows_detection_failure(self):
        with mock.patch.object(language.ctypes, "windll", create=True) as win:
            win.kernel32.GetUserDefaultUILanguage.return_value = 0
            self.assertEqual(language.windows_language(), "")
            win.kernel32.GetUserDefaultUILanguage.side_effect = OSError
            self.assertEqual(language.resolve(None, language.windows_language()), "zh")

    def test_preference_and_windows_error(self):
        with TemporaryDirectory() as folder:
            first = language.DesktopLanguage(folder, "en-US")
            self.assertFalse(first.path.exists())
            self.assertEqual(first.current, "en")
            first.save("zh")
            restarted = language.DesktopLanguage(folder, "de")
            self.assertEqual(restarted.current, "zh")
            with mock.patch.object(language, "windows_language", return_value="zh-CN"):
                self.assertEqual(language.startup_error(folder, "test.log")[0], "LumaFlash 错误")
                restarted.save("en")
                title, message = language.startup_error(folder, "test.log")
                self.assertEqual(title, "LumaFlash Error")
                self.assertIn("test.log", message)
            with self.assertRaises(ValueError):
                restarted.save("ja")

    def test_catalog(self):
        def unique(pairs):
            self.assertEqual(len(pairs), len(dict(pairs)))
            return dict(pairs)

        catalog = json.loads(language.catalog_path().read_text(encoding="utf-8"), object_pairs_hook=unique)
        self.assertTrue({"messages.json", "i18n.js"}.issubset(STATIC_FILES))
        for source, translated in catalog.items():
            self.assertTrue(source.strip() and translated.strip())
            self.assertNotRegex(translated, r"[一-龥]")

        import sys
        with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "keypatch"), *sys.path]):
            import devices
            import feature_catalog
            for name in devices.DEVICE_IDS:
                if help_text := feature_catalog.standard_help(name):
                    self.assertIn(help_text, catalog, name)
        check = self.assertIn

        class Markup(HTMLParser):
            def handle_data(self, data):
                if re.search(r"[一-龥]", data):
                    check(data.strip(), catalog)

            def handle_starttag(self, tag, attrs):
                for attr, value in attrs:
                    if attr in ("aria-label", "title", "alt", "placeholder") and value:
                        self.handle_data(value)

        for page in ("home.html", "index.html"):
            parser = Markup()
            parser.feed(language.catalog_path().with_name(page).read_text(encoding="utf-8"))
            parser.close()
        menu = Path(language.__file__).with_name("mac_window.m").read_text(encoding="utf-8")
        for item in re.findall(r'T\(@"([^"]+)"\)', menu):
            self.assertIn(item, catalog)
