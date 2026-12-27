"""Replay a 64-byte EP1 OUT report without a USB device or host driver."""
from __future__ import annotations

import feature_catalog as catalog
from . import protocol


def available(node):
    return (node.firmware_mode == "patched" and node.wireless_mode == "TX"
            and node.build_caps["usb_trigger"])


def dispatch(node, params):
    """Model the documented commands only. Never forward an unrecognized report."""
    if not available(node):
        raise ValueError("当前构建或模式未提供 USB 引闪")
    raw = params.get("report_hex")
    if not isinstance(raw, str) or len(raw) != 128:
        raise ValueError("请提供 64 字节 USB 报文的十六进制字符串")
    report = bytes.fromhex(raw)
    if len(report) != 64:
        raise ValueError("USB 报文应为 64 字节")
    cmd, a, b, c, check, seq = report[2:8]
    result = {"command": cmd, "seq": seq}
    if report[:2] != b"\x5a\xa5" or check != cmd ^ a ^ b ^ c:
        return {**result, "ignored": "header"}, []
    if cmd == 5 and node.device_id in catalog.BUTTON_MODULE | catalog.USB_OPTIONAL:
        flag = int(bool(a))
        reply = bytes((0x5A, 0xA5, 0x85, flag, 2, 0, 0x85 ^ flag ^ 2, seq)).ljust(64, b"\0")
        return {**result, "reply_hex": reply.hex().upper()}, []
    if cmd not in (1, 2, 3, 4):
        return {**result, "ignored": "command"}, []
    if node.meter.pending is not None:
        raise ValueError("拍摄准备期间不能通过 USB 修改无线状态或释放")
    if cmd == 4:
        # The host sends a zero-based tuner index. Studio shows CH1..32.
        node.configure({"channel": a + 1, "rf_id": b})
        return {**result, "channel": node.channel, "rf_id": node.rf_id}, []
    if cmd == 2:
        packet = protocol.encode_prop_frame(a, b, c)
        if node.device_id in catalog.USB_OPTIONAL and b == protocol.PROP_POWER:
            # A USB edit uses the same working LOW and OD settings as
            # the manual groups on this controller.
            low, high = node.group_bounds
            if c == 254 and high <= 90:
                c = 0
            elif c <= 130:
                c = min(90 - low, c)
            packet = protocol.encode_prop_frame(a, b, c)
        if (node.device_id in catalog.X3 and node.exec_mode == "protocol_model"
                and b == protocol.PROP_POWER):
            # The real X3 send_prop routine applies the built-in limits,
            # even for USB commands that did not come from the panel.
            low, high = node.group_limit
            if a in (0, 4, 5, 6, 7, 8, 9):
                c = 255
            elif c == 254 and high <= 90:
                c = 0
            elif c <= 130:
                c = min(90 - low, c)
            packet = protocol.encode_prop_frame(a, b, c)
    else:
        packet = protocol.encode_short_frame(protocol.CMD_TEST_FIRE if cmd == 1 else a)
    frames = []
    for attempt in range(2 if cmd == 1 and a >= 2 else 1):
        burst = node.build_tx_burst(packet, kind="prop" if cmd == 2 else "short")
        if attempt:
            for frame in burst:
                frame["usb_retry"] = True
        frames.extend(burst)
    node.tx_count += len(frames)
    return {**result, "frames_emitted": len(frames)}, frames
