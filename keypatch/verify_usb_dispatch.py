"""Replay EP1 OUT to both native radio routines, including interrupted X3 polls."""
from __future__ import annotations

import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
    UC_ARM_REG_R4 as R4, UC_ARM_REG_SP as SP, UC_ARM_REG_PC as PC, UC_ARM_REG_LR as LR,
    UC_ARM_REG_PRIMASK as MASK,
)

import feature_catalog as c
import trigger_usb_hid as hid
import verify_x3_usb_trigger as host
from devices import load
from verify_button_channel import radio
from verify_panel_ui import _image
from x3_usb_trigger import USB_CMD_RAM as QUEUE, build_usb_packet as report
from studio.sim.protocol import channel_to_regs, encode_public_sync, sync_to_bytes


class X3:
    """Use the application OUT handler with only the endpoint driver stubbed."""
    stack = 0x20040000
    dev = 0x20000824
    ep = 0x200008C0
    guard = bytes.fromhex("1234fedc0987abcd")

    def __init__(self, did, *, radio=False, replay=True):
        self.spec = s = host.SPECS[did]
        image = _image(did, anti_replay=replay)
        self.cpu = u = host.make_uc(image)
        u.mem_write(QUEUE - 8, self.guard + bytes(16) + self.guard)
        u.mem_write(self.dev + 4, self.ep.to_bytes(4, "little"))
        u.mem_write(self.ep + 0x24, host.RX_BUF_ADDR.to_bytes(4, "little"))
        u.reg_write(SP, self.stack)
        self.calls = []
        self.rearmed = []
        self.interrupt = None
        self.mask = 0
        self.functions = {s.orig_main_fn: ("main", 0)}
        if not radio:
            self.functions.update({s.set_channel: ("ch", 1), s.sync_fn: ("id", 1),
                                   s.send_prop: ("prop", 3), s.send_short: ("short", 1)})

        def target(site):
            return hid._decode_bl(site, u.mem_read(site, 4))

        self.get_len = target(s.out_handler + 20)
        assert self.get_len == target(s.hook_out + 8)
        self.rearm = target(s.rearm_va + 8)
        for address in (*self.functions, self.get_len, self.rearm):
            u.hook_add(UC_HOOK_CODE, self.stub, begin=address, end=address)

    def stub(self, u, pc, *_):
        args = tuple(u.reg_read(reg) for reg in (R0, R1, R2, R3))
        result = 0
        if pc == self.get_len:
            result = self.length
        elif pc == self.rearm:
            self.rearmed.append(args)
        else:
            name, count = self.functions[pc]
            assert u.reg_read(MASK) == self.mask
            assert u.reg_read(SP) % 8 == 0
            self.calls.append((name, *args[:count]))
            if self.interrupt and name == self.interrupt[0]:
                u.emu_stop()
                return
        u.reg_write(R0, result)
        u.reg_write(PC, u.reg_read(LR))

    def out(self, pkt):
        u = self.cpu
        # A short OUT leaves the rest of the previous receive buffer intact.
        self.length = len(pkt)
        u.mem_write(host.RX_BUF_ADDR, pkt)
        u.mem_write(host.ORIG_RX_FLAG_RAM, b"\0")
        u.reg_write(R0, self.dev)
        u.reg_write(R1, 1)
        u.reg_write(LR, host.SENTINEL_RET | 1)
        sp = u.reg_read(SP)
        u.emu_start(self.spec.out_handler | 1, host.SENTINEL_RET, count=2000)
        assert u.reg_read(PC) == host.SENTINEL_RET and u.reg_read(SP) == sp
        assert self.rearmed == [(self.dev, 1, host.RX_BUF_ADDR, self.length)]
        self.rearmed.clear()
        self.check()
        return u.mem_read(host.ORIG_RX_FLAG_RAM, 1)[0]

    def check(self):
        assert self.cpu.mem_read(QUEUE - 8, 8) == self.guard
        assert self.cpu.mem_read(QUEUE + 16, 8) == self.guard

    def pending(self):
        return self.cpu.mem_read(QUEUE + 8, 1)[0]

    def poll(self, mask=0, interrupt=None):
        self.calls.clear()
        self.interrupt = interrupt
        self.mask = mask
        u = self.cpu
        u.reg_write(MASK, mask)
        u.reg_write(R4, 0x1ABCD)
        end = self.spec.main_bl + 4
        u.emu_start(self.spec.main_bl | 1, end, count=20000)
        if interrupt:
            assert u.reg_read(PC) in self.functions and u.reg_read(MASK) == 0
            self.interrupt = None
            saved = u.context_save()
            assert self.out(interrupt[1]) == 0
            u.context_restore(saved)
            u.emu_start(u.reg_read(LR), end, count=20000)
        assert u.reg_read(PC) == end and u.reg_read(SP) == self.stack
        assert u.reg_read(MASK) == mask and u.reg_read(R4) == 0x1ABCD
        self.check()
        assert self.calls[0] == ("main",)
        return self.calls[1:]


