"""LVGL panels on the individual flash heads. No device I/O."""
from __future__ import annotations

import struct

from families import cm4_proii
from families.cm4_v100 import AR_OFF_FLAG, PERSIST_MAGIC
from .. import protocol
from .base import LVGL, F, R, R0, STOP, TOUCH, WHEEL

# Scatter end, LVGL init, LCD init, home, default display, status refresh,
# counterclockwise and clockwise entries for each registered board.
STUDIO = {
    "ad300proii": (0xC190, 0x2F640, 0x34130, 0x3947C, 0x2B568, 0x37C0C, 0xE1FC, 0x1207C),
    "ad400proii": (0xC260, 0x2FF54, 0x34A50, 0x39F5C, 0x2BD94, 0x38560, 0xFF94, 0x1421C),
    "ad600proii": (0xC190, 0x2F6D8, 0x341D4, 0x39528, 0x2B518, 0x37D08, 0xFE2C, 0x13DA8),
    "ad600bmii": (0xC260, 0x2D128, 0x31BE4, 0x36DD0, 0x28F68, 0x35684, 0xF824, 0x131A4),
}


class PowerDisplay(LVGL):
    controls = ("left", "right")
    scope = "主屏与手动功率拨轮"

    def level(self):
        return protocol.encode_power_byte(self.node.power_tenths)

    def key_mode(self):
        return int(self.node.key_enabled) + int(self.node.is_anti_replay_active())

    def publish_level(self, value):
        if value <= 130 or value == 254:
            self.node.power_tenths = protocol.decode_power_byte(value)


class StudioII(PowerDisplay):
    def __init__(self, node, payload):
        super().__init__(node, payload)
        s = self.mod.SPEC
        e = s.ext
        end, init, driver, home, display, self.refresh_head, self.left, self.right = STUDIO[self.device]
        self.call(self.word(e.reset_main_lit_va), end=end)
        self.call(init)
        self.call(driver)
        self.display(self.call(display), wide=True)
        self.write(e.mpwr_ram, self.level())
        self.write(e.mode_ram, 1)
        self.write(s.settings_addr + 6, 1)
        if not self.stock:
            self.write(s.settings_addr + s.mask_off, self.key_mode())
        # The stock BM II status task accesses an icon that is not constructed
        # on this simulated board. Exclude that one task, including its initial
        # invocation from home. Power formatting, input and LCD flush all stay
        # on the original paths. No firmware bytes or other models are changed.
        self.static_icons = self.stock and self.device == "ad600bmii"
        if self.static_icons:
            self.hook(self.refresh_head)
        # The home constructor gives the formatter its three live widgets.
        # Keep their handles. Never replace the formatter or a font callback.
        def widgets(u, *_):
            self.widgets = tuple(u.reg_read(R0 + i) for i in range(1, 4))

        self.hook(e.fmtp_fn_va, widgets)
        self.call(home)

    def describe(self):
        info = super().describe()
        if self.static_icons:
            info["displayNote"] = "功率可调。闪光时长和部分状态图标不刷新。"
        return info

    def update_widgets(self):
        e = self.mod.SPEC.ext
        self.call(e.fmtp_fn_va, self.read(e.mpwr_ram), *self.widgets)
        if not self.static_icons:
            self.call(self.refresh_head)

    def input(self, key, *_):
        e = self.mod.SPEC.ext
        right = key == "right"
        # Capture the manual dial result before entering the separate timing
        # branch, which requires external capture-timer inputs.
        end = e.dial_cw_fine_done_va if right else e.dial_ccw_fine_done_va
        if right and self.device in ("ad300proii", "ad600bmii"):
            end = STOP
        self.call(self.right if right else self.left, end=end)
        self.update_widgets()
        self.publish_level(self.read(e.mpwr_ram))

    def advance(self):
        s = self.mod.SPEC
        self.write(s.ext.mpwr_ram, self.level())
        if not self.stock:
            self.write(s.settings_addr + s.mask_off, self.key_mode())
            self.write(cm4_proii.EXT_RAM_ATK_ALARM, int(self.node.atk_alarm))
        self.update_widgets()


