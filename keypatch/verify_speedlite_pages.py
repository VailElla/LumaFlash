"""Exercise the SET key, native rotor, display, save loop and A9 driver."""
from __future__ import annotations

from functools import lru_cache
import hashlib
from pathlib import Path
import unittest

from devices import load
import feature_catalog as c
from families import m0_dial_code as code, speedlite_pages as pages
from families.cm0_speedlite import _dec_bl
import verify_dial_paths as rotary
from verify_hss import _byte, _original
from verify_panel_ui import F, _image
from verify_saved_panels import Page
from verify_speedlite_contact import BASE, Shoe, call
from verify_trigger_contact import receive


@lru_cache(maxsize=32)
def image_for(d, enabled):
    return load(d).apply(_original(d), 0x3112, options={"led_mgr": enabled})[0]


class Dial(Shoe):
    def __init__(self, d, enabled=False, stored=None):
        super().__init__(d, image_for(d, enabled))
        self.d = d
        self.page = p = Page(self.u, d, stored)
        self.tick = F + p.tick
        self.top = self.ext["opt_idx"] + 7
        self.height = 16 if enabled else 8
        self.first = int(not self.ext["is_canon"])
        self.cursor = self.spec["cfn_idx_ram"]
        self.edit = self.spec["val_edit_ram"]
        self.open = self.spec["cfn_open_ram"]
        self.up, self.down = self.spec["inc_fn"], self.spec["dec_fn"]
        # SET toggles edit except for the native LCD exception. Locate its
        # instruction sequence independently of the linked extension.
        site = self.image.index(bytes.fromhex("01210278012a07d1")) - 2
        self.set_key = BASE + site - (42 if d in c.V1_PRO else 34)
        if self.image[self.set_key - BASE:self.set_key - BASE + 2] != b"\x10\xb5":
            raise AssertionError("Unknown SET prologue")
        # Dirty SRAM must not be interpreted as a command at power up.
        self.u.mem_write(pages.WORK, b"\xb7" * 80)
        call(self.u, F + p.boot)
        self.boot_events = p.events[:]
        p.events.clear()
        self.configure(3, 30)
        self.stage(30)
        self.set(self.open, 1)
        self.set(self.edit, 0)
        self.set(self.cursor, 0)
        call(self.u, self.down)
        if self.get(self.cursor) != self.top + self.height + 1:  # LINK, then TCM in TX
            raise AssertionError("Unexpected C.Fn maximum")
        call(self.u, self.up)
        if self.get(self.cursor):
            raise AssertionError("Native first item unreachable")
        call(self.u, self.down)

    def stage(self, a, b=None, last=None):
        modes = [1] * self.first + [1, 1 if b is not None else 2, 2, 2]
        on = [1] * self.first + [1, int(b is not None), 0, 0]
        power = [20] * self.first + [a, b if b is not None else 55, 30, 30]
        if last is not None:
            modes[3] = on[3] = 1
            power[3] = last
        self.u.mem_write(self.mode, bytes([1] + modes[:4]))
        self.u.mem_write(self.active, bytes(on[:4]))
        self.u.mem_write(self.power, bytes(power[:4]))

    def get(self, address):
        return _byte(self.u, address)

    def select(self, row):
        if not 0 <= row < self.height:
            raise AssertionError(row)
        target = self.top + row
        diff = target - self.get(self.cursor)
        if not diff and self.get(self.edit):
            return
        if self.get(self.edit):
            call(self.u, self.set_key)
        for _ in range(abs(diff)):
            call(self.u, self.up if diff > 0 else self.down)
        call(self.u, self.set_key)
        if self.get(self.cursor) != target or self.get(self.edit) != 1:
            raise AssertionError((self.d, target, self.get(self.cursor), self.get(self.edit)))

    def screen(self):
        fb = self.dm["fb_addr"]
        self.u.mem_write(fb, bytes(2016))
        call(self.u, self.ext["cfn_entry"])
        return bytes(self.u.mem_read(fb, 2016))

    def turn(self, row, amount=1):
        self.select(row)
        for _ in range(abs(amount)):
            call(self.u, self.up if amount > 0 else self.down)
        if self.rf:
            raise AssertionError(("unexpected send during edit", self.rf))

    def idle(self, n=1):
        for _ in range(n):
            call(self.u, self.tick)
        frames = self.rf.copy()
        self.rf.clear()
        return frames

    def preset(self, key):
        self.turn(self.height - 4 + key)
        if self.idle():
            raise AssertionError("Preset edit emitted a radio packet")

    def clear_panel(self):
        reset = _dec_bl(self.image, F + self.page.boot + 126)
        site = next(BASE + i for i in range(0, F + self.page.boot - BASE, 2)
                    if self.image[i + 1] & 0xf8 == 0xf0 and
                    _dec_bl(self.image, BASE + i) == BASE + len(_original(self.d)) + code.OFFSETS["factory"])
        if not reset:
            raise AssertionError("Missing defaults routine")
        call(self.u, site, end=site + 4)
        self.page.save()


