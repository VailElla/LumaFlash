"""Capacitive touch and encoder boundaries for the compact LVGL boards."""
from __future__ import annotations

import struct

from families.cm4_proii import EXT_RAM_KEY_MODE, EXT_RAM_OPT_HIDE
from families.cm4_v100 import AR_OFF_FLAG, PERSIST_MAGIC
from .. import protocol
from .base import F, R, WHEEL, TOUCH, LVGL, resource

# Display/theme initialization and the scene switcher, by board revision.
COMPACT = {
    "v1mids": (0x463C8, 0x1D2C8), "v1midf": (0x4621C, 0x1D0FC),
    "v480s": (0x46714, 0x1D614), "v480c": (0x466F8, 0x1D5B0),
    "v480n": (0x45C70, 0x1C730), "v480f": (0x46508, 0x1D3EC),
    "v1midc": (0x4636C, 0x1D250), "v1mido": (0x45834, 0x1C5B0),
    "v480o": (0x4593C, 0x1C87C), "v1midn": (0x45940, 0x1C400),
}


class Speedlight(LVGL):
    controls = (*TOUCH, *WHEEL, "long_press", "settings")

    def __init__(self, node, payload):
        super().__init__(node, payload)
        self.spec = s = self.mod.SPEC
        self.role = {"TX": 3, "RX": 4}.get(node.wireless_mode, 0)
        self.level = protocol.encode_power_byte(node.power_tenths)
        self.key_address = getattr(s, "flag_addr", EXT_RAM_KEY_MODE)
        self.ar_address = (s.ext_sl.ext_sram + AR_OFF_FLAG if getattr(s, "ext_sl", None)
                           else EXT_RAM_OPT_HIDE if self.device == "it32r" else None)
        self.write(0x40020010, 0x2000, 4)
        self.write(0x40020810, 0x4020, 4)
        self.start()

    def key_fields(self):
        if self.device == "it32r":
            return self.spec.settings_addr + self.read(self.spec.dist_idx_addr), self.ar_address
        return self.key_address, self.ar_address

    def get_key(self):
        paired, replay = self.key_fields()
        status = self.read(paired)
        return bool(status), bool(self.read(replay)) if replay else status == 2

    def seed_key(self):
        if self.stock:
            return
        n = self.node
        paired, replay = self.key_fields()
        if replay:
            # The display CPU starts after the settings loader. Seed its valid
            # record marker so the first native poll keeps the restored mode.
            if getattr(self.spec, "ext_sl", None):
                self.write(self.spec.ext_sl.ext_sram + 0x13, PERSIST_MAGIC)
            self.write(paired, int(n.key_enabled))
            self.write(replay, int(n.anti_replay and n.build_caps["radio"]["ar_selectable"]))
        if not replay or self.device == "it32r":
            self.write(self.key_address, int(n.key_enabled) + int(n.is_anti_replay_active()))

    def synchronize(self, fields):
        if fields & {"key_enabled", "anti_replay"}:
            self.seed_key()
        if fields & {"channel", "rf_id"}:
            s = self.spec
            if hasattr(s, "rf_state_addr"):
                self.write(s.rf_state_addr + 1, self.node.channel - 1)
                self.write(s.rf_state_addr + 3, self.node.rf_id)
            else:
                self.write(s.rf_cfg_base + 1, self.node.channel - 1)
                self.write(s.id_addr, self.node.rf_id)

    def hardware(self, h):
        # Keyboard and pointer are two different LVGL input devices.
        self.hook(h.delay)
        self.hook(h.fifo, self.fifo)
        for addr in (h.lv_init, h.driver_init, h.input_init):
            self.call(addr)
        self.display(self.call(h.display))
        driver = self.word(self.word(h.touch))
        self.hook(self.word(driver + 4), self.touch_driver)
        self.timer = self.word(driver + 0x14)
        self.write(h.role, self.role)
        self.write(h.channel, self.node.channel - 1)
        self.seed_key()

    def fifo(self, u, *_):
        self.packets.append(bytes(u.mem_read(self.buffer, 4)).hex())
        self.skip(u)

    def dial(self, delta, down, ms):
        raise NotImplementedError

    def input(self, key, x, y, x2, y2):
        if key == "settings":
            self.open_settings()
            return
        before = self.get_key()
        if key in TOUCH:
            self.gesture(key, x, y, x2, y2)
        elif key in ("press", "long_press"):
            self.dial(0, True, 40)
            if key == "long_press":
                self.dial(0, True, 900)
            self.dial(0, False, 40)
        else:
            self.dial(-1 if key == "left" else 1, False, 40)
        self.advance()
        paired, replay = self.get_key()
        if not self.stock and (paired, replay) != before:
            self.node.configure({"key_enabled": paired, "anti_replay": replay})


