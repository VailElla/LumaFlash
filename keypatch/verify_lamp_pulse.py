"""Trace addressed D1/D3 edits into local modeling-flash outputs.

The controller's D6 does not set the local flash option. Fixtures explicitly
enable it and enter the native trigger sites. DAC and PWM calls end at stubs.
"""
from __future__ import annotations

import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

import feature_catalog as catalog
from devices import ad200proii_mask as ad200, load
from families import cm4_v100
from verify_lamp_properties import LEVELS
from verify_low_hss import read, run
from verify_manual_receive import RAM, paths
from verify_panel_ui import _image
from verify_studio_cct import modeling_paths

# Flashing byte followed by the independent stop conditions read in the
# existing task after the gate. No sensor or physical threshold is inferred.
TASK_INPUTS = {
    "ad300proii": (0x0CE, (0x0A8, 0x00E, 0x0A7, 0x082)),
    "ad400proii": (0x05E, (0x035, 0x0BC, 0x034, 0x00F)),
    "ad600proii": (0x0D6, (0x0AD, 0x00B, 0x0AC, 0x086)),
    "ad600bmii": (0x142, (0x119, 0x118, 0x0F1)),
}


def capture(cpu, functions):
    """Observe driver arguments and return at the physical output boundary."""
    calls = []

    def stub(u, address, size, data):
        name, registers = functions[address]
        calls.append((name, *(u.reg_read(reg) for reg in registers)))
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for address in functions:
        if address:
            cpu.hook_add(UC_HOOK_CODE, stub, begin=address, end=address)
    return calls


def pwm_calls(u, ext):
    return capture(u, {
        ext.spwm_va: ("set", (UC_ARM_REG_R0,) if ext.mtask_is_bm else (UC_ARM_REG_R0, UC_ARM_REG_R1)),
        ext.led_gpio_fn: ("gpio", (UC_ARM_REG_R2,)),
        ext.poff_va: ("off", ()),
    })


