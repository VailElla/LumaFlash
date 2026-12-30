"""Replay native timers, scroll limits, transition constructors and interpolators."""
from pathlib import Path
import re
from struct import pack, unpack
import sys
import unittest

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from unicorn import (
    Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB,
)
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_LR, UC_ARM_REG_PC,
    UC_ARM_REG_R0, UC_ARM_REG_SP,
)

import common
import devices
from families import ui_motion as motion

ROOT = Path(devices.ROOT)
RAM, SP, RETURN = 0x200D0000, 0x200FF000, 0x082FF000
LV_INIT = bytes.fromhex("4ff4fa70e062002020626420a062")
GFX_WHEEL = bytes.fromhex("002da0eb0603b8bfb4f98850")


class Thumb:
    def __init__(self, base, data):
        self.cpu = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(0x08000000, 0x300000)
        u.mem_map(0x20000000, 0x100000)
        u.mem_map(0x10000000, 0x10000)
        u.mem_write(base, data)
        u.reg_write(UC_ARM_REG_C1_C0_2, 0xF << 20)
        u.reg_write(UC_ARM_REG_FPEXC, 1 << 30)

    def read(self, address, size=4):
        return int.from_bytes(self.cpu.mem_read(address, size), "little")

    def reg(self, n):
        return self.cpu.reg_read(UC_ARM_REG_R0 + n)

    def run(self, start, end=RETURN, *, resume=False, limit=1000, **args):
        u = self.cpu
        if not resume:
            u.reg_write(UC_ARM_REG_SP, SP)
            u.reg_write(UC_ARM_REG_LR, RETURN | 1)
        for name, value in args.items():
            u.reg_write(UC_ARM_REG_R0 + int(name[1:]), value & 0xFFFFFFFF)
        u.emu_start(start | 1, end, count=limit)
        if u.reg_read(UC_ARM_REG_PC) != end:
            raise AssertionError(f"unexpected stop at {u.reg_read(UC_ARM_REG_PC):#x} from {start:#x}")
        return self.reg(0)

    def first_call(self, start):
        md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
        for va, _, op, operand in md.disasm_lite(bytes(self.cpu.mem_read(start, 64)), start):
            if op == "bl":
                return va, int(operand.removeprefix("#"), 0)
        raise AssertionError(f"missing BL at {start:#x}")


