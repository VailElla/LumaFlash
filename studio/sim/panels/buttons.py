"""Monochrome LCD and segmented display controllers.

The bitmap, cursor, digits and labels come from executing each image's drawing
routines. On boards with no keypad scanner in the mapped task, SET is injected
at the C.Fn edit latch. The dial handler and display task still run on the CPU.
"""
from __future__ import annotations

import hashlib

import feature_catalog as catalog
from families import mode_relay, g3_panel, segment_panel, strobe_segment, x2t_panel, xpro2_panel, xpro_panel
from .. import protocol
from . import sites
from .base import R, R0, WHEEL, ArmPanel, Frame


class ButtonPanel(ArmPanel):
    controls = WHEEL
    source = "C.Fn · LCD"
    scope = "C.Fn · 拨轮与编辑锁存"
    format = "PAGE"
    key_addr = None
    blink = None

    def __init__(self, node, payload):
        super().__init__(node, payload)
        self.spec = getattr(self.mod, "SPEC", None)
        self.start(payload)
        if not self.stock and self.device in catalog.BATTERY_BARS | catalog.X1T:
            self.controls = (*self.controls, "battery")
        if self.key_addr and not self.stock:
            self.write(self.key_addr, int(node.key_enabled) + int(node.is_anti_replay_active()))

    def describe(self):
        return {**super().describe(), "address": hex(self.fb), "cursor": self.read(self.cursor),
                "editing": bool(self.read(self.cursor - 1))}

    def capture(self):
        if self.blink:
            self.write(self.blink, 1)
        if self.format == "COM4":
            size = 16
        else:
            size = self.width * self.height // 8
        self.write(self.fb, bytes(size))
        self.draw()
        return Frame(self.width, self.height, self.format, bytes(self.uc.mem_read(self.fb, size)))

    def draw(self):
        self.call(self.render)

    def press(self, key):
        if key == "press":
            self.write(self.cursor - 1, int(not self.read(self.cursor - 1)))
        else:
            self.call(self.right if key == "right" else self.left)

    def input(self, key, *_):
        if key == "battery":
            if "menu" in self.controls and not self.read(self.cursor - 2):
                self.press("menu")
            if self.read(self.cursor - 1):
                self.press("press")
            # X1T wraps from Fn 00 to Ln, followed by the battery monitor.
            for _ in range(64):
                if self.read(self.cursor) == self.monitor:
                    if self.device in catalog.X1T:
                        self.press("left")
                        if self.link_binding:
                            self.press("left")
                        self.press("press")
                    return
                self.press("right")
            raise RuntimeError("固件没有进入电池页")
        before = self.read(self.key_addr) if self.key_addr else None
        self.press(key)
        if not self.stock and self.key_addr:
            after = self.read(self.key_addr)
            if before != after and after <= 2:
                self.node.configure({"key_enabled": after != 0, "anti_replay": after == 2})

    def synchronize(self, fields):
        if self.key_addr and not self.stock and fields & {"key_enabled", "anti_replay"}:
            self.write(self.key_addr, int(self.node.key_enabled) + int(self.node.is_anti_replay_active()))


class TtlButtonPanel(ButtonPanel):
    """Bridge the editable C.Fn flags to the separate simulated radio node."""
    # (menu role, node preference, flag, value when clear, value when set)
    ttl_fields = ()

    def __init__(self, node, payload):
        super().__init__(node, payload)
        self.ttl_bits = [(field, bit, off, on) for role, field, bit, off, on in self.ttl_fields
                         if not self.stock and node.build_caps["ttl_menu"].get(role, {}).get("enabled")]
        self.synchronize({field for field, *_ in self.ttl_bits})

    def synchronize(self, fields):
        super().synchronize(fields)
        for field, bit, _, on in self.ttl_bits:
            if field in fields:
                flags = self.read(self.ttl_addr)
                self.write(self.ttl_addr, flags | bit if getattr(self.node, field) == on else flags & ~bit)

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


