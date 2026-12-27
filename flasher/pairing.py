"""Personalize a verified public image in memory. No input image or key leaves the host."""
from __future__ import annotations

import re
import struct
from zlib import crc32

from .firmware_probe import inspect_firmware, pack_g3_v2_container

PUBLIC = 0xD798
PROBE = 0x2867


def parse(text):
    import common
    if not isinstance(text, str) or not re.fullmatch("[0-9A-Fa-f]{4}", text):
        raise ValueError("请输入 4 位十六进制配对 KEY。")
    try:
        return common.validate_key(int(text, 16))
    except common.PatchError:
        raise ValueError("配对 KEY 与保留值冲突，请换一个。") from None


def fields(key):
    import antireplay

    def movw(reg, value):
        return struct.pack("<HH", 0xf240 | (value >> 12) | ((value & 0x800) >> 1),
                           reg << 8 | (value & 255) | ((value & 0x700) << 4))

    def avr(code, value):
        return struct.pack("<H", code | (value & 15) | ((value & 240) << 4))

    delta = antireplay.derive_cc2500_freq_delta(key, secret="")
    return {
        "sync": struct.pack("<H", key),
        "x5": struct.pack("<H", key ^ 128),
        "display": f"{key:04X}".encode(),
        "master": struct.pack("<4I", *antireplay.derive_master_key_128(key, secret="")),
        "delta": struct.pack("<i", delta),
        "x3": movw(1, abs(delta)) + bytes((70, 26 if delta < 0 else 24)),
        "pro": movw(7, delta & 65535) + bytes((192, 242, 255 if delta < 0 else 0, 7)),
        "avr": avr(0xe060, key) + bytes((97, 39)) + avr(0xe070, key >> 8),
        "shift": avr(0x50c0, -delta) + avr(0x4000, -delta >> 8) + avr(0x4010, -delta >> 16),
        **{f"r{reg}": movw(reg, key) for reg in (0, 1, 4, 7)},
    }


def rewrite(fw, plan, key):
    import dfuse
    import fri

    before, after = fields(PUBLIC), fields(key)
    body = bytearray(fw.payload)
    sites = plan["sites"]
    if not isinstance(sites, list) or not 1 <= len(sites) <= 32:
        raise ValueError("配对记录无效。")
    end = 0
    for pos, kind in sites:
        old = before[kind]
        if type(pos) is not int or pos < end or body[pos:pos + len(old)] != old:
            raise ValueError("固件与配对位置不符。")
        end = pos + len(old)
        body[pos:end] = after[kind]
    if "crc" in plan:
        pos, n = plan["crc"]
        if type(pos) is not int or type(n) is not int or not end <= n <= pos <= len(body) - 4:
            raise ValueError("配对校验位置无效。")
        # The panel footer covers the pre-panel application. Its unchanged hooks
        # cancel when taking the difference of CRCs over equal-length prefixes.
        value = struct.unpack_from("<I", body, pos)[0] ^ crc32(fw.payload[:n]) ^ crc32(body[:n])
        struct.pack_into("<I", body, pos, value)
    if fw.protocol == "G1":
        data = fri.repack_fri(fw.raw_bytes, bytes(body))
    elif fw.protocol == "G2":
        data = dfuse.repack_dfu(fw.raw_bytes, bytes(body))
    elif fw.g3_is_v2_container:
        data = pack_g3_v2_container(body, fw.g3_container_name)
    else:
        data = bytes(body)
    result = inspect_firmware(data, filename=fw.filename)
    if (not result.valid or result.format_id != fw.format_id or result.payload != body
            or len(data) != fw.file_size or not result.flash_segments(fw.protocol)):
        raise ValueError("配对后的固件校验失败。")
    return result


def personalize(fw, plan, text):
    key = parse(text)
    if key == PUBLIC:
        return fw
    if (not isinstance(plan, dict) or plan.get("source") != fw.sha256
            or rewrite(fw, plan, PROBE).sha256 != plan.get("test_sha256")):
        raise ValueError("缺少匹配的配对记录，请重新获取固件。")
    return rewrite(fw, plan, key)
