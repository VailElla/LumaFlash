"""Replay iT32 body menu, radio and persisted settings on the full firmware."""
import struct
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R4 as R4, UC_ARM_REG_R6 as R6, UC_ARM_REG_R7 as R7,
    UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP,
)

import antireplay
import mode_link
from families import cm4_proii as cm, it32r_radio, mode_host
from verify_hss import _original
from verify_it32_lights import Touch, image, panel, wz, F, R, get, put

STATE = mode_host.RAM
KEY = 0x5261


def cold(d, saved=None):
    args = {} if saved is None else {"sector": saved}
    if d == "it32_wz":
        return wz.cold(wz.Board(image(d, False)), **args)
    return panel.cold(panel.Board(d, image(d, False)), **args)


def save(q, d):
    put(q.u, R + 0x820, 1)
    q.call(F + {"it32": 0x1FEBC, "it32r": 0x1FEDC, "it32_wz": 0x1FEF0}[d])
    return panel.sector(q)


class Host:
    def __init__(self, d, mode, touch=None, *, channel=11):
        self.d = d
        self.wire, self.queue = [], []
        self.q = q = touch.q if touch else cold(d)
        s, u = q.s, q.u
        self.ext = s.ext or it32r_radio.RADIO
        self.regs = {6: 4, 8: 0, 19: 34}
        u.mem_write(s.rf_state_addr, bytes((3 if touch else 4, channel - 1, 11, 5)))
        put(u, s.rf_state_addr + s.poll_mode_off, 3 if touch else 4)
        put(u, s.rf_state_addr + s.poll_cache_off, 255)
        put(u, cm.EXT_RAM_KEY_MODE, mode)
        if d == "it32r":
            put(u, s.settings_addr + get(u, s.dist_idx_addr), int(bool(mode)))
            put(u, cm.EXT_RAM_OPT_HIDE, int(mode == 2))
        if not touch:
            panel.air(q)
        q.stub(self.ext.spi_rx_va, lambda *_: self.queue.pop(0))
        for addr in (s.write_reg + 4, self.ext.tx4_ldbuf_va + 6):
            u.hook_add(UC_HOOK_CODE, self.io, begin=addr, end=addr)
        self.poll(0)
        q.call(self.ext.set_ch_va, channel - 1)

    def config(self):
        return tuple(self.regs[i] for i in (4, 5, 6, 8, 13, 14, 15, 19))

    def io(self, u, addr, *_):
        if addr == self.q.s.write_reg + 4:
            sp = u.reg_read(SP)
            num, value, r4, r5, r6, lr = struct.unpack("<6I", u.mem_read(sp, 24))
            self.regs[num] = value & 255
            u.reg_write(SP, sp + 24)
            for i, value in enumerate((r4, r5, r6)):
                u.reg_write(R4 + i, value)
            u.reg_write(PC, lr)
        else:
            pkt = bytes(u.mem_read(u.reg_read(R4 + 1), u.reg_read(R6)))
            self.wire.append((self.config(), pkt))

    def step(self, pc, count):
        q = self.q
        stop = q.end
        try:
            q.end = pc + count
            q.call(pc)
        finally:
            q.end = stop

    def poll(self, now):
        s, u = self.q.s, self.q.u
        put(u, mode_host.CLOCKS[self.d], now, 4)
        u.reg_write(R7, s.rf_state_addr)
        self.step(s.poll_tx_va if get(u, s.rf_state_addr) == 3 else s.poll_rx_va, 18)

    def listen(self, wire, *, preamble=True):
        q, u = self.q, self.q.u
        entry = 0x08026900 if self.d == "it32r" else cm.IT_NTTL_SPECS[self.d]["fn"]
        received = 0
        for config, packet in wire:
            # Some cross-series FIFO fixtures do not record the preamble register.
            if config != (self.config() if preamble else self.config()[:7]):
                continue
            self.queue[:] = packet
            u.reg_write(R6, R + 0xC200)
            self.step(self.ext.rx_read_va + 10, 24)
            prop = bytes(u.mem_read(R + 0xC200, 4))
            assert not self.queue and mode_link.fragment(prop), (self.d, prop, self.queue)
            q.call(entry, *prop[1:])
            received += 1
        assert received in (12, 13), (self.d, self.config(), wire[0][0], received)