class Strobe(ButtonPanel):
    width, height = 32, 4
    format = "COM4"
    source = "C.Fn · 段码 RAM"

    def start(self, payload):
        d = self.device
        board = strobe_segment.BOARDS[d]
        self.render, self.left, self.right, stubs, flag, slot, local, _, _ = sites.STROBE[d]
        self.fb = R + {"ad200": 0x408, "ad200a": 0x2E4, "ad200_v1": 0x2CC, "ad300": 0x430}[d]
        self.key_addr = R + flag
        self.cursor = R + board.index
        self.blink = R + board.blink
        self.write(R + local, 1)
        self.write(R + slot, 1)
        self.write(R + {"ad200": 0x165, "ad200a": 0x49, "ad200_v1": 0x7C, "ad300": 0x1E3}[d], 1)
        if board.eeprom:
            self.hook(board.eeprom)
            self.hook(board.eeprom + 12)
        self.write(self.cursor - 2, 1)
        for pc in stubs:
            self.hook(pc)


class Pocket(TtlButtonPanel):
    """TT350 and V350 COM4 controller with a separate C.Fn cursor and edit latch."""
    width, height, format = 32, 4, "COM4"
    source = "C.Fn · 段码 RAM"
    ttl_addr = segment_panel.RAM
    ttl_fields = (("tx", "ttl_protocol", 1, "standard", "linear"),
                  ("rx", "ttl_receive", 2, "auto", "standard"))

    def start(self, payload):
        p = self.mod._PANEL
        e = p.controls
        self.cursor = R + 0x14C if p.p else e.cfn_idx_addr
        self.blink = R + 0x119 if p.p else e.cfn_blink_addr + 1
        self.fb = e._SEG_BUF_ADDR if p.p else e.seg_buf
        self.key_addr = self.spec.key_flag_addr
        ops = p.sites(63)
        self.render = ops["render"] - 14
        self.write(self.cursor - 2, 1)
        # The complete event handler starts with the saved register frame.
        self.left, self.right = [
            self.base + payload.rfind(b"\xf8\xb5", site - self.base - 200, site - self.base)
            for site in (ops["dec"], ops["inc"])
        ]


class G3Speedlight(TtlButtonPanel):
    """V860II-N V2.0 C.Fn, using the same independent TTL bits as the firmware."""
    width, height, format = 160, 96, "PAGE_180"
    ttl_addr = g3_panel.RAM
    ttl_fields = (("tx", "ttl_protocol", 1, "standard", "linear"),
                  ("rx", "ttl_receive", 2, "auto", "standard"))

    def start(self, payload):
        s = self.spec
        self.render, self.fb, self.cursor = 0x3FF0, R + 0x7E4, R + 0x430
        h = s.cfn_handlers
        self.left, self.right, self.key_addr = h.dec_entry, h.inc_entry, s.key_flag_addr
        self.write(self.cursor - 2, 1)
        for addr in (*h.stubs, s.write_reg, s.write_cmd, s.delay_us):
            self.hook(addr)


class Speedlight(ButtonPanel):
    width, height, format = 168, 96, "PAGE_MSB"

    def start(self, payload):
        s = self.spec
        self.render, self.fb, self.key_addr = sites.SPEEDLIGHT[self.device]
        self.cursor = s["cfn_idx_ram"]
        self.left, self.right = s["dec_fn"], s["inc_fn"]
        self.write(s["cfn_open_ram"], 1)
        self.write(self.cursor + 1, 3)
        self.write(self.cursor - 2, 1)
        for addr in (*s["handler_stubs"], s["sync_fn"]):
            self.hook(addr)


