"""Check the local PULS control from a detent to the modeling timer.

Use the native key, readiness and lamp tasks. GPIO and timer writes are
observations in virtual memory. They cannot measure brightness or duration.
"""
from itertools import product
import unittest

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PRIMASK as PM

import feature_catalog as c
from devices import load
from families import speedlite_pages as pages
from verify_lamp_blanking import Board, DOT, RAMP, TIMER, hss_timer, sequences
from verify_lamp_properties import LEVELS
from verify_low_hss import read
from verify_panel_ui import F, R, _image, _original
from verify_speedlite_contact import Shoe, call
from verify_speedlite_pages import Dial
from verify_speedlite_sync import Digital
from verify_x5_chain import put

MODE, COUNT = pages.WORK + 69, pages.WORK + 70


def toggle(d, u, enable=True):
    spec = load(d).SPEC
    index = spec["cfn_idx_ram"]
    edit = spec["val_edit_ram"]
    menu = spec["cfn_open_ram"]
    put(u, menu, 1)
    put(u, edit, 0)
    put(u, index, 0)
    call(u, spec["dec_fn"])
    if read(u, index+1) == 3:  # TX adds LINK and TCM after PULS
        call(u, spec["dec_fn"])
        call(u, spec["dec_fn"])
    if read(u, index) != spec["cfn_item_count"] + 15:
        raise AssertionError(("PULS", d, read(u, index)))
    put(u, edit, 1)
    call(u, spec["inc_fn" if enable else "dec_fn"])
    put(u, menu, 0)
    put(u, edit, 0)
    put(u, index, 0)


def timer_for(d, u):
    put(u, R + DOT[d][3], TIMER, 4)
    n, switch = LEVELS[d]
    put(u, R + switch, 1)
    put(u, R + n, 4)
    return (1 << 16, 28) if d in c.V1_PRO else (1, 16)