class LampPulse(unittest.TestCase):
    def test_bicolor_head(self):
        # The AD200 Pro II uses its own release and end routines. Head
        # communication stops at the serialized brightness value.
        receivers = [rx for rx in modeling_paths() if rx.did == "ad200proii_mask"]
        self.assertEqual(len(receivers), 2)
        for rx in receivers:
            u = rx.cpu
            for offset, timer in ((0x804, 0xE100), (0x84C, 0xE200), (0x924, 0xE300)):
                u.mem_write(RAM + offset, (RAM + timer).to_bytes(4, "little"))
            for addr, value in ((ad200.SETTINGS_ADDR + 4, 2), (ad200.RAM_LAMP_SW, 4),
                                (ad200.RAM_HEAD_STATE + 6, 1), (RAM + 0x1CF, 1)):
                rx.put(addr, value)
            capture(u, {k: ("head", ()) for k in (0x08011F86, 0x08011D4C, 0x08013870)})
            for entry in (0x0800F3E2, 0x0801A120):
                for level in (85, 25, 10, 55, 100):
                    with self.subTest(rx=hex(rx.entry), entry=hex(entry), level=level):
                        rx.send(10, 0xD3, 1)
                        rx.send(10, 0xD1, level)
                        rx.send(11, 0xD1, 42)
                        rx.send(10, 0xD8, 42)
                        run(u, ad200.FN_MTASK)
                        self.assertEqual(read(u, ad200.RAM_HEAD6_LED, 2), 0)
                        run(u, entry, entry + 30)
                        self.assertEqual(read(u, ad200.RAM_HEAD6_LED, 2), level)
                        self.assertEqual(read(u, ad200.RAM_FLASHING), 1)
                        run(u, ad200.FN_END_FLASH)
                        self.assertEqual(read(u, ad200.RAM_HEAD6_LED, 2), 0)
                        self.assertEqual(read(u, ad200.RAM_FLASHING), 0)
                        self.assertEqual(rx.read(), (level, 1, 42))

    def test_dac(self):
        devices = catalog.V100 | catalog.V480
        self.assertEqual(len(devices), 13)
        for did in sorted(devices):
            spec = load(did).SPEC.ext_sl
            image = _image(did, led_flash_mode=True)
            handlers = list(paths(did, image))
            self.assertTrue(handlers and spec.fire_blank_hooks)
            self.assertEqual((spec.mod_lvl_ram, spec.mod_on_ram), tuple(RAM + n for n in LEVELS[did]))
            for p in handlers:
                u = p.cpu
                calls = capture(u, {
                    spec.dac_set_val_va: ("set", (UC_ARM_REG_R0, UC_ARM_REG_R2)),
                    spec.dac_enable_bl: ("enable", (UC_ARM_REG_R0,)),
                    spec.dac_disable_bl: ("disable", (UC_ARM_REG_R0,)),
                })
                u.mem_write(spec.ext_sram, bytes((0, 1, 0, cm4_v100.EXT_INIT_MAGIC)))
                dark = [("set", spec.dac_ch, 0), ("disable", spec.dac_ch)]
                for hook in spec.fire_blank_hooks:
                    for dim in (1, 55, 100):
                        with self.subTest(device=did, entry=hex(hook.cmp1_va), dim=dim):
                            p.send(10, 0xD3, 1)
                            p.send(10, 0xD1, dim)
                            p.send(11, 0xD1, 35)
                            level = (dim - 1) // 10
                            self.assertEqual(p.read(spec.mod_lvl_ram), level)
                            target = p.read(spec.ramp_tbl_va + level)
                            lit = [("set", spec.dac_ch, target), ("enable", spec.dac_ch)]
                            calls.clear()
                            run(u, spec.mod_tick_va)
                            self.assertEqual(calls, dark)
                            calls.clear()
                            run(u, hook.cmp1_va, hook.skip_va, {UC_ARM_REG_R0: 1})
                            self.assertEqual(calls, lit)
                            self.assertEqual(p.read(spec.ext_sram + 2), cm4_v100.LED_FLASH_HOLD_TICKS)
                            for count in reversed(range(cm4_v100.LED_FLASH_HOLD_TICKS)):
                                calls.clear()
                                run(u, spec.mod_tick_va)
                                self.assertEqual(calls, lit if count else dark)
                                self.assertEqual((p.read(spec.ext_sram + 2), p.read(spec.mod_lvl_ram)), (count, level))
                            p.send(10, 0xD3, 0)
                            calls.clear()
                            run(u, hook.cmp1_va, hook.skip_va, {UC_ARM_REG_R0: 1})
                            self.assertEqual((calls, p.read(spec.ext_sram + 2)), ([], 0))

    def test_pwm(self):
        self.assertEqual(set(TASK_INPUTS), (catalog.PRO_II - {"ad200proii_mask"}) | {"ad600bmii"})
        for did, (flashing, stops) in TASK_INPUTS.items():
            spec = load(did).SPEC
            ext = spec.ext
            image = _image(did, led_flash_mode=True)
            handlers = list(paths(did, image))
            self.assertTrue(handlers and ext.trig_sites)
            for p in handlers:
                u = p.cpu
                u.mem_write(spec.settings_addr + 4, b"\x02")
                calls = pwm_calls(u, ext)
                target = ext.mod_state_ram + ext.target_pct_off

                def tick():
                    calls.clear()
                    run(u, ext.mtask_fn_va)
                    return calls.copy()

                for entry, _, stop in ext.trig_sites:
                    for dim, color in ((85, 28), (25, 55), (100, 60), (10, 42)):
                        with self.subTest(device=did, rx=hex(p.entry), entry=hex(entry), dim=dim):
                            u.mem_write(ext.supp_ram, bytes(2))
                            p.send(10, 0xD3, 1)
                            self.assertEqual(tick(), [("off",)])
                            p.send(10, 0xD1, dim)
                            p.send(11, 0xD1, 35)
                            p.send(10, 0xD8, color)
                            p.send(11, 0xD8, 37)
                            self.assertEqual(p.read(RAM + LEVELS[did][0]), dim)
                            if dim != 100:
                                self.assertEqual(tick(), [("off",)])
                            calls.clear()
                            run(u, entry, stop, {UC_ARM_REG_R0: 2})
                            pwm = ("set", p.read(ext.ct_ram + dim)) if ext.mtask_is_bm else ("set", dim, color - 28)
                            lit = ([("gpio", 1)] if ext.led_gpio_fn else []) + [pwm]
                            self.assertEqual(calls, lit)
                            self.assertEqual((read(u, ext.supp_ram, 2), p.read(target)), (50, dim))
                            for count in reversed(range(50)):
                                observed = tick()
                                self.assertEqual(read(u, ext.supp_ram, 2), count)
                                self.assertEqual(observed, lit if count else [("off",)])
                                self.assertEqual(p.read(target), dim)
                            p.send(10, 0xD3, 0)
                            calls.clear()
                            run(u, entry, stop, {UC_ARM_REG_R0: 2})
                            self.assertEqual((calls, read(u, ext.supp_ram, 2)), ([], 0))
                    p.send(10, 0xD3, 1)
                    for flag in stops:
                        with self.subTest(device=did, rx=hex(p.entry), entry=hex(entry), flag=hex(flag)):
                            u.mem_write(RAM + flag, b"\x01")
                            calls.clear()
                            run(u, entry, stop, {UC_ARM_REG_R0: 2})
                            self.assertEqual(calls, [("off",)])
                            self.assertEqual(tick(), [("off",)])
                            u.mem_write(RAM + flag, b"\x00")
                            self.assertEqual(read(u, ext.supp_ram, 2), 0)
                            self.assertEqual(tick(), [("off",)])
                    run(u, entry, stop, {UC_ARM_REG_R0: 2})
                    p.send(10, 0xD3, 0)
                    self.assertEqual(tick(), [("off",)])
                    self.assertEqual(read(u, ext.supp_ram, 2), 0)
                    p.send(10, 0xD3, 1)
                    self.assertEqual(tick(), [("off",)])
                    # A physical flashing input can hold the output beyond
                    # the last countdown tick. A falling edge must end it.
                    u.mem_write(RAM + flashing, b"\x01")
                    self.assertEqual(tick()[-1][0], "set")
                    u.mem_write(RAM + flashing, b"\x00")
                    self.assertEqual(tick(), [("off",)])

    def test_unchanged_cont_and_inter(self):
        # Compare all calls, selected levels and hold counters against the
        # same build without the optional gate, including the BM II fade.
        for did, (flashing, _) in TASK_INPUTS.items():
            spec = load(did).SPEC
            ext = spec.ext
            traces = []
            for enabled in (False, True):
                image = _image(did, led_flash_mode=enabled)
                p = next(paths(did, image))
                u = p.cpu
                calls = pwm_calls(u, ext)
                result = []
                for mode in (0, 1):
                    u.mem_write(spec.settings_addr + 4, bytes([mode]))
                    p.send(10, 0xD3, 1)
                    p.send(10, 0xD1, 30)
                    p.send(10, 0xD8, 42)
                    for n in range(210):
                        u.mem_write(RAM + flashing, bytes([int(75 <= n < 78)]))
                        if n == 70:
                            p.send(10, 0xD1, 10)
                        if n == 200:
                            p.send(10, 0xD3, 0)
                        calls.clear()
                        run(u, ext.mtask_fn_va)
                        result.append((tuple(calls), read(u, ext.supp_ram, 2),
                                       p.read(ext.mod_state_ram + ext.target_pct_off)))
                traces.append(result)
            with self.subTest(device=did):
                self.assertTrue(any(("off",) in r[0] for r in traces[0]))
                self.assertTrue(any(any(k[0] == "set" for k in r[0]) for r in traces[0]))
                for i, (old, new) in enumerate(zip(*traces, strict=True)):
                    self.assertEqual(new, old, i)


if __name__ == "__main__":
    unittest.main()
