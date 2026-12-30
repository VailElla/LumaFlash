"""Personalize a verified public image in memory. No input image or key leaves the host."""
from __future__ import annotations

import re
import struct
from zlib import crc32

from .firmware_probe import inspect_firmware, pack_g3_v2_container, v100_image

PUBLIC = 0xD789
DEFAULT = f"{PUBLIC:04X}"
# Read-only source profile for already-published full libraries.
PREVIOUS = "D798"
PROBE = 0x2867
# The panel checksum is computed before its own authenticated link profile is installed.
PANEL_FIELDS = frozenset({"link", "avr_link"})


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
    import mode_link

    def movw(reg, value):
        return struct.pack("<HH", 0xf240 | (value >> 12) | ((value & 0x800) >> 1),
                           reg << 8 | (value & 255) | ((value & 0x700) << 4))

    def avr(code, value):
        return struct.pack("<H", code | (value & 15) | ((value & 240) << 4))

    delta = antireplay.derive_cc2500_freq_delta(key, secret="")
    link = struct.pack("<4I", *antireplay.derive_master_key_128(key, salt=mode_link.DOMAIN, secret=""))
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
        "link": link,
        # G1 binding table loads each octet with LDI r19 and ST X+, r19.
        "avr_link": b"".join(avr(0xe030, n) + struct.pack("<H", 0x933d) for n in link),
    }


def rewrite(fw, plan, key, *, source=PUBLIC):
    import dfuse
    import fri

    before, after = fields(source), fields(key)
    body = bytearray(fw.payload)
    sites = plan["sites"]
    if not isinstance(sites, list) or not 1 <= len(sites) <= 32:
        raise ValueError("配对记录无效。")
    limit = prefix = len(body)
    if "crc" in plan:
        limit, prefix = plan["crc"]
        if (type(limit) is not int or type(prefix) is not int
                or not 0 < prefix <= limit <= len(body) - 4):
            raise ValueError("配对校验位置无效。")
    end = 0
    panel = []
    for pos, kind in sites:
        if kind not in before:
            raise ValueError("未知配对字段，请更新应用。")
        old = before[kind]
        if (type(pos) is not int or pos < end or pos + len(old) > limit
                or body[pos:pos + len(old)] != old):
            raise ValueError("固件与配对位置不符。")
        end = pos + len(old)
        if kind in PANEL_FIELDS:
            panel.append((pos, end, kind))
        elif end <= prefix:
            body[pos:end] = after[kind]
        else:
            raise ValueError("配对校验位置无效。")
    if "crc" in plan:
        # The saved CRC covers the pre-panel application. The panel may
        # occupy a new tail or reuse a slot inside that application.
        value = struct.unpack_from("<I", body, limit)[0] ^ crc32(fw.payload[:prefix]) ^ crc32(body[:prefix])
        struct.pack_into("<I", body, limit, value)
    for pos, end, kind in panel:
        body[pos:end] = after[kind]
    if fw.v100_single:
        fw.flash_segments("G3")
        v100_image.reseal(body)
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


def personalize(fw, plan, text, *, source=DEFAULT):
    key = parse(text)
    original = parse(source)
    if key == original:
        return fw
    if (not isinstance(plan, dict) or plan.get("source") != fw.sha256
            or rewrite(fw, plan, PROBE, source=original).sha256 != plan.get("test_sha256")):
        raise ValueError("缺少匹配的配对记录，请重新获取固件。")
    return rewrite(fw, plan, key, source=original)
