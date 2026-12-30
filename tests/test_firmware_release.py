"""No device inputs needed. Test the archive transaction with synthetic byte strings."""

from __future__ import annotations

import copy
import io
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_compliance as audit
import firmware_release as cli
from firmware import archive, build, call_sites, rebuild, regression
from firmware.catalog import render_catalog


def record(name="sample", data=b"example"):
    return {
        "id": name,
        "model": "Example",
        "filename": name + ".bin",
        "size": len(data),
        "sha256": rebuild.sha(data),
        "checks": 1,
        "options": {"dial": True},
        "input_sha256": rebuild.sha(b"test input"),
    }


def manifest(version, *rows):
    return {
        "schema": archive.SCHEMA,
        "version": version,
        "commit": "0" * 40,
        "source_date": 1,
        "matched_reference": False,
        "targets": list(rows),
        "count": len(rows),
    }


class CallSites(unittest.TestCase):
    def test_moved_call_returns(self):
        for avr, original, broken, fixed in (
            (False, "004600f000f87047", "00f000f800f87047", "00f000f800bf7047"),
            (True, "00000e9401000895", "000000d001000895", "000000d000000895"),
        ):
            with self.subTest(avr=avr):
                data = bytes.fromhex(original)
                with self.assertRaisesRegex(ValueError, "offset 0x4"):
                    call_sites.check(data, bytes.fromhex(broken), avr=avr)
                call_sites.check(data, bytes.fromhex(fixed), avr=avr)
                call_sites.check(data, data, avr=avr)