class GroupPanel(ButtonPanel):
    """Both trigger families keep groups 0..9, A..F in parallel arrays."""
    order = "0123456789ABCDEF"
    scope = "主屏与 C.Fn · 按键任务"
    modes = ("TTL", "M", "OFF")

    def _seed_groups(self):
        rows = [self.node.groups_state[name] for name in self.order]
        self.write(self.cfg - 64, [self.modes.index(row["mode"]) if row["mode"] in self.modes else 1
                                   for row in rows])
        self.write(self.cfg - 48, [protocol.encode_power_byte(row["power_tenths"]) for row in rows])
        self.write(self.spec.id_addr - 1, [self.node.channel - 1, self.node.rf_id])

    def synchronize(self, fields):
        super().synchronize(fields)
        if fields & {"channel", "rf_id", "groups_state", "selected_groups"}:
            self._seed_groups()

    def input(self, key, *_):
        before = self.uc.mem_read(self.cfg - 64, 32)
        address = self.spec.id_addr - 1
        old_radio = self.uc.mem_read(address, 2)
        super().input(key)
        channel, ident = self.uc.mem_read(address, 2)
        if (channel, ident) != tuple(old_radio) and channel < 32 and ident <= 99:
            self.node.configure({"channel": channel + 1, "rf_id": ident})
        after = self.uc.mem_read(self.cfg - 64, 32)
        for index, name in enumerate(self.order):
            row = self.node.groups_state[name]
            mode, value = after[index], after[index + 16]
            if mode != before[index] and mode < len(self.modes):
                row["mode"] = self.modes[mode]
            if value != before[index + 16] and (value <= 130 or value == 254):
                level = protocol.decode_power_byte(value)
                row.update(power_tenths=level, power=protocol.format_power(level))
        self.node._sync_active_trigger_mirror()


class X2T(GroupPanel):
    width, height, format = 160, 64, "PAGE_UP"
    source = "LCD · 1 bpp"
    controls = (*WHEEL, "menu", "mode", *"ABCDE")

    def start(self, payload):
        s, d = self.spec, self.device
        self.fb, self.cursor, self.key_addr = s.x2t_fb_addr, s.x2t_cursor_addr, s.flag_addr
        self.monitor = s.x2t_cfn_orig_count + 3
        self.left, self.right, press, menu, self.refresh, _, *keys = sites.X2T[d]
        self.entries = x2t_panel.ENTRIES
        if getattr(self.node.store, "legacy_radio", False):
            # Linked addresses from the pinned 26.12.28.5 panel build.
            self.entries = dict(panel_mode=0x08019124, panel_main=0x080194A8, panel_menu=0x08019D90)
        elif not self.stock:
            # Match the compiled panel, independent of the release tags.
            start = x2t_panel.START - self.base
            # The first unified library includes L1–L4, but its panel
            # predates the four-byte relocation of the current entry points.
            if hashlib.sha256(payload[start:start + 8536]).hexdigest() == "b4fbbc8460fc2b235af587ed94e5b5e5676bf6509825794c881ccbbf752abb67":
                self.entries = dict(panel_mode=0x08019394, panel_main=0x08019718, panel_menu=0x0801A248)
            elif hashlib.sha256(payload[start:start + 6872]).hexdigest() == "f8cd8d4a8c3ebea8cc200a8848ad0e7992d4a926869d234ade14cceba20b086b":
                self.entries = dict(panel_mode=0x0801916C, panel_main=0x080194F0, panel_menu=0x08019DE8)
        mode = x2t_panel.MODE_KEYS[d][1] if self.stock else self.entries["panel_mode"]
        self.keys = dict(left=self.left, right=self.right, press=press, mode=mode, menu=menu,
                         **dict(zip("ABCDE", keys)))
        self.cfg = cfg = s.id_addr - 6
        self.write(s.x2t_state_base + 4, [10, 255, 10])
        self._seed_groups()
        self.write(cfg - 96, [20] * 16)
        self.write(cfg + 11, 3)
        if not self.stock:
            self.write(x2t_panel.state(s), [61, 0])

    def press(self, key):
        self.call(self.keys[key])
        self.call(self.refresh)

    def draw(self):
        menu = self.read(self.cursor - 2)
        if self.stock:
            self.call(self.spec.x2t_cfn_draw_fn if menu else x2t_panel.LAYOUTS[self.device][2])
        else:
            self.call(self.entries["panel_menu" if menu else "panel_main"])


