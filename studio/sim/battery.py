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
        did = node.device_id
        if "samples" in params:
            samples = params["samples"]
            if ("adc" in params or did not in catalog.X1T
                    or not isinstance(samples, list) or len(samples) != 4):
                raise ValueError("X1T 可用四次采样替代单一 ADC 读数")
        else:
            samples = [raw] * 4
        if any(type(v) is not int or not 0 <= v <= 4095 for v in samples):
            raise ValueError("ADC 读数须为 0–4095 的整数")
        if type(repeats) is not int or not 1 <= repeats <= 65535:
            raise ValueError("采样周期数须为 1–65535 的整数")
        bars = None
        monitor = {}
        if did in catalog.BATTERY_BARS:
            bars = sum(raw >= edge for edge in button_power.thresholds(did))
            self.warning = bars == 0
        else:
            # Use the two middle readings after offset correction. F/O
            # debounce both edges. C/N/S clear immediately on recovery.
            arm = did in ("x1tf", "x1to")
            x, y = sorted(samples)[1:3]
            code = (x + y) >> 3 if arm else max(0, x-165) + max(0, y-165)
            low, high = (148, 158) if arm else (3520, 3520)
            monitor = {"monitor_code": code, "monitor_display": f"{code:04d}",
                       "low_threshold": low, "recovery_threshold": high}
            if (code >= high if self.warning else code < low):
                self.periods += repeats
                if self.periods >= (1 if self.warning and not arm else 201):
                    self.warning = not self.warning
                    self.periods = 0
            else:
                self.periods = 0
        return {"bars": bars, "low_blink": self.warning, "pending_periods": self.periods, **monitor}
