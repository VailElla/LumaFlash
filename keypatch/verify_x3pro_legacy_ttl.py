"""Offline X3 Pro S ID=99 camera TTL test with an authorized V1.11 image."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

from common import normalize_options
from devices import load, x3pros
from families import x3pro_panel, x3pro_step_ttl_panel_code
from families.x3pro_family import FORCE_SAVE_RAM, SHADOW_RAM
from verify_hss import _original, _shoe, _Transmitter
import x3pro_native_ttl as ttl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "devices/x3pros/group_controls"))
from board import Board


class Step(Board):
    def call(self, entry, *args, **kwargs):
        e = self.spec.extras
        if entry == self.hw.view_ctor:
            entry = e.step_5a + 0x12E
        elif entry == self.hw.presenter_ctor:
            entry = e.step_5a - 0x5E
        return super().call(entry, *args, **kwargs)


class SharedStepTtl(unittest.TestCase):
    def test_selected_compact_profile_rejects_an_image_missing_the_step_ttl_entry(self):
        for did in x3pro_panel.SITES:
            with self.subTest(model=did):
                device, source = load(did), _original(did)
                options = {"touch_ui": False}
                # Rebuild the former compact layout without its missing TTL
                # menu. It is readable as an older image, but must not satisfy
                # an explicit request for the current compact TTL build.
                with patch.object(x3pro_panel, "wants_step_ttl", return_value=False):
                    old, _ = device.apply(source, 0x5261, options)
                self.assertFalse(x3pro_panel.has_step_ttl(device.SPEC, old))
                self.assertFalse([msg for ok, msg in device.verify(old, 0x5261) if not ok])
                reasons = [msg for ok, msg in device.verify(old, 0x5261, options) if not ok]
                self.assertTrue(any("STEP TTL" in msg for msg in reasons), reasons)

    def test_non_enhanced_ui_controls_the_physical_shoe_on_every_mount(self):
        for did in x3pro_panel.SITES:
            with self.subTest(model=did):
                device = load(did)
                opts = {"touch_ui": False}
                source = _original(did)
                image, _ = device.apply(source, 0x5261, opts)
                spec = device.SPEC
                self.assertTrue(x3pro_panel.has_step_ttl(spec, image))
                self.assertFalse(x3pro_panel.has_legacy_ttl(spec, image))
                checks = device.verify(image, 0x5261, opts)
                self.assertFalse([label for ok, label in checks if not ok])
                board = Step(image, device=did)
                codec = ttl.get_spec(did, source_sha=spec.sha256)
                messages = []

                def capture_spi(cpu, *_):
                    address = cpu.reg_read(UC_ARM_REG_R0)
                    messages.append(bytes(cpu.mem_read(address, cpu.reg_read(UC_ARM_REG_R1))))
                    cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

                # Execute the real UI-to-camera queue and measure its requests;
                # the test substitutes the peripheral, not any menu callback.
                board.cpu.hook_add(UC_HOOK_CODE, capture_spi, begin=codec.hs_master_tx_fn,
                                   end=codec.hs_master_tx_fn)
                area = (246, 523, 351, 617)
                initial = board.frame().crop(area).tobytes()
                self.assertEqual(board.read(ttl.TTL_PROTO_RAM), 0)
                board.tap(295, 560)
                self.assertFalse(messages)
                board.tick(3)
                self.assertEqual(board.read(ttl.TTL_PROTO_RAM), 1)
                self.assertEqual(board.read(FORCE_SAVE_RAM), 1)
                self.assertNotEqual(board.frame().crop(area).tobytes(), initial)
                board.tap(295, 560)
                board.tick(3)
                self.assertEqual(board.read(ttl.TTL_PROTO_RAM), 0)
                self.assertEqual([(len(msg), msg[0], msg[8]) for msg in messages],
                                 [(24, 0xA0, 1), (24, 0xA0, 0)])

                # The additional button must not take over the existing LINK
                # cell. Native reset also clears the TTL preference explicitly.
                board.tap(165, 560)
                board.tick(3)
                self.assertEqual(len(messages), 2)
                tx = _Transmitter(did, image, 0, 1)
                tx.u.mem_write(ttl.TTL_PROTO_RAM, b"\x01")
                entry = x3pro_step_ttl_panel_code.ENTRIES
                tx.call(entry["panel_reset"])
                self.assertEqual(bytes(tx.u.mem_read(ttl.TTL_PROTO_RAM, 1)), b"\x00")
                body = bytearray(image)
                body[x3pro_panel.TTL_UI - spec.base + 8] ^= 2
                self.assertFalse(all(ok for ok, _ in device.verify(bytes(body), 0x5261, opts)))


class LegacyTtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = _original("x3pros")
        cls.spec = x3pros.SPEC
        cls.codec = ttl.get_spec("x3pros", source_sha=cls.spec.sha256)
        cls.options = {"mode": "id99", "touch_ui": False}
        cls.image = x3pros.apply(cls.original, 0x5261, cls.options)[0]

    def test_explicit_stock_shoe_opt_out_and_shared_default(self):
        mode_only = {"mode": "id99", "id99_ttl": False, "led_mgr": False}
        normalized = normalize_options(x3pros.DEVICE, mode_only)
        self.assertNotIn("id99_ttl", normalized)
        self.assertFalse(normalized["native_ttl"])
        self.assertTrue(normalized["touch_ui"])
        for opts in (mode_only, normalized):
            with self.subTest(opts=opts):
                img, _ = x3pros.apply(self.original, 0x5261, opts)
                self.assertFalse(x3pro_panel.has_legacy_ttl(self.spec, img))
                self.assertFalse(ttl.detect_native_ttl(img, base=self.spec.base))
                self.assertEqual(img[0x1D4000:], self.original[0x1D4000:])
                self.assertTrue(all(ok for ok, _ in x3pros.verify(img, 0x5261, opts)))
        selected = normalize_options(x3pros.DEVICE, self.options)
        self.assertTrue(selected["native_ttl"])
        self.assertTrue(x3pro_panel.has_step_ttl(self.spec, self.image))
        self.assertTrue(ttl.detect_native_ttl(self.image, base=self.spec.base))
        self.assertEqual(x3pros.apply(self.original, 0x5261, selected)[0], self.image)
        full = {"mode": "id99", "tx_id": "2"}
        image = x3pros.apply(self.original, 0x5261, full)[0]
        self.assertTrue(ttl.detect_native_ttl(image, base=self.spec.base))
        checks = x3pros.verify(image, 0x5261, full)
        self.assertFalse([msg for ok, msg in checks if not ok])
        self.assertNotEqual(image, self.image)

    def test_step_selector_and_camera_spi(self):
        q = Step(self.image)
        sent = []

        def receive_spi(cpu, _addr, _size, _data):
            pointer = cpu.reg_read(UC_ARM_REG_R0)
            length = cpu.reg_read(UC_ARM_REG_R1)
            sent.append(bytes(cpu.mem_read(pointer, length)))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        q.cpu.hook_add(UC_HOOK_CODE, receive_spi, begin=self.codec.hs_master_tx_fn,
                       end=self.codec.hs_master_tx_fn)
        self.assertFalse(sent)
        before = q.frame()
        q.tap(295, 560)
        self.assertEqual(q.read(ttl.TTL_PROTO_RAM), 0)  # No SPI in input callback.
        self.assertFalse(sent)
        q.write(x3pro_panel.STATE + 15, 1, 1)  # Exposure staging.
        q.tick()
        self.assertFalse(sent)
        q.write(x3pro_panel.STATE + 15, 0, 1)
        q.tick(2)
        self.assertEqual(len(sent), 1)
        self.assertEqual((len(sent[0]), sent[0][0], sent[0][8]), (24, 0xA0, 1))
        self.assertEqual(q.read(ttl.TTL_PROTO_RAM), 1)
        self.assertEqual(q.read(FORCE_SAVE_RAM), 1)
        after = q.frame()
        self.assertNotEqual(before.crop((246, 523, 351, 617)).tobytes(),
                            after.crop((246, 523, 351, 617)).tobytes())
        q.tap(295, 560)
        q.tick(2)
        self.assertEqual(len(sent), 2)
        self.assertEqual((sent[-1][0], sent[-1][8], q.read(ttl.TTL_PROTO_RAM)), (0xA0, 0, 0))

    def test_persist_erased_and_factory_reset(self):
        u = _Transmitter("x3pros", self.image, 0, 1)
        v = _Transmitter("x3pros", self.image, 0, 1)
        u.u.mem_write(ttl.TTL_PROTO_RAM, b"\x01")
        u.call(self.spec.extras.unpack_settings - 0x2E4)  # Existing settings packing.
        record = bytes(u.u.mem_read(SHADOW_RAM, 224))
        v.u.mem_write(SHADOW_RAM, record)
        v.call(x3pro_step_ttl_panel_code.ENTRIES["panel_boot"])
        self.assertEqual(bytes(v.u.mem_read(ttl.TTL_PROTO_RAM, 1)), b"\x01")
        v.u.mem_write(ttl.TTL_PROTO_RAM, b"\xff")
        v.call(x3pro_step_ttl_panel_code.ENTRIES["panel_boot"])
        self.assertEqual(bytes(v.u.mem_read(ttl.TTL_PROTO_RAM, 1)), b"\x00")
        v.u.mem_write(ttl.TTL_PROTO_RAM, b"\x01")
        v.call(x3pro_step_ttl_panel_code.ENTRIES["panel_reset"])
        self.assertEqual(bytes(v.u.mem_read(ttl.TTL_PROTO_RAM, 1)), b"\x00")

    def test_standard_and_linear_metering(self):
        stock = x3pros.apply(self.original, 0x5261, dict(self.options, native_ttl=False))[0]
        for hss in (0, 1):
            with self.subTest(hss=hss):
                def meter(image, protocol):
                    tx = _Transmitter("x3pros", image, proto=protocol, ttl=1)
                    frame = _shoe("x3pros", image, protocol, hss, 1)
                    tx.feed(frame)
                    return frame, tx.fifo
                self.assertEqual(meter(self.image, 0), meter(stock, 0))
                frame, measured = meter(self.image, 1)
                self.assertEqual(frame[0], 0xBA)
                self.assertTrue(any(p[0] == 0xA9 and p[2] == 0xE5 for p in measured))

    def test_identity_optional_build_and_corruption(self):
        for led in (False, True):
            for opts in (self.options, dict(self.options, native_ttl=False),
                         dict(self.options, touch_ui=False)):
                opts = dict(opts, led_mgr=led, group_controls=True, usb_trigger=True)
                with self.subTest(opts=opts):
                    image, _ = x3pros.apply(self.original, 0x5261, opts)
                    for verify_opts in (opts, None):
                        checks = x3pros.verify(image, 0x5261, verify_opts)
                        self.assertTrue(all(ok for ok, _ in checks),
                                        [msg for ok, msg in checks if not ok])
        for a in (x3pro_panel.TTL_UI, x3pro_step_ttl_panel_code.ENTRIES["panel_step_tick"],
                  ttl.NTTL_INJ_BASE + 8, self.codec.disp_ba_slot):
            changed = bytearray(self.image)
            changed[a - self.spec.base] ^= 1
            self.assertFalse(all(ok for ok, _ in x3pros.verify(bytes(changed), 0x5261)))


if __name__ == "__main__":
    unittest.main()
