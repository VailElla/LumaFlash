"""Digital X5 interrupts on the same bodies used in the center-contact tests."""

from __future__ import annotations

import itertools
import unittest

from families.it32_direct import _MAIN_TEST
from shutter_replay import manual_timing, checksum_edge, interleave, interrupt
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
from verify_shoot_x5 import _run
from verify_sync import check_order, check_receivers
from verify_x5_chain import PIN, SITES, Body, F, R, get, h, load, put, x5

# EXTI vector, normal digital handler, D5 FIFO entry, fast strobe,
# EXTI clear, preload expiry. These are main CPU addresses.
MAP = {
    "it32": (0x1686C, 0x139DC, 0x30D40, 0x30C38, 0x1A00C, 0x26F94),
    "it32r": (0x16A98, 0x13944, 0x30D1C, 0x30C28, 0x19F54, 0x26F98),
    "it32_wz": (0x16858, 0x139DC, 0x30F04, 0x30DFC, 0x19FF8, 0x27028),
}
STOP = R + 0x10000
ARMED = R + 0x840


class Camera(Body):
    def __init__(self, d, im, i, *, booted=None):
        super().__init__(d, im, i, booted=booted)
        u = self.u
        self.r = d == "it32r"
        irq, digital, normal, fast, clear, self.expire = MAP[d]
        self.handler = F + irq
        self.entry = F + 0x289B8 + self.s.shift
        self.pin = 5 if self.r else 15
        self.shot = R + 0xB4A + 2 * self.r
        self.mount = x5._SLOTS[i][0]
        self.protocol = (
            R + 0x1FD00 if self.wz else (0x1000FC00 if self.r else 0x1000FA56)
        )
        self.frames = []
        self.calls = []
        self.mount_label = ("n", "f", "o", "c", "s", "l", "c")[i]
        for at, v in (
            (0x9F6, self.mount),
            (0x9F9, 1),
            (0xAE3 + 2 * self.r, 1),
            (0xB30 + 2 * self.r, 0),
            (0xCC, 5),
            (0xC8, 0),
            (0x840, 0),
            (0xB55 + 2 * self.r, 0),
        ):
            put(u, R + at, v)
        put(u, 0x40013C14, 1 << self.pin, 4)
        put(u, 0x40020810, 1 << 13, 4)
        u.mem_write(
            0x1000FF48 if not self.wz else R + 0xB4B, bytes([32, 48, 64, 80, 96])
        )
        for k in range(5):
            put(u, (R + 0x145D if self.wz else 0x1000FFC0) + 6 * k + 3, 0xC0)

        def trace(cpu, pc, size, ctx):
            at = pc - F
            if at == digital:
                self.calls.append(len(self.frames))
            elif at == self.radio_boundary:
                self.frames.append(cpu.mem_read(R + 0x863, 4).hex())
            elif at == fast:
                assert get(cpu, ARMED)
                self.frames.append("d5")
            else:
                if at == normal:
                    self.frames.append(cpu.mem_read(R + 0x863, 2).hex())
                cpu.reg_write(UC_ARM_REG_R0, 0)
                cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR) | 1)

        for a in (normal, fast, digital, clear, self.radio_boundary):
            u.hook_add(UC_HOOK_CODE, trace, begin=F + a, end=F + a)
        u.hook_add(
            UC_HOOK_MEM_READ,
            lambda c, _a, addr, *_: put(c, addr, 0x10001, 4),
            begin=0xE000E010,
            end=0xE000E010,
        )

    def configure(self, a, b, linear, high):
        u = self.u
        put(
            u,
            self.protocol,
            (6 if linear else 10) if self.wz else linear * (1 + self.r),
        )
        put(u, self.mode, 0x10 * high)
        u.mem_write(self.mode + 1, bytes([2] * self.first + [a, b, 2, 2]))
        # The S refresh helper reads the enable array separately from MODE.
        # A zero-filled array would force manual even for the active TTL row.
        u.mem_write(R + 0xB3C + 2*self.r, bytes([0] * self.first + [a != 2, b != 2, 0, 0]))
        u.mem_write(self.levels, bytes([20] * self.first + [30, 54, 44, 62]))
        put(u, PIN, 0, 4)

    def shutter(self, high, phase, *, repeated=False, release=False, change=None):
        u = self.u
        self.frames.clear()
        self.calls.clear()
        body = [
            0xB6,
            high,
            0,
            *([48, 64, 80, 96] if self.first else [160, 144, 128, 120]),
            0,
        ]
        self.parse(body)
        assert not self.frames

        def edge():
            if change:
                change()
            interrupt(u, self.handler, STOP)
            if repeated:
                interrupt(u, self.handler, STOP)
            if release:
                put(u, PIN, 1 << self.pin, 4)

        mark, pc = interleave(
            u,
            self.entry,
            (sum(body) + 1) & 255,
            stack=R + 0xF000,
            end=STOP,
            arm=self.shot,
            send=_MAIN_TEST[self.d][2],
            phase=phase,
            edge=edge,
        )
        if repeated:
            interrupt(u, self.handler, STOP)
        return dict(
            shot=mark, at=hex(pc), dispatch=len(self.calls), frames=self.frames[:]
        )

    def abort(self, op, valid=True):
        self.parse([op])
        n = get(self.u, R + 0x9EC + 26)
        assert 1 < n <= 25
        self.parse([0] * (n - 2) + [op + int(valid)])
        self.frames.clear()
        self.calls.clear()
        interrupt(self.u, self.handler, STOP)
        assert not any(f in ("d519", "d5") for f in self.frames), (
            self.d,
            self.slot,
            op,
            self.frames,
        )
        assert not get(self.u, ARMED)


