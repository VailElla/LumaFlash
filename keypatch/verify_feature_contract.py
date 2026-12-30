"""Cross-client checks requiring neither an image nor a connected device."""
from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import common
import devices
import feature_catalog as catalog
import feature_config as config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import sync_android_python as mobile


class CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.targets = {i: devices.load(i).DEVICE for i in devices.DEVICE_IDS}

    def assert_chinese_copy(self, text, source):
        # Keep only explicitly paired physical captions, including English C.Fn routes.
        text = re.sub(r"(?:C\.Fn|KEY) → TTL TX（机身字样）", "", text)
        text = re.sub(r"TTL (?:发射 = (?:TTL )?TX|接收 = (?:TTL )?RX)", "", text)
        text = re.sub(r"(?:发射（机身显示 TX）|接收（机身显示 (?:TTL )?RX）)", "", text)
        text = re.sub(r"(?:C\.Fn|KEY) → TTL TX`（TTL 发射）", "", text)
        text = re.sub(r"(?:英文机身显示|英文机身字样|旧固件的中文机身也可能显示) `TX Link(?: ON / OFF)?`", "", text)
        self.assertNotRegex(text, r"(?<![a-zA-Z0-9_])(?:TX|RX|TX_ID|TTL *Proto(?:col)?)(?![a-zA-Z0-9_])",
                            source)

    def check_client_help(self, row):
        for key in ("notes", "usage", "options", "summary", "feature_summary", "danger_warning"):
            self.assert_chinese_copy(json.dumps(row.get(key), ensure_ascii=False), (row["id"], key))

    def test_user_docs_and_final_cli(self):
        import keypatch as cli
        from scripts import sync_android_capabilities as picker
        self.assertEqual(picker.OUTPUT.read_text(encoding="utf-8"), picker.render())
        for path in ("README.md", "AI-HELP.md", "flasher/ONLINE.md", "devices/x3pros/controls/README.md",
                     "android_flasher/README.md", "android_trigger/README.md",
                     *sorted((ROOT / "docs").glob("*.md"))):
            for i, line in enumerate((ROOT / path).read_text(encoding="utf-8").splitlines(), 1):
                self.assert_chinese_copy(line, (path, i))
                self.assertNotIn("ID=99 线性 TTL", line, (path, i))
        for did in self.targets:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.cmd_info(SimpleNamespace(device=did))
            self.assert_chinese_copy(out.getvalue(), did)
            if did in catalog.BUTTON_MODULE | catalog.X3_PRO:
                self.assertIn(catalog.continuous_help(did), out.getvalue())
            if did in catalog.COMPACT:
                self.assertIn("段码面板", out.getvalue())

    def test_button_lighting_option_is_separate_from_lumasync(self):
        for did in catalog.BUTTON_MODULE:
            for enabled in (False, True):
                with self.subTest(device=did, led_mgr=enabled):
                    row = config.presentation(config.project(self.targets[did], {"led_mgr": enabled}))
                    caps = row["capabilities"]
                    option = next(o for o in row["options"] if o["id"] == "led_mgr")
                    self.assertIn("射频", option["label"])
                    self.assertEqual(option["label"], row["option_states"]["led_mgr"]["label"])
                    self.assertEqual(option["label"], caps["controls"]["C06"]["label"])
                    self.assertIs(caps["standalone_lights"], enabled)
                    self.assertIn("LumaSync", caps["continuous"])
                    self.assertIn(caps["continuous"], row["summary"])

    def test_ttl_build_descriptions_match_identified_cfn_panels(self):
        # Build the expected matrix from the installers, not from the help renderer.
        from families import xpro_panel
        from cm0_dfuse_native_ttl import SUPPORTED_MODELS
        from trigger_native_ttl import SUPPORTED_DEVICE_IDS
        xpro = set(xpro_panel.MODELS)
        segment = set(SUPPORTED_MODELS) - xpro
        self.assertEqual((len(xpro), len(segment)), (6, 11))
        self.assertEqual(xpro | segment, catalog.XPRO | catalog.COMPACT)
        for did in xpro | segment | catalog.DOT | set(SUPPORTED_DEVICE_IDS):
            with self.subTest(did=did):
                dev = self.targets[did]
                opt = next(o for o in dev["options"] if o["id"] == "native_ttl")
                self.assertIs(opt["default"], True)
                raw = opt["description"] if "description" in opt else opt["desc"]
                # Raw DEVICE metadata can be consumed without projecting a catalog.
                for marker in (("tL", "St", "L1", "rL") if did in segment else ("TTL TX", "STD", "LIN")):
                    self.assertIn(marker, raw)
                self.assertNotIn("机内没有切换入口", raw)
                self.assertNotIn("无需机内菜单开关", dev.get("usage", {}).get("tip", ""))
                for compiled in (True, False):
                    caps = config.project(dev, {"native_ttl": compiled})["capabilities"]
                    self.assertIs(caps["ttl_menu"]["tx"]["enabled"], compiled)
                    if did in segment:
                        self.assertIs(caps["ttl_menu"]["rx"]["enabled"], compiled)
                    elif did in xpro:
                        self.assertNotIn("rx", caps["ttl_menu"])
                help_tx, _ = catalog.ttl_help(did, {o["id"] for o in dev["options"]})
                self.assertIn("首次与复位", help_tx)
                if did in catalog.XPRO_II:
                    for route in (raw, help_tx, dev["usage"]["native_ttl"],
                                  caps["radio"]["preference_path"]):
                        self.assertIn("按 MENU，在 C.Fn 中转过 KEY → TTL TX", route)
                else:
                    self.assertIn("C.Fn", help_tx)
                    self.assertNotIn("按 MENU，在 C.Fn 中转过 KEY", help_tx)
        for did in ("v1midn", "v1mids", "v1midf"):
            tip = config.project(self.targets[did])["usage"]["tip"]
            self.assertIn("选择增强协议后", tip)
            self.assertNotIn("无需机内菜单开关", tip)

    def test_registry(self):
        self.assertEqual(set(self.targets), catalog.ALL)
        self.assertEqual(len(self.targets), 127)
        self.assertEqual((len(catalog.TX), len(catalog.RX), len(catalog.DUAL)), (100, 85, 62))
        self.assertEqual(catalog.TX, set(catalog.SHOOT))
        self.assertEqual((len(catalog.MANUAL), len(catalog.RELAY)), (4, 8))
        self.assertEqual(len(catalog.HSS_M), 74)
        for did in catalog.V100:
            self.assertTrue(config.project(self.targets[did])["capabilities"]["manual_hss_driver"], did)
        self.assertTrue(config.project(self.targets["ad100proii"])["capabilities"]["manual_hss_driver"])
        self.assertEqual(len(catalog.LOW_M), 118)
        self.assertEqual(len(catalog.USB_DEFAULT), 22)
        self.assertEqual(catalog.USB_TRIGGER, {
            d for d, info in self.targets.items() if any(o["id"] == "usb_trigger" for o in info.get("options", ()))
        })
        self.assertEqual(set(catalog.OPTIONS), {o["id"] for d in self.targets.values() for o in d.get("options", [])})
        for did, dev in self.targets.items():
            self.assertEqual(dev["kind"], "trigger" if did in catalog.TRIGGERS | catalog.RELAY else "flash")
            self.assertEqual(config.project(dev)["role"], dev["kind"])
        for lookalike in ("it32_wz_other", "x3proS_old", "ad200proii_not_registered"):
            cap = catalog.capabilities(lookalike)
            self.assertFalse(any(cap[k] for k in ("registered", "transmitter", "receiver", "ttl_menu", "touch")))

    def test_direct_queue_usb_defaults(self):
        from flasher.auto_match import map_unified_options

        self.assertEqual(catalog.USB_OPTIONAL, catalog.X1T | catalog.XPRO | catalog.X3_PRO)
        self.assertEqual(catalog.USB_TRIGGER, catalog.TRIGGERS)
        for d, info in self.targets.items():
            for selected in (None, False, True):
                with self.subTest(device=d, choice=selected):
                    req = {"led_suite": False}
                    if selected is not None:
                        req["usb_trigger"] = selected
                    mapped = map_unified_options(info, req)
                    self.assertEqual("usb_trigger" in mapped, d in catalog.TRIGGERS and selected is not None)
                    normalized = common.normalize_options(info, mapped)
                    enabled = d in catalog.TRIGGERS and (selected if selected is not None else d in catalog.USB_DEFAULT)
                    self.assertEqual(normalized.get("usb_trigger", False), enabled)
                    self.assertEqual(config.project(info, mapped)["capabilities"]["usb_trigger"], enabled)

    def test_menu_dependencies_and_aliases(self):
        # These roles come from the independent radio replay fixtures. A receiver
        # bridge having a codec does not prove that it exposes a preference.
        from verify_direct_ev import _RECEIVERS, _SENDERS
        for did, dev in self.targets.items():
            raw = json.dumps(dev.get("options"))
            row = config.project(dev)
            self.assertEqual(raw, json.dumps(dev.get("options")))
            menus = row["capabilities"]["ttl_menu"]
            with self.subTest(did=did):
                self.assertEqual(menus, catalog.capabilities(did)["ttl_menu"])
                self.assertEqual("tx" in menus, did in _SENDERS)
                self.assertEqual("rx" in menus, did in _RECEIVERS)
            for role, spec in menus.items():
                deps = spec["requires"]
                self.assertEqual(spec["selectable"], bool(deps))
                self.assertEqual(spec["default_enabled"], spec["enabled"])
                self.assertEqual(spec["initial"], "standard" if role == "tx" else "enhanced")
                self.assertTrue(set(deps) <= {o["id"] for o in row["options"]})
                for values in itertools.product((True, False), repeat=len(deps)):
                    menu = catalog.capabilities(did, dict(zip(deps, values)))["ttl_menu"]
                    self.assertEqual(menu[role]["enabled"], all(values))
        for state in (True, False):
            lux = catalog.capabilities("luxmaster", {"anti_replay": state, "ui_redesign": state})
            self.assertTrue(lux["touch"])
            self.assertEqual(lux["panel"], "round_touch")
            self.assertEqual(lux["ttl_menu"], {"rx": {"requires": [], "enabled": True, "selectable": False,
                                                        "initial": "enhanced", "default_enabled": True}})
        for key in ("desc", "description", "help"):
            old = {"id": "old", "role": "trigger", "options": [{"id": "control", key: "说明"}]}
            row = catalog.describe(old)
            self.assertEqual(row["kind"], "trigger")
            self.assertEqual(row["options"][0]["description"], "说明")

    def test_feature_matrix_and_panel_evidence(self):
        from scripts.feature_matrix import rows
        codes = {f"{prefix}{n:02}" for prefix in "ABC" for n in range(1, 15)}
        matrix = list(rows())
        field_required = re.compile(r"(?:待|须|(?<!无)需|分别)实测|待实机")
        for row in matrix:
            self.assertNotIn("实机证据", row)
            self.assertNotRegex(row["补充说明"], field_required, row)
        self.assertEqual(len(matrix), len(self.targets) * len(codes))
        self.assertEqual({(r["目标 ID"], r["功能码"]) for r in matrix},
                         set(itertools.product(self.targets, codes)))
        self.assertEqual(set(catalog.MODE_LINK_ROUTES), catalog.TX)
        wireless = {r["目标 ID"]: r for r in matrix if r["功能码"] == "A12"}
        self.assertEqual(set(catalog.PREFERENCE), catalog.TX | catalog.RX)
        self.assertEqual(sum(len(group) for group, *_ in catalog.PREFERENCE_ADAPTERS), len(catalog.PREFERENCE))
        for did, dev in self.targets.items():
            self.assertNotRegex(dev.get("notes", ""), field_required, did)
            caps = config.project(dev)["capabilities"]
            self.assertEqual(set(caps["assessments"]), codes)
            self.assertTrue(set(caps["controls"]) <= codes)
            self.assertTrue(set(caps["unverified"]).isdisjoint(caps["controls"]))
            radio = caps["radio"]
            self.assertEqual(radio["mode_link_tx"], did in catalog.TX)
            self.assertEqual(radio["mode_link_rx"], did in catalog.RX | catalog.MANUAL)
            self.assertEqual(radio["mode_link_entry"], catalog.MODE_LINK_ROUTES.get(did))
            detail = wireless[did]["补充说明"]
            self.assertEqual("主控模式联动默认关" in detail, did in catalog.TX)
            self.assertEqual("无线接收端默认跟随" in detail, did in catalog.RX | catalog.MANUAL)
            self.assertIn("OFF / KEY / AR", detail)
            self.assertEqual(radio["touch_hardware"], did in catalog.TOUCH)
            self.assertEqual(radio["touch_switch"] is not None, "touch_ui" in common.normalize_options(dev))
            self.assertEqual(bool(radio["preference_adapter"]), bool(caps["ttl_menu"]))
            self.assertEqual(radio["persistence"], dev["usage"]["persistence"])
            self.assertEqual(radio["ar_selectable"], "anti_replay" in common.normalize_options(dev))
            for code, control in caps["controls"].items():
                self.assertNotEqual(caps["assessments"][code], "不适用", (did, code))
                self.assertTrue(set(control["requires"]) <= common.normalize_options(dev).keys())
            if did in catalog.G1_RELAY:
                self.assertEqual(radio["ar"], "full")
                self.assertFalse(caps["controls"]["A13"].get("limitation"))
        self.assertEqual(config.project(self.targets["ad100proii"])["capabilities"]["radio"]["ar"], "full")
        self.assertEqual(config.project(self.targets["it32r"])["capabilities"]["radio"]["ar"], "full")
        p = config.project(self.targets["p2400"])["capabilities"]
        self.assertEqual(p["manual_outputs"], ["ChA", "ChB"])
        self.assertEqual(p["shared_budget_ws"], 2400)
        self.assertTrue(all(p["assessments"][k] == "不适用" for k in ("A01", "A02", "A03", "A04", "A05", "A14")))

    def test_mode_link_build_copy_keeps_hardware_routes(self):
        for did, info in self.targets.items():
            with self.subTest(device=did):
                projected = config.project(info)
                before = json.dumps(projected, sort_keys=True)
                row = config.presentation(projected)
                self.assertEqual(json.dumps(projected, sort_keys=True), before)
                self.assertEqual(row["capabilities"], projected["capabilities"])
                radio = row["capabilities"]["radio"]
                self.assertEqual(radio["mode_link_entry"], catalog.MODE_LINK_ROUTES.get(did))
                visible = [row.get(k, "") for k in ("summary", "notes", "danger_warning")]
                visible.extend(row.get("usage", {}).values())
                for o in row["options"]:
                    visible.extend(o.get(k, "") for k in ("label", "description", "desc", "help", "risk"))
                for label in visible:
                    if isinstance(label, str):
                        if did in catalog.XPRO | catalog.XPRO_II | catalog.X2T | catalog.DOT:
                            label = re.sub(r"(?:C\.Fn|KEY) → TTL TX（机身字样）", "", label)
                        self.assertNotRegex(label, r"\b(?:TX|RX|TX_ID)\b|TTL(?:Proto|协议|发送)|TTL (?:Proto\b|发送)")
                self.assertNotIn("Mode Link", row["summary"])
                if did in catalog.X5:
                    self.assertIn("本次构建：TTL 页第二行，中文机身显示「同步」", row["summary"])
                if did in catalog.XPRO | catalog.XPRO_II | catalog.X2T | catalog.DOT:
                    item = next(o for o in row["options"] if o["id"] == "native_ttl")
                    path = ("KEY" if did in catalog.XPRO_II else "C.Fn") + " → TTL TX（机身字样）"
                    self.assertIn(path, item["description"])
                    self.assertEqual(catalog.TX_LABEL, item["label"])
                    self.assertEqual(row, config.presentation(row))
                if did in catalog.X3:
                    self.assertIn("无线配对页底部", row["summary"])
                    no_touch = config.project(info, {"touch_ui": False})
                    self.assertIn("分组设置", no_touch["summary"])
                    self.assertEqual(no_touch["capabilities"]["radio"]["mode_link_entry"], "分组设置 / Link")
                if did in catalog.IT30 | catalog.V100 | catalog.V480:
                    self.assertIn("机身设置", row["summary"])

    def test_shoot_menu_is_independent_of_the_numbered_slot(self):
        slots = set()
        for did in catalog.TX:
            info = self.targets[did]
            available = {o["id"] for o in info["options"]}
            controls = config.project(info)["capabilities"]["controls"]
            self.assertIn("B01", controls)
            self.assertEqual("B02" in controls, "tx_id" in available)
            if "B02" in controls:
                slots.add(did)
                off = config.project(info, {"anti_replay": False})["capabilities"]["controls"]
                self.assertEqual(off["B02"]["state"], "disabled")
                self.assertEqual(off["B01"], controls["B01"])
        self.assertEqual(catalog.TX, slots)

    def test_camera_inputs_and_shoot_modes(self):
        self.assertEqual(set(catalog.CENTER_INPUT), catalog.TX)
        self.assertEqual(len(catalog.CENTER_INPUT), 100)
        self.assertEqual(len(catalog.APP_SHOOT), 38)
        for did, info in self.targets.items():
            caps = config.project(info)["capabilities"]
            self.assertEqual("B07" in caps["controls"], did in catalog.TX)
            self.assertEqual("B13" in caps["controls"], did in catalog.TX)
            self.assertEqual(caps["center_input"], catalog.CENTER_INPUT.get(did))
            self.assertEqual("APP" in caps["shoot_modes"], did in catalog.APP_SHOOT)
        for enabled in (True,False):
            caps = config.project(self.targets["it30pros"], {"tx_gr_scroll": enabled})["capabilities"]
            self.assertTrue(caps["center_input"])
        legacy = config.project(self.targets["x3pros"], {"mode": "id99"})["capabilities"]
        self.assertEqual(legacy["center_input"], catalog.CENTER_INPUT["x3pros"])
        self.assertEqual(legacy["controls"]["B07"]["state"], "built_in")
        self.assertTrue(legacy["linear_tx"])
        self.assertTrue(legacy["ttl_menu"]["tx"]["enabled"])
        self.assertTrue(legacy["radio"]["tx_slot"])

    def test_exposure_paths_and_build_choices(self):
        from families import shutter, xpro_meter

        heads = set(shutter.SITES) | set(shutter.COMPACT) | catalog.X5
        groups = catalog.X3 | catalog.X3_PRO | catalog.XPRO_II | catalog.IT30 | catalog.V100 | catalog.X2T
        banks = set(xpro_meter.METER) | catalog.X1T | catalog.AVR | catalog.COMPACT | catalog.DOT | {"v860iin_g3"}
        self.assertEqual(heads | groups | banks, catalog.TX)
        self.assertEqual(set(catalog.TCM_PATH), catalog.TX)
        self.assertEqual((len(heads), len(groups), len(banks)), (22, 38, 51))
        for did, info in self.targets.items():
            caps = config.project(info)["capabilities"]
            self.assertEqual(caps["tcm_path"], catalog.TCM_PATH.get(did))
            self.assertEqual(caps["tcm"]["local"], did in heads)
            self.assertEqual(caps["tcm"]["groups"],
                             "bank" if did in banks else "individual" if did in groups else None)
            self.assertEqual(caps["fec_echo"], "E6" if did in catalog.X5 else None)
            self.assertEqual("A14" in caps["controls"], did in heads | groups | banks)
            self.assertEqual("A05" in caps["controls"], did in groups | banks)
            self.assertEqual("B14" in caps["controls"], did in catalog.X5)
            if did in catalog.IT30 | catalog.V100:
                native = config.project(info, {"tx_gr_scroll": False})["capabilities"]
                self.assertEqual(native["tcm"], {"local": True, "groups": "individual"})
                for key in ("A05", "B06", "C02", "C03"):
                    self.assertEqual(native["controls"][key]["state"], "built_in", (did, key))
                self.assertEqual(native["preset_slots"], [1, 2, 3, 4])
        wz = config.project(self.targets["it32_wz"], {"native_ttl": False})["capabilities"]
        self.assertIsNone(wz["fec_echo"])
        self.assertEqual(wz["controls"]["B14"]["state"], "disabled")

    def test_panel_paths(self):
        from families import compact_preferences, segment_panel
        for on in (False, True):
            opts = {"native_ttl": on, "anti_replay": False, "ui_redesign": False,
                    "touch_ui": False, "unlock_1024": False, "overdrive_11": False}
            # The two WZ flags are independent in RAM, but both paths need the codec.
            wz = catalog.capabilities("it32_wz", opts)
            for role in ("tx", "rx"):
                self.assertEqual(wz["ttl_menu"][role]["enabled"], on)
            self.assertEqual(wz["presets"], 4)
            self.assertEqual(wz["preset_slots"], [1, 2, 3, 4])
            self.assertTrue(catalog.capabilities("it32r", opts)["ttl_menu"]["rx"]["enabled"])
            for did in compact_preferences.LAYOUT:
                caps = catalog.capabilities(did, opts)
                rows = {r.flag for r in compact_preferences.rows(opts)}
                for role, flag in (("tx", compact_preferences.TX), ("rx", compact_preferences.RX)):
                    self.assertEqual(caps["ttl_menu"][role]["enabled"], flag in rows, did)
                self.assertTrue(caps["modeling_brightness"] and caps["modeling_cct"])
                self.assertFalse(caps["standalone_lights"])
            self.assertTrue(catalog.capabilities("v1s", opts)["ttl_menu"]["rx"]["enabled"])
            self.assertEqual(catalog.capabilities("x2tc", opts)["ttl_menu"]["tx"]["enabled"], on)
            self.assertTrue(catalog.capabilities("x1tc", opts)["ttl_menu"]["tx"]["enabled"])
            self.assertEqual(catalog.capabilities("x3pros", opts)["ttl_menu"]["tx"]["enabled"], on)
            self.assertEqual(catalog.capabilities("x3pros", opts)["linear_tx"], on)
            flags = segment_panel.flags(opts)
            visible = segment_panel.rows(flags, False)[::8]
            for bit, role in ((1, "tx"), (2, "rx")):
                self.assertEqual(catalog.capabilities("tt350s", opts)["ttl_menu"][role]["enabled"],
                                 bit in visible)
        for did in ("ad600bmii", "ad600bm_g3", "x3s_old"):
            self.assertFalse(catalog.capabilities(did)["ttl_menu"], did)

    def test_slot_limits_and_options(self):
        import x3_preset
        from families import trigger_cm0_m4 as trigger
        for count, models in ((3, trigger._X2T_PRESET_TABLE), (5, trigger._XPRO2_PRESET_LOAD_BL),
                              (8, ("it32", "it32r", "x3pros"))):
            for did in models:
                self.assertEqual(config.project(self.targets[did])["capabilities"]["presets"], count, did)
        self.assertEqual(x3_preset.PRESET_SLOTS, 4)
        for did, key in (("x3s", "preset"), ("v100s", "tx_gr_scroll"), ("it30pros", "tx_gr_scroll")):
            for enabled in (False, True):
                caps = catalog.capabilities(did, {key: enabled})
                self.assertEqual(caps["presets"], 4 if enabled or key != "preset" else None)
                self.assertEqual(caps["preset_capacity"], 4)
                self.assertEqual(caps["preset_slots"], [1, 2, 3, 4] if enabled or key != "preset" else [])
        for did in catalog.X1T:
            caps = catalog.capabilities(did)
            self.assertEqual(caps["preset_capacity"], 4, did)
            self.assertEqual(caps["preset_slots"], [1, 2, 3, 4], did)
        self.assertIsNone(catalog.capabilities("x1rs")["preset_capacity"])

    def test_image_identity_and_unknown_versions(self):
        import target_identity
        from verify_ttl_matrix import rows

        inventory = rows()
        self.assertEqual(set(target_identity.TARGETS), set(self.targets))
        for did in target_identity.TARGETS:
            raw = self.targets[did]
            identity = config.project(raw)["identity"]
            records = [r for r in inventory if r["device"] == did]
            expected = [(r["component"], r["mount"], r["component_sha256"])
                        for r in records if r["component"] != "主机"]
            self.assertEqual([(x["id"], x["mount"], x["sha256"]) for x in identity["components"]],
                             expected, did)
            mounts = {r["mount"] for r in records if r["component"] == "主机"}
            if identity["mount"]:
                self.assertEqual(set(identity["mount"].split("/")), mounts, did)
            self.assertEqual((identity["target_id"], identity["input_sha256"]), (did, raw["sha256"]))
            self.assertTrue(identity["input_version"].startswith("V"))
        c, z = [config.project(self.targets[d])["identity"] for d in ("x2tc_v1", "x2tc_z01")]
        self.assertEqual(c["input_version"], z["input_version"])
        self.assertNotEqual(c["board"], z["board"])
        self.assertNotEqual(c["input_sha256"], z["input_sha256"])
        wrong = config.project(dict(self.targets["x2tc_v1"], sha256=z["input_sha256"]))
        self.assertFalse(wrong["identity"]["matched"])
        self.assertFalse(wrong["capabilities"]["ttl_menu"])
        self.assertEqual(config.project(self.targets["x3pros"])["identity"]["input_version"], "V1.11")

    def test_unreviewed_build_keeps_options_without_guessing_menus(self):
        import target_identity
        for did, dev in self.targets.items():
            ext = ".bin" if dev["image"].endswith(".fri") else ".fri"
            for change, reason in (({"sha256": "0" * 64}, "digest_mismatch"),
                                  ({"image": "wrong" + ext}, "generation_mismatch"),
                                  ({"board": "wrong"}, "variant_mismatch")):
                row = config.project({**dev, **change})
                identity, caps = row["identity"], row["capabilities"]
                self.assertEqual(identity["reason"], reason, did)
                self.assertTrue(identity["registered"])
                self.assertFalse(identity["matched"] or identity["components"])
                self.assertFalse(any(caps[k] for k in ("panel", "presets", "preset_capacity",
                                                       "controls", "ttl_menu", "touch")))
                self.assertFalse(row.get("usage") or row["power"])
                self.assertEqual(common.normalize_options(dev), common.normalize_options(row))
        with patch.dict(target_identity.TARGETS):
            del target_identity.TARGETS["p2400"]
            row = config.project(self.targets["p2400"])
            self.assertEqual(row["identity"]["reason"], "unreviewed")
            self.assertFalse(row["capabilities"]["receiver"])
        row = config.project(dict(self.targets["it32"], id="it32_other"))
        self.assertEqual(row["identity"]["reason"], "unregistered")
        self.assertFalse(row["identity"]["registered"])

    def test_component_host_slot_and_mount_are_independent(self):
        import target_identity
        import ttl_groups
        for did in catalog.X5:
            identity = target_identity.identify(self.targets[did])
            components = identity["components"]
            self.assertEqual(sum(p["mount"] == "C" for p in components), 2)
            for part in components:
                digest = part["sha256"]
                self.assertEqual(target_identity.resolve_component(identity, digest), part)
                self.assertEqual(part["host"], did)
                for field in ("input_sha256", "input_version", "board", "generation", "mount"):
                    stale = dict(identity, **{field: "incorrect"})
                    self.assertIsNone(target_identity.resolve_component(stale, digest))
                    self.assertIsNone(ttl_groups.limits(stale, "standard", "FRONT", component_sha256=digest))
            other = self.targets["it32r" if did != "it32r" else "it32"]
            wrong = target_identity.identify(other)["components"][0]["sha256"]
            self.assertIsNone(target_identity.resolve_component(identity, wrong))

    def test_file_replacement_invalidates_projection_and_cached_images(self):
        from hashlib import sha256
        from studio import server
        from studio.sim.firmware_store import FirmwareStore
        for did, dev in self.targets.items():
            bad = {"present": True, "sha256": "0" * 64, "matches": False}
            row = config.project(dict(dev, firmware=bad))
            self.assertEqual(row["identity"]["reason"], "file_mismatch", did)
            self.assertEqual(row["capabilities"]["controls"], {})
            self.assertEqual(row["capabilities"]["assessments"], {})
            self.assertEqual(row["power"], {})
            self.assertFalse(server._build_feature_summary(did, row["kind"], row)["added_features"])
            self.assertFalse(any(catalog.simulator_controls(did, row["capabilities"]).values()))
            self.assertEqual(config.power_change(row, "512")["patch"], {})
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.bin"
            path.write_bytes(b"good")
            info = {"id": "test", "image": str(path), "sha256": sha256(b"good").hexdigest()}
            mod = SimpleNamespace(DEVICE=info, apply=lambda data, key: (data + b"!", []))
            store = FirmwareStore()
            with patch.object(store, "get_module", return_value=mod):
                self.assertEqual(store.get_image("test")[0], b"good!")
                old = path.stat()
                path.write_bytes(b"oops")
                os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
                with self.assertRaisesRegex(ValueError, "摘要"):
                    store.get_image("test")
                info["sha256"] = sha256(b"oops").hexdigest()
                self.assertEqual(store.get_image("test")[0], b"oops!")
                path.unlink()
                self.assertIsNone(store.get_image("test")[0])

    def test_p2400_is_manual_and_rear_group_limits_share_front(self):
        row = config.project(self.targets["p2400"])
        self.assertEqual(row["identity"]["input_version"], "V2.7")
        self.assertEqual(row["identity"]["generation"], "G3")
        self.assertTrue(row["capabilities"]["receiver"])
        self.assertFalse(row["capabilities"]["ttl_rx"] or row["capabilities"]["ttl_menu"])
        for did in catalog.TX:
            for pair in config.project(self.targets[did])["capabilities"]["ttl_profiles"].values():
                for limits in pair.values():
                    self.assertEqual(limits["FRONT"], limits["REAR"])

    def test_conditional_pages_without_changing_requested_options(self):
        overrides = {"mode": "id99", "id99_ttl": True, "native_ttl": True, "touch_ui": False}
        legacy = config.project(self.targets["x3pros"], overrides)["capabilities"]
        self.assertTrue(legacy["linear_tx"])
        self.assertTrue(legacy["radio"]["mode_link_entry"])
        self.assertTrue(legacy["radio"]["ar_selectable"])
        for d in catalog.X3:
            without_key = config.project(self.targets[d], {"touch_ui": False})["capabilities"]
            self.assertEqual(without_key["radio"]["mode_link_entry"], "分组设置 / Link")
        self.assertTrue(legacy["ttl_menu"]["tx"]["enabled"])
        self.assertEqual(legacy["controls"]["A03"]["state"], "enabled")
        for opt in ("native_ttl", "id99_ttl"):
            disabled = config.project(self.targets["x3pros"], dict(overrides, **{opt: False}))["capabilities"]
            self.assertFalse(disabled["linear_tx"])
            self.assertFalse(disabled["ttl_menu"]["tx"]["enabled"])
        overrides["mode"] = "keybtn"
        self.assertTrue(config.project(self.targets["x3pros"], overrides)["capabilities"]["linear_tx"])
        from studio.sim.firmware_store import FirmwareStore
        default = FirmwareStore().get_profile("x3pros")
        self.assertEqual(default["switch_label"], default["capabilities"]["radio"]["entry"])
        compact = config.project(self.targets["ad100proii"], {"key_menu14": False})["capabilities"]
        self.assertEqual(compact["controls"]["A12"]["state"], "disabled")
        self.assertFalse(compact["radio"]["mode_link_rx"])
        self.assertTrue(compact["ttl_menu"]["rx"]["enabled"])

    def test_same_catalog_on_desktop_and_simulator(self):
        import keypatch as cli
        from studio import server
        from studio.sim.firmware_store import FirmwareStore

        registered = {r["id"]: r for r in devices.list_devices()}
        desktop = {r["id"]: r for r in server._device_rows()}
        simulation = {r["id"]: r for r in FirmwareStore().list_catalog()}
        for rows in (registered, desktop, simulation):
            self.assertEqual(set(rows), set(self.targets))
        for did in self.targets:
            self.check_client_help(desktop[did])
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                cli.cmd_preview(SimpleNamespace(device=did, opt=[], minimum=None, maximum=None))
            preview = json.loads(output.getvalue())
            for field in ("identity", "capabilities"):
                for row in (desktop[did], simulation[did], preview):
                    self.assertEqual(row[field], registered[did][field], (did, field))
            self.assertEqual(simulation[did]["panel_style"], preview["capabilities"]["panel"], did)
        pro = simulation["ad200proii_mask"]
        self.assertTrue(pro["simulator_controls"]["supports_led_ctrl"])
        self.assertFalse(pro["capabilities"]["modeling_control"])
        self.assertNotIn("A04", desktop["xrs"]["capabilities"]["unverified"])

    def test_switch_dependencies_and_radio_isolation(self):
        for did in ("it32_wz", "v480s", "v100s", "x3c", "it30pros", "tt350s", "x3pros"):
            info = self.targets[did]
            defaults = common.normalize_options(info)
            axes = [k for k in ("touch_ui", "tx_gr_scroll", "native_ttl")
                    if k in defaults]
            for case in itertools.product((True, False), repeat=len(axes)):
                options = dict(zip(axes, case))
                cap = config.project(info, options)["capabilities"]
                other = config.project(info, dict(options, anti_replay=False))["capabilities"]
                self.assertEqual(cap["ttl_menu"], other["ttl_menu"])
                self.assertEqual(cap["presets"], other["presets"])
                if did == "it30pros":
                    self.assertEqual(cap["ttl_menu"]["tx"]["enabled"], options["native_ttl"])
                    self.assertTrue(cap["ttl_menu"]["rx"]["enabled"])
                if did == "v100s":
                    self.assertTrue(all(c["enabled"] for c in cap["ttl_menu"].values()))
                if did == "x3c":
                    self.assertEqual(cap["linear_tx"], options["native_ttl"])
                if did == "x3pros":
                    self.assertEqual(cap["ttl_menu"]["tx"]["enabled"],
                                     options["native_ttl"])
                if "led_mgr" in defaults:
                    lights = config.project(info, dict(options, led_mgr=True))["capabilities"]
                    self.assertTrue(lights["standalone_lights"])
                    self.assertIs(cap["standalone_lights"], defaults["led_mgr"])
                    off = config.project(info, dict(options, led_mgr=False))["capabilities"]
                    self.assertFalse(off["standalone_lights"])
                    for key in ("modeling_brightness", "modeling_cct", "ttl_menu", "presets"):
                        self.assertEqual(cap[key], lights[key], (did, key))

    def test_every_power_edit_is_local_and_idempotent(self):
        explicit = 0
        kept = 0
        for did, dev in self.targets.items():
            current = common.normalize_options(dev)
            if "tx_id" in current:
                current["tx_id"] = "2"
                kept += 1
            supported = any(o["id"] == "min_power" and "256" in common._enum_choices(o)
                            for o in dev.get("options", ()))
            explicit += supported
            for lo, hi in itertools.product(config.MINIMUM, config.MAXIMUM):
                for kw, field in (({"minimum": lo}, "power_min"), ({"maximum": hi}, "power_max")):
                    result = config.preview(dev, current, **kw)
                    self.assertTrue(all(config.DOMAIN[k] == field for k in result["patch"]))
                    self.assertEqual(config.preview(dev, result["after"], **kw)["changed"], {})
                    if kw.get("minimum") == "256":
                        self.assertEqual(result["patch"], {"min_power": "256"} if supported else {})
                both = config.preview(dev, current, minimum=lo, maximum=hi)
                for k, v in current.items():
                    if k not in config.POWER_FIELDS:
                        self.assertEqual(both["after"][k], v, (did, k))
                self.assertEqual(config.map_unified_options(dev, {"min_power": lo, "max_power": hi}),
                                 both["patch"])
        self.assertEqual(explicit, 17)
        self.assertGreaterEqual(kept, 58)

    def test_examples_and_invalid_inputs(self):
        for did, request, actual, status in (
            ("x3pros", "512", "512", "exact"), ("x3pros", "256", None, "unmapped"),
            ("x2ts", "stock", "256", "exact"), ("v860iiis", "512", "1024", "range"),
            ("ad200proii_mask", "4096", "8192", "range"), ("ad400", "8192", None, "unmapped"),
        ):
            result = config.power_axis(self.targets[did], "min_power", request)
            self.assertEqual((result["actual"], result["status"]), (actual, status), did)
        info = self.targets["x3pros"]
        self.assertEqual(config.map_unified_options(info, {"power_ext": False}),
                         {"min_power": "stock", "overdrive_level": "off"})
        self.assertEqual(config.map_unified_options(info, {"tx_id": "3"}), {"tx_id": "3"})
        for req in ({"min_power": "bad"}, {"max_power": "1.2"}, {"min_power": None},
                    {"power_ext": "false"}, {"tx_id": 9}):
            with self.assertRaises(common.PatchError):
                config.map_unified_options(info, req)

    def test_packaged_android(self):
        # No site-packages, inherited active content, or import from the checkout.
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp, "python")
            bundle.mkdir()
            shutil.copy2(mobile.DST / "mobile_studio_api.py", bundle)
            with patch.object(mobile, "DST", bundle):
                mobile.sync()
            source = """
import sys, json
sys.path.insert(0, sys.argv[1])
import mobile_studio_api as app
from flasher import auto_match, usb_transport
assert {v[0] for v in usb_transport.KNOWN_TARGETS.values()} == {'G1', 'G2', 'G3'}
assert not hasattr(usb_transport, 'open_device_transport')
try:
    with usb_transport.usb_step('probe'):
        raise AssertionError('Mobile Python must not perform USB transfers')
except usb_transport.TransportError:
    pass
rows = json.loads(app.list_devices_json())
for d in rows:
    assert auto_match.infer_catalog_protocol(d) == d['protocol'], d['id']
    result = json.loads(app.preview_options_json(d['id'], '{}'))
    assert result['saved'] == {} and result['states'] == d['option_states']
    assert result['capabilities'] == d['capabilities']
    if d['id'] in ('it32', 'it32r', 'it32_wz'):
        assert '本次构建：TTL 页第二行，中文机身显示「同步」' in result['summary']
        assert 'TX Link' not in result['summary']
        assert result['capabilities']['radio']['mode_link_entry'] == 'TTL 页 / TX Link'
    if d['id'].startswith(('x2t', 'xpro2')):
        led = next(o for o in d['options'] if o['id'] == 'led_mgr')
        assert all(word in led['description'] for word in ('LUMASYNC', 'L1–L4', 'BIND', '0%–100%', 'CCT', 'RGB'))
        assert 'LumaSync' in result['capabilities']['controls']['C10']['limitation']
    if d['id'] in ('x2tc', 'xpro2c'):
        path = 'C.Fn' if d['id'] == 'x2tc' else 'KEY'
        route = path + ' → TTL TX（机身字样）'
        assert route in result['usage']['native_ttl']
        opt = next(o for o in d['options'] if o['id'] == 'native_ttl')
        assert opt['label'] == 'TTL 发射' and route in opt['description']
    assert json.loads(app.preview_options_json(d['id'], json.dumps({'profile': result['profile']}))) == result
    for axis in ('min_power', 'max_power'):
        for val, case in d['power'][axis].items():
            patch = app.map_unified_power_json(d['id'], **{axis:val})
            assert json.loads(patch) == case['patch'], (d['id'], axis, val)
print(json.dumps(rows))
"""
            rows = json.loads(subprocess.check_output(
                [sys.executable, "-I", "-S", "-B", "-c", source, str(bundle)],
                env={**os.environ, "GODOX_DATA_DIR": tmp, "OPENFLASH_DATA_DIR": tmp}, cwd=tmp))
            self.assertCountEqual(self.targets, [r["id"] for r in rows])
            for row in rows:
                self.check_client_help(row)
                desk = config.presentation(config.project(self.targets[row["id"]]))
                for k in ("role", "kind", "identity", "capabilities", "power", "option_states", "summary"):
                    self.assertEqual(desk[k], row[k], (row["id"], k))
                for o, m in zip(desk["options"], row["options"], strict=True):
                    for k in ("id", "description", "default"):
                        self.assertEqual(o.get(k), m[k], (row["id"], k))


if __name__ == "__main__":
    unittest.main()
