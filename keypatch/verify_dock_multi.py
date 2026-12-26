"""Alternating host Multi settings through the docked camera and real receiver."""

import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PC as PC
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from unicorn.arm_const import UC_ARM_REG_SP as SP
from verify_local_shutter import F, Local, R
from verify_multi import Train
from verify_panel_ui import _image

BODIES = ("it32", "it32r", "it32_wz")


class Controller:
    def __init__(
        self,
        d,
        im,
        slot,
        level=45,
        count=5,
        hz=7,
        enabled=0,
        *,
        all_shoot=True,
        ms=1000,
    ):
        self.cam = cam = Local(d, im, slot=slot)
        self.d = d
        cam.reset(0, 2)
        self.slot = slot
        board = cam.b
        cam.write(cam.role, 3)
        cam.write(board.all, (1 if board.wz else 0xA5) if all_shoot else 0)
        cam.write(board.levels + 12 if board.wz else 0x1000FF34, level)
        shift = 2 * int(board.r)
        # One second for C at the lowest index of the camera shutter
        # table. N accepts 80 for an unbounded exposure.
        cam.write(R + 0xB52 + shift, 0x10 if not board.first else 0x80)
        cam.write(R + 0x872, ms, 2)
        cam.write(R + 0xAE0 + shift, count)
        cam.write(R + 0xAE2 + shift, hz)
        for j in range(5):
            cam.write(R + 0xB3C + shift + j, int(j == board.first + enabled))
        self.bytes = []
        if d == "it32":
            # This host observes the completed A9 bytes at the SPI writer.
            # Keep the packet loop and its completion callback live.
            board.trace_spi = True

            def port(cpu, pc, *_):
                if pc == F + 0x3E484:
                    self.bytes.append(cpu.reg_read(R0))
                cpu.reg_write(PC, cpu.reg_read(LR) | 1)

            for offset in (0x3E484, 0x3E508, 0x3D982, 0x22454, 0x22430):
                cam.u.hook_add(UC_HOOK_CODE, port, begin=F + offset, end=F + offset)
            u = cam.u
            u.reg_write(R0, 1)
            u.reg_write(SP, R + 0xF000)
            u.reg_write(LR, R + 0x10001)
            u.emu_start(F + 0x8E5EF, R + 0x10000, count=500000)
            assert u.reg_read(PC) == R + 0x10000 and u.reg_read(R0) == 1
            self.fifo(board.updates)
            board.updates.clear()

    def fifo(self, updates):
        assert self.bytes == [v for frame in updates for v in (127, *frame, 53, 59)]
        self.bytes.clear()

    def shot(self, phase="late"):
        row = self.cam.shoot(phase, 0)
        if self.d == "it32":
            self.fifo(self.cam.b.updates)
            self.cam.b.updates.clear()
        return row


def rotation(d, im, receiver, slot):
    a = Controller(d, im, slot)
    b = Controller(d, im, slot, 60, 3, 9, 1)
    lamps = [Train(receiver, address) for address in (10, 11)]
    for master, phase in ((a, "late"), (b, "armed"), (a, "last"), (b, "late")):
        owner = int(master is b)
        row = master.shot(phase)
        frames = row["frames"]
        traces = []
        for lamp in lamps:
            start = len(lamp.r.widths)
            if frames and frames[-1] == "d519":
                lamp.feed(*frames[:-1])
                lamp.calculate()
                lamp.feed("d519", "d519")
            trace = lamp.result()
            trace["widths"] = trace["widths"][start:]
            traces.append(trace)
        yield {**row, "owner": owner, "lamps": traces}


def check(row):
    owner = row["owner"]
    d = row["device"]
    frames = row["frames"]
    n, hz, p = (3, 9, 60) if owner else (5, 7, 45)
    assert row["dispatch"] == 1 and frames[-2:] == ["a950b402", "d519"], row
    assert "a950b300" in frames and "a950b102" in frames, row
    assert frames[-4:-2] == [f"a950be{n:02x}", f"a950bf{hz:02x}"], row
    width = (
        16 if d == "it32" else 3 if d == "it32_wz" and row["slot"] not in (3, 6) else 4
    )
    for j in range(width):
        group = (j + 10) % 16
        power = p if j == owner else 255
        values = [int(f[-2:], 16) for f in frames if f.startswith(f"a9{group:02x}bd")]
        assert values and set(values) == {power}, (j, row)
    lamp, off = row["lamps"][owner], row["lamps"][1 - owner]
    assert off["widths"] == [] and lamp["level"] == p and len(lamp["widths"]) == n, row
    assert lamp["period"] == 50000 // hz and lamp["prescaler"] == 1680, row


class DockMulti(unittest.TestCase):
    def test_rotation(self):
        receiver = _image("ad200proii_mask")
        for d in BODIES:
            im = _image(d)
            for i in range(7):
                with self.subTest(device=d, slot=i):
                    for row in rotation(d, im, receiver, i):
                        check(row)

    def test_one_duration_and_busy(self):
        for d in BODIES:
            im = _image(d)
            for i in range(7):
                with self.subTest(device=d, slot=i):
                    c = Controller(d, im, i, all_shoot=False, ms=300)
                    row = c.shot()
                    self.assertEqual(row["frames"][-1], "d519")
                    self.assertEqual(
                        row["frames"][-4], "a950be02" if i in (3, 6) else "a950be05"
                    )
                    self.assertFalse(any(f.startswith("a90dbd") for f in row["frames"]))
                    if d == "it32":
                        c = Controller(d, im, i)
                        c.cam.write(0x1000FC62, 1)
                        row = c.shot()
                        self.assertFalse(set(row["frames"]) & {"a950b402", "d519"})


if __name__ == "__main__":
    unittest.main()
