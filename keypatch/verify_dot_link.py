"""Native dot-matrix dial → CC2500 → receiver → settings → independent boot."""
from functools import lru_cache
import unittest

import antireplay
from devices import load
from families import cm0_speedlite as dot, g3_panel, speedlite_pages
import mode_link
from verify_hss import _original
from verify_panel_ui import F, R, R0, R1, R2, SP, _Panel, _image
from verify_saved_panels import Page

KEY = 0x5261
G3 = "v860iin_g3"
MODELS = [*speedlite_pages.TICK, G3]


@lru_cache(maxsize=40)
def build(name, secure=True):
    image = _image(name, anti_replay=secure)
    s = load(name).SPEC
    if name == G3:
        return image, None, None
    raw = _original(name)
    dm = dot._discover_dotmatrix_sites(raw)
    ext = dot._discover_extended_sites(raw, s, dm)
    return image, ext, dot._discover_antireplay_sites(raw, s, dm, ext)


class WriteFault(Page):
    fail = False

    def program(self, cpu, *args):
        if self.fail:
            self.events.append("fault")
            self.done(cpu)
            cpu.reg_write(R0, 1)
        else:
            super().program(cpu, *args)


class Board(_Panel):
    def __init__(self, name, saved=None, *, secure=True):
        image, ext, ar = build(name, secure)
        super().__init__(name, image)
        self.name = name
        self.g3 = name == G3
        s = load(name).SPEC
        self.page = WriteFault(self.uc, name, saved)
        self.regs, self.air = {}, []
        self.uc.mem_map(0x48000000, 0x10000)
        if self.g3:
            entry = s.base + s.image_size + len(g3_panel.asm.CODE)
            dial = g3_panel.dial
            flash = s.anti_replay
            self.screen = F + 0x3FF0
            self.fb, self.length = R + 0x7E4, 1920
            self.rx = F + 0xF35C
            self.read = dot._dec_bl(image, flash.rx_fifo_bl_addr)
            self.mode, self.key, self.role = s.key_flag_addr, 9, R + 0x431
            self.cw, self.ccw = s.cfn_handlers.inc_entry, s.cfn_handlers.dec_entry
            self.channel, self.id = flash.ch_addr, flash.id_addr
            self.busy = R + 0x497
            self.sync = s.sync_fn
            self.set_key = F + 0x11154
            self.hook(s.write_reg, self.write)
            self.hook(flash.write_fifo_fn, self.tx)
            self.hook(flash.read_fifo_fn, self.read_air)
            stops = (*s.cfn_handlers.stubs, *flash.tx_extra_stubs, s.write_cmd, s.delay_us)
        else:
            entry = dot.BASE + s["image_size"]
            dial = speedlite_pages.dial
            self.fb = self.word(entry + dial.OFFSETS["profile"] + 72)
            self.screen, self.length = ext["cfn_entry"], 2016
            self.rx, self.read = ext["rx_a9"], ar["rfifo"]
            self.mode, self.key = ext["key_flag_addr"], ext["key_idx"]
            self.role = s["cfn_idx_ram"] + 1
            self.cw, self.ccw = s["inc_fn"], s["dec_fn"]
            self.channel, self.id = s["settings_base"] + 5, s["settings_base"] + 6
            self.busy = s["busy_ram"]
            self.sync = s["sync_fn"]
            site = image.index(bytes.fromhex("01210278012a07d1")) - 2
            self.set_key = dot.BASE + site - (42 if name.startswith("v1pro") else 34)
            self.hook(s["write_reg"], self.write)
            self.hook(ar["wburst"], self.tx)
            self.hook(ar["rburst"], self.read_air)
            stops = (*s["handler_stubs"], s["write_cmd"], s["delay_us"])
        for fn in stops:
            self.hook(fn, self.skip)
        self.clock = self.word(entry + dial.OFFSETS["radio_profile"] + 28)
        self.last = self.word(entry + dial.OFFSETS["profile"] + 120) + (7 if self.g3 else 8)
        self.index = self.role - 1
        self.uc.mem_write(speedlite_pages.WORK, b"\xb7" * 256)
        self.run(self.page.boot)
        self.page.events.clear()
        self.set(self.role, 3)
        self.set(self.channel, 17)
        self.set(self.id, 5)
        self.ms = 0
        self.radio_writes = []
        self.run(self.sync, 5)

    def write(self, cpu, *_):
        self.regs[cpu.reg_read(R0)] = cpu.reg_read(R1) & 255
        self.skip(cpu)

    def tx(self, cpu, *_):
        if self.g3 or cpu.reg_read(R0) == 0x7f:
            address, size = (R0, R1) if self.g3 else (R1, R2)
            packet = bytes(cpu.mem_read(cpu.reg_read(address), cpu.reg_read(size)))
            self.air.append((self.get(self.mode), self.sync_value(), packet))
            self.radio_writes.append((self.get(self.mode), self.regs.copy(), packet))
        self.skip(cpu)

    def read_air(self, cpu, *_):
        address, size = (R0, R1) if self.g3 else (R1, R2)
        n = cpu.reg_read(size)
        assert len(self.packet) == n
        cpu.mem_write(cpu.reg_read(address), self.packet)
        self.skip(cpu)

    def sync_value(self):
        return (self.regs[4] << 8) | self.regs[5]

    def run(self, addr, *args):
        self.call(addr, *args)
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError((self.name, hex(addr), "stack"))

    def get(self, addr):
        return self.uc.mem_read(addr, 1)[0]

    def display(self, row):
        self.uc.mem_write(self.index - 2, bytes([1, 0, row]))
        self.uc.mem_write(self.fb, bytes(self.length))
        self.run(self.screen)
        return bytes(self.uc.mem_read(self.fb, self.length))

    def edit(self, row, turns=1):
        self.uc.mem_write(self.index - 2, bytes([1, 0, row]))
        self.run(self.set_key)
        assert self.get(self.index-1) == 1
        for _ in range(abs(turns)):
            self.run(self.cw if turns > 0 else self.ccw)
        self.run(self.set_key)
        assert self.get(self.index-1) == 0

    def advance(self, n):
        for _ in range(n):
            self.ms += 5
            self.uc.mem_write(self.clock, self.ms.to_bytes(4, "little"))
            self.run(self.page.tick)

    def listen(self, mode, group=0):
        self.set(self.role, 4)
        self.set(self.mode, mode)
        self.set(R + 0x434 if self.g3 else R + 0xfd, group)
        self.run(self.sync, 5)
        self.page.save()
        self.page.events.clear()

    def receive(self, air):
        for carrier, sync, packet in air:
            if carrier != self.get(self.mode) or sync != self.sync_value():
                continue
            self.packet = packet
            buf = R + 0x1601
            self.run(self.read, buf, 4)
            raw = bytes(self.uc.mem_read(buf, 4))
            if raw[0] == 0xa9:
                self.run(self.rx, *raw[1:])


