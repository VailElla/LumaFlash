"""TouchGFX on the five X3 Pro boards, including application transitions."""
from __future__ import annotations

from unicorn import UC_HOOK_CODE

import x3pro_native_ttl as ttl
from families import x3pro_panel
from families.x3pro_family import AR_ON_FLAG_RAM, PAGE_ID_RAM, _effective_flag_ram, _detect_touch_ui
from .. import protocol
from .base import Frame, Panel, TOUCH, WHEEL, R0, R1, R2, PC, LR, resource


class X3Pro(Panel):
    source = "TouchGFX · RGB565"
    scope = "TouchGFX 页面与输入回调"
    controls = (*TOUCH, *WHEEL, "settings", "home")

    def __init__(self, node, payload):
        super().__init__(node)
        board = resource("x3pros/group_controls/board.py")
        spec = self.mod.SPEC
        # X3 Pro N's two registered images differ at the trailing shoe controller.
        if self.device == "x3pron" and len(payload) == 1938720:
            payload = payload.ljust(spec.image_size, b"\xff")
        self.key_address = _effective_flag_ram(spec, not self.stock and _detect_touch_ui(spec, payload))
        # Only an identified, installed STEP control grants this bridge.
        self.ttl_step = not self.stock and (x3pro_panel.has_step_ttl(spec, payload)
                                           or x3pro_panel.has_legacy_ttl(spec, payload))
        owner = self

        class Display(board.Board):
            def call(self, entry, *args, **kwargs):
                if entry == self.hw.model_ctor:
                    owner._install(self)
                return super().call(entry, *args, **kwargs)

        self.board = Display(payload, device=self.device, focus=0,
                             power=min(130, 90 - node.min_power_tenths))
        self._settle(16)
        self.synchronize({"ttl_protocol"})

    def _install(self, board):
        # The application calls a fixed-slot TouchGFX heap during transitions.
        # Only the two allocator methods are hardware substitutes. The callback
        # selected by the view owns construction, activation, teardown and draw.
        b = board
        s = b.spec
        arena = 0x20220000
        table = arena + 0x80
        b.write(b.APP + 0x13C, b.PRESENTER)
        b.write(b.APP + 0x154, arena)
        slots = ((b.PRESENTER, 0x800), (b.VIEW, 0x18000), (arena + 0x1000, 0x1000))
        for i, (address, size) in enumerate(slots, 1):
            obj = arena + 16 * i
            b.write(arena + 4 * i, obj)
            b.write(obj, table)
            b.write(obj + 4, size)
            b.write(obj + 8, address)
        for i, code in enumerate((b"\x40\x68", b"\x80\x68")):
            stub = 0x09000100 + 4 * i
            b.write(table + 0x20 + i * 4, stub | 1)
            b.cpu.mem_write(stub, code + b"\x70\x47")  # return capacity or slot pointer

        def peripheral(u, pc, *_):
            if pc == s.write_reg:
                reg, address, length = (u.reg_read(i) for i in (R0, R1, R2))
                if reg == 0x7F and 0 < length <= 64:
                    self.packets.append(bytes(u.mem_read(address, length)).hex())
            elif pc == s.radio_wake:
                b.write(s.busy_flag, 1, 1)
            elif pc == s.gpio_read:
                u.reg_write(R0, 1)
            u.reg_write(PC, u.reg_read(LR))

        # A STEP edit sends to the physically absent shoe controller. Keep
        # executing the UI callback and its state changes, not the SPI peripheral.
        shoe = ttl.get_spec(self.device, source_sha=s.sha256).hs_master_tx_fn if self.ttl_step else 0
        for site in (s.write_reg, s.strobe, s.radio_wake, s.gpio_read, s.gpio_write,
                     s.delay_us, s.extras.delay_us_tim, shoe):
            if site:
                b.cpu.hook_add(UC_HOOK_CODE, peripheral, begin=site, end=site)
        self._seed(b)

    def _seed(self, b):
        s = b.spec
        b.write(s.settings, self.node.channel - 1, 1)
        b.write(s.settings + 1, self.node.rf_id, 1)
        if not self.stock:
            b.write(self.key_address, int(self.node.key_enabled), 1)
            b.write(AR_ON_FLAG_RAM, int(self.node.anti_replay), 1)
        for i, group in enumerate(protocol.GROUP_NAMES):
            row = self.node.groups_state[group]
            flags = (0x80 if group in self.node.selected_groups else 0) | (0x40 if row["mode"] != "OFF" else 0)
            b.set_group(i, (int(row["mode"] == "TTL"), protocol.encode_power_byte(row["power_tenths"]),
                            round(30 + row["ttl_comp"] * 10), flags, self.node.led_dim,
                            0, row["zoom"] or 50, 1, self.node.led_cct // 100, 56))

    def synchronize(self, fields):
        if self.ttl_step and "ttl_protocol" in fields:
            self.board.write(ttl.TTL_PROTO_RAM, int(self.node.ttl_protocol == "linear"), 1)
        if fields & {"key_enabled", "anti_replay", "channel", "rf_id", "groups_state", "selected_groups",
                     "led_dim", "led_cct"}:
            b = self.board
            self._seed(b)
            if b.read(PAGE_ID_RAM) == 0:
                b.call(b.spec.extras.goto_s1_west, b.APP)
                self._settle(24)

    def _settle(self, ticks):
        b = self.board
        b.tick(ticks)
        for _ in range(4):
            pending = b.read(b.APP + 0x140, 4)
            if not pending:
                return
            if pending != b.APP + 0x144 or b.read(pending + 4, 4) != b.APP:
                raise RuntimeError("页面切换回调不匹配")
            callback = b.read(pending + 8, 4)
            if not b.spec.base < callback < b.spec.base + b.spec.image_size or not callback & 1:
                raise RuntimeError("页面切换地址无效")
            b.write(b.APP + 0x140, 0)
            b.call(callback, b.APP, count=10_000_000)
            b.tick(36)
        raise RuntimeError("页面切换未结束")

    def _state(self):
        b = self.board
        return (b.read(b.spec.settings) + 1, b.read(b.spec.settings + 1),
                b.read(self.key_address), b.read(AR_ON_FLAG_RAM),
                [b.group(i) for i in range(16)],
                b.read(ttl.TTL_PROTO_RAM) if self.ttl_step else None)

    def _publish(self, old):
        channel, ident, key, ar, groups, tx_protocol = self._state()
        changes = {}
        if (channel, ident) != old[:2] and channel <= 32 and ident <= 99:
            changes.update(channel=channel, rf_id=ident)
        if not self.stock and (key, ar) != old[2:4]:
            changes.update(key_enabled=bool(key), anti_replay=bool(ar))
        if tx_protocol in (0, 1) and old[5] != tx_protocol:
            changes["ttl_protocol"] = "linear" if tx_protocol else "standard"
        if changes:
            self.node.configure(changes)
        for name, a, b in zip(protocol.GROUP_NAMES, old[4], groups):
            if a == b:
                continue
            row = self.node.groups_state[name]
            mode = "OFF" if not b[3] & 0x40 else "TTL" if b[0] else "M"
            row.update(mode=mode, ttl_comp=(b[2] - 30) / 10, zoom=b[6])
            if b[1] <= 130 or b[1] == 254:
                level = protocol.decode_power_byte(b[1])
                row.update(power_tenths=level, power=protocol.format_power(level))
            if a[3] & 0x80 != b[3] & 0x80:
                self.node.selected_groups = [g for i, g in enumerate(protocol.GROUP_NAMES) if groups[i][3] & 0x80]
        self.node._sync_active_trigger_mirror()

    def input(self, key, x, y, x2, y2):
        b = self.board
        old = self._state()
        if key == "swipe":
            b.swipe(x, y, x2 - x, y2 - y, ticks=True)
        elif key in ("tap", "hold"):
            b.tap(x, y, 42 if key == "hold" else 10)
        elif key in WHEEL:
            b.wheel(WHEEL.index(key) - 1)
        elif key == "settings":
            b.call(b.spec.extras.goto_sv_west, b.APP)
        elif key == "home":
            b.call(b.spec.extras.goto_s1_west, b.APP)
        self._settle(48 if key == "swipe" else 24)
        self._publish(old)

    def advance(self):
        self._settle(4)

    def capture(self):
        b = self.board
        b.damage()
        b.draw()
        return Frame(480, 640, "RGB565", b.pixels())

    def describe(self):
        return {**super().describe(), "address": hex(self.board.FB),
                "page": self.board.read(PAGE_ID_RAM), "focus": self.board.read(self.board.FOCUS)}

    def close(self):
        self.board = None
        super().close()
