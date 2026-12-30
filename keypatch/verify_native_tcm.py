"""Exercise the installed transmitter menu after an actual camera ISR.

The oracle uses the final serialized byte and independent rational exposure
model. No simulator-side conversion or substitution of outgoing commands.
"""
import struct
import unittest
from itertools import product

import feature_catalog as catalog
import verify_key_sync as keys
import verify_segment_avr as numeric
import verify_segment_contact as thumb
import verify_speedlite_sync as dot
from exposure import Target
from families import avr_dial, m0_dial_code, x2t_panel, shoot_compact
from families.trigger_sync import ICER
from trigger_native_ttl import TRIGGER_NATIVE_TTL_SPECS
from ttl_meter import COMPACT, trigger_profile
from verify_avr_sync import Digital as Legacy
from verify_g3_shoe import Shoe
from verify_speedlite_contact import call
from verify_saved_panels import Page
from verify_x1t_panel import PROFILES, R


def expected(d, frames, high, linear, floor, group=10, thirds=True):
    values = [bytes.fromhex(p) if isinstance(p, str) else bytes(p) for p in frames]
    raw = next(p[3] for p in values if p[:3] == bytes((169, group, 229 if linear else 185)))
    if linear:
        value = Target.linear(raw)
    else:
        profile = (trigger_profile(TRIGGER_NATIVE_TTL_SPECS[d]) if d in catalog.X2T else
                   COMPACT["N" if d == "v860iin_g3" else d[-1].upper()])
        value = Target.metered(profile.ev(raw, high), 0)
    level = min(floor, value.manual())
    if thirds:
        whole, fraction = divmod(level, 10)
        level = min(floor, whole * 10 + (0, 0, 3, 3, 3, 7, 7, 7, 7, 10)[fraction])
    return level


def ticks(d, value):
    return (value * 3 + 5) // 10 * (8 if d.endswith("c") else 6) // 3


