"""XR and XR S panel RAM. Color words arrive over the LCD's 8-bit port."""
from .base import R, R0, SP, ArmPanel, Frame, WHEEL


class XR(ArmPanel):
    source = "LCD · RGB565"
    controls = WHEEL
    width, height = 160, 80

    def __init__(self, node, payload):
        super().__init__(node, payload)
        self.spec = s = self.mod.SPEC
        self.fb = bytearray(self.width * self.height * 2)
        self.window = None
        if s.xr_is_xrs:
            self.menu, ready = R + 0xAD, R + 0xE5
            self.draw = 0x5794
            self.keys = (0x5EE0, 0x8808, 0x7D54)
            waits = (0x55F4, 0x9954, 0x96E4)
        else:
            self.menu, ready = R + 0xB7, R + 0xF1
            self.draw = 0x5868
            self.keys = (0x60C8, 0x8CDC, 0x8218)
            waits = (0x5660, 0xAA40, 0xA7E0)
        for pc in waits:
            self.hook(pc)
        self.write(ready, 0x7B)
        self.write(self.menu, 1)
        self.write(s.xr_ui_dirty_addr, 0x60)
        self.write(s.xr_fg_addr, 0xFFFF, 2)
        if not self.stock:
            self.write(s.flag_addr+1, int(node.ttl_receive == "standard"))
            self.write(s.flag_addr, int(node.key_enabled) + int(node.is_anti_replay_active()))
        self.hook(s.xr_lcd_win, self.select)
        self.hook(s.xr_lcd_wr16, self.transfer)
        for address in (s.xr_fill_rect, s.xr_fill_low):
            self.hook(address, self.fill)

    def select(self, u, *_):
        x, right, y, bottom = (u.reg_read(R0 + i) & 0xFFFF for i in range(4))
        self.window = x, right, bottom
        self.x, self.y, self.high = x, y, None
        self.skip(u)

    def transfer(self, u, *_):
        byte = u.reg_read(R0) & 255
        if self.high is None:
            self.high = byte
        else:
            x, right, bottom = self.window
            if self.x < self.width and self.y < self.height and self.y <= bottom:
                pos = 2 * (self.y * self.width + self.x)
                self.fb[pos] = byte
                self.fb[pos + 1] = self.high
            self.high = None
            self.x += 1
            if self.x > right:
                self.x = x
                self.y += 1
        self.skip(u)

    def fill(self, u, *_):
        # Bulk equivalent of setting a window and repeating the same 16-bit
        # bus value. Glyph lookup and rasterization remain inside the image.
        x, y, right, bottom = (u.reg_read(R0 + i) & 0xFFFF for i in range(4))
        color = bytes(u.mem_read(u.reg_read(SP), 2))
        row = color * max(0, min(self.width, right + 1) - x)
        if row:
            for j in range(y, min(self.height, bottom + 1)):
                pos = 2 * (j * self.width + x)
                self.fb[pos:pos + len(row)] = row
        self.skip(u)

    def input(self, key, *_):
        addr = self.spec.flag_addr
        before = self.read(addr)
        rx = self.read(addr+1)
        self.call(self.keys[WHEEL.index(key)])
        mode = self.read(addr)
        if not self.stock and rx != self.read(addr+1):
            self.node.configure({"ttl_receive": "standard" if self.read(addr+1) else "auto"})
        if not self.stock and mode != before and mode <= 2:
            self.node.configure({"key_enabled": bool(mode), "anti_replay": mode == 2})

    def synchronize(self, fields):
        if not self.stock:
            self.write(self.spec.flag_addr+1, int(self.node.ttl_receive == "standard"))
            self.write(self.spec.flag_addr, int(self.node.key_enabled) + int(self.node.is_anti_replay_active()))

    def capture(self):
        self.call(self.draw)
        return Frame(self.width, self.height, "RGB565", bytes(self.fb))