class Pages(unittest.TestCase):
    def test_layout(self):
        folder = Path(__file__).resolve().parents[1] / "devices/shared/m0_dial"
        src = b"".join((folder / f).read_bytes()
                       for f in ("entry.S", "dial.c", "../dial_menu.h", "../lamp_sequence.h",
                                 "../mode_link/codec.h", "../mode_link/dot.h", "../tcm.h", "../scene_fields.h"))
        self.assertEqual(hashlib.sha256(src).hexdigest(), code.SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(code.CODE).hexdigest(), code.SHA256)
        self.assertEqual(set(pages.TICK), c.DOT)
        for d in sorted(c.DOT):
            with self.subTest(device=d):
                raw = _original(d)
                self.assertLessEqual(int.from_bytes(raw[:4], "little"), pages.WORK)
                for enabled in (False, True):
                    data = image_for(d, enabled)
                    self.assertEqual(len(data) - len(raw),
                                     len(code.CODE) + pages.mode_dot.EXTRA + pages.head_thumb.EXTRA)
                    self.assertLessEqual(BASE + (len(data)+2047)//2048*2048, F + 0x1f000)
                    self.assertEqual(pages.detected(data, load(d).SPEC), enabled)

    def test_lamps_and_zoom(self):
        for d in sorted(c.DOT):
            for enabled in (False, True):
                with self.subTest(device=d, steps=enabled):
                    b = Dial(d, enabled)
                    before = b.u.mem_read(b.power, 5)
                    rotary.Addressed.check_head(self, b)
                    rotary.Addressed.check_zoom(self, b)
                    if enabled:
                        rotary.Addressed.check_program(self, b)
                    self.assertEqual(b.u.mem_read(b.power, 5), before)
                    self.assertFalse(b.pulses)
                    self.assertFalse(b.contact_calls)

    def test_display(self):
        for d in sorted(c.DOT):
            b = Dial(d, True)
            for row in range(b.height):
                with self.subTest(device=d, row=row):
                    b.select(row)
                    for edit in (1, 0):
                        area = b.screen()
                        self.assertTrue(any(area[:336]))
                        self.assertFalse(any(area[1680:]))
                        for line in range(4):
                            for col in (0, 1):
                                x = (line + 1)*336 + col*84 + 4
                                self.assertEqual(area[x], 255 if line == row % 4 and col == edit else 0)
                                self.assertTrue(any(area[x:x+70]))
                        call(b.u, b.set_key)

    def test_interlocks(self):
        for d in sorted(c.DOT):
            b = Dial(d, True)
            b.turn(2)
            for addr, value in (
                (b.open, 0), (b.edit, 0), (b.role, 2), (b.mode, 2), (b.mode, 17), (b.cooldown, 2),
                (b.busy, 1), (b.spec["busy_ram"], 1), (b.ext["nttl_ttl_ram"] - 1, 8),
                (b.spec["settings_base"] + 5, 4), (b.spec["settings_base"] + 6, 7),
            ):
                with self.subTest(device=d, address=hex(addr)):
                    b.turn(3)
                    previous = b.get(addr)
                    self.assertNotEqual(previous, value)
                    b.set(addr, value)
                    self.assertEqual(b.idle(), [])
                    b.set(addr, previous)
                    self.assertEqual(b.idle(2), [])
                    b.turn(3)
                    self.assertEqual(b.idle(), ["a90ad301"])
            b.turn(3)
            b.select(4)
            self.assertFalse(b.idle(3))
            b.turn(0)
            b.turn(3)
            self.assertEqual(b.idle(), ["a90bd301"])

    def test_cold_recall_and_contact(self):
        lamp = _image("ad200proii_mask")
        for d in sorted(c.DOT):
            with self.subTest(device=d):
                b = Dial(d, True)
                self.assertEqual(b.boot_events, ["erase", *range(0, 72, 4)])
                levels = (30, 50, 40)
                for slot, power in enumerate(levels):
                    if slot:
                        b.preset(0)
                    b.stage(power, last=70)
                    # C and other mounts encode OFF differently. Leave an
                    # opposite Multi mask on C and a dormant TTL byte elsewhere.
                    if b.first:
                        b.set(b.mode + 3, 0)
                    else:
                        b.u.mem_write(b.active, bytes([0, 1, 1, 0]))
                    b.preset(1)
                    self.assertEqual(b.page.events[-1], (slot + 1)*100 + 88)
                    b.page.events.clear()
                    b.preset(1)
                    self.assertEqual(b.page.events, [])
                self.assertFalse(b.contact_calls)
                for i in range(18):
                    # Normal delayed writes must keep the banks across
                    # slot 19, erase and slot 0 reuse.
                    b.set(b.spec["settings_base"] + 5, i)
                    b.page.save()
                    self.assertEqual(b.page.events[-1], ((4+i) % 20)*100 + 88)
                snapshot = b.page.snapshot()
                widths = []
                for slot, power in enumerate(levels):
                    n = Dial(d, False, snapshot)
                    self.assertEqual(n.boot_events[-1], 88)
                    n.stage(20, 40)
                    if not n.first:
                        n.u.mem_write(n.active, b"\0\1\0\1")
                    local = n.u.mem_read(n.active, 4)
                    for _ in range(slot):
                        n.preset(0)
                    n.preset(2)
                    if n.first:
                        self.assertEqual(n.get(n.power), 20)
                        self.assertEqual(n.get(n.active), 1)
                    else:
                        self.assertEqual(n.u.mem_read(n.active, 4), local)
                    self.assertEqual(n.get(n.power + n.first), power)
                    self.assertEqual(n.get(n.power + 3), 70)
                    self.assertEqual(n.get(n.spec["settings_base"] + 5), 17)
                    self.assertFalse(n.contact_calls)
                    n.index = n.top - 1
                    self.assertEqual(n.click() & 16, 16)
                    for _ in range(260):
                        call(n.u, n.poll)
                    packets = [bytes.fromhex(x) for x in n.rf]
                    self.assertIn(bytes((0xa9, 10, 0xbc, power)), packets)
                    self.assertIn(bytes((0xa9, 11, 0xbc, 255)), packets)
                    self.assertIn(bytes((0xa9, 13 - n.first, 0xbc, 70)), packets)
                    frames, pulses = n.edge()
                    self.assertEqual(frames, ["d509"])
                    self.assertEqual(len(pulses), 1)
                    widths.append(receive(lamp, packets, list(map(bytes.fromhex, frames)), power))
                self.assertGreater(widths[0], widths[2])
                self.assertGreater(widths[2], widths[1])
                b.clear_panel()
                fresh = Dial(d, False, b.page.snapshot())
                for i in range(3):
                    fresh.stage(20)
                    fresh.preset(2)
                    self.assertEqual(fresh.get(fresh.power + fresh.first), 20)
                    fresh.preset(0)

    def test_partial_and_damaged_records(self):
        for d in sorted(c.DOT):
            b = Dial(d)
            b.stage(50)
            b.preset(1)
            snap = b.page.snapshot()
            for start, end in ((172, 192), (176, 192), (180, 192), (184, 192), (188, 192),
                               (172, 173), (184, 185), (188, 189)):
                with self.subTest(device=d, start=start, end=end):
                    data = bytearray(snap)
                    if end == 192:
                        data[start:end] = b"\xff" * (end-start)
                    else:
                        data[start] ^= 1
                    old = Dial(d, False, bytes(data))
                    self.assertEqual(old.boot_events, ["erase", *range(0, 72, 4)])
                    old.preset(2)
                    self.assertEqual(old.get(old.power + old.first), 30)
                    self.assertFalse(old.page.events)

    def test_refuse_mixed_layout_and_low_outside_current_limits(self):
        for d in sorted(c.DOT):
            with self.subTest(device=d):
                b = Dial(d)
                b.stage(20, 40)
                b.set(b.mode + b.first + 2, 0)
                b.preset(1)
                self.assertFalse(b.page.events)
                b.stage(50, 90)
                b.preset(1)
                self.assertFalse(b.page.events)
                b.set(b.flags, 4)
                b.preset(1)
                self.assertEqual(b.page.events[-1], 188)
                b.stage(30)
                b.set(b.flags, 0)
                before = b.u.mem_read(b.mode, 20)
                b.preset(2)
                self.assertEqual(b.u.mem_read(b.mode, 20), before)
                b.set(b.flags, 4)
                b.preset(2)
                self.assertEqual(b.u.mem_read(b.power + b.first, 2), bytes([50, 90]))


if __name__ == "__main__":
    unittest.main()