class DotControls(unittest.TestCase):
    def test_fifo_to_receiver_and_reboot(self):
        # A separate addressed RF stream for each carrier. Exercise the
        # native 12-byte receiver and ordinary FIFO on *every* board.
        for name in MODELS:
            tx = Board(name)
            tx.edit(tx.last)
            for target in range(3):
                if target:
                    tx.edit(tx.key)
                tx.advance(36)
                air, tx.air = tx.air, []
                self.assertEqual(len(air), 37, (name, target))
                key = antireplay.derive_master_key_128(KEY, salt=mode_link.DOMAIN)
                for initial in range(3):
                    with self.subTest(name=name, target=target, initial=initial):
                        rx = Board(name)
                        rx.listen(initial, 3 if rx.g3 else 15)
                        dec = mode_link.Decoder()
                        for carrier, sync, raw in air:
                            if carrier != initial:
                                continue
                            self.assertEqual(sync, KEY ^ 5 if initial else 50024 // 6)
                            if initial == 2:
                                info = antireplay.unpack_secure_frame(KEY, raw, channel=18, rf_id=5)
                                self.assertTrue(info["ok"])
                                raw = info["payload4"]
                            self.assertTrue(mode_link.fragment(raw))
                            dec.feed(raw, key, 18, 5, 0)
                        self.assertIsNotNone(dec.pending)
                        self.assertEqual(dec.pending.target, target)
                        rx.set(rx.busy, 1)
                        rx.receive(air)
                        rx.advance(4)
                        self.assertEqual(rx.get(rx.mode), initial)
                        self.assertFalse(rx.page.events)
                        rx.set(rx.busy, 0)
                        rx.advance(2)
                        self.assertEqual(rx.get(rx.mode), target)
                        self.assertEqual(rx.sync_value(), KEY ^ 5 if target else 50024 // 6)
                        self.assertEqual(bool(rx.page.events), initial != target)
                        rx.page.events.clear()
                        rx.receive(air)
                        rx.advance(40)
                        self.assertFalse(rx.page.events)
                        self.assertFalse(rx.air)
                        self.assertEqual(rx.get(rx.channel), 17)
                        self.assertEqual(rx.get(rx.id), 5)
                        restored = Board(name, rx.page.snapshot())
                        self.assertEqual(restored.get(restored.mode), target)
                        restored.advance(35)
                        self.assertFalse(restored.air)

    def test_disabled_ar_and_write_failure(self):
        for name in MODELS:
            with self.subTest(name=name):
                tx = Board(name)
                tx.edit(tx.last)
                tx.edit(tx.key, -1)
                tx.advance(35)
                self.assertEqual(tx.get(tx.mode), 2)
                legacy = Board(name, secure=False)
                legacy.listen(1)
                legacy.receive(tx.air)
                legacy.advance(4)
                self.assertEqual(legacy.get(legacy.mode), 1)
                self.assertFalse(legacy.page.events)
                rx = Board(name)
                rx.listen(1)
                before = rx.page.snapshot()
                rx.page.fail = True
                rx.receive(tx.air)
                rx.advance(2)
                self.assertIn("fault", rx.page.events)
                self.assertEqual(before, rx.page.snapshot())
                self.assertEqual(rx.get(rx.mode), 1)
                self.assertEqual(rx.sync_value(), KEY ^ 5)
                self.assertFalse(rx.air)

    def test_switch_and_role(self):
        for name in MODELS:
            with self.subTest(name=name):
                d = Board(name)
                self.assertEqual(d.get(d.mode), 0)
                for role in (0, 1, 2, 4, 3):
                    d.set(d.role, role)
                    d.uc.mem_write(d.index-2, bytes([1, 0, 0]))
                    d.run(d.ccw)
                    self.assertEqual(d.get(d.index), d.last + (1 if role == 3 else -1))
                    d.run(d.cw)
                    self.assertEqual(d.get(d.index), 0)
                self.assertTrue(any(d.display(d.last + 1)))
                off = d.display(d.last)
                self.assertTrue(any(off))
                d.edit(d.last)
                self.assertNotEqual(off, d.display(d.last))
                d.advance(19)
                self.assertFalse(d.air)
                d.advance(16)
                self.assertEqual(len(d.air), 37)
                self.assertEqual(d.sync_value(), 50024 // 6)
                again = Board(name, d.page.snapshot())
                again.advance(40)
                self.assertFalse(again.air)
                again.edit(again.key)
                again.advance(40)
                self.assertEqual(again.get(again.mode), 1)
                self.assertEqual(len(again.air), 37)
                again.air.clear()
                again.edit(again.last)
                again.edit(again.key)
                again.advance(40)
                self.assertFalse(again.air)


if __name__ == "__main__":
    unittest.main()
