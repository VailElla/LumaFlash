"""Stable ADC input replay for the button remotes. No capacity estimate."""

from dataclasses import dataclass

import feature_catalog as catalog
from families import button_power


def available(node):
    return node.firmware_mode == "patched" and node.device_id in catalog.BATTERY_BARS | catalog.X1T


@dataclass
class Indicator:
    warning: bool = False
    periods: int = 0

    def sample(self, node, params):
        if not available(node):
            raise ValueError("当前构建未提供按键机型电量显示")
        raw, repeats = params.get("adc"), params.get("periods", 1)
        if type(raw) is not int or not 0 <= raw <= 4095:
            raise ValueError("ADC 读数须为 0–4095 的整数")
        if type(repeats) is not int or not 1 <= repeats <= 65535:
            raise ValueError("采样周期数须为 1–65535 的整数")
        did = node.device_id
        bars = None
        if did in catalog.BATTERY_BARS:
            bars = sum(raw >= edge for edge in button_power.thresholds(did))
            self.warning = bars == 0
        else:
            # Each period runs four equal converter samples. F/O debounce
            # both directions, C/N/S clear immediately at the rising edge.
            arm = did in ("x1tf", "x1to")
            low, high = (592, 632) if arm else (1925, 1925)
            if (raw >= high if self.warning else raw < low):
                self.periods += repeats
                if self.periods >= (1 if self.warning and not arm else 201):
                    self.warning = not self.warning
                    self.periods = 0
            else:
                self.periods = 0
        return {"bars": bars, "low_blink": self.warning, "pending_periods": self.periods}
