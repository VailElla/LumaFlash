"""Real 350 detents and CC2500 transactions through the A9 dispatcher."""
import unittest

from families import mode_segment
from families.cm0_speedlite import _dec_bl
from verify_panel_ui import R, F, R0, R1, R2, SP
from verify_rotary_link import check_air
from verify_saved_panels import Page
from verify_saved_segments import Bytes
from verify_segment_panel import Bench, MODELS, KEY, panel
from verify_segment_dial import KEYS
from verify_manual_receive import SLOTS, expected


class Fault:
    fail = False

    def program(self, cpu, *args):
        if self.fail:
            self.events.append("fault")
            Page.done(cpu)
            cpu.reg_write(R0, 1)
        else:
            super().program(cpu, *args)


class Flash(Fault, Page):
    pass


class Memory(Fault, Bytes):
    pass


class Board(Bench):
    def __init__(self, did, saved=None, *, value=63):
        super().__init__(did, value)
        self.s = s = self.m.SPEC
        self.enter, self.set_key, self.cw, self.ccw, _ = KEYS[did]
        self.ch, self.mode = self.index + 10 + did.endswith("f"), s.key_flag_addr
        self.key = self.mode - s.settings_base
        self.id = self.mode-1
        self.role = self.index + 1
        self.last = self.byte(self.ops["inc_wrap"]) - 1  # Ln, then tC
        # Four-byte ordinary FIFO and whitening off at startup. A basic
        # build leaves these native settings untouched on SYNC refresh.
        self.air, self.regs, self.ms = [], {6: 4, 8: 0}, 0
        self.clock = R + mode_segment.mode_space.BOARDS[did][3]
        self.q = self
        self.u = self.uc
        self.u.mem_map(0x48000000 if self.p else 0x50000000, 0x10000)
        if self.p:
            a = s.anti_replay
            self.set_ch = a.set_ch_fn
            self.read_packet = _dec_bl(self.image, a.rx_fifo_bl_addr)
            self.hook(a.write_fifo_fn, self.transmit)
            self.hook(a.read_fifo_fn, self.read_air)
        else:
            a = s.ar_spec
            self.set_ch, self.read_packet = a.set_ch_va, a.rx_fifo_va
            self.hook(a.spi_wr_va, self.transmit)
            self.hook(a.spi_rd_va, self.read_air)
        self.hook(s.write_reg, self.register)
        self.hook(s.write_cmd, self.skip)
        self.hook(s.delay_us, self.skip)
        self.store = Flash(self.u, did, saved) if self.p else Memory(self, saved)
        self.u.mem_write(mode_segment.STATE, b"\x7f"*88)
        self.call(self.store.boot)
        self.store.events.clear()
        self.set(self.ch, 17)
        self.set(self.id, 5)
        self.call(self.set_ch, 17)
        self.call(s.sync_fn, 5)
        self.block = R + panel.SHOE[did][-1]
        self.set(self.block, 0)

    def register(self, cpu, *_):
        self.regs[cpu.reg_read(R0) & 63] = cpu.reg_read(R1) & 255
        self.skip(cpu)

    def transmit(self, cpu, *_):
        addr, n = (R0,R1) if self.p else (R1,R2)
        if self.p or cpu.reg_read(R0) == 0x7f:
            data = bytes(cpu.mem_read(cpu.reg_read(addr), cpu.reg_read(n)))
            self.air.append((self.byte(self.mode), self.regs.copy(), data))
        self.skip(cpu)

    def read_air(self, cpu, *_):
        addr, n = (R0,R1) if self.p else (R1,R2)
        assert cpu.reg_read(n) == len(self.packet), self.d
        cpu.mem_write(cpu.reg_read(addr), self.packet)
        self.skip(cpu)

    def edit_mode(self, row, turns=1):
        self.set(self.role, 3)
        self.call(self.enter)
        self.u.mem_write(self.index-2, bytes([1,0,row]))
        self.call(self.set_key)
        assert self.byte(self.index-1)
        for _ in range(abs(turns)):
            self.call(self.cw if turns > 0 else self.ccw)
        self.call(self.set_key)
        assert not self.byte(self.index-1)
        assert self.byte(self.index) == row

    def advance(self, count):
        for _ in range(count):
            self.ms += 5
            self.u.mem_write(self.clock,self.ms.to_bytes(4, "little"))
            self.call(self.store.tick)
            assert self.u.reg_read(SP) == self.stack

    def listen(self, initial):
        self.set(self.role,4)
        self.set(self.mode,initial)
        self.set(self.rx["sgrp_addr"], int(not self.c))
        self.call(self.s.sync_fn,5)
        self.set(self.store.pending,1)
        self.call(self.store.tick)
        self.store.events.clear()

    def receive(self, packets):
        buf = R+0x1501
        for carrier, regs, packet in packets:
            if carrier != self.byte(self.mode) or any(self.regs[k] != regs[k] for k in (4,5,6,8,13,14,15)):
                continue
            self.packet = packet
            self.call(self.read_packet,buf,4)
            raw = bytes(self.u.mem_read(buf,4))
            if raw[0] == 0xa9:
                site = F + mode_segment.A9[self.d]
                self.call(site,*raw[1:],end=site+4)


