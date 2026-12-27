"""Physical lamp keys and the lighting fields of the external module.

A0 controls the master. A1 edits one stored row, even when the master is
off. Camera power, pairing, transport and time between polls are separate.
The initial manual level of 25 is the replay fixture, not a calibration.
"""
from __future__ import annotations

import feature_catalog as catalog

from . import protocol as wire

KEYS = catalog.XPRO | catalog.BUTTON_MODULE


def available(node):
    return node.device_id in KEYS and node.firmware_mode == "patched" and node.wireless_mode == "TX"


def _row_frames(did, group, new, old=None):
    """D3 is the switch. D6 selects the mode and D1 sets a manual level."""
    frames = []
    switch = old is None or old["modeling"] != new["modeling"]
    if switch:
        frames.append(wire.encode_prop_frame(group, wire.PROP_LED_SWITCH, int(new["modeling"])))
    if new["modeling"] and did in catalog.BUTTON_MODULE:
        changed = switch or old.get("lamp_mode", "FREE") != new["lamp_mode"]
        prop = new["lamp_mode"] == "PROP"
        if changed:
            frames.append(wire.encode_prop_frame(group, wire.PROP_LED_MODE, int(prop)))
        if not prop and (changed or old.get("led_dim", 25) != new["led_dim"]):
            frames.append(wire.encode_prop_frame(group, wire.PROP_LED_DIM, new["led_dim"]))
    return frames


def _master(node, groups, module, enabled, connected):
    if node.modeling_lamp == enabled:
        return []
    node._set_local_lamp(enabled)
    node._sync_led_live_dim()
    frames = [wire.encode_short_frame(wire.CMD_MODEL_ON if enabled else wire.CMD_MODEL_OFF)]
    x2 = node.device_id in catalog.X2T
    if not enabled or (x2 and not connected):
        return frames
    rows = node.groups_state
    # XPro keys light an empty bank. An X2T key with a connected
    # module replays its rows even when all of them are disabled.
    if not module and not x2 and not any(rows[g]["modeling"] for g in groups):
        for g in groups:
            rows[g]["modeling"] = True
    if node.device_id == "xpro2l":
        groups = sorted(groups, key=lambda g: rows[g]["modeling"])
    for g in groups:
        frames.extend(_row_frames(node.device_id, g, rows[g]))
    return frames


def _edit(node, group, module, params):
    old = node.groups_state[group]
    row = dict(old)
    if module:
        mode, dim = params.get("mode"), params.get("dim")
        if mode not in ("OFF", "PROP", "FREE") or params.keys() - {"mode", "dim"}:
            raise ValueError("请指定单组造型灯模式")
        if mode == "FREE":
            if type(dim) is not int or not 0 <= dim <= 255:
                raise ValueError("手动亮度需要一个字节")
            row["led_dim"] = max(10, min(100, dim))
        elif "dim" in params:
            raise ValueError("仅手动模式可设置亮度")
        row["modeling"] = mode != "OFF"
        if row["modeling"]:
            row["lamp_mode"] = mode
    else:
        if node.device_id in catalog.X2T:
            raise ValueError("此机型的普通按键只控制总开关")
        if not node.modeling_lamp:
            return []
        row["modeling"] = params.get("enabled", not row["modeling"])
    node.groups_state[group] = row
    return _row_frames(node.device_id, group, row, old) if node.modeling_lamp else []


def dispatch(node, action, params):
    """Replay a key or the decoded lamp fields of an acknowledged A0/A1."""
    module = action == "module_lamp"
    if not available(node) or (module and node.device_id not in catalog.BUTTON_MODULE):
        raise ValueError("本机未提供此造型灯入口")
    if node.meter.pending is not None:
        raise ValueError("拍摄准备中不能发送造型灯设置")
    p = {k: v for k, v in params.items() if k not in ("action", "cmd")}
    connected = module or node.panel_module_connected
    if "module_connected" in p:
        if module or node.device_id not in catalog.BUTTON_MODULE or type(p["module_connected"]) is not bool:
            raise ValueError("仅带模块的面板按键可指定布尔连接状态")
        connected = p.pop("module_connected")
    bank = p.pop("bank", node.panel_lamp_bank)
    choices = (3, 6, 16) if node.device_id in catalog.X2T else (5, 16)
    if type(bank) is not int or bank not in choices:
        raise ValueError("组数不符合本机设置")
    if node.modeling_lamp and bank != node.panel_lamp_bank:
        raise ValueError("请先关闭造型灯再切换组数")
    groups = "0123456789ABCDEF" if bank == 16 else "ABCDEF"[:bank]
    group = p.pop("group", "ALL")
    if group != "ALL" and (not isinstance(group, str) or len(group) != 1 or group not in groups):
        raise ValueError("组号超出当前造型灯控制范围")
    enabled = p.get("enabled", None if module else not node.modeling_lamp)
    if group == "ALL" or not module:
        if p.keys() - {"enabled"} or type(enabled) is not bool:
            raise ValueError("造型灯开关只接受布尔值")
    if group == "ALL":
        packets = _master(node, groups, module, enabled, connected)
    else:
        packets = _edit(node, group, module, p)
    node.panel_lamp_bank = bank
    node.panel_module_connected = connected
    frames = []
    for payload in packets:
        frames.extend(node.build_tx_burst(payload, kind="short" if payload[0] == 0xD5 else "prop"))
    node.tx_count += len(frames)
    return dict(group=group, bank=bank, module_connected=connected, modeling_lamp=node.modeling_lamp,
                led_live_dim=node.led_live_dim, frames_emitted=len(frames)), frames
