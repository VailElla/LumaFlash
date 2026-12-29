"""Execute the AVR display routines using the same SRAM as the physical key task."""
from __future__ import annotations

from families.g1_fri import AvrEmu
from families import avr_mode
from .. import protocol
from .base import Panel, Frame, WHEEL
from .sites import X1T

# Boot settings, radio handoff, board wait calls for C/N/S XMEGA.
BOOT = {
    "x1tc": (0x5712, 0xA6CA, (0xFC8, 0x9B56, 0x10D6, 0x10AA)),
    "x1tn": (0x6550, 0xB4F2, (0xBCC, 0xAF24, 0xA350, 0x181A, 0xD0E, 0xCE2, 0xB71C)),
    "x1ts": (0x3F58, 0x7D00, (0xB14, 0x7468, 0x76BA, 0x768A, 0x7416)),
}


class AVR(Panel):
    controls = WHEEL
    source = "AVR · 段码 RAM"
    scope = "C.Fn · 拨轮与编辑锁存"

    def __init__(self, node, payload):
        super().__init__(node)
        self.spec = s = self.mod.SPEC
        self.eeprom = {}
        self.cpu = cpu = AvrEmu(payload)
        self.ram = cpu.sram
        self.width, self.height, self.format = 40, 4, "COM4"
        self.ext = e = s.get("flash_ext") or s.get("x1t_ext") or s.get("x1r_ext")
        power = s.get("power_spec")
        cpu.load_data_section(power["df"] if power else e["df"])
        if "ee_rd_fn" in e:
            cpu.stubs[e["ee_rd_fn"]] = self.read_nv
            cpu.stubs[e["ee_wr_fn"]] = self.write_nv
        if self.device in X1T:
            self.scope = "C.Fn · 按键任务"
            if not self.stock:
                self.controls = (*WHEEL, "battery")
            start, self.enter, self.right, self.left, _, self.edit, self.render, self.blink, _ = X1T[self.device]
            self.fb = e["lcd_buf"]
            load, radio, waits = BOOT[self.device]
            for pc in (*waits, radio):
                cpu.stubs[pc] = lambda _: None
            self.call(load)
            self.call(start)
        elif "x1r_ext" in s:
            self.scope = "组别按键"
            self.controls = ("left", "right")
            if not self.stock:
                self.controls += ("ttl_receive",)
                self.ram[avr_mode.RELAY_RX] = avr_mode.STANDARD if node.ttl_receive == "standard" else 0
                cpu.stubs[s["eep_write_fn"]] = self.write_nv
                cpu.stubs[s["bl_on_fn"]] = lambda _: None
            self.fb = e["lcd_buf"]
            self.ram[e["gr_addr"]] = protocol.GROUP_NAMES.index(node.group)
            self.render = e["draw_gr_fn"]
        else:
            self.source = "AVR · C.Fn LCD"
            self.width, self.height, self.format = ((128, 64, "PAGE_180") if self.device in ("ad600", "ad600m")
                                                    else (160, 96, "PAGE_180"))
            self.fb = power["fb_addr"]
            self.render = e["cfn_disp_entry"]
            # The native comparison at up_wrap follows LDS, INC. The edit
            # flag is the LDS preceding the selector branch in both builds.
            pc = e["cfn_up_wrap"]
            self.right = pc - 6
            self.left = e["cfn_dn_wrap"] - 8
            self.edit = int.from_bytes(payload[pc - 12:pc - 10], "little")
        self.ram[s["id_addr"]] = node.rf_id
        if not self.stock:
            self.ram[s["flag_addr"]] = int(node.key_enabled) + int(node.is_anti_replay_active())

    def read_nv(self, cpu):
        cpu.regs[24] = self.eeprom.get((cpu.regs[24], cpu.regs[22]), 255)

    def synchronize(self, fields):
        if "x1r_ext" in self.spec:
            self.ram[self.ext["gr_addr"]] = protocol.GROUP_NAMES.index(self.node.group)
            if not self.stock:
                self.ram[avr_mode.RELAY_RX] = avr_mode.STANDARD if self.node.ttl_receive == "standard" else 0
        self.ram[self.spec["id_addr"]] = self.node.rf_id
        if not self.stock:
            self.ram[self.spec["flag_addr"]] = int(self.node.key_enabled) + int(self.node.is_anti_replay_active())

    def write_nv(self, cpu):
        self.eeprom[cpu.regs[24], cpu.regs[22]] = cpu.regs[20]

    def call(self, pc, end=0xFFFFFE):
        if not self.cpu.run(pc, max_insns=180000, sentinel=end):
            raise RuntimeError(f"AVR 显示例程 {pc:#x} 停在 {self.cpu.pc:#x} ({self.cpu.stop_reason})")

    def input(self, key, *_):
        e, s, ram = self.ext, self.spec, self.ram
        if key == "battery":
            if ram[self.edit]:
                self.input("press")
            for _ in range(64):
                if not ram[e["cfn_sel_ram"]]:
                    self.input("left")
                    if self.link_binding:
                        self.input("left")
                    self.input("press")
                    return
                self.input("right")
            raise RuntimeError("固件没有进入电池页")
        before = ram[s["flag_addr"]]
        if "x1r_ext" in s:
            if key == "ttl_receive" and not self.stock:
                self.cpu.regs[28] = 6
                self.call(s["btn_disp"], s["btn_exit"])
                standard = ram[avr_mode.RELAY_RX] == avr_mode.STANDARD
                self.node.configure({"ttl_receive": "standard" if standard else "auto"})
                return
            self.cpu.regs[24] = 1
            self.call(e["gr_dn_entry" if key == "left" else "gr_up_entry"])
            self.node.configure({"group": protocol.GROUP_NAMES[ram[e["gr_addr"]]]})
        elif self.device in X1T:
            self.cpu.regs[24] = 1
            self.call({"left": self.left, "right": self.right, "press": self.enter}[key])
        elif key == "press":
            ram[self.edit] ^= 1
        elif ram[self.edit]:
            name = "cfn_val_up" if key == "right" else "cfn_val_dn"
            self.call(e[name], e[name + "_exit"])
        else:
            self.call(self.left if key == "left" else self.right)
        value = ram[s["flag_addr"]]
        if not self.stock and value != before and value <= 2:
            self.node.configure({"key_enabled": value != 0, "anti_replay": value == 2})

    def capture(self):
        size = self.width * self.height // 8
        self.ram[self.fb:self.fb + size] = bytes(size)
        if self.device in X1T:
            self.ram[self.blink] = 1
        self.call(self.render)
        return Frame(self.width, self.height, self.format, bytes(self.ram[self.fb:self.fb + size]))

    def describe(self):
        return {**super().describe(), "address": hex(self.fb)}

    def close(self):
        self.cpu.stubs.clear()
        self.cpu = self.ram = None
        super().close()
