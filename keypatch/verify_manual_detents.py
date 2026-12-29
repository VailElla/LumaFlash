"""Parity of the shared detent policy through the iT32 native dial call sites.

Uses SHA-pinned local iT32/iT32R and WZ firmware images, not a radio model.
Run: python keypatch/verify_manual_detents.py -v
"""

import unittest

from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

import verify_it32_panel as it
import verify_it32_wz as wz

F, R = 0x08000000, 0x20000000
CASES = (0, 1, 2, 3, 6, 7, 9, 10, 66, 69, 70, 71, 79, 80, 81,
         89, 90, 91, 117, 127, 129, 130, 131, 253, 254, 255)
FLOORS = (70, 80, 90, 130)


def next_value(value, dim, unit, floor, boost, third_stops):
    """Independent detent reference in increasing attenuation order."""
    if value == 254:
        return 0 if dim else 254
    if value > 130:
        return 255
    if value > floor:
        return value if dim else floor
    if not dim and value == 0:
        return 254 if boost else 0
    if unit != 3:
        return min(floor, value + unit) if dim else max(0, value - unit)
    if dim:
        return next((n for n in third_stops if n > value), floor)
    return next((n for n in reversed(third_stops) if n < value), 0)


class NativeDetents(unittest.TestCase):
    def test_remote_m_detents_on_each_native_layout(self):
        for device in ("it32", "it32r", "it32_wz"):
            for mount in (0, 1):
                if device != "it32_wz":
                    with self.subTest(device=device, layout=mount):
                        self.exercise(device, mount)
                    continue
                for low_code, boost_code in ((True, True), (True, False),
                                             (False, True), (False, False)):
                    with self.subTest(device=device, layout=mount,
                                      low_code=low_code, boost_code=boost_code):
                        self.exercise(device, mount, low_code, boost_code)

    def exercise(self, device, mount, low_code=True, boost_code=True):
        if device == "it32_wz":
            image = wz.pair(unlock_1024=low_code, overdrive_11=boost_code)[1]
            board = wz.cold(wz.Board(image), mount=mount + 1)
            wz.tx(board, mount)
            group_index, levels = R + 0xAEA, R + 0xB05
            sites = (0x1D964, 0x14A3A)
        else:
            r = device == "it32r"
            board = it.cold(it.Board(device, it.pair(device)[1]), mount=mount + 1)
            it.stage(board, mount)
            group_index, levels = R + 0xAEA + 2 * r, 0x1000FF20
            sites = (0x1D902, 0x1499A) if r else (0x1D96E, 0x14A2E)

        u = board.u
        group = mount  # The first remote row in either native layout.
        it.put(u, group_index, group)

        def step(value, dim, unit, row=group):
            pc = F + sites[dim]
            it.put(u, group_index, row)
            it.put(u, levels + row, value)
            for j, val in enumerate((dim, value, unit, levels, group_index)):
                u.reg_write(UC_ARM_REG_R0 + j, val)
            u.emu_start(pc | 1, pc + 8, count=5000)
            self.assertEqual(u.reg_read(UC_ARM_REG_PC), pc + 8)
            return it.get(u, levels + row)

        floors = (70, 130) if device == "it32_wz" else FLOORS
        for request in floors:
            floor = request if low_code else 70
            third_stops = [n for n in range(floor + 1) if n % 10 in (0, 3, 7)]
            for boost in (False, True):
                if device == "it32_wz":
                    u.mem_write(wz.panel.STATE,
                                bytes([0x96 if request > 70 else 0x6A,
                                       0x4A if boost else 0xBA]))
                else:
                    u.mem_write(R + 0x1FD80,
                                bytes([0x96 if floor > 70 else 0x68,
                                       0x4A if boost else 0xB4]))
                    it.put(u, 0x1000FDA2, 100 if floor == 130 else floor)
                for unit in (1, 3, 10):
                    for dim in (0, 1):
                        for value in CASES:
                            self.assertEqual(
                                step(value, dim, unit),
                                next_value(value, dim, unit, floor, boost and boost_code,
                                           third_stops),
                                (device, mount, request, boost, unit, dim, value),
                            )
        if mount and low_code and boost_code:
            # The default local head retains the stock 1/1024 step limit.
            self.assertEqual(step(100, 1, 1, row=0), 100)


if __name__ == "__main__":
    unittest.main()
