"""Bridge received M levels to digital HSS commands on the same emulated board.

Where the lookup takes a register argument we supply the byte just written
by the A9 handler. No output curve is a measurement of emitted light. The
legacy studio tests select each supported bank before running the lookup.
"""
from __future__ import annotations

import unittest
from functools import lru_cache

from unicorn.arm_const import (
    UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP,
    UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2,
    UC_ARM_REG_R3 as R3, UC_ARM_REG_R4 as R4, UC_ARM_REG_R5 as R5, UC_ARM_REG_R6 as R6,
)

import feature_catalog as catalog
from devices import load
from families import cm0_speedlite as dot
from families import hss_avr, hss_cm0, hss_cm4, hss_g3, hss_speedlite, hss_studio
from verify_manual_receive import RAM, expected, paths
from verify_panel_ui import _image
from verify_hss import _original

FLASH, STOP = 0x08000000, RAM + 0x6000
LOW = set(hss_cm0._PROFILES) | {"ad200_v1"}
SERIES = (set(hss_cm4._DRIVES) | set(hss_studio._BOARDS)) - catalog.IT30 - {"it32_wz"}
HOTSHOE = catalog.DOT | catalog.COMPACT | set(hss_avr._DEVICES) | {"v860iin_g3"}


def read(cpu, address, width=1):
    return int.from_bytes(cpu.mem_read(address, width), "little")


def run(cpu, entry, end=STOP, regs=None):
    for r, n in {LR: STOP | 1, SP: STOP - 256, **(regs or {})}.items():
        cpu.reg_write(r, n)
    cpu.emu_start(entry | 1, end, count=2000)
    if cpu.reg_read(PC) != end or cpu.reg_read(SP) != STOP - 256:
        raise AssertionError((hex(entry), hex(cpu.reg_read(PC)), hex(cpu.reg_read(SP))))
    return cpu.reg_read(R0)


