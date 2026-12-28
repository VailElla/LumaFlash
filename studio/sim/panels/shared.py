"""AD100 / AD200 front panels on their existing booted Tier 1 machines."""
from __future__ import annotations

from unicorn import UcError
from unicorn.arm_const import UC_ARM_REG_PRIMASK, UC_ARM_REG_XPSR

from .. import protocol
from . import ScreenUnavailable
from .base import F, R, R0, PC, LR, SP, STOP, Frame, Panel


class SharedStrobe(Panel):
    source = "设备显存"
    scope = "开机 CPU · 显示与按键"
    controls = ("mode", "menu", "left", "press", "right")

    def __init__(self, node, payload):
        super().__init__(node)
        self.oled = self.device == "ad100"
        if self.oled:
            if not self.stock:
                self.scope = "开机 CPU · 手动功率左转使用模拟步进，其余输入与显示由固件执行"
            self.uc = node._emu._uc
            self.source = "OLED · SH1106"
            self.fb, self.size = R + 0x4CC, 1024
            self.open, self.mode, self.power, self.group = R + 0x179, R + 0x175, R + 0x19C, R + 0x17D
            self.display = 0xC2B8
            self.keys = dict(left=0x8A5C, right=0x4880, mode=0x983C, menu=0x4484, press=0xB6A0)
        else:
            self.uc = node._machine.uc
            self.source = "段码 RAM · HT1621B"
            self.fb, self.size = R + 0x408, 16
            self.open, self.mode, self.power, self.group = R + 0x162, R + 0x15D, R + 0x184, R + 0x166
            self.display = 0x9228
            self.keys = dict(left=0x45AC, right=0x8504, mode=0x9B7C, menu=0x4270, press=0xB90C)
            if not any(lo <= STOP <= hi for lo, hi, _ in self.uc.mem_regions()):
                self.uc.mem_map(STOP, 4096)
            self.put(R + 0x16A, 0)  # end version display
            self.put(R + 0x1D0, 1)  # head present
        if self.uc.mem_read(self.mod.DEVICE["base"], len(payload)) != payload:
            raise ScreenUnavailable("开机后的程序区与载入镜像不一致。")
        self.uc.mem_write(self.open, bytes(3))
        self.put(self.group - 1, 1)
        self._seed()

    def put(self, address, value):
        self.uc.mem_write(address, bytes([value]))

    def byte(self, address):
        return self.uc.mem_read(address, 1)[0]

    def _seed(self):
        n = self.node
        group = 1 + protocol.GROUP_NAMES.index(n.group)
        self.put(self.mod.CUR_CH_ADDR, n.channel - 1)
        self.put(self.group, min(group, 5))
        self.put(self.mod.EXT_GRP_ADDR, group)
        self.put(self.mode, {"TTL": 0, "M": 1, "MULTI": 2}.get(n.mode, 1))
        power = protocol.encode_power_byte(n.power_tenths)
        self.put(self.power + min(group, 5), 0 if power == 254 else power)
        if not self.stock:
            self.put(self.mod.OD11_FLAG_ADDR, int(power == 254))
            self.put(self.mod.KEY_FLAG_ADDR, int(n.key_enabled) + int(n.is_anti_replay_active()))
            self.put(self.mod.AR_STATE_BASE + 32, int(n.atk_alarm))

    def _call(self, offset):
        # Run one native foreground dispatch with the scheduler paused. RAM,
        # display controller, GPIO and radio belong to the same booted MCU.
        u = self.uc
        context = u.context_save()
        try:
            u.reg_write(UC_ARM_REG_PRIMASK, 1)
            u.reg_write(UC_ARM_REG_XPSR, 1 << 24)
            for i in range(4):
                u.reg_write(R0 + i, 0)
            u.reg_write(SP, R + 0x1F00)
            u.reg_write(LR, STOP | 1)
            u.emu_start(F | offset | 1, STOP, count=600_000)
            if u.reg_read(PC) != STOP:
                raise ScreenUnavailable(f"固件按键任务未返回 · PC {u.reg_read(PC):#010x}")
        except UcError as exc:
            raise ScreenUnavailable(f"固件执行停止 · PC {u.reg_read(PC):#010x} · {exc}") from exc
        finally:
            u.context_restore(context)

    def input(self, key, *_):
        # The enhanced AD100's foreground left turn in manual mode stops the
        # emulator at 0x08008adc. Avoid entering a failed CPU dispatch at all.
        # Use the existing bounded 0.1 EV action for this detent only. The
        # original panel, menu navigation and LCD capture remain native.
        if (self.oled and not self.stock and key == "left" and
                not self.byte(self.open) and self.byte(self.mode) & 3 == 1):
            self.node.perform_action("power_up", {"step": 1})
            self._seed()
            return
        before = self.byte(self.mod.KEY_FLAG_ADDR)
        self._call(self.keys[key])
        after = self.byte(self.mod.KEY_FLAG_ADDR)
        if not self.stock and before != after and after <= 2:
            self.node.configure({"key_enabled": bool(after), "anti_replay": after == 2})
            self.put(self.mod.KEY_FLAG_ADDR, after)
        if not self.byte(self.open):
            mode = self.byte(self.mode) & 3
            if mode < 3:
                self.node.mode = ("TTL", "M", "MULTI")[mode]
            power = self.byte(self.power + self.byte(self.group))
            if not self.stock and self.byte(self.mod.OD11_FLAG_ADDR):
                power = 254
            if power <= 130 or power == 254:
                self.node.power_tenths = protocol.decode_power_byte(power)

    def capture(self):
        if not self.oled:
            self.put(R + 0x11C, 9)  # next 10 ms timer edge
        self._call(self.display)
        data = bytes(self.uc.mem_read(self.fb, self.size))
        return Frame(128, 64, "PAGE_MSB", data) if self.oled else Frame(32, 4, "COM4", data)

    def advance(self):
        self._seed()

    def describe(self):
        return {**super().describe(), "address": hex(self.fb), "page": "C.Fn" if self.byte(self.open) else "home",
                "cursor": self.byte(self.open + 2), "editing": bool(self.byte(self.open + 1))}

    def close(self):
        self.uc = None
        super().close()
