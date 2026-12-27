"""Power-only scene slots with explicit remote M/OFF rows."""
from __future__ import annotations

import feature_catalog as c
from . import protocol

ACTIONS = ("save_scene", "load_scene")


def available(node):
    return (node.device_id in c.MANUAL_BANKS and node.firmware_mode == "patched"
            and node.wireless_mode == "TX" and node.mode == "M")


def validate(node, rows):
    allowed = c.MANUAL_BANKS[node.device_id]
    if not rows or any(g not in allowed or len(g) != 1 for g in rows):
        raise ValueError("预设包含本页之外的组")
    if not any(level is not None for level in rows.values()):
        raise ValueError("至少需要一个手动组")
    low, high = node.group_bounds
    for n in rows.values():
        if n is None:
            continue
        if (type(n) is not int or not max(low, -10) <= n <= min(high, 90)
                or (90 - n) % 10 not in (0, 3, 7)):
            raise ValueError("手动预设只接受可用的常规三分之一档，不支持超频")


def capture(node):
    # A bank is a complete physical page. A row hidden in the simulator's
    # picker must come back as OFF so the next ALL flush retires it.
    rows = dict.fromkeys(c.MANUAL_BANKS[node.device_id])
    for key in node.selected_groups:
        entry = node.groups_state[key]
        if key not in rows and entry["mode"] == "OFF":
            continue
        if entry["mode"] not in ("M", "OFF"):
            raise ValueError("预设仅支持手动组与关闭组")
        rows[key] = entry["power_tenths"] if entry["mode"] == "M" else None
    validate(node, rows)
    return rows


def edit(node, action, params):
    if not available(node) or node.meter.pending is not None or node.contact_down:
        raise ValueError("请在无线手动主控空闲时使用分组预设")
    slot = params.get("slot")
    if (set(params) - {"slot", "action", "cmd"} or type(slot) is not int
            or slot not in node.build_caps["preset_slots"]):
        raise ValueError("请选择有效的预设槽位")
    current = capture(node)
    if action == "save_scene":
        node.manual_scenes[slot] = current
    elif action == "load_scene":
        saved = node.manual_scenes.get(slot)
        if not saved:
            raise ValueError("该槽位没有已保存的手动预设")
        validate(node, saved)
        for g in c.MANUAL_BANKS[node.device_id]:
            level = saved.get(g)
            entry = node.groups_state[g]
            entry["mode"] = "OFF" if level is None else "M"
            if level is not None:
                entry.update(power_tenths=level, power=protocol.format_power(level))
        node.selected_groups = list(saved)
        node.pending_manual = frozenset()
        node.tcm_last = None
    else:
        raise ValueError("未知预设操作")
    return {"slot": slot, "occupied": sorted(node.manual_scenes), "frames_emitted": 0}