class AD200II(PowerDisplay):
    @property
    def has_native_top_step(self):
        return not self.stock and self.node.head_limit[1] >= protocol.radio.PANEL_OD

    def write_level(self):
        # On this board only, the extra top step uses the normal full-power
        # index plus a separate flag. 254 is the practice-state encoding.
        value = self.level()
        if self.has_native_top_step:
            self.write(self.mod.OD11_FLAG_ADDR, int(value == protocol.radio.OVERDRIVE))
            if value == protocol.radio.OVERDRIVE:
                value = 0
        self.write(self.mod.RAM_M_POWER, value)

    def __init__(self, node, payload):
        super().__init__(node, payload)
        self.call(0xC188, end=0xC248)
        for pc in (0x2DDA8, 0x3373C, 0x3377C):
            self.call(pc)
        self.display(self.call(0x28F80))
        for offset, value in ((4, 1), (0x93, 1), (0x95, 6)):
            self.write(R + offset, value)
        self.write_level()
        self.write(self.mod.RAM_RF_GROUP, protocol.encode_group_byte(node.group))
        self.write(self.mod.RAM_RF_CH, node.channel - 1)
        self.write(self.mod.RAM_RF_ID, node.rf_id)
        if not self.stock:
            self.write(self.mod.KEY_FLAG_ADDR, self.key_mode())
        self.call(0x38FA0, end=0x38FCE)
        self.call(0x3B0E8)
        self.call(0x29084, self.word(R + 0x33C))

    def input(self, key, *_):
        m = self.mod
        # A Studio configuration change can arrive before the LCD redraw.
        # Start the native detent at the currently accepted local power.
        self.write_level()
        # Enter the original rotary branch with its register and stack ABI.
        self.write(m.RAM_MODE_FLAGS + 0x24, 250, 2)
        self.write(self.sp, struct.pack("<6I", 0, 0, 0, 0, 0, STOP | 1))
        if key == "right":
            self.uc.reg_write(R0 + 5, m.RAM_MODE_FLAGS)
            self.uc.reg_write(R0 + 4, 0)
            self.call(0x12B00, 0, 0, 0, self.read(F + 0x1284C))
        else:
            self.uc.reg_write(R0 + 4, m.RAM_MODE_FLAGS)
            self.call(0xDC20, 0, self.read(F + 0xD99A))
        value = self.read(m.RAM_M_POWER)
        if self.has_native_top_step and value == 0 and self.read(m.OD11_FLAG_ADDR):
            value = protocol.radio.OVERDRIVE
        requested = protocol.decode_power_byte(value)
        if requested is not None:
            low, high = self.node.local_bounds()
            self.node.power_tenths = max(low, min(high, requested))
            if self.node.power_tenths != requested:
                # Keep the real LCD and model at the same configured stop.
                self.write_level()
        self.call(0x148AC)

    def advance(self):
        self.write_level()
        self.write(self.mod.RAM_RF_GROUP, protocol.encode_group_byte(self.node.group))
        self.write(self.mod.RAM_RF_CH, self.node.channel - 1)
        self.write(self.mod.RAM_RF_ID, self.node.rf_id)
        if not self.stock:
            self.write(self.mod.KEY_FLAG_ADDR, self.key_mode())
            self.write(self.mod.RAM_ATK_ALARM, int(self.node.atk_alarm))
            self.uc.reg_write(R0 + 4, R + 0xB000)
            self.uc.reg_write(R0 + 6, R + 0xB020)
            self.call(0x36754, end=0x3675A)
        self.call(0x148AC)


