"""Remote group presets on C.Fn dials and compact touch boards."""
from __future__ import annotations

from copy import copy

import feature_catalog as c
from . import protocol, shooting

ACTIONS = ("save_scene", "load_scene")


def layout(node):
    if node.device_id in c.DOT_SURVEY and set(node.selected_groups) <= set("ABCDE"):
        return "ABCDE"
    if node.device_id == "it32_wz":
        rule = shooting.limits(node)
        if rule:
            return shooting.manual_layout(node.device_id, rule["mount"])
    return c.SCENE_PAGES[node.device_id]


def available(node):
    return (node.device_id in c.SCENE_PAGES and node.firmware_mode == "patched"
            and node.wireless_mode == "TX" and not node.x5_sha256
            and (node.mode == "M" or node.mode == "TTL" and node.device_id in c.MIXED_BANKS))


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
    if node.device_id in c.MIXED_BANKS:
        rows = dict.fromkeys(layout(node), ("OFF", None))
        for key in node.selected_groups:
            entry = node.groups_state[key]
            mode = entry["mode"]
            if mode != "OFF":
                rows[key] = (mode, entry["ttl_comp" if mode == "TTL" else "power_tenths"])
        check_mixed(node, rows)
        return rows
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


def check_mixed(node, rows):
    if tuple(rows) != tuple(layout(node)):
        raise ValueError("预设组别与当前机型不符")
    low, high = node.group_bounds
    if node.device_id != "it32_wz":
        low, high = max(low, -10), min(high, 90)
    for group, (mode, value) in rows.items():
        if mode == "OFF" and value is None:
            continue
        if mode == "M" and type(value) is int and low <= value <= high:
            if node.device_id in c.X1T and (90 - value) % 10 not in (0, 3, 7):
                raise ValueError("该预设的手动功率只接受常规三分之一档")
            continue
        if mode == "TTL" and type(value) in (float, int) and shooting.compensation(value) == value:
            if node.device_id in c.DOT_SURVEY and group not in "ABCDE":
                raise ValueError("该预设只支持 A 至 E 的 TTL 组")
            if node.device_id in c.SHORT_SURVEY | {"it32_wz"} and round(round(value * 3) / 3, 1) != value:
                raise ValueError("该预设的 TTL 补偿只接受三分之一档")
            continue
        raise ValueError("预设超出可用功率或曝光补偿范围")


def edit(node, action, params):
    if not available(node) or node.meter.pending is not None or node.contact_down:
        raise ValueError("请在无线主控空闲时使用分组预设")
    slot = params.get("slot")
    if (set(params) - {"slot", "action", "cmd"} or type(slot) is not int
            or slot not in node.build_caps["preset_slots"]):
        raise ValueError("请选择有效的预设槽位")
    mixed = node.device_id in c.MIXED_BANKS
    if action == "save_scene":
        node.manual_scenes[slot] = capture(node)
    elif action == "load_scene":
        saved = node.manual_scenes.get(slot)
        if not saved:
            raise ValueError("该槽位没有已保存的预设")
        if mixed:
            check_mixed(node, saved)
        else:
            capture(node)
            validate(node, saved)
        # A compatible bank can still conflict with the current contact
        # mode, TTL group limit or shoe. Validate the entire proposed table
        # before replacing any live rows or retiring their meter readings.
        draft = copy(node)
        draft.groups_state = {g: dict(row) for g, row in node.groups_state.items()}
        draft.selected_groups = list(saved)
        for g in draft.selected_groups:
            if mixed:
                mode, level = saved[g]
            else:
                level = saved.get(g)
                mode = "OFF" if level is None else "M"
            entry = draft.groups_state[g]
            entry["mode"] = mode
            if mode == "M":
                entry.update(power_tenths=level, power=protocol.format_power(level))
            elif mode == "TTL":
                entry["ttl_comp"] = level
        shooting.validate(draft, draft.selected_groups)
        node.groups_state = draft.groups_state
        node.selected_groups = draft.selected_groups
        if node.kind == "trigger" and node.group in saved:
            node._sync_active_trigger_mirror()
        # A preset replaces the remote table, not the local head.
        for group in node.groups_state:
            node.meter.clear(group)
        node.pending_manual = frozenset()
        node.tcm_last = None
    else:
        raise ValueError("未知预设操作")
    return {"slot": slot, "occupied": sorted(node.manual_scenes), "frames_emitted": 0}
