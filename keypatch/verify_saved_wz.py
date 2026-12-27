"""Read the WZ settings sector before handing the same CPU to a digital shoe."""

from __future__ import annotations

import unittest

from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_PRIMASK, UC_ARM_REG_R0
from verify_it32_sync import Camera, x5
from verify_it32_wz import Board, F, R, cold, get, put, sector, tx
from verify_panel_ui import _image
from verify_trigger_contact import receive

PAGE = F + 0xB800
SAVE = F + 0x1FEF0
LEVELS = R + 0xB05
MODES = R + 0xAFA
ALL = R + 0x1FF94


def initial(slot):
    mount = x5._SLOTS[slot][0]
    first = int(mount != 1)
    q = cold(Board(), mount=mount)
    tx(q, first)
    u = q.u
    put(u, R + 0xBC, mount)
    put(u, R + 0x154C, 3)  # menu copy of the selected radio role
    put(u, MODES - 1, 1)
    put(u, ALL, 1)
    # C uses A-D, the other mounts reserve row zero for the head.
    u.mem_write(MODES, bytes([1] * (first + 1) + [2] * (3 - first)))
    u.mem_write(LEVELS, bytes([23] * first + [29] + [55] * (3 - first)))
    u.mem_write(R + 0xB3C, bytes([1] * (first + 1) + [0] * (3 - first)))
    return q


def dial(q, slot, target):
    row = int(x5._SLOTS[slot][0] != 1)
    u = q.u
    put(u, R + 0xAEA, row)
    start = get(u, LEVELS + row)
    for value in range(start, target):
        for n, v in enumerate((1, value, 1, LEVELS, R + 0xAEA)):
            u.reg_write(UC_ARM_REG_R0 + n, v)
        pc = F + 0x14A3A
        u.emu_start(pc | 1, pc + 8, count=900)
        assert u.reg_read(UC_ARM_REG_PC) == pc + 8
        assert get(u, LEVELS + row) == value + 1
    assert get(u, LEVELS + row) == target


def save(q):
    q.ops.clear()
    q.attempts.clear()
    put(q.u, R + 0x820, 1)
    q.call(SAVE)
    assert not q.u.reg_read(UC_ARM_REG_PRIMASK)
    assert get(q.u, R + 0x820) == 0


def record(i):
    base = PAGE + i * 80
    return [*range(base + 4, base + 80, 4), base]


class Saved(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lamp = _image("ad200proii_mask")

    def read(self, q, index, level, slot=0):
        mount = x5._SLOTS[slot][0]
        first = int(mount != 1)
        n = cold(Board(), sector(q), mount)
        self.assertFalse(n.ops or n.attempts)
        self.assertEqual(get(n.u, R + 0x81E), index)
        self.assertEqual(get(n.u, R + 0x828), 3)
        self.assertEqual(get(n.u, ALL), 1)
        self.assertEqual(n.u.mem_read(MODES + first, 2), bytes([1, 2]))
        self.assertEqual(n.u.mem_read(LEVELS + first, 2), bytes([level, 55]))
        self.assertEqual(n.u.mem_read(R + 0xB3C + first, 2), bytes([1, 0]))
        return n

    def output(self, n, slot, level):
        camera = Camera("it32_wz", None, slot, booted=n)
        # The S interrupt samples the meter again. Supply a stable
        # conversion and stub only DMA stop/restart around the filter.
        for pc in (0x19628, 0x194AC):
            n.stub(F + pc, lambda *_: 0)
        for i in range(4):
            put(n.u, R + 0x14E0 + 24 * i, 495 * 4, 4)
        shot = camera.shutter(0, "late")
        self.assertEqual(shot["dispatch"], 1)
        frames = list(map(bytes.fromhex, shot["frames"]))
        self.assertEqual(frames[-1], b"\xd5\x19")
        self.assertIn(bytes([0xA9, 10, 0xBC, level]), frames)
        self.assertIn(b"\xa9\x0b\xbc\xff", frames)
        width = receive(self.lamp, frames[:-1], frames[-1:], level)
        self.assertEqual(width, {30: 295, 50: 134}[level])

    def test_saved_dial_on_seven_shoes(self):
        for slot in range(7):
            with self.subTest(slot=slot):
                q = initial(slot)
                for index, level in enumerate((30, 50), 1):
                    dial(q, slot, level)
                    save(q)
                    self.assertEqual(q.ops, record(index))
                    save(q)
                    self.assertFalse(q.ops or q.attempts)
                    self.output(self.read(q, index, level, slot), slot, level)

    def test_interrupted_append(self):
        for error in ("reject_after", "drop_after"):
            for stop in range(20):
                with self.subTest(error=error, words=stop):
                    q = initial(0)
                    dial(q, 0, 30)
                    save(q)
                    # Let the one-shot delay from cold initialization
                    # expire before measuring retries for the next edit.
                    for _ in range(10):
                        q.call(SAVE)
                    self.assertEqual(get(q.u, R + 0x822, 2), 0)
                    first = sector(q)
                    dial(q, 0, 50)
                    setattr(q, error, stop)
                    save(q)
                    self.assertEqual(q.ops, record(2)[:stop])
                    self.assertEqual(q.attempts, record(2)[:stop + 1])
                    self.assertEqual(sector(q)[:0x38A4], first[:0x38A4])
                    n = self.read(q, 1, 30)
                    snapshot = sector(q)
                    for _ in range(40):
                        q.call(SAVE)
                    self.assertEqual(sector(q), snapshot)
                    self.assertEqual(q.attempts, record(2)[:stop + 1])

                    # Retry the same change on the running board and on a
                    # new board with only the incomplete sector retained.
                    setattr(q, error, None)
                    dial(n, 0, 50)
                    for machine in (q, n):
                        save(machine)
                        index = 3 if stop else 2
                        self.assertEqual(machine.ops, record(index))
                        self.read(machine, index, 50)
                    self.assertEqual(sector(q), sector(n))

    def test_last_slot_and_wrap(self):
        q = initial(0)
        for i in range(1, 25):
            put(q.u, LEVELS + 1, 30 if i % 2 else 50)
            if i == 24:
                q.reject_after = 19
            save(q)
            self.assertEqual(q.ops, record(i)[:19 if i == 24 else 20])
        n = self.read(q, 23, 30)
        dial(n, 0, 50)
        save(n)
        self.assertEqual(n.ops, [0, *record(0)])
        self.assertEqual(sector(n)[0x3850:], b"\xff" * (0x4000 - 0x3850))
        self.output(self.read(n, 0, 50), 0, 50)


if __name__ == "__main__":
    unittest.main()
