"""Pro II lamp receivers, real mode dispatch and exact bitmap round-trip."""
from functools import lru_cache
from itertools import product
import struct
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R4 as R4, UC_ARM_REG_R6 as R6,
    UC_ARM_REG_SP as SP, UC_ARM_REG_PC as PC, UC_ARM_REG_LR as LR, UC_ARM_REG_PRIMASK as MASK,
)

import antireplay
import mode_link as link
from devices import load
from families import cm4_proii as f, mode_studio as ms, proii_fonts
from verify_direct_ev import _selector_cpu
from verify_hss import _original
from verify_panel_ui import _image

END, STACK = 0x20018000, 0x20017000
KEY = antireplay.derive_master_key_128(0x5261, salt=link.DOMAIN)


def run(u, at, *args, end=END):
    u.reg_write(SP, STACK)
    u.reg_write(LR, END | 1)
    for i, arg in enumerate(args):
        u.reg_write(R0 + i, arg)
    u.emu_start(at | 1, end, count=50000)
    if (u.reg_read(PC), u.reg_read(SP)) != (end, STACK):
        raise AssertionError((hex(at), hex(u.reg_read(PC)), hex(u.reg_read(SP))))
    return u.reg_read(R0)


@lru_cache(maxsize=12)
def image(d, ar=True):
    return _image(d, anti_replay=ar)


class Board:
    def __init__(self, d, start, ar=True):
        self.d = d
        self.u = u = _selector_cpu(image(d, ar), f.BASE, {})
        u.mem_map(0x40000000, 0x30000)
        self.writes = 0
        self.busy = ms.FACES[d][2]
        m = load(d)
        if d == ms.AD200:
            self.irq, self.read = 0x08017474, m.FN_CC2500_READ_RX
            self.poll = 0x08018250
            self.role = 0x20000008
            self.mode = m.KEY_FLAG_ADDR
            self.channel = m.RAM_RF_CH
            self.id = m.RAM_RF_ID
            self.entries = m.RF1_RX_FN, m.RF2_RX_FN
            self.settings = 0x2000B400
            self.radio = 0x2000B400
            self.cache = self.radio + 6
            alarm = m.RAM_ATK_ALARM
            synced = m.RAM_AR_MODE_SYNCED
            stubs = m.FN_CC2500_WRITE_BURST, m.HELPER_DELAY, m.HELPER_STROBE, 0x080185AC
        else:
            s = m.SPEC
            q = f.PROII_NTTL_SPECS[d]
            self.entries = q["p1_fn"], q["p2_fn"]
            self.poll = s.poll_hook_va
            self.settings, self.radio = s.settings_addr, s.rf_state_addr
            self.cache = self.radio + s.cache_off
            self.mode = s.settings_addr + s.mask_off
            self.channel = self.settings + s.ext.ch_off
            self.id = self.settings + s.id_off
            self.role = self.channel - 2
            alarm, synced = f.EXT_RAM_ATK_ALARM, f.EXT_RAM_AR_SYNCED
            from verify_lamp_master import FLASH, RADIOS

            irq, _, strobe = RADIOS[d][2]
            self.irq, self.read = FLASH + irq, s.ext.rf2_read_rx_va
            stubs = s.sync2.write_reg_va, s.ext.rf2_setch_va, FLASH + strobe
        self.alarm = alarm
        self.synced = synced
        for addr in stubs:
            u.hook_add(UC_HOOK_CODE, self.fake, begin=addr, end=addr)
        for addr, value in ((self.role, 1), (self.id, 5), (self.channel, 17), (self.mode, start),
                            (self.cache, 5 + 128 * bool(start)), (synced, start)):
            self.put(addr, value)

    def fake(self, u, addr, *_):
        if addr == 0x080185AC:
            self.writes += 1
        u.reg_write(PC, u.reg_read(LR))

    def put(self, addr, value):
        self.u.mem_write(addr, bytes([value]))

    def byte(self, addr):
        return self.u.mem_read(addr, 1)[0]

    def service(self):
        self.u.reg_write(R4, self.settings)
        self.u.reg_write(R6, self.radio)
        run(self.u, self.poll, 1, 1, end=self.poll + 4)

    def deliver(self, packets):
        """Run the native CC2500 ISR including length, MAC and replay checks."""
        def fifo(cpu, pc, *_):
            nonlocal packet
            if packet is None or cpu.reg_read(R1) != len(packet):
                raise AssertionError((self.d, hex(pc), cpu.reg_read(R1), packet))
            cpu.mem_write(cpu.reg_read(R0), packet)
            packet = None
            cpu.reg_write(PC, cpu.reg_read(LR))

        handle = self.u.hook_add(UC_HOOK_CODE, fifo, begin=self.read, end=self.read)
        try:
            for packet in packets:
                run(self.u, self.irq)
                if packet is not None:
                    raise AssertionError((self.d, "no FIFO read"))
        finally:
            self.u.hook_del(handle)

    def prop(self, index, target, sequence):
        for packet in link.encode(KEY, 18, 5, target, 77, sequence, 0):
            run(self.u, self.entries[index], *packet[1:])


