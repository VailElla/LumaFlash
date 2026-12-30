"""X1T-F/O: physical edit/end stops, verified EEPROM and actual radio bytes."""
from itertools import product
import unittest

import antireplay
import mode_link
from families import mode_rotary
from verify_panel_ui import R2
from verify_x1t_pages import Rotary
from verify_x1t_panel import PROFILES, KEY, R, R0, R1, panel


class Transmitter(Rotary):
    def __init__(self, name, *, led=False, secure=True, saved=None):
        super().__init__(name, led=led, ar=secure, stored=saved)
        s = self.s = self.m.SPEC
        self.air = []
        self.regs = {}
        self.hook(s.write_cmd, self.skip)
        self.hook(s.delay_us, self.skip)
        self.hook(self.m.AR_SPEC.spi_wr_va, self.write)
        self.set(self.m.AR_SPEC.cc_init_ch_va, 17)
        self.set(s.settings_base+s.id_idx, 5)
        self.call(self.m.AR_SPEC.set_ch_va, 17)
        self.call(s.sync_fn, 5)
        self.ms = 0

    def capture(self, *_):
        # Let the original serializer call the selected 4/12 byte codec.
        pass

    def write(self, u, *_):
        register = u.reg_read(R0) & 63
        data = bytes(u.mem_read(u.reg_read(R1), u.reg_read(R2)))
        if register == 63:
            self.air.append((self.byte(self.s.key_flag_addr), self.regs.copy(), data))
        else:
            self.regs[register] = data[0]
        self.skip(u)

    def advance(self, n):
        for _ in range(n):
            self.ms += 5
            self.uc.mem_write(R, self.ms.to_bytes(4, "little"))
            self.idle()

    def toggle(self):
        self.turn(self.last-self.begin-1)
        self.call(self.key, 1)

    def dial_mode(self, n):
        self.turn(self.first-1-self.begin, n)
        self.call(self.key, 1)


def check_air(test, events, key, target, *, secure=True):
    test.assertEqual([mode for mode, _, _ in events], [2]*13*secure + [1]*12 + [0]*12)
    material = antireplay.derive_master_key_128(key, salt=mode_link.DOMAIN)
    for carrier in range(3 if secure else 2):
        dec = mode_link.Decoder()
        for mode, wr, raw in events:
            if mode != carrier:
                continue
            test.assertEqual((wr[4] << 8) | wr[5], key ^ 5 if carrier else 50024//6)
            if mode == 2:
                result = antireplay.unpack_secure_frame(key, raw, channel=18, rf_id=5)
                test.assertTrue(result["ok"])
                raw = result["payload4"]
            test.assertTrue(mode_link.fragment(raw))
            dec.feed(raw, material, 18, 5, 0)
        test.assertIsNotNone(dec.pending)
        test.assertEqual(dec.pending.target, target)


class Rotaries(unittest.TestCase):
    def test_link(self):
        for name, led, secure in product(PROFILES, (False, True), (False, True)):
            with self.subTest(name=name, led=led, secure=secure):
                d = Transmitter(name, led=led, secure=secure)
                self.assertFalse(d.byte(panel.RAM) & 16)
                d.toggle()
                self.assertTrue(d.byte(panel.RAM) & 16)
                d.advance(19)
                self.assertFalse(d.air)
                d.advance(16)
                check_air(self, d.air, KEY, 0, secure=secure)
                d.air.clear()
                d.dial_mode(1+int(secure))
                d.advance(36)
                check_air(self, d.air, KEY, 1+int(secure), secure=secure)
                self.assertEqual(d.byte(mode_rotary.Q), 0)
                d.advance(200)  # complete the original delayed C.Fn write
                saved = Transmitter(name, led=led, secure=secure, saved=d.memory())
                self.assertEqual(saved.byte(saved.s.key_flag_addr), 1+int(secure))
                self.assertTrue(saved.byte(panel.RAM) & 16)
                saved.advance(40)
                self.assertFalse(saved.air)
                saved.dial_mode(-1-int(secure))
                saved.advance(35)
                check_air(self, saved.air, KEY, 0, secure=secure)
                saved.air.clear()
                saved.toggle()
                saved.dial_mode(1)
                saved.advance(36)
                self.assertFalse(saved.air)


if __name__ == "__main__":
    unittest.main()
