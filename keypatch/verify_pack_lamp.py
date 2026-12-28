"""Two P2400 keys, one supply and independent PWM during a dual release."""
from itertools import product
import unittest

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP

from devices import load
from families.studio_lamp import PACK, PACK_LOADS
from verify_legacy_lamp import Head, TIMER, CLOCK, F, R, read, run
from verify_panel_ui import _image
from verify_studio_lamp import disabled

COMPARE = TIMER + 28, TIMER + 16
PORT = 0x48000800
GROUPS = (10, 11)
DUTY = (135, 90)
DARK = 255
STATE = R + 0x2040
ROUTES = (0xDD24, 0x11B28, 0xED8C, 0xEF08, 0x11CB4)


class Pair(Head):
    def __init__(self, enabled=True):
        super().__init__("p2400", blank=False)
        u = self.u
        if not enabled:
            u.mem_write(F + 0x3000, disabled("p2400"))
        # Execute the startup choice of the default M bank before keys.
        run(u, F + 0x14526, F + 0x14532)
        self.events = []

        def watch(cpu, access, addr, size, value, data):
            self.events.append((addr, value))

        for reg in (*COMPARE, PORT + 0x18, PORT + 0x28, CLOCK + 4):
            u.hook_add(UC_HOOK_MEM_WRITE, watch, begin=reg, end=reg)

    def site(self, pc):
        run(self.u, F + pc, F + pc + 4)

    def steps(self, n=1):
        self.edges.clear()
        for _ in range(n):
            self.site(0x145C4)

    def key(self, channel):
        self.site(0x13C18 if channel else 0x13C0C)

    def select(self, mask, wait=0):
        for i, group in enumerate(GROUPS):
            for step in range(4 if mask & (1 << i) else 1):
                if step == 3:
                    self.steps(wait)
                self.key(i)
                self.steps()
            self.send(0xA9, group, 0xD1, 85 if i else 45)
        self.steps(205)
        self.events.clear()

    def duties(self):
        return tuple(read(self.u, reg, 4) for reg in COMPARE)

    def armed(self):
        return tuple(read(self.u, STATE + i * 4) for i in range(2))

    def prepare(self, groups, command):
        self.u.mem_write(self.ready - 2, (500).to_bytes(2, "little") + b"\x01")
        self.send(0xA9, 80, 0xB3, 0)
        for i in range(2):
            if groups & (1 << i):
                self.send(0xA9, GROUPS[i], 0xB1, 1)
                self.send(0xA9, GROUPS[i], 0xBC, 60 if i else 45)
        self.send(0xA9, 80, 0xB4, 2)
        run(self.u, F + 0x4E60)
        self.put(0x214, 1)
        self.steps()
        self.events.clear()
        self.send(0xD5, command)

    def route(self, entry, groups=3):
        self.put(0x21C, 111, 2)
        self.put(0x21E, 123, 2)
        self.put(0x1EB, 10)
        for base, n in ((0x180C, 0), (0x464, 1)):
            for bank in (0, 16):
                self.put(base + bank + GROUPS[n], (60 if n else 45) if groups & (1 << n) else 255)
        self.events.clear()
        run(self.u, F + entry)

    def gates(self):
        return [(addr, value) for addr, value in self.events if addr not in COMPARE]


def expected(mask, groups=0):
    return tuple(DARK if mask & ~groups & (1 << i) else level for i, level in enumerate(DUTY))