class V100(Speedlight):
    def open_settings(self):
        if self.read(self.hw.scene) == 3:
            return
        for scene in (5, 3):
            self.call(self.hw.scene_select, scene, 1)
            for _ in range(8):
                self.advance()

    def start(self):
        self.hw = h = resource("v100s/gr_controls/targets.py").profile(self.device)
        self.buffer = h.buffer
        self.write(F, b"\xff" * 0x8000)
        self.write(F + 0x1FF800, b"\xff" * 2048)
        self.call(0x81AC, end=0x827E)
        self.hardware(h)
        for addr, n in ((R + 0x42, 0), (R + 0x50, 1), (h.blocked, 0), (h.configured, 1),
                        (R + 0x35, 0), (R + 0x36, 0), (R + 0x49, 0), (R + 0x5A, 1),
                        (h.language, 0), (h.id, self.node.rf_id)):
            self.write(addr, n)
        self.write(h.local_mode, b"\x01" * 7)
        self.write(h.power_first, bytes([self.level] * (5 + h.first_row)))
        self.write(h.flag_first, b"\x01" * 5)
        self.call(h.scene_init)
        self.call(h.poll)
        self.animation = self.find_timer(h.anim)
        self.layout()

    def find_timer(self, handler):
        needle = struct.pack("<I", handler | 1)
        for base, length in ((0x10000000, 0x10000), (R, 0x1CD0)):
            offset = self.uc.mem_read(base, length).find(needle)
            if offset >= 8 and not offset % 4:
                return base + offset - 8
        raise RuntimeError("未找到 LVGL 动画时钟")

    def layout(self):
        h = self.hw
        for getter in (h.get_screen, h.get_top, h.get_system):
            self.call(h.layout, self.call(getter, 0))

    def poll(self, ms):
        h = self.hw
        self.call(h.tick, ms)
        self.call(h.task, self.timer)
        self.call(h.anim, self.animation)
        self.call(h.poll)
        self.layout()

    def advance(self):
        h = self.hw
        self.call(h.tick, 80)
        self.call(h.timer)
        self.call(h.poll)
        self.layout()

    def dial(self, delta, down, ms):
        h = self.hw
        self.write(R + 0x28, delta & 0xFFFFFFFF, 4)
        self.write(0x40020010, 0 if down else 0x2000, 4)
        self.call(h.tick, ms)
        self.call(h.task, self.word(self.word(self.word(h.encoding)) + 0x14))
        self.call(h.poll)
        self.layout()


