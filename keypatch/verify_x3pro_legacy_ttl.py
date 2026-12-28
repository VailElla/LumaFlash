"""Offline X3 Pro S ID=99 camera TTL test with an authorized V1.11 image."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import sys
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

from common import normalize_options
from devices import x3pros
from families import x3pro_panel
from families import x3pros_legacy_ttl_panel_code as legacy_panel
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


class LegacyTtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = _original("x3pros")
        cls.spec = x3pros.SPEC
        cls.codec = ttl.get_spec("x3pros", source_sha=cls.spec.sha256)
        cls.options = {"mode": "id99", "id99_ttl": True}
        cls.image = x3pros.apply(cls.original, 0x5261, cls.options)[0]

    def test_stock_is_byte_identical_with_raw_and_normalized_defaults(self):
        mode_only = {"mode": "id99"}
        normalized = normalize_options(x3pros.DEVICE, mode_only)
        self.assertFalse(normalized["id99_ttl"])
        self.assertTrue(normalized["native_ttl"] and normalized["touch_ui"])
        for opts in (mode_only, normalized, dict(mode_only, id99_ttl=False)):
            with self.subTest(opts=opts):
                img, _ = x3pros.apply(self.original, 0x5261, opts)
                self.assertFalse(x3pro_panel.has_legacy_ttl(self.spec, img))
                self.assertFalse(ttl.detect_native_ttl(img, base=self.spec.base))
                self.assertEqual(sha256(img).hexdigest(), "aff4a649d01eb7cb10bb0ac7e0bf5eac1c2b45cbdb18b5356e33d4b3f77cb96f")
        selected = normalize_options(x3pros.DEVICE, self.options)
        self.assertTrue(selected["id99_ttl"])
        self.assertTrue(x3pro_panel.has_legacy_ttl(self.spec, self.image))
        self.assertTrue(ttl.detect_native_ttl(self.image, base=self.spec.base))
        self.assertEqual(x3pros.apply(self.original, 0x5261, selected)[0], self.image)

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
        q.swipe(240, 560, 0, -90)
        q.tick()
        self.assertFalse(sent)
        before = q.frame()
        q.tap(240, 560)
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
        self.assertNotEqual(before.crop((168, 523, 312, 617)).tobytes(),
                            after.crop((168, 523, 312, 617)).tobytes())
        q.tap(240, 560)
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
        v.call(legacy_panel.ENTRIES["panel_boot"])
        self.assertEqual(bytes(v.u.mem_read(ttl.TTL_PROTO_RAM, 1)), b"\x01")
        v.u.mem_write(ttl.TTL_PROTO_RAM, b"\xff")
        v.call(legacy_panel.ENTRIES["panel_boot"])
        self.assertEqual(bytes(v.u.mem_read(ttl.TTL_PROTO_RAM, 1)), b"\x00")
        v.u.mem_write(ttl.TTL_PROTO_RAM, b"\x01")
        v.call(legacy_panel.ENTRIES["panel_reset"])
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
        for a in (x3pro_panel.TTL_UI, legacy_panel.ENTRIES["panel_step_tick"],
                  ttl.NTTL_INJ_BASE + 8, self.codec.disp_ba_slot):
            changed = bytearray(self.image)
            changed[a - self.spec.base] ^= 1
            self.assertFalse(all(ok for ok, _ in x3pros.verify(bytes(changed), 0x5261)))


if __name__ == "__main__":
    unittest.main()