def series(d, i, im):
    for a, b, high, lin, phase in itertools.product(
        (0, 1), (0, 1, 2), (0, 1), (0, 1), ("late", "first", "armed", "last")
    ):
        camera = Camera(d, im, i)
        camera.configure(a, b, lin, high)
        record = camera.shutter(high, phase, repeated=True)
        modes = ("TTL", "M", "OFF")
        yield dict(
            device=d + "-" + camera.mount_label,
            slot=i,
            A=modes[a],
            B=modes[b],
            phase=phase,
            linear=lin,
            high=high,
            **record,
        )


class Digital(unittest.TestCase):
    def test_manual_meter_edge(self):
        from verify_x5_chain import Rail, STATUS

        for d in SITES:
            m = load(d)
            image = m.apply(h._original(d), 0x5261)[0]
            for i, slot in enumerate(m.SPEC.x5_subs):
                with self.subTest(model=d, slot=i):
                    a = Body(d, image, i)
                    u = a.u
                    put(u, 0x40013C14, 1 << (5 if d == "it32r" else 15), 4)
                    put(u, 0x40020810, 1 << 13, 4)
                    a.toggle()
                    # Keep the remote lamp ready while the head charges.
                    put(u, a.ready, 0)
                    shoe = Rail(i, image, slot)
                    self.assertEqual(shoe.receive(a.frame()), 0)
                    a.parse(shoe.bus[1:])
                    a.prepare()
                    self.assertEqual(get(u, STATUS + 1), 2)

                    def pending():
                        put(u, 0x40013C14, 1 << (5 if d == "it32r" else 15), 4)
                        interrupt(u, F + MAP[d][0], STOP)
                        self.assertFalse(a.tx or a.outputs)

                    for op, good, early, expected in (
                        (0xB2, False, True, []),
                        (0xB2, True, True, []),
                        (0xB6, False, True, []),
                        (0xB6, True, False, []),
                        (0xB2, True, True, []),
                        (0xB7, True, True, []),
                        (0xB2, True, True, []),
                        (0xB6, True, True, [9]),
                    ):
                        a.parse([op])
                        n = get(u, R + 0x9EC + 26)
                        self.assertTrue(1 < n <= 25)
                        a.parse([0] * (n - 2))
                        if early:
                            checksum_edge(u, F + 0x289B8 + a.s.shift, op + good, R + 0xF000, STOP,
                                          pending)
                        else:
                            a.parse([op + good])
                        if expected:
                            put(u, 0x40013C14, 1 << (5 if d == "it32r" else 15), 4)
                            interrupt(u, F + MAP[d][0], STOP)
                        self.assertEqual(a.tx, expected, (op, good, early))
                        self.assertFalse(a.outputs)
                    clock = {"it32": 0x20001104, "it32r": 0x20001100, "it32_wz": 0x20001110}[d]
                    a.tx.clear()
                    for op, expected in ((0xB2, []), (0xB6, [9])):
                        a.parse([op])
                        n = get(u, R + 0x9EC + 26)
                        a.parse([0] * (n - 2) + [op + 1])
                        put(u, clock, get(u, clock, 4) + 30, 4)
                        put(u, 0x40013C14, 1 << (5 if d == "it32r" else 15), 4)
                        interrupt(u, F + MAP[d][0], STOP)
                        self.assertEqual(a.tx, expected)
                        self.assertFalse(a.outputs)

                    def advance(ms):
                        put(u, clock, get(u, clock, 4) + ms, 4)
                        a.tx.clear()

                    def packet(kind, good):
                        nonlocal op
                        if kind:
                            op = {"meter": 0xB2, "main": 0xB6, "cancel": 0xB7}[kind]
                            a.parse([op])
                            a.parse([0] * (get(u, R + 0x9EC + 26) - 2))
                        if good is not None:
                            a.parse([op + good])

                    def edge():
                        put(u, 0x40013C14, 1 << (5 if d == "it32r" else 15), 4)
                        interrupt(u, F + MAP[d][0], STOP)

                    manual_timing(advance, packet, edge, lambda: len(a.tx))

    def test_sync(self):
        for d in SITES:
            im = load(d).apply(h._original(d), 0x5261)[0]
            for i in range(7):
                with self.subTest(model=d, slot=i):
                    rows = list(series(d, i, im))
                    check_order(rows, compare=("frames",))
                    self.assertEqual(len(list(check_receivers(rows))), 96)

    def test_same_mount_different_component(self):
        for d in SITES:
            im = load(d).apply(h._original(d), 0x5261)[0]
            for i, high, phase in itertools.product((3, 6), (0, 1), ("first", "late")):
                with self.subTest(model=d, slot=i, high=high, phase=phase):
                    def shoot(field):
                        cam = Camera(d, im, i)
                        cam.configure(1, 0, True, high)
                        old = get(cam.u, R + field)
                        return cam.shutter(high, phase, change=lambda: put(cam.u, R + field, old ^ 1))

                    # The subimage selector is authoritative. Changing just
                    # the display suffix or the generation is harmless.
                    changed = shoot(0xA2F)
                    self.assertEqual(changed["dispatch"], 0)
                    self.assertFalse(any(f.startswith("d5") for f in changed["frames"]))
                    for label in (0xA31, 0x11E):
                        self.assertEqual(shoot(label)["dispatch"], 1)

    def test_switch_with_no_intervening_contact(self):
        for d in SITES:
            im = load(d).apply(h._original(d), 0x5261)[0]
            for i, high in itertools.product(range(7), (0, 1)):
                with self.subTest(model=d, slot=i, high=high):
                    cam = Camera(d, im, i)
                    u = cam.u
                    cam.configure(1, 1, False, high)
                    cam.shutter(high, "cancel")
                    cam.frames.clear()
                    put(u, R + 0x1FDBE, 0xA0)
                    for flag in (0xA5, 0x5A):
                        cam.toggle()
                        self.assertEqual(get(u, R + 0x1FDA0), flag)
                        self.assertEqual(get(u, R + 0x1FDA1), 0)
                        self.assertEqual(get(u, R + 0x1FDBE), 0)
                        self.assertFalse(get(u, ARMED))
                    interrupt(u, cam.handler, STOP)
                    self.assertFalse(cam.calls or cam.frames)
                    cam.configure(1, 0, True, 0)
                    resumed = cam.shutter(0, "late", repeated=True)
                    self.assertEqual(resumed["dispatch"], 1)
                    self.assertEqual(resumed["frames"][-1], "d519")

    def test_cancel_and_recovery(self):
        for d in SITES:
            im = load(d).apply(h._original(d), 0x5261)[0]
            for i in range(7):
                for high in (0, 1):
                    with self.subTest(model=d, slot=i, high=high):
                        cam = Camera(d, im, i)
                        u = cam.u
                        for op, valid in (
                            (0xB7, True),
                            (0xB6, False),
                            (0xB2, True),
                            (0xC7, True),
                        ):
                            cam.configure(1, 0, True, high)
                            cam.shutter(high, "cancel")
                            cam.abort(op, valid)
                        for addr, value in (
                            (cam.ready, 0),
                            (R + 0x829, 8),
                            (R + 0x82B, 3),
                            (cam.protocol, 0),
                            (R + 0x9F6, 0),
                        ):
                            cam.configure(1, 0, True, high)
                            prev = get(u, addr)
                            x = cam.shutter(
                                high, "armed", change=lambda: put(u, addr, value)
                            )
                            self.assertEqual(x["dispatch"], 0, x)
                            self.assertFalse(get(u, ARMED))
                            put(u, addr, prev)
                        if high and cam.mount not in (1, 3):
                            cam.configure(1, 0, True, high)
                            cam.shutter(high, "cancel")
                            self.assertGreater(get(u, ARMED), 0)
                            put(u, ARMED, 1)
                            _run(u, F + cam.expire)
                            self.assertEqual(get(u, ARMED), 0)
                            cam.frames.clear()
                            interrupt(u, cam.handler, STOP)
                            self.assertEqual(cam.frames, [])
                        cam.configure(0, 2, True, high)
                        short = cam.shutter(high, "first", release=True, repeated=True)
                        self.assertEqual(short["dispatch"], 1)
                        self.assertIn(short["frames"][-1], ("d5", "d519"))
                        self.assertFalse(
                            any(f.startswith("a90bb9") for f in short["frames"])
                        )
                        cam.configure(1, 0, True, 0)
                        next_shot = cam.shutter(0, "late")
                        self.assertEqual(next_shot["dispatch"], 1)
                        self.assertEqual(next_shot["frames"][-1], "d519")
                        self.assertFalse(
                            any(f.startswith("a90ab9") for f in next_shot["frames"])
                        )


if __name__ == "__main__":
    unittest.main()
