"""Replay host touch, draw and foreground handlers through the normal RF serializer."""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path
import struct
import unittest

import feature_catalog as c
from devices import load
from families import it32_lights as light
import verify_dial_paths as rotary
import verify_it32_panel as panel
import verify_it32_wz as wz
from verify_it32_panel import F, R, get, put
from verify_panel_ui import _original

PAGE, CTX, EVENT, POINT = R + 0x8300, R + 0x8100, R + 0x8200, R + 0x9000
STATE = R + 0x1FCC0


@lru_cache(maxsize=8)
def image(d, enabled):
    return load(d).apply(_original(d), 0x5261, options={"led_mgr": enabled})[0]


class Touch:
    def __init__(self, d, enabled, offset, *, saved=None, profile=None, language=1):
        self.d = d
        self.r = r = d == "it32r"
        self.wz = d == "it32_wz"
        if self.wz:
            q = wz.cold(wz.Board(image(d, enabled)), mount=profile or offset + 1,
                        **({"sector": saved} if saved is not None else {}))
            self.wire = wz.tx(q, offset)
            put(q.u, R + 0xBC, profile or offset + 1)
            q.stub(F + 0x32814, lambda *_: None)
            q.stub(F + 0x4E55C, lambda *_: None)
            put(q.u, wz.panel.STATE + 8, PAGE, 4)
            put(q.u, POINT + 32, POINT + 64, 4)
            put(q.u, POINT + 64, 1)
            self.page = wz.panel.STATE + 8
        else:
            q = panel.cold(panel.Board(d, image(d, enabled)), mount=offset + 1)
            panel.stage(q, offset)
            self.wire = panel.air(q)
            self.page = 0x1000FCDA if r else 0x1000FA44
            put(q.u, self.page, 1 if r else PAGE, 1 if r else 4)
        self.q = q
        self.u = u = q.u
        spec = load(d).SPEC
        put(u, spec.settings_addr + get(u, R + 0xD8), language)
        self.poll = F + (0x55FA0 if self.wz else 0x55D3C if r else 0x55DAE)
        put(u, CTX + 16, F + 0x301, 4)
        put(u, EVENT, PAGE, 4)
        put(u, EVENT + 4, PAGE, 4)
        put(u, EVENT + 8, 22)
        put(u, EVENT + 16, CTX, 4)
        self.labels = []
        self.captions = []

        def caption(ctx, style, rect, string):
            if ctx != CTX:
                raise AssertionError(hex(ctx))
            text = bytes(u.mem_read(string, 64)).split(b"\0")[0]
            self.labels.append(text)
            self.captions.append((text, get(u, style, 4), struct.unpack("<4h", u.mem_read(rect, 8))))

        q.stub(F + 0x300, lambda *_: None)
        q.stub(F + (0x43760 if self.wz else 0x43524 if r else 0x4359C), caption)
        off = b"TX Link OFF" if language else "同步 否".encode()
        if self.screen()[-2:] != (b"LED", off):
            raise AssertionError(self.labels)
        self.tap(160, 50)
        if get(u, STATE) != 1 or b"Head" not in self.screen():
            raise AssertionError(self.labels)

    def screen(self):
        self.labels.clear()
        self.captions.clear()
        if self.wz:
            self.q.call(wz.ENTRIES["wz_event"], EVENT)
        else:
            self.q.call(F + (0x980F0 if self.r else 0x9658E), CTX if self.r else EVENT)
        return tuple(self.labels)

    def site(self, address, *args):
        stop = self.q.end
        try:
            self.q.end = address + 4
            self.q.call(address, *args, count=100000)
        finally:
            self.q.end = stop

    def sample(self, x, y, pressed):
        if self.r:
            self.q.call(F + 0xA6DB4, x, y, pressed)
        else:
            self.u.mem_write(POINT, struct.pack("<hh10xBB", x, y, pressed, 0))
            if self.wz:
                self.site(F + 0x4979C, POINT + 32, POINT)
            else:
                self.q.call(F + 0x962EE, POINT)

    def tap(self, x, y):
        self.sample(x, y, 1)
        self.sample(x, y, 0)

    def select(self, row):
        if row // 4 + 1 != get(self.u, STATE):
            self.tap(96 + row // 4 * 64, 16)
            if row // 4 + 1 != get(self.u, STATE):
                raise AssertionError(("tab", row, self.screen()))

    def turn(self, row, amount=1):
        self.select(row)
        for _ in range(abs(amount)):
            self.tap(290 if amount > 0 else 30, 51 + row % 4 * 34)
        if self.wire:
            raise AssertionError(("unexpected output during touch", self.wire))

    def idle(self, n=1):
        for _ in range(n):
            self.site(self.poll)
        data = bytes(self.wire)
        self.wire.clear()
        if len(data) % 7 or any(data[i:i+2] != b"\x7f\xa9" or data[i+5:i+7] != b"\x35\x3b"
                                for i in range(0, len(data), 7)):
            raise AssertionError(("unexpected RF traffic", data.hex()))
        return [data[i+1:i+5].hex() for i in range(0, len(data), 7)]


class DockLights(unittest.TestCase):
    def test_wz_ttl_values_native_font_and_layout(self):
        for language, labels in ((0, ("标准", "增强", "原版协议", "增强协议")),
                                 (1, ("Stock only", "Auto", "Standard", "Direct EV"))):
            b = Touch("it32_wz", False, 0, language=language)
            b.tap(30, 16)
            b.screen()
            choices = [(s.decode(), font, bounds) for s, font, bounds in b.captions
                       if bounds[1] >= 65]
            self.assertEqual(tuple(s for s, _, _ in choices), labels)
            for label, font, bounds in choices:
                self.assertEqual(font, 0x080655D4 if language else 0x080AB800)
                dsc, line_height = R + 0x9500, get(b.u, font + 8, 2)
                width = 0
                for ch in label:
                    b.u.mem_write(dsc, bytes(24))
                    self.assertTrue(b.q.call(get(b.u, font, 4), font, dsc, ord(ch), 0),
                                    (label, ch))
                    width += get(b.u, dsc + 4, 2)
                self.assertLessEqual(width + 8, bounds[2] - bounds[0] + 1)
                self.assertLessEqual(bounds[1] + line_height - 1, bounds[3])

    def test_wz_ttl_headings_language_roles_and_native_font_fit(self):
        for language, captions in ((0, ("TTL 接收", "TTL 发射")), (1, ("RX", "Transmit"))):
            b = Touch("it32_wz", False, 0, language=language)
            b.tap(30, 16)
            for role in (3, 2):
                with self.subTest(language=language, role=role):
                    put(b.u, R + 0x828, role)
                    b.screen()
                    texts = {s.decode(): (font, box) for s, font, box in b.captions}
                    self.assertIn(captions[0], texts)
                    self.assertEqual(captions[1] in texts, role != 3)
                    self.assertIn("P", texts)
                    self.assertIn("LED", texts)
                    for title in (captions if role != 3 else captions[:1]):
                        font, bounds = texts[title]
                        self.assertEqual(font, 0x080655D4)
                        dsc, line_height = R + 0x9500, get(b.u, font + 8, 2)
                        width = 0
                        for ch in title:
                            b.u.mem_write(dsc, bytes(24))
                            self.assertTrue(b.q.call(get(b.u, font, 4), font, dsc, ord(ch), 0),
                                            (title, ch))
                            width += get(b.u, dsc + 4, 2)
                        self.assertGreaterEqual(bounds[2] - bounds[0] + 1 - width, 8)
                        self.assertLessEqual(bounds[1] + line_height - 1, bounds[3])

    def test_link_caption_language_and_native_font_fit(self):
        for d in sorted(c.X5):
            for language, captions in ((0, ("同步 否", "同步 是")), (1, ("TX Link OFF", "TX Link ON"))):
                with self.subTest(device=d, language=language):
                    b = Touch(d, False, 0, language=language)
                    b.tap(30, 16)  # Back to the TTL page.
                    for i, expected in enumerate(captions):
                        b.screen()
                        text, font, bounds = b.captions[-1]
                        self.assertEqual(text.decode(), expected)
                        self.assertEqual((bounds[0], bounds[2:]), (192, (319, 63)))
                        dsc, size, width = R + 0x9500, get(b.u, font + 8, 2), 0
                        for ch in expected:
                            b.u.mem_write(dsc, bytes(24))
                            self.assertTrue(b.q.call(get(b.u, font, 4), font, dsc, ord(ch), 0),
                                            (d, expected, ch))
                            width += get(b.u, dsc + 4, 2)
                        self.assertLess(width, bounds[2] - bounds[0] + 1)
                        self.assertLessEqual(bounds[1] + size - 1, bounds[3])
                        if i == 0:
                            b.tap(251, 48)
                            self.assertEqual(get(b.u, R + 0x1FEE0), 1)
                    self.assertFalse(b.wire)

    def test_fixture_blocked_send_caption_and_native_font_fit(self):
        for d in ("it32", "it32r", "it32_wz"):
            for language, expected in ((0, "无发射"), (1, "TX?")):
                with self.subTest(device=d, language=language):
                    b = Touch(d, True, 0, language=language)
                    for page in (0, 4, 8):
                        b.select(page)
                        before = b.screen()
                        role = get(b.u, R + 0x828)
                        self.assertNotIn(expected.encode(), before)
                        put(b.u, R + 0x828, 2)  # Receive role cannot send fixture actions.
                        b.screen()
                        blocked = [x for x in b.captions if x[0].decode() == expected]
                        self.assertEqual(len(blocked), 1, b.labels)
                        _text, font, bounds = blocked[0]
                        self.assertEqual((bounds[0], bounds[2]), (160, 251))
                        if language == 0:  # English is covered by exact whole-frame parity.
                            desc, size, width = R + 0x9500, get(b.u, font + 8, 2), 0
                            for ch in expected:
                                b.u.mem_write(desc, bytes(24))
                                self.assertTrue(b.q.call(get(b.u, font, 4), font, desc, ord(ch), 0),
                                                (d, expected, ch))
                                width += get(b.u, desc + 4, 2)
                            self.assertGreaterEqual(bounds[2] - bounds[0] + 1 - width, 8)
                            self.assertLessEqual(bounds[1] + size - 1, bounds[3])
                        put(b.u, R + 0x828, role)
                        self.assertEqual(b.screen(), before)
                    self.assertFalse(b.wire)

    def test_touch_and_outputs(self):
        for d in sorted(c.X5):
            for offset in (0, 1):
                with self.subTest(device=d, offset=offset):
                    b = Touch(d, True, offset)
                    rotary.Addressed.check_head(self, b)
                    rotary.Addressed.check_zoom(self, b)
                    rotary.Addressed.check_program(self, b)
                    b.tap(30, 16)
                    self.assertFalse(b.idle(110))
                    self.assertEqual(b.screen()[-2:], (b"LED", b"TX Link OFF"))

    def test_guards(self):
        for d in sorted(c.X5):
            b = Touch(d, False, 0)
            for x in (160, 224):
                b.tap(x, 16)
                self.assertEqual(get(b.u, STATE), 1)
            b.turn(2)
            b.sample(290, 153, 1)
            b.sample(260, 153, 1)
            b.sample(290, 153, 0)
            self.assertFalse(b.idle(3))
            for addr in (0x828, 0x82A, 0x82B, 0xC9, 0xBC, 0x1FDB4, 0xA5, 0x9D, 0xAB7 + 2*b.r):
                prior = get(b.u, R + addr)
                b.turn(3)
                put(b.u, R + addr, prior ^ {0xA5: 128, 0x9D: 16}.get(addr, 1))
                self.assertFalse(b.idle())
                put(b.u, R + addr, prior)
                self.assertFalse(b.idle())
            b.turn(3)
            self.assertEqual(b.idle(), ["a90ad301"])
            b.turn(3)
            put(b.u, b.page, 0, 1 if b.r else 4)
            self.assertFalse(b.idle(2))
            self.assertEqual(get(b.u, STATE), 0)

    def test_package_boundary_and_option(self):
        for d in sorted(c.X5):
            m = load(d)
            plain, steps = image(d, False), image(d, True)
            self.assertNotEqual(plain, steps)
            self.assertEqual(len(plain), len(steps))
            self.assertEqual(plain[0xA0000:m.SPEC.payload_size], steps[0xA0000:m.SPEC.payload_size])
            for enabled, data in ((True, plain), (False, steps)):
                self.assertFalse(all(ok for ok, _ in m.verify(data, 0x5261, {"led_mgr": enabled})))

    def test_scheduled_wz_zoom(self):
        from verify_it32_sync import Camera

        d = "it32_wz"
        for slot, profile in enumerate((2, 5, 4, 1, 3, 7, 1)):
            with self.subTest(slot=slot):
                b = Touch(d, False, int(profile != 1))
                put(b.u, R + 0xBC, profile)
                b.turn(1, -1)
                b.turn(2, 7)
                b.turn(3)
                self.assertEqual(b.idle(), ["a90ab269"])
                b.turn(0)
                b.turn(2)
                b.turn(3)
                self.assertEqual(b.idle(), ["a90bb287"])
                b.tap(30, 16)
                camera = Camera(d, image(d, False), slot, booted=b.q)
                camera.configure(1, 1, 1, 0)
                put(b.u, camera.all, 1)
                put(b.u, R + 0x9F7, 35)
                expected = ["a90bb287", "a90cb223"]
                if profile == 1:
                    expected.append("a90db223")
                expected.append("a90ab269")
                for packet in expected:
                    frames = camera.shutter(0, "late")["frames"]
                    self.assertEqual([f for f in frames if f[4:6] == "b2"], [packet])
                    self.assertEqual(frames[-3:], [packet, "a950b402", "d519"])
                put(b.u, R + 0x829, 1 + get(b.u, R + 0x829))
                self.assertEqual(camera.shutter(0, "late")["frames"][-3:], ["a950b223", "a950b402", "d519"])

    def test_native_screen(self):
        from verify_it32_ui import _Settings

        class Menu(_Settings):
            def call(self, a, *args, **kw):
                if a in (F + 0x5D560, F + 0x96000):
                    put(self.uc, self.ext.cur_setting_ram, 14 if self.delta else 12)
                    put(self.uc, R + 0x828, 3)
                return super().call(a, *args, **kw)

        for d in ("it32", "it32_wz"):
            for language in (0, 1):
                with self.subTest(device=d, language=language):
                    ui = Menu(image(d, True), load(d).SPEC, language)
                    if d == "it32":
                        ui.tap(278)
                    ui.tap(160)
                    before = bytes(ui.frame())
                    ui.tap(160, 50)
                    self.assertEqual(get(ui.uc, STATE), 1)
                    head = bytes(ui.frame())
                    self.assertNotEqual(head, before)
                    ui.tap(280, 12)
                    self.assertEqual(get(ui.uc, STATE + 52), 1)
                    lit = bytes(ui.frame())
                    self.assertNotEqual(lit, head)
                    ui.tap(280, 12)
                    self.assertEqual(bytes(ui.frame()), head)
                    ui.tap(224, 12)
                    self.assertEqual(get(ui.uc, STATE), 3)
                    self.assertNotEqual(bytes(ui.frame()), head)
                    ui.tap(30, 12)
                    self.assertEqual(bytes(ui.frame()), before)

    def test_all_glyphs(self):
        folder = Path(__file__).resolve().parents[1] / "devices/it32/lighting"
        source = b"".join((folder / p).read_bytes()
                           for p in ("panel.c", "lights.h", "../../shared/dial_menu.h", "../../shared/lamp_sequence.h"))
        self.assertEqual(set(light.BOARDS), c.IT32)
        for d, (base, font, original, _, program) in light.BOARDS.items():
            self.assertEqual(hashlib.sha256(source).hexdigest(), program.SOURCE_SHA256)
            before, after = panel.pair(d)
            a, b = panel.Board(d, before), panel.Board(d, after)
            rows = light._rows(before, base, font)
            spans = dict(zip(rows, rows[1:]))
            cmap = get(a.u, font - 16, 4)
            reader = get(b.u, font + 4, 4)
            touched = set()
            for row in range(5):
                first, count, _, ids, _, sparse, kind = struct.unpack("<IHHIIHH", a.u.mem_read(cmap + row * 20, 20))
                self.assertEqual(kind, 3 if sparse else 2)
                for i in range(sparse or count):
                    cp = first + (get(a.u, ids + 2*i, 2) if sparse else i)
                    pos = a.call(original, font, cp) - base
                    self.assertIn(pos, spans)
                    length = spans[pos] - pos
                    scratch = R + 0x1FBC0
                    b.u.mem_write(scratch - 1, b"\xaa" * 257)
                    self.assertEqual(b.call(reader, font, cp), scratch)
                    self.assertEqual(b.u.mem_read(scratch, length), a.u.mem_read(base + pos, length))
                    self.assertEqual(get(b.u, scratch - 1), 0xAA)
                    self.assertEqual(b.u.mem_read(scratch + length, 256 - length), b"\xaa" * (256 - length))
                    touched.add(pos)
            self.assertEqual(touched, set(spans))
            self.assertEqual(b.call(reader, font, 0), 0)
            self.assertEqual(b.call(reader, font, 0x10FFFF), 0)
            self.assertEqual(b.call(reader, font, 9), b.call(reader, font, 32))
            # Corrupt a single glyph, never reading an invalid back reference.
            first = light.HEADER
            b.u.mem_write(base + first, b"\xc0\0")
            self.assertEqual(b.call(reader, font, 32), 0)
            for pos in (0, 499, 500, first, light.LIMIT, light.LIMIT + 12, light.LIMIT + 24,
                        program.START - base):
                damaged = bytearray(after[:load(d).SPEC.payload_size])
                damaged[base - light.BASE + pos] ^= 1
                with self.assertRaises(ValueError):
                    light.parts(d, damaged, True, False, panel.MODULES[d][0], True)
            self.assertEqual(len(before), len(after))
            self.assertEqual(before[0xA0000:load(d).SPEC.payload_size], after[0xA0000:load(d).SPEC.payload_size])


if __name__ == "__main__":
    unittest.main()
