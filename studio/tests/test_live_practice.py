"""Run with or without local pinned firmware. No physical device services."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "studio"), str(ROOT / "keypatch"), str(ROOT)]

from PIL import Image, ImageChops
import common
import feature_catalog as catalog
import guide
from devices import load
from sim import live
from sim.manager import SimError
from sim.panels import ScreenUnavailable, adapter
from sim.panels.base import Frame, LVGL, R
from sim.practice import Practice, Selection, Selections
from sim.tier1_ad200 import decode_segment_buffer
from sim.tier3_model import ProtocolModelNode


def config(model, paired=False, *, original=False, ar=False, **overrides):
    return dict(model=model, firmware="original" if original else "paired" if paired else "patched",
                channel=1, radioId=8, group="A", powers={"A": "1/16", "B": "1/32"}, ar=ar, **overrides)


def decode(data):
    image = Image.open(io.BytesIO(base64.b64decode(data, validate=True)))
    image.load()
    return image


def images_available():
    return all(Path(common.resolve_repo_path(load(name).DEVICE["image"])).is_file()
               for name in ("x3pros", "x2ts", "ad100", "ad200proii_mask"))


class Boundary(unittest.TestCase):
    def test_it32r_native_factory_dialog_uses_scene_deadlines(self):
        from sim.manager import StudioSimManager
        from unicorn import UC_HOOK_CODE

        name = "it32r"
        if not Path(common.resolve_repo_path(load(name).DEVICE["image"])).is_file():
            self.skipTest("Pinned iT32R Test5 image unavailable")
        sim = StudioSimManager()
        self.addCleanup(sim.close)
        for action in ("cancel", "apply"):
            with self.subTest(action=action):
                row = sim.add_node(dict(device_id=name, node_id="r", key_enabled=False,
                                        wireless_mode="ONCAM"))["node"]
                self.assertLess(row["tier"], 3)
                node = sim._get_node("r")
                try:
                    panel = node.native_display()
                    def tap(x, y=72):
                        return sim.node_action("r", "panel_input", dict(key="tap", x=x, y=y))
                    for _ in range(9):
                        tap(278)
                    self.assertEqual(panel.read(R + 0xB30), 9)
                    settings = panel.frame
                    tap(160)
                    dialog = panel.frame
                    self.assertNotEqual(dialog, settings)
                    self.assertEqual(panel.read(R + 0xBE2), 1)

                    # Pending ordinary shutter work and a prior local TCM
                    # sample make a factory call observable without any lamp.
                    state = R + 0x1FDB0
                    seed = b"\xA6" + bytes((91, 2, 3, 4, 2, 1, 7, 8, 9, 10, 11, 12, 80, 0, 0xA2, 0x99)) + b"\xB7"
                    panel.write(state - 1, seed)
                    factory = []
                    panel.uc.hook_add(UC_HOOK_CODE, lambda *_: factory.append(True),
                                      begin=0x0800D32C, end=0x0800D32C)
                    self.assertEqual(tap(85, 107)["frames"], [])  # Press before the native deadline.
                    self.assertEqual(factory, [])
                    self.assertEqual(bytes(panel.uc.mem_read(state - 1, len(seed))), seed)

                    for _ in range(12):
                        if not panel.read(R + 0xBE2):
                            break
                        node.native_display(refresh=True)
                    self.assertEqual(panel.read(R + 0xBE2), 0)
                    self.assertEqual(tap(85 if action == "apply" else 238, 107)["frames"], [])
                    if action == "cancel":
                        self.assertEqual(factory, [])
                        self.assertEqual(bytes(panel.uc.mem_read(state - 1, len(seed))), seed)
                    else:
                        self.assertEqual(factory, [True])
                        self.assertEqual(panel.read(state + 4, 2), 0)
                        self.assertEqual(panel.read(state + 12, 3), 0)
                        self.assertEqual((panel.read(state - 1), panel.read(state + 16)), (0xA6, 0xB7))
                finally:
                    sim.remove_node("r")

    def test_offline_patch_uses_only_the_declared_baseline(self):
        base, output = b"verified input", b"patched image"
        digest = hashlib.sha256(output).hexdigest()
        spec = dict(base_kind="baseline", base_name="v100n.bin", base_size=len(base),
                    base_sha256=hashlib.sha256(base).hexdigest())
        row = guide.target("v100n")
        entry = dict(id=row["id"], generation=row["generation"], input_version=row["version"],
                     mount=row["mount"], sha256=digest, size=len(output), patch=spec)
        with (tempfile.TemporaryDirectory() as tmp,
              patch.dict(os.environ, {"LUMAFLASH_BASELINES": tmp, "LUMAFLASH_CACHE_DIR": tmp}),
              patch.object(guide, "pack_path", return_value=Path(__file__)),
              patch.object(guide, "_bundle", return_value=(b"", {"version": "26.12.28.5", "targets": [entry]})),
              patch.object(guide, "_offline", return_value=(SimpleNamespace(raw_bytes=output), "test")) as apply,
              patch.object(guide.online, "download") as fetch):
            path = Path(tmp) / spec["base_name"]
            for data in (None, bytes(len(base))):
                if data is not None:
                    path.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "已核验输入"):
                    guide.practice_selection("v100n", "patched", download=False)
            apply.assert_not_called()
            path.write_bytes(base)
            selected = guide.practice_selection("v100n", "patched", download=False)
            self.assertEqual(selected.image, output)
            self.assertEqual(selected.release, "26.12.28.5")
            (Path(tmp) / (digest + ".fw")).write_bytes(output)
            self.assertEqual(guide.practice_selection("v100n", "patched", download=False), selected)
            apply.assert_called_once_with(guide.target("v100n"), base)
            fetch.assert_not_called()

    def test_pinned_radio_never_claims_link_or_independent_ad100ii_ar(self):
        files = Selections()
        self.addCleanup(files.close)
        sim = Practice(files, guide.PROFILE)
        self.addCleanup(sim.close)
        # A failed display CPU must not grant the fallback model features
        # missing from the exact firmware selected by the user.
        with patch("sim.practice.Tier2UnicornNode", side_effect=RuntimeError):
            for slot, model in (("tx0", "x2ts"), ("rx0", "ad100proii"), ("tx1", "x2ts")):
                release = None if slot == "tx1" else "26.12.28.5"
                sim.images[slot] = Selection(model, "patched", b"fixture", "0" * 64, release)
                sim.add_node(dict(node_id=slot, device_id=model, anti_replay=True))
        old, rx, new = (sim._get_node(slot) for slot in ("tx0", "rx0", "tx1"))
        self.assertNotIn("set_mode_link", old.supported_actions())
        self.assertIn("set_mode_link", new.supported_actions())
        self.assertTrue(rx.key_enabled)
        self.assertFalse(rx.is_anti_replay_active())
        self.assertFalse(rx.build_caps["radio"]["mode_link_rx"])
        self.assertFalse(rx.build_caps["radio"]["ar_selectable"])
        self.assertNotIn("A13", rx.build_caps["controls"])
        with self.assertRaises(ValueError):
            old.configure({"mode_link": True})
        with self.assertRaises(ValueError):
            rx.configure({"anti_replay": True})

    def test_rgb565_and_all_com4_bits(self):
        frame = Frame(3, 1, "RGB565", bytes.fromhex("00f8e0071f00"))
        image = Image.open(io.BytesIO(frame.png()))
        self.assertEqual([image.getpixel((x, 0)) for x in range(3)], [(255,0,0),(0,255,0),(0,0,255)])
        for i in range(128):
            bits = (1 << i).to_bytes(16, "little")
            seg = Frame(32, 4, "COM4", bits).image()
            actual = [[int(bool(seg.getpixel((x,y)))) for x in range(32)] for y in range(4)]
            self.assertEqual(actual, decode_segment_buffer(bits)["matrix_4x32"])

    def test_live_partial_refresh_uses_real_thumb_writes(self):
        # The test ROM copies a halfword into a DMA tile before jumping to
        # the display driver. The same buffer is reused by all three transfers.
        model = ProtocolModelNode("probe", "ad100", Practice(Selections(), guide.PROFILE).store)
        base = model.store.get_module("ad100").DEVICE["base"]
        code = bytearray(0x200)
        struct.pack_into("<I", code, 0, R + 0x4000)
        # strh r3, [r2] / bx lr, followed by a board-level flush trampoline
        code[32:38] = bytes.fromhex("138070477047")
        panel = LVGL(model, bytes(code))
        display, driver, timer, tile, area, ack = (R + x for x in (0, 64, 144, 208, 240, 320))
        panel.write(display, struct.pack("<II",driver,timer))
        panel.write(driver, struct.pack("<hh",3,1))
        panel.write(driver + 12, ack, 4)
        panel.write(driver + 20, base + 37, 4)
        panel.write(timer + 8, base + 35, 4)
        panel.display(display)
        for x, value in ((0,0xF800),(2,0x1F),(1,0x7E0)):
            panel.write(ack + 16, 1)
            panel.write(area, struct.pack("<4h",x,0,x,0))
            panel.call(base + 32, driver, area, tile, value)
            panel.call(base + 36, driver, area, tile)
            self.assertEqual(panel.read(ack + 16), 0)
        self.assertEqual(panel.capture().data, bytes.fromhex("00f8e0071f00"))
        self.assertEqual(panel.transfers, 3)
        panel.close()

    def test_practice_offers_declared_ttl_build_switches(self):
        # All X3 mounts expose the same build flag; the old Canon input is read only.
        # Check every panel dependency, independent of whether the default enables it.
        for model in catalog.ALL:
            for role, required in catalog.ttl_controls(model).items():
                with self.subTest(model=model, role=role):
                    self.assertLessEqual(set(required), live.BUILD_OPTIONS)
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)
        with patch.object(guide, "practice_selection", side_effect=ValueError("仅使用协议模拟")):
            for model in ("x3c", "x3s"):
                node = desk.exchange(dict(op="attach", node="tx1", config=config(model)))["node"]
                offered = {spec["id"] for spec in node["buildOptions"]}
                self.assertIn("native_ttl", offered, model)
                self.assertNotIn("canon_ttl", offered, model)

    def test_practice_reports_direct_modeling_color_availability(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)
        with patch.object(guide, "practice_selection", side_effect=ValueError("仅使用协议模拟")):
            for name, model, mode, direct, menu in (
                ("rx1", "ad300", "original", True, False),
                ("rx1", "ad300", "patched", True, False),
                ("rx1", "ad100proii", "patched", False, False),
                ("rx1", "v100s", "original", False, False),
                ("tx1", "x2ts", "patched", False, True),
                ("tx1", "x3pros", "patched", True, False),
            ):
                with self.subTest(model=model, mode=mode):
                    row = desk.exchange(dict(op="attach", node=name,
                                             config=config(model, original=mode == "original")))["node"]
                    self.assertIs(row["directModelingCct"], direct)
                    self.assertEqual("preview_head" in row["actions"], menu)
                    base = dict(op="action", node=name, generation=row["generation"])
                    if direct:
                        report = desk.exchange(dict(base, action="led_control", params={"cct": 4500}))
                        self.assertEqual(report["node"]["led_cct"], 4500)
                        self.assertTrue(report["node"]["directModelingCct"])
                    elif "led_control" in row["actions"]:
                        with self.assertRaisesRegex(SimError, "当前角色.*调色"):
                            desk.exchange(dict(base, action="led_control", params={"cct": 4500}))
                    elif menu:
                        report = desk.exchange(dict(base, action="preview_head",
                                                    params={"group": "A", "field": "cct", "value": 4500}))
                        self.assertFalse(report["node"]["directModelingCct"])

            row = desk.exchange(dict(op="attach", node="rx1", config=config("v100s")))["node"]
            self.assertFalse(row["directModelingCct"])
            turned = desk.exchange(dict(op="configure", node="rx1", generation=row["generation"],
                                        params={"wireless_mode": "TX"}))["node"]
            self.assertTrue(turned["directModelingCct"])

    def test_practice_color_ranges_match_editor_limits(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)

        def attach(model, node="rx1"):
            return desk.exchange(dict(op="attach", node=node, config=config(model)))["node"]

        def action(name, row, value, **fields):
            field = "cct" if name == "led_control" else "value"
            return desk.exchange(dict(op="action", node=row["node"], generation=row["generation"],
                                      action=name, params={field: value, **fields}))

        def limits(low, high, step):
            return dict(min=low, max=high, step=step)

        with patch.object(guide, "practice_selection", side_effect=ValueError("仅使用协议模拟")):
            for model, node, expected, cases in (
                ("ad300", "rx1", limits(3000, 6000, 500), ((2300, 3000), (5700, 5500), (5750, 6000), (6200, 6000))),
                ("ad200proii_mask", "rx1", limits(2800, 6000, 100), ((2600, 2800), (5375, 5400), (8500, 6000))),
                ("v100s", "tx1", limits(1800, 10000, 100), ((1800, 1800), (8000, 8000), (10100, 10000))),
                ("x3pros", "tx1", limits(1800, 10000, 100), ((1800, 1800), (10000, 10000))),
            ):
                with self.subTest(model=model):
                    row = attach(model, node)
                    ranges = {"direct": expected}
                    if model == "x3pros":
                        ranges["light"] = limits(1800, 10000, 100)
                    self.assertEqual(row["modelingCctRanges"], ranges)
                    for requested, result in cases:
                        response = action("led_control", row, requested)
                        self.assertEqual(response["node"]["led_cct"], result, requested)

            self.assertEqual(attach("ad100proii")["modelingCctRanges"], {})
            row = attach("x2ts", "tx1")
            self.assertEqual(row["modelingCctRanges"], {"head": limits(1800, 10000, 100)})
            # Change a virtual build only; no firmware needs generating.
            desk.sim._get_node("tx1").configure({"options": {"led_mgr": True}})
            row = desk.describe("tx1")
            self.assertEqual(row["modelingCctRanges"], {
                "head": limits(1800, 10000, 100), "light": limits(1800, 10000, 100),
            })
            for entry in ("head", "light"):
                for invalid in (1700, 2850, 10100):
                    with self.assertRaisesRegex(SimError, "色温超出本页"):
                        action("preview_" + entry, row, invalid, group="A", field="cct")
                for valid in (1800, 2800, 2900, 6500, 10000):
                    action("preview_" + entry, row, valid, group="A", field="cct")

    def test_practice_brightness_ranges_follow_the_action(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)

        def attach(name, model):
            return desk.exchange(dict(op="attach", node=name, config=config(model)))["node"]

        def action(row, name, **params):
            return desk.exchange(dict(op="action", node=row["node"], generation=row["generation"],
                                      action=name, params=params))

        def limits(low):
            return dict(min=low, max=100, step=1)

        with patch.object(guide, "practice_selection", side_effect=ValueError("仅使用协议模拟")):
            row = attach("rx1", "ad300")
            self.assertEqual(row["modelingDimRanges"], {"direct": limits(0)})
            action(row, "led_control", dim=50)
            dark = action(row, "led_control", dim=0)["result"]
            self.assertEqual((dark["led_dim"], dark["led_saved_dim"]), (0, 50))

            row = attach("tx1", "x2ts")
            self.assertEqual(row["modelingDimRanges"], {"head": limits(10)})
            self.assertEqual(row["modelingHeadGroups"], list("ABCDEF"))
            self.assertIn("0", row["groups"])
            node = desk.sim._get_node("tx1")
            node.configure({"options": {"led_mgr": True}})
            row = desk.describe("tx1")
            self.assertEqual(row["modelingDimRanges"], {"head": limits(10), "light": limits(1)})
            self.assertEqual(row["modelingHeadGroups"], list("ABCDEF"))
            with self.assertRaisesRegex(SimError, "组号不在当前造型灯组页"):
                action(row, "preview_head", group="0", field="dim", value=25)
            separate = action(row, "preview_light", group="0", field="dim", value=25)
            self.assertFalse(separate["frames"])
            self.assertEqual(separate["result"]["preview"]["group"], "0")
            action(row, "cancel_light")
            # Read the existing bank's limits rather than redefining them in the browser.
            node.panel_lamp_bank = 3
            self.assertEqual(desk.describe("tx1")["modelingHeadGroups"], list("ABC"))
            node.panel_lamp_bank = 16
            self.assertEqual(desk.describe("tx1")["modelingHeadGroups"], list("ABCDEF0123456789"))
            node.panel_lamp_bank = 6
            for entry, low in (("head", 10), ("light", 1)):
                for invalid in (low - 1, 101, 10.5):
                    with self.subTest(entry=entry, value=invalid), self.assertRaises(SimError):
                        action(row, "preview_" + entry, group="A", field="dim", value=invalid)
                for valid in (low, 100):
                    with self.subTest(entry=entry, value=valid):
                        preview = action(row, "preview_" + entry, group="A", field="dim", value=valid)
                        self.assertFalse(preview["frames"])
                        key = "head_preview" if entry == "head" else "preview"
                        self.assertEqual(preview["result"][key]["value"], valid)

    def test_ad200proii_live_dial_preserves_both_full_power_steps(self):
        from sim.manager import StudioSimManager

        name = "ad200proii_mask"
        mod = load(name)
        if not Path(common.resolve_repo_path(mod.DEVICE["image"])).is_file():
            self.skipTest("Pinned AD200 Pro II V1.05 image unavailable")
        sim = StudioSimManager()
        self.addCleanup(sim.close)

        def panel(key):
            result = sim.node_action("lamp", "panel_input", {"key": key})
            self.assertEqual(result["frames"], [])
            return result["node"]["power"]

        for mode in ("original", "patched"):
            with self.subTest(firmware=mode):
                enhanced = mode == "patched"
                row = sim.add_node(dict(device_id=name, node_id="lamp", firmware_mode=mode,
                                        mode="M", power="1/1", key_enabled=False))["node"]
                self.assertLess(row["tier"], 3)
                node = sim._get_node("lamp")
                try:
                    display = node.native_display()
                    before = display.frame
                    self.assertEqual(panel("right"), "1.1/1" if enhanced else "1/1")
                    node.native_display(refresh=True)
                    self.assertEqual(display.read(mod.RAM_M_POWER), 0)
                    self.assertEqual(display.read(mod.OD11_FLAG_ADDR), int(enhanced))
                    if enhanced:
                        self.assertNotEqual(display.frame, before)
                        self.assertEqual(panel("right"), "1.1/1")
                        self.assertEqual(panel("left"), "1/1")
                        sim.update_node_config("lamp", {"power": "1.1/1"})
                        node.native_display(refresh=True)
                        self.assertEqual((display.read(mod.RAM_M_POWER), display.read(mod.OD11_FLAG_ADDR)), (0, 1))
                        self.assertEqual(panel("left"), "1/1")
                    self.assertEqual(panel("left"), "1/2+0.9")
                finally:
                    sim.remove_node("lamp")

    def test_ad200proii_live_dial_respects_configured_head_bounds(self):
        from sim.manager import StudioSimManager

        name = "ad200proii_mask"
        mod = load(name)
        if not Path(common.resolve_repo_path(mod.DEVICE["image"])).is_file():
            self.skipTest("Pinned AD200 Pro II V1.05 image unavailable")
        sim = StudioSimManager()
        self.addCleanup(sim.close)
        row = sim.add_node(dict(device_id=name, node_id="lamp", firmware_mode="patched",
                                mode="M", power="1/1", max_power="1/1", key_enabled=False))["node"]
        self.assertLess(row["tier"], 3)
        node = sim._get_node("lamp")
        display = node.native_display()

        def turn(key, expected, *, repeat=1):
            result = sim.node_action("lamp", "panel_input", {"key": key, "repeat": repeat})
            self.assertEqual(result["frames"], [])
            self.assertIs(display, node.native_display())
            self.assertEqual(result["screen"]["pixelHash"], display.frame.digest)
            self.assertEqual(result["node"]["power"], expected)
            return result["node"]

        def configure(**settings):
            return sim.update_node_config("lamp", settings)["node"]

        ceiling = display.frame
        self.assertEqual(turn("right", "1/1", repeat=3)["max_power"], "1/1")
        self.assertEqual(display.read(mod.OD11_FLAG_ADDR), 0)
        self.assertEqual(display.frame, ceiling)
        self.assertEqual(configure(power="1.1/1")["power"], "1/1")

        self.assertEqual(configure(max_power="1/2", min_power="1/8")["power"], "1/2")
        self.assertEqual(turn("right", "1/2")["max_power"], "1/2")
        configure(power="1/8")
        self.assertEqual(turn("left", "1/8")["min_power"], "1/8")
        self.assertEqual(display.read(mod.RAM_M_POWER), 30)

        configure(max_power="1.1/1", power="1/1")
        turn("right", "1.1/1")
        self.assertEqual(display.read(mod.OD11_FLAG_ADDR), 1)
        self.assertEqual(configure(max_power="1/1")["power"], "1/1")
        # No intervening screen refresh: one left click must leave 1/1,
        # not merely consume the previous 1.1/1 flag from the display CPU.
        turn("left", "1/2+0.9")
        self.assertEqual(display.read(mod.OD11_FLAG_ADDR), 0)

    def test_enhanced_starting_power_choices_follow_the_receiver(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)
        with patch.object(guide, "practice_selection", side_effect=ValueError("仅使用协议模拟")):
            for model, node, original, expected_low in (
                ("ad200proii_mask", "rx1", False, "1/1024"),
                ("ad100proii", "rx1", False, "1/1024"),
                ("ad100proii", "rx1", True, None),
                ("x1rs", "rx1", False, None),
                ("x2ts", "tx1", False, None),
            ):
                with self.subTest(model=model, original=original):
                    row = desk.exchange(dict(op="attach", node=node, config=config(model, original=original)))["node"]
                    if expected_low is None:
                        self.assertNotIn("localPowerChoices", row)
                        continue
                    self.assertEqual(row["localPowerChoices"][0], expected_low)
                    self.assertEqual(row["localPowerChoices"][-1], "1/1")
                    self.assertNotIn("1.1/1", row["localPowerChoices"])
                    for setting in row["localPowerChoices"]:
                        reply = desk.exchange(dict(op="configure", node=node, generation=row["generation"],
                                                   params={"power": setting}))
                        self.assertEqual(reply["node"]["power"], setting)

            # Recompute the choices from a smaller virtual build limit, rather than from its name.
            desk.exchange(dict(op="attach", node="rx1", config=config("ad100proii")))
            desk.sim._get_node("rx1").configure({"options": {"min_power": "256"}})
            choices = desk.describe("rx1")["localPowerChoices"]
            self.assertEqual(choices[0], "1/256")
            self.assertNotIn("1/512", choices)
            self.assertNotIn("1/1024", choices)

    def test_four_studio_heads_offer_verified_original_power_rails(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)
        stock_stops = [f"1/{1 << exponent}" for exponent in range(9, -1, -1)]
        with patch.object(guide, "practice_selection", side_effect=ValueError("仅使用协议模拟")):
            for model in ("ad300proii", "ad400proii", "ad600proii", "ad600bmii"):
                with self.subTest(model=model):
                    stock = desk.exchange(dict(op="attach", node="rx1", config={
                        **config(model, original=True), "localPower": "1/1024",
                    }))["node"]
                    self.assertEqual((stock["min_power"], stock["max_power"], stock["power"]),
                                     ("1/512", "1/1", "1/512"))
                    self.assertEqual(stock["localPowerChoices"], stock_stops)
                    self.assertEqual(stock["stockLocalPowerChoices"], stock_stops)
                    for requested, accepted in (("1/256", "1/256"), ("1.1/1", "1/1"), ("1/1024", "1/512")):
                        reply = desk.exchange(dict(op="configure", node="rx1", generation=stock["generation"],
                                                   params={"power": requested}))
                        self.assertEqual(reply["node"]["power"], accepted)
                    enhanced = desk.exchange(dict(op="attach", node="rx1", config={
                        **config(model), "localPower": "1.1/1",
                    }))["node"]
                    self.assertEqual((enhanced["min_power"], enhanced["max_power"], enhanced["power"]),
                                     ("1/1024", "1.1/1", "1.1/1"))
                    self.assertEqual(enhanced["localPowerChoices"], ["1/1024", *stock_stops])
                    self.assertEqual(enhanced["stockLocalPowerChoices"], stock_stops)

    def test_practice_multi_limits_match_preferences_and_shutter(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)

        with patch.object(guide, "practice_selection", side_effect=ValueError("仅使用协议模拟")):
            for model in ("x3pros", "x2ts", "v100s", "tt350s"):
                with self.subTest(model=model):
                    row = desk.exchange(dict(op="attach", node="tx0", config=config(model)))["node"]

                    def command(op, **kw):
                        return desk.exchange(dict(op=op, node="tx0", generation=row["generation"], **kw))

                    limits = {"multi_times": {"min": 1, "max": 40, "step": 1},
                              "multi_hz": {"min": 1, "max": 100, "step": 1}}
                    self.assertEqual(row["multiSettings"], limits)
                    for count, hz, expected in ((0, 0, (0,)), (40, 100, tuple(range(0, 400000, 10000))),
                                                (100, 199, tuple(range(0, 400000, 10000)))):
                        saved = command("configure", params={"multi_times": count, "multi_hz": hz})["node"]
                        self.assertEqual((saved["multi_times"], saved["multi_hz"]), (len(expected), 1 if count == 0 else 100))
                        reply = command("action", action="multi_fire")["result"]
                        self.assertEqual(tuple(reply["remote_pulses_us"]), expected)

    def test_practice_zoom_tracks_model_group_and_storage(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)

        with patch.object(guide, "practice_selection", side_effect=ValueError("仅使用协议模拟")):
            for model, groups, absent, mode in (
                ("v480s", "ABCD", "E", "stored"),
                ("tt350s", "ABC", "D", "single"),
                ("it32_wz", "ABC", "D", "temporary"),
            ):
                with self.subTest(model=model):
                    row = desk.exchange(dict(op="attach", node="tx0", config=config(model)))["node"]
                    self.assertEqual(row["zoomControls"], dict(groups=list(groups), stops=catalog.ZOOM_STOPS,
                                                              mode=mode, lens=0,
                                                              values={} if mode == "single" else dict.fromkeys(groups, 0)))

                    def zoom(group, mm):
                        return desk.exchange(dict(op="action", action="set_zoom", node="tx0",
                                                  generation=row["generation"], params={"group": group, "zoom_mm": mm}))

                    with self.assertRaisesRegex(SimError, "组"):
                        zoom(absent, 105)
                    result = zoom("A", 105)
                    self.assertEqual(result["result"]["zoom_mm"], 105)
                    self.assertEqual(result["node"]["groups"]["A"]["zoom"], 105 if mode == "stored" else 0)
                    self.assertEqual(result["node"]["zoomControls"]["values"].get("A"), None if mode == "single" else 105)
                    if mode == "temporary":
                        command = dict(node="tx0", generation=row["generation"])
                        desk.exchange(dict(**command, op="configure", params={"zoom_mm": 35}))
                        reply = desk.exchange(dict(**command, op="action", action="shutter_fire"))
                        self.assertIn("A90AB269", [f["payload_hex"] for f in reply["frames"]])
                        self.assertEqual(reply["node"]["zoomControls"]["lens"], 35)
                    reset = zoom("A", 0)["node"]
                    self.assertEqual(reset["groups"]["A"]["zoom"], 0)
                    self.assertEqual(reset["zoomControls"]["values"].get("A"), None if mode == "single" else 0)
            row = desk.exchange(dict(op="attach", node="rx1", config=config("v480s")))["node"]
            self.assertNotIn("zoomControls", row)

    def test_no_model_png_or_silent_image_swap(self):
        files = Selections()
        sim = Practice(files, guide.PROFILE)
        sim.add_node(dict(device_id="x3pros", node_id="tx0", wireless_mode="TX"))
        with self.assertRaises(ScreenUnavailable):
            sim._get_node("tx0").get_screen("png")
        token = files.remember(Selection("ad100", "original", b"x", "0" * 64))
        with self.assertRaises(ValueError):
            sim.bind("lamp", dict(imageToken=token), dict(device_id="ad200", firmware_mode="original"))
        sim.close()

    def test_missing_image_provenance_and_tab_isolation(self):
        files = Selections()
        self.addCleanup(files.close)
        a, b = [live.exchange(files, dict(op="begin"))["session"] for _ in range(2)]
        with patch.object(guide, "practice_selection", side_effect=ValueError("没有匹配的底包。")):
            record = live.exchange(files, dict(session=a, op="attach", node="tx0", config=config("x3pros")))["node"]
            self.assertEqual((record["execution"], record["reason"]), ("model", "没有匹配的底包。"))
            self.assertNotIn("screen", record)
            with self.assertRaises(SimError):
                live.exchange(files, dict(session=b, op="frame", node="tx0", generation=record["generation"]))
            live.exchange(files, dict(session=a, op="attach", node="tx0", config=config("x2ts")))
            with self.assertRaisesRegex(ValueError, "替换"):
                live.exchange(files, dict(session=a, op="frame", node="tx0", generation=record["generation"]))
        live.exchange(files, dict(session=a, op="end"))
        with self.assertRaises(ValueError):
            live.exchange(files, dict(session=a, op="log"))

    def test_empty_desk_stays_offline_except_for_one_explicit_attachment(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)
        with (tempfile.TemporaryDirectory() as tmp,
              patch.dict(os.environ, {"LUMAFLASH_CACHE_DIR": tmp, "LUMAFLASH_BASELINES": tmp}),
              patch("fw_fetcher.REPO", tmp),
              patch.object(guide, "practice_selection", wraps=guide.practice_selection) as resolve,
              patch("fw_fetcher._download_to_temp", side_effect=OSError("disabled")) as vendor,
              patch("fw_fetcher.download_public_input", side_effect=OSError("disabled")) as shared,
              patch.object(guide.online, "download", side_effect=OSError("disabled")) as asset):
            def add(node, model, **kw):
                return desk.exchange(dict(op="attach", node=node, config=config(model, **kw)))["node"]

            tx = add("tx1", "x3pros")
            rx = add("rx2", "ad200proii_mask")
            add("rx3", "ad100")
            self.assertEqual([c.kwargs["download"] for c in resolve.call_args_list], [False] * 3)
            for fetch in (vendor, shared, asset):
                fetch.assert_not_called()
            for invalid in ("false", 1, {}, None):
                with self.subTest(value=invalid), self.assertRaises(ValueError):
                    add("rx2", "ad200proii_mask", download=invalid)
            self.assertEqual(resolve.call_count, 3)
            with self.assertRaisesRegex(ValueError, "未能获取"):
                add("rx2", "ad200proii_mask", download=True)
            self.assertTrue(resolve.call_args.kwargs["download"])
            self.assertEqual(desk.serial["rx2"], rx["generation"])
            add("rx3", "ad100", original=True)
            self.assertFalse(resolve.call_args.kwargs["download"])
            report = desk.exchange(dict(op="action", node="tx1", generation=tx["generation"],
                                        action="shutter_fire"))
            self.assertEqual(report["result"]["flashes"]["rx2"], 1)

    def test_screen_retry_cannot_clear_activity_or_download_for_unsupported_panels(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)
        with patch.object(guide, "practice_selection", side_effect=ValueError("缺少本地文件")) as resolve:
            for model in ("p2400", "ad100"):
                with self.subTest(model=model):
                    cfg = config(model)
                    n = desk.exchange(dict(op="attach", node="rx0", config=cfg))["node"]
                    ref = dict(node="rx0", generation=n["generation"])
                    self.assertEqual(bool(n["display_limit"]), model == "p2400")
                    if model == "p2400":
                        self.assertIn("外部图集", n["reason"])
                        self.assertEqual(desk.sim._get_node("rx0").snapshot()["display_limit"], n["reason"])
                    desk.exchange(dict(op="action", action="test_flash", **ref))
                    calls = resolve.call_count
                    for download in (True, False):
                        with self.assertRaises(ValueError):
                            desk.exchange(dict(op="reload", config={**cfg, "download": download}, **ref))
                    if model == "p2400":
                        self.assertEqual(resolve.call_count, calls)
                    unchanged = desk.exchange(dict(op="frame", **ref))["node"]
                    self.assertEqual(unchanged["flash_count"], 1)
                    self.assertEqual(unchanged["generation"], n["generation"])

    def test_rejected_profile_edit_preserves_node_and_does_not_echo_key(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)
        with patch.object(guide, "practice_selection", side_effect=ValueError("离线")):
            cfg = config("ad100")
            n = desk.exchange(dict(op="attach", node="rx0", config=cfg))["node"]
            ref = dict(node="rx0", generation=n["generation"])
            desk.exchange(dict(op="action", action="test_flash", **ref))
            for key in ("ZZZZ", "0000"):
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "配对密钥") as caught:
                    desk.exchange(dict(op="attach", node="rx0", config={**cfg, "pairKey": key}))
                self.assertNotIn(key, str(caught.exception))
                self.assertEqual(desk.exchange(dict(op="frame", **ref))["node"]["flash_count"], 1)

    def test_power_cycle_isolates_a_receiver_from_radio_and_queued_input(self):
        files = Selections()
        self.addCleanup(files.close)
        desk = live.Desk(files)
        self.addCleanup(desk.close)
        with patch.object(guide, "practice_selection", side_effect=ValueError("没有底包")):
            tx = desk.exchange(dict(op="attach", node="tx0", config=config("x3pros")))["node"]
            rx = desk.exchange(dict(op="attach", node="rx0", config={**config("ad100"), "group": "B"}))["node"]
            second = desk.exchange(dict(op="attach", node="rx1", config=config("ad200")))["node"]

        def operate(device, op, **kw):
            return desk.exchange(dict(node=device["node"], generation=device["generation"], op=op, **kw))

        with self.assertRaises(ValueError):
            operate(rx, "power", on=1)
        off = operate(rx, "power", on=False)["node"]
        self.assertFalse(off["powered"])
        self.assertEqual(off["displayExecution"], "off")
        self.assertNotIn("screen", off)
        self.assertEqual(off["actions"], [])
        for op in ("frame", "input", "configure", "action", "replay"):
            with self.subTest(op=op), self.assertRaisesRegex(ValueError, "关机"):
                operate(off, op)
        with self.assertRaisesRegex(ValueError, "替换"):
            operate(rx, "input", input={"key": "right"})
        for fn in (lambda: desk.sim.node_action("rx0", "test_flash"),
                   lambda: desk.sim.update_node_config("rx0", {"group": "C"}),
                   lambda: desk.sim.node_screen("rx0"),
                   lambda: desk.sim.node_mcu("rx0", "step")):
            with self.assertRaisesRegex(SimError, "关机"):
                fn()
        result = operate(tx, "action", action="shutter_fire")
        self.assertEqual(result["result"]["flashes"], {"tx0": 0, "rx0": 0, "rx1": 1})
        self.assertEqual(result["nodes"]["rx0"]["rx_count"], rx["rx_count"])
        enabled = operate(off, "power", on=True)["node"]
        self.assertTrue(enabled["powered"])
        self.assertEqual((enabled["group"], enabled["rf_id"], enabled["channel"]), ("B", 8, 1))
        self.assertGreater(enabled["generation"], off["generation"])
        local = operate(enabled, "action", action="test_flash")
        self.assertEqual(local["frames"], [])
        self.assertEqual(local["result"]["flashes"], {"tx0": 0, "rx0": 1, "rx1": 0})
        remote = operate(tx, "action", action="shutter_fire")
        self.assertEqual(remote["result"]["flashes"], {"tx0": 0, "rx0": 1, "rx1": 1})
        disabled = operate(tx, "power", on=False)["node"]
        with self.assertRaisesRegex(ValueError, "关机"):
            operate(disabled, "action", action="shutter_fire")
        self.assertEqual(operate(second, "action", action="test_flash")["result"]["flashes"]["rx1"], 1)

    def test_detent_batch_is_bounded_and_only_accepts_rotation(self):
        import threading
        from unittest.mock import Mock
        from sim.panels import capture

        screen = Mock(frame=True)
        node = SimpleNamespace(_display=screen, _display_fault=None, _display_changes=set(), _lock=threading.RLock())
        capture(node, {"key": "right", "repeat": 6})
        self.assertEqual(screen.apply.call_count, 6)
        for key, repeat in [("left", True), ("left", 0), ("right", 7), ("left", 1.1), ("press", 2)]:
            with self.subTest(key=key, repeat=repeat), self.assertRaises(ValueError):
                capture(node, {"key": key, "repeat": repeat})
        self.assertEqual(screen.apply.call_count, 6)

    def test_registered_panel_coverage_is_explicit(self):
        models = guide.models()
        self.assertEqual(len(models), 129)
        self.assertEqual(models["x3pros"]["panelGroups"], "ABCDEF0123456789")
        self.assertEqual(models["x3s"]["panelGroups"], "ABCDEF123")
        for name in models:
            if name == "p2400":
                with self.assertRaisesRegex(ScreenUnavailable, "外部图集"):
                    adapter(name)
            else:
                self.assertTrue(adapter(name).source)


@unittest.skipUnless(images_available(), "Local verified firmware required")
class LiveImages(unittest.TestCase):
    def setUp(self):
        self.files = Selections()
        self.desk = live.Desk(self.files)
        self.addCleanup(self.desk.close)
        self.addCleanup(self.files.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"LUMAFLASH_CACHE_DIR": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def attach(self, name, model, **kwargs):
        return self.desk.exchange(dict(op="attach", node=name, config=config(model, **kwargs)))["node"]

    def run_op(self, name, op, **kw):
        return self.desk.exchange(dict(op=op, node=name, generation=self.desk.serial[name], **kw))

    def touch(self, key, x=0, y=0, x2=0, y2=0, name="tx0"):
        return self.run_op(name, "input", input=dict(key=key,x=x,y=y,x2=x2,y2=y2))["node"]

    def test_lumasync_menu_keeps_flash_rows(self):
        for model in sorted(catalog.BUTTON_MODULE):
            with self.subTest(model=model):
                if not Path(common.resolve_repo_path(load(model).DEVICE["image"])).is_file():
                    self.skipTest(f"Missing pinned input for {model}")
                # Force the current build even if an older library is installed.
                node = self.attach("tx0", model, options={"led_mgr": False})
                self.assertEqual(node["displayExecution"], "firmware")
                groups = node["groups"]

                def press(key):
                    reply = self.run_op("tx0", "input", input={"key": key})
                    self.assertFalse(reply.get("frames"))
                    self.assertEqual(reply["node"]["groups"], groups)
                    return reply["node"]["pixelHash"]

                press("menu")
                # One step back wraps to MODE LINK. The nine preceding rows
                # belong to LumaSync on both small and large button displays.
                for _ in range(10):
                    off = press("left")
                press("press")
                press("right")
                enabled = press("press")
                self.assertNotEqual(off, enabled)
                press("right")
                press("right")
                press("press")
                press("right")
                press("press")
                press("right")
                zero = press("press")
                self.assertNotEqual(press("right"), zero)
                self.assertEqual(press("left"), zero)

    def test_x2t_original_studio_power_ceiling_follows_native_dial(self):
        for model in sorted(catalog.X2T):
            with self.subTest(model=model):
                def attach(sender, bank, *, original):
                    cfg = {**config(model, original=original), "powers": bank}
                    return self.desk.exchange(dict(op="attach", node=sender, config=cfg))["node"]

                name = "tx0"
                levels = {"A": "1.1/1", "B": "1/16", "C": "1/128"}
                before = attach(name, levels, original=True)
                def group_levels(row):
                    return {g: row["groups"][g]["power"] for g in levels}
                def input_key(key):
                    reply = self.run_op(name, "input", input={"key": key})
                    self.assertFalse(reply.get("frames"))
                    return reply["node"]

                self.assertEqual(before["displayExecution"], "firmware")
                self.assertEqual(before["max_power"], "1/1")
                expected = {**levels, "A": "1/1"}
                self.assertEqual(group_levels(before), expected)
                high = input_key("A")
                blocked = input_key("right")
                self.assertEqual(blocked["pixelHash"], high["pixelHash"])
                self.assertEqual(group_levels(blocked), expected)
                decreased = input_key("left")
                self.assertEqual(group_levels(decreased), {**expected, "A": "1/2+0.9"})
                self.assertNotEqual(decreased["pixelHash"], high["pixelHash"])
                self.assertEqual(input_key("right")["pixelHash"], high["pixelHash"])

                with self.assertRaisesRegex(ValueError, "手动功率超过"):
                    self.run_op(name, "configure", params={"groups_state": {"A": {"power": "1.1/1"}}})
                unchanged = self.run_op(name, "frame")["node"]
                self.assertEqual(unchanged["pixelHash"], high["pixelHash"])
                self.assertEqual(group_levels(unchanged), expected)
                legal = self.run_op(name, "configure", params={"groups_state": {"A": {"power": "1/64"}}})["node"]
                self.assertEqual(group_levels(legal), {**expected, "A": "1/64"})
                self.assertNotEqual(legal["pixelHash"], high["pixelHash"])
                reloaded = self.run_op(name, "reload")["node"]
                self.assertEqual(group_levels(reloaded), group_levels(legal))
                stock = attach("tx1", group_levels(legal), original=True)
                self.assertEqual(reloaded["pixelHash"], stock["pixelHash"])

                enhanced = attach(name, levels, original=False)
                self.assertEqual((enhanced["min_power"], enhanced["max_power"]), ("1/1024", "1.1/1"))
                self.assertEqual(group_levels(enhanced), levels)
                self.assertEqual(self.desk.exchange({"op": "log"})["frames"], [])

    def test_x2t_c_original_step_preserves_512_native_capability(self):
        # C V1.0 has a distinct third STEP option. Restricting all ten
        # stock models to a 1/256 lower limit would remove an OEM setting.
        self.attach("tx0", "x2tc", original=True)
        def key(value):
            reply = self.run_op("tx0", "input", input={"key": value})
            self.assertFalse(reply.get("frames"))
            self.assertEqual(reply["node"]["displayExecution"], "firmware")
            return reply["node"]

        key("menu")
        for _ in range(11):
            menu = key("right")
        self.assertEqual(menu["cursor"], 11)
        key("press")
        changed = key("left")
        self.assertNotEqual(changed["pixelHash"], menu["pixelHash"])
        key("press")
        key("menu")
        self.run_op("tx0", "configure", params={"groups_state": {"A": {"power": "1/128"}}})
        key("A")
        for _ in range(9):
            result = key("left")
        self.assertEqual(result["groups"]["A"]["power"], "1/512")
        self.assertEqual(key("left")["pixelHash"], result["pixelHash"])
        self.assertEqual(self.desk.exchange({"op": "log"})["frames"], [])

    def test_x3pro_s_practice_selects_distinct_verified_builds(self):
        from families import x3pro_panel

        before = self.attach("tx0", "x3pros", paired=True, options={"mode": "keybtn"})
        self.assertEqual(before["displayExecution"], "firmware")
        self.assertEqual(before["radioPolicy"]["pairing"], "key")
        self.assertTrue(before["radioPolicy"]["ar_selectable"])
        self.assertFalse(before["dual_send"])
        options = {option["id"] for option in before["buildOptions"]}
        self.assertLessEqual({"mode", "native_ttl", "touch_ui"}, options)
        self.assertNotIn("id99_ttl", options)
        self.assertEqual(len(self.run_op("tx0", "action", action="test_fire")["frames"]), 1)

        protected = self.attach("tx0", "x3pros", paired=True, ar=True, options={"mode": "id99"})
        self.assertTrue(protected["radioPolicy"]["ar_selectable"])
        self.assertFalse(protected["dual_send"])
        self.assertEqual(len(self.run_op("tx0", "action", action="test_fire")["frames"]), 1)

        legacy = self.attach("tx0", "x3pros", paired=True, options={"mode": "id99", "id99_ttl": False})
        self.assertEqual(legacy["displayExecution"], "firmware")
        self.assertEqual(legacy["radioPolicy"]["pairing"], "id99")
        self.assertTrue(legacy["radioPolicy"]["ar_selectable"])
        self.assertFalse(legacy["dual_send"])
        self.assertEqual(len(self.run_op("tx0", "action", action="test_fire")["frames"]), 1)
        self.run_op("tx0", "configure", params={"rf_id": 99, "key_enabled": False})
        self.assertEqual(len(self.run_op("tx0", "action", action="test_fire")["frames"]), 2)
        self.assertFalse(legacy["capabilities"]["ttl_menu"]["tx"]["enabled"])
        image = self.desk.sim.images["tx0"].image
        self.assertFalse(x3pro_panel.has_legacy_ttl(load("x3pros").SPEC, image))

        linear = self.attach("tx0", "x3pros", paired=True, options={"mode": "id99", "touch_ui": False})
        self.assertEqual(linear["displayExecution"], "firmware")
        self.assertFalse(linear["dual_send"])
        self.assertEqual(linear["radioPolicy"]["pairing"], "id99")
        self.assertTrue(linear["radioPolicy"]["ar_selectable"])
        self.assertTrue(linear["capabilities"]["ttl_menu"]["tx"]["enabled"])
        self.assertEqual(linear["ttl_protocol"], "standard")
        image = self.desk.sim.images["tx0"].image
        self.assertTrue(x3pro_panel.has_step_ttl(load("x3pros").SPEC, image))
        self.run_op("tx0", "configure", params={"groups_state": {"A": {"mode": "TTL"}}})

        def frame_types():
            shot = self.run_op("tx0", "action", action="shutter_fire", params={"meter_ev": {"A": -4}})
            self.assertTrue(shot["frames"])
            return {frame["payload_hex"].replace(" ", "")[4:6] for frame in shot["frames"]}

        self.assertNotIn("E5", frame_types())
        result = self.run_op("tx0", "configure", params={"ttl_protocol": "linear"})["node"]
        self.assertEqual(result["ttl_protocol"], "linear")
        self.assertFalse(result["dual_send"])
        self.assertIn("E5", frame_types())

        after = self.attach("tx0", "x3pros", paired=True, options={"mode": "keybtn"})
        self.assertEqual(after["digest"], before["digest"])
        self.assertFalse(after["dual_send"])

    def test_x3pro_native_step_changes_the_studio_output_without_enhanced_ui(self):
        builds = [(did, {"touch_ui": False}, 295) for did in sorted(catalog.X3_PRO)]
        builds.append(("x3pros", {"mode": "id99", "touch_ui": False}, 295))
        for did, opts, x in builds:
            with self.subTest(model=did, options=opts):
                row = self.attach("tx0", did, options=opts)
                self.assertEqual(row["displayExecution"], "firmware")
                self.assertEqual(row["ttl_protocol"], "standard")
                self.assertTrue(row["capabilities"]["ttl_menu"]["tx"]["enabled"])
                self.touch("settings")
                self.touch("swipe", 100, 520, 100, 171)
                actual = self.touch("tap", 150, 351)  # stock power display settings / STEP
                self.assertEqual(actual["page"], 8)
                enabled = self.touch("tap", x, 560)
                self.assertEqual(enabled["ttl_protocol"], "linear")
                self.assertNotEqual(enabled["pixelHash"], actual["pixelHash"])
                self.run_op("tx0", "configure", params={"groups_state": {"A": {"mode": "TTL"}}})
                def has_linear_shot():
                    shot = self.run_op("tx0", "action", action="shutter_fire", params={"meter_ev": {"A": -4}})
                    self.assertTrue(shot["frames"])
                    return any(f["payload_hex"].replace(" ", "")[4:6] == "E5" for f in shot["frames"])
                self.assertTrue(has_linear_shot())
                off = self.touch("tap", x, 560)
                self.assertEqual(off["ttl_protocol"], "standard")
                self.assertFalse(has_linear_shot())
                readback = self.run_op("tx0", "configure", params={"ttl_protocol": "linear"})["node"]
                self.assertEqual(readback["page"], 8)
                self.assertNotEqual(readback["pixelHash"], off["pixelHash"])

    def test_practice_rejects_x3pro_s_modes_outside_applicable_builds(self):
        for did, kwargs, reason in (
            ("x3pro", dict(options={"mode": "id99"}), "X3 Pro S"),
            ("x3pro", dict(options={"id99_ttl": True}), "X3 Pro S"),
            ("x3pros", dict(options={"mode": "id99"}, original=True), "自动准备增强固件"),
            ("x3pros", dict(options={"mode": "id99"}, imageToken="fake"), "自动准备增强固件"),
        ):
            with self.subTest(device=did, args=kwargs):
                with self.assertRaisesRegex(ValueError, reason):
                    self.attach("tx0", did, **kwargs)

    def test_it30_compact_ttl_menu_tracks_studio_radio_in_both_directions(self):
        from families.it30pro_gr_hooks import RETAINED_CHOICES

        did = "it30pros"
        if not Path(common.resolve_repo_path(load(did).DEVICE["image"])).is_file():
            self.skipTest("Local verified iT30 Pro S input required")
        for slot, field, bit, default, alternate, offset in (
            ("tx0", "ttl_protocol", 8, "standard", "linear", 4),
            ("rx0", "ttl_receive", 16, "auto", "standard", 5),
        ):
            with self.subTest(role=slot):
                attached = self.attach(slot, did, options={"tx_gr_scroll": False, "native_ttl": True})
                self.assertEqual(attached["displayExecution"], "firmware")
                self.touch("settings", name=slot)
                panel = self.desk.sim._get_node(slot)._display
                hw = panel.hw
                index = hw.tiles + offset
                tile = panel.call(hw.child, panel.word(hw.menu_cont), index)
                panel.call(hw.focus, tile)
                for _ in range(8):
                    panel.advance()
                self.assertEqual(panel.read(hw.menu_id), index)
                initial = self.run_op(slot, "frame")["node"]
                self.assertEqual(initial[field], default)
                flags = panel.read(RETAINED_CHOICES)
                changed = self.touch("press", name=slot)
                self.assertEqual(panel.read(RETAINED_CHOICES), flags ^ bit)
                self.assertEqual(changed[field], alternate)
                self.assertNotEqual(changed["pixelHash"], initial["pixelHash"])
                restored = self.run_op(slot, "configure", params={field: default})["node"]
                self.assertEqual(panel.read(RETAINED_CHOICES), flags)
                self.assertEqual((restored[field], restored["pixelHash"]), (default, initial["pixelHash"]))

    def test_native_ttl_menu_tracks_radio_and_inspector(self):
        from families import segment_panel, xpro_panel

        for did in sorted(catalog.XPRO | catalog.COMPACT):
            with self.subTest(device=did):
                row = self.attach("tx0", did, options={"native_ttl": True})
                self.assertEqual(row["displayExecution"], "firmware")
                node = self.desk.sim._get_node("tx0")
                panel = node._display
                if did in catalog.XPRO:
                    first, flags = (13 if did == "xpros" else 12), xpro_panel.RAM
                else:
                    first, flags = (8 if did[-1] in "of" else 7), segment_panel.RAM
                # Some mounts skip disabled stock rows while scrolling.
                for _ in range(first + 1):
                    if panel.read(panel.cursor) == first:
                        break
                    self.touch("right")
                self.assertEqual(panel.read(panel.cursor), first)
                for field, bit, default, alternate in (
                    [("ttl_protocol", 1, "standard", "linear")] +
                    ([("ttl_receive", 2, "auto", "standard")] if did in catalog.COMPACT else [])
                ):
                    before = self.touch("press")
                    original = panel.read(flags)
                    self.assertTrue(before["editing"])
                    self.assertEqual(before[field], default)
                    after = self.touch("right")
                    self.assertEqual(panel.read(flags), original ^ bit)
                    self.assertEqual(after[field], alternate)
                    self.assertNotEqual(after["pixelHash"], before["pixelHash"])
                    if field == "ttl_protocol":  # every test node is a transmitter
                        self.assertEqual(node.snapshot()["active_ttl_protocol"], alternate)
                    # Inspector edits redraw the native C.Fn row without navigation
                    # and preserve sibling preference bits.
                    reverted = self.run_op("tx0", "configure", params={field: default})["node"]
                    self.assertEqual((panel.read(flags), reverted["pixelHash"]),
                                     (original, before["pixelHash"]))
                    self.assertEqual(self.touch("left")[field], alternate)
                    self.touch("press")
                    self.touch("right")

    def test_g3_native_ttl_tracks_receive_behavior_and_inspector(self):
        from families import g3_panel

        row = self.attach("rx0", "v860iin_g3")
        self.assertEqual(row["displayExecution"], "firmware")
        panel = self.desk.sim._get_node("rx0")._display
        for _ in range(11):
            self.touch("right", name="rx0")
        self.assertEqual(panel.read(panel.cursor), 11)
        self.touch("press", name="rx0")
        self.assertEqual(self.touch("right", name="rx0")["ttl_protocol"], "linear")
        self.touch("press", name="rx0")
        self.touch("right", name="rx0")
        self.assertEqual(panel.read(panel.cursor), 12)
        original = self.touch("press", name="rx0")

        def measure():
            feedback = self.run_op("rx0", "action", action="receive_preparation",
                                   params={"frames": ["a90ab931", "a90ae580"]})
            return feedback["result"]["measurement"]

        self.assertEqual(original["ttl_receive"], "auto")
        self.assertEqual(measure(), [0xE5, 128])
        after = self.touch("right", name="rx0")
        self.assertEqual(after["ttl_receive"], "standard")
        self.assertEqual(after["ttl_protocol"], "linear")
        self.assertEqual(panel.read(g3_panel.RAM) & 3, 3)
        self.assertNotEqual(after["pixelHash"], original["pixelHash"])
        self.assertEqual(measure(), [0xB9, 49])
        restored = self.run_op("rx0", "configure", params={"ttl_receive": "auto"})["node"]
        self.assertEqual(restored["pixelHash"], original["pixelHash"])
        self.assertEqual(panel.read(g3_panel.RAM) & 3, 1)
        self.assertEqual(measure(), [0xE5, 128])

        stock = self.attach("rx0", "v860iin_g3", original=True)
        self.assertEqual(stock["displayExecution"], "firmware")
        self.assertEqual(self.desk.sim._get_node("rx0")._display.ttl_bits, [])
        self.assertEqual(self.touch("right", name="rx0")["ttl_receive"], stock["ttl_receive"])

    def test_native_ttl_bridge_is_inactive_without_the_firmware_option(self):
        for did in ("xproc", "tt350s", "v350c"):
            for opts in ({"original": True}, {"options": {"native_ttl": False}}):
                with self.subTest(device=did, options=opts):
                    row = self.attach("tx0", did, **opts)
                    self.assertEqual(row["displayExecution"], "firmware")
                    panel = self.desk.sim._get_node("tx0")._display
                    self.assertFalse(panel.ttl_bits)
                    self.assertEqual(self.touch("right")["ttl_protocol"], "standard")

    def test_x3pro_independent_led_view(self):
        from x3pro_led_prog import EXT_RAM_BASE, panel
        for name in ("x3pro", "x3pros", "x3pron", "x3prof", "x3proo"):
            with self.subTest(model=name):
                initial = self.attach("tx0", name, options={"led_mgr": True, "group_controls": False})
                board = self.desk.sim._get_node("tx0")._display.board
                groups = [board.group(i) for i in range(16)]
                # Studio selects all 16 flash groups. Scroll through the real
                # list in both directions of the page transition.
                def bottom():
                    for _ in range(5):
                        self.touch("swipe", 230, 475, 230, 75)

                bottom()
                settings = self.touch("tap", 230, 459)
                self.assertEqual(settings["page"], 19)
                self.assertNotEqual(settings["pixelHash"], initial["pixelHash"])
                for _ in range(2):
                    self.touch("swipe", 230, 545, 230, 83)
                self.touch("tap", 80, 270)
                self.assertEqual(self.touch("swipe", 50, 270, 415, 270)["page"], 0)
                bottom()
                high = self.touch("swipe", 40, 340, 440, 340)
                self.assertEqual(board.read(EXT_RAM_BASE + panel.SLOTS, 2), 0x6401)
                low = self.touch("swipe", 440, 340, 40, 340)
                self.assertEqual(board.read(EXT_RAM_BASE + panel.SLOTS, 2), 0)
                self.assertNotEqual(high["pixelHash"], low["pixelHash"])
                cct = self.touch("tap", 220, 340)
                rgb = self.touch("tap", 360, 575)
                self.assertNotEqual(cct["pixelHash"], rgb["pixelHash"])
                self.touch("swipe", 40, 355, 440, 355)
                self.assertEqual(board.read(EXT_RAM_BASE + panel.SLOTS + 4, 2), 359)
                self.assertEqual(groups, [board.group(i) for i in range(16)])
                self.assertFalse(self.desk.exchange({"op": "log"})["frames"])

    def test_x3pro_lcd_and_independent_card_controls(self):
        for name in ("x3pro", "x3pros", "x3pron", "x3prof", "x3proo"):
            with self.subTest(name=name):
                before = self.attach("tx0", name)
                frame = decode(before["screen"])
                self.assertEqual(frame.size, (480, 640))
                panel = self.desk.sim._get_node("tx0")._display
                ram = bytes(panel.board.cpu.mem_read(panel.board.FB, 480 * 640 * 2))
                self.assertEqual(hashlib.sha256(ram).hexdigest(), before["pixelHash"])
                expected = Image.frombytes("RGB", frame.size, ram, "raw", "BGR;16")
                self.assertEqual(expected.tobytes(), frame.tobytes())
                after = self.touch("tap", 225, 227)
                self.assertEqual(after["focus"], 2)
                self.assertNotEqual(after["pixelHash"], before["pixelHash"])
                self.assertEqual(self.touch("settings")["page"], 1)
                self.assertEqual(self.touch("home")["page"], 0)
                with self.assertRaises(ValueError):
                    self.touch("tap", 480, 0)
                with self.assertRaises(ValueError):
                    self.touch("swipe", 1, 1, 4, -1)

    def _keys(self):
        self.touch("settings")
        for _ in range(3):
            self.touch("swipe", 110, 538, 110, 108)
        return self.touch("tap", 120, 458)

    def test_broken_bitmap_only_changes_the_glyph(self):
        # Inject only in this in-process test. HTTP accepts neither ROM edits
        # nor unregistered binaries. Both runs execute the same menu code.
        from families.x3pro_family import _get_ar_font43_glyphs
        self.attach("tx0", "x3pros")
        original = self.desk.sim.images["tx0"]
        normal = self._keys()
        bits = bytes.fromhex(next(g["pix"] for g in _get_ar_font43_glyphs() if g["u"] == ord("抗")))
        self.assertEqual(original.image.count(bits), 1)
        broken = original.image.replace(bits, bytes(len(bits)))
        item = Selection(original.model, original.mode, broken, hashlib.sha256(broken).hexdigest())
        token = self.files.remember(item)
        self.attach("tx0", "x3pros", imageToken=token)
        mutated = self._keys()
        self.assertNotEqual(normal["pixelHash"], mutated["pixelHash"])
        self.assertEqual(normal["page"], mutated["page"])
        self.assertEqual(normal["key_enabled"], mutated["key_enabled"])
        diff = ImageChops.difference(decode(normal["screen"]), decode(mutated["screen"]))
        left, top, right, bottom = diff.getbbox()
        self.assertTrue(20 <= left < right <= 72 and 260 <= top < bottom <= 322)
        self.assertGreater(sum(bool(x) for x in diff.convert("L").tobytes()), 100)

    def test_relay_protocol_input(self):
        for model in sorted(catalog.RELAY):
            with self.subTest(model=model):
                before = self.attach("rx0", model, paired=True)
                self.assertEqual(before["ttl_receive"], "auto")
                action = "ttl_receive"
                if model in {"xr", "xrs"}:
                    for _ in range(7):
                        card = self.touch("right", name="rx0")
                    action = "press"
                standard = self.touch(action, name="rx0")
                self.assertEqual(standard["ttl_receive"], "standard")
                self.assertTrue(standard["key_enabled"])
                if action == "press":
                    self.assertNotEqual(card["pixelHash"], standard["pixelHash"])
                restored = self.touch(action, name="rx0")
                self.assertEqual(restored["ttl_receive"], "auto")
                self.assertEqual(restored["group"], before["group"])

    def test_touch_and_segment_edits_reach_key_memory(self):
        self.attach("tx0", "x3pros")
        self._keys()
        self.assertTrue(self.touch("tap",220,81)["key_enabled"])
        self.assertTrue(self.touch("tap",220,280)["anti_replay_active"])
        self.assertFalse(self.touch("tap",220,181)["anti_replay_active"])
        head = self.attach("rx0", "ad200")
        self.assertEqual((head["width"], head["height"]), (32,4))
        self.touch("menu",name="rx0")
        changed = self.touch("right",name="rx0")
        self.assertNotEqual(head["pixelHash"],changed["pixelHash"])
        panel = self.desk.sim._get_node("rx0")._display
        self.assertEqual(panel.frame.data, bytes(panel.uc.mem_read(panel.fb,16)))
        for _ in range(7):
            self.touch("right",name="rx0")
        self.touch("press",name="rx0")
        self.assertTrue(self.touch("right",name="rx0")["key_enabled"])

    def test_paired_normal_bursts_only_trigger_the_matched_lamp(self):
        for model in ("x3c", "x3f", "x3l", "x3n", "x3o", "x3s"):
            with self.subTest(model=model):
                self.attach("tx0", model, paired=True)
                self.attach("rx0", "ad200proii_mask", paired=True)
                self.attach("rx1", "ad100", original=True)
                shot = self.run_op("tx0", "action", action="shutter_fire")
                self.assertEqual(shot["result"]["flashes"]["rx0"], 1)
                self.assertEqual(shot["result"]["flashes"]["rx1"], 0)
                self.assertEqual({f["pktlen"] for f in shot["frames"]}, {4})
                self.assertEqual(len({f["sync_hex"] for f in shot["frames"]}), 1)

    def test_private_and_compatibility_bursts(self):
        for model in ("x3s","x3pros","x2ts","x1tc"):
            for ar in (False,True):
                with self.subTest(model=model,ar=ar):
                    self.attach("tx0", model, paired=True, ar=ar)
                    self.attach("rx0", "ad200proii_mask", paired=True, ar=ar)
                    self.attach("rx1", "ad100", original=True)
                    shot = self.run_op("tx0","action",action="shutter_fire")
                    self.assertEqual(shot["result"]["flashes"]["rx0"],1)
                    self.assertEqual(shot["result"]["flashes"]["rx1"],0)
                    frames = shot["frames"]
                    self.assertEqual({f["pktlen"] for f in frames}, {12} if ar else {4})
                    self.assertEqual(len({f["sync_hex"] for f in frames}), 1)
                    if ar:
                        self.assertEqual(len({f["ar_ctr"] for f in frames}),len(frames))
                        self.assertTrue(all(f["anti_replay"] for f in frames))
                        before = self.run_op("rx0","frame")["node"]
                        replay = self.run_op("rx0","replay",params={"seq":frames[-1]["seq"]})
                        rx = replay["node"]
                        self.assertEqual(replay["result"]["triggered_count"],0)
                        self.assertEqual((rx["flash_count"],rx["atk_count"]),(1,1))
                        self.assertNotEqual(before["pixelHash"],rx["pixelHash"])
                        cleared = self.run_op("rx0","action",action="clear_atk_alarm")["node"]
                        self.assertFalse(cleared["atk_alarm"])

    def test_distinct_secrets_reject_and_remain_local(self):
        first, second = "91" * 16, "25" * 16
        tx = self.attach("tx0", "x3pros", paired=True, ar=True, arSecret=first)
        good = self.attach("rx0", "ad200", paired=True, ar=True, arSecret=first)
        other = self.attach("rx1", "ad200", paired=True, ar=True, arSecret=second)
        self.assertNotEqual(good["digest"],other["digest"])
        shot = self.run_op("tx0","action",action="shutter_fire")
        self.assertEqual(shot["result"]["flashes"],{"tx0":0,"rx0":1,"rx1":0})
        for secret in (first,second):
            self.assertNotIn(secret,json.dumps([tx,good,other,shot]))

    def test_enhanced_receiver_starting_power_matches_native_readout(self):
        head = self.attach("rx0", "ad200proii_mask")
        self.assertEqual((head["execution"], head["displayExecution"]), ("firmware", "firmware"))
        self.assertEqual(head["localPowerChoices"][0], "1/1024")
        changed = self.run_op("rx0", "configure", params={"power": "1/1024"})["node"]
        self.assertEqual(changed["power"], "1/1024")
        self.assertNotEqual(changed["pixelHash"], head["pixelHash"])
        fresh = self.attach("rx1", "ad200proii_mask", localPower="1/1024")
        self.assertEqual(fresh["pixelHash"], changed["pixelHash"])

    def test_ad100proii_native_ttl_receive_title_follows_the_menu_language(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R2

        name = "ad100proii"
        if not Path(common.resolve_repo_path(load(name).DEVICE["image"])).is_file():
            self.skipTest("Local verified AD100 Pro II firmware required")

        for key_row in (True, False):
            with self.subTest(key_row=key_row):
                selection = guide.practice_selection(
                    name, "patched", download=False, options={"key_menu14": key_row},
                )
                self.attach("rx0", name, imageToken=self.files.remember(selection))
                panel = self.desk.sim._get_node("rx0").native_display()
                mod = panel.mod
                labels = {}

                def record_label(cpu, _, _size, _data):
                    obj = cpu.reg_read(UC_ARM_REG_R0)
                    text = cpu.reg_read(UC_ARM_REG_R2)
                    if text and obj == panel.word(mod._RX_POOL + 8):
                        labels[obj] = bytes(cpu.mem_read(text, 12)).split(b"\0", 1)[0]

                panel.uc.hook_add(UC_HOOK_CODE, record_label, begin=mod.LVG_LABEL, end=mod.LVG_LABEL)

                def turn(key, count):
                    for _ in range(count):
                        result = self.touch(key, name="rx0")
                    return result

                turn("right", 10)
                distance = 3 + key_row
                cases = (("TTL RX", "right"), ("TTL 接收", "left"), ("TTL RX", "right"))
                for caption, selector in cases:
                    labels.clear()
                    for key in ("press", selector, "press"):
                        self.touch(key, name="rx0")
                    row = turn("right", distance)
                    self.assertEqual(row["displayExecution"], "firmware", row.get("reason"))
                    self.assertEqual(labels.get(panel.word(mod._RX_POOL + 8)), caption.encode())
                    before = decode(row["screen"]).convert("RGB")
                    opposite = decode(self.touch("press", name="rx0")["screen"]).convert("RGB")
                    returned = decode(self.touch("press", name="rx0")["screen"]).convert("RGB")
                    changed = ImageChops.difference(before, opposite).getbbox()
                    self.assertIsNotNone(changed)
                    self.assertGreaterEqual(changed[0], 245)
                    self.assertIsNone(ImageChops.difference(before, returned).getbbox())
                    turn("left", distance)

    def test_ad100proii_reset_highlight_tracks_the_native_confirmation(self):
        from devices import ad100proii as board

        # The real restore code defaults these local lamp settings on either
        # image. Seed non-default values so Cancel and Confirm cannot look alike.
        local = (0x20000116, 0x20000117, 0x20000034, 0x200009B5, 0x200009B3)
        saved = (47, 32, 2, 25, 0)
        defaults = (80, 80, 1, 50, 1)
        for original in (True, False):
            with self.subTest(original=original):
                row = self.attach("rx0", "ad100proii", original=original)
                self.assertEqual(row["displayExecution"], "firmware")
                panel = self.desk.sim._get_node("rx0").native_display()
                for _ in range(11):
                    self.touch("right", name="rx0")
                self.assertEqual(panel.read(board.RAM_SEL_ROW), 11)
                for address, value in zip(local, saved):
                    panel.write(address, value)

                def touch(key):
                    result = self.touch(key, name="rx0")
                    self.assertEqual(result["displayExecution"], "firmware")
                    return decode(result["screen"]).crop((110, 70, 208, 153)).tobytes()

                no = touch("press")
                self.assertEqual(panel.read(board.RAM_CUR_PAGE), 7)
                yes = touch("left")
                self.assertEqual(panel.read(0x200002F2), 1)
                self.assertNotEqual(yes, no)
                self.assertEqual(tuple(panel.read(address) for address in local), saved)

                self.assertEqual(touch("right"), no)
                self.assertEqual(panel.read(0x200002F2), 0)
                touch("press")
                self.assertEqual(panel.read(board.RAM_CUR_PAGE), 2)
                self.assertEqual(tuple(panel.read(address) for address in local), saved)

                self.assertEqual(touch("press"), no)
                self.assertEqual(touch("left"), yes)
                touch("press")
                self.assertEqual(panel.read(board.RAM_CUR_PAGE), 2)
                self.assertEqual(tuple(panel.read(address) for address in local), defaults)

    def test_ad100_manual_and_menu_turns_keep_the_display_alive(self):
        for stock in (False, True):
            with self.subTest(original=stock):
                head = self.attach("rx0", "ad100", original=stock)
                self.assertEqual("模拟步进" in head["scope"], not stock)
                raised = self.touch("left", name="rx0")
                self.assertEqual(raised["power"], "1/16+0.1")
                self.assertNotEqual(raised["pixelHash"], head["pixelHash"])
                self.assertEqual(self.touch("right", name="rx0")["power"], head["power"])
                self.assertEqual(self.touch("menu", name="rx0")["page"], "C.Fn")
                self.assertEqual(self.touch("right", name="rx0")["cursor"], 1)
                back = self.touch("left", name="rx0")
                self.assertEqual((back["cursor"], back["power"]), (0, head["power"]))
                self.assertEqual(self.touch("press", name="rx0")["displayExecution"], "firmware")

    def test_selection_changes_do_not_rebuild_unrelated_boards(self):
        first = self.attach("tx0","x3pros")
        self.attach("rx0","ad100")
        self.touch("tap",225,227)
        self.attach("rx0","ad200")
        data = self.run_op("tx0","frame")["node"]
        self.assertEqual((data["generation"], data["focus"]),(first["generation"],2))
        self.assertNotIn("screen",self.run_op("tx0","frame",known=data["pixelHash"])["node"])

    def test_compact_receiver_manual_touch_reports_the_active_native_power(self):
        models = ("v480c", "v480n", "v480s", "v480f", "v480o", "v1midc", "v1midn", "v1mids", "v1midf", "v1mido")
        checked = 0
        for model in models:
            if not Path(common.resolve_repo_path(load(model).DEVICE["image"])).is_file():
                continue
            checked += 1
            for original in (True, False):
                with self.subTest(model=model, original=original):
                    start = self.attach("rx0", model, original=original, localPower="1/16")
                    self.assertEqual(start["displayExecution"], "firmware")

                    def touch_power(x):
                        result = self.run_op("rx0", "input", input={"key": "tap", "x": x, "y": 132})
                        self.assertEqual(result.get("frames", []), [])
                        row = result["node"]
                        self.assertEqual((row["displayExecution"], row["mode"], row["group"]),
                                         ("firmware", "M", start["group"]))
                        return row

                    plus = touch_power(284)
                    self.assertNotEqual(plus["pixelHash"], start["pixelHash"])
                    self.assertEqual(plus["power"], "1/16+0.1")
                    self.assertEqual(self.run_op("rx0", "frame")["node"]["power"], plus["power"])
                    self.assertEqual(touch_power(135)["power"], plus["power"])  # Not a power step.
                    minus = touch_power(31)
                    self.assertEqual((minus["power"], minus["pixelHash"]),
                                     (start["power"], start["pixelHash"]))
        if not checked:
            self.skipTest("Pinned V480 and V1 Mid images unavailable")

    def test_stock_bmii_power_dial_and_refresh_survive_status_icon_limit(self):
        head = self.attach("rx0", "ad600bmii", original=True)
        self.assertEqual(head["displayExecution"], "firmware")
        self.assertIn("图标不刷新", head["displayNote"])
        right = self.touch("right", name="rx0")
        self.assertEqual(right["power"], "1/16+0.1")
        self.assertNotEqual(right["pixelHash"], head["pixelHash"])
        left = self.touch("left", name="rx0")
        self.assertEqual((left["power"], left["pixelHash"]), (head["power"], head["pixelHash"]))
        self.run_op("rx0", "action", action="test_flash")
        changed = self.run_op("rx0", "configure", params={"power": "1/8"})["node"]
        self.assertNotEqual(changed["pixelHash"], head["pixelHash"])
        again = self.run_op("rx0", "reload")["node"]
        self.assertEqual((again["generation"], again["flash_count"], again["power"]),
                         (head["generation"], 1, "1/8"))
        # The status strip and fraction alignment are initialized at startup.
        # Compare with an independent display started at the same power.
        fresh = self.attach("rx1", "ad600bmii", original=True, localPower="1/8")
        self.assertEqual(again["pixelHash"], fresh["pixelHash"])
        self.assertEqual(self.touch("right", name="rx0")["power"], "1/8+0.1")
        self.assertEqual(self.touch("left", name="rx0")["pixelHash"], again["pixelHash"])
        self.assertNotIn("displayNote", self.attach("rx0", "ad600bmii"))

    def test_screen_upgrade_keeps_radio_activity_and_invalidates_old_input(self):
        with patch.object(guide, "practice_selection", side_effect=ValueError("离线")):
            tx = self.attach("tx0", "x3pros")
            rx = self.attach("rx0", "ad100")
        self.run_op("tx0", "action", action="shutter_fire")
        prior = self.run_op("rx0", "frame")["node"]
        self.assertEqual(prior["flash_count"], 1)
        self.assertGreater(prior["rx_count"], 0)
        for name, before in (("tx0", tx), ("rx0", rx)):
            original = self.run_op(name, "frame")["node"]
            restored = self.run_op(name, "reload", config=config(before["device_id"]))["node"]
            self.assertEqual(restored["displayExecution"], "firmware")
            self.assertNotEqual(before["generation"], restored["generation"])
            for field in ("flash_count", "tx_count", "rx_count"):
                self.assertEqual(restored[field], original[field])
            with self.assertRaisesRegex(ValueError, "替换"):
                self.desk.exchange(dict(op="reload", node=name, generation=before["generation"],
                                        config=config(before["device_id"])))

    def test_registry_frame_round_trip(self):
        for name, row in guide.models().items():
            for stock in (False,True):
                with self.subTest(model=name,original=stock):
                    card = "tx0" if row["transmitter"] else "rx0"
                    n = self.attach(card,name,original=stock)
                    self.assertEqual(n["execution"],"firmware")
                    if name == "p2400":
                        self.assertIn("外部图集",n["display_limit"])
                        self.assertEqual(n["display_limit"],n["reason"])
                        self.assertNotIn("screen",n)
                        continue
                    self.assertEqual(n["displayExecution"],"firmware")
                    panel = self.desk.sim._get_node(card)._display
                    frame = panel.frame
                    self.assertGreater(len(set(frame.data)),1)
                    image = decode(n["screen"])
                    self.assertEqual(image.size,(n["width"],n["height"]))
                    self.assertEqual(image.tobytes(),frame.image().tobytes())
                    self.assertEqual(n["pixelHash"],hashlib.sha256(frame.data).hexdigest())
                    if "tap" in panel.controls:
                        x, y = {480:(225,227) if frame.height == 640 else (32,75),
                                368:(210,87),320:(160,72),240:(120,85)}[frame.width]
                        events = [("tap",x,y),("swipe",frame.width//2,10,frame.width//2,frame.height-15)]
                    else:
                        events = []
                    events.extend((k,) for k in ("menu","right","press","left") if k in panel.controls)
                    for event in events:
                        result = self.touch(*event,name=card)
                        if result.get("pixelHash") != n["pixelHash"]:
                            break
                    self.assertIn("screen",result)
                    self.assertNotEqual(result["pixelHash"],n["pixelHash"])


if __name__ == "__main__":
    unittest.main()
