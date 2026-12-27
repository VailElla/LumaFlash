"""AVR timer, LED compare, metering and main release on both G1 AD600s."""
from __future__ import annotations

from functools import lru_cache
from itertools import product
import unittest

from families import ad600_lamp as lamp
from verify_lamp_radio import BUTTON, Radio
from verify_panel_ui import _image

# Dispatch, mode, ready code, actual shared port write (AD600 address).
# The three dispatchers and eight main gates have the same offsets on M.
SHOTS = (
    (0x6950, 0, 10, 0x6516), (0x6950, 1, 10, 0x6758),
    (0x6950, 17, 26, 0x66AA), (0x6950, 2, 10, 0x67C6),
    (0x6A94, 0, 10, 0x6620), (0x6A94, 0, 26, 0x656C),
    (0x6A94, 2, 10, 0x690E), (0x6856, 2, 10, 0x681C),
)
METER = (
    (1, 1, 0x6224), (1, 7, 0x62AA), (2, 1, 0x62FC), (2, 4, 0x62FC),
    (3, 1, 0x635E), (4, 1, 0x63D4), (5, 1, 0x6444), (6, 1, 0x649E),
)


class Observe(dict):
    def __init__(self, stubs, sites):
        super().__init__(stubs)
        self.sites, self.seen = sites, []

    def __contains__(self, pc):
        if pc in self.sites:
            self.seen.append(pc)
        return super().__contains__(pc)


@lru_cache(maxsize=4)
def image(did, enabled):
    return _image(did) if enabled else _image(did, led_flash_mode=False)


class Head(Radio):
    def __init__(self, did, enabled=True):
        super().__init__(did, image(did, enabled))
        self.p = lamp.BOARDS[did]
        self.offset = 0 if did == "ad600" else 0x7A4
        self.r = r = self.u.sram
        self.state = self.p.state
        r[self.saved - 0x28] = 1  # ready
        r[self.saved + 0x18] = 1  # INTER off
        r[self.saved + 0x19:self.saved + 0x1B] = b"\x73\0"
        r[0x206] = 1
        r[0x210:0x212] = (257).to_bytes(2, "little")  # ADC ready, sample
        sites = {s - self.offset for *_, s in SHOTS}
        if not self.offset:
            sites.update(s for *_, s in METER)
        self.u.stubs = Observe(self.u.stubs, sites)

    def key(self, n=1):
        for _ in range(n):
            self.call(self.button - 14)
            self.tick()

    def tick(self, n=1):
        for _ in range(n):
            self.call(self.task)

    def level(self):
        return self.r[self.live], self.r[self.saved], self.r[0x644] & 4

    def counter(self):
        return int.from_bytes(self.r[self.state + 1:self.state + 3], "little")

    def main(self, shot):
        fun, mode, ready, site = shot
        r = self.r
        r[self.live - 30] = mode
        r[self.live - 29] = 1
        r[self.saved - 0x1C] = ready
        r[self.saved - 0x25] = int(fun == 0x6856)
        r[self.saved + 7] = 4
        sp = self.u.sp
        if not self.u.run(fun - self.offset, max_insns=200000) or sp != self.u.sp:
            raise AssertionError((self.did, hex(self.u.pc), self.u.stop_reason))
        if self.u.stubs.seen != [site - self.offset]:
            raise AssertionError((self.did, shot, self.u.stubs.seen))
        return self.gates


