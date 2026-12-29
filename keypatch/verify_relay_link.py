"""RF FIFO, pending action, persistent records and UI state of X1R, XR and XRS."""
from functools import lru_cache
from itertools import product
import unittest

import antireplay
from devices import load
from families import legacy_direct, mode_relay
from families.trigger_cm0_m4 import split_container
from verify_manual_receive import SLOTS, expected
from verify_panel_ui import _Panel, _image, F, R, R0, R1, R2, PC, SP
from verify_strobe_link import packets

FLASH = F + 0x1F800
STORE = {
    "xr": (0xE34C, 0xE364, 0xE2C8, 0x9F46, 0x9F7C),
    "xrs": (0xC0F4, 0xC10C, 0xC070, 0x914E, 0x9184),
}


@lru_cache(maxsize=10)
def build(name, secure):
    data = _image(name, anti_replay=secure)
    return split_container(data)["payload"] if name in STORE else data


class Receiver(_Panel):
    def __init__(self, name, initial, *, secure=True):
        self.name = name
        self.s = s = load(name).SPEC
        super().__init__(name, build(name, secure))
        self.rx = legacy_direct.RECEIVERS[name]
        self.poll, _, self.busy, self.clock, _, self.shadow, self.menu = mode_relay.BOARDS[name]
        self.regs, self.writes = {}, []
        self.fault = False
        self.set(R+self.rx.group, 0)
        self.hook(s.strobe, self.skip)
        self.hook(s.delay_us, self.skip)
        self.hook(s.rx_ar_rb_fn, self.read_air)
        self.hook(s.rx_ar_wb_fn, self.write_air)
        if not secure:
            self.hook(s.write_reg, self.plain)
        boot, reset, state, _ = mode_relay.layout(s)
        self.uc.mem_write(state, b"\xff"*64)
        self.uc.emu_start(self.word(boot), reset-1, count=40)
        assert self.uc.reg_read(PC) == reset-1 and not any(self.uc.mem_read(state, 64))
        if self.menu:
            u, program, lock, *_ = STORE[name]
            self.call(0x5170, end=0x5236)  # the native scatter-loaded C.Fn limits
            self.uc.mem_write(FLASH, b"\xff"*2048)
            self.hook(u, self.skip)
            self.hook(lock, self.skip)
            self.hook(program, self.write_word)
            self.uc.mem_write(R+self.menu, bytes([1, 1, 6]))
        else:
            self.hook(s.eread, self.ee_read)
            self.hook(s.ewrite, self.ee_write)
        self.set(s.flag_addr, initial)
        self.set(s.id_addr, 5)
        self.set(s.rx_ar_ch_addr, 17)
        self.apply()

    def apply(self):
        self.call(self.s.rx_ar_rf_ch_fn, 17)
        self.call(self.s.sync_fn, 5)

    def ee_read(self, cpu, *_):
        cpu.reg_write(R0, self.get(0x08080000+cpu.reg_read(R0)))
        self.skip(cpu)

    def ee_write(self, cpu, *_):
        slot = cpu.reg_read(R0)
        assert slot in (5, 6, 7)
        self.writes.append(slot)
        if not self.fault:
            self.set(0x08080000 + slot, cpu.reg_read(R1))
        self.skip(cpu)

    def write_word(self, cpu, *_):
        addr = cpu.reg_read(R0)
        assert FLASH <= addr < FLASH+256 and not addr & 3
        self.writes.append(addr)
        if not self.fault:
            self.uc.mem_write(addr, cpu.reg_read(R1).to_bytes(4, "little"))
        cpu.reg_write(R0, 0 if self.fault else 3)
        self.skip(cpu)

    def read_air(self, cpu, *_):
        n = cpu.reg_read(R2)
        assert self.packet and n == len(self.packet)
        self.uc.mem_write(cpu.reg_read(R1), self.packet)
        self.packet = None
        self.skip(cpu)

    def write_air(self, cpu, *_):
        self.regs[cpu.reg_read(R0) & 0x3f] = self.get(cpu.reg_read(R1))
        self.skip(cpu)

    def plain(self, cpu, *_):
        self.regs[cpu.reg_read(R0)] = cpu.reg_read(R1) & 255
        self.skip(cpu)

    def get(self, at):
        return self.uc.mem_read(at, 1)[0]

    def receive(self, packet):
        buf = R+0x1401
        self.packet = packet
        self.call(self.s.rx_ar_rxf_fn, buf, 4)
        assert self.packet is None
        raw = bytes(self.uc.mem_read(buf, 4))
        if raw[0] == 0xa9:
            pc = self.rx.call
            self.call(pc, *raw[1:], end=pc+4)
        assert self.uc.reg_read(SP) == self.stack

    def send(self, goal, *, again=False):
        for mode, wr, raw in packets(goal, again=again):
            if mode == self.get(self.s.flag_addr):
                assert (self.regs[4], self.regs[5]) == (wr[4], wr[5])
                self.receive(raw)

    def idle(self):
        for _ in range(2):
            self.call(self.poll, end=self.poll+4)
            assert self.uc.reg_read(SP) == self.stack

    def reload(self):
        d = Receiver(self.name, 0)
        if self.menu:
            at = FLASH + 32 * self.get(R+0x3c)
            d.uc.mem_write(R+self.shadow, bytes(self.uc.mem_read(at, 32)))
            start, end = STORE[self.name][-2:]
            d.call(start, end=end)
        else:
            for i in (0, 1):
                d.set(self.s.flag_addr+i, self.get(self.s.flag_addr+i))
        d.apply()
        return d