class TestArchive(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "r1"
        self.rows = manifest("r1", record())

    def create(self, folder=None):
        folder = folder or self.folder
        (folder / "firmware").mkdir(parents=True)
        (folder / "firmware/sample.bin").write_bytes(b"example")
        archive.package(folder, self.rows)
        archive.verify(folder, "r1", ["sample"])
        return folder / archive.bundle_name("r1")

    def test_reproducible_zip(self):
        first, other = self.create(), self.create(self.root / "other")
        self.assertEqual(first.read_bytes(), other.read_bytes())
        with zipfile.ZipFile(first) as z:
            self.assertEqual(
                sorted(z.namelist()), ["SHA256SUMS", "firmware/sample.bin", "manifest.json"]
            )

    def test_parts_are_scoped_by_host_and_slot_not_just_mount(self):
        a = {"id": "X5-3", "host": "sample", "mount": "C", "sha256": rebuild.sha(b"first")}
        b = dict(a, id="X5-6", sha256=rebuild.sha(b"second"))
        target = dict(record(), mount="C/N", components=[a, b])
        self.assertEqual(archive.table(manifest("r2", target))["sample"]["components"], [a, b])
        self.assertIn("components", archive.compare(self.rows, manifest("r2", target))["details"]["sample"])
        for parts in (None, [], [a, a], [a, dict(b, host="other")], [dict(a, mount="L")],
                      [dict(a, sha256="bad")], [a, dict(b, sha256=a["sha256"])]):
            with self.assertRaisesRegex(ValueError, "component"):
                archive.table(manifest("r2", dict(target, components=parts)))

    def test_mutated_extract(self):
        self.create()
        (self.folder / "firmware/sample.bin").write_bytes(b"mutated")
        with self.assertRaisesRegex(ValueError, "Content mismatch"):
            archive.verify(self.folder, "r1")

    def test_tampered_archive(self):
        bundle = self.create()
        bundle.write_bytes(bundle.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "Archive SHA"):
            archive.verify(self.folder, "r1")

    def test_same_length_edit_to_manifest_rejected(self):
        self.create()
        path = self.folder / "manifest.json"
        path.write_bytes(path.read_bytes().replace(b"Example", b"Altered"))
        with self.assertRaisesRegex(ValueError, "checksum list"):
            archive.verify(self.folder, "r1")

    def test_release_audit_checks_firmware_and_metadata(self):
        self.create()
        with redirect_stdout(io.StringIO()):
            cli.audit_release(self.folder, self.rows, ("not-in-release",))
        for term in ("example", "Example", "sample.bin", "LumaFlash-r1"):
            with self.subTest(term=term), self.assertRaises(ValueError):
                cli.audit_release(self.folder, self.rows, (term,))

    def test_unexpected_link_rejected(self):
        self.create()
        original = self.folder / "firmware/sample.bin"
        copy_path = self.root / "copy"
        original.rename(copy_path)
        original.symlink_to(copy_path)
        with self.assertRaisesRegex(ValueError, "size or type"):
            archive.verify(self.folder, "r1")

    def test_unexpected_zip_entry_with_recomputed_outer_digest(self):
        bundle = self.create()
        with zipfile.ZipFile(bundle, "a") as z:
            z.writestr("../extra", b"test")
        bundle.with_suffix(".zip.sha256").write_bytes(
            archive.checksums({bundle.name: archive.file_sha(bundle)})
        )
        with self.assertRaisesRegex(ValueError, "unexpected entries"):
            archive.verify(self.folder, "r1")

    def test_unexpected_files_and_incomplete_registry(self):
        self.create()
        with self.assertRaisesRegex(ValueError, "Registry"):
            archive.verify(self.folder, "r1", ["sample", "missing"])
        (self.folder / "firmware/extra.bin").write_bytes(b"data")
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            archive.verify(self.folder, "r1")

    def test_invalid_names_and_duplicates(self):
        for v in ("../latest", "", ".", "..", "a/b", "a\\b", "r1.", ".stage-", "bad\n", "v" * 65):
            with self.subTest(value=v), self.assertRaises(ValueError):
                archive.valid_version(v)
        for field, value in [
            ("filename", "../extra.bin"),
            ("filename", "hidden.dll"),
            ("checks", 0),
            ("id", ""),
            ("sha256", "invalid"),
        ]:
            row = record()
            row[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                archive.table(manifest("r1", row))
        with self.assertRaises(ValueError):
            archive.table(manifest("r1", record(), record()))
        other = record("other")
        other["filename"] = "SAMPLE.bin"
        with self.assertRaises(ValueError):
            archive.table(manifest("r1", record(), other))

    def test_comparison_separates_inputs_settings_and_bytes(self):
        old = manifest("old", record("one"), record("two"), record("gone"))
        option_only = record("one")
        option_only["options"] = {"dial": False}
        changed = record("two", b"new bytes")
        changed["input_sha256"] = rebuild.sha(b"another input")
        new = manifest("new", option_only, changed, record("added"))
        diff = archive.compare(old, new)
        self.assertEqual(diff["unchanged"], 1)
        self.assertEqual(diff["added"], ["added"])
        self.assertEqual(diff["removed"], ["gone"])
        self.assertEqual(diff["changed"], ["two"])
        self.assertEqual(set(diff["details"]["one"]), {"options"})
        self.assertEqual(set(diff["details"]["two"]), {"size", "input_sha256", "sha256"})

    def test_auxiliary_input_comparison(self):
        old, new = manifest("old", record()), manifest("new", record())
        old["inputs"] = {"fonts/face.ttf": "old", "base": "same"}
        new["inputs"] = {"fonts/face.ttf": "new", "base": "same"}
        self.assertEqual(archive.compare(old, new)["inputs"], {"fonts/face.ttf": ["old", "new"]})

    def test_invalid_manifest(self):
        for value in (None, {}, [], {"targets": "list"}, manifest("r1", {}), manifest("r1", None)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                archive.table(value)

    def test_unpublished_staging_hidden_and_details_escaped(self):
        self.create()
        (self.root / ".stage-partial").mkdir()
        versions = archive.history(self.root)
        self.assertEqual(versions, [self.rows])
        dangerous = copy.deepcopy(self.rows)
        dangerous["targets"][0]["model"] = "</script><img>"
        page = render_catalog([dangerous], self.root)
        self.assertNotIn("</script><img>", page)
        self.assertNotIn("__RELEASES__", page)

    def test_release_cannot_overwrite_history(self):
        self.create()
        args = type("Args", (), {"version": "r1", "output": self.root})
        with self.assertRaises(FileExistsError):
            cli.release(args)
        self.assertEqual(archive.verify(self.folder, "r1"), self.rows)

    def test_failed_index_replace_rolls_back_published_directory(self):
        stage = self.root / ".stage-test/r1"
        self.create(stage)
        index = self.root / "index.html"
        index.write_text("old")
        with (
            patch.object(Path, "replace", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            cli.update_page(self.root, "new", stage=stage)
        self.assertFalse(self.folder.exists())
        self.assertEqual(index.read_text(), "old")
        self.assertEqual(archive.verify(stage, "r1"), self.rows)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), [".stage-test", "index.html"])

    def test_lock_contention_preserves_other_writer(self):
        with cli.catalog_lock(self.root):
            with self.assertRaises(FileExistsError), cli.catalog_lock(self.root):
                self.fail("lock must not be acquired twice")
            self.assertTrue((self.root / ".catalog-lock").is_dir())
        self.assertFalse((self.root / ".catalog-lock").exists())

    def test_page_order_independent_of_import_order(self):
        import json

        self.create()
        stage = self.root / ".stage-old/r0"
        self.rows.update(version="r0", source_date=0)
        (stage / "firmware").mkdir(parents=True)
        (stage / "firmware/sample.bin").write_bytes(b"example")
        archive.package(stage, self.rows)
        page = render_catalog([self.rows, *archive.history(self.root)], self.root, staged=stage)
        data = json.loads(page.split('id="data" type="application/json">')[1].split("</script>")[0])
        self.assertEqual([r["name"] for r in data], ["r1", "r0"])

    def test_failed_transaction_does_not_replace_catalog(self):
        index = self.root / "index.html"
        index.write_text("previous")
        args = type(
            "Args",
            (),
            {"version": "r1", "output": self.root, "compare": None, "inputs": self.root, "jobs": 1},
        )
        from contextlib import nullcontext

        with (
            patch.object(cli, "snapshot", return_value=nullcontext((self.root, "0" * 40, 1))),
            patch.object(cli, "prepare", side_effect=ValueError("bad inputs")),
            self.assertRaisesRegex(ValueError, "bad inputs"),
        ):
            cli.release(args)
        self.assertEqual([index], list(self.root.iterdir()))
        self.assertEqual(index.read_text(), "previous")

    def test_missing_and_mismatched_input(self):
        (self.root / "input").write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "2 input errors") as failure:
            build.check_inputs(self.root, {"absent": "0" * 64, "input": rebuild.sha(b"ok")})
        self.assertNotIn("absent", str(failure.exception))
        self.assertIn("missing input #1", str(failure.exception))
        self.assertIn("wrong SHA-256 for input #2", str(failure.exception))
        with self.assertRaisesRegex(ValueError, "wrong SHA"):
            build.check_inputs(self.root, {"input": rebuild.sha(b"ok")})

    def test_skip_or_zero_is_not_a_pass(self):
        for log in ("Ran 0 tests in 0s\nOK", "Ran 2 tests in 1s\nOK (skipped=1)", "OK"):
            with self.assertRaises(RuntimeError):
                regression.counts(log, "suite")
        self.assertEqual(regression.counts("Ran 1 test in 1s\n\nOK\n", "suite"), 1)

    def test_client_defaults_must_match_each_release_image(self):
        report = {"counts": {"new": 1}, "defaults": {"one": "a"}}
        self.assertEqual(regression.check_clients(report, {"one": "a"}), report["counts"])
        for expected in ({"one": "b"}, {"two": "a"}, {}, {"one": "a", "two": "b"}):
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                regression.check_clients(report, expected)

    def test_all_generated_controls_have_a_recipe(self):
        recipes = rebuild.inventory(ROOT)
        self.assertEqual(set(recipes), {f"{d}/rebuild.py" for d in rebuild.MODULES} | rebuild.FONTS.keys())
        for header, consumers in rebuild.SHARED_HEADERS.items():
            self.assertTrue((ROOT / "devices" / header).is_file())
            for name in consumers:
                self.assertIn((ROOT / "devices" / header).resolve(), rebuild.includes(ROOT / "devices" / name))

    def test_include_paths_are_relative_to_the_source(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "module"
            folder.mkdir()
            header = Path(root) / "shared" / "entry.h"
            (folder / "meter.c").write_text('#include "../shared/entry.h"\n')
            (folder / "control.h").write_text('// #include "entry.h"\n')
            self.assertEqual(rebuild.includes(folder), {header.resolve()})
            header.parent.mkdir()
            header.write_text('#include "steps.h"\n')
            nested = header.with_name("steps.h")
            nested.write_text('#include "entry.h"\n')
            self.assertEqual(rebuild.includes(folder), {header.resolve(), nested.resolve()})
            (folder / "meter.c").write_text('#include "elsewhere/entry.h"\n')
            self.assertNotIn(header.resolve(), rebuild.includes(folder))


class TestSourceGate(unittest.TestCase):
    def test_only_root_agent_guide_is_public(self):
        audit.safe_path("AGENTS.md")
        for name in ("agents.md", "studio/AGENTS.md", "docs/Agents.md"):
            with self.subTest(path=name), self.assertRaises(ValueError):
                audit.safe_path(name)
        with self.assertRaises(ValueError):
            audit.check_blob("AGENTS.md", b"private-note", ("private-note",))

    def test_local_paths_and_binary_files(self):
        for name in (
            ".local/terms.txt",
            "personal/key_presets.json",
            "keypatch/KEY.txt",
            "devices/name/firmware/image",
            "any.ZIP",
            "private.key",
            "docs/compliance-local.md",
        ):
            with self.subTest(path=name), self.assertRaises(ValueError):
                audit.safe_path(name)
        for data in (b"PK\x03\x04data", b"x\x00y", b"Z" * (audit.MAX_BYTES + 1)):
            with self.assertRaises(ValueError):
                audit.check_blob("valid.txt", data, ())

    def test_substrings_metadata_and_encoded_strings(self):
        terms = ("example-name",)
        for sample in (
            "pre-example-name-post",
            "example%2Dname",
            "example&#45;name",
            r"example\u002dname",
        ):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                audit.check_text(sample, terms)
        for encoding in ("utf-8", "utf-16-le", "utf-16-be", "gbk"):
            with self.subTest(encoding=encoding), self.assertRaises(ValueError):
                audit.check_bytes("文本示例".encode(encoding), ("示例",))
        for data in (b"s='example-' 'name'", b"s=bytes.fromhex('6578616d706c652d6e616d65')"):
            with self.assertRaises(ValueError):
                audit.check_blob("a.py", data, terms)

    def test_index_history_and_commit_metadata(self):
        with tempfile.TemporaryDirectory() as d:

            def git(*args):
                subprocess.run(
                    [
                        "git",
                        "-c",
                        "user.name=Test",
                        "-c",
                        "user.email=test@example.invalid",
                        "-c",
                        "commit.gpgsign=false",
                        "-c",
                        "core.hooksPath=/dev/null",
                        *args,
                    ],
                    cwd=d,
                    check=True,
                    stdout=subprocess.DEVNULL,
                )

            import contextlib

            git("init", "-q")
            with contextlib.chdir(d), redirect_stdout(io.StringIO()):
                f = Path("file.txt")
                f.write_text("first")
                git("add", "file.txt")
                f.write_text("corrected")
                with self.assertRaises(ValueError):
                    audit.audit(None, ("first",), False)
                git("commit", "-qm", "original-text")
                git("add", "file.txt")
                git("commit", "-qm", "updated")
                audit.audit("HEAD", ("first",), False)
                for keyword in ("first", "original-text"):
                    with self.assertRaises(ValueError):
                        audit.audit("HEAD", (keyword,), True)
                with self.assertRaises(ValueError):
                    audit.audit("HEAD", ("forbidden",), False, ["refs/heads/forbidden-x"])

                registry = Path("studio/official_sources.json")
                registry.parent.mkdir()
                registry.write_text('{"sample": "archived-entry"}')
                git("add", str(registry))
                git("commit", "-qm", "historic input")
                base = audit.git("rev-parse", "HEAD").decode().strip()
                with patch.object(audit, "PUBLIC_BASE", base):
                    with self.assertRaises(ValueError):
                        audit.audit("HEAD", (), True)
                    git("rm", "-q", str(registry))
                    git("commit", "-qm", "remove old input")
                    audit.audit("HEAD", (), True)
                    with self.assertRaises(ValueError):
                        audit.audit("HEAD", ("archived-entry",), True)
                    git("checkout", base, "--", str(registry))
                    git("commit", "-qm", "reintroduce identical bytes")
                    with self.assertRaises(ValueError):
                        audit.audit("HEAD", (), True)


if __name__ == "__main__":
    unittest.main()
