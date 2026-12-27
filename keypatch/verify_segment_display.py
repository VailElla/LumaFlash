"""Differential tests for the two compact 350-C application layouts."""

import random
import unittest
from itertools import product

from families.segment_c import LABELS, ROWS
from verify_panel_ui import F, R, R4, SP, _original
import verify_saved_segments as saved
from verify_segment_dial import KEYS
from verify_segment_panel import KEY, panel

C = ("tt350c", "v350c")


def pair(did, mask):
    """Compare the same base build before and after the in-place controls."""
    a, first = saved.Saved().boot(did, build=mask)
    b, second = saved.Saved().boot(did, build=mask)
    q = a.q
    old = q.m._base_apply(_original(did), KEY, options=panel.detect(mask))[0]
    a.u.mem_write(panel.BASE, q.panel.payload(old))
    # Retain the existing C.Fn high-bit decoder in the reference. It
    # separates stored Ct and LOW preferences from the base settings.
    site = q.ops["ee_load"]
    a.u.mem_write(site, bytes(b.u.mem_read(site, 4)))
    a.u.ctl_flush_tb()
    return ((a, first), (b, second))


class SegmentDisplay(unittest.TestCase):
    def test_rows(self):
        for did, mask in product(C, (0, 4, 8, 63, 319)):
            q = saved.Saved().boot(did, build=mask)[0].q
            opts = panel.detect(mask)
            original = _original(did)
            data = q.m.apply(original, KEY, options=opts)[0]
            base, value = q.panel.restore(data)
            self.assertEqual(value, mask)
            self.assertEqual(base, q.m._base_apply(original, KEY, options=opts)[0])
            used = set()
            for pc, code in ROWS[did]:
                self.assertGreaterEqual(pc, panel.BASE)
                self.assertLessEqual(pc+len(code), q.start)
                area = range(pc, pc+len(code))
                self.assertTrue(used.isdisjoint(area))
                used.update(area)
                image = bytearray(q.image)
                image[pc - panel.BASE + len(code)//2] ^= 1
                bad = q.panel.emit(data, image)
                self.assertFalse(all(ok for ok, _ in q.m.verify(bad, KEY, options=opts)))
            self.assertLessEqual(q.start + panel.SIZE, F+0x10000)

    def check(self, case, old, new):
        if old != new:
            delta = [(i, x, y) for i, (x, y) in enumerate(zip(old, new)) if x != y]
            self.fail((case, len(old), len(new), delta[:12]))

    def test_keys(self):
        # Values in the native third-stop, fractional compensation and
        # Multi tables are different. Also exercise all 256 input bytes
        # on the single-field editors and both compensation paths.
        sample = (0, 2, 5, 8, 11, 13, 16, 18, 21, 24, 26, 40, 56, 61, 80, 255)
        for did, mask in product(C, (0, 63)):
            (a, _), (b, _) = pair(did, mask)
            a.q.set(a.mode, 1)
            b.q.set(b.mode, 1)
            b.prepare("remote", 30)
            b.q.set(panel.RAM, mask & 12)
            initial = bytes(b.u.mem_read(R, 0x1000))
            start = a.mode - 11
            for role, group, cursor in product(range(5), range(3), range(12)):
                if cursor in (1, 3, 4, 7, 9, 10, 11) and (role or group):
                    continue
                if cursor == 8 and group:
                    continue
                all_values = (cursor in (1, 3, 4, 7, 10)
                              or (cursor == 6 and role in (0, 3) and not group))
                cases = product(range(3) if not cursor else [1], KEYS[did][2:4],
                                range(256) if all_values else sample)
                for mode, key, val in cases:
                    raw = bytearray(initial)
                    for pos, n in (
                        (0, val), (1, val), (11, mode), (12, val), (13, 3), (17, cursor),
                        (20, val), (21, val), (26, role), (27, group), (35, val), (16, 1),
                    ):
                        raw[start-R+pos] = n
                    for pos, n in ((0, 1), (5, val), (10, 56), (15, val), (20, val)):
                        raw[a.groups-R+group+pos] = n
                    out = []
                    for dev in (a, b):
                        dev.u.mem_write(R, bytes(raw))
                        dev.q.call(key)
                        self.assertEqual(dev.u.reg_read(SP), dev.q.stack)
                        out.append(dev.u.mem_read(R, 0x600))
                    self.check((did, mask, role, group, cursor, mode, hex(key), val), *out)

    def test_lcd(self):
        # Include the callers of the compact subroutines. Use the native
        # digit and segment helpers on both sides and compare RAM including
        # the framebuffer. Stop only at the independent LCD transfer.
        for did, mask in product(C, (0, 63)):
            (a, _), (b, _) = pair(did, mask)
            offset = 0x8C if did == "v350c" else 0
            base, fb = a.mode-11, R+KEYS[did][-1]
            label = LABELS[did]
            for dev in (a, b):
                dev.q.hook(0xE6D0 if offset else 0xE574, dev.q.skip)
            for old, name in ((0x52DC, "zoom"), (0x53E8, "fec"), (0x5980, "multi"),
                              (0x5AD0, "wireless"), (0x5824, None), (0x53C4, None)):
                pc = old + offset
                rng = random.Random(73)
                for r in range(768):
                    val = r % 256
                    data = bytearray(rng.randbytes(160))
                    for pos, limit in ((11, 3), (26, 5), (27, 3), (14, 3), (17, 8), (-27, 3), (16, 3)):
                        data[32+pos] = rng.randrange(limit)
                    if r >= 256:
                        data[43] |= (r & 7) << 3
                    data[44] = data[52] = val
                    n = 32+a.groups-base
                    data[n:n+5] = rng.randbytes(5) if r % 4 == 1 else bytes(rng.randrange(3) for _ in range(5))
                    data[n+15:n+25] = bytes([val])*10
                    data[70] = 1
                    out = []
                    for dev, at in ((a, pc), (b, label[name] if name else pc)):
                        dev.u.mem_write(base-32, bytes(data))
                        dev.u.mem_write(fb, bytes(16))
                        dev.u.reg_write(R4, r % 2)
                        dev.u.reg_write(R4+1, r % 2)
                        dev.q.call(at)
                        self.assertEqual(dev.u.reg_read(SP), dev.q.stack)
                        out.append(dev.u.mem_read(R, 0x600))
                    self.check((did, mask, hex(pc), r), *out)

    def test_settings(self):
        for did, mask in product(C, (0, 63)):
            devices = pair(did, mask)
            rng = random.Random(763)
            for k in range(256):
                data = bytearray([k]*256)
                if k:
                    data[:2] = b"\x3c\x5a"
                initial = rng.randbytes(160)
                result = []
                for dev, port in devices:
                    dev.u.mem_write(R, initial)
                    dev.u.mem_write(port.base, bytes(data))
                    port.events.clear()
                    dev.q.call(port.boot)
                    self.assertEqual(dev.u.reg_read(SP), dev.q.stack)
                    result.append((dev.u.mem_read(R, 0x600), list(port.events), port.snapshot()))
                for i, (old, new) in enumerate(zip(*result)):
                    self.check((did, mask, k, i), old, new)


if __name__ == "__main__":
    unittest.main()