class Motion(unittest.TestCase):
    def test_inventory(self):
        lv, gfx = set(), set()
        for name in devices.DEVICE_IDS:
            raw = (ROOT / devices.get(name).DEVICE["image"]).read_bytes()
            if LV_INIT in raw:
                lv.add(name)
            if GFX_WHEEL in raw:
                gfx.add(name)
        self.assertEqual(lv, set(motion.LV))
        self.assertEqual(gfx, set(motion.GFX))

    def build(self, name):
        device = devices.load(name)
        info = device.DEVICE
        base = info["base"]
        raw = (ROOT / info["image"]).read_bytes()
        opts = common.normalize_options(info, {})
        image = device.apply(raw, 0xD789, options=opts)[0]
        common.validate_patch_output(info, raw, image, options=opts)
        damaged = bytearray(image)
        for pos, before, after, _ in motion.regions(name, base=base):
            damaged[pos:pos + len(before)] = before
            with self.assertRaisesRegex(common.PatchError, "UI motion"):
                common.validate_patch_output(info, raw, damaged, options=opts)
            damaged[pos:pos + len(after)] = after
        return Thumb(base, image), base, image

    def timers(self, board, layout):
        calls = set()
        for addr, user in ((layout.anim, 0), (layout.refresh, RAM)):
            site, create = board.first_call(addr)
            calls.add(create)
            callback = board.run(addr - 2, site, r4=RAM, r7=RAM + 256)
            self.assertEqual((callback & 1, board.reg(1), board.reg(2)), (1, 20, user))
            clock = board.read(create - 4) + 4
            board.cpu.mem_write(clock, pack("<I", 0xFFFFFFF8))
            # Only supply storage at the allocator call. Run the real timer initialization.
            alloc, _ = board.first_call(create)
            board.run(create, alloc)
            board.run(alloc + 4, resume=True, r0=RAM + 512)
            self.assertEqual(unpack("<5I", board.cpu.mem_read(RAM + 512, 20)),
                             (20, 0xFFFFFFF8, callback, user, 0xFFFFFFFF))
        self.assertEqual(len(calls), 1)
        board.run(create - 20, r0=20)
        self.assertEqual(board.read(clock), 12)
        elapsed = next(create - n for n in (0x44, 0x40, 0x36, 0x34)
                       if board.read(create - n) in (0x23014A05, 0x4604B510))
        self.assertEqual(board.run(elapsed, r0=0xFFFFFFF8), 20)

    def test_lvgl(self):
        for name, layout in motion.LV.items():
            with self.subTest(device=name):
                board, base, data = self.build(name)
                self.timers(board, layout)
                # lv_indev_drv_register saves its timer at driver+0x14.
                if layout.kind != "proii" and name != "ad100proii":
                    pattern = rb"(?:\x60\x71|\x22\x46)(.)\x21.\x48....\x21\x68\x48\x61"
                    matches = list(re.finditer(pattern, data, re.S))
                    self.assertEqual([m[1][0] for m in matches], [15 if layout.kind == "x3" else 20])
                    self.assertEqual(board.first_call(base + matches[0].start() + 6)[1],
                                     board.first_call(layout.anim)[1])
                if layout.kind == "v100":
                    self.v100_ltdc(board, base, data)
                elif layout.kind in ("it30", "it32", "v480"):
                    self.flush_gate(board, base, data)
                    if layout.kind == "it32":
                        self.dispatch_timers(board, layout.page)
                else:
                    self.direct_display(name, layout.kind, base, data)
                # lv_anim_init assigns the linear path function to anim->path_cb.
                load = base + data.index(LV_INIT) + 20
                self.assertEqual(board.read(load, 2), 0x4804)
                path = board.read(((load + 4) & ~3) + 16) & ~1
                for a, b in ((0, 320), (320, 0)):
                    positions = []
                    for ms in range(0, 101, 20):
                        board.cpu.mem_write(RAM + 0x20, pack("<5I", a, a, b, 100, ms))
                        positions.append(board.run(path, r0=RAM))
                    self.assertEqual(positions, sorted(positions, reverse=a > b))
                    self.assertEqual((positions[0], positions[-1]), (a, b))
                    self.assertEqual(len(set(positions)), 6)
                for va, _, code, label in motion.regions(name):
                    if label.endswith("scroll limit"):
                        board.run(va, va + len(code))
                    elif label.endswith(("scroll X", "scroll Y")):
                        for duration in (0, 59, 60, 75, 100, 101, 65535):
                            board.run(va, va + len(code), r0=duration)
                            self.assertEqual(board.read(SP + 44), max(60, min(duration, 100)))

    def direct_display(self, name, kind, base, image):
        # Flush an 8x8 RGB565 tile through each memory-mapped or GPIO driver.
        # The native driver loads its enable flag just before testing it.
        signature, prefix, reg = {
            "x3": ("2de9f05f83460d461446dff86491", 14, 9),
            "studio": ("2de9f05f83463048", 8, 0) if name == "ad100proii"
                      else ("38b5054607480078", 6, 0),
            "proii": ("2de9f0410646", 8, 0),
            "lux": ("38b5044608480078", 6, 0),
        }[kind]
        pattern = re.escape(bytes.fromhex(signature))
        if kind == "proii":
            pattern += rb".\x48\x14\x46\x00\x78"
        flush, = (base + m.start() for m in re.finditer(pattern, image, re.S))
        previous = bytearray(image)
        for pos, old, _, _ in motion.regions(name, base=base):
            previous[pos:pos + len(old)] = old

        def writes(data):
            q = Thumb(base, data)
            u = q.cpu
            trace = []

            def record(cpu, access, addr, size, value, context):
                trace.append((addr, size, value))

            for addr, size in ((0x40000000, 0x30000), (0x6C000000, 4096)):
                u.mem_map(addr, size)
                u.hook_add(UC_HOOK_MEM_WRITE, record, begin=addr, end=addr + size - 1)
            u.mem_map(0xE000E000, 4096)
            # Provide the SysTick COUNTFLAG for the native AD400 delay.
            u.hook_add(UC_HOOK_MEM_READ, lambda cpu, _, a, *args:
                       cpu.mem_write(a, pack("<I", q.read(a) | 0x10000)),
                       begin=0xE000E010, end=0xE000E010)
            q.run(flush, flush + prefix)
            enable = q.reg(reg)
            wide = kind in ("x3", "proii")
            u.mem_write(RAM + (24 if wide else 12), pack("<I", RAM + 64))
            u.mem_write(RAM + 128, pack("<4i" if wide else "<4h", 2, 4, 9, 11))
            u.mem_write(RAM + 512, pack("<64H", *(0x4560 + x * 211 for x in range(64))))
            for on in (0, 1):
                u.mem_write(enable, bytes([on]))
                u.mem_write(RAM + 80, pack("<II", 1, 1))
                q.run(flush, r0=RAM, r1=RAM + 128, r2=RAM + 512, limit=500000)
                if not on:
                    self.assertFalse(trace)
            self.assertGreater(len(trace), 64)
            self.assertEqual(q.read(RAM + 80, 8), 0)
            return trace

        self.assertEqual(writes(bytes(previous)), writes(image))

    def dispatch_timers(self, board, page):
        # Derive the target-specific halfword offset from STRH duration.
        offset = ((board.read(page + 6, 2) >> 6) & 31) * 2
        loads = [va for va in range(page + 0x200, page + 0x3A0, 2)
                 if board.read(va, 2) == 0x8830 + (offset << 5)]  # LDRH r0,[r6,#offset]
        for fast, pair, guards in ((0, (100, 10), [150, 200, 800]), (1, (30, 20), [60, 80, 730])):
            board.cpu.mem_write(0x200000C7, bytes([fast]))
            board.run(page, page + 32, r6=RAM)
            self.assertEqual(unpack("<HH", board.cpu.mem_read(RAM + offset, 4)), pair)
            timers = []
            for va in loads:
                call, _ = board.first_call(va)
                board.run(va, call, r6=RAM)
                timers.append(board.reg(1))
            self.assertEqual(timers, guards)

    def v100_ltdc(self, board, base, data):
        # Replay the LCD PLL, line totals and the actual double-buffer swap.
        board.cpu.mem_map(0x40023000, 4096)
        board.cpu.mem_map(0x40016000, 4096)
        clock = base + data.index(bytes.fromhex("032202214ff4b470"))
        board.run(clock, clock + 20)
        pll = board.read(0x40023888)
        self.assertEqual(((pll >> 6) & 511, pll >> 28, board.read(0x4002388C) >> 16),
                         (360, 3, 2))
        start = base + data.index(bytes.fromhex("1320adf802000b20adf800003b20"))
        call, configure = board.first_call(start)
        board.run(start, call, r4=0)
        board.run(configure)
        self.assertEqual(board.read(0x40016814), (579 << 16) | 426)
        flush = base + data.index(bytes.fromhex("04488178002101704170"))
        board.run(flush, r2=RAM)
        self.assertEqual(board.read(0x400168AC), RAM)
        self.assertEqual(board.read(0x40016824), 2)  # vertical blank, no immediate reload

    def flush_gate(self, board, base, data):
        # Exercise the driver's existing ready flag. With a transfer pending,
        # the callback must return without issuing a second hardware transfer.
        sig = rb"\x2d\xe9\xf8\x43.\x4d\x80\x46\x16\x46\x68\x78\x0c\x46.\x4f"
        flush, = (base + m.start() for m in re.finditer(sig, data, re.S))
        call, _ = board.first_call(flush)
        board.run(flush, flush + 16)
        state, ready = board.reg(5), board.reg(7)
        board.cpu.mem_write(state + 1, b"\1")
        board.cpu.mem_write(ready, b"\0")
        board.cpu.mem_write(RAM + 12, pack("<I", RAM + 64))
        board.cpu.mem_write(RAM + 128, pack("<4H", 2, 4, 9, 12))
        board.run(flush, r0=RAM, r1=RAM + 128, r2=RAM + 512)
        self.assertEqual(board.read(state + 4), RAM + 512)
        board.cpu.mem_write(ready, b"\1")
        board.run(flush, call, r0=RAM, r1=RAM + 128, r2=RAM + 512)
        self.assertEqual([board.reg(n) for n in range(4)], [2, 4, 9, 12])

    def ltdc(self, board, base, image):
        """Derive the nominal scan period from the native clock and LCD initializers."""
        def address(signature):
            code = bytes.fromhex(signature)
            self.assertEqual(image.count(code), 1)
            return base + image.index(code)

        # Execute the timing assignments up to HAL_LTDC_Init.
        start = address("002313220b21")
        handle = board.run(start, start + 66)
        self.assertEqual(board.read(handle), 0x40016800)
        h, v = board.read(handle + 44) + 1, board.read(handle + 48) + 1
        self.assertEqual((h, v), (580, 692))
        rcc = 0x46020C00
        board.cpu.mem_map(0x46020000, 0x10000)
        osc = address("0346102101224ff48074")
        config = board.run(osc, osc + 70, r0=0)
        select = address("bb6843f40003")
        board.cpu.mem_write(rcc + 8, pack("<I", 0xF0000000))
        board.run(select, select + 20, r4=config, r7=rcc)
        self.assertEqual(board.read(rcc + 8), 0x800000)

        def ready(cpu, access, addr, size, value, context):
            # Mirror PLL enable into PLL ready. The CPU computes the dividers.
            value = board.read(addr)
            cpu.mem_write(addr, pack("<I", value | ((value & 0x04000000) << 1)))

        board.cpu.hook_add(UC_HOOK_MEM_READ, ready, begin=rcc, end=rcc)
        pll = address("4ff48023002602270d22cde90a67")
        board.cpu.mem_write(SP, bytes(256))
        call, setup = board.first_call(pll)
        board.run(pll, call)
        self.assertEqual(board.run(setup), 0)
        pixel_clock = board.run(address("a0f580230b43"), r0=0, r1=2)
        self.assertEqual(pixel_clock, 23777778)
        self.assertAlmostEqual(h * v * 1000 / pixel_clock, 16.880, places=3)

    def test_touchgfx(self):
        for name, layout in motion.GFX.items():
            with self.subTest(device=name):
                board, base, image = self.build(name)
                self.ltdc(board, base, image)
                u = board.cpu
                handlers = set()
                for va, _, _, label in motion.regions(name):
                    if not label.endswith(("slide ticks", "cover ticks")):
                        continue
                    u.mem_write(RAM + 9, b"\xff\xff")
                    board.run(va, va + 8, r0=RAM)
                    self.assertEqual(board.read(RAM + 9, 2), 7)
                    vt = board.reg((board.read(va + 2, 2) >> 8) & 7)
                    handlers.add(board.read(vt + 8) & ~1)
                self.assertEqual(len(handlers), 4)
                for tick in handlers:
                    ease, _ = board.first_call(tick)
                    u.mem_write(RAM + 8, pack("<4BH", 0, 7, 0, 0, 320))
                    positions = [board.run(tick, ease + 4, r0=RAM) for _ in range(7)]
                    self.assertEqual(positions, sorted(positions))
                    self.assertEqual(positions[-1], 320)
                    self.assertEqual(board.read(RAM + 8, 3), 0x070700)
                    board.run(tick, r0=RAM)
                    self.assertEqual(board.read(RAM + 8, 3), 0x000701)
                wheel = layout.wheel
                for ticks in (-1, 0, 5, 8, 10, 20, 30):
                    for delta in (-72, 0, 3, 72):
                        board.run(wheel, wheel + 26, r0=80 + delta, r6=80, r5=ticks)
                        self.assertEqual(board.reg(2), min(abs(delta), 8, ticks if ticks >= 0 else 8))
                u.mem_write(RAM + 0xB8, bytes(u.mem_read(wheel + 0x1092, 4)))
                for speed in (1, 9, 30):
                    v = max(5, min(17, speed))
                    for sign in (-1, 1):
                        u.mem_write(RAM + 6, pack("<h", sign * speed))
                        board.run(wheel + 0xAA0, wheel + 0xAF6, r2=17, r3=speed, r4=RAM, r5=RAM)
                        self.assertEqual(board.read(RAM + 0xA8, 2), 2 * v)
                        self.assertEqual(board.read(RAM + 0xAC, 2), (72 * sign * (v - 4)) & 0xFFFF)

    def test_vsync(self):
        """Run the two LTDC line events and the native TouchGFX main-loop poll."""
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "devices/x3pros/group_controls"))
        from board import Board

        for name, layout in motion.GFX.items():
            with self.subTest(device=name):
                cpu, base, data = self.build(name)
                q = Board(data, device=name)
                hw, hal, lcd = q.hw, q.HAL, 0x40016800
                handle = 0x20039100
                interrupt = base + data.index(bytes.fromhex("10b5144c236823b3134b144a1b6c"))
                poll = hw.lcd_init + 0xF8
                pending = hal - 8

                def word(addr):
                    return q.read(addr, 4)

                q.write(hal + 0x5C, q.APP)
                q.write(hal + 0x6C, 1, 1)  # startup enables elapsed-tick accounting
                q.write(lcd + 12, (59 << 16) | 31)
                q.write(lcd + 16, (539 << 16) | 671)
                q.write(handle, lcd)
                q.call(word(word(hal) + 0x80) & ~1, hal)
                ticks = []

                def record(u, addr, size, context):
                    ticks.append(q.read(hal + 0x6B))

                def skip(u, addr, size, context):
                    u.reg_write(UC_ARM_REG_R0, 0)
                    u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

                def cycle():
                    for line in (30, 670):
                        self.assertEqual(word(lcd + 0x40), line)
                        q.call(interrupt, handle)

                q.cpu.hook_add(UC_HOOK_CODE, record, begin=hw.app_tick, end=hw.app_tick)
                # Stub only touch sampling and frame rasterization. A tick is
                # an update opportunity, not a measured physical frame.
                for addr in (word(hw.app_table + 0x38) & ~1, word(word(word(hal + 12)) + 12) & ~1):
                    q.cpu.hook_add(UC_HOOK_CODE, skip, begin=addr, end=addr)
                q.call(poll)
                self.assertEqual(ticks, [])
                for n in range(120):
                    cycle()
                    self.assertEqual(word(pending), 1)
                    q.call(poll)
                    self.assertEqual(word(pending), 0)
                    q.call(poll)
                    self.assertEqual(len(ticks), n + 1)
                self.assertEqual(ticks, [1] * 120)
                for _ in range(3):
                    cycle()
                q.call(poll)
                self.assertEqual(ticks[-3:], [3, 2, 1])

                # Feed a wheel and an inertial scroller through the same
                # application timer list. Synthetic widgets replace the
                # geometry and painting callbacks, retaining native counters.
                wheel, fling, vt = 0x20039300, 0x20039400, 0x20039500
                inertial = layout.wheel + 0xB86
                _, easing = cpu.first_call(inertial)
                q.cpu.mem_write(vt + 512, bytes.fromhex("01207047"))  # successful move
                for i, (obj, update) in enumerate(((wheel, layout.wheel + 0x292), (fling, inertial))):
                    q.write(q.APP + 4 + i * 4, obj)
                    q.write(q.APP + 0x88 + i, 1, 1)
                    table = vt + 256 * i
                    q.write(obj, table)
                    q.write(table + 0x50, update | 1)
                    for slot in (0x80, 0x90, 0xB8):
                        q.write(table + slot, (vt + 512) | 1)
                q.write(q.APP + 0x84, 2, 2)
                q.write(wheel + 0x84, easing | 1)
                q.write(wheel + 0x9C, 1, 1)
                q.write(wheel + 0xA4, 8)
                q.write(wheel + 0xAC, 320)
                q.write(fling + 0xA8, 10, 2)
                q.write(fling + 0xAC, 72, 2)
                q.write(fling + 0xB0, 1, 1)
                for n in range(1, 9):
                    cycle()
                    q.call(poll)
                    self.assertEqual((word(wheel + 0xA0), q.read(fling + 0xAE, 2)), (n, n))

    def test_main_view(self):
        """Exercise the card, vertical group preview and drawer on all mounts."""
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "devices/x3pros/group_controls"))
        from board import Board
        from families.x3pro_layout import LAYOUTS

        for name in motion.GFX:
            with self.subTest(device=name):
                _, _, data = self.build(name)
                q = Board(data, device=name, focus=0)
                layout = LAYOUTS[name]
                preview = q.VIEW + (0x9792 if name == "x3pro" else 0x9122)

                def positions(offset, count):
                    values = []
                    for _ in range(count):
                        q.tick()
                        values.append(unpack("<h", q.cpu.mem_read(q.VIEW + offset, 2))[0])
                    return values

                q.tick(16)
                q.tap(225, 227, 12)
                self.assertEqual(positions(0x7394, 7), [411, 343, 274, 206, 137, 69, 0])
                q.tick(11)
                start = q.read(q.FOCUS)
                for x, y, dx, dy, end in ((230, 550, 5, -410, start + 1), (222, 132, 12, 400, start)):
                    q.down(x, y)
                    trajectory = []
                    for j in range(1, 21):
                        if j <= 10:
                            q.move(x + dx * j // 10, y + dy * j // 10)
                        elif j == 11:
                            q.up()
                        q.tick()
                        count = q.read(q.VIEW + layout.card + 16)
                        if count:
                            trajectory.append((count, unpack("<h", q.cpu.mem_read(preview, 2))[0]))
                    expected = list(range(-80, -640, -80))
                    self.assertEqual(trajectory, list(zip(range(7, 0, -1), expected if dy < 0 else expected[::-1])))
                    self.assertEqual((q.read(q.FOCUS), q.read(preview, 2)), (end, 0xFD80))
                    q.tick(20)

                q.swipe(220, 10, 10, 410, ticks=True)
                self.assertEqual(positions(layout.drawer, 4), [-150, -70, 0, 0])
                self.assertEqual(q.read(q.FOCUS), 18)
                q.tick(11)
                q.swipe(220, 618, 10, -410, ticks=True)
                self.assertEqual(positions(layout.drawer, 4), [-490, -570, -640, -640])
                self.assertEqual(q.read(q.FOCUS), start)
                q.tick(11)
                if q.read(q.spec.extras.enc_state_ram + 1) == 1:
                    q.wheel(-1)
                q.wheel(0)
                self.assertEqual(positions(0x7394, 8), [1, 11, 38, 90, 175, 302, 480, 480])
                self.assertEqual(q.read(q.FOCUS), 0)

    def test_v100_settings(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "devices/v100s/gr_controls"))
        from targets import DEVICES, hw, select_device
        from settings import SettingsBoard

        def replay(data, period, guard):
            q = SettingsBoard(data, role=3, mode=1)
            self.assertEqual((q.rd(q.anim[0] - 8), q.rd(q.refresh), q.rd(q.timer)),
                             (period, period, 20))
            q.call(hw.scene_select, 5, 1)
            q.settle(72, 5)
            self.assertEqual(q.rd(hw.scene, 1), 5)
            q.rf.clear()
            q.tap(75, 62)
            # RC9 has two independent one-shot timers. The first callback
            # clears state+1. The second is conditional and keeps its period.
            state = hw.scene - 7
            self.assertEqual(q.rd(q.rd(state + 0x78)), guard)
            self.assertEqual(q.rd(q.rd(state + 0x74)), 800)
            frames = []
            for t in range(5, 325, 5):
                count = len(q.frames)
                q.settle(1, 5)
                self.assertEqual(bool(q.rd(state + 1, 1)), t < guard)
                if len(q.frames) != count:
                    rect, addr = q.frames[-1]
                    self.assertEqual(rect, (0, 0, 479, 359))
                    frames.append((t, bytes(q.u.mem_read(addr, 480 * 360 * 2))))
            self.assertEqual(q.rd(hw.scene, 1), 3)
            last = 245 if period == 30 else 105
            self.assertEqual([t for t, _ in frames], list(range(5, last + 1, period)))
            self.assertEqual(len({pixels for _, pixels in frames}), len(frames))
            return frames[-1][1], q.rf

        for name in DEVICES:
            with self.subTest(device=name):
                select_device(name)
                _, base, image = self.build(name)
                previous = bytearray(image)
                for offset, original, _, _ in motion.regions(name, base=base):
                    previous[offset:offset + len(original)] = original
                self.assertEqual(replay(bytes(previous), 30, 300), replay(image, 20, 160))


if __name__ == "__main__":
    unittest.main()