class AD100II(PowerDisplay):
    controls = WHEEL
    scope = "设置页与拨轮"

    def synchronize(self, fields):
        if fields & {"key_enabled", "anti_replay"} and not self.stock:
            self.write(self.mod.STATE_BYTE, self.key_mode())
            if self.read(self.mod.RAM_CUR_PAGE) == 2:
                self.call(self.mod.REFRESH_FN, self.mod.PAGE_STRUCT)

    def __init__(self, node, payload):
        super().__init__(node, payload)
        m = self.mod
        self.call(0xC188, end=0xC228)
        self.call(0x26194)
        self.display(self.call(0x2AA70))
        self.write(m.RAM_CUR_PAGE, 2)
        if not self.stock:
            self.write(m.STATE_BYTE, self.key_mode())
        for a in (m.CC_WRITE_REG, m.CC_STROBE, m.CC_BYTE, m.CC_DELAY, m.RF1_SYNC_FN, m.COMMIT_FN):
            self.hook(a)
        self.call(0x317B0, m.PAGE_STRUCT)
        self.call(m.REFRESH_FN, m.PAGE_STRUCT)

    def input(self, key, *_):
        m = self.mod
        before = self.read(m.STATE_BYTE)
        self.call({"left": m.F_F_FN, "right": m.F_A_FN, "press": 0x169E0}[key])
        page = self.read(m.RAM_CUR_PAGE)
        if page == 2:
            self.call(m.REFRESH_FN, m.PAGE_STRUCT)
        elif page == 7 and self.read(R + 0x11B):
            # The device's foreground loop dispatches this dirty-page refresh
            # before LVGL draws the Reset roller. Match it without running the
            # rest of that loop or changing the native confirmation handler.
            self.call(0x15F44, m.PAGE_STRUCT)
            self.write(R + 0x11B, 0)
        for _ in range(4):
            self.advance()
        mode = self.read(m.STATE_BYTE)
        if not self.stock and before != mode:
            ar = mode == 2 and self.node.build_caps["radio"]["ar_selectable"]
            self.node.configure({"key_enabled": bool(mode), "anti_replay": ar})

    def describe(self):
        return {**super().describe(), "menuKey": self.read(self.mod.STATE_BYTE)}

    def advance(self):
        self.call(0x2B7C0, 125)
        self.call(0x2B838)


class LuxMaster(PowerDisplay):
    controls = (*TOUCH, *WHEEL, "long_press")
    scope = "LVGL 触控与编码器"

    def synchronize(self, fields):
        s = self.mod.SPEC
        if not self.stock:
            self.write(s.flag_addr, int(self.node.key_enabled))
            # Match the post-load state used by ext_ensure_init on first draw.
            self.write(s.ext_lm.ext_sram + 0x13, PERSIST_MAGIC)
            self.write(s.ext_lm.ext_sram + AR_OFF_FLAG, int(
                self.node.anti_replay and self.node.build_caps["radio"]["ar_selectable"]))
        self.write(s.rf_cfg_base + 1, self.node.channel - 1)
        self.write(s.id_addr, self.node.rf_id)

    def __init__(self, node, payload):
        super().__init__(node, payload)
        self.call(0x8188, end=0x825A)
        for pc in (0x2A150, 0x307D8, 0x30818):
            self.call(pc)
        self.display(self.call(0x23214))
        self.dial_sample = bytes(16)
        for i, handler in enumerate((self.touch_driver, self.dial_driver)):
            driver = self.word(self.word(R + 0x684 + i * 4))
            self.hook(self.word(driver + 4), handler)
        self.ext = e = self.mod.SPEC.ext_lm
        self.synchronize(set())
        self.write(R + 0x88, 1)
        self.write(R + 0x164, 2)
        self.write(e.m_arr_ram, self.level())
        self.write(e.multi_arr_ram, self.level())
        self.call(0x352A4, end=0x352F6)
        self.call(0x39690)
        self.call(0x2331C, self.word(R + 0x42C))

    def dial_driver(self, u, *_):
        u.mem_write(u.reg_read(R0 + 1), self.dial_sample)
        self.skip(u)

    def poll(self, ms):
        self.call(0x337A0, ms)
        self.call(0x337F4)

    def advance(self):
        self.poll(45)

    def input(self, key, x, y, x2, y2):
        if key in TOUCH:
            self.gesture(key, x, y, x2, y2)
        else:
            down = key in ("press", "long_press")
            delta = 0 if down else WHEEL.index(key) - 1
            self.dial_sample = struct.pack("<12xhBB", delta, down, 0)
            self.poll(45)
            if key == "long_press":
                self.poll(900)
            self.dial_sample = bytes(16)
            self.poll(45)
        self.advance()
