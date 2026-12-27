"""Non-executable, sparse changes. Only a verified local input can produce an image."""

from __future__ import annotations

import base64
import hashlib
import re
import struct

FORMAT = "LFP1"
DISTRIBUTION = "local-patches-v1"
LIMIT = 16 * 1024 * 1024
HEADER = struct.Struct("<4sII32s32s")
RUN = struct.Struct("<II")
MAX_RUNS = 131072
DIGEST = re.compile("[0-9a-f]{64}")
PANEL_MOUNTS = {"x3pro": "C", "x3pros": "S", "x3pron": "N", "x3prof": "F", "x3proo": "O"}
MAX_PANEL_BYTES = 96 * 1024


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class LocalBaseRequired(ValueError):
    """A verified change file is available, but its input must be supplied locally."""

    def __init__(self, patch: dict):
        self.expected = {key: patch[key] for key in ("base_name", "base_size", "base_sha256", "base_kind")}
        super().__init__(f"请选择匹配的本地输入文件 {patch['base_name']}，SHA-256 {patch['base_sha256']}")


def validate(row: dict) -> dict:
    patch = row.get("patch")
    if not isinstance(patch, dict) or patch.get("format") != FORMAT or row.get("url") is not None:
        raise ValueError("变更包格式无效")
    if (not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", row["id"])
            or patch.get("filename") != row["id"] + ".lfp"
            or not isinstance(patch.get("base_name"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.()+-]{0,246}\.(?:bin|dfu|fri)", patch["base_name"], re.I)
            or patch.get("base_kind") not in ("device", "baseline")
            or type(patch.get("base_size")) is not int or not 1 <= patch["base_size"] <= LIMIT
            or type(patch.get("size")) is not int or not HEADER.size + RUN.size < patch["size"] < row["size"]
            or not all(isinstance(patch.get(k), str) and DIGEST.fullmatch(patch[k])
                       for k in ("sha256", "base_sha256"))
            or not isinstance(row.get("input_sha256"), str) or not DIGEST.fullmatch(row["input_sha256"])
            or (patch["base_kind"] == "device") != (patch["base_sha256"] == row["input_sha256"])
            or patch["base_sha256"] == row["sha256"]):
        raise ValueError("变更包输入、长度或摘要无效")
    return patch


def encode(base: bytes, result: bytes) -> bytes:
    """Only nonzero differences are recorded, never a copy of unchanged bytes."""
    if not 1 <= len(base) <= LIMIT or not 1 <= len(result) <= LIMIT:
        raise ValueError("输入或输出长度无效")
    body = bytearray(HEADER.pack(b"LFP1", len(base), len(result),
                                 hashlib.sha256(base).digest(), hashlib.sha256(result).digest()))
    reference = base[:len(result)].ljust(len(result), b"\xff")
    mask = bytes(a ^ b for a, b in zip(reference, result))
    count = 0
    for count, match in enumerate(re.finditer(rb"[^\x00]+", mask), 1):
        if count > MAX_RUNS:
            raise ValueError("变更段过多")
        body.extend(RUN.pack(match.start(), len(match[0])))
        body.extend(match[0])
    if not count or len(body) >= len(result):
        raise ValueError("变更包为空或过大")
    return bytes(body)


def verify_patch(row: dict, data: bytes) -> dict:
    patch = validate(row)
    if len(data) != patch["size"] or sha(data) != patch["sha256"]:
        raise ValueError("变更文件长度或 SHA-256 不符")
    header = (b"LFP1", patch["base_size"], row["size"],
              bytes.fromhex(patch["base_sha256"]), bytes.fromhex(row["sha256"]))
    if HEADER.unpack_from(data) != header:
        raise ValueError("变更文件与目标不匹配")
    return patch


def panel_variant(row: dict) -> tuple[dict, bytes]:
    """Resolve an explicit choice, never a replacement for the normal image.

    Keep the optional sparse delta in the checksummed manifest. Earlier clients
    require exactly one ZIP member per device and safely ignore the extra field.
    Both variants must use the same local device file and output length.
    """
    if "lumasync" not in row:
        raise ValueError("此更新包没有对应的联动版。请获取最新更新包或用桌面程序制作。")
    option = row["lumasync"]
    spec = validate(row)
    if (row["id"] not in PANEL_MOUNTS or row.get("mount") != PANEL_MOUNTS[row["id"]]
            or row.get("generation") != "G3" or spec["base_kind"] != "device"
            or not isinstance(option, dict) or set(option) != {"format", "sha256", "patch_sha256", "data"}
            or option["format"] != FORMAT or not isinstance(option["data"], str)
            or len(option["data"]) > MAX_PANEL_BYTES * 4 // 3
            or not isinstance(option["sha256"], str) or not DIGEST.fullmatch(option["sha256"])
            or option["sha256"] == row["sha256"]):
        raise ValueError("联动版与所选设备不符，已停止。")
    raw = base64.b64decode(option["data"], validate=True)
    if base64.b64encode(raw).decode("ascii") != option["data"]:
        raise ValueError("联动版更新内容无效。")
    linked = dict(row, sha256=option["sha256"], filename=row["id"] + "_LumaSync.bin",
                  patch=dict(spec, size=len(raw), sha256=option["patch_sha256"]))
    del linked["lumasync"]
    verify_patch(linked, raw)
    return linked, raw


def apply(row: dict, data: bytes, base: bytes) -> bytes:
    """Apply checked runs to a private copy, then verify the complete result."""
    patch = verify_patch(row, data)
    if len(base) != patch["base_size"] or sha(base) != patch["base_sha256"]:
        raise ValueError("所选输入的长度或 SHA-256 不符，请核对文件版本")
    size = row["size"]
    if not 1 <= size <= LIMIT:
        raise ValueError("输出长度无效")
    result = bytearray(base[:size].ljust(size, b"\xff"))
    pos, previous, count = HEADER.size, -1, 0
    while pos < len(data):
        if pos + RUN.size > len(data) or count >= MAX_RUNS:
            raise ValueError("变更段不完整或过多")
        offset, length = RUN.unpack_from(data, pos)
        pos += RUN.size
        end = offset + length
        if (offset <= previous or not length or end > size or pos + length > len(data)
                or data.find(b"\0", pos, pos + length) != -1):
            raise ValueError("变更段无效或超出边界")
        for i in range(length):
            result[offset + i] ^= data[pos + i]
        pos += length
        previous = end
        count += 1
    if not count or sha(result) != row["sha256"]:
        raise ValueError("合成固件 SHA-256 不符")
    return bytes(result)
