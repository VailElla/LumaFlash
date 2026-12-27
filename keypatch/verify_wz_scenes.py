"""WZ typed scene records, native boot selection and X5 output after recall."""
from __future__ import annotations

import unittest

from unicorn.arm_const import UC_ARM_REG_PRIMASK
from verify_it32_lights import Touch
from verify_it32_sync import Camera, x5
from verify_it32_wz import F, R, get, put, sector
from verify_saved_wz import ALL, LEVELS, MODES, PAGE, SAVE, record
from verify_panel_ui import _image
from verify_trigger_contact import receive

FIRST = R + 0xC9
COMP = R + 0xB26
FLAGS = R + 0xB3C
PREF = R + 0x154C
STATUS = R + 0x1FC20
INDEX = R + 0x81E


def open_page(slot=0, data=None):
    profile = x5._SLOTS[slot][0]
    b = Touch("it32_wz", False, int(profile != 1), saved=data, profile=profile)
    put(b.u, PREF, 3)
    put(b.u, MODES - 1, 1)
    put(b.u, ALL, 1)
    b.tap(30, 16)
    b.tap(100, 50)
    assert b.screen()[1] == b"Groups"
    b.q.ops.clear()
    b.q.attempts.clear()
    return b


def set_groups(b, level, *, ttl=False):
    u = b.u
    first = get(u, FIRST)
    u.mem_write(MODES, bytes(([1] if first else []) + [1, 2, 0 if ttl else 2] + ([] if first else [1])))
    u.mem_write(LEVELS, bytes(([23] if first else []) + [level, 55, 25] + ([] if first else [60])))
    u.mem_write(FLAGS, bytes(int(m != 2) for m in u.mem_read(MODES, 4)))
    put(u, COMP + first + 2, 250)


def status(b):
    return b.screen()[1]


def store(b, slot=1):
    b.tap(80 * slot - 40, 51)
    b.tap(65, 148)
    assert status(b) == b"Save again"
    b.tap(65, 148)
    assert status(b) == b"Writing"
    assert not b.idle()
    assert not b.u.reg_read(UC_ARM_REG_PRIMASK)


def load(b, slot=1):
    b.tap(80 * slot - 40, 51)
    b.tap(247, 148)
    return status(b)


