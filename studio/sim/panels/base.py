"""Firmware display boundaries. There is no device-independent UI renderer."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import struct
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from PIL import Image
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_R0 as R0,
    UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2, UC_ARM_REG_SP as SP,
)

from ..firmware_store import REPO_ROOT

F, R, STOP = 0x08000000, 0x20000000, 0x09000000
WHEEL = ("left", "press", "right")
TOUCH = ("tap", "hold", "swipe")


@cache
def resource(path):
    # Paths are compile-time constants. Each family has its own 'targets.py'.
    file = Path(REPO_ROOT, "devices", path)
    spec = importlib.util.spec_from_file_location("_lf_" + path.replace("/", "_"), file)
    if not spec or not spec.loader:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class Frame:
    width: int
    height: int
    format: str
    data: bytes

    @property
    def digest(self):
        return hashlib.sha256(self.data).hexdigest()

    def image(self):
        w, h, raw = self.width, self.height, self.data
        if self.format == "RGB565":
            if len(raw) != 2 * w * h:
                raise ValueError("RGB565 帧长度不符")
            return Image.frombytes("RGB", (w, h), raw, "raw", "BGR;16")
        if len(raw) * 8 != w * h:
            raise ValueError("LCD 缓冲区长度不符")
        if self.format == "COM4":
            # Two columns per byte, COM0..3 in the high then low nibble.
            bits = (raw[x // 2] & (0x80 >> (y + 4 * (x % 2))) for y in range(h) for x in range(w))
        elif self.format == "PAGE":
            # Vertical pages of eight pixels, bit 0 is the top row.
            bits = (raw[y // 8 * w + x] & (1 << (y % 8)) for y in range(h) for x in range(w))
        elif self.format == "PAGE_MSB":
            bits = (raw[y // 8 * w + x] & (128 >> (y % 8)) for y in range(h) for x in range(w))
        elif self.format == "PAGE_UP":
            bits = (raw[(h - 1 - y) // 8 * w + x] & (128 >> (y % 8)) for y in range(h) for x in range(w))
        elif self.format == "PAGE_180":
            bits = (raw[(h - 1 - y) // 8 * w + w - 1 - x] & (128 >> (y % 8))
                    for y in range(h) for x in range(w))
        elif self.format == "ROW":
            return Image.frombytes("1", (w, h), raw)
        else:
            raise ValueError("未知的显示缓冲区格式")
        return Image.frombytes("L", (w, h), bytes(255 if bit else 0 for bit in bits))

    def png(self):
        stream = io.BytesIO()
        self.image().save(stream, format="PNG", compress_level=3)
        return stream.getvalue()


class Panel:
    controls = ()
    source = ""
    scope = "显示与输入任务"

    def __init__(self, node):
        self.node = node
        self.device = node.device_id
        self.mod = node.store.get_module(self.device)
        self.stock = node.firmware_mode == "original"
        self.packets = []
        self.frame = None
        self.revision = 0
        self.link_binding = None
        self.mode_request = False

    def capture(self):
        raise NotImplementedError

    def advance(self):
        """Advance one display timer when the board has an animation loop."""

    def synchronize(self, fields):
        """Apply externally changed registers without discarding an open menu."""

    def input(self, key, x, y, x2, y2):
        raise ValueError("该设备没有此输入")

    def apply(self, event=None):
        if event:
            key = event.get("key")
            if key not in self.controls:
                raise ValueError("该设备没有此输入")
            x, y = event.get("x"), event.get("y")
            x2, y2 = event.get("x2", x), event.get("y2", y)
            if key in TOUCH:
                if not self.frame:
                    raise ValueError("请先加载屏幕")
                for n, bound in ((x, self.frame.width), (y, self.frame.height),
                                 (x2, self.frame.width), (y2, self.frame.height)):
                    if type(n) is not int or not 0 <= n < bound:
                        raise ValueError("触摸坐标超出屏幕")
            self.input(key, x, y, x2, y2)
            if self.link_binding:
                from .radio import consume
                consume(self)
        elif self.frame:
            self.advance()
        current = self.capture()
        if not self.frame and not any(current.data):
            raise RuntimeError("尚未捕获到点亮的显示像素")
        if current != self.frame:
            self.frame = current
            self.revision += 1
        return self.frame

    def describe(self):
        f = self.frame
        return dict(width=f.width, height=f.height, source=self.source, format=f.format, scope=self.scope,
                    pixelHash=f.digest, revision=self.revision, controls=list(self.controls))

    def close(self):
        self.node = None
        self.adc = None
        self.radio_read = self.radio_write = self.link_binding = None


class ArmPanel(Panel):
    """A Cortex-M execution context. Only the board adapters select entry points."""

    def __init__(self, node, payload):
        super().__init__(node)
        self.base = self.mod.DEVICE["base"]
        self.uc = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for addr, size in ((F, 0x200000), (R, 0xC0000), (0x10000000, 0x20000),
                           (0x40000000, 0x40000), (0x48000000, 0x20000), (0x50000000, 0x10000),
                           (0x1FFF7000, 0x1000), (0xE000E000, 0x2000), (STOP, 0x1000)):
            u.mem_map(addr, size)
        u.mem_write(self.base, payload)
        self.sp = self.read(self.base, 4)
        self._hooks = []

    def close(self):
        for h in self._hooks:
            self.uc.hook_del(h)
        self._hooks.clear()
        self.uc = None
        super().close()

    def read(self, address, size=1):
        return int.from_bytes(self.uc.mem_read(address, size), "little")

    def word(self, address):
        return self.read(address, 4)

    def write(self, address, value, size=1):
        self.uc.mem_write(address, value.to_bytes(size, "little") if isinstance(value, int) else bytes(value))

    def call(self, pc, *args, end=STOP, count=24_000_000):
        u = self.uc
        u.reg_write(SP, self.sp)
        u.reg_write(LR, STOP | 1)
        for i in range(4):
            u.reg_write(R0 + i, args[i] & 0xFFFFFFFF if i < len(args) else 0)
        end = F | end if end < F else end
        u.emu_start(F | pc | 1, end, count=count)
        if u.reg_read(PC) != end:
            raise RuntimeError(f"屏幕例程 {pc:#x} 停在 {u.reg_read(PC):#x}")
        return u.reg_read(R0)

    def hook(self, address, handler=None):
        if address:
            address = (F | address) & ~1
            self._hooks.append(self.uc.hook_add(UC_HOOK_CODE, handler or self.skip,
                                                 begin=address, end=address))

    @staticmethod
    def skip(u, *_):
        u.reg_write(PC, u.reg_read(LR))


class LVGL(ArmPanel):
    """Collect every transfer before LVGL reuses its draw buffer, including dirty tiles."""
    source = "LVGL · RGB565"
    controls = TOUCH

    def display(self, display, *, wide=False):
        self.coords = "<4i" if wide else "<4h"
        self.refresh = self.word(display + 4)
        self.redraw = self.word(self.refresh + 8)
        driver = self.word(display)
        self.width, self.height = struct.unpack_from(self.coords, self.uc.mem_read(driver, 16))[:2]
        if not 0 < self.width <= 1000 or not 0 < self.height <= 1000:
            raise RuntimeError("无法识别 LCD 分辨率")
        self.fb = bytearray(self.width * self.height * 2)
        self.transfers = 0

        def flush(u, *_):
            x, y, right, bottom = struct.unpack(self.coords, u.mem_read(u.reg_read(R1), struct.calcsize(self.coords)))
            if not (0 <= x <= right < self.width and 0 <= y <= bottom < self.height):
                raise RuntimeError("LCD 传输区域超界")
            stride = (right - x + 1) * 2
            data = u.mem_read(u.reg_read(R2), stride * (bottom - y + 1))
            for line in range(y, bottom + 1):
                offset = (line * self.width + x) * 2
                start = (line - y) * stride
                self.fb[offset:offset + stride] = data[start:start + stride]
            self.transfers += 1
            self.write(self.word(u.reg_read(R0) + (24 if wide else 12)) + 16, 0)
            self.skip(u)

        self.hook(self.word(driver + (32 if wide else 20)), flush)

    def capture(self):
        self.call(self.redraw, self.refresh, count=50_000_000)
        return Frame(self.width, self.height, "RGB565", bytes(self.fb))

    def touch_driver(self, u, *_):
        u.mem_write(u.reg_read(R1), getattr(self, "sample", bytes(16)))
        self.skip(u)

    def pointer(self, x, y, state, ms=40):
        self.sample = struct.pack("<hh10xBB", x, y, state, 0)
        self.poll(ms)

    def gesture(self, key, x, y, x2, y2):
        self.pointer(x, y, 0)
        self.pointer(x, y, 1)
        if key == "swipe":
            for i in range(1, 9):
                self.pointer(x + (x2 - x) * i // 8, y + (y2 - y) * i // 8, 1, 25)
        else:
            self.pointer(x, y, 1, 850 if key == "hold" else 40)
            x2, y2 = x, y
        self.pointer(x2, y2, 0)
        for dt in (80, 180, 220):
            self.pointer(x2, y2, 0, dt)

    def input(self, key, x, y, x2, y2):
        self.gesture(key, x, y, x2, y2)