class XProII(GroupPanel):
    width, height, format = 144, 144, "PAGE_UP"
    source = "LCD · 1 bpp"
    controls = (*WHEEL, "mode", "menu")

    def start(self, payload):
        s, d = self.spec, self.device
        self.fb, self.cursor, self.key_addr = s.xpro_fb_addr, s.xpro_cfn_cur_addr, s.flag_addr
        self.monitor = s.xpro_key_cur + 1
        self.right, self.left, mode, sender = sites.XPRO2[d]
        locations = xpro2_panel.SITES[d]
        self.keys = dict(left=self.left, right=self.right, press=locations[0][0] - 96, mode=mode)
        self.render = locations[-1][0] - 38
        health = {"xpro2c": 0x241, "xpro2f": 0x230, "xpro2l": 0x252,
                  "xpro2n": 0x223, "xpro2o": 0x222, "xpro2s": 0x227}
        self.write(R + health[d], 123)
        self.cfg = cfg = s.xpro_settings_base
        self._seed_groups()
        self.write(cfg - 112, [1] * 16 + [0] * 16 + [20] * 16)
        self.write(s.xpro_unpack_dsts[1], [24] * 16)
        self.write(cfg + 4, [3, 0, 1])
        self.write(s.xpro_dial_addr + 4, [10, 10, 10])
        if not self.stock:
            self.write(xpro2_panel.STATE, [0x73, 0])
        if d == "xpro2o":
            self.hook(0x115BA)
        if d == "xpro2n":
            self.hook(0x137B4)
        for addr in (sender, xpro2_panel.SHUTTER[d][0], s.xpro_cc_init_fn, s.xpro_rf_ch_fn, s.write_reg,
                     s.sync_fn, s.delay_us, s.strobe, s.xpro_wt_fifo_fn, s.xpro_wb_fn):
            self.hook(addr)

    def press(self, key):
        if key == "menu":
            self.write(self.cursor - 2, (int(not self.read(self.cursor - 2)), 0, 0))
        else:
            self.call(self.keys[key])


class XPro(TtlButtonPanel):
    ttl_addr = xpro_panel.RAM
    ttl_fields = (("tx", "ttl_protocol", xpro_panel.TX, "standard", "linear"),)
    width, height, format = 144, 144, "PAGE_UP"

    def start(self, payload):
        d = self.device
        self.render = xpro_panel.MODELS[d].menu
        self.monitor = 13 if d == "xpros" else 12
        if d == "xprop":
            self.fb, self.cursor = self.spec.xpro_fb_addr, self.spec.xpro_cfn_cur_addr
            self.key_addr = self.spec.flag_addr
            left, right = 0x08004788, 0x080098F0
        else:
            e = self.mod.XPRO_SPEC
            self.fb, self.cursor = e.fb_addr, e.cur_item_addr
            self.key_addr = self.spec.key_flag_addr
            left, right = e.kd_wrap_va, e.ku_wrap_va
        self.left, self.right = [
            self.base + payload.rfind(b"\xf8\xb5", at - self.base - 240, at - self.base)
            for at in (left, right)
        ]
        self.write(self.cursor - 2, 1)

    def draw(self):
        self.call(self.render, end=self.render + 4)


class StudioFlash(ButtonPanel):
    width, height, format = 240, 128, "PAGE_MSB"

    def start(self, payload):
        from families import studio_panel
        s = self.spec
        self.render, self.fb = {
            "ad400": (0x41B0, R + 0x4E8), "ad600pro": (0x4194, R + 0x394),
            "ad1200": (0x4184, R + 0x3F4), "ad600bm_g3": (0x3B5C, R + 0x378),
        }[self.device]
        self.key_addr = self.mod._KEY_FLAG_ADDR
        if self.device == "ad600bm_g3":
            self.cursor = self.mod._CFN_IDX_ADDR
            self.width, self.height, self.format = 128, 64, "PAGE_180"
        else:
            self.cursor = R + studio_panel.BOARDS[self.device].index
        if self.device == "ad600pro":
            self.left, self.right = 0x4F00, 0x99A0
            stubs = (0x3990, 0xCB64, 0xDCC8)
        else:
            h = s.cfn_handlers
            self.left, self.right, stubs = h.dec_entry, h.inc_entry, h.stubs
        for a in (*stubs, s.write_reg, s.write_cmd, s.delay_us):
            self.hook(a)
        self.write(self.cursor - 2, 1)


