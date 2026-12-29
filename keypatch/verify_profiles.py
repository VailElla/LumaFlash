"""Offline round trips for build preferences and their actual dependency boundaries."""
from __future__ import annotations

import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import common
import feature_catalog as catalog
import feature_config as config

import devices


class Profiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.devices = {k: devices.load(k).DEVICE for k in devices.DEVICE_IDS}

    def test_sparse_roundtrip_and_cancel(self):
        for did, info in self.devices.items():
            defaults = common.normalize_options(info)
            for key, val in defaults.items():
                with self.subTest(target=did, key=key):
                    current = {key: False if isinstance(val, bool) else val}
                    preview = config.preview_profile(info, {}, edits=current)
                    self.assertEqual(preview["saved"], current)
                    wire = json.loads(json.dumps(preview["profile"]))
                    self.assertEqual(set(wire), {"schema", "target_id", "input_sha256", "options"})
                    loaded = config.preview_profile(info, {}, profile=wire)
                    self.assertEqual(preview, loaded)
                    self.assertTrue(loaded["states"][key]["explicit"])
                    reset = config.preview_profile(info, current, reset=[key])
                    self.assertEqual(reset["saved"], {})
                    self.assertEqual(reset["after"], defaults)
                    self.assertEqual(current, wire["options"])

    def test_uncover_previously_disabled_choice(self):
        for did, info in self.devices.items():
            if "unlock_8192" not in common.normalize_options(info):
                continue
            before = {"unlock_1024": False, "anti_replay": False}
            on = config.preview_profile(info, before, edits={"unlock_8192": True})
            self.assertTrue(on["states"]["unlock_1024"]["effective"])
            # The four older panels record the requested bit in their section mask.
            self.assertEqual(on["after"]["unlock_1024"], did not in catalog.LOW_BASE_FIELDS)
            self.assertFalse(on["saved"]["unlock_1024"])
            self.assertEqual(on["states"]["unlock_1024"]["state"], "derived")
            self.assertTrue(on["dependencies"]["unlock_1024"])
            reread = config.import_options(info, on["profile"])
            off = config.edit_options(info, reread, {"unlock_8192": False})
            self.assertFalse(off["after"]["unlock_1024"])
            self.assertFalse(off["after"]["anti_replay"])
            if did in ("ad100", "ad200_v1"):
                self.assertTrue(on["states"]["anti_replay"]["base"])
                self.assertFalse(on["states"]["anti_replay"]["effective"])

    def test_legacy_program_only_on_program_targets(self):
        for did, info in self.devices.items():
            can_import = any("program" in o.get("lighting_features", ()) for o in info.get("options", ()))
            if not can_import:
                with self.assertRaises(common.PatchError):
                    config.preview_profile(info, {}, profile={"led_prog": True})
                continue
            for old, suite in itertools.product((True, False), (None, False, True)):
                raw = {"led_prog": old}
                if suite is not None:
                    raw["led_mgr"] = suite
                expected = {"led_mgr": old if suite is None else suite}
                item = config.preview_profile(info, {}, profile=raw)
                self.assertEqual(item["saved"], expected)
                self.assertEqual(config.import_options(info, item["profile"]), expected)
                self.assertEqual(config.map_unified_options(info, raw), expected)
                self.assertEqual(config.edit_options(info, raw, {})["saved"], expected)
            self.assertEqual(config.preview_profile(info, {"led_mgr": False}, profile={"led_prog": True})["saved"],
                             {"led_mgr": False})
            self.assertFalse(config.edit_options(info, {"led_mgr": False}, {"led_prog": True})["saved"]["led_mgr"])

    def test_conditioned_choices_survive_every_override(self):
        for did, axes in catalog.UI_OVERRIDES.items():
            dev = self.devices[did]
            for values in itertools.product((True, False), repeat=len(axes)):
                draft = dict(zip(axes, values), ui_redesign=False)
                result = config.preview_profile(dev, {}, edits=draft)
                state = result["states"]["ui_redesign"]
                self.assertEqual(result["saved"], draft)
                self.assertEqual(state["state"], "overridden" if any(values) else "selected")
                self.assertEqual(state["via"], [k for k in axes if draft[k]])
                restored = config.preview_profile(dev, result["saved"], edits=dict.fromkeys(axes, False))
                self.assertIs(restored["states"]["ui_redesign"]["effective"], False)
        dev = self.devices["x3pros"]
        saved = {"tx_id": "2", "native_ttl": True, "anti_replay": True, "touch_ui": True}
        legacy = config.preview_profile(dev, saved, edits={"mode": "id99"})
        self.assertEqual(legacy["saved"], dict(saved, mode="id99"))
        for k in ("tx_id", "anti_replay", "touch_ui"):
            self.assertEqual(legacy["states"][k]["effective"], saved[k])
        self.assertEqual(legacy["states"]["native_ttl"]["state"], "selected")
        self.assertIs(legacy["states"]["native_ttl"]["effective"], True)
        compact = config.preview_profile(dev, legacy["saved"], edits={"touch_ui": False})
        self.assertEqual(compact["states"]["native_ttl"], legacy["states"]["native_ttl"])
        self.assertIs(compact["states"]["touch_ui"]["effective"], False)
        bare = config.preview_profile(dev, legacy["saved"], edits={"id99_ttl": False})
        self.assertFalse(bare["saved"]["native_ttl"])
        self.assertFalse(bare["states"]["native_ttl"]["effective"])
        for old, new, mode in itertools.product((False, True), (False, True), ("keybtn", "id99")):
            old_profile = {"mode": mode, "native_ttl": new, "id99_ttl": old}
            migrated = config.preview_profile(dev, {}, profile=old_profile)
            self.assertIn("已合并", migrated["lines"][0])
            self.assertEqual(migrated["saved"], {"mode": mode, "native_ttl": old and new})
            restored = config.preview_profile(dev, {}, profile=migrated["profile"])
            for other in ("keybtn", "id99"):
                switched = config.preview_profile(dev, restored["saved"], edits={"mode": other})
                self.assertEqual(switched["capabilities"]["linear_tx"], old and new)
                self.assertNotIn("id99_ttl", switched["after"])
                self.assertTrue(config.preview_profile(dev, switched["saved"], edits={"native_ttl": True})
                                ["capabilities"]["linear_tx"])
        self.assertEqual(config.edit_options(dev, legacy["saved"], {}, reset=["mode"])["saved"], saved)
        p = config.preview_profile(self.devices["p2400"], {"unlock_512": True})
        self.assertEqual(p["states"]["unlock_512"]["state"], "compatibility")

    def test_x3_c_uses_one_ttl_field_and_reopens_historical_profiles(self):
        info = self.devices["x3c"]
        defaults = common.normalize_options(info)
        self.assertTrue(defaults["native_ttl"])
        self.assertNotIn("canon_ttl", defaults)
        for value in (False, True):
            canonical = {"native_ttl": value}
            legacy = {"canon_ttl": value}
            same = {**legacy, **canonical}
            self.assertEqual(common.normalize_options(info, canonical), common.normalize_options(info, same))
            self.assertEqual(config.map_unified_options(info, legacy), canonical)
            self.assertEqual(config.map_unified_options(info, canonical), canonical)
            profile = {**config.build_profile(info, canonical), "options": legacy}
            migrated = config.preview_profile(info, {}, profile=profile)
            self.assertEqual(migrated["saved"], canonical)
            self.assertEqual(migrated["profile"]["options"], canonical)
            self.assertIs(migrated["capabilities"]["ttl_menu"]["tx"]["enabled"], value)
            mixed = config.edit_options(info, {"native_ttl": not value}, legacy)
            self.assertEqual(mixed["changed"], canonical)
            self.assertEqual(config.edit_options(info, canonical, {}, reset=["canon_ttl"])["saved"], {})
        self.assertIn("_nocttl", common.format_out_name(info["out_name"], 0x5261, info, {"native_ttl": False}))
        for wrong in ({"native_ttl": False, "canon_ttl": True}, {"canon_ttl": "bad"}):
            with self.assertRaises(common.PatchError):
                common.normalize_options(info, wrong)
        with self.assertRaises(common.PatchError):
            config.edit_options(info, {}, {"canon_ttl": False}, reset=["native_ttl"])
        with self.assertRaises(common.PatchError):
            common.normalize_options(self.devices["x3s"], {"canon_ttl": False})

    def test_x3_c_real_images_and_filenames_match_across_input_spellings(self):
        model = devices.load("x3c")
        source = Path(common.resolve_repo_path(model.DEVICE["image"]))
        if not source.is_file():
            self.skipTest("Requires registered X3 C inputs")
        raw = common.checked_source(model.DEVICE, source.read_bytes())
        for enabled in (False, True):
            previous = {"canon_ttl": enabled}
            canonical = {"native_ttl": enabled}
            a = model.apply(raw, 0x5261, options=previous)[0]
            b = model.apply(raw, 0x5261, options=canonical)[0]
            self.assertEqual(a, b)
            self.assertEqual(common.format_output_names(model.DEVICE, 0x5261, previous),
                             common.format_output_names(model.DEVICE, 0x5261, canonical))
            common.validate_patch_output(model.DEVICE, raw, b, options=canonical)
        self.assertNotEqual(model.apply(raw, 0x5261, options={"native_ttl": True})[0],
                            model.apply(raw, 0x5261, options={"native_ttl": False})[0])

    def test_cli_preserves_legacy_per_target_spelling_and_global_override(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from types import SimpleNamespace
        from unittest.mock import patch
        import keypatch as cli
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(cli.devs, "available", return_value=["x3c", "x3s"]),
              patch.object(cli.os.path, "isfile", return_value=True),
              patch.object(cli, "_patch_one", return_value=(True, "unused")) as builder,
              redirect_stdout(StringIO())):
            cli.cmd_patch_all(SimpleNamespace(out=folder, key="5261", opt=["native_ttl=false", "x3c:canon_ttl=true"],
                                              verify=False, container=False, ar_secret=""))
            self.assertEqual([call.kwargs["options"] for call in builder.call_args_list],
                             [{"native_ttl": True}, {"native_ttl": "false"}])
            builder.reset_mock()
            cli.cmd_patch_all(SimpleNamespace(out=folder, key="5261", opt=["canon_ttl=false"],
                                              verify=False, container=False, ar_secret=""))
            self.assertEqual([call.kwargs["options"] for call in builder.call_args_list],
                             [{"native_ttl": False}, None])

    def test_id99_ttl_variant_has_a_distinct_filename(self):
        dev = self.devices["x3pros"]
        stem = dev["out_name"]
        def name(options):
            return common.format_out_name(stem, 0x5261, dev, options)
        self.assertEqual(name({}), stem.format(key=0x5261))
        self.assertNotEqual(name({}), name({"id99_ttl": False}))
        self.assertNotEqual(name({"mode": "id99"}), name({"mode": "id99", "id99_ttl": False}))
        self.assertIn("_nonttl", name({"mode": "id99", "id99_ttl": False}))

    def test_bad_import_and_edits_preserve_original(self):
        info = self.devices["it32_wz"]
        original = {"anti_replay": False}
        saved = config.build_profile(info, original)
        invalid = [dict(saved, schema=True), dict(saved, schema=2), dict(saved, key="omitted"),
                   dict(saved, options=[]), dict(saved, input_sha256="0" * 64),
                   config.build_profile(self.devices["it32"], original),
                   {"tx_id": 5}, {"usb_trigger": True}, {"led_mgr": "invalid"}, {"anti_replay": "invalid"}]
        self.assertTrue(config.preview_profile(info, original, profile={"led_mgr": True})["saved"]["led_mgr"])
        for bad in invalid:
            with self.assertRaises(common.PatchError):
                config.preview_profile(info, original, profile=bad)
        for bad in ({"device": "it32"}, {"edits": None}, {"profile": False},
                    {"profile": saved, "edits": {"tx_id": 1}}, {"key": "no"},
                    {"reset": ["tx_id"], "edits": {"tx_id": "0"}}):
            with self.assertRaises(common.PatchError):
                config.preview_request(info, {"current": original, **bad})
        self.assertEqual(original, {"anti_replay": False})
        imported = config.preview_profile(info, {"tx_id": "2"}, profile=saved)
        self.assertEqual(imported["saved"], original)
        partial = config.preview_profile(info, {"tx_id": "2"}, profile=original)
        self.assertEqual(partial["saved"], dict(original, tx_id="2"))

    def test_image_effects_of_panel_and_compatibility_fields(self):
        """Exercise both sides of every override when the full input set is installed."""
        ids = set(catalog.UI_OVERRIDES) | {"p2400", "x3pros"}
        paths = {did: Path(common.resolve_repo_path(self.devices[did]["image"])) for did in ids}
        if not all(p.is_file() for p in paths.values()):
            self.skipTest("Requires the registered panel images")
        for did in sorted(ids):
            mod = devices.load(did)
            raw = common.checked_source(mod.DEVICE, paths[did].read_bytes())
            defaults = common.normalize_options(mod.DEVICE)
            if did == "p2400":
                cases = {"unlock_512": {"unlock_1024": (False, True)}}
            elif did == "x3pros":
                cases = {key: {"mode": ("id99", "keybtn")} for key in catalog.MODE_DEPENDENT}
                cases["native_ttl"] = {"mode": ("id99", "keybtn"),
                                      "touch_ui": (False, True)}
            else:
                axes = ("touch_ui", "anti_replay", "tx_gr_scroll")
                cases = {"ui_redesign": {k: (False, True) for k in axes if k in defaults}}
            for key, axes in cases.items():
                for values in itertools.product(*axes.values()):
                    base = dict(zip(axes, values))
                    pair = ("0", "2") if key == "tx_id" else (False, True)
                    results = [config.edit_options(mod.DEVICE, base, {key: value}) for value in pair]
                    images = [mod.apply(raw, 0xD789, options=item["after"])[0] for item in results]
                    changes = results[0]["states"][key]["effective"] != results[1]["states"][key]["effective"]
                    self.assertEqual(images[0] != images[1], changes, (did, base, key))

    def test_cli_migrates_old_ttl_before_applying_explicit_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "old.json"
            file.write_text(json.dumps({"native_ttl": True, "id99_ttl": False}))
            args = [sys.executable, str(Path(__file__).with_name("keypatch.py")),
                    "preview", "--device", "x3pros", "--profile", str(file)]
            for extra, enabled in (([], False), (["--opt", "native_ttl=true"], True)):
                out = subprocess.run(args + extra, check=True, capture_output=True, text=True)
                self.assertIn("TTL 发射" + ("开" if enabled else "关"), out.stderr)
                self.assertEqual(json.loads(out.stdout)["saved"], {"native_ttl": enabled})

    def test_cli_profile_save_reload_and_wrong_board(self):
        cli = [sys.executable, str(Path(__file__).with_name("keypatch.py")), "preview"]
        with tempfile.TemporaryDirectory() as folder:
            file = str(Path(folder) / "saved.json")
            args = [*cli, "--device", "x2tc_v1", "--opt", "anti_replay=false", "--save-profile", file]
            first = json.loads(subprocess.check_output(args))
            self.assertEqual(first["saved"], {"anti_replay": False})
            self.assertEqual(first, json.loads(subprocess.check_output(
                [*cli, "--device", "x2tc_v1", "--profile", file])))
            for command in (args, [*cli, "--device", "x2tc_z01", "--profile", file]):
                self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)
            self.assertEqual(json.loads(Path(file).read_text())["options"], first["saved"])


if __name__ == "__main__":
    unittest.main()