class IT30(Speedlight):
    ttl_fields = (("tx", "ttl_protocol", 8, "standard", "linear"),
                  ("rx", "ttl_receive", 16, "auto", "standard"))

    def __init__(self, node, payload):
        from families.it30pro_gr_hooks import GR_CHOICES, RETAINED_CHOICES

        super().__init__(node, payload)
        self.ttl_addr = GR_CHOICES if node.gr_enabled else RETAINED_CHOICES
        self.ttl_bits = [(field, bit, off, on) for role, field, bit, off, on in self.ttl_fields
                         if not self.stock and node.build_caps["ttl_menu"].get(role, {}).get("enabled")]
        self.synchronize({field for field, *_ in self.ttl_bits})

    def synchronize(self, fields):
        super().synchronize(fields)
        if not any(field in fields for field, *_ in self.ttl_bits):
            return
        flags = self.read(self.ttl_addr)
        for field, bit, _, on in self.ttl_bits:
            if field in fields:
                flags = flags | bit if getattr(self.node, field) == on else flags & ~bit
        self.write(self.ttl_addr, flags)
        if self.read(self.hw.scene + 7) == 3:
            self.call(self.spec.ext.car_title_fn_va)
            self.layout()

    def input(self, key, *args):
        if not self.ttl_bits:
            return super().input(key, *args)
        before = self.read(self.ttl_addr)
        super().input(key, *args)
        after = self.read(self.ttl_addr)
        changed = {field: on if after & bit else off for field, bit, off, on in self.ttl_bits
                   if (before ^ after) & bit}
        if changed:
            self.node.configure(changed)

    def open_settings(self):
        h = self.hw
        if self.read(h.scene + 7) != 3:
            self.call(h.switch, 3, 0)
            for _ in range(10):
                self.advance()

    def start(self):
        self.hw = h = resource("it30pros/gr_scroll/targets.py").profile(self.device)
        self.buffer = h.buf
        self.call(self.word(F + 0xC2A4), end=0xC25A)
        self.hardware(h)
        self.write(R + 0x75, 0)
        self.write(R + 0x86, 0)
        self.write(h.logo, 1)
        self.write(h.shoe_mode, b"\x01" * 5)
        self.write(h.power, bytes([self.level] * 4))
        self.write(h.ui_role, self.role)
        self.call(h.theme)
        self.call(h.service)
        self.layout()

    def layout(self):
        h = self.hw
        for getter in (h.active, h.top, h.system):
            self.call(h.layout, self.call(getter, 0))

    def poll(self, ms):
        h = self.hw
        self.call(h.tick, ms)
        self.call(h.sample, self.timer)
        self.call(h.anim, self.word(h.animation))
        self.call(h.service)
        self.layout()

    def dial(self, delta, down, ms):
        h = self.hw
        self.write(R + 0x68, delta & 0xFFFFFFFF, 4)
        self.write(0x40020810, 0 if down else 0x4000, 4)
        self.call(h.tick, ms)
        self.call(h.sample, self.word(self.word(self.word(h.encoder)) + 0x14))
        self.call(h.service)

    def advance(self):
        h = self.hw
        self.call(h.tick, 100)
        self.call(h.anim, self.word(h.animation))
        # The scene timers belong to the normal LVGL task, outside this display loop.
        for offset, flag, target in ((0x80, 14, h.switch_timer), (0x7C, 13, h.exit_timer)):
            if self.read(h.scene + flag):
                timer = self.word(h.scene + offset)
                if timer and self.word(timer + 8) == target + 1 and self.word(timer + 16) == 1:
                    self.call(target, timer)
                    self.call(h.timer_delete, timer)
        if self.read(h.scrolling + 1):
            timer = self.word(h.timer)
            if timer and self.word(timer + 8) == h.refresh_timer + 1 and self.word(timer + 16) == 1:
                self.call(h.refresh_timer, timer)
                self.call(h.timer_delete, timer)
        self.call(h.service)
        self.layout()


class Compact(Speedlight):
    manual_slots = 6

    def receiver_manual_level(self):
        # Stock and enhanced heads can use different slots for the same RX
        # screen. The active native index is the source of that choice.
        if self.role != 4 or self.node.wireless_mode != "RX" or self.node.mode != "M":
            return None
        e = self.spec.ext_sl
        slot = self.read(e.cur_grp_ram)
        if slot < self.manual_slots and self.read(e.mode_byte_ram + slot) == 1:
            return slot, self.read(e.m_arr_ram + slot)
        return None

    def input(self, key, x, y, x2, y2):
        before = self.receiver_manual_level() if key in (*TOUCH, "left", "right") else None
        super().input(key, x, y, x2, y2)
        if before is None:
            return
        after = self.receiver_manual_level()
        if after is None or before[0] != after[0] or before == after:
            return
        level = protocol.decode_power_byte(after[1])
        low, high = self.node.local_bounds()
        if level is not None and low <= level <= high:
            self.node.power_tenths = level

    def open_settings(self):
        for scene in (5, 3):
            self.call(self.select, scene, 1)
            for _ in range(8):
                self.advance()

    def start(self):
        from families import shoot_touch

        s = self.spec
        e = s.ext_sl
        self.buffer = shoot_touch._LAYOUTS[self.device].buffer
        self.delta = e.lv_text_font - 0x0803F5F0
        init, self.select = COMPACT[self.device]
        self.call(0x81AC, end=0x827E)
        for addr in (0x39418, 0x3FA0C, 0x3FA60):
            self.lv(addr)
        self.display(self.lv(0x323E4))
        self.hook(s.delay_us)
        self.hook(e.rf_tx_send_va, self.fifo)
        driver = self.word(self.word(self.word(F + init + 0xC4)))
        self.hook(self.word(driver + 4), self.touch_driver)
        self.write(self.word(F + init + 0xB0), 0)
        self.write(self.word(F + init + 0xB4), 1)
        self.write(s.settings_base + e.lang_off, 0)
        self.write(s.rf_cfg_base, self.role)
        self.write(s.rf_cfg_base + 1, self.node.channel - 1)
        self.write(s.id_addr, self.node.rf_id)
        self.write(e.mode_byte_ram, b"\x01" * self.manual_slots)
        self.write(e.m_arr_ram, bytes([self.level] * self.manual_slots))
        self.seed_key()
        self.call(init)
        for _ in range(8):
            self.advance()

    def lv(self, a, *args):
        return self.call(a + self.delta, *args)

    def poll(self, ms):
        self.lv(0x42AE0, ms)
        self.lv(0x42B58)
        self.lv(0x43444)
        for getter in (0x32474, 0x3244E, 0x3243C):
            self.lv(0x3F748, self.lv(getter, 0))

    def advance(self):
        self.poll(75)

    def dial(self, delta, down, ms):
        self.write(R + 0x28, delta & 0xFFFFFFFF, 4)
        self.write(0x40020810, 0 if down else 0x20, 4)
        self.poll(ms)


