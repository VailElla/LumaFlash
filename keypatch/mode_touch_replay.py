"""Physical register and FIFO boundary of the V-series offline panel replay."""
from __future__ import annotations

import struct

from unicorn import UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, Uc
from unicorn.arm_const import (
    UC_ARM_REG_R0 as R0, UC_ARM_REG_R4 as R4, UC_ARM_REG_R5 as R5, UC_ARM_REG_R6 as R6,
    UC_ARM_REG_R7 as R7, UC_ARM_REG_R8 as R8, UC_ARM_REG_R10 as R10, UC_ARM_REG_R11 as R11,
    UC_ARM_REG_SP as SP, UC_ARM_REG_PC as PC, UC_ARM_REG_LR as LR,
)

import antireplay
import mode_link
from devices import load
from families import cm4_v100 as v, mode_radio, shutter

END = 0x20037F00


class Radio:
    def __init__(self, device, image, key, *, u=None, mode=0, channel=11, ident=5):
        self.device = device
        spec = self.s = load(device).SPEC
        self.key, self.channel, self.ident = key, channel, ident
        self.polls, loads = mode_radio.poll_sites(spec, image)
        self.base_reg = R0 + (loads[0] >> 3 & 7)
        self.e = spec.ext_sl or spec.ext_lm
        self.ar = ar = self.e.ar
        ram = self.e.ext_sram
        self.state = ram + mode_radio.STATE
        self.shot = v.NATIVE_TTL_RX_SPECS[device]["ttl_arr"] - 1
        self.clock = (shutter.PANEL_CLOCKS[device] if device in shutter.COMPACT
                      else shutter.SITES[device].clock if spec.ext_sl else None)
        self.wire = []
        self.regs = {6: 4, 8: 0, 19: 34}
        self.incoming = []
        if u is None:
            u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            u.mem_map(0x08000000, 0x200000)
            u.mem_map(0x20000000, 0xc0000)
            u.mem_map(0x40000000, 0x30000)
            u.mem_write(v.BASE, image)
            u.mem_write(spec.rf_cfg_base, bytes((4 if spec.ext_sl else 1, channel - 1, 13, ident)))
            u.mem_write(ram + 0x13, b"\x5a")
            u.mem_write(spec.flag_addr, bytes([int(bool(mode))]))
            u.mem_write(ram + v.AR_OFF_FLAG, bytes([int(mode == 2)]))
        self.u = u
        self.stack = int.from_bytes(u.mem_read(v.BASE, 4), "little") - 128
        self.end = None
        # A board can previously have run the *whole* poll. Stop at the
        # chosen instruction even if its translation block is already cached.
        for site in self.polls:
            u.hook_add(UC_HOOK_CODE, self.boundary, begin=site + 18, end=site + 18)
        for fn in {spec.write_reg + 4, spec.cs_wait, spec.delay_us, spec.post_fn, spec.strobe,
                   ar.rx_cs_wait, ar.rx_tx_byte, ar.rx_spi_rx, ar.rx_gpio_set,
                   ar.tx_hook_va + 4 if ar.tx_hook_va else 0}:
            if fn:
                u.hook_add(UC_HOOK_CODE, self.io, begin=fn, end=fn)
        self.put(spec.prev_id_addr, 255)
        self.put(self.e.save_flag_addr, 0)
        self.poll(0)
        self.run(ar.ch_fn, channel - 1)
        assert self.byte(spec.id_addr) == ident and self.byte(ar.ch_ram_addr) == channel - 1

    def put(self, address, value):
        self.u.mem_write(address, bytes([value]))

    def byte(self, address):
        return self.u.mem_read(address, 1)[0]

    def active(self):
        return mode_link.mode(self.byte(self.s.flag_addr), self.byte(self.e.ext_sram + v.AR_OFF_FLAG))

    def io(self, u, pc, *_):
        if pc == self.s.write_reg + 4:
            sp = u.reg_read(SP)
            address, value, r4, r5, r6, lr = struct.unpack("<6I", u.mem_read(sp, 24))
            self.regs[address] = value & 255
            u.reg_write(SP, sp + 24)
            for i, val in enumerate((r4, r5, r6)):
                u.reg_write(R4+i, val)
            u.reg_write(PC, lr)
            return
        if pc == self.ar.tx_hook_va + 4:
            packet = bytes(u.mem_read(u.reg_read(R5), u.reg_read(R6)))
            self.wire.append((self.config(), packet))
            return
        if pc == self.ar.rx_spi_rx:
            u.reg_write(R0, self.incoming.pop(0))
        u.reg_write(PC, u.reg_read(LR))

    def boundary(self, u, pc, *_):
        if self.end == pc:
            u.emu_stop()

    def run(self, code, *args, end=END):
        u = self.u
        self.end = end
        u.reg_write(SP, self.stack)
        u.reg_write(LR, END | 1)
        for i, arg in enumerate(args):
            u.reg_write(R0+i, arg)
        u.emu_start(code | 1, end, count=100000)
        self.end = None
        if (u.reg_read(PC), u.reg_read(SP)) != (end, self.stack):
            raise AssertionError((self.device, hex(code), hex(u.reg_read(PC)), hex(u.reg_read(SP))))

    def poll(self, now):
        s = self.s
        if self.clock:
            self.u.mem_write(self.clock, struct.pack("<I", now))
        entry = self.polls[0 if self.byte(s.rf_cfg_base) == 3 else -1]
        self.u.reg_write(self.base_reg, s.rf_cfg_base)
        if s.ext_sl:
            self.run(entry, end=entry + 18)
        else:
            # Lux returns through its caller's frame when the cached ID
            # is current. Stop at that conditional POP and run just the
            # native reload arm on a cache miss.
            self.run(entry, end=entry + 6)
            if self.byte(s.prev_id_addr) != self.byte(s.id_addr):
                self.u.reg_write(R0, self.byte(s.id_addr))
                self.run(entry + 12, end=entry + 20)

    def config(self):
        return tuple(self.regs[i] for i in (4, 5, 6, 8, 13, 14, 15, 19))

    def send(self, target):
        self.wire.clear()
        assert self.byte(self.state + 1) == target + 1
        now = int.from_bytes(self.u.mem_read(self.state + 4, 2), "little")
        old = bytes(self.u.mem_read(self.ar.tx_buf_ram, 4))
        self.poll(now)
        assert not self.wire
        for i in range(14):
            self.poll(now + 110 + i * 6)
            assert self.u.mem_read(self.ar.tx_buf_ram, 4) == old
        assert self.active() == target and len(self.wire) == 37, (self.device, target, len(self.wire))
        for profile, offset, count in ((2, 0, 13), (1, 13, 12), (0, 25, 12)):
            check = mode_link.Decoder()
            key = antireplay.derive_master_key_128(self.key, salt=mode_link.DOMAIN)
            sync = self.key ^ self.ident if profile else 50024 // (self.ident + 1)
            for config, pkt in self.wire[offset:offset+count]:
                assert config[:2] == (sync >> 8, sync & 255)
                if profile == 2:
                    result = antireplay.unpack_secure_frame(
                        self.key, pkt, channel=self.channel, rf_id=self.ident)
                    assert result["ok"]
                    pkt = result["payload4"]
                assert mode_link.fragment(pkt)
                check.feed(pkt, key, self.channel, self.ident, 0)
            assert check.pending and check.pending.target == target
        return self.wire

    def listen(self, wire, *, preamble=True):
        u, ar = self.u, self.ar
        count = 0
        for config, packet in wire:
            # Some cross-series FIFO fixtures do not record the preamble register.
            if config != (self.config() if preamble else self.config()[:7]):
                continue
            self.incoming = list(packet)
            ptr = 0x200000DD if self.s.ext_lm else 0x20039500
            u.reg_write(R4, 0)
            u.reg_write(R6, ptr)
            u.reg_write(R7, 0x40020800)
            u.reg_write(R8, ptr)
            u.reg_write(R10, 0x8000)
            u.reg_write(R11, 0x40020818)
            self.run(ar.rx_hook_va, end=ar.rx_resume_va)
            prop = bytes(u.mem_read(ptr, 4))
            assert not self.incoming and mode_link.fragment(prop), (self.device, prop, self.incoming)
            self.run(v.NATIVE_TTL_RX_SPECS[self.device]["fn"], *prop[1:])
            count += 1
        assert count in (12, 13), (self.device, count, self.config(), wire[0][0])

    def verify_receivers(self, image, target, *, device=None, wire=None):
        if wire is None:
            wire = self.send(target)
        for start in range(3):
            rx = Radio(device or self.device, image, self.key, mode=start, channel=self.channel, ident=self.ident)
            rx.put(rx.shot, 1)
            rx.listen(wire)
            rx.poll(20)
            assert rx.active() == start and not rx.byte(rx.e.save_flag_addr)
            rx.put(rx.shot, 0)
            rx.poll(35)
            assert rx.active() == target and bool(rx.byte(rx.e.save_flag_addr)) == (target != start)
            assert self.config() == rx.config() and not rx.wire
            assert (rx.byte(rx.s.rf_cfg_base+2), rx.byte(rx.ar.ch_ram_addr), rx.byte(rx.s.id_addr)) == (
                13, self.channel-1, self.ident)
            if target == 0 and start == 2:
                assert rx.byte(rx.e.ext_sram + v.AR_OFF_FLAG)
