"""Exercise the native C.Fn editor, checked record, foreground service and FIFO."""
import unittest

import antireplay
import mode_link
from families import mode_button as radio, x2t_panel, xpro2_panel
from verify_button_lights import Dial
from verify_panel_ui import R, R0, R1, R2


KEY = 0x5261


class Remote(Dial):
    def __init__(self, name, *, lamps=False, ar=True, channel=18, ident=5):
        super().__init__(name, lamps, capture_radio=False, anti_replay=ar)
        s = self.s
        self.regs, self.frames_air = {}, []
        self.ram = s.x2t_ram_base if self.x2 else R
        self.q = self.ram + 0x3400
        self.flags = self.ram + 0x3001
        self.key_row = s.x2t_cfn_orig_count if self.x2 else s.xpro_key_cur
        self.channel = s.id_addr - 1
        self.set(self.channel, channel - 1)
        self.set(s.id_addr, ident)
        self.set(s.flag_addr, 0)
        self.clock = self.word(radio.TABLE + 52)
        self.fifo = self.word(radio.TABLE + 48)
        self.ms = 0

        def wr(cpu, *_):
            self.regs[cpu.reg_read(R0)] = cpu.reg_read(R1) & 255
            self.skip(cpu)

        def burst(cpu, *_):
            if cpu.reg_read(R0) == 0x7f:
                payload = bytes(cpu.mem_read(cpu.reg_read(R1), cpu.reg_read(R2)))
                self.frames_air.append((self.get(s.flag_addr), self.regs.copy(), payload))
            self.skip(cpu)

        self.hook(s.write_reg, wr)
        self.hook(s.x2t_wb_fn if self.x2 else s.xpro_wb_fn, burst)
        self.hook(s.delay_us, self.skip)
        self.hook(s.strobe, self.skip)
        self.call(s.sync_fn, ident)

    def get(self, at):
        return self.uc.mem_read(at, 1)[0]

    def key_edit(self, count):
        self.set(self.cur, self.key_row)
        self.call(self.ok)
        self.require(self.key_row, 1)
        for _ in range(abs(count)):
            self.call(self.cw if count > 0 else self.ccw)
        self.call(self.ok)
        self.require(self.key_row, 0)

    def advance(self, n):
        for _ in range(n):
            self.ms += 5
            if self.clock:
                self.uc.mem_write(self.clock, self.ms.to_bytes(4, "little"))
            self.tick(1)

    def save(self):
        if self.x2:
            src = self.word(x2t_panel.PROFILE + 40)
            self.call(self.s.pack_fn, src)
            self.call(x2t_panel.ENTRIES["panel_pack"], src)
            return bytes(self.uc.mem_read(src, 172))
        src = R + 0x2400
        self.call(xpro2_panel.ENTRIES["panel_pack"], src, 85, 170)
        return bytes(self.uc.mem_read(src, 140))

    def boot(self, record):
        if self.x2:
            self.uc.mem_write(self.word(x2t_panel.PROFILE + 36), record)
            self.call(x2t_panel.ENTRIES["panel_boot"])
        else:
            self.uc.mem_write(R + 0x2400, record)
            self.call(xpro2_panel.ENTRIES["panel_boot"], R + 0x2400)


class Controls(unittest.TestCase):
    def packets(self, d, target, channel=18, ident=5, ar=True):
        d.advance(19)
        self.assertFalse(d.frames_air)
        before = d.uc.mem_read(d.fifo, 4)
        d.advance(16)
        self.assertEqual(d.uc.mem_read(d.fifo, 4), before)
        self.assertEqual(d.get(d.s.flag_addr), target)
        self.assertEqual(d.get(d.q), 0)
        master = antireplay.derive_master_key_128(KEY, salt=mode_link.DOMAIN)
        self.assertEqual([mode for mode, _, _ in d.frames_air], [2]*13*ar + [1]*12 + [0]*12)
        for carrier in range(3 if ar else 2):
            dec = mode_link.Decoder()
            for mode, wr, data in d.frames_air:
                if mode != carrier:
                    continue
                sync = KEY ^ ident if carrier else 50024 // (ident + 1)
                self.assertEqual((wr[4], wr[5]), (sync >> 8, sync & 255))
                if mode == 2:
                    seq = antireplay.unpack_secure_frame(KEY, data, channel=channel, rf_id=ident)
                    self.assertTrue(seq["ok"])
                    data = seq["payload4"]
                self.assertTrue(mode_link.fragment(data))
                dec.feed(data, master, channel, ident, 0)
            self.assertIsNotNone(dec.pending)
            self.assertEqual(dec.pending.target, target)
        d.frames_air.clear()

    def test_persistence_busy_and_cancel(self):
        for name in radio.PORTS:
            with self.subTest(name=name):
                d = Remote(name, lamps=True, channel=32, ident=99)
                d.edit(d.last)
                d.key_edit(1)
                d.key_edit(1)
                self.assertEqual(d.get(d.q), 3)
                saved = d.save()
                self.assertEqual(saved[:2], b"\x55\xaa")
                d.boot(saved)
                self.assertEqual(d.get(d.flags), 16)
                self.assertEqual(d.get(d.q), 0)
                d.advance(40)
                self.assertFalse(d.frames_air)
                d.boot(saved[:-1] + bytes([saved[-1]^1]))
                self.assertEqual(d.get(d.flags), 0)
                d.edit(d.last)
                self.assertTrue(d.get(d.q))
                d.set(d.channel, 3)
                d.advance(30)
                self.assertFalse(d.frames_air)
                self.assertEqual(d.get(d.q), 0)
                d.key_edit(1)
                shot = d.word(radio.TABLE + 40)
                d.set(shot, 8)
                d.advance(152)
                d.set(shot, 0)
                d.advance(36)
                self.assertFalse(d.frames_air)
                self.assertEqual(d.get(d.q), 0)
                d.key_edit(-1)
                d.key_edit(1)
                d.set(shot, 8)
                d.advance(30)
                self.assertFalse(d.frames_air)
                d.set(shot, 0)
                d.advance(16)
                self.assertEqual(len(d.frames_air), 37)

    def test_two_mode_build(self):
        for name in radio.PORTS:
            with self.subTest(name=name):
                d = Remote(name, ar=False, channel=1, ident=0)
                d.edit(d.last)
                d.key_edit(-1)
                self.packets(d, 1, 1, 0, False)
                d.edit(d.last)
                d.edit(d.last)
                self.packets(d, 1, 1, 0, False)

    def test_dial_to_fifo(self):
        for name in radio.PORTS:
            with self.subTest(name=name):
                d = Remote(name)
                self.assertEqual(d.get(d.flags), 0)
                off = d.screen()
                self.assertTrue(any(off))
                d.edit(d.last, stay=True)
                self.assertEqual(d.get(d.flags), 0 if d.x2 else 16)
                self.assertNotEqual(d.screen(), off)
                d.call(d.ok)
                self.assertEqual(d.get(d.flags), 16)
                self.packets(d, 0)
                d.key_edit(-1)
                self.packets(d, 2)
                d.key_edit(2)
                self.packets(d, 1)
                d.edit(d.last)
                self.assertEqual(d.get(d.flags), 0)
                d.key_edit(1)
                d.advance(50)
                self.assertFalse(d.frames_air)


if __name__ == "__main__":
    unittest.main()