class Dispatch(unittest.TestCase):
    def test_out_and_foreground(self):
        edit = report(2, 10, 188, 31)
        release = report(1, 2, 0, 0)
        change = report(4, 31, 99, 0)
        for did in sorted(c.X3):
            with self.subTest(board=did):
                x = X3(did)
                for fill in (0xFF, 0x43, 1, 2):
                    x.cpu.mem_write(QUEUE, bytes([fill]) * 16)
                    self.assertEqual(x.poll(), [])
                    self.assertEqual(x.poll(), [])
                    self.assertEqual(x.pending(), 0)
                self.assertEqual(x.out(edit), 0)
                for n in range(64):
                    self.assertEqual(x.out(release[:n]), 1)
                    self.assertEqual(x.pending(), 1)
                bad = bytearray(release)
                bad[6] ^= 1
                for pkt in (bytes(bad), b"\x55\xaa" + release[2:]):
                    self.assertEqual(x.out(pkt), 1)
                    iap = 0x20000B24 if did == "x3o" else 0x20000B28
                    self.assertEqual(x.cpu.mem_read(iap, 64), pkt)
                self.assertEqual(x.out(release), 0)
                self.assertEqual(x.out(change), 0)
                self.assertEqual(x.pending(), 2)
                self.assertEqual(x.poll(1), [("prop", 10, 188, 31)])
                self.assertEqual(x.pending(), 1)
                self.assertEqual(x.poll(interrupt=("short", change)), [("short", 9)] * 2)
                self.assertEqual(x.poll(interrupt=("ch", edit)), [("ch", 31), ("id", 99)])
                self.assertEqual(x.poll(), [("prop", 10, 188, 31)])
                self.assertEqual(x.poll(), [])
                for args in ((4, 32, 0), (4, 0, 100), (4, 255, 99), (4, 1, 255),
                             (2, 16, 188, 20), (2, 79, 188, 20), (2, 81, 188, 20),
                             (2, 0, 188, 131), (2, 15, 188, 253), (5, 1, 0), (255, 1, 1)):
                    self.assertEqual(x.out(report(*args)), 0)
                    self.assertEqual(x.poll(), [])
                for group in (0, 15, 80):
                    for power in (0, 130, 254, 255):
                        self.assertEqual(x.out(report(2, group, 188, power)), 0)
                        self.assertEqual(x.poll(), [("prop", group, 188, power)])

    def check_tuning(self, did, u, send, replay):
        _, _, cmd, reg, delay = radio(did)
        events = []
        packets = []
        registers, packet_sync = {}, []

        def spi(cpu, pc, *_):
            if pc == cmd:
                events.append(cpu.reg_read(R0))
            if pc == reg:
                events.append((cpu.reg_read(R0), cpu.reg_read(R1) & 255))
                registers[cpu.reg_read(R0)] = cpu.reg_read(R1) & 255
            if pc == fifo:
                if touch:
                    buf, size = cpu.reg_read(R0), cpu.reg_read(R1)
                else:
                    self.assertEqual(cpu.reg_read(R0), 0x7F)
                    buf, size = cpu.reg_read(R1), cpu.reg_read(R2)
                self.assertIn(size, (2, 4))
                packets.append(bytes(cpu.mem_read(buf, size)))
                if touch:
                    packet_sync.append((registers[4] << 8) | registers[5])
            cpu.reg_write(PC, cpu.reg_read(LR))

        touch = did in c.X3
        if touch:
            from verify_x3_scan import spec_for
            s = spec_for(did)
            setting = s.channel_ram
            fifo = s.cc2500_write_txfifo
            u.mem_map(0x40020000, 0x10000)
            # The X3 sender clamps power to the live per-group limits.
            # Initialize them through the same settings reset as the panel.
            u.reg_write(R0, 0)
            u.reg_write(LR, host.SENTINEL_RET | 1)
            u.emu_start(s.reset_settings | 1, host.SENTINEL_RET, count=200000)
            self.assertEqual((u.reg_read(PC), u.reg_read(SP)), (host.SENTINEL_RET, X3.stack))
            u.mem_write(s.persisted_key_ram, b"\0")
        else:
            s = load(did).SPEC
            setting = s.id_addr - 1
            fifo = s.x2t_wb_fn or s.xpro_wb_fn
            u.mem_map(0x48000000, 0x10000)
            u.mem_map(0x50000000, 0x10000)
        for address in (cmd, reg, delay, fifo):
            u.hook_add(UC_HOOK_CODE, spi, begin=address, end=address)
        u.mem_write(setting - 1, bytes.fromhex("D70315FC"))
        for index in (*range(32), 0):
            ident = index * 99 // 31
            events.clear()
            send(4, index, ident, 0, index)
            sync = sync_to_bytes(encode_public_sync(ident))
            extra = [(6, 4), (8, 0), (19, 0x22)] if replay and did in c.BUTTON_MODULE else []
            tune = [*enumerate(channel_to_regs(index + 1), 13), *extra]
            self.assertEqual(u.mem_read(setting - 1, 4), bytes([0xD7, index + touch, ident, 0xFC]))
            if touch:
                self.assertEqual(u.mem_read(s.id_off_flag_ram, 1), bytes([ident == 0]))
            self.assertEqual(events, [
                0x36, *tune, 0x33, *enumerate(sync, 4),
                *(tune if extra else []), 0x33, *([0x36] if touch else []),
            ], (did, index))
            if index in (0, 24, 31):
                packets.clear()
                send(2, 10, 188, 50, 7)
                send(1, 2, 0, 0, 8)
                # X3 retains its historical ID 99 dual-send shortcut.
                copies = 2 if touch and ident == 99 else 1
                self.assertEqual(packets, [b"\xA9\x0A\xBC\x32"] * copies + [b"\xD5\x09"] * (2 * copies))
                self.assertEqual(u.mem_read(setting, 2), bytes([index + touch, ident]))
        if touch:
            # Independent KEY overrides the ID 99 compatibility path.
            # Observe the actual sync registers at each FIFO write.
            import common
            u.mem_write(s.persisted_key_ram, b"\x01")
            for ident in (45, 99):
                packets.clear()
                packet_sync.clear()
                send(4, 24, ident, 0, 9)
                send(2, 10, 188, 50, 10)
                send(1, 2, 0, 0, 11)
                self.assertEqual(packets, [b"\xA9\x0A\xBC\x32", b"\xD5\x09", b"\xD5\x09"])
                self.assertEqual(packet_sync, [common.private_sync(0x5261, ident)] * 3)
                self.assertEqual(u.mem_read(setting, 2), bytes([25, ident]))

    def test_channel_and_id(self):
        from itertools import product
        for did, replay in product(sorted(c.USB_DEFAULT), (True, False)):
            with self.subTest(board=did, anti_replay=replay):
                if did in c.X3:
                    x = X3(did, radio=True, replay=replay)

                    def send(*args):
                        self.assertEqual(x.out(report(*args)), 0)
                        self.assertEqual(x.poll(), [])

                    self.check_tuning(did, x.cpu, send, replay)
                else:
                    from families import trigger_cm0_m4
                    payload = _image(did, anti_replay=replay, usb_trigger=True)
                    if load(did).SPEC.container_builtin:
                        payload = trigger_cm0_m4.split_container(payload)["payload"]
                    checks = hid.verify_trigger_usb_hid(
                        did, load(did).DEVICE["base"], payload,
                        radio_probe=lambda cpu, send: self.check_tuning(did, cpu, send, replay),
                    )
                    self.assertTrue(checks)
                    self.assertEqual([msg for ok, msg in checks if not ok], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
