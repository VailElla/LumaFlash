"""X3 LVGL main task with the pointer and encoder drivers on all six mounts."""
from __future__ import annotations

import struct

import x3_preset
from .. import protocol
from .base import R, R0, R1, WHEEL, TOUCH, LVGL

BRAND = {"x3c": 1, "x3s": 3, "x3n": 2, "x3f": 4, "x3o": 5, "x3l": 7}
DELTA = {"x3o": -0x44, "x3c": 0x118, "x3l": 0x60}


class X3(LVGL):
    controls = (*TOUCH, *WHEEL, "long_press")
    scope = "LVGL 前台任务与按键扫描"

    def __init__(self, node, payload):
        super().__init__(node, payload)
        d = self.device
        self.spec = s = self.mod.UI_SPEC if d in ("x3s", "x3c") else self.mod.SPEC
        self.delta = z = DELTA.get(d, 0)
        offset = -4 if d == "x3o" else 0
        self.call(0x4A0C, end=0x4AD8)  # startup scatter loader
        self.call(0x2C80C + z)
        display = self.call(0x31920 + z)
        self.display(display, wide=True)
        self.screen = self.word(display + 16)
        self.call(s.lv_obj_set_bg_color, self.screen, 0, 0)
        self.call(s.reset_settings)
        self.write(s.brand_mode_ram, BRAND[d])
        self.call(0x3196C + z)  # input device registration
        self.write(R + 0x3B4 + offset, 1)
        cfg = x3_preset._X3_PRESET_MODELS[d]
        group = self.call(0x2B4F0 + z)
        self.write(cfg["enc_grp_ptr"], group, 4)
        self.sample = self.dial_sample = bytes(20)
        for i, handler in enumerate((self.touch_driver, self.dial_driver)):
            dev = self.word(R + 0x3CC + offset + 4 * i)
            self.hook(self.word(self.word(dev) + 4), handler)
            if i:
                self.call(0x2C7FA + z, dev, group)
                self.call(0x2B7E0 + z, group, 0)
        for addr in (s.delay, s.write_reg, s.write_cmd):
            self.hook(addr)
        self.hook(s.low_send_prop, self.radio)
        self.hook(s.low_send_short, self.radio)
        self.down = False
        self.hook(s.read_key, self.key_driver)
        self.key_address = (s.persisted_key_ram if node.build_caps["radio"].get("touch_key")
                            else s.legacy_key_on_flag_ram)
        self._seed()
        self.call(cfg["ret_main"], 0, count=120_000_000)
        self.write(R + 0x3E7 + offset, 2)  # foreground display active
        self.call(s.topbar_update)

    def _seed(self):
        node, s = self.node, self.spec
        for i, name in enumerate(protocol.GROUP_NAMES):
            row = node.groups_state[name]
            mode = 1 if row["mode"] == "TTL" else 0
            flags = (0x80 if name in node.selected_groups else 0) | (0x40 if row["mode"] != "OFF" else 0)
            self.write(s.grp_ram + 6 * i, (mode, protocol.encode_power_byte(row["power_tenths"]),
                                           round(30 + row["ttl_comp"] * 10), flags))
        self.write(s.channel_ram, node.channel)
        self.write(s.id_ram, node.rf_id)
        if not self.stock:
            self.write(self.key_address, int(node.key_enabled))
            self.write(s.persisted_ar_ram, int(node.anti_replay))

    def synchronize(self, fields):
        if fields & {"key_enabled", "anti_replay", "channel", "rf_id", "groups_state", "selected_groups"}:
            self._seed()
            cfg = x3_preset._X3_PRESET_MODELS[self.device]
            if self.read(cfg["ui_screen_id"]) == 2:
                if fields & {"groups_state", "selected_groups"}:
                    self.call(cfg["ret_main"], 0, count=120_000_000)
                self.call(self.spec.topbar_update)

    def key_driver(self, u, *_):
        s = self.spec
        pressed = self.down and u.reg_read(R0) == s.btn_port and u.reg_read(R1) == s.btn_mask
        u.reg_write(R0, int(not pressed))
        self.skip(u)

    def scan(self, down, ticks):
        # The PA9 edge is sampled before the ordinary LVGL encoder driver.
        # Keep the same RAM, including debounce, saved state and the TX FIFO.
        self.down = down
        for _ in range(ticks):
            self.call(self.spec.keyscan_fn, end=self.spec.keyscan_resume, count=60_000)

    def radio(self, u, pc, *_):
        n = 4 if pc == self.spec.low_send_prop else 2
        self.packets.append(bytes(u.mem_read(self.spec.tx_buf_ram, n)).hex())
        self.skip(u)

    def dial_driver(self, u, *_):
        u.mem_write(u.reg_read(R1), self.dial_sample)
        self.skip(u)

    def pointer(self, x, y, state, ms=40):
        self.sample = struct.pack("<ii10xBB", x, y, state, 0)
        self.poll(ms)

    def poll(self, ms):
        self.call(0x333D4 + self.delta, ms)
        self.call(0x334A4 + self.delta, count=60_000_000)  # LVGL timer handler
        self.call(self.spec.set_menu_build + 0x280, count=80_000_000)  # UI task

    def advance(self):
        for _ in range(3):
            self.poll(40)

    def input(self, key, x, y, x2, y2):
        s = self.spec
        before = bytes(self.uc.mem_read(s.grp_ram, 96))
        if key in TOUCH:
            self.gesture(key, x, y, x2, y2)
        else:
            down = key in ("press", "long_press")
            delta = 0 if down else WHEEL.index(key) - 1
            if down:
                self.scan(True, s.btn_ticks + s.btn_debounce + 2 if key == "long_press" else 2)
            self.dial_sample = struct.pack("<16xhBB", delta, down, 0)
            self.poll(40)
            if key == "long_press":
                self.poll(1650)
            if down:
                self.scan(False, 1)
            self.dial_sample = bytes(20)
            self.poll(40)
        self.advance()
        changes = {}
        if not self.stock:
            on, ar = bool(self.read(self.key_address)), bool(self.read(s.persisted_ar_ram))
            if (on, ar) != (self.node.key_enabled, self.node.anti_replay):
                changes.update(key_enabled=on, anti_replay=ar)
        ch, ident = self.read(s.channel_ram), self.read(s.id_ram)
        if 1 <= ch <= 32 and ident <= 99 and (ch, ident) != (self.node.channel, self.node.rf_id):
            changes.update(channel=ch, rf_id=ident)
        if changes:
            self.node.configure(changes)
            if self.read(x3_preset._X3_PRESET_MODELS[self.device]["ui_screen_id"]) == 2:
                self.call(s.topbar_update)
        for i, name in enumerate(protocol.GROUP_NAMES):
            data = self.uc.mem_read(s.grp_ram + 6 * i, 6)
            if data == before[6 * i:6 * i + 6]:
                continue
            row = self.node.groups_state[name]
            row["mode"] = "OFF" if not data[3] & 0x40 else "TTL" if data[0] else "M"
            if data[1] <= 130 or data[1] == 254:
                level = protocol.decode_power_byte(data[1])
                row.update(power_tenths=level, power=protocol.format_power(level))
            row["ttl_comp"] = (data[2] - 30) / 10
        if any((self.read(s.grp_ram + 6 * i + 3) ^ before[6*i + 3]) & 0x80 for i in range(16)):
            self.node.selected_groups = [g for i, g in enumerate(protocol.GROUP_NAMES)
                                         if self.read(s.grp_ram + i * 6 + 3) & 0x80]
        self.node._sync_active_trigger_mirror()
