"""Replay optical disable and native settings storage on V100, V480 and V1mid."""

import itertools
import struct
import unittest

from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

import common
from devices import load
from families import cm4_v100 as cm, compact_preferences as prefs, shutter, shutter_code
from verify_panel_ui import _Panel, _original


# Independently observed RAM addresses, in native page order:
# optical (14), display (75), TCM (77 or 78), units (47), optional optical mirror (46).
FIELDS = {
    "v100c": (0x20000596, 0x2000133D, 0x2000133F, 0x20001340, 0x2000133E),
    "v100n": (0x20000556, 0x20001300, 0x20001302, 0x20001303, 0x20001301),
    "v100s": (0x20000598, 0x20001340, 0x20001342, 0x20001343, 0x20001341),
    "v100f": (0x20000548, 0x200012F0, 0x200012F2, 0x200012F3, 0x200012F1),
    "v100o": (0x20000592, 0x2000133C, 0x2000133D, 0x2000133E, None),
    "v1midc": (0x200005EE, 0x200013B1, 0x200013B2, 0x200013B3, None),
    "v1mido": (0x200005EA, 0x200013B4, 0x200013B5, 0x200013B6, None),
    "v480c": (0x200005F2, 0x200013B6, 0x200013B7, 0x200013B8, None),
    "v480n": (0x200005AE, 0x20001379, 0x2000137A, 0x2000137B, None),
    "v480s": (0x200005F0, 0x200013B9, 0x200013BA, 0x200013BB, None),
    "v480f": (0x200005A0, 0x20001369, 0x2000136A, 0x2000136B, None),
    "v480o": (0x200005EA, 0x200013B1, 0x200013B2, 0x200013B3, None),
}


def panel(did, image):
    board = _Panel(did, image)
    if did in prefs.RC9:
        board.uc.mem_map(0x20080000, 0x80000)  # V100 extension SRAM
    return board