class DockLink(unittest.TestCase):
    def test_title_alphabet(self):
        for d in ("it32", "it32r"):
            a = panel.Board(d, _original(d))
            b = panel.Board(d, image(d, False))
            base = mode_host.ENTRIES[d] - 8192
            font = base + 12860
            table = get(a.u, font - 16, 4)
            seen = set()
            for i in range(5):
                first, n, idx, ids, _, sparse, kind = struct.unpack("<IHHIIHH", a.u.mem_read(table + i*20, 20))
                self.assertEqual(kind, 3 if sparse else 2)
                for offset in range(sparse or n):
                    cp = first + (get(a.u, ids+offset*2, 2) if sparse else offset)
                    start, _, width, height = struct.unpack(
                        "<IIHH", a.u.mem_read(base + 10996 + (idx+offset)*16, 12))
                    ptr = b.call(get(b.u, font+4, 4), font, cp)
                    self.assertEqual(ptr, R + 0x1FBC0)
                    size = (width*height + 1)//2
                    self.assertEqual(b.u.mem_read(ptr, size), a.u.mem_read(base+start, size))
                    seen.add(idx+offset)
            self.assertEqual(seen, set(range(1, 104)))

    def test_it32r_header_uses_the_running_radio(self):
        touch = Touch("it32r", False, 0)
        touch.tap(32, 12)
        tx = Host("it32r", 0, touch)
        u = touch.u
        touch.tap(223, 17)  # save an AR preference with KEY still off
        self.assertEqual(get(u, cm.EXT_RAM_OPT_HIDE), 1)
        self.assertEqual(get(u, cm.EXT_RAM_KEY_MODE), 0)
        self.assertIn(b"AR-", touch.screen())
        self.assertFalse(get(u, STATE + 1) or tx.wire)
        for status, alarm, caption in ((2, 0, b"AR0"), (2, 1, b"ATK"),
                                       (1, 1, b"AR-"), (0, 1, b"AR-")):
            put(u, cm.EXT_RAM_KEY_MODE, status)
            put(u, cm.EXT_RAM_ATK_ALARM, alarm)
            self.assertIn(caption, touch.screen())

    def test_body_touch_and_air(self):
        for d in mode_host.ENTRIES:
            for target in range(3):
                with self.subTest(device=d, target=target):
                    touch = Touch(d, False, 0)
                    touch.tap(32, 12)
                    tx = Host(d, target, touch)
                    u = touch.u
                    before = tx.config()
                    touch.tap(251, 48)
                    self.assertEqual(get(u, STATE, 2), 1 + (target + 1) * 256)
                    self.assertIn(b"TX Link ON", touch.screen())
                    tx.poll(50)
                    self.assertFalse(tx.wire)
                    for now in range(110, 250, 10):
                        tx.poll(now)
                    self.assertEqual(len(tx.wire), 37)
                    self.assertEqual(tx.config(), before)
                    for i, (config, pkt) in enumerate(tx.wire):
                        sync = KEY ^ 5 if i < 25 else 50024 // 6
                        self.assertEqual(config[:2], (sync >> 8, sync & 255))
                        if i < 13:
                            result = antireplay.unpack_secure_frame(KEY, pkt, channel=11, rf_id=5)
                            self.assertTrue(result["ok"])
                            pkt = result["payload4"]
                        self.assertTrue(mode_link.fragment(pkt))
                    for start in range(3):
                        rx = Host(d, start)
                        rx.listen(tx.wire)
                        v = rx.q.u
                        put(v, R + 0x820, 0)
                        rx.poll(300)
                        self.assertEqual(get(v, cm.EXT_RAM_KEY_MODE), target)
                        self.assertEqual(get(v, R + 0x820), int(start != target))
                        self.assertEqual(rx.config(), before)
                        self.assertFalse(rx.wire)
                        restored = cold(d, save(rx.q, d))
                        if d == "it32r":
                            s = restored.s
                            self.assertEqual(get(restored.u, s.settings_addr + get(restored.u, s.dist_idx_addr)),
                                             int(bool(target)))
                        else:
                            self.assertEqual(get(restored.u, cm.EXT_RAM_KEY_MODE), target)
                    restored = cold(d, save(tx.q, d))
                    self.assertEqual(get(restored.u, STATE, 4), 1)
                    touch.tap(251, 48)
                    self.assertEqual(get(u, STATE, 2), 0)
                    put(u, R + 0x828, 4)
                    self.assertNotIn(b"TX Link OFF", touch.screen())
                    touch.tap(251, 48)
                    self.assertEqual(get(u, STATE, 2), 0)


if __name__ == "__main__":
    unittest.main()