class X1T(ButtonPanel):
    width, height, format = 32, 4, "COM4"
    source = "C.Fn · 段码 RAM"
    scope = "C.Fn · 按键任务"
    monitor = 0

    def start(self, payload):
        e = self.mod.X1T_SPEC
        self.fb, self.render = e.lcd_fb_addr, e.cfn_disp_va
        self.cursor = e.cfn_cur_item_va
        self.left, self.right = e.kd_wrap_va - 0x90, e.ku_wrap_va - 0x8E
        self.enter = 0x86F4 if self.device == "x1tf" else 0x8BC4
        self.key_addr = self.spec.key_flag_addr
        self.write(self.cursor - 2, 1)
        delays = ((0x3740, 0xB3DC, 0xADB0, 0x36FC) if self.device == "x1tf" else
                  (0x3B74, 0xB140, 0xABA0, 0x3B30))
        for pc in delays:
            self.hook(pc)
        literal = e.cfn_disp_va + 54
        self.blink = self.word(((literal + 4) & ~3) + 4 * self.read(literal))

    def press(self, key):
        if key == "press":
            self.call(self.enter, 1)
        else:
            super().press(key)


class X1R(ButtonPanel):
    width, height, format = 20, 8, "PAGE"
    source = "LCD · 段码 RAM"
    scope = "组别与频道按键"
    controls = ("left", "right", "channel_down", "channel_up")

    def start(self, payload):
        s = self.spec
        self.fb = R + {"x1rc": 0x191, "x1rn": 0x1AD, "x1rs": 0x194}[self.device]
        if not self.stock:
            self.controls += ("ttl_receive",)
            self.write(s.flag_addr+1, mode_relay.STANDARD if self.node.ttl_receive == "standard" else 0)
            self.hook(s.ewrite, self.write_slot)
        self.cursor = s.x1r_gr_addr
        self.key_addr = s.flag_addr
        self.render = s.x1r_gr_draw_start - 0x1E
        self.left, self.right = s.x1r_gr_dec_wrap - 0x4C, s.x1r_gr_inc_wrap - 0x46
        for pc in (s.write_reg, s.strobe, s.delay_us):
            self.hook(pc)
        self.write(s.x1r_gr_addr, protocol.GROUP_NAMES.index(self.node.group))
        self.write(s.id_addr, self.node.rf_id)
        self.write(s.id_addr - 1, self.node.channel - 1)

    def write_slot(self, u, *_):
        self.write(0x08080000 + u.reg_read(R0), u.reg_read(R0+1))
        self.skip(u)

    def press(self, key):
        s = self.spec
        if key == "ttl_receive" and not self.stock:
            self.uc.reg_write(R0+4, 6)
            self.uc.reg_write(R0+5, 6)
            self.call(s.ch_pwr-0x4C, end=s.ch_pwr-0x46)
            standard = self.read(s.flag_addr+1) == mode_relay.STANDARD
            self.node.configure({"ttl_receive": "standard" if standard else "auto"})
            return
        self.call(self.right if key in ("right", "channel_up") else self.left, int(key in WHEEL))
        self.node.configure({"group": protocol.GROUP_NAMES[self.read(s.x1r_gr_addr)],
                             "channel": self.read(s.id_addr - 1) + 1})

    def synchronize(self, fields):
        super().synchronize(fields)
        if not self.stock:
            self.write(self.spec.flag_addr+1, mode_relay.STANDARD if self.node.ttl_receive == "standard" else 0)
        self.write(self.spec.x1r_gr_addr, protocol.GROUP_NAMES.index(self.node.group))
        self.write(self.spec.id_addr - 1, [self.node.channel - 1, self.node.rf_id])

    def draw(self):
        self.call(self.render - 0x30)
        self.call(self.render)
