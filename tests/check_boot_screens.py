"""Offline replay of the native startup paths on all 13 affected main images.

Use GODOX_DATA_DIR=.local/inputs python tests/check_boot_screens.py -v.
Set LUMAFLASH_BOOT_FRAMES to save only the patched LCD captures for inspection.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R8

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT)]

import common
import devices
import x3_preset
from families import boot_screen
from studio.sim import protocol
from studio.sim.panels.base import F, LR, PC, R, R0, R1, LVGL, resource
from studio.sim.panels.x3 import X3
from studio.sim.panels.x3pro import X3Pro
from thumb_encoding import decode_bl

PROFILE = 0xD789


def node(name, original=False):
    return SimpleNamespace(
        device_id=name, firmware_mode="original" if original else "patched",
        store=SimpleNamespace(get_module=devices.load), channel=1, rf_id=0,
        key_enabled=False, anti_replay=False, build_caps={"radio": {}},
        selected_groups=["A", "B", "C"], min_power_tenths=0,
        groups_state={g: dict(mode="M", ttl_comp=0, power_tenths=0, zoom=50)
                      for g in protocol.GROUP_NAMES},
        led_dim=30, led_cct=4500, ttl_protocol="linear",
    )


class Startup(unittest.TestCase):
    def images(self, name):
        module = devices.load(name)
        info = module.DEVICE
        source = common.checked_source(info)
        image, _ = module.apply(source, PROFILE, options=common.normalize_options(info, {}))
        self.assertEqual(len(image), len(source))
        # Verify every edit, including compressed palettes, in both directions.
        installed = boot_screen.transform(name, info["base"], source, [])
        self.assertEqual(boot_screen.transform(name, info["base"], installed), source)
        for addr, _, expected, label in boot_screen._edits(name, source, info["base"]):
            off = addr - info["base"]
            self.assertEqual(image[off:off + len(expected)], expected, label)
            if len(expected) > 1024:
                self.assertFalse(any(expected))
                self.assertNotIn(source[off:off + len(expected)], image)
            corrupt = bytearray(image)
            corrupt[off + len(expected) - 1] ^= 1
            with self.assertRaisesRegex(ValueError, "boot mismatch"):
                boot_screen.transform(name, info["base"], corrupt)
        return source, image

    def save(self, name, frame, size):
        self.assertEqual(frame.size, size)
        self.assertTrue(frame.getbbox(), name)
        if directory := os.environ.get("LUMAFLASH_BOOT_FRAMES"):
            path = Path(directory)
            path.mkdir(parents=True, exist_ok=True)
            frame.save(path / f"{name}.png")

    def test_x3(self):
        for name, site in boot_screen.X3.items():
            with self.subTest(name=name):
                _, image = self.images(name)
                trace = []

                class Start(X3):
                    def _seed(panel):
                        super()._seed()
                        panel.write(R + 0x6D, 0)  # initial setup already completed
                        for pc in (site.screen, site.call + 16, site.call + 20, site.call + 32):
                            panel.hook(pc, lambda u, addr, *_: trace.append(addr))
                        # Run up to the native call to the main page. The X3
                        # adapter continues with that same call and the top bar.
                        entry = site.call + 0xD0
                        self.assertEqual(decode_bl(image, entry, panel.base),
                                         x3_preset._X3_PRESET_MODELS[name]["ret_main"])
                        panel.call(site.call, end=entry)
                        self.assertEqual(panel.read(panel.uc.reg_read(UC_ARM_REG_R8) + 4, 2), 0)
                        self.assertFalse(any(panel.fb))

                panel = Start(node(name), image)
                self.assertEqual(trace, [site.call + i for i in (16, 20, 32)])
                self.save(name, panel.capture().image(), (368, 448))
                panel.close()

    def test_x3_first_boot(self):
        class BeforeMain(Exception):
            """Stop the main-page adapter while the language selector is active."""

        for name, site in boot_screen.X3.items():
            with self.subTest(name=name):
                source, image = self.images(name)

                class FirstBoot(X3):
                    def _seed(panel):
                        super()._seed()
                        panel.write(R + 0x6D, 1)
                        # Pause after writing the original logo timer or the
                        # untouched first-use language selection timer.
                        panel.call(site.call, end=site.call + (16 if panel.stock else 54))
                        timers = panel.uc.reg_read(UC_ARM_REG_R8)
                        self.assertEqual(panel.read(timers + 4, 2), 2300 if panel.stock else 0)
                        self.assertEqual(panel.read(timers + 6, 2), 0 if panel.stock else 6000)
                        panel.call(0x333D4 + panel.delta, 600)
                        panel.call(0x334A4 + panel.delta)
                        frame = panel.capture().image()
                        if panel.stock:
                            self.assertEqual(frame.getbbox(), (53, 188, 315, 260))
                        else:
                            self.assertEqual(frame.getbbox(), (9, 30, 359, 290))
                            self.save(name + "-setup", frame, (368, 448))
                        panel.close()
                        raise BeforeMain

                for original in (True, False):
                    with self.assertRaises(BeforeMain):
                        FirstBoot(node(name, original), source if original else image)

    def test_unlock(self):
        for name, site in boot_screen.LVGL.items():
            with self.subTest(name=name):
                source, image = self.images(name)
                for original in (True, False):
                    panel, tick, service, state, callbacks = self.lvgl(
                        name, source if original else image, original,
                    )
                    trace = []
                    for pc in dict.fromkeys(callbacks):
                        panel.hook(pc, lambda u, addr, *_: trace.append(addr))
                    panel.call(0x352A4 if name == "luxmaster" else 0x576A0)
                    if original:
                        # Positive control. The original logo should be lit
                        # before the ready callback has been dispatched.
                        for _ in range(20):
                            panel.call(tick, 30)
                            panel.call(service)
                        self.assertFalse(trace)
                        self.assertTrue(panel.capture().image().getbbox())
                        for _ in range(60):
                            if panel.read(state):
                                break
                            panel.call(tick, 30)
                            panel.call(service)
                    else:
                        self.assertEqual(trace, [site.ready])
                        for _ in range(3):
                            self.assertFalse(any(panel.capture().data))
                            panel.call(tick, 30)
                            panel.call(service)
                    self.assertEqual(trace, callbacks)
                    self.assertEqual(panel.read(state), 1)
                    if not original:
                        size = (240, 240) if name == "luxmaster" else (320, 172)
                        self.save(name, panel.capture().image(), size)
                    # Match the native unlock prompt and its animation from
                    # the moment controls become available. No input is sent.
                    frames = [panel.capture().digest]
                    for _ in range(8):
                        for _ in range(10):
                            panel.call(tick, 30)
                            panel.call(service)
                        self.assertEqual(panel.read(state), 1)
                        frames.append(panel.capture().digest)
                    if original:
                        expected = frames
                    else:
                        self.assertEqual(frames, expected)
                    panel.close()

    @staticmethod
    def lvgl(name, image, original=False, direct=False):
        # Run startup scatter loading, LVGL, native display and input setup.
        panel = LVGL(node(name, original), image)
        if name == "luxmaster":
            panel.call(0x8188, end=0x825A)
            for pc in (0x2A150, 0x307D8, 0x30818):
                panel.call(pc)
            panel.display(panel.call(0x23214))
            for device in (R + 0x684, R + 0x688):
                panel.hook(panel.word(panel.word(panel.word(device)) + 4))
            panel.write(0x40020410, 0x200, 4)  # power switch
            return panel, 0x337A0, 0x337F4, R + 0x3A2, [F + 0x37244, F + 0x1129C, F + 0x372A4]
        panel.call(panel.word(panel.mod.SPEC.ext.reset_main_lit_va), end=0xC26C)
        for pc in (0x49E9C, 0x504E4, 0x50538):
            panel.call(pc)
        panel.display(panel.call(0x43118))
        panel.write(R + 0x1618, 0x40003000, 4)  # native watchdog handle
        panel.write(R + 0x109, int(direct))
        for address, value in ((0x10A, 1), (0x118, 1), (0xBC, 2), (0xBE4, 3)):
            panel.write(R + address, value)
        panel.hook(panel.word(panel.word(panel.word(R + 0x1058)) + 4))
        # Each of the three unlock widgets runs its own completion callback.
        callbacks = [F + 0x5AF54, F + 0x2D6E8] + [F + 0x5AF9C] * 3
        return panel, 0x535D4, 0x53650, R + 0xBE0, callbacks

    def test_wz_direct(self):
        name = "it32_wz"
        _, image = self.images(name)
        panel, _, _, state, _ = self.lvgl(name, image, direct=True)
        panel.call(0x576A0)
        self.assertEqual(panel.read(state), 1)
        self.assertEqual(panel.read(R + 0xAE, 2), 0x0404)
        panel.call(0x5A160, panel.read(R + 0x828))
        self.save(name + "-direct", panel.capture().image(), (320, 172))
        panel.close()

    @staticmethod
    def pro(name, raw, original):
        board = resource("x3pros/group_controls/board.py")

        class Start(X3Pro):
            def _settle(self, ticks):
                # Hold the start view until the power-on counter is seeded.
                pass

        view = boot_screen.PRO[name].active - 0x2BE
        start = board.BOARDS[name]._replace(view_ctor=view, presenter_ctor=view - 0x94)
        with patch.dict(board.BOARDS, {name: start}):
            return Start(node(name, original), raw)

    def test_pro(self):
        for name in boot_screen.PRO:
            with self.subTest(name=name):
                source, image = self.images(name)
                counter = R + (0xFA6 if name == "x3proo" else 0xF9E)
                for original in (True, False):
                    panel = self.pro(name, source if original else image, original)
                    b = panel.board
                    b.write(counter, 180, 1)
                    self.assertEqual(b.read(b.VIEW + 0x460), 0)  # FLASHPOINT opacity
                    for tick in range(1, 181 if original else 2):
                        b.view_call(0x2C)
                        self.assertEqual(b.read(b.VIEW + 0x45D), 0)  # FLASHPOINT hidden
                        self.assertEqual(b.read(b.VIEW + 0x460), 0)
                        if tick == 90:
                            self.assertTrue(b.frame().getbbox())
                        if original and tick < 180:
                            self.assertFalse(b.read(b.APP + 0x140, 4))
                    self.assertEqual(b.read(counter), 0)
                    self.assertTrue(b.read(b.APP + 0x140, 4))
                    if original:
                        X3Pro._settle(panel, 0)
                        main_view = b.read(b.VIEW, 4)
                    else:
                        self.assertFalse(b.frame().getbbox())
                        X3Pro._settle(panel, 0)
                        self.assertEqual(b.read(b.VIEW, 4), main_view)
                        self.save(name, b.frame(), (480, 640))
                    panel.close()

    def test_pro_status_pages(self):
        # No power-on counter. Inject individual presenter status values and
        # compare the original and patched firmware's actual RGB565 output.
        for name in boot_screen.PRO:
            source, image = self.images(name)
            for status in (0x0D, 0x27, 0x28, 0x2A, 0x2B):
                with self.subTest(name=name, status=status):
                    def report(u, *_):
                        if u.reg_read(R1) == status:
                            u.reg_write(R0, 1)
                            u.reg_write(PC, u.reg_read(LR))

                    for original in (True, False):
                        panel = self.pro(name, source if original else image, original)
                        b = panel.board
                        getter = b.read(b.read(b.PRESENTER, 4) + 20, 4) & ~1
                        b.cpu.hook_add(UC_HOOK_CODE, report, begin=getter, end=getter)
                        b.cpu.ctl_flush_tb()
                        b.view_call(0x2C)
                        self.assertFalse(b.read(b.APP + 0x140, 4))
                        frame = panel.capture()
                        self.assertTrue(any(frame.data))
                        if original:
                            expected = frame.digest
                        else:
                            self.assertEqual(frame.digest, expected)
                        panel.close()


if __name__ == "__main__":
    unittest.main()
