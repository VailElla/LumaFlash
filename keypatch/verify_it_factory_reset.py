"""Replay ordinary shutter and local TCM cleanup at the native iT reset exit."""

from itertools import product
import struct
import unittest

from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

from devices import load
from verify_panel_ui import END, _Panel, _original


FIXED = tuple("it30pro" + mount for mount in "scnfol")
DOCK = ("it32", "it32_wz")
STATE = {**dict.fromkeys(FIXED, 0x2001FF28), **dict.fromkeys(DOCK, 0x2001FDB0)}
GR_METER = 0x2001FED0  # Five staged + five committed samples in the Gr arena.


class ITFactoryReset(unittest.TestCase):
    def test_native_reset_retires_shutter_and_local_tcm(self):
        for did, address in STATE.items():
            mod = load(did)
            ext = mod.SPEC.ext
            variants = (
                (dict(tx_gr_scroll=gr, led_mgr=led, native_ttl=ttl)
                 for gr, led, ttl in product((False, True), repeat=3))
                if did in FIXED else ({},)
            )
            for options in variants:
                with self.subTest(device=did, options=options):
                    image = mod.apply(_original(did), 0x5261, options=options or None)[0]
                    u = _Panel(did, image).uc
                    # Seed pending/loaded shutter state, a valid-looking previous local TCM
                    # tuple, and sentinels outside the range owned by this reset.
                    original = bytes((91, 2, 3, 4, 2, 1, 7, 8, 9, 10, 11, 12, 80, 0, 0xA0, 0x99))
                    u.mem_write(address - 1, b"\xA6" + original + b"\xB7")
                    if options.get("tx_gr_scroll"):
                        u.mem_write(GR_METER, bytes(range(1, 11)))
                    words = 9 if ext.fac_rst_pop_orig4 == bytes.fromhex("bde8f08f") else 8
                    stack = 0x2001D600
                    u.mem_write(stack, struct.pack(f"<{words}I", *([0] * (words - 1) + [END | 1])))
                    u.reg_write(UC_ARM_REG_SP, stack)
                    u.emu_start(ext.fac_rst_pop_va | 1, END, count=1600)
                    self.assertEqual(u.reg_read(UC_ARM_REG_PC), END)
                    self.assertEqual(u.reg_read(UC_ARM_REG_SP), stack + 4 * words)
                    self.assertEqual(u.reg_read(UC_ARM_REG_R0), 0x2001FCC0 if did in FIXED else 0x2001FF40)
                    self.assertEqual(u.reg_read(UC_ARM_REG_R1), 0)
                    if options.get("tx_gr_scroll"):
                        self.assertEqual(bytes(u.mem_read(GR_METER, 10)), bytes(10))
                    padding = original[11:12] if did in FIXED else b"\x00"
                    self.assertEqual(bytes(u.mem_read(address - 1, 18)),
                                     b"\xA6" + bytes(11) + padding + bytes(3) + b"\x99\xB7")


if __name__ == "__main__":
    unittest.main()
