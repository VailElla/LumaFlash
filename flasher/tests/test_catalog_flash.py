"""Replay the registered local inputs on virtual bootloaders, without USB or downloads.

Run python flasher/tests/test_catalog_flash.py -v with the release inputs in
.local/inputs or with GODOX_DATA_DIR pointing to a verified input directory.
The simulated G2 layout exercises protected sectors, not physical capacity.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flasher import DeviceInfo, flash_firmware, inspect_firmware, proto_g1, proto_g2, proto_g3, release_contract
from flasher.tests.test_flasher import MockG1XmegaDevice, MockG2Stm32DfuSeDevice, MockG3HidDevice
from scripts.firmware.build import EXTENSIONS, registry


class _Clock:
    now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class _TimedHid(MockG3HidDevice):
    """An empty HID read consumes its timeout, including during Legacy detection."""

    def __init__(self, clock, **kwargs):
        super().__init__(**kwargs)
        self.clock = clock

    def read_report(self, timeout_ms=1000):
        data = super().read_report(timeout_ms)
        if not data:
            self.clock.sleep(timeout_ms / 1000)
        return data


class TestCatalogFlash(unittest.TestCase):
    def test_x3pron_shoe_and_panel_variants(self):
        """Cover the pinned dual-controller builds as well as preserve-shoe.

        The release input is the larger V1.14. Also exercise the shorter
        revision when supplied in the explicitly selected offline cache.
        """
        inputs = Path(os.environ.get("GODOX_DATA_DIR") or ROOT / ".local/inputs")
        meta = registry()["x3pron"]
        source = inputs / meta["image"]
        if not source.is_file():
            self.skipTest("缺少 X3 Pro N 登记底包")
        sys.path[:0] = [str(ROOT / "studio"), str(ROOT / "keypatch")]
        import guide
        from sim.practice import Selections

        sources = [(source, meta["sha256"])]
        if cache := os.environ.get("LUMAFLASH_CACHE_DIR"):
            current = Path(cache) / "inputs" / guide._N_CURRENT
            if current.is_file():
                sources.append((current, guide._N_CURRENT))
        with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, {
            "LUMAFLASH_CACHE_DIR": scratch, "GODOX_AR_SECRET": "",
        }), patch.object(guide, "pack_path", return_value=Path(scratch) / "absent.zip"):
            for path, expected in sources:
                raw = path.read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), expected)
                data = base64.b64encode(raw).decode("ascii")
                default, _, _ = guide.prepare(dict(id="x3pron", mode="local", data=data))
                self.assertEqual(guide._n_digest(default.raw_bytes, True, True),
                                 guide._N_TTL_OUTPUTS[expected][True])
                with patch.object(guide, "_practice_original", return_value=raw):
                    sim = guide.practice_selection("x3pron", "patched", download=False)
                    self.assertEqual(sim.image, default.raw_bytes)
                for ttl in (False, True):
                    for panel in (False, True):
                        with self.subTest(size=len(raw), ttl=ttl, panel=panel):
                            if panel:
                                fw, label, _ = guide.prepare(dict(id="x3pron", mode="local", data=data,
                                                                  nativeTtl=ttl))
                                self.assertIn("LumaSync", label)
                                guide._receipt(guide.target("x3pron"), fw.sha256).unlink()
                            else:
                                # Only the custom builder can still opt out of the standard panel.
                                fw = guide._build(guide.target("x3pron"), raw, panel=False, ttl=ttl)
                                label = "普通版 · 本机制作的增强固件" + guide._n_label(ttl)
                            outputs = guide._N_TTL_OUTPUTS if ttl else guide._N_OUTPUTS
                            self.assertEqual(guide._n_digest(fw.raw_bytes, ttl, panel), outputs[expected][panel])
                            self.assertEqual(len(fw.raw_bytes), len(raw))
                            self.assertEqual(fw.raw_bytes[guide._N_SHOE:] != raw[guide._N_SHOE:], ttl)
                            self.replay(0, "x3pron", meta, fw)
                            # A new installation must recognize the exact file without a
                            # local receipt, a matching filename or an embedded release.
                            selections = Selections()
                            profile = guide.practice_profile(dict(
                                id="x3pron", filename="saved.bin",
                                data=base64.b64encode(fw.raw_bytes).decode("ascii"),
                            ), selections)
                            # A local D789 build may match a complete release byte for byte.
                            # In that case import identifies the exact registered edition.
                            release = json.loads((ROOT / "scripts/firmware/release.json").read_bytes())
                            published = release["targets"]["x3pron"]["sha256"]
                            self.assertEqual(fw.sha256 == published, panel and ttl and path == source)
                            if fw.sha256 == published:
                                display = release_contract.normalized(release["version"])
                                label = f"标准版 · LumaSync · {display} · 默认配置 D789 · 双芯片 TTL 试用（含热靴改动）"
                            self.assertEqual(profile["label"], label)
                            selected = selections.lookup(profile["imageToken"], "x3pron", "patched")
                            self.assertEqual(selected.image, fw.raw_bytes)
                            wrong = bytearray(fw.raw_bytes)
                            wrong[0x401] ^= 1
                            with self.assertRaises(ValueError):
                                guide.prepare(dict(id="x3pron", mode="file", filename=fw.filename,
                                                   data=base64.b64encode(wrong).decode("ascii")))

    def test_registered_inputs(self):
        inputs = Path(os.environ.get("GODOX_DATA_DIR") or ROOT / ".local/inputs")
        targets = registry()
        if not any((inputs / d["image"]).is_file() for d in targets.values()):
            self.skipTest("缺少本地登记底包，请指定 GODOX_DATA_DIR 或准备 .local/inputs")
        for index, (target_id, meta) in enumerate(targets.items()):
            with self.subTest(target=target_id):
                path = inputs / meta["image"]
                raw = path.read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), meta["sha256"])
                fw = inspect_firmware(raw, filename=path.name)
                self.replay(index, target_id, meta, fw)

    def test_optional_usb_labels_do_not_identify_a_target(self):
        from dataclasses import replace
        from flasher.auto_match import match_connected_device
        from flasher.firmware_probe import check_compatibility
        from flasher.usb_transport import _g3_scan_keys, TransportError

        inputs = Path(os.environ.get("GODOX_DATA_DIR") or ROOT / ".local/inputs")
        targets = registry()
        if not any((inputs / d["image"]).is_file() for d in targets.values()):
            self.skipTest("Local registered inputs required")
        catalog = [dict(meta, firmware=dict(path=meta["image"])) for meta in targets.values()]
        for target, meta in targets.items():
            with self.subTest(target=target):
                path = inputs / meta["image"]
                fw = inspect_firmware(path.read_bytes(), filename=path.name)
                self.assertEqual(fw.sha256, meta["sha256"])
                v2 = fw.g3_is_v2_container
                model = re.sub("[^A-Za-z0-9]", "", meta["model"]) if v2 else ""
                for label, serial in (("Godox_IAP", "old"), ("", ""), ("Neutral", ""), ("Other model", "")):
                    dev = DeviceInfo(target, fw.protocol, fw.expected_vid, fw.expected_pid, "mock",
                                     "mock://" + target, label, g3_v2=v2, g3_device_id=model,
                                     product_string=label, manufacturer=label, serial_number=serial)
                    match = match_connected_device(dev.to_dict(), catalog, queue_ids=[target], repo_root=str(inputs))
                    self.assertEqual(match["matched_device_id"], target)
                    self.assertEqual(match["auto_flash_safe"], v2)
                    self.assertTrue(check_compatibility(fw, dev)["compatible"])
                    self.assertFalse(check_compatibility(fw, replace(dev, vid=0x0483, pid=0x672D), force=True)["compatible"])
                    if fw.protocol == "G3":
                        keys = _g3_scan_keys(dev.path, serial, v2, model, label, 0)
                        selected = replace(dev, backend="hidapi", id=keys[0], hardware_key=keys[1])
                        self.assertEqual(selected.g3_selection(), (v2, model))
                        with self.assertRaises(TransportError):
                            replace(selected, path=dev.path + "/replug").g3_selection()
                    if v2:
                        self.assertFalse(check_compatibility(fw, replace(dev, g3_device_id=""))["compatible"])

    def test_prepared_desktop_outputs(self):
        # The six external baselines use the separate distribution replay.
        inputs = Path(os.environ.get("GODOX_DATA_DIR") or ROOT / ".local/inputs")
        if not any((inputs / d["image"]).is_file() for d in registry().values()):
            self.skipTest("缺少本地登记底包，跳过本机制作回放")
        sys.path[:0] = [str(ROOT / "studio"), str(ROOT / "keypatch")]
        import common
        import devices
        import feature_catalog
        import guide

        rows = guide.models()
        counts = dict(local=0, panel=0)
        with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, {
            "LUMAFLASH_CACHE_DIR": scratch, "GODOX_DATA_DIR": scratch, "GODOX_AR_SECRET": "",
        }), patch.object(guide, "pack_path", return_value=Path(scratch) / "absent.zip"):
            for index, (target_id, meta) in enumerate(registry().items()):
                row = rows[target_id]
                for mode in counts:
                    if not row[mode]:
                        continue
                    with self.subTest(target=target_id, mode=mode):
                        source = (inputs / meta["image"]).read_bytes()
                        data = base64.b64encode(source).decode("ascii")
                        fw, _, _ = guide.prepare(dict(id=target_id, mode=mode, data=data))
                        self.assertNotEqual(fw.raw_bytes, source)
                        saved = base64.b64encode(fw.raw_bytes).decode("ascii")
                        readback, _, _ = guide.prepare(dict(id=target_id, mode="file",
                                                            filename=fw.filename, data=saved))
                        self.assertEqual(readback.raw_bytes, fw.raw_bytes)
                        self.replay(index, target_id, meta, readback)
                        variants = []
                        if target_id in feature_catalog.LAMP_STEPS:
                            variants.append({"led_mgr": True})
                        if target_id in feature_catalog.USB_OPTIONAL:
                            variants.append({"usb_trigger": True})
                        # Replay the advanced builder's optional containers too.
                        for selection in variants if mode == "local" else ():
                            module = devices.load(target_id)
                            options = common.normalize_options(module.DEVICE, selection)
                            source = common.checked_source(module.DEVICE, source)
                            with common.local_input_dir(inputs):
                                built, _ = module.apply(source, guide.PROFILE, options=options)
                                common.validate_patch_output(module.DEVICE, source, built, options=options)
                                checks = list(module.verify(built, guide.PROFILE, options=options))
                            self.assertNotEqual(built, fw.raw_bytes)
                            self.assertTrue(checks)
                            self.assertTrue(all(ok for ok, _ in checks), [msg for ok, msg in checks if not ok])
                            variant = inspect_firmware(built, filename=fw.filename)
                            if "usb_trigger" in selection and variant.protocol == "G1":
                                self.assertEqual(variant.expected_pid, 0x2FEA)
                                self.assertEqual(variant.payload_size > 0x10000, target_id in ("x1tc", "x1tn"))
                            self.replay(index, target_id, meta, variant)
                        counts[mode] += 1
        self.assertEqual(counts, {"local": len(rows) - 6, "panel": 5})

    def replay(self, index, target_id, meta, fw):
        path = Path(meta["image"])
        clock = _Clock()
        with patch.object(proto_g1, "time", clock), patch.object(proto_g2, "time", clock), \
                patch.object(proto_g3, "time", clock):
            self.assertTrue(fw.valid, fw.errors)
            self.assertEqual(fw.protocol, EXTENSIONS[path.suffix.lower()])
            # G1 FRI、G2 DFU 也有内置容器。只有 G3 的该字段表示 V2。
            v2 = fw.protocol == "G3" and bool(meta.get("container_builtin"))
            self.assertEqual(fw.g3_is_v2_container, v2)
            # 从登记型号独立生成虚拟 A1，不能用解析结果反向生成预期值。
            model = re.sub("[^A-Za-z0-9]", "", meta["model"]) if v2 else ""
            dev = DeviceInfo(target_id, fw.protocol, fw.expected_vid, fw.expected_pid, "mock",
                             "mock://" + target_id, meta["model"], g3_v2=v2, g3_device_id=model)
            if fw.protocol == "G1":
                tx = MockG1XmegaDevice()
            elif fw.protocol == "G2":
                tx = MockG2Stm32DfuSeDevice(
                    layout="@Internal Flash /0x08000000/12*001Ka,244*001Kg",
                    transfer_size=(1024, 2048, 4096)[index % 3],
                )
            else:
                tx = _TimedHid(clock, v2_mode=v2, device_id=model)
            result = flash_firmware(fw, dev, verify=True, transport=tx)
            self.assertEqual(result["bytes_written"], fw.payload_size)
            if fw.protocol == "G3":
                self.assertEqual(tx.reconstructed_flash(fw.payload_size), fw.payload)
            else:
                self.assertEqual(result["verified"], fw.payload_size)
                if fw.protocol == "G2":
                    self.assertEqual(tx.flash[:0x3000], b"\x55" * 0x3000)
                    offset = fw.base_addr - 0x08000000
                    self.assertEqual(tx.flash[offset:offset + fw.payload_size], fw.payload)
                    self.assertEqual(tx.leave_addr, fw.base_addr)
                else:
                    self.assertEqual(tx.flash[fw.base_addr:fw.base_addr + fw.payload_size], fw.payload)
                    self.assertTrue(tx.zero_dnload_after_start)


if __name__ == "__main__":
    unittest.main()