def low_lookup(p, head):
    """The single-MCU table reads the actual group slot in place."""
    d, u = p.device, p.cpu
    value = p.read(p.power)
    if d == "ad200_v1":
        u.mem_write(RAM + 0x40, bytes([head]))
        for start, stop, register in hss_cm0._AD200_V1:
            word = run(u, start, stop, {R0: value, R3: RAM + 0x90, R5 if register == 5 else R6: RAM + 0x40})
            index = max(0, ((56 - value) * 3 + 1) // 8)
            if read(u, RAM + 0x72) != index:
                raise AssertionError((d, head, index))
            if value <= 56 or head == 4:
                offset = (0 if head < 2 else 22 if head < 4 else 44) + index
                want = read(u, 0x0800C960 + offset * 2, 2)
            else:
                want = 40 * 256 + 16 - ((value - 49) * 21 >> 8)
            yield word, want
        return
    profile = hss_cm0._PROFILES[d]
    if p.power != RAM + profile.power + read(u, RAM + profile.group):
        raise AssertionError((d, "wrong lookup slot"))
    if profile.head:
        u.mem_write(RAM + profile.head, bytes([head]))
    for addr in (profile.compare, profile.period):
        u.mem_write(RAM + addr, b"\x00\x00")
    run(u, profile.entry)
    period = read(u, RAM + profile.period, 2)
    compare = read(u, RAM + profile.compare, 2)
    if value == 255:
        yield (period, compare), (0, 0)
    elif value <= 70 or head == 4:
        slot = 80 - (min(50, value) if head == 4 else value)
        table = profile.table + (0 if head < 2 else 162 if head < 4 else 324)
        packed = read(u, table + 2 * slot, 2)
        yield (period, compare), divmod(packed, 256 if profile.head else 1024)
    elif profile.head:
        yield (period, compare), (40, 16 - (value - 62) // 16)
    else:
        yield (period, compare), (30, 30 - (value - 68) // 4)


def studio_lookup(p):
    d, u = p.device, p.cpu
    value = p.read(p.power)
    if d in hss_cm0._STUDIO:
        for revision, (offset, period, compare, anchor) in enumerate(hss_cm0._STUDIO[d]):
            bank = FLASH + offset
            if d == "ad1200":
                u.mem_write(RAM + 0x1FE, bytes([3 * revision]))
                word = run(u, FLASH + 0x8090) & 0xFFFF
            elif d == "ad300":
                u.mem_write(RAM + 0x168, bank.to_bytes(4, "little"))
                run(u, load(d).HSS_LOOKUP_FN)
                word = read(u, RAM + 0x20A, 2) | read(u, RAM + 0x1FA, 2) << 8
            else:
                entry = FLASH + (0x4050 if d == "ad400" else 0x4034)
                ptr = RAM + 0x6400
                u.mem_write(ptr + 0x24, bank.to_bytes(4, "little"))
                run(u, entry, entry + 28, {R0: ptr, R1: ptr + 4, R3: ptr})
                word = read(u, ptr + 4, 2) | read(u, ptr, 2) << 8
            idx = 100 - value
            if idx < anchor:
                room = min(compare - 12, (compare * min(anchor, 20) + 25) // 50)
                want = period * 256 + compare - (room * (anchor - idx) + anchor // 2) // anchor
            else:
                want = read(u, bank + 2 * idx, 2)
            yield word, want
        return
    scratch = RAM + 0x6500
    if d in hss_cm4._DRIVES:
        drive = hss_cm4._DRIVES[d]
        for site, _ in drive.loads:
            word = run(u, FLASH + site, FLASH + site + 14, {R0: value, R1: scratch, R3: 123})
            if value <= drive.start:
                want = read(u, FLASH + drive.table + (80 - value) * 2, 2)
            else:
                delta = ((value - drive.start) * drive.slope + 32) // 64
                want = (drive.period << 10) + drive.minimum - delta
            yield (word, read(u, scratch)), (want, 80 - value if value <= drive.start else 0)
        return
    board = hss_studio._BOARDS[d]
    dual = len(board.banks) == 2
    for revision, offset in enumerate(board.banks):
        if dual:
            u.mem_write(RAM + 0x104, bytes([revision]))
            run(u, 0x0802A238)
        for site in board.reads:
            addr = FLASH + site
            word = run(u, addr, addr + 14, {R0: value, R1: RAM + 16, R2: RAM + 32,
                                           R3: 0xAB, R4: RAM + 0x158 if dual else scratch, R5: scratch})
            idx = max(0, 80 - value)
            want = read(u, FLASH + offset + 404 + idx * 4, 4)
            if value > 80:
                drive = want & ((1 << board.bits) - 1)
                want = want - drive + max(18, (drive * (130 - value) + 25) // 50)
            yield (word, read(u, scratch)), (want, idx)


@lru_cache(maxsize=None)
def dot_layout(d):
    sites = dot._discover_dotmatrix_sites(_original(d))
    if sites["is_dual"]:
        return 0x0800A7D2, 0x0800A7F4, R1, sites["t101b"]
    seq = bytes.fromhex("0a49094809786422405c0949101ac0b2087008494000085a")
    image = _image(d)
    if image.count(seq) != 1:
        raise AssertionError((d, "HSS lookup not unique"))
    entry = load(d).DEVICE["base"] + image.index(seq)
    return entry, entry + len(seq), R0, sites["t101b"]


def hotshoe_lookup(p):
    d, u = p.device, p.cpu
    value = p.read(p.power)
    if d in catalog.DOT:
        entry, stop, result, start = dot_layout(d)
        dual = result == R1

        def literal(a):
            return read(u, ((a + 4) & ~3) + 4 * read(u, a), 4)

        if p.power != literal(entry + 2) + read(u, literal(entry)):
            raise AssertionError((d, "wrong group in HSS lookup"))
        for bank in range(1 + int(dual)):
            if dual:
                u.mem_write(literal(entry + 18), bytes([bank]))
            run(u, entry, stop)
            table = start + bank * 202
            yield u.reg_read(result), read(u, table + (100 - value) * 2, 2)
    elif d in catalog.COMPACT:
        sites = hss_speedlite._COMPACT[d]
        for off, _, scale in sites:
            short = len(sites) == 1
            pc = FLASH + off
            table = read(u, ((pc + (6 if short else 18)) & ~3) + 4 * scale, 4) - 44
            word = run(u, pc - 4, pc + (12 if short else 22), {R0: value, R3: RAM + 0xA8})
            down = (value * 3 + 7) // 8 if d.endswith("c") else value // 2
            want = read(u, table + 2 * (21 - down), 2) if down <= 12 else 0x2814 - (down - 11) // 2
            yield word, want
    elif d == "v860iin_g3":
        # Select A for the indexed path. The local-only lookup must still
        # read the head's separate slot, even when editing A.
        u.mem_write(RAM + 0x43F, b"\x01")
        u.mem_write(hss_g3.POWER, b"\x00")
        for addr, slot in ((0x9300, value), (0xDD84, 0)):
            run(u, FLASH + addr)
            word = read(u, RAM + 0x482) | read(u, RAM + 0x466) << 8
            want = read(u, FLASH + 0x161A0 + 42 - slot, 2) if slot <= 42 else 0x2821 - (slot - 42)
            yield (word, read(u, hss_g3.THERMAL)), (want, max(0, 21 - slot // 2))
    else:
        ps = load(d).SPEC["power_spec"]
        layout = hss_avr._DEVICES[d]
        sites = list(hss_avr._sites(d, ps, layout))
        for i, start in enumerate(layout.calls):
            pc, old, kind = sites[max(0, i - 1)]
            end = pc + len(old)
            for bank in range(2 if kind == "dual" else 1):
                step = (value * 3 + 7) // 8 if ps["is_8ev"] else value // 2
                index = max(0, 21 - step)
                ptr = layout.table + bank * 44 + index * 2
                want = int.from_bytes(u.sram[ptr:ptr + 2], "little") - 2 * max(0, step - 21)
                if layout.bank:
                    u.sram[layout.bank] = 1 - bank
                u.regs[24] = value
                sp = u.sp
                u.stubs[end] = lambda cpu: "stop"
                try:
                    if not u.run(start, max_insns=120) or u.sp != sp:
                        raise AssertionError((d, hex(start), u.stop_reason))
                finally:
                    del u.stubs[end]
                word = u._get16(18 if kind == "indexed" else 24)
                if kind == "dual":
                    word = int.from_bytes(u.sram[layout.out:layout.out + 2], "little")
                yield (word, u.sram[ps["idx_ram"]]), (want, index)


class LowHSS(unittest.TestCase):
    def test_complete_followup_set(self):
        # Other targets have their own end-to-end tests in verify_manual_gate
        # and verify_manual_release. This subset is the A09 follow-up.
        wanted = catalog.HSS_M - catalog.IT30 - {"ad200proii_mask", "it32_wz"}
        self.assertEqual(len(wanted), 68)
        self.assertEqual(LOW | HOTSHOE | SERIES | catalog.V100 | set(hss_cm0._STUDIO) | {"ad100proii"}, wanted)

    def test_v100_group_lookup(self):
        # Native lookup reads the selected group directly, including the
        # byte written by BC 82. No register injection or copied power.
        # Entry, index, period and compare offsets from the board images.
        boards = {
            "v100c": (0x0800EF30, 0x532, 0x574, 0x588),
            "v100f": (0x0800F8DC, 0x4E4, 0x526, 0x53A),
            "v100n": (0x0800ECF8, 0x4F4, 0x534, 0x548),
            "v100o": (0x0800EE70, 0x52E, 0x570, 0x584),
            "v100s": (0x0800F784, 0x534, 0x576, 0x58A),
        }
        self.assertEqual(set(boards), catalog.V100)
        anchors = {70: 49, 80: 40, 90: 33, 100: 27}
        for d, (entry, index, period, compare) in boards.items():
            handlers = list(paths(d, _image(d)))
            self.assertTrue(handlers)
            for p in handlers:
                u = p.cpu
                p.send(10, 0xB1, 1)
                p.send(80, 0xB3, 1)
                for code in (*range(101), 130, 255, 100, 70):
                    with self.subTest(board=d, code=code):
                        value = p.manual(code)[0]
                        self.assertEqual(value, 255 if code == 255 else min(code, 100))
                        self.assertEqual(p.manual(30, 11)[0], value)
                        if value == 255:
                            continue  # OFF is not a valid lookup input.
                        for offset, size in ((index, 1), (period, 2), (compare, 2)):
                            u.mem_write(RAM + offset, b"\xff" * size)
                        run(u, entry)
                        self.assertEqual(read(u, RAM + index), 100 - value)
                        actual = (read(u, RAM + period, 2), read(u, RAM + compare, 2))
                        packed = read(u, 0x080BD0CC + 2 * (100 - value), 2)
                        self.assertEqual(actual, divmod(packed, 1024))
                        if value in anchors:
                            self.assertEqual(actual, (20, anchors[value]))
                        self.assertEqual(p.read(p.power), value)

    def test_ad100_pro_ii(self):
        # Both radio entries feed the actual slot read by the period/compare
        # lookup. OFF is a sentinel. Never treat its fallback as a shot.
        for minimum, limit in (("256", 80), ("512", 90), ("1024", 100)):
            image = _image("ad100proii", min_power=minimum)
            handlers = list(paths("ad100proii", image))
            self.assertEqual(len(handlers), 2)
            for p in handlers:
                with self.subTest(minimum=minimum, entry=hex(p.entry)):
                    self.assertEqual(p.power, RAM + 0x116)
                    p.send(10, 0xB1, 1)
                    p.send(80, 0xB3, 1)
                    for code in (*range(70, 101), 130, 255, 100, 70):
                        value = p.manual(code)[0]
                        self.assertEqual(value, 255 if code == 255 else min(code, limit))
                        self.assertEqual(p.manual(30, 11)[0], value)
                        run(p.cpu, 0x0800F064)
                        self.assertEqual(read(p.cpu, RAM + 0x5A, 2), 30)
                        anchors = (102, 83, 68, 55)
                        i, step = divmod(0 if value == 255 else value - 70, 10)
                        tick = anchors[i] if not step else (anchors[i] * (10 - step) + anchors[i + 1] * step + 5) // 10
                        self.assertEqual(read(p.cpu, RAM + 0x56, 2), tick)
                        self.assertEqual(p.read(p.power), value)

    def check_levels(self, d, lookup, options=None):
        image = _image(d, **(options or {}))
        limit = 130 if options and options.get("unlock_8192") else 100
        handlers = list(paths(d, image))
        self.assertTrue(handlers)
        for p in handlers:
            p.send(10, 0xB1, 1)
            p.send(80, 0xB3, 1)
            for code in (70, 80, 90, 100, 130, 255, 100, 70):
                value = p.manual(code)[0]
                self.assertEqual(value, expected(d, code, limit))
                if code != 255 or d in hss_cm0._PROFILES:
                    pairs = list(lookup(p))
                    self.assertTrue(pairs)
                    for actual, want in pairs:
                        self.assertEqual(actual, want, (d, hex(p.entry), options, code, value))
                self.assertEqual(p.read(p.power), value)
                self.assertEqual(p.manual(30, 11)[0], value)

    def test_small_boards(self):
        for d in sorted(LOW):
            for unlocked in (False, True):
                for head in range(1 if d == "ad100" else 5):
                    with self.subTest(board=d, head=head, unlocked=unlocked):
                        self.check_levels(d, lambda p: low_lookup(p, head), {"unlock_8192": unlocked})

    def test_hotshoe_boards(self):
        for d in sorted(HOTSHOE):
            with self.subTest(board=d):
                self.check_levels(d, hotshoe_lookup)

    def test_studio_and_touch_boards(self):
        for d in sorted(SERIES | set(hss_cm0._STUDIO)):
            with self.subTest(board=d):
                self.check_levels(d, studio_lookup)


if __name__ == "__main__":
    unittest.main(verbosity=2)
