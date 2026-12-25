"""V100 RC9 slider regression with synthetic call sites in CI and local images offline."""
import unittest
from pathlib import Path

import baselines
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import common
import devices
from devices.v100_thiery_delta import V100_DELTAS, apply_v100_baseline
from families import cm4_v100 as cm


class V100SliderTests(unittest.TestCase):
    def test_redirects_reach_rc9_store_without_factory_image(self):
        # 独立以各机型已核对的 CMP 锚点定位旁路。有本地基线时执行真实 RC9 BL，
        # 检查最终到达的限幅函数及返回地址，以便同时抓到漏补、跳到 BL+2 或跳过 BL。
        for device_id in V100_DELTAS:
            mod = devices.load(device_id)
            spec = mod.SPEC
            ext = spec.ext_sl
            info = V100_DELTAS[device_id]
            have_rc9 = baselines.location(device_id).is_file()
            image = (baselines.read(device_id, info["target_sha256"], info["file_size"])
                     if have_rc9 else bytes(info["file_size"]))
            anchors = [(va, tag) for va, _, _, tag in ext.imm_patches
                       if tag in ("slider01_r2_50->64", "slider01_r0_50->64")]
            self.assertEqual(len(anchors), 3)
            for ar in (False, True):
                opts = mod._effective_opts({"anti_replay": ar})
                _, _, entries = cm._build_speedlight_ext(spec, 0x6B21, opts)
                uc = cm._uc_create(spec, image)
                for va, _, data, _ in entries:
                    uc.mem_write(va, data)
                for va, tag in anchors:
                    with self.subTest(device=device_id, anchor=hex(va), ar=ar):
                        if tag == "slider01_r2_50->64":
                            src, call, store = va + 0x21A, va + 0x114, ext.thiery_unpack_va + 0x1DC
                        else:
                            src, call, store = va + 0xC6, va - 0x14, ext.thiery_unpack_va + 0x1FA
                        if device_id == "v100n" and tag == "slider01_r2_50->64":
                            # N already has the correct Gr branch in RC9. Ensure no patch
                            # touches it, even when CI has no baseline to execute.
                            self.assertFalse(any(addr < src + 4 and addr + len(data) > src
                                                 for addr, _, data, _ in entries))
                            if not have_rc9:
                                continue
                        if not have_rc9:
                            # The redirect is real. Supply only the destination BL in source-only CI.
                            uc.mem_write(call, cm._t_bl(call, store))
                        uc.reg_write(UC_ARM_REG_LR, cm.UC_SENTINEL | 1)
                        uc.emu_start(src | 1, call, 0, 1)
                        self.assertEqual(uc.reg_read(UC_ARM_REG_PC), call)
                        self.assertEqual(uc.reg_read(UC_ARM_REG_LR), cm.UC_SENTINEL | 1)
                        uc.emu_start(call | 1, store, 0, 1)
                        self.assertEqual(uc.reg_read(UC_ARM_REG_PC), store)
                        self.assertEqual(uc.reg_read(UC_ARM_REG_LR), (call + 4) | 1)

    def test_callbacks_with_factory_images(self):
        tested = 0
        for device_id in V100_DELTAS:
            mod = devices.load(device_id)
            path = Path(common.resolve_repo_path(mod.DEVICE["image"]))
            if not path.is_file():
                continue
            tested += 1
            with self.subTest(device=device_id):
                stock = path.read_bytes()
                before = apply_v100_baseline(device_id, stock)
                after, _ = mod.apply(stock, 0x6B21)
                for image, want in ((before, [device_id == "v100n", False, False]),
                                    (after, [True, True, True])):
                    results = []
                    cm._verify_rc9_sliders(mod.SPEC, image, lambda ok, msg: results.append((ok, msg)),
                                           exhaustive=image is after)
                    self.assertEqual([ok for ok, _ in results], want, results)
        if not tested:
            self.skipTest("缺少 V100 原版镜像，未回放完整滑动回调")


if __name__ == "__main__":
    unittest.main()
