"""XPro (all mounts): physical C.Fn, independent PIN, SPI and NVM."""
from itertools import product
import unittest

from devices import load
from families import mode_pro, mode_space
from verify_panel_ui import R, R0, R1, R2
from verify_rotary_link import check_air
from verify_xpro_pages import Rotary, BOARDS, panel
from families.cm0_speedlite import _dec_bl


class Sender(Rotary):
    def __init__(self, did, led=False, secure=True, stored=None):
        self.s = s = load(did).SPEC
        self.air, self.regs, self.ms = [], {}, 0
        self.mode = s.flag_addr if did == "xprop" else s.key_flag_addr
        super().__init__(did, led, stored, bus=self, secure=secure)
        if self.is_p:
            self.uc.mem_map(0x48000000, 0x10000)
        self.clock = R + mode_space.BOARDS[did][3]
        self.set(self.channel, 17)
        self.set(self.sb + 9, 5)
        spi = (_dec_bl(self.raw, s.write_reg + 6) if self.is_p else s.ar_spec.spi_wr_va)
        self.hook(spi, self.write)
        self.call(s.xpro_rf_ch_fn if self.is_p else s.ar_spec.set_ch_va, 17)
        self.call(s.sync_fn, 5)

    def reg(self, u, *_):
        self.regs[u.reg_read(R0) & 63] = u.reg_read(R1) & 255
        self.skip(u)

    def strobe(self, u, *_):
        self.skip(u)

    def radio(self, *_):
        pass

    def write(self, u, *_):
        reg = u.reg_read(R0) & 63
        data = bytes(u.mem_read(u.reg_read(R1), u.reg_read(R2)))
        if reg == 63:
            self.air.append((self.byte(self.mode), self.regs.copy(), data))
        else:
            self.regs[reg] = data[0]
        self.skip(u)

    def advance(self, amount):
        for _ in range(amount):
            self.ms += 5
            self.uc.mem_write(self.clock, self.ms.to_bytes(4, "little"))
            self.idle()

    def toggle(self):
        self.turn(self.last-self.begin)

    def rotate(self, n):
        self.turn(self.first-self.begin-1, n)
        if self.byte(self.index) != self.first-1:
            raise AssertionError("KEY dial displaced the native cursor")


class NativePro(unittest.TestCase):
    def test_pages(self):
        for did, led, secure in product(BOARDS, (False, True), (False, True)):
            with self.subTest(board=did, led=led, secure=secure):
                b = Sender(did, led, secure)
                b.select(b.last-b.begin)
                old = b.screen()
                b.toggle()
                self.assertEqual(b.byte(panel.RAM), 16)
                self.assertNotEqual(old, b.screen())
                self.assertFalse(b.air)
                b.advance(19)
                self.assertFalse(b.air)
                b.advance(17)
                check_air(self, b.air, 0x6523, 0, secure=secure)
                b.air.clear()
                b.rotate(secure+1)
                b.advance(36)
                check_air(self, b.air, 0x6523, secure+1, secure=secure)
                self.assertEqual(b.byte(b.mode), secure+1)
                self.assertEqual(b.byte(mode_pro.STATE), 0)
                b.advance(205)
                saved = Sender(did, led, secure, b.image())
                self.assertEqual(saved.byte(panel.RAM), 16)
                self.assertEqual(saved.byte(saved.mode), secure+1)
                saved.advance(36)
                self.assertFalse(saved.air)
                saved.rotate(1)
                saved.advance(36)
                check_air(self, saved.air, 0x6523, 0, secure=secure)
                saved.air.clear()
                saved.rotate(-1)
                saved.advance(36)
                check_air(self, saved.air, 0x6523, secure+1, secure=secure)
                saved.air.clear()
                saved.toggle()
                saved.rotate(1)
                saved.advance(36)
                self.assertFalse(saved.air)
                self.assertFalse(saved.byte(panel.RAM))

    def test_cancel(self):
        for did in BOARDS:
            b = Sender(did)
            b.toggle()
            b.set(b.sb+9, 1)
            b.advance(35)
            self.assertFalse(b.air)
            b.rotate(1)
            b.set(R + panel.SHOE[did][3], 10)
            b.advance(155)
            b.set(R + panel.SHOE[did][3], 0)
            b.advance(35)
            self.assertFalse(b.air)


if __name__ == "__main__":
    unittest.main()
