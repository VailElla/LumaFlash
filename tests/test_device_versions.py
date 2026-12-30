"""Offline release text, storage boundaries and the per-model screen inventory."""
from datetime import date
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT / "scripts")]
import devices
import display_version as dv
from firmware import archive, versions
import firmware_ci as ci


class DisplayVersions(unittest.TestCase):
    def test_calendar(self):
        for release, expected in (("2027.1.1", "27.1.1"), ("2028.2.29.1", "28.2.29.1"),
                                  ("2026.12.31.999", "26.12.31.999")):
            self.assertEqual(dv.parse(release)[0], expected)
        for invalid in ("026.12.31", "2026.2.29", "2026.1.01", "2026.12.31.0",
                        "2026.12.31.01", "2026.12.31.1000", "2026.12.31\0", None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                dv.parse(invalid)
        with self.assertRaises(ValueError):
            versions.bump("2026.12.31.999")
        self.assertEqual(versions.bump("2026.12.31.999", date(2027, 1, 1)), "27.1.1")

    def test_release_document_in_source_and_bundles(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            module = root / "keypatch/display_version.py"
            with patch.object(dv, "__file__", str(module)):
                with self.assertRaises(FileNotFoundError):
                    dv.release()
                for path, version in (("keypatch/firmware_release.json", "2026.12.31"),
                                      ("studio/firmware_release.json", "27.1.1"),
                                      ("scripts/firmware/release.json", "2027.1.2")):
                    record = root / path
                    record.parent.mkdir(parents=True, exist_ok=True)
                    record.write_text(json.dumps(dict(version=version, segment_offset=-1)))
                    self.assertEqual(dv.release(), (version, -1))

    def test_c_strings_and_glyph_tables(self):
        for month, day in ((1, 1), (1, 31), (12, 1), (12, 31)):
            for suffix in ("", ".1", ".10", ".100", ".999"):
                text = f"26.{month}.{day}{suffix}"
                with self.subTest(text=text), patch.object(dv, "TEXT", text):
                    fmt, arg = dv.menu_format()
                    self.assertEqual(len(fmt), 12)
                    self.assertEqual(fmt[-1], 0)
                    fmt = fmt.split(b"\0")[0]
                    self.assertEqual((fmt % arg if arg else fmt).decode(), text)
                    for _, old, new, _ in dv.info_labels(0, 1):
                        self.assertEqual(len(new), len(old))
                        self.assertEqual(new[-1], 0)
                        self.assertTrue(new.rstrip(b"\0").decode().endswith(text))
                    with self.assertRaises(ValueError):
                        dv.cstring(len(text))
                    self.assertEqual(dv.cstring(20, "版本:").rstrip(b"\0").decode(), "版本:" + text)
                    for end, digit, point, reverse in ((127, 5, 5, False), (168, 7, 3, False),
                                                       (222, 8, 4, False), (1, 6, 3, True)):
                        table = dv.table(end, digit, point, reverse=reverse)
                        self.assertLessEqual(len(table), 24)
                        self.assertEqual(bytes(table[1::2]), dv.glyphs())
                        x = end
                        for origin, char in reversed(list(zip(table[::2], text, strict=True))):
                            x += (point if char == "." else digit) * (1 if reverse else -1)
                            self.assertEqual(origin, x)

    def test_two_digit_codes_and_collisions(self):
        self.assertEqual(dv.parse("2026.12.31")[1], (5, 7))
        self.assertEqual(dv.parse("2026.12.31.1")[1], (5, 8))
        self.assertEqual(dv.parse("2026.12.31.43")[1], (0, 0))
        previous = dict(version="2026.12.30.37", pairing="D789", targets={"ad200": {"sha256": "a"}})
        candidate = dict(previous, version="26.12.31", targets={"ad200": {"sha256": "b"}})
        self.assertEqual(dv.next_offset(previous, candidate["version"]), -1)
        with self.assertRaisesRegex(ValueError, "segment"):
            ci.check_record(previous, candidate, archive.json_bytes(candidate))
        candidate["segment_offset"] = -1
        self.assertEqual(ci.check_record(previous, candidate, archive.json_bytes(candidate)), "publish")
        self.assertEqual(dv.next_offset(candidate, "2026.12.31.1"), 0)
        for offset in (True, 1, -2):
            with self.assertRaises(ValueError):
                dv.parse("2026.12.31", offset)

    def test_inventory_matches_registry(self):
        record = json.loads((ROOT / "scripts/firmware/release.json").read_bytes())
        self.assertEqual(dv.RELEASE, record["version"])
        self.assertEqual(set(record["targets"]), set(devices.DEVICE_IDS))
        docs = (ROOT / "docs/DEVICE_VERSIONS.zh-CN.md").read_text()
        rows = re.findall(r"^\| `([a-z0-9_]+)` \| [^|]+ \| ([^ ]+) \| .*", docs, re.MULTILINE)
        self.assertCountEqual([k for k, _ in rows], devices.DEVICE_IDS)
        self.assertEqual({k for k, screen in rows if screen == "断码"}, dv.SEGMENT_IDS)
        for name in devices.DEVICE_IDS:
            with self.subTest(model=name):
                info = devices.load(name).DEVICE
                self.assertEqual(info["firmware_version"], dv.for_device(name))
                self.assertEqual(info["sha256"], record["targets"][name]["input_sha256"])
                self.assertNotIn("20" + dv.TEXT, info["firmware_version"])
