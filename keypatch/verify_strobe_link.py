"""X2T hardware FIFO bytes through ten native studio IRQs and settings services."""
from functools import lru_cache
import unittest

import antireplay
from verify_hss import _original
from verify_manual_receive import SLOTS as POWER, ev, expected
from devices import load
from families import mode_strobe as link, studio_lamp
from verify_button_link import Remote
from verify_legacy_lamp import BOARDS as DRIVERS
from verify_panel_ui import _Panel, _image, R, F, R0, R1, R2, PC, SP


# Receiver FIFO below the existing secure wrapper and CC2500 register write.
SPI = {
    "ad100": (0xCC98, 0xCD32), "ad200": (0xCA08, 0xCAA2),
    "ad200a": (0xC838, 0xC8D2), "ad200_v1": (0xC0F4, 0xC06E),
    "ad300": (0xC3E0, 0xC47A), "ad400": (0xE168, 0xE1FA),
    "ad600pro": (0xE1A4, 0xE10E), "ad1200": (0xE1C0, 0xE252),
    "ad600bm_g3": (0xDA18, 0xDAAA), "p2400": (0x136CC, 0x13770),
}
# Save task, unlock, program, lock and decode.
RECORD = {
    "ad100": (0x97F8, 0x7284, 0x7208, 0x71F4, 0xAD80),
    "ad200": (0x9B38, 0x6CFC, 0x6C80, 0x6C6C, 0xCCC8),
    "ad300": (0x98EC, 0x6B58, 0x6ADC, 0x6AC8, 0xABA8),
    "ad600bm_g3": (0xA6B8, 0x7C08, 0x7B8C, 0x7B78, 0xDE40),
    "p2400": (0xE57C, 0xB0DC, 0xB058, 0xB044, 0x13D14),
}


@lru_cache(maxsize=20)
def build(name, secure):
    m = load(name)
    return m._PANEL.split(_image(name, anti_replay=secure, led_flash_mode=False))


@lru_cache(maxsize=6)
def packets(goal, *, again=False):
    d = Remote("x2tc")
    d.edit(d.last)
    if again:
        d.advance(38)
        d.frames_air.clear()
        d.edit(d.last)
        d.edit(d.last)
    if goal:
        d.key_edit(goal)
    d.advance(38)
    assert len(d.frames_air) == 37
    return d.frames_air


