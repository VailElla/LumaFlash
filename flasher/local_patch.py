"""Non-executable, sparse changes. Only a verified local input can produce an image."""

from __future__ import annotations

import base64
import hashlib
import re
import struct
from typing import NamedTuple

FORMAT = "LFP1"
DISTRIBUTION = "local-patches-v1"
LIMIT = 16 * 1024 * 1024
HEADER = struct.Struct("<4sII32s32s")
RUN = struct.Struct("<II")
MAX_RUNS = 131072
DIGEST = re.compile("[0-9a-f]{64}")
MAX_PANEL_BYTES = 96 * 1024


class X3ProSource(NamedTuple):
    mount: str
    model: str
    version: str
    filename: str
    size: int
    digest: str


# Independent of downloaded metadata. Tests compare both clients with the device registry.
X3_PRO_SOURCES = {
    "x3pro": X3ProSource("C", "X3 Pro-C", "V1.22", "X3pro_C_app.bin", 1941020,
            "2e2b8a3b5ff70e62c4acddc406b055ea2625e4833a213e81863f96c0da5a911b"),
    "x3pros": X3ProSource("S", "X3 Pro S", "V1.11", "X3pro_S_app.bin", 1931868,
            "4b3465cab7975749dd3d109aa1b6f60ee065402869aa88d7b007325def90e103"),
    "x3pron": X3ProSource("N", "X3 Pro-N", "V1.14", "X3pro_N_app.bin", 1939048,
            "3ecbd50941f218c28969904ad587616ad99e7d0386b7b2feeb0c138be29ba0e5"),
    "x3prof": X3ProSource("F", "X3 Pro-F", "V1.08", "X3pro_F_app.bin", 1935892,
            "182ddff907ed7554492b477da10beb97616ec4d319b4ffe3d0b2de6a5d7cafa8"),
    "x3proo": X3ProSource("O", "X3 Pro-O", "V1.08", "X3pro_O_app.bin", 1931404,
            "875206b6716e1c3f81b4d6306a3433c4efcea9834b78ca97dd48784e2da1606d"),
}
PANEL_MOUNTS = {name: source.mount for name, source in X3_PRO_SOURCES.items()}


def _matches_source(source: X3ProSource, name: str) -> bool:
    if name == source.filename:
        return True
    # Pre-migration patches use a versioned label. Check both fields exactly.
    old = re.fullmatch(r"X3pro_([A-Z])_(v[0-9]+\.[0-9]+)_app\.bin", name)
    return bool(old and old.groups() == (source.mount, source.version.lower()))


def _check_x3_pro(row: dict, spec: dict) -> None:
    source = X3_PRO_SOURCES.get(row["id"])
    if source is None:
        if (all(spec["base_sha256"] != s.digest and row["input_sha256"] != s.digest
                for s in X3_PRO_SOURCES.values())
                and not re.match(r"X3[ _-]*Pro", str(row.get("model", "")), re.I)):
            return
    elif (row.get("mount") == source.mount and row.get("model") == source.model
          and row.get("generation") == "G3" and row.get("input_version") == source.version
          and row.get("catalog_matched") is True and spec["base_kind"] == "device"
          and row.get("source") == spec["base_name"] and _matches_source(source, spec["base_name"])
          and row["size"] == spec["base_size"] == source.size
          and spec["base_sha256"] == row["input_sha256"] == source.digest):
        return
    raise ValueError("更新包与登记的 X3 Pro 型号、卡口或设备文件不符，请重新获取更新包。")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class LocalBaseRequired(ValueError):
    """A verified change file is available, but its input must be supplied locally."""

    def __init__(self, patch: dict):
        self.expected = {key: patch[key] for key in ("base_name", "base_size", "base_sha256", "base_kind")}
        super().__init__(f"请选择匹配的本地输入文件，长度为 {patch['base_size']} 字节，应用将核对摘要。")

    def prompt(self):
        """Give the picker a size filter and the selected output revision only."""
        return {k: v for k, v in self.expected.items() if k in ("base_kind", "base_size", "revision")}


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
    _check_x3_pro(row, patch)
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
    return _apply_runs(data, base, row["size"], row["sha256"])


def upgrade_image(data: bytes, base: bytes, size: int, digest: str) -> bytes:
    """A signed library delta uses an already verified public image as its base."""
    if (not HEADER.size < len(data) < size or
            HEADER.unpack_from(data) != (b"LFP1", len(base), size,
                                          hashlib.sha256(base).digest(), bytes.fromhex(digest))):
        raise ValueError("增量包与当前离线固件或目标版本不符。")
    return _apply_runs(data, base, size, digest)


def _apply_runs(data: bytes, base: bytes, size: int, digest: str) -> bytes:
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
    if not count or sha(result) != digest:
        raise ValueError("合成固件 SHA-256 不符")
    return bytes(result)