class PackLamp(unittest.TestCase):
    def test_boot_and_keys(self):
        q = Pair()
        u = q.u
        u.reg_write(SP, R + PACK.sp)
        u.mem_write(STATE - 1, b"\xA5" * 10)
        u.emu_start(read(u, F + PACK.start, 4), F + 0x30C0, count=32)
        self.assertEqual((u.reg_read(PC), u.reg_read(SP)), (F + 0x30C0, R + PACK.sp))
        self.assertEqual(u.mem_read(STATE - 1, 10), b"\xA5" + (bytes(3) + b"\xFF") * 2 + b"\xA5")
        for enabled, blank, delay in product((True, False), (0, 1), (0, 80)):
            with self.subTest(enabled=enabled, blank=blank, delay=delay):
                q = Pair(enabled)
                q.put(0x1834, blank)
                q.select(3, delay)
                mode = enabled and not blank and not delay
                self.assertEqual(q.armed(), (0xD6 if mode else 0,) * 2)
                self.assertEqual(q.duties(), expected(3 if mode else 0))

    def test_pair_over_radio(self):
        for mask, groups, cmd in product(range(4), range(4), (9, 0x19)):
            with self.subTest(selection=mask, groups=groups, command=cmd):
                q = Pair()
                q.select(mask)
                self.assertEqual(q.duties(), expected(mask))
                q.prepare(groups, cmd)
                self.assertEqual(q.duties(), expected(mask, groups))
                self.assertEqual([v for addr, v in q.events if addr == PORT + 0x18],
                                 [512 >> n for n in range(2) if groups & (1 << n)])
                self.assertEqual([v for addr, v in q.events if addr == CLOCK + 4],
                                 ([], [1056], [600], [616, 496])[groups])
                if groups:
                    first = next(i for i, (addr, _) in enumerate(q.events) if addr == PORT + 0x18)
                    self.assertFalse(any(addr in COMPARE for addr, _ in q.events[first:]))
                q.steps(15)
                self.assertEqual(q.duties(), expected(mask, groups))
                q.steps()
                self.assertEqual(q.duties(), expected(mask))

    def test_all_release_routes(self):
        for entry, groups in product(ROUTES, range(4)):
            with self.subTest(entry=hex(entry), groups=groups):
                ordinary, armed = Pair(False), Pair()
                for q in (ordinary, armed):
                    q.select(3)
                    q.route(entry, groups)
                self.assertEqual(ordinary.gates(), armed.gates())
                self.assertEqual(ordinary.duties(), DUTY)
                self.assertEqual(armed.duties(), expected(3, groups))
                self.assertEqual([v for reg, v in armed.gates() if reg == PORT + 0x18],
                                 [512 >> n for n in range(2) if groups & (1 << n)])

    def test_blank_and_disconnect(self):
        for channel, (active, immediate) in product(range(2), ((False, True), (True, True), (True, False))):
            for address, value in ((0x24E + channel, 0), (0x13C + channel, 1),
                                   (0x134, 1), (0x144, 1), (0x1834, 1)):
                with self.subTest(channel=channel, active=active, offset=hex(address)):
                    q = Pair()
                    q.select(3)
                    if active:
                        q.route(0xDD24)
                        self.assertEqual(q.duties(), DUTY)
                    q.put(address, value)
                    if immediate:
                        q.route(0xDD24)
                    else:
                        q.steps()
                    if not immediate and address == 0x1834:
                        self.assertEqual(q.armed(), (0, 0))
                    else:
                        self.assertEqual(q.duties()[channel], DARK)
                    if address in (0x24E + channel, 0x13C + channel):
                        self.assertEqual(q.duties()[1 - channel], DUTY[1 - channel])

    def test_inter_before_next_task(self):
        for enabled in (False, True):
            q = Pair(enabled)
            q.select(3)
            q.route(0xDD24)
            self.assertEqual(q.duties(), DUTY)
            q.put(0x1834, 1)
            q.release()
            self.assertEqual(read(q.u, R + 0x22E, 2), 100)
            q.steps()
            self.assertEqual((read(q.u, R + 0x22E, 2), q.duties()), (98, (DARK, DARK)))

    def test_remote_and_local_off(self):
        for channel, remote in product(range(2), (False, True)):
            with self.subTest(channel=channel, remote=remote):
                q = Pair()
                q.select(3)
                q.prepare(3, 0x19)
                self.assertEqual(q.duties(), DUTY)
                if remote:
                    q.send(0xA9, GROUPS[channel], 0xD3, 0)
                else:
                    q.key(channel)
                    q.key(channel)
                q.steps()
                self.assertEqual(q.duties()[channel], DARK)
                self.assertEqual(q.duties()[1 - channel], DUTY[1 - channel])
                self.assertEqual(q.armed()[channel], 0xD6 if remote else 0)
                q.steps(16)
                self.assertEqual(q.duties(), (DARK, DARK))

    def test_build_sites(self):
        mod = load("p2400")
        data = _image("p2400")
        panel = mod._PANEL
        base, mask = panel.restore(data)
        self.assertEqual(base, panel.restore(disabled("p2400"))[0])
        self.assertEqual(len(data), 88260)
        self.assertEqual(panel.install(base, mask, key=0x5261), data)
        for site in (PACK.start, PACK.key[0], 0x13C18, PACK.task[0], 0xEADC, 0xEB30, 0xEBD2, 0xEC0E, *PACK_LOADS):
            modified = bytearray(base)
            modified[site - 0x3000] ^= 1
            with self.assertRaises(ValueError):
                panel.install(modified, mask, key=0x5261)


if __name__ == "__main__":
    unittest.main()