class IT32(Speedlight):
    """The N shoe and the firmware's settings carousel, including the KEY tile."""
    controls = TOUCH

    def start(self):
        s = self.spec
        r, wz = self.device == "it32r", self.device == "it32_wz"
        self.shift = -0x78 if r else 0x1C4 if wz else 0
        self.animation_fn = 0x349C8 if r else 0x34A08 + self.shift
        self.base_ui = base = R + (0x102C if r else 0x103C if wz else 0x1030)
        self.call(0xC188 if r else self.word(s.ext.reset_main_lit_va), end=0xC26C)
        for addr in (0x49CD8, 0x50320, 0x50374):
            self.lv(addr)
        self.display(self.lv(0x42F54))
        self.write(R + 0x118, 1)
        self.write(base + 1, 0)
        self.write(R + 0xBC, 2)
        self.write(R + (0xBE7 if r else 0xBE4 if wz else 0xBE3), 3)
        order = (0xD0, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xDD, 0xD8, 0xD9, 0xDA)
        for i, offset in enumerate(order):
            self.write(R + offset, i)
        self.write(R + 0xDB, len(order))
        self.write(R + 0xB30 if r else s.ext.cur_setting_ram, 0 if r or self.stock else len(order))
        self.write(s.settings_addr + order.index(0xD8), 0)
        self.seed_key()
        theme = 0x57430 if r else 0x576A0 if wz else 0x574AC
        self.call(theme, end=theme + 0x52)
        ctor = 0x5D560 if wz else (0x5CF90 if r else 0x5D144) if self.stock else 0xA5982 if r else 0x96000
        self.call(ctor)
        screen = self.word(R + 0xC30)
        self.lv(0x4305C, screen)
        self.lv(0x5005C, screen)
        driver = self.word(self.word(base + 0x1C))
        self.timer = self.word(driver + 0x14)
        self.hook(self.word(driver + 4), self.touch_driver)

    def lv(self, a, *args):
        return self.call(a + self.shift, *args)

    def _r_scene_timers(self):
        # The Test5 scene switch registers these two native LVGL one-shots.
        # This adapter advances individual GUI timers, not the full board
        # scheduler. Service the scene timers too, at their native deadlines.
        scene = R + 0xBE0
        for pending, slot, callback in ((0x0C, 0x90, 0x0802D569), (0x0D, 0x94, 0x0802D579)):
            if not self.read(scene + pending):
                continue
            timer = self.word(scene + slot)
            if (not 0x10000000 <= timer <= 0x1001FFE8 or timer & 3
                    or self.word(timer + 8) != callback or self.word(timer + 0x10) != 1):
                raise RuntimeError("iT32R 场景计时器与已知布局不符")
            if self.read(timer + 0x14) & 1 or self.call(0x53368, self.word(timer + 4)) < self.word(timer):
                continue
            self.call(0x535B6, timer, 0)  # Consume the native one-shot.
            self.call(0x535A4, timer)  # Update its native last-run tick.
            self.call(callback, timer)
            self.call(0x533F0, timer)  # Remove it from the LVGL timer list.

    def poll(self, ms):
        self.lv(0x53410, ms)
        if self.device == "it32r":
            self._r_scene_timers()
        self.lv(0x49588, self.timer)
        self.call(self.animation_fn, self.word(self.base_ui + 0xE0))
        self.lv(0x5005C, self.word(self.lv(0x42F54) + 16))

    def advance(self):
        self.poll(80)