class Scenes(unittest.TestCase):
    def test_four_slots_reboot_and_exit(self):
        for shoe in (0, 3):
            b = open_page(shoe)
            first = get(b.u, FIRST)
            self.assertEqual(load(b), b"Empty")
            for slot in range(1, 5):
                set_groups(b, 10 * slot, ttl=True)
                before = len(b.q.ops)
                store(b, slot)
                self.assertEqual(status(b), b"Saved")
                base = PAGE + 2 * slot * 80
                self.assertEqual(b.q.ops[before:], record(2*slot-1) + [*range(base+4, base+44, 4), base])
            b = open_page(shoe, sector(b.q))
            self.assertEqual(get(b.u, INDEX), 7)
            for slot in (4, 1, 3, 2):
                u = b.u
                u.mem_write(MODES, b"\1" * 4)
                u.mem_write(LEVELS, b"\x2c" * 4)
                u.mem_write(COMP, bytes(4))
                u.mem_write(FLAGS, b"\1" * 4)
                self.assertEqual(load(b, slot), b"Loaded")
                self.assertEqual(u.mem_read(MODES+first, 3), b"\1\2\0")
                self.assertEqual(u.mem_read(FLAGS+first, 3), b"\1\0\1")
                self.assertEqual(get(u, COMP+first+2), 250)
                self.assertEqual(get(u, LEVELS+first), slot*10)
                self.assertEqual(get(u, LEVELS if first else LEVELS+3), 44 if first else 60)
                self.assertFalse(b.wire)
            b.tap(30, 16)
            self.assertEqual(get(b.u, STATUS), 0)

    def test_seven_shoes_after_boot(self):
        lamp = _image("ad200proii_mask")
        for shoe in range(7):
            with self.subTest(shoe=shoe):
                b = open_page(shoe)
                set_groups(b, 30)
                store(b)
                b = open_page(shoe, sector(b.q))
                set_groups(b, 50)
                self.assertEqual(load(b), b"Loaded")
                b.tap(30, 15)
                camera = Camera("it32_wz", None, shoe, booted=b.q)
                for pc in (0x19628, 0x194AC):
                    b.q.stub(F + pc, lambda *_: 0)
                for i in range(4):
                    put(b.u, R + 0x14E0 + 24*i, 495*4, 4)
                shot = camera.shutter(0, "late")
                self.assertEqual(shot["dispatch"], 1)
                frames = list(map(bytes.fromhex, shot["frames"]))
                self.assertEqual(frames[-1], b"\xd5\x19")
                self.assertIn(b"\xa9\x0a\xbc\x1e", frames)
                self.assertIn(b"\xa9\x0b\xbc\xff", frames)
                self.assertEqual(receive(lamp, frames[:-1], frames[-1:], 30), 295)

    def test_cut_after_each_word(self):
        old = open_page()
        set_groups(old, 30)
        store(old)
        saved = sector(old.q)
        for fault in ("reject_after", "drop_after"):
            for stop in range(31):
                with self.subTest(fault=fault, words=stop):
                    b = open_page(data=saved)
                    set_groups(b, 50)
                    setattr(b.q, fault, stop)
                    store(b)
                    self.assertEqual(status(b), b"Save failed")
                    self.assertEqual(len(b.q.ops), stop)
                    self.assertFalse(b.idle(3))
                    resumed = open_page(data=sector(b.q))
                    self.assertEqual(load(resumed), b"Loaded")
                    self.assertEqual(get(resumed.u, LEVELS+1), 30)
                    set_groups(resumed, 50)
                    store(resumed)
                    self.assertEqual(status(resumed), b"Saved")
                    again = open_page(data=sector(resumed.q))
                    self.assertEqual(load(again), b"Loaded")
                    self.assertEqual(get(again.u, LEVELS+1), 50)

    def test_incompatible_state_never_partially_loads(self):
        b = open_page()
        put(b.u, R + 0x1FD00, 0x96)
        set_groups(b, 125)
        store(b)
        saved = sector(b.q)
        for shoe in (0, 3):
            q = open_page(shoe, saved)
            set_groups(q, 40)
            before = bytes(q.u.mem_read(MODES, 72))
            self.assertEqual(load(q), b"Check setup")
            self.assertEqual(q.u.mem_read(MODES, 72), before)
            self.assertFalse(q.q.ops)
        b.tap(65, 148)
        b.tap(120, 60)
        b.tap(65, 148)
        self.assertEqual(status(b), b"Save again")
        self.assertEqual(sector(b.q), saved)

    def test_rollover_corruption_and_factory(self):
        b = open_page()
        set_groups(b, 30)
        store(b)
        set_groups(b, 50)
        store(b)
        damaged = bytearray(sector(b.q))
        damaged[PAGE - F - 0x8000 + 4*80 + 9] ^= 1
        prior = open_page(data=bytes(damaged))
        self.assertEqual(load(prior), b"Loaded")
        self.assertEqual(get(prior.u, LEVELS+1), 30)
        # Roll over with ordinary edits only. Exactly one erase must service
        # both records. The native scan must still choose a settings header.
        b.q.ops.clear()
        for i in range(21):
            put(b.u, LEVELS+1, 20 + i)
            put(b.u, R + 0x820, 1)
            b.q.call(SAVE)
        self.assertEqual(b.q.ops.count(0), 1)
        self.assertEqual(get(b.u, INDEX), 0)
        self.assertEqual(get(b.u, PAGE), 0x5A)
        self.assertNotEqual(get(b.u, PAGE+80), 0x5A)
        reboot = open_page(data=sector(b.q))
        self.assertEqual(load(reboot), b"Loaded")
        self.assertEqual(get(reboot.u, LEVELS+1), 50)
        reboot.q.call(F + 0xD32C)
        blank = open_page(data=sector(reboot.q))
        self.assertEqual(load(blank), b"Empty")


if __name__ == "__main__":
    unittest.main()