class Relays(unittest.TestCase):
    def test_receive_preference_storage(self):
        from verify_panel_ui import R4, R5
        for name, secure in product(mode_relay.BOARDS, (False, True)):
            with self.subTest(name=name, secure=secure):
                d = Receiver(name, 1, secure=secure)
                s = d.s
                addr = s.flag_addr+1
                self.assertEqual(d.get(addr), 0)
                for standard in (True, False, True):
                    if d.menu:
                        d.uc.mem_write(R+d.menu, bytes([1, 0, 7]))
                        d.set(R+(0xE5 if name == "xrs" else 0xF1), 0x7B)
                        d.call(0x8808 if name == "xrs" else 0x8CDC)
                        self.assertEqual(bytes(d.uc.mem_read(R+d.menu, 3)), bytes([1, 0, 7]))
                        d.idle()
                    else:
                        d.uc.reg_write(R4, 6)
                        d.uc.reg_write(R5, 6)
                        d.call(s.ch_pwr-0x4C, end=s.ch_pwr-0x46)
                    value = (1 if d.menu else mode_relay.STANDARD) if standard else 0
                    self.assertEqual((d.get(addr), d.get(s.flag_addr)), (value, 1))
                    self.assertTrue(d.writes)
                    self.assertEqual(d.reload().get(addr), value)
                    d.writes.clear()
                if not d.menu:
                    d.call(s.rst_bl, 5, 0, end=s.rst_bl+4)
                    self.assertEqual((d.get(addr), d.get(s.flag_addr)), (0, 0))

    def test_failed_write_and_timeout(self):
        for name in mode_relay.BOARDS:
            with self.subTest(name=name):
                d = Receiver(name, 1)
                d.fault = True
                d.send(2)
                d.idle()
                self.assertTrue(d.writes)
                self.assertEqual(d.get(d.s.flag_addr), 1)
                self.assertEqual((d.regs[6], d.regs[8]), (4, 0))
                d = Receiver(name, 0)
                d.send(1)
                d.set(R+d.busy, 8)
                if d.clock:
                    d.uc.mem_write(R+d.clock, (751).to_bytes(4, "little"))
                else:
                    for _ in range(76):
                        d.idle()
                d.set(R+d.busy, 0)
                d.idle()
                self.assertFalse(d.writes)
                self.assertEqual(d.get(d.s.flag_addr), 0)

    def test_disabled_anti_replay_and_boot_bounds(self):
        for name in mode_relay.BOARDS:
            with self.subTest(name=name):
                d = Receiver(name, 0, secure=False)
                d.send(2)
                d.idle()
                self.assertFalse(d.writes)
                if d.menu:
                    d.set(R+d.menu, 0)
                    d.set(d.s.xr_ui_dirty_addr, 0x15)
                d.send(1, again=True)
                d.idle()
                self.assertTrue(d.writes)
                self.assertEqual(d.get(d.s.flag_addr), 1)
                if d.menu:
                    self.assertEqual(d.get(d.s.xr_ui_dirty_addr), 0x15)
                    start, end = STORE[name][-2:]
                    for value in (0, 1, 2, 3, 255):
                        d.set(R+d.shadow+14, value)
                        d.call(start, end=end)
                        self.assertEqual(d.get(d.s.flag_addr), int(value == 1))

    def test_approved_frame(self):
        for name, initial, target in product(mode_relay.BOARDS, range(3), range(3)):
            with self.subTest(name=name, initial=initial, target=target):
                d = Receiver(name, initial)
                s = d.s
                d.send(target)
                self.assertEqual(d.get(s.flag_addr), initial)
                d.set(R+d.busy, 8)
                d.idle()
                self.assertFalse(d.writes)
                d.set(R+d.busy, 0)
                d.idle()
                self.assertEqual(d.get(s.flag_addr), target)
                self.assertEqual(bool(d.writes), target != initial)
                self.assertEqual((d.regs[4] << 8) | d.regs[5], 0x5261 ^ 5 if target else 50024//6)
                self.assertEqual((d.regs[6], d.regs[8]), (12, 64) if target == 2 else (4, 0))
                self.assertEqual((d.get(s.id_addr), d.get(s.rx_ar_ch_addr)), (5, 17))
                if d.writes:
                    self.assertEqual(d.reload().get(s.flag_addr), target)
                if d.menu:
                    self.assertEqual(d.get(s.xr_ui_dirty_addr), 0x67 if d.writes else 0)
                else:
                    self.assertEqual(bytes(d.uc.mem_read(s.lcd_flag, 2)), bytes(2))
                d.writes.clear()
                d.send(target)
                d.idle()
                self.assertFalse(d.writes)
                for i, prop in enumerate(((0xb1, 1), (0xbc, 30))):
                    packet = bytes([0xa9, 10, *prop])
                    if target == 2:
                        packet = antireplay.pack_secure_frame(0x5261, packet, 145+i, channel=18, rf_id=5)
                    d.receive(packet)
                self.assertEqual(d.get(R+SLOTS[name]), expected(name, 30))


if __name__ == "__main__":
    unittest.main()