class Lamp(unittest.TestCase):
    def test_main_release(self):
        self.assertEqual(set(lamp.BOARDS), set(BUTTON))
        for did, shot in product(BUTTON, SHOTS):
            with self.subTest(device=did, pc=hex(shot[-1])):
                for step in (1, 2, 3):
                    base = Head(did, False)
                    base.key(4 + step)
                    self.assertEqual(base.level(), (step, step, 0))
                    expected = base.main(shot)
                    self.assertTrue(any(bits & 8 for _, bits in expected))
                    base.tick(400)
                    q = Head(did)
                    q.key(4 + step)
                    self.assertEqual(q.level(), (step, step, 4))
                    self.assertEqual(q.main(shot), expected)
                    self.assertEqual(q.level(), (step, step, 0))
                    self.assertEqual(q.counter(), 400)
                    q.tick(399)
                    self.assertEqual(q.level(), (step, step, 0))
                    q.tick()
                    self.assertEqual(q.level(), (step, step, 4))
                    # Step 3 uses direct drive. HSS also uses the timer
                    # and can leave different compare bytes on that step.
                    self.assertEqual(q.r[0x820:0x828], base.r[0x820:0x828])
                    if step < 3:
                        duty = 128 if step == 1 else 240
                        self.assertEqual((q.r[0x820], q.r[0x826]), (duty, duty))

    def test_meter_does_not_enable_lamp(self):
        for profile, command, pc in METER:
            with self.subTest(profile=profile, command=command):
                q = Head("ad600")
                q.key(5)
                q.send(0xA9, 10, 0xC0, profile)
                q.send(0xA9, 10, 0xB1, 0)
                q.send(0xA9, 10, 0xB4, command)
                self.assertEqual(q.u.stubs.seen, [pc])
                self.assertTrue(any(bits & 8 for _, bits in q.gates))
                self.assertTrue(all(bits & 4 for _, bits in q.gates))
                self.assertEqual((q.counter(), q.level()), (0, (1, 1, 4)))

    def test_local_selection(self):
        for did in BUTTON:
            q = Head(did)
            r, state = q.r, q.state
            r[state:state + 4] = b"\xFF" * 4
            q.u.stubs[q.p.main] = lambda _: "stop"
            q.call(q.p.startup)
            self.assertEqual(q.u.pc, q.p.main)
            self.assertEqual(bytes(r[state:state + 4]), bytes(4))
            r[q.saved + 0x12] = 1  # C.Fn active, first press only exits
            q.key()
            self.assertEqual((r[q.live], q.counter()), (0, 0))
            q.key(4)
            self.assertEqual(q.counter(), 1999)
            q.tick(1999)
            q.key()
            self.assertEqual((r[state], q.level()), (0, (1, 1, 0)))
            r[q.saved + 0x18] = 0
            q.key(4)
            self.assertEqual((r[state], q.level()), (0, (1, 1, 0)))
            r[q.saved + 0x18] = 1
            q.key(3)
            q.tick(1998)
            q.key()
            self.assertEqual((r[state], q.level()), (1, (1, 1, 4)))
            q.key(3)
            self.assertEqual((r[state], q.level()), (0, (0, 3, 4)))
            q.key()
            self.assertEqual(q.level(), (1, 1, 0))

    def test_receiver_and_protection(self):
        for did, step in product(BUTTON, (1, 2, 3)):
            with self.subTest(device=did, step=step):
                q = Head(did)
                q.key(4 + step)
                r = q.r
                for prop in (0xD1, 0xD6):
                    q.send(0xA9, 10, prop, 100)
                q.send(0xA9, 11, 0xD3, 0)
                q.tick()
                self.assertEqual(q.level(), (step, step, 4))
                r[q.saved - 0x28] = 0
                q.send(0xD5, 9)
                self.assertEqual((q.gates, q.counter()), ([], 0))
                r[q.saved - 0x28] = 1
                for stop in (q.live - 14, q.live - 50, None):
                    def inhibit(value):
                        if stop is None:
                            q.send(0xA9, 10, 0xD3, int(not value))
                        else:
                            r[stop] = value

                    q.gates.clear()
                    q.send(0xD5, 9)
                    self.assertEqual((q.gates[0][1], q.counter()), (8, 400))
                    q.tick(10)
                    inhibit(1)
                    q.gates.clear()
                    q.send(0xD5, 9)
                    self.assertEqual((q.gates[0][1], q.counter()), (12, 0))
                    q.tick()
                    inhibit(0)
                    q.tick()
                    self.assertEqual(q.level(), (step, step, 4))
                    q.send(0xD5, 9)
                    self.assertEqual(q.counter(), 400)
                    inhibit(1)
                    q.tick()
                    self.assertEqual(q.counter(), 0)
                    inhibit(0)
                    q.tick()
                    self.assertEqual(q.level(), (step, step, 4))
                q.send(0xD5, 9)
                r[q.saved + 0x18] = 0
                q.send(0xD5, 9)
                q.tick()
                self.assertEqual((r[q.state], q.counter(), q.level()), (0, 0, (step, step, 4)))


if __name__ == "__main__":
    unittest.main()
