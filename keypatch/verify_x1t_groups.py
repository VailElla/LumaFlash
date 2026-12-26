"""Drive both menu directions and reboot using only the native NVM bytes."""

import unittest
from functools import partial

from verify_segment_avr import BOARDS, NVM, Shoe
from verify_segment_contact import THUMB, F
from verify_x1t_avr import RADIO, Bench, panel
from verify_x1t_panel import PROFILES, R0, R1, Controller


def arm(d, mem):
    b = Controller(d)

    def read(u, *_):
        u.reg_write(R0, mem.get(u.reg_read(R0), 255))
        b.skip(u)

    def write(u, *_):
        mem[u.reg_read(R0)] = u.reg_read(R1) & 255
        b.skip(u)

    b.hook(b.field("read"), read)
    b.hook(b.field("reset"), write)
    b.call(0xA334 if d == "x1tf" else 0xA724)

    def save():
        b.set(b.word(0x800AF8C if d == "x1tf" else 0x800AD44), 1)
        b.call(0xADC0 if d == "x1tf" else 0xABD8)

    def switch(down):
        b.uc.reg_write(R0 + 6, b.field("modes"))
        b.edit(b.e.grp_cfn_idx, "dec" if down else "inc")

    return b, save, switch


def avr(d, mem):
    b = Bench(d)
    b.mem = mem
    load, store, dirty, wait, _ = NVM[d]
    b.u.stubs[wait] = lambda _: None
    b.run(load)

    def save():
        b.u.sram[dirty] = 1
        b.run(store)

    return b, save, lambda down: b.edit(b.first - 1, down)


