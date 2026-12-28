"""Replay battery samples through the board's converter and firmware filters."""
from __future__ import annotations

import struct

from unicorn import UC_HOOK_MEM_READ

import feature_catalog as catalog
from .base import R, R0, R1, R2

# Filter task, DMA start, delay, DMA stop and the level byte. A zero start
# means that the firmware polls the ADC data register directly.
BARS = {
    "x2tc": (0x5914, 0xB498, 0x156F8, 0xB54C, 0xC0),
    "x2tc_v1": (0x383C, 0x8E6C, 0x11F08, 0x8F0C, 0x1C4),
    "x2tc_z01": (0x38C4, 0, 0x10DB2, 0, 0x200A0),
    "x2tf": (0x3AC0, 0x8C6C, 0xFCEC, 0x8D0C, 0x1C1),
    "x2tn": (0x3A24, 0x8A74, 0x10D20, 0x8B14, 0x1C4),
    "x2tn_z01": (0x3AA4, 0, 0xFD28, 0, 0x200A8),
    "x2to": (0x3B38, 0x8A00, 0xE5C0, 0x8AA0, 0x1BC),
    "x2tp": (0x39E4, 0x8918, 0xECDC, 0x89B8, 0x1BC),
    "x2ts": (0x3BA0, 0, 0xDE50, 0, 0x200A0),
    "x2ts_v1": (0x3B2C, 0x8E78, 0xF300, 0x8F18, 0x1BC),
    "xpro2c": (0x37B0, 0xBC3C, 0x14DE0, 0xBCDC, 0x1E5),
    "xpro2f": (0x3A68, 0xB84C, 0x13814, 0xB8EC, 0x1E6),
    "xpro2l": (0x3A48, 0xB764, 0x132F0, 0xB804, 0x1ED),
    "xpro2n": (0x39A0, 0xB83C, 0x136FE, 0xB8DC, 0x1E5),
    "xpro2o": (0x3B08, 0xB6C4, 0x12364, 0xB764, 0x1E6),
    "xpro2s": (0x3AE4, 0xBB08, 0x1312C, 0xBBA8, 0x1E5),
    "xproc": (0x347C, 0x7F38, 0xE544, 0x7FD8, 0x63),
    "xprof": (0x3744, 0x7808, 0xD518, 0x78A8, 0x5A),
    "xpron": (0x3618, 0x78E8, 0xCEF8, 0x7988, 0x52),
    "xproo": (0x3B88, 0x7B18, 0xD02C, 0x7BB8, 0x52),
    "xprop": (0x361C, 0x783C, 0xD34C, 0x78DC, 0x156),
    "xpros": (0x3740, 0x7928, 0xCFCC, 0x79C8, 0x54),
}

# As above, with a separate low-voltage hysteresis task before the flag.
WARNING = {
    "x1tf": (0x31F4, 0x62D4, 0xC504, 0x6374, 0x3770, 0xC0),
    "x1to": (0x3610, 0x66C4, 0xC3FC, 0x6764, 0x3BA4, 0xB4),
}

# AVR converter task and its warning byte.
SEGMENT = {
    "x1tc": (0x10E8, 0x237C),
    "x1tn": (0xD20, 0x2683),
    "x1ts": (0xD70, 0x21D2),
}


class Converter(bytearray):
    """XMEGA CH0 conversion-ready bit, result low byte and latched high byte."""
    position = 0
    samples = (0,) * 4

    def __getitem__(self, key):
        if key == 0x206:
            return 1
        if key == 0x210:
            self.value = self.samples[self.position % 4]
            self.position += 1
            return self.value & 255
        if key == 0x211:
            return self.value >> 8
        return super().__getitem__(key)


class ADC:
    def __init__(self, panel):
        self.panel = panel
        device = panel.device
        self.position = 0
        if device in SEGMENT:
            self.task, self.flag = SEGMENT[device]
            panel.cpu.sram = panel.ram = Converter(panel.ram)
            return
        if device in WARNING:
            self.task, start, delay, stop, self.check, self.flag = WARNING[device]
            panel.write(R + self.flag + 1, 0x7B)  # startup complete
        else:
            self.task, start, delay, stop, self.flag = BARS[device]
        panel.hook(delay)
        if start:
            panel.hook(start, self.dma)
            panel.hook(stop)
        else:
            for address in (0x40020C00, 0x40020C4C):
                panel._hooks.append(panel.uc.hook_add(UC_HOOK_MEM_READ, self.read, begin=address, end=address))

    def read(self, uc, access, address, *_):
        if address == 0x40020C00:
            value = 2
        else:
            value = self.samples[self.position % 4]
            self.position += 1
        uc.mem_write(address, struct.pack("<I", value))

    def dma(self, uc, *_):
        if uc.reg_read(R2) != 8:
            raise RuntimeError("电池 DMA 缓冲区长度不符")
        words = [0] * 8
        words[int(self.panel.device in catalog.XPRO)::2] = self.samples
        uc.mem_write(uc.reg_read(R1), struct.pack("<8I", *words))
        self.position += 4
        uc.reg_write(R0, 0)
        self.panel.skip(uc)

    def replay(self, params):
        p = self.panel
        self.samples = params.get("samples", [params.get("adc")] * 4)
        # The bar indicator integrates a stable input across 200 ticks.
        # X1T samples every period, and both debounce edges settle by 201.
        cycles = min(201, params.get("periods", 1))
        if p.device in SEGMENT:
            p.ram.samples = self.samples
            for _ in range(cycles):
                p.call(self.task)
            return dict(low_blink=bool(p.ram[self.flag]))
        if p.device in WARNING:
            for _ in range(cycles):
                p.call(self.task)
                p.call(self.check)
            return dict(low_blink=bool(p.read(R + self.flag)))
        for _ in range(200):
            p.call(self.task)
        level = p.read(R + self.flag)
        return dict(bars=level, low_blink=level == 0)