class SegmentLink(unittest.TestCase):
    def test_all_carriers(self):
        for d in MODELS:
            b = Board(d)
            b.edit_mode(b.last)
            for target in range(3):
                if target:
                    b.edit_mode(b.key)
                b.advance(19)
                self.assertFalse(b.air)
                b.advance(17)
                packets, b.air = b.air, []
                check_air(self, packets, KEY, target)
                b.advance(210)
                stored = Board(d,b.store.snapshot())
                self.assertEqual(stored.byte(stored.mode),target)
                stored.advance(36)
                self.assertFalse(stored.air)
                for initial in range(3):
                    with self.subTest(d=d,target=target,initial=initial):
                        a = Board(d)
                        a.listen(initial)
                        before = bytes(a.u.mem_read(a.ch,1)) + bytes(a.u.mem_read(a.id,1))
                        a.receive(packets)
                        a.advance(5)
                        self.assertEqual(a.byte(a.mode), target)
                        self.assertEqual(a.regs,b.regs)
                        self.assertEqual(before,bytes(a.u.mem_read(a.ch,1))+bytes(a.u.mem_read(a.id,1)))
                        self.assertEqual(bool(a.store.events), initial != target)
                        saved = Board(d,a.store.snapshot())
                        self.assertEqual(saved.byte(saved.mode),target)
                        a.store.events.clear()
                        a.receive(packets)
                        a.advance(5)
                        self.assertFalse(a.air or a.store.events)
                        # A fresh ordinary property must work through the
                        # same carrier, including the protected FIFO.
                        slot = R + SLOTS[d]
                        a.set(slot,127)
                        b.call(b.tx,0,188,30)
                        a.receive(b.air)
                        b.air.clear()
                        self.assertEqual(a.byte(slot),expected(d,30))
            stored.edit_mode(stored.key,-2)
            stored.advance(37)
            check_air(self, stored.air, KEY, 0)
            stored.air.clear()
            stored.edit_mode(stored.last)
            stored.edit_mode(stored.key)
            stored.advance(36)
            self.assertFalse(stored.air)

    def test_no_ar_and_role(self):
        for d in MODELS:
            for value in (0, 319):
                b = Board(d, value=value)
                for role in (0, 1, 3, 4):
                    b.set(b.role,role)
                    b.u.mem_write(b.index-2,b"\x01\x00\x00")
                    b.call(b.ccw)
                    self.assertEqual(b.byte(b.index),b.last + (1 if role == 3 else -1), (d,role))
                    b.call(b.cw)
                    self.assertEqual(b.byte(b.index),0)
                b.edit_mode(b.last)
                b.edit_mode(b.key,2)
                b.advance(37)
                check_air(self,b.air,KEY,2 if value else 1,secure=bool(value))
                if value:
                    r = Board(d,value=0)
                    r.listen(1)
                    r.receive(b.air)
                    r.advance(3)
                    self.assertEqual(r.byte(r.mode),1)
                    self.assertFalse(r.store.events)

    def test_busy_power_and_write_failure(self):
        for d in MODELS:
            with self.subTest(device=d):
                b = Board(d)
                b.edit_mode(b.last)
                b.edit_mode(b.key,2)
                b.advance(36)
                for fault in ("write","busy","role","deadline","address"):
                    a = Board(d)
                    a.listen(0)
                    a.set(a.block,1)
                    a.receive(b.air)
                    if fault == "write":
                        a.store.fail = True
                    if fault == "role":
                        a.set(a.role,3)
                    if fault == "address":
                        a.set(a.id,6)
                    a.advance(155 if fault == "deadline" else 2)
                    self.assertEqual(a.byte(a.mode),0)
                    control = Board(d)
                    control.listen(0)
                    control.set(control.block,1)
                    if fault == "role":
                        control.set(control.role,3)
                    if fault == "address":
                        control.set(control.id,6)
                    control.advance(155 if fault == "deadline" else 2)
                    self.assertEqual(a.store.events,control.store.events)
                    self.assertEqual(a.store.snapshot(),control.store.snapshot())
                    a.set(a.block,0)
                    a.advance(4)
                    self.assertEqual(a.byte(a.mode),2 if fault=="busy" else 0)
                    self.assertFalse(a.air)


if __name__ == "__main__":
    unittest.main()