class Groups(unittest.TestCase):
    def boot(self, d):
        self.d = d
        if d in RADIO:
            b, self.save, self.offset = avr(d, self.mem)
            self.fields = panel.FIELDS[d]
            self.read = lambda a: bytes(b.u.sram[a : a + 5])
            self.put = lambda a, x: b.u.sram.__setitem__(slice(a, a + len(x)), x)
            self.width = lambda down: b.edit(7 if d == "x1tn" else 6, down)
            self.index = lambda: b.u.sram[b.e["gr_ram"]]
        else:
            b, self.save, self.offset = arm(d, self.mem)
            self.fields = [b.field("external") + 6 * n for n in range(4)]
            self.read = lambda a: bytes(b.uc.mem_read(a, 5))
            self.put = b.uc.mem_write
            self.width = self.offset
            self.index = lambda: b.byte(b.field("group")) - 1
        self.b = b

    def rows(self):
        return list(zip(*(self.read(a) for a in self.fields)))

    def setrow(self, i, values):
        for a, x in zip(self.fields, values):
            self.put(a + i, bytes([x]))

    def start(self, d):
        self.mem = {(0, 0): 60, (0, 1): 93} if d in RADIO else {0: 60, 1: 93}
        self.boot(d)
        self.width(False)
        unit = 8 if d == "x1tc" else 6
        self.expected = [
            (mode, unit * (i % 3), i * unit, i * unit)
            for i, mode in enumerate((1, 0, 6, 1, 1, 1))
        ]
        for i, row in enumerate(self.expected[:5]):
            self.setrow(i, row)

    def test_round_trip_and_cold_boot(self):
        for d in (*RADIO, *PROFILES):
            with self.subTest(d=d):
                self.start(d)
                self.offset(False)
                self.assertEqual(self.index(), 1)
                self.assertEqual(self.rows()[:4], self.expected[1:5])
                self.assertEqual(self.rows()[4][0], 6)
                self.setrow(4, self.expected[5])
                self.save()
                self.boot(d)
                self.assertEqual(self.index(), 1)
                self.assertEqual(self.rows(), self.expected[1:])
                self.offset(True)
                self.assertEqual(self.rows(), self.expected[:5])
                self.width(True)
                self.assertEqual([r[0] for r in self.rows()[3:]], [6, 6])
                self.save()
                self.boot(d)
                self.width(False)
                self.assertEqual(self.rows(), self.expected[:5])
                self.offset(False)
                self.assertEqual(self.rows(), self.expected[1:])

    def test_address_after_each_reboot(self):
        for d in (*RADIO, *PROFILES):
            with self.subTest(d=d):
                self.start(d)
                for i in (1, 2, 3, 4, 5, 4, 3, 2, 1, 0) if d in RADIO else (1, 0):
                    self.offset(i < self.index())
                    if i == 1:
                        self.setrow(4, self.expected[5])
                    self.save()
                    self.boot(d)
                    self.assertEqual(self.index(), i)
                    self.assertEqual(self.rows()[: 6 - i], self.expected[i : i + 5])
                    for slot in range(5):
                        if d in RADIO:
                            frames = self.b.tx_send(0xBC, 0, slot)
                        else:
                            self.b.frames.clear()
                            self.b.call(self.b.tx, slot, 0xBC, 0)
                            frames = self.b.frames
                        self.assertEqual(frames[-1][1], (10 + i + slot) % 16)

    def test_reset_discards_hidden_rows(self):
        for d in (*RADIO, *PROFILES):
            with self.subTest(d=d):
                self.start(d)
                self.offset(False)
                self.setrow(4, self.expected[5])
                self.offset(True)
                self.save()
                if d in RADIO:
                    self.b.transfer("reset")
                else:
                    self.b.call(0x42E0 if d == "x1tf" else 0x4720)
                self.boot(d)
                self.width(False)
                self.offset(False)
                self.assertEqual(self.rows()[4][0], 6)

    def test_n_ttl_in_manual_only_position(self):
        self.start("x1tn")
        self.width(True)
        self.setrow(2, (0, 6, 12, 12))
        self.width(False)
        self.offset(True)
        self.assertEqual(self.rows()[3], (6, 6, 12, 12))
        self.save()
        self.boot("x1tn")
        self.assertEqual(self.rows()[3][0], 6)
        self.offset(False)
        self.assertEqual(self.rows()[2], (0, 6, 12, 12))
        self.offset(True)
        self.setrow(3, (1, 6, 18, 18))
        self.offset(False)
        self.assertEqual(self.rows()[2], (1, 6, 18, 18))

    def test_mode_key_cancels_parked_ttl(self):
        # Both native MODE handlers fetch the selected row, cycle its
        # mode and store it. No intermediate poll or save is required.
        for start, end in ((0x71F8, 0x725A), (0x728A, 0x72E8)):
            for position in (4, 5):
                with self.subTest(start=start, position=position):
                    self.start("x1tn")
                    self.setrow(2, (0, 6, 12, 12))
                    for _ in range(position - 3):
                        self.offset(True)
                    b = self.b
                    b.u.sram[0x2656:0x2658] = bytes([position, 0])
                    self.assertEqual(self.rows()[position - 1][0], 6)
                    for mode in (1, 6):
                        b.run(start, end)
                        self.assertEqual(self.rows()[position - 1][0], mode)
                    self.save()
                    self.boot("x1tn")
                    for _ in range(position - 3):
                        self.offset(False)
                    self.assertEqual(self.rows()[2], (6, 6, 12, 12))

    def test_hidden_range_change(self):
        for d in (*RADIO, *PROFILES):
            for low in (True, False):
                for three in (True, False):
                    with self.subTest(d=d, low=low, three=three):
                        self.start(d)
                        b = self.b
                        item = b.first + (1 if low else 2)
                        up, down = (False, True) if d in RADIO else ("inc", "dec")
                        unit = 8 if d == "x1tc" else 6
                        b.edit(item, up)
                        old = 10 * unit if low else 254
                        bounded = 7 * unit if low else 0
                        row = 4 if three else 0
                        self.setrow(row, (1, 0, old, old))
                        if three:
                            self.width(True)
                        else:
                            self.offset(False)
                        b.edit(item, down)
                        b.edit(item, up)
                        self.save()
                        self.boot(d)
                        if three:
                            self.width(False)
                        else:
                            self.offset(True)
                        self.assertEqual(self.rows()[row], (1, 0, bounded, bounded))

    def test_foreground_resends_equal_values_after_shift(self):
        for d in RADIO:
            for ar in (False, True):
                with self.subTest(d=d, ar=ar):
                    shoe = Shoe(d, ar, True)
                    b = shoe.q
                    b.edit(7 if d == "x1tn" else 6)
                    # A through F have identical M levels. Only the
                    # destination changes between successive native polls.
                    for addr, value in ((shoe.mode, 1), (shoe.power, 3 * b.unit)):
                        shoe.mem[addr : addr + 5] = bytes([value] * 5)
                    b.edit(b.first - 1)
                    shoe.mem[shoe.mode + 4] = 1
                    shoe.mem[shoe.power + 4] = 3 * b.unit
                    for offset in (1, 0, 1, 0):
                        if offset != shoe.mem[b.e["gr_ram"]]:
                            b.edit(b.first - 1, not offset)
                        b.frames.clear()
                        b.run(*shoe.poll)
                        self.assertEqual(
                            [(g, p) for _, g, k, p in b.frames if k == 0xBC],
                            [(n + 10 + offset, 30) for n in range(5)],
                        )

    def test_erased_first_boot_then_poll_without_reload(self):
        for d in (*RADIO, *PROFILES):
            with self.subTest(d=d):
                # No signature, preseeded group data, second boot or injected
                # modes: execute factory initialization and edit GR directly.
                self.mem = {}
                self.boot(d)
                b = self.b
                if d in RADIO:
                    poll, waits = BOARDS[d][-2:]
                    for wait in waits:
                        b.u.stubs[wait] = lambda _: None
                    foreground = partial(b.run, *poll)
                else:
                    _, start, end, _, waits, _ = THUMB[d]
                    for wait in waits:
                        b.hook(F + wait, b.skip)
                    foreground = partial(b.call, start, end=end)
                for reverse in (False, True, False):
                    self.offset(reverse)
                    b.frames.clear()
                    foreground()
                    self.assertEqual(self.index(), int(not reverse))
                    if d == "x1ts":
                        self.assertEqual(b.u.sram[0x21B6], 3)
                        self.assertEqual([row[0] for row in self.rows()[3:]], [6, 6])
                    if not reverse:
                        self.assertEqual(self.rows()[4][0], 6)
                        muted = (14, 15) if d == "x1ts" else (15,)
                        for group in muted:
                            self.assertEqual(
                                [
                                    p
                                    for _, g, k, p in b.frames
                                    if g == group and k == 0xBC
                                ],
                                [255],
                            )

    def test_all_offsets(self):
        for d in RADIO:
            with self.subTest(d=d):
                self.start(d)
                for i in range(16):
                    self.assertEqual(self.index(), i)
                    if i >= 5:
                        self.setrow(0, (1, 0, i, i))
                    self.offset(False)
                self.assertEqual(self.rows(), self.expected[:5])
                for i in reversed(range(16)):
                    self.offset(True)
                    self.assertEqual(self.index(), i)
                    self.assertEqual(
                        self.rows()[0], (1, 0, i, i) if i >= 5 else self.expected[i]
                    )

    def test_invalid_bank_mutes_displaced_row(self):
        for d in (*RADIO, *PROFILES):
            with self.subTest(d=d):
                self.start(d)
                self.offset(False)
                self.save()
                check = (1, 50) if d in RADIO else 63
                self.mem[check] ^= 1
                self.boot(d)
                self.offset(True)
                self.assertEqual(self.rows()[0][0], 6)
                self.assertEqual(self.rows()[1:], self.expected[1:5])


if __name__ == "__main__":
    unittest.main()