class LocalLight(unittest.TestCase):
    def test_build_and_page(self):
        self.assertEqual(set(pages.LAMP), c.DOT)
        for d in sorted(c.DOT):
            spec = load(d).SPEC
            with self.subTest(device=d):
                disabled = _image(d, led_flash_mode=False)
                self.assertFalse(pages.pulse_enabled(disabled, spec))
                old = _original(d)
                task, _, gates = pages.LAMP[d]
                for pc in (*gates, task + (26 if d in c.V860_III else 30)):
                    p = F + pc - pages.BASE
                    self.assertEqual(disabled[p:p+4], old[p:p+4])
                for program in (False, True):
                    q = Dial(d, program)
                    u = q.u
                    self.assertTrue(pages.pulse_enabled(q.image, spec))
                    self.assertEqual(read(u, MODE), 0)
                    t = timer_for(d, u)
                    row = q.height-1
                    q.select(row)
                    off = q.screen()
                    for role in (0, 4, 3):
                        put(u, q.role, role)
                        q.turn(row)
                        self.assertNotEqual(q.screen(), off)
                        self.assertTrue(read(u, MODE))
                        self.assertFalse(q.idle() or read(u, TIMER, 4) & t[0])
                        q.turn(row, -1)
                        self.assertEqual(q.screen(), off)
                    put(u, R+DOT[d][4], 1)
                    q.turn(row)
                    self.assertFalse(read(u, MODE))
                    self.assertNotEqual(q.screen(), off)
                    put(u, R+DOT[d][4], 0)
                    q.turn(row)
                    self.assertTrue(read(u, MODE))
                    call(u, F + q.page.boot)
                    self.assertEqual(read(u, MODE, 2), 0)

    def test_remote_steps(self):
        for d in sorted(c.DOT):
            with self.subTest(device=d):
                a = Board(d)
                u = a.u
                a.send(0xA9, 10, 0xB1, 1)
                a.send(0xA9, 10, 0xBC, 60)
                a.send(0xA9, 10, 0xD3, 1)
                a.send(0xA9, 10, 0xD1, 10)
                a.steps(2)
                self.assertTrue(a.enabled())
                toggle(d, u)
                self.assertFalse(a.enabled())
                # Changing from INTER during recovery must finish its
                # existing hold without relighting the idle timer.
                put(u, a.hold, 3)
                for remaining in (2, 1, 0):
                    a.steps()
                    self.assertEqual((read(u, a.hold), a.enabled()), (remaining, 0))
                for i, target in enumerate(RAMP):
                    put(u, a.ready, 1)
                    a.send(0xA9, 10, 0xD1, 10*(i+1))
                    a.send(0xA9, 11, 0xD1, 20)
                    a.steps()
                    self.assertFalse(a.enabled())
                    a.send(0xD5, 9)
                    self.assertEqual(a.gates, [(1, a.mask), (0, a.mask)])
                    self.assertEqual(a.state(), (1, i, 0, a.mask, target))
                    self.assertEqual(read(u, COUNT), 16)
                    self.assertEqual(a.p.read(a.p.power), 60)
                    a.steps(15)
                    self.assertTrue(a.enabled())
                    a.steps()
                    self.assertEqual((a.enabled(), read(u, COUNT)), (0, 0))
                for mode, val in ((0xD3, 0), (0xD3, 1), (0xD6, 2)):
                    a.send(0xA9, 10, mode, val)
                    a.steps()
                    self.assertEqual((a.enabled(), read(u, COUNT)), (0, 0))
                # Cancel at a nonzero hold. Neither the next ON nor the
                # end of a board-level stop may resurrect the old release.
                p = pages.BASE + len(_original(d)) + pages.dial.OFFSETS["lamp_profile"]
                stop = read(u, p+16, 4)
                for why, immediate in (("off", False), ("stop", False), ("off", True), ("stop", True)):
                    put(u, a.ready, 1)
                    a.send(0xD5, 9)
                    self.assertTrue(a.enabled())
                    if why == "off":
                        a.send(0xA9, 10, 0xD3, 0)
                    else:
                        put(u, stop, 1)
                    if not immediate:
                        a.steps()
                        self.assertEqual((a.enabled(), read(u, COUNT)), (0, 0))
                    put(u, a.ready, 1)
                    a.send(0xD5, 9)
                    self.assertEqual(a.gates, [(1, 0), (0, 0)])
                    self.assertEqual((a.enabled(), read(u, COUNT)), (0, 0))
                    put(u, stop, 0)
                    a.send(0xA9, 10, 0xD3, 1)
                    a.steps(20)
                    self.assertFalse(a.enabled())
                put(u, a.ready, 0)
                a.send(0xD5, 9)
                self.assertFalse(a.gates or a.enabled())
                toggle(d, u, False)
                a.steps(240)
                self.assertEqual(a.state(), (1, 9, 0, a.mask, 100))

    def test_prepared_and_fast(self):
        trains = list(sequences())
        self.assertEqual(len(trains), 16)
        for d in sorted(c.DOT):
            a = Board(d)
            u = a.u
            put(u, load(d).SPEC["cfn_idx_ram"] + 1, 4)
            put(u, a.ready - 2, 500, 2)
            timer = hss_timer(d, u)
            a.send(0xA9, 80, 0xC0, 1)
            a.send(0xA9, 10, 0xD3, 1)
            a.send(0xA9, 10, 0xD1, 45)
            put(u, a.ready, 1)
            trace = []

            def watch(cpu, access, address, size, value, data):
                if address in (timer, timer+52):
                    trace.append((address, value))

            u.hook_add(UC_HOOK_MEM_WRITE, watch, begin=timer, end=timer+52)
            init = [(p, bytes(u.mem_read(p, n))) for p, n in ((R, 0x2000), (TIMER, 256), (timer, 256))]
            state = u.context_save()
            for slot, high, train in trains:
                with self.subTest(device=d, slot=slot, high=high):
                    for pulse in (False, True):
                        u.context_restore(state)
                        for p, data in init:
                            u.mem_write(p, data)
                        if pulse:
                            toggle(d, u)
                        trace.clear()
                        for frame in train[:-1]:
                            a.send(*frame)
                            self.assertEqual((a.enabled(), read(u, COUNT)), (0, 0))
                        a.send(*train[-1])
                        self.assertTrue(a.gates)
                        self.assertEqual({n for _, n in a.gates}, {a.mask if pulse else 0})
                        self.assertEqual(read(u, COUNT), 16 if pulse else 0)
                        result = [on for on, _ in a.gates], a.delays[:], trace[:], a.commands[:]
                        if not pulse:
                            baseline = result
                        else:
                            self.assertEqual(result, baseline)
                            a.steps(16)
                            self.assertFalse(a.enabled())

    def test_camera_and_center(self):
        for d in sorted(c.DOT):
            q = Digital(d)
            u = q.u
            mask, compare = timer_for(d, u)
            toggle(d, u)
            drive = []

            def watch(cpu, access, addr, size, val, data):
                if addr == 0x48000418 and val == 16:
                    drive.append((read(cpu, TIMER, 4) & mask, read(cpu, TIMER+compare, 4)))
            u.hook_add(UC_HOOK_MEM_WRITE, watch, begin=0x48000418, end=0x48000418)
            for high, mode in product((0, 1), ("M", "TTL")):
                with self.subTest(device=d, high=high, mode=mode):
                    drive.clear()
                    q.start(high, mode, "M")
                    self.assertFalse(read(u, COUNT) or drive)
                    head, rf = q.edge_at(1, True)
                    self.assertTrue(head and rf)
                    self.assertEqual(set(drive), {(mask, 75)})
                    self.assertEqual(read(u, COUNT), 16)
                    self.assertEqual(u.reg_read(PM), 0)
                    for _ in range(16):
                        call(u, F+DOT[d][0])
                    self.assertFalse(read(u, TIMER, 4) & mask)
                    drive.clear()
                    q.start(high, mode, "M")
                    q.set(q.role+2 if q.ch == "c" else q.active, 0)
                    self.assertFalse(q.edge_at(1, True)[0])
                    self.assertFalse(drive or read(u, COUNT))
            for role in (0, 3):
                s = Shoe(d)
                timer_for(d, s.u)
                s.configure(role, 40)
                s.click()
                toggle(d, s.u)
                self.assertEqual(s.edge(pending=0), ([], []))
                self.assertEqual(read(s.u, COUNT), 0)
                _, pulses = s.edge()
                self.assertTrue(pulses)
                self.assertEqual((read(s.u, TIMER, 4) & mask, read(s.u, COUNT)), (mask, 16))


if __name__ == "__main__":
    unittest.main()