class OpticalSettings(unittest.TestCase):
    def test_layout(self):
        for did, (mode, decimal, tcm, _, mirror) in FIELDS.items():
            with self.subTest(device=did):
                spec = load(did).SPEC
                ext = spec.ext_sl
                self.assertEqual((ext.opt_mode_ram, ext.dec_mode_ram), (mode, decimal))
                self.assertEqual(ext.ph_set_off, None if mirror is None else mirror - spec.settings_base)
                self.assertEqual(shutter.LOCAL_METER[did][3], tcm)

    def test_native_round_trip(self):
        for did, fields in FIELDS.items():
            for gr in ((True, False) if did in prefs.RC9 else (False,)):
                with self.subTest(device=did, gr=gr):
                    self.replay(did, fields, gr)

    def test_factory_reset_clears_shutter_preparation_and_local_tcm(self):
        # Execute the actual firmware's reset epilogue. The separate
        # V100 decoder and receiver bytes remain undisturbed.
        for did in sorted(set(shutter.COMPACT) | set(FIELDS).intersection(shutter.SITES)):
            mod = load(did)
            spec, ext = mod.SPEC, mod.SPEC.ext_sl
            if ext.is_v100:
                builds = ({"tx_gr_scroll": gr, "led_mgr": led} for gr, led in itertools.product((False, True), repeat=2))
                state = shutter.SITES[did].state
            else:
                builds = ({},)
                state = shutter.COMPACT[did].state
            stock = _original(did)
            for options in builds:
                with self.subTest(device=did, options=options):
                    image = mod.apply(stock, 0x5261, options=options)[0]
                    u = cm._uc_create(spec, image)
                    if ext.is_v100:
                        u.mem_map(0x10000000, 0x10000)
                    seed = bytes.fromhex("78563412030144120105a4ff3200a017")
                    u.mem_write(state, seed)
                    mask = struct.unpack_from("<H", ext.freset_ret_orig4, 2)[0]
                    count = mask.bit_count()
                    sp = cm.UC_STACK - count * 4
                    u.reg_write(UC_ARM_REG_SP, sp)
                    u.reg_write(UC_ARM_REG_LR, cm.UC_SENTINEL | 1)
                    if mask & 0x8000:
                        u.mem_write(sp + (count - 1) * 4, struct.pack("<I", cm.UC_SENTINEL | 1))
                    u.emu_start(ext.freset_ret_va | 1, cm.UC_SENTINEL, count=500)
                    self.assertEqual(u.reg_read(UC_ARM_REG_PC), cm.UC_SENTINEL)
                    expected = bytearray(16)
                    if ext.is_v100:
                        for unrelated in (11, 15):
                            expected[unrelated] = seed[unrelated]
                    self.assertEqual(bytes(u.mem_read(state, len(expected))), bytes(expected))
                    # Re-enabling the ordinary TCM setting after a reset
                    # must not publish the prior exposure's working sample.
                    sample = shutter.LOCAL_METER[did][1]
                    u.mem_write(sample, b"\x4a")
                    u.reg_write(UC_ARM_REG_SP, cm.UC_STACK)
                    u.reg_write(UC_ARM_REG_LR, cm.UC_SENTINEL | 1)
                    u.reg_write(UC_ARM_REG_R0, 1)
                    tcm = shutter_code.MODULES[did, options.get("tx_gr_scroll", False)][0]["shot_tcm"]
                    u.emu_start(tcm | 1, cm.UC_SENTINEL, count=500)
                    self.assertEqual(u.reg_read(UC_ARM_REG_PC), cm.UC_SENTINEL)
                    self.assertEqual(u.mem_read(sample, 1)[0], 0x4A)

    def replay(self, did, fields, gr):
        mod = load(did)
        ram = mod.SPEC.ext_sl.ext_sram
        if did in prefs.RC9:
            pack, unpack, _ = prefs.RC9[did]
            options = {"tx_gr_scroll": gr}
            effective = mod._effective_opts(options)
        else:
            _, pack, unpack, _ = prefs.LAYOUT[did]
            options = {}
            effective = common.normalize_options(mod.DEVICE)
        image = mod.apply(_original(did), 0xD789, options=options)[0]
        _, labels, _ = cm._build_speedlight_ext(mod.SPEC, 0xD789, effective)
        # Gr replaces the V100 top bar. The ordinary layout has both paths.
        hooks = ("apply_opt_hide",) if gr else ("apply_opt_hide", "update_badges")
        offsets = (14, 75, 78 if did.endswith("s") else 77, 47, 46)
        addresses = tuple(addr for addr in fields if addr is not None)
        for hook, hide, mode, decimal, tcm in itertools.product(
            hooks, range(2), range(3), range(2), range(2)
        ):
            with self.subTest(hook=hook, hide=hide, mode=mode, decimal=decimal, tcm=tcm):
                src = panel(did, image)
                page = src.word(((unpack - 8) & ~3) + 4 * src.uc.mem_read(unpack - 12, 1)[0])
                src.set(ram + 3, cm.EXT_INIT_MAGIC)
                src.set(ram + 0x13, cm.PERSIST_MAGIC)
                src.set(ram + 0x10, 1)
                src.set(ram + cm.AR_OFF_FLAG, 1)
                src.set(ram + 0x11, hide)
                for addr, value in zip(addresses, (mode, decimal, tcm, 1, mode)):
                    src.set(addr, value)
                src.call(labels[hook])
                optical = 0 if hide else mode
                expected = (optical, decimal, tcm, 1, optical)[:len(addresses)]
                self.assertEqual(tuple(src.uc.mem_read(a, 1)[0] for a in addresses), expected)
                src.call(pack - 10, page)
                data = src.uc.mem_read(page, 80)
                saved = [data[i] for i in offsets[:len(addresses)]]
                if did == "v100s":
                    # RC9 S shares byte 78 between TCM and the extension flags.
                    saved[2] &= 31
                self.assertEqual(tuple(saved), expected)
                dst = panel(did, image)
                dst.uc.mem_write(page, bytes(data))
                dst.call(unpack - 16)
                self.assertEqual(tuple(dst.uc.mem_read(a, 1)[0] for a in addresses), expected)
                self.assertEqual(dst.uc.mem_read(ram + 0x10, 2), bytes([1, hide]))
                self.assertEqual(dst.uc.mem_read(ram + cm.AR_OFF_FLAG, 1)[0], 1)


if __name__ == "__main__":
    unittest.main()