class StudioLink(unittest.TestCase):
    def test_native_glyphs(self):
        for d, (face, _, _) in ms.FACES.items():
            with self.subTest(device=d):
                old, new = _original(d), image(d)
                u = _selector_cpu(new, f.BASE, {})
                obj = face.fmt + 24
                fn, = struct.unpack_from("<I", new, obj - f.BASE + 4)
                glyphs = proii_fonts.read(old, face)
                self.assertEqual(ms.unpack(d, new), glyphs)
                cmap, = struct.unpack_from("<I", old, face.fmt - f.BASE + 8)
                first, _, start, table = struct.unpack_from("<IHHI", old, cmap - f.BASE)
                self.assertEqual(start, 1)
                for i, glyph in enumerate(glyphs):
                    delta = i if not table else struct.unpack_from("<H", old, table - f.BASE + i * 2)[0]
                    ptr = run(u, fn, obj, first + delta)
                    self.assertEqual(u.mem_read(ptr, len(glyph[-1])), glyph[-1])
                self.assertFalse(run(u, fn, obj, 0x10FFFF))

    def test_both_radio_dispatchers(self):
        for d, index, start, target in product(ms.FACES, range(2), range(3), range(3)):
            with self.subTest(device=d, route=index, initial=start, goal=target):
                b = Board(d, start)
                b.put(b.busy, 1)
                b.prop(index, target, 1)
                b.service()
                self.assertEqual(b.byte(b.mode), start)
                b.put(b.busy, 0)
                b.service()
                self.assertEqual(b.byte(b.mode), target)
                self.assertEqual(b.byte(b.synced), target)
                self.assertEqual((b.byte(b.channel), b.byte(b.id), b.byte(b.role)), (17, 5, 1))
                b.prop(index, target, 2)
                b.service()
                self.assertEqual(b.writes, int(d == ms.AD200 and target != start))

    def test_burst_through_rf2_fifo(self):
        for d, start, goal in product(ms.FACES, range(3), range(3)):
            with self.subTest(device=d, initial=start, goal=goal):
                board = Board(d, start)
                props = link.encode(KEY, 18, 5, goal, 77, 3, 0)
                if start == link.AR:
                    props = tuple(
                        antireplay.pack_secure_frame(0x5261, prop, n, channel=18, rf_id=5, tx_id=0)
                        for n, prop in enumerate((props[0], *props), 1)
                    )
                board.deliver(props)
                self.assertEqual(board.byte(board.mode), start)
                board.service()
                self.assertEqual((board.byte(board.synced), board.byte(board.mode)), (goal, goal))
                self.assertEqual((board.byte(board.channel), board.byte(board.id)), (17, 5))

    def test_expiry_is_measured_by_the_board_tick_across_wrap(self):
        for d, masked, elapsed in product(ms.FACES, (0, 1), (link.PENDING_MS, link.PENDING_MS + 1)):
            with self.subTest(device=d, mask=masked, delay=elapsed):
                b = Board(d, 0)
                inc, clock = ms.TICKS[d]
                run(b.u, inc, 0xFFF0)
                self.assertEqual(int.from_bytes(b.u.mem_read(clock, 4), "little"), 0xFFF0)
                b.prop(1, 2, 1)
                b.put(b.busy, 1)
                b.u.reg_write(MASK, masked)
                for _ in range(160):
                    b.service()
                self.assertEqual(b.byte(b.mode), 0)
                self.assertEqual(b.u.reg_read(MASK), masked)
                b.put(b.busy, 0)
                run(b.u, inc, elapsed)
                b.service()
                self.assertEqual(b.u.reg_read(MASK), masked)
                self.assertEqual(b.byte(b.mode), 2 if elapsed <= link.PENDING_MS else 0)

    def test_wrong_role_and_unavailable_ar(self):
        for d in ms.FACES:
            b = Board(d, 0, ar=False)
            b.prop(0, 2, 1)
            b.service()
            self.assertEqual(b.byte(b.mode), 0)
            b.put(b.role, 0)
            b.prop(1, 1, 2)
            b.service()
            self.assertEqual(b.byte(b.mode), 0)
            b.put(b.role, 1)
            b.prop(1, 1, 3)
            b.service()
            self.assertEqual(b.byte(b.mode), 1)


if __name__ == "__main__":
    unittest.main()
