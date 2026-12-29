"""AD100 Pro II menu, both FIFO paths, real frame validation and deferred save."""

from itertools import product
from unittest import TestCase, main

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1

import antireplay as ar
import mode_link
from devices import ad100proii as m
from verify_ad100ii_lamp import Head
from verify_ad100proii_rx import KEY
from verify_panel_ui import _image


class Radio(Head):
    def __init__(self):
        super().__init__()
        self.set(0x9BE, 5)
        self.set(0x5AA, 1)
        self.writes = 0
        self.fail_write = False
        self.registers = {m.CC_WRITE_REG: {}, 0x08015536: {}}
        for a in (*self.registers, m.CC_DELAY, 0x0801516C, m.COMMIT_FN, 0x0800D38C):
            self.u.hook_add(UC_HOOK_CODE, self.stub, begin=a, end=a)
        self.sequence = 0

    def stub(self, u, addr, *_):
        if addr == m.COMMIT_FN:
            self.writes += 1
            if not self.fail_write:
                u.mem_write(0x08008000, bytes(u.mem_read(m.SHADOW_BASE - 32, 32)))
        elif addr in self.registers:
            self.registers[addr][u.reg_read(R0)] = u.reg_read(R1)
        u.reg_write(PC, u.reg_read(LR))

    def poll(self):
        address = m._bl_target(0x0802C206, bytes(self.u.mem_read(0x0802C206, 4)))
        self.run(address - 0x08000000)

    def request(self, radio, target, seq, *, ident=5, channel=26, key=KEY):
        frames = mode_link.encode(ar.derive_master_key_128(key, salt=mode_link.DOMAIN),
                                  channel, ident, target, 17, seq, 1)
        for packet in frames:
            if self.get(0x5A0) == 2:
                self.sequence += 1
                packet = ar.pack_secure_frame(KEY, packet, self.sequence, channel=26, rf_id=5)
            self.send(*packet, radio=radio)


class RadioCases(TestCase):
    def test_all_transitions_from_irq_to_idle_to_reboot(self):
        for radio, start, target in product(range(2), range(3), range(3)):
            with self.subTest(radio=radio, initial=start, target=target):
                board = Radio()
                board.set(0x5A0, start)
                board.request(radio, target, 1)
                self.assertEqual(board.get(0x5A0), start)
                self.assertEqual(board.writes, 0)
                board.poll()
                self.assertEqual(board.get(0x5A0), target)
                board.request(radio, target, 2)
                board.poll()
                self.assertEqual(board.writes, int(start != target))
                self.assertEqual(board.led, [])
                if start == target:
                    continue
                sync = KEY ^ 5 if target else 50024 // 6
                for port, regs in board.registers.items():
                    self.assertEqual(regs[4] << 8 | regs[5], sync)
                    prefix = int(port != m.CC_WRITE_REG)
                    self.assertEqual(regs[6], prefix + (12 if target == 2 else 4))
                    self.assertEqual(regs[8], (0x44 if target == 2 else 0x45) if prefix
                                     else 64 if target == 2 else 0)
                    if not prefix:
                        word = sum(board.u.mem_read(0x08033180 + 33 * j + 25, 1)[0]
                                   << (16 - 8*j) for j in range(3))
                        if target == 2:
                            word += ar.derive_cc2500_freq_delta(KEY)
                        self.assertEqual(regs[13] << 16 | regs[14] << 8 | regs[15], word)
                saved = board.u.mem_read(0x08008000 + 29, 1)[0]
                self.assertEqual(saved, (0xA2 if target == 2 else target) | 4)
                u, _, _, _, preset, boot, _ = m._make_boot_uc(_image("ad100proii"))
                preset(100, saved)
                boot()
                self.assertEqual(bytes(u.mem_read(m.STATE_BYTE, 1)), bytes([target]))
                self.assertEqual(u.mem_read(m.OD11_FLAG, 1)[0], 1)

    def test_tamper_and_repetition_do_not_change_power(self):
        for radio in (0, 1):
            board = Radio()
            board.set(0x5A0, 2)
            for slot in range(4):
                packet = ar.pack_secure_frame(KEY, b"\xa9\x0a\xbc\x1e", 101,
                                              channel=26, rf_id=5, tx_id=slot)
                board.send(*packet, radio=radio)
                if radio:
                    self.assertEqual(board.get(0x116), 30)
                self.assertEqual(board.get(0x5D8 + 52 + 4*slot, 4), 101)
                board.set(0x116, 50)
                board.send(*packet, radio=radio)
                self.assertEqual(board.get(0x116), 50)
                bad = bytearray(ar.pack_secure_frame(KEY, b"\xa9\x0a\xbc\x1e", 102,
                                                      channel=26, rf_id=5, tx_id=slot))
                bad[-1] ^= 1
                board.send(*bad, radio=radio)
                self.assertEqual(board.get(0x116), 50)
                self.assertEqual(board.get(0x5D8 + 52 + 4*slot, 4), 101)
                self.assertFalse(board.led)

    def test_defer_replace_and_rollback(self):
        for radio in (0, 1):
            b = Radio()
            for args in ({"channel": 25}, {"ident": 0}, {"key": 0xD789}):
                b.request(radio, 2, 1, **args)
                b.poll()
            self.assertEqual(b.writes, 0)
            b.set(0x39, 10)
            b.request(radio, 2, 1)
            b.poll()
            b.request(radio, 1, 2)
            b.poll()
            self.assertEqual(b.writes, 0)
            b.set(0x39, 0)
            b.poll()
            self.assertEqual((b.get(0x5A0), b.writes), (1, 1))
            b.request(radio, 2, 1)
            b.poll()
            self.assertEqual((b.get(0x5A0), b.writes), (1, 1))
            b.fail_write = True
            b.request(radio, 2, 3)
            b.poll()
            self.assertEqual((b.get(0x5A0), b.get(0xA01), b.writes), (1, 5, 2))
            b.fail_write = False
            b.request(radio, 2, 4)
            b.poll()
            self.assertEqual((b.get(0x5A0), b.writes), (2, 3))

    def test_build_without_ar(self):
        img = _image("ad100proii", anti_replay=False)
        for value, want in ((2, 1), (6, 1), (0xA2, 1), (0xA6, 1), (255, 0)):
            u, _, _, _, preset, boot, _ = m._make_boot_uc(img)
            preset(100, value)
            boot()
            self.assertEqual(u.mem_read(m.STATE_BYTE, 1)[0], want)
        u, trap, calls, _, stop, call = m._make_menu_uc(img)
        stop(trap)
        u.mem_write(m.RAM_CUR_PAGE, b"\2")
        u.mem_write(m.RAM_SEL_ROW, b"\r")
        u.mem_write(m.POOL_VAL14, b"\x01\0\0\0")
        for expected in (1, 0, 1, 0):
            call(m.P4_FUNNEL_ENTRY, r0=5)
            self.assertEqual(u.mem_read(m.STATE_BYTE, 1)[0], expected)


if __name__ == "__main__":
    main(verbosity=2)