class Head(_Panel):
    def __init__(self, name, secure=True):
        self.name = name
        super().__init__(name, build(name, secure))
        self.regs, self.eeprom, self.writes = {6: 4, 8: 0}, {}, []
        self.fault = False
        self.b = b = link.BOARDS[name]
        self.lamp = h = studio_lamp.PACK if name == "p2400" else studio_lamp.HEADS[name]
        self.uc.mem_map(0x48000000, 0x20000)
        self.uc.mem_map(0x50000000, 0x20000)
        irq, _, strobe, delay, *_ = DRIVERS[name]
        self.irq = irq
        self.hook(strobe, self.skip)
        self.hook(delay, self.skip)
        self.hook(h.task[1], self.skip)
        if name in ("ad600pro", "ad200_v1"):
            m = load(name)
            self.hook(m.SPEC.delay_us, self.skip)
            self.hook(m.AR_SPEC.spi_wr_va, self.skip)
        elif hasattr(load(name), "SPEC"):
            self.hook(load(name).SPEC.delay_us, self.skip)
        self.hook(SPI[name][1], self.reg)
        self.hook(SPI[name][0], self.read_air)
        if name in link.EEPROM:
            e = link.EEPROM[name]
            self.hook(e, self.read_byte)
            self.hook(e+12, self.save_byte)
        else:
            unlock, write, lock = RECORD[name][1:4] if name in RECORD else link.SNAPSHOT[name]
            self.hook(unlock, self.skip)
            self.hook(write, self.save_word)
            self.hook(lock, self.skip)
            page = link.SLOTS[name][3] if name in RECORD else 0x1E000
            self.uc.mem_write(F+page, b"\xff" * 2048)
        self.uc.mem_write(R+b.state, b"\xa5" * 64)
        self.uc.reg_write(SP, self.stack)
        self.uc.emu_start(self.word(F+h.start), F+0x30C0, count=64)
        assert self.uc.reg_read(PC) == F+0x30C0
        assert not any(self.uc.mem_read(R+b.state, 64))
        self.set(R+b.role, 1)
        self.set(R+b.channel, 17)
        self.set(R+b.ident, 5)
        self.set(R+b.busy, 0)
        self.set(R+b.mode, 0)
        self.apply()
        self.idle()

    def read_byte(self, cpu, *_):
        cpu.reg_write(R0, self.eeprom.get(cpu.reg_read(R0), 0xff))
        self.skip(cpu)

    def save_byte(self, cpu, *_):
        p = cpu.reg_read(R0)
        assert p == 0x27
        self.writes.append(p)
        if not self.fault:
            self.eeprom[p] = cpu.reg_read(R1)
        self.skip(cpu)

    def save_word(self, cpu, *_):
        p = cpu.reg_read(R1)
        assert cpu.reg_read(R0) == 2 and not p & 3
        assert F + 0x1D000 <= p < F + 0x20000
        assert bytes(cpu.mem_read(p, 4)) == b"\xff"*4
        self.writes.append(p)
        if not self.fault:
            cpu.mem_write(p, cpu.reg_read(R2).to_bytes(4, "little"))
        cpu.reg_write(R0, int(self.fault))
        self.skip(cpu)

    def reg(self, cpu, *_):
        self.regs[cpu.reg_read(R0)] = cpu.reg_read(R1) & 255
        self.skip(cpu)

    def read_air(self, cpu, *_):
        dst, count = (R1, R2) if self.name in ("ad600pro", "ad200_v1") else (R0, R1)
        size = cpu.reg_read(count)
        assert size == len(self.packet), (self.name, size, self.packet)
        cpu.mem_write(cpu.reg_read(dst), self.packet)
        self.packet = None
        self.skip(cpu)

    def get(self, offset):
        return self.uc.mem_read(R+offset, 1)[0]

    def apply(self):
        if self.name in ("ad600pro", "ad200_v1"):
            self.call(load(self.name).AR_SPEC.set_ch_va, self.get(self.b.channel))
        self.call(self.b.sync, self.get(self.b.ident))

    def idle(self):
        site = self.lamp.task[0]
        self.call(site, end=site+4)
        if self.name in RECORD:
            self.call(RECORD[self.name][0])
            self.call(site, end=site+4)
        assert self.uc.reg_read(SP) == self.stack

    def restart(self):
        # Run the corresponding decoder against a fresh SRAM image.
        name = self.name
        other = Head(name)
        if name in link.EEPROM:
            other.eeprom.update(self.eeprom)
            start = 0xAC64 if name == "ad200a" else 0xA354
            other.call(start, end=start+34)
        elif name in link.SNAPSHOT:
            base = F + 0x1E000
            other.uc.mem_write(base, bytes(self.uc.mem_read(base, 2048)))
            other.uc.mem_write(R+self.b.state, bytes(64))
            other.idle()
        else:
            _, slot, shadow, page, size, stride, _ = link.SLOTS[name]
            record = self.uc.mem_read(F+page+self.get(slot)*stride, size)
            other.uc.mem_write(R+shadow, bytes(record))
            pc = RECORD[name][-1]
            if name in ("ad100", "ad300"):
                other.call(pc, end=pc+4)
            else:
                other.call(pc)
        return other.get(self.b.mode)

    def check_manual(self, mode):
        # A separate addressed M command, independent of the control payload.
        d = self.name
        if d == "p2400":
            mem = {R+0x1d4: 10, R+0x10b: 11, R+0x24e: 1, R+0x24f: 1, R+0x46f: 255}
        elif d == "ad600bm_g3":
            mem = {R+0x11f: 1}
        else:
            mem = ev._arm(d, _original(d))[3]
        for address, value in mem.items():
            self.set(address, value)
        for i, pair in enumerate(((0xb1, 1), (0xbc, 30))):
            packet = bytes([0xa9, 10, *pair])
            self.packet = (antireplay.pack_secure_frame(0x5261, packet, 145+i, channel=18, rf_id=5)
                           if mode == 2 else packet)
            self.call(self.irq)
            assert self.packet is None
        return self.get(POWER.get(d, 0x1816))

    def send(self, goal, *, again=False):
        b = self.b
        for mode, wr, packet in packets(goal, again=again):
            if mode != self.get(b.mode):
                continue
            assert (self.regs[4], self.regs[5]) == (wr[4], wr[5])
            self.packet = packet
            self.call(self.irq)
            assert self.packet is None
            assert self.uc.reg_read(SP) == self.stack


