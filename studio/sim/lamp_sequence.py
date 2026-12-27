"""Single-field head requests and explicit, volatile lamp programs."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field

import feature_catalog as catalog

from . import modeling, protocol as wire

HEAD = ("preview_head", "confirm_head", "cancel_head")
STEPS = ("store_light_step", "clear_light_step", "run_lights", "step_lights", "stop_lights")


def head_available(node):
    return (node.device_id in catalog.HEAD_EDITOR and node.wireless_mode == "TX"
            and (node.device_id not in catalog.AVR or node.mode != "MULTI")
            and (node.device_id not in catalog.MANUAL_DIAL or node.mode == "M")
            and node.firmware_mode == "patched")


def enabled(node):
    return (node.device_id in catalog.LAMP_STEPS and modeling.available(node)
            and node.build_caps["controls"].get("C08", {}).get("state") == "enabled")


def head_draft(node, params):
    draft = modeling.preview(node, params)
    group = draft["group"]
    if node.device_id in catalog.HEAD_ROWS:
        if group not in catalog.HEAD_ROWS[node.device_id]:
            raise ValueError("组号不在当前造型灯组页")
    elif node.panel_lamp_bank != 16 and group not in "ABCDEF"[:node.panel_lamp_bank]:
        raise ValueError("组号不在当前造型灯组页")
    if draft["field"] == "dim" and draft["value"] < 10:
        raise ValueError("造型灯亮度范围为 10–100")
    return draft


def transmit(node, draft, head=False):
    if node.meter.pending is not None:
        raise ValueError("拍摄准备中不能发送灯具设置")
    group, key = draft["group"], draft["field"]
    frames = []
    if head and key == "dim":
        mode = wire.encode_prop_frame(group, wire.PROP_LED_MODE, 0)
        frames.extend(node.build_tx_burst(mode, kind="prop"))
    frames.extend(node.build_tx_burst(bytes.fromhex(draft["payload_hex"]), kind="prop"))
    if not head:
        node.light_requests.setdefault(group, {})[key] = draft["value"]
    node.tx_count += len(frames)
    return frames


@dataclass
class Editor:
    head: dict | None = None
    zoom: dict = field(default_factory=dict)
    next_zoom: int = 0
    steps: list = field(default_factory=lambda: [None] * 4)
    current: int | None = None
    remaining: int = 0

    def stop(self):
        self.current = None
        self.remaining = 0

    def snapshot(self):
        return {"steps": deepcopy(self.steps), "playing": self.current is not None,
                "next_step": None if self.current is None else self.current + 1,
                "remaining": self.remaining}

    def edit(self, node, action, params):
        params = {k: v for k, v in params.items() if k not in ("action", "cmd")}
        if action in HEAD:
            if not head_available(node):
                raise ValueError("本机未提供设置页造型灯编辑")
            if action == "preview_head":
                if params.keys() != {"group", "field", "value"}:
                    raise ValueError("每次仅可编辑一个单组属性")
                self.head = head_draft(node, params)
            elif action == "cancel_head":
                self.head = None
            else:
                if self.head is None or params:
                    raise ValueError("请先编辑单个造型灯属性，确认时不再更改")
                frames = transmit(node, head_draft(node, self.head), head=True)
                self.head = None
                return frames
            return []
        if not enabled(node):
            raise ValueError("此设置页未启用独立灯具编程")
        if action == "stop_lights":
            self.stop()
            return []
        if action in ("store_light_step", "clear_light_step"):
            index = params.get("slot")
            if type(index) is not int or not 1 <= index <= 4:
                raise ValueError("请选择步骤 1–4")
            record = None
            if action == "store_light_step":
                gap = params.get("gap", 1)
                if type(gap) is not int or not 1 <= gap <= 99:
                    raise ValueError("间隔须为 1–99 个单位")
                if not node.light_draft or params.keys() - {"slot", "gap"}:
                    raise ValueError("请先预览本步的灯具设置")
                if node.light_draft.get("field") not in ("dim", "on", "cct"):
                    raise ValueError("步骤仅支持常亮灯开关、亮度或色温")
                record = dict(modeling.preview(node, node.light_draft), gap=gap)
            self.stop()
            self.steps[index - 1] = record
            return []
        if node.meter.pending is not None:
            raise ValueError("拍摄准备中不能播放灯具设置")
        if action == "run_lights":
            if params or not self.steps[0]:
                raise ValueError("播放须从第一步开始，且不带额外参数")
            if self.current is not None:
                self.stop()
                return []
            for i, step in enumerate(self.steps):
                if step is None:
                    if any(self.steps[i + 1:]):
                        raise ValueError("步骤需连续")
                    break
                modeling.preview(node, step)
            self.current = 0
            self.remaining = 0
            periods = 0
        elif action == "step_lights":
            periods = params.get("periods", 1)
            if type(periods) is not int or not 1 <= periods <= 65535:
                raise ValueError("前台周期数须为 1–65535 的整数")
        else:
            raise ValueError("未知灯具操作")
        frames = []
        while self.current is not None and periods >= self.remaining:
            periods -= self.remaining
            step = self.steps[self.current]
            frames.extend(transmit(node, step))
            self.current += 1
            if self.current == 4 or not self.steps[self.current]:
                self.stop()
                break
            self.remaining = step["gap"] * 100
        if self.current is not None:
            self.remaining -= periods
        return frames
