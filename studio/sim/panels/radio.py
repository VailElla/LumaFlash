"""Read committed edits at the display task's foreground-radio handoff.

The panel CPU has no antenna. It only drives the queue in the loaded image.
The node owns the virtual clock, replay windows and radio traffic. Consuming
a queued edit here keeps refresh, profile loads and RX updates silent.
"""

from __future__ import annotations

from dataclasses import dataclass

import feature_catalog as catalog
from families import (
    avr_controls,
    avr_mode,
    mode_host,
    mode_pro,
    mode_radio,
    mode_rotary,
    mode_segment,
    mode_x3,
    x1t_avr,
    x1t_panel,
    xpro_panel,
)


@dataclass(frozen=True)
class Binding:
    setting: int
    queue: int
    mask: int = 255
    on: int = 1
    off: int = 0

    def enabled(self, value):
        if self.queue == mode_x3.PRO_STATE:
            return value in (0x77, 0x88)
        return value & self.mask == self.on

    def encode(self, value, enabled):
        if self.queue == mode_x3.PRO_STATE:
            # OD and LINK share a checked byte. Retain the existing OD selection.
            return (0x4B if value in (0x4B, 0x77) else 0xB4) ^ (0x3C if enabled else 0)
        return (value & ~self.mask) | (self.on if enabled else self.off)


def registers(panel):
    d, spec = panel.device, getattr(panel, "spec", None)
    if d in catalog.X3_PRO:
        return Binding(0x20000E13, mode_x3.PRO_STATE)
    if d in catalog.X3:
        return Binding(spec.save_shadow_ram + 0x55, mode_x3.STATE, 0xFE, 0xB4)
    if d in catalog.X2T | catalog.XPRO_II:
        base = spec.x2t_ram_base if d in catalog.X2T else 0x20000000
        return Binding(base + 0x3001, base + 0x3400, 16, 16)
    if d in catalog.XPRO:
        return Binding(xpro_panel.RAM, mode_pro.STATE, 16, 16)
    if d in ("x1tf", "x1to"):
        return Binding(x1t_panel.RAM, mode_rotary.Q, 16, 16)
    if d in catalog.AVR or d in avr_mode.X1T:
        state = x1t_avr.STATE[d] if d in avr_mode.X1T else avr_controls.settings(spec)
        return Binding(state, avr_mode.QUEUED, avr_mode.ENABLE, avr_mode.ENABLE)
    if d in catalog.COMPACT:
        if d == "tt350p":
            return Binding(mode_segment.STATE + 84, mode_segment.STATE + 78)
        return Binding(0x08080000 + 96, mode_segment.STATE + 78, 255, 0xA6)
    if d in catalog.DOT or d == "v860iin_g3":
        return Binding(0x20001750 + 78, 0x20001750 + 79)
    if d in catalog.IT30:
        slot = mode_radio.IT_STATE
    elif d in catalog.X5:
        slot = mode_host.RAM
    elif d in catalog.V100 | catalog.V480:
        slot = spec.ext_sl.ext_sram + mode_radio.STATE
    else:
        raise ValueError(f"未登记发射端界面 {d}")
    return Binding(slot, slot + 1)


def connect(panel):
    node = panel.node
    if panel.stock or not node.build_caps["radio"].get("mode_link_tx"):
        return
    panel.link_binding = registers(panel)
    if panel.device in catalog.X3_PRO:
        panel.radio_read = panel.board.read
        panel.radio_write = lambda addr, value: panel.board.write(addr, value, 1)
    elif hasattr(panel, "ram"):
        panel.radio_read = panel.ram.__getitem__
        panel.radio_write = panel.ram.__setitem__
    else:
        panel.radio_read = panel.read
        panel.radio_write = panel.write
    seed(panel)


def seed(panel):
    r = panel.link_binding
    if not r:
        return
    n = panel.node
    panel.radio_write(r.setting, r.encode(panel.radio_read(r.setting), n.mode_link))
    panel.radio_write(r.queue, 0)
    if panel.device in catalog.DUAL:
        role = {"TX": 3, "RX": 4}.get(n.wireless_mode, 0)
        if panel.device in catalog.AVR:
            address = panel.ext["wireless_ram"]
        elif panel.device in catalog.V100 | catalog.V480:
            address = panel.spec.rf_cfg_base
        elif panel.device in catalog.IT30 | catalog.X5:
            address = panel.spec.rf_state_addr
        else:
            address = panel.cursor + 1
        panel.radio_write(address, role)


def consume(panel):
    r = panel.link_binding
    if not r:
        return
    n = panel.node
    queued = panel.radio_read(r.queue)
    panel.radio_write(r.queue, 0)
    if n.wireless_mode != "TX":
        return
    enabled = r.enabled(panel.radio_read(r.setting))
    if enabled != n.mode_link:
        n.configure({"mode_link": enabled})
    target = 1 + int(n.key_enabled) + int(n.is_anti_replay_active())
    if enabled and queued in (target, 255):
        panel.mode_request = True