class Strobes(unittest.TestCase):
    def test_p2400_mode_cursor_after_receive(self):
        # The separate display controller owns the atlas. Observe the real
        # C.Fn draw commands and cursor position before that boundary.
        model = load("p2400")
        for initial in range(3):
            for goal in range(3):
                head = Head("p2400")
                head.set(R + head.b.mode, initial)
                head.apply()
                head.send(goal)
                head.idle()
                self.assertEqual(R + head.b.mode, model._KEY_FLAG_ADDR)
                state = bytes(head.uc.mem_read(model._KEY_FLAG_ADDR, 1))
                self.assertEqual(state, bytes([goal]))
                for language in range(2):
                    for edit in range(2):
                        with self.subTest(initial=initial, goal=goal, language=language, edit=edit):
                            fills, blits = model._trace_tft_calls(
                                build("p2400", True), F + 0xE62C,
                                ram_init={
                                    R + 0x110: bytes([1]), R + 0x1EA: bytes([20]),
                                    R + 0x1E9: bytes([edit]), R + 0x183D: bytes([language]),
                                    model._KEY_FLAG_ADDR: state,
                                },
                            )
                            x, y, w, h = (134, 85, 10, 17) if edit else (139, 90, 8, 8)
                            rows = [b[5] for b in blits if b[4] == x and b[6:8] == (w, h)]
                            self.assertEqual(rows, [y + 34 * goal])
                            ar = [f for f in fills if f[3:6] == (2, 2, 0xFFFF)
                                  and 70 <= f[1] <= 96 and 159 <= f[2] <= 173]
                            self.assertEqual(len(ar), 36)

    def test_irq(self):
        for name in SPI:
            for initial in range(3):
                for target in range(3):
                    with self.subTest(name=name, initial=initial, target=target):
                        d = Head(name)
                        b = d.b
                        d.set(R+b.mode, initial)
                        d.apply()
                        d.send(target)
                        self.assertEqual(d.get(b.mode), initial)
                        d.set(R+b.busy, 1)
                        d.idle()
                        self.assertEqual(d.get(b.mode), initial)
                        self.assertFalse(d.writes)
                        d.set(R+b.busy, 0)
                        d.idle()
                        self.assertEqual(d.get(b.mode), target)
                        self.assertEqual(bool(d.writes), initial != target)
                        self.assertEqual((d.regs[4] << 8) | d.regs[5], 0x5261 ^ 5 if target else 50024//6)
                        self.assertEqual((d.get(b.channel), d.get(b.ident), d.get(b.role)), (17, 5, 1))
                        if d.writes:
                            self.assertEqual(d.restart(), target)
                        d.writes.clear()
                        d.send(target)
                        d.idle()
                        self.assertFalse(d.writes)
                        self.assertEqual((d.regs[6], d.regs[8]), (12, 64) if target == 2 else (4, 0))
                        if initial == 2 or target == 2:
                            freq = (93, 233, 216)
                            if target == 2:
                                freq = antireplay.apply_cc2500_freq_offset(*freq, 0x5261)
                            self.assertEqual(tuple(d.regs[i] for i in (13, 14, 15)), freq)
                        self.assertEqual(d.check_manual(target), expected(name, 30))

    def test_snapshot_survives_torn_tail(self):
        for name in link.SNAPSHOT:
            with self.subTest(name=name):
                d = Head(name)
                base = F + 0x1e000
                d.uc.mem_write(base, bytes(range(200)))
                d.send(1)
                d.idle()
                self.assertEqual(d.writes, [base+256])
                self.assertEqual(d.uc.mem_read(base, 200), bytes(range(200)))
                d.uc.mem_write(base+260, b"\x01\x02\xff\xff")
                self.assertEqual(d.restart(), 1)
                # No radio-triggered erase, even after exhausting the
                # temporary entries before the next power-off save.
                d.uc.mem_write(base+260, bytes([0xab])*1788)
                d.send(2, again=True)
                d.idle()
                self.assertEqual(d.get(d.b.mode), 1)
                self.assertEqual(d.writes, [base+256])

    def test_gates_and_fault(self):
        for name in SPI:
            with self.subTest(name=name):
                d = Head(name)
                b = d.b
                d.set(R+b.role, 0)
                d.send(1)
                d.set(R+b.role, 1)
                d.idle()
                self.assertFalse(d.get(b.mode))
                self.assertFalse(d.writes)
                d.send(1)
                d.set(R+b.ident, 6)
                d.idle()
                self.assertFalse(d.get(b.mode))
                self.assertFalse(d.writes)
                d = Head(name)
                d.fault = True
                d.send(2)
                d.idle()
                self.assertTrue(d.writes)
                self.assertFalse(d.get(b.mode))
                self.assertEqual((d.regs[4] << 8) | d.regs[5], 50024//6)
                d = Head(name, secure=False)
                d.send(2)
                d.idle()
                self.assertFalse(d.get(b.mode))
                self.assertFalse(d.writes)


if __name__ == "__main__":
    unittest.main()
