"""Score a supplied capture without accessing a radio or changing CH/ID."""

import feature_catalog as catalog
from families import x3_scan


def available(node):
    return (node.firmware_mode == "patched" and node.wireless_mode == "TX"
            and node.build_caps.get("channel_scan", False))


def replay(node, params):
    if not available(node):
        raise ValueError("当前构建或角色未提供频道扫描")
    if node.meter.pending is not None or node.contact_down:
        raise ValueError("拍摄准备中不能扫描频道")
    if node.device_id in catalog.X3_PRO:
        profile = x3_scan.X3_PRO
    elif node.device_id in catalog.X3:
        profile = x3_scan.X3
    elif node.device_id in catalog.SHORT_SURVEY:
        profile = x3_scan.SHORT_SCAN
    else:
        profile = x3_scan.BUTTON_SCAN
    text = params.get("rssi_hex")
    if not isinstance(text, str) or len(text) != 2 * profile.sweep_size:
        raise ValueError(f"本版扫描需要 {profile.sweep_size} 字节的十六进制采样")
    raw = bytes.fromhex(text)
    rounds = 32 * profile.rounds
    stop = params.get("cancel_after")
    if stop is not None and (type(stop) is not int or not 0 <= stop <= rounds):
        raise ValueError("取消位置必须是本次扫描范围内的完整轮数")
    result = profile.scan(raw, cancelled=lambda done: done == stop)
    return {
        "cancelled": result is None,
        "rounds_completed": stop if result is None else rounds,
        "channels": list(result.channels) if result else [],
        "sorted_scores": list(result.scores) if result else [],
        "channel": node.channel,
    }