class Conversion(unittest.TestCase):
    def check_output(self, packets, level, group=10):
        frames = [bytes.fromhex(p) if isinstance(p, str) else bytes(p) for p in packets]
        self.assertIn(bytes((169, group, 177, 1)), frames)
        self.assertIn(bytes((169, group, 188, level)), frames)
        self.assertFalse(any(p[:2] == bytes((169, group)) and p[2] in (185, 229) for p in frames))

    def test_x2t(self):
        for d, high, linear, i in product(sorted(catalog.X2T), range(2), range(2), (10, 11)):
            with self.subTest(d=d, high=high, linear=linear, group=i):
                s = keys.Shot(d, keys.image(d), linear, (0, 2) if i == 10 else (1, 0))
                spec = keys.load(d).SPEC
                s.u.mem_write(s.cfg + 11, bytes([3]))
                s.u.mem_write(s.cfg - 32 + i, bytes([1]))
                frames = s.prepare(high, phase="late")
                s.u.mem_write(spec.x2t_state_base + 4, bytes([10, i, i]))
                key = keys.F + x2t_panel.MODE_KEYS[d][0]
                keys._run(s.u, key, key + 4)
                level = expected(d, frames, high, linear, 80, i, False)
                self.assertEqual(s.u.mem_read(s.cfg - 48 + i, 1)[0], level)
                self.assertEqual(s.u.mem_read(s.cfg - 32 + i, 1)[0], 1)
                self.check_output(s.prepare(high, phase="late"), level, i)

    def test_x2t_missing_or_spent(self):
        for d, event in product(sorted(catalog.X2T), ("prepare", "fec", "channel", "spent")):
            with self.subTest(d=d, event=event):
                s = keys.Shot(d, keys.image(d), 1, (0, 2))
                u, cfg = s.u, s.cfg
                key = keys.F + x2t_panel.MODE_KEYS[d][0]
                def select():
                    u.mem_write(keys.load(d).SPEC.x2t_state_base + 4, bytes([10, 10, 10]))
                    keys._run(u, key, key + 4)
                s.prepare(0, phase=None if event == "prepare" else "late")
                if event == "spent":
                    select()
                    u.mem_write(cfg - 54, bytes([0]))
                if event in ("fec", "channel"):
                    at = cfg + (5 if event == "channel" else -22)
                    u.mem_write(at, bytes([u.mem_read(at, 1)[0] ^ 1]))
                u.mem_write(cfg - 38, bytes([30]))
                select()
                self.assertEqual(u.mem_read(cfg - 38, 1)[0], 30)

    def test_x1t_arm(self):
        for d, high, linear in product(PROFILES, range(2), range(2)):
            with self.subTest(d=d, high=high, linear=linear):
                unit = thumb.Segment(d, 7, 0, 30, linear, 0)
                q, u = unit.q, unit.u
                q.set(q.field("modes") + 1, 0)
                u.mem_write(R + PROFILES[d][-2], b"*" * 6)
                q.set(q.field("shoot"), 1)
                q.set(q.field("shot"), 10 + 16 * high)
                u.mem_write(ICER, bytes([128, 0, 0, 0]))
                pc = unit.shot[high]
                q.frames.clear()
                q.call(pc, 0, end=pc + 4)
                self.assertTrue(unit.edge())
                level = expected(d, q.frames, high, linear, 70)
                row = q.byte(q.e.kd_wrap_va)
                q.set(q.e.cfn_cur_item_va - 2, 1)
                q.set(q.e.cfn_cur_item_va - 1, 1)
                q.set(R + thumb.THUMB[d][0], 0)
                q.edit(row, "inc")
                self.assertEqual(q.byte(q.field("modes") + 1), 1)
                self.assertEqual(q.byte(q.power + 1), ticks(d, level))
                self.check_output(unit.settings(), level)

    def test_avr_lamps(self):
        for d, high, linear in product(sorted(catalog.AVR), range(2), range(2)):
            with self.subTest(d=d, high=high, linear=linear):
                q = Legacy(d)
                shot = q.capture("TTL", "TTL", high, linear, "late")
                row = q.first + len(q.options) + avr_dial.count(63) + 1
                q.edit(row)
                q.pulses.clear()
                manual = q.snapshot(contact=False)
                for i in range(2):
                    level = expected(d, shot["frames"], high, linear, 70, 10 + i)
                    self.check_output(manual, level, 10 + i)
                    self.assertEqual(q.r[q.zone + i], 1)
                    for name in ("pwr_arr", "disp_arr"):
                        self.assertEqual(q.r[q.p[name] + q.off + i], ticks(d, level))
                q.r[q.zone] = 0
                q.edit(row)
                self.assertEqual(q.r[q.zone], 0)

    def test_x1t_avr(self):
        def convert(a, frames, high, linear):
            q = a.q
            level = expected(a.d, frames, high, linear, 70)
            # Let the foreground cache observe the TTL selection between shots.
            q.run(*a.poll)
            q.edit(q.first + 14)
            self.assertEqual(a.mem[a.mode], 1)
            self.assertEqual(a.mem[a.power], ticks(a.d, level))
            q.frames.clear()
            q.run(*a.poll)
            self.check_output(q.frames, level)
            a.mem[a.mode] = 0
            q.edit(q.first + 14)
            self.assertEqual(a.mem[a.mode], 0)

        for d in numeric.BOARDS:
            with self.subTest(d=d):
                self.assertEqual(len(list(numeric.digital(d, all_shoot=True, after_main=convert))), 48)

    def test_x1t_rotated_banks(self):
        def convert(a, frames, high, linear):
            q = a.q
            address = (10 + bank) % 16
            level = expected(a.d, frames, high, linear, 70, address)
            if moved:
                a.mem[q.e["gr_ram"]] = (bank + 1) % 16
            q.edit(q.first + 14)
            self.assertEqual(a.mem[a.mode], int(not moved))
            if not moved:
                self.assertEqual(a.mem[a.power], ticks(a.d, level))
                q.frames.clear()
                q.run(*a.poll)
                self.check_output(q.frames, level, address)

        for d, bank, moved in product(numeric.BOARDS, (1, 6, 15), (False, True)):
            with self.subTest(d=d, bank=bank, moved=moved):
                next(numeric.digital(d, all_shoot=True, bank=bank, after_main=convert))

    def test_segment(self):
        from verify_segment_sync import Digital

        for d, high, linear in product(sorted(catalog.COMPACT), range(2), range(2)):
            with self.subTest(d=d, high=high, linear=linear):
                unit = Digital(d)
                q = unit.q
                shot = unit.round("TTL", "TTL", high, linear, "late")
                row = q.byte(q.ops["inc_wrap"])
                q.set(unit.block, 0)
                q.set(unit.block + 2, 0)
                q.set(q.index - 1, 1)
                q.edit(row, "inc")
                _, _, brand, sites = shoot_compact._PREP[d]
                unit.frames.clear()
                unit.call_site(sites[-1], 80, 192, brand)
                for i in range(2):
                    level = expected(d, shot["frames"], high, linear, 70, 10 + i)
                    self.check_output(unit.frames, level, 10 + i)
                    self.assertEqual(q.byte(unit.groups + int(not q.c) + i), 1)
                    self.assertEqual(q.byte(unit.power + int(not q.c) + i), ticks(d, level))
                first = unit.groups + int(not q.c)
                q.set(first, 0)
                q.edit(row, "inc")
                self.assertEqual(q.byte(first), 0)

    def test_dot(self):
        for d, high, linear in product(sorted(catalog.DOT), range(2), range(2)):
            with self.subTest(d=d, high=high, linear=linear):
                q = dot.Digital(d)
                page = Page(q.u, d)
                call(q.u, dot.F + page.boot)
                start = q.spec["image_size"] + m0_dial_code.OFFSETS["profile"]
                fields = struct.unpack_from("<31I", q.image, start)
                opts = q.image[start + 126]
                row = fields[30] + (12 if opts & 128 else 4) + 4 + bool(opts & 16)
                shot = q.round("TTL", "OFF", high, linear, "late", 0)
                level = expected(d, shot["frames"], high, linear, 80)
                offset = int(not d.endswith("c"))
                for name, value in (("cfn_open_ram", 1), ("val_edit_ram", 1), ("cfn_idx_ram", row)):
                    q.set(q.spec[name], value)
                q.set(fields[14], 0)
                call(q.u, q.spec["inc_fn"])
                self.assertEqual(q.u.mem_read(q.mode + 1 + offset, 1)[0], 1)
                self.assertEqual(q.u.mem_read(q.power + offset, 1)[0], level)
                q.rf.clear()
                if offset:
                    call(q.u, dot.F + dot._NORMAL[d][0])
                else:
                    site = dot.F + dot._C[d]
                    call(q.u, site, 80, 192, 1, end=site + 4)
                self.check_output(q.rf, level)

    def test_g3(self):
        for high, linear in product(range(2), repeat=2):
            q = Shoe()
            q.choose(True)
            q.choose(False)
            if linear:
                q.menu(11)
            q.groups("both")
            q.set(R + 0x403, 0)
            q.invoke(0x8798)
            frames = q.arm(high, "late")
            self.assertTrue(q.edge()[1])
            level = expected("v860iin_g3", frames, high, linear, 70)
            q.set(R + 0x46C, 0)
            q.menu(24)
            self.assertEqual(q.byte(R + 0x403), 1)
            self.assertEqual(q.byte(R + 0x40E), ticks("n", level))
            q.frames.clear()
            q.invoke(0xF7C8)
            self.check_output(q.frames, level)


if __name__ == "__main__":
    unittest.main()
