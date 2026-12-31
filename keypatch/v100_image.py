"""Portable V100 single-contact image contract shared by the linker and Studio.

The checksum detects damage, including changes to erased space. It is not a
signature. Published images also have to match the signed library's SHA-256.
"""
from __future__ import annotations

import hashlib
import struct

TARGET = "v100"
TITLE = "V100 单触点"
MODELS = ("v100c", "v100n", "v100s", "v100f", "v100o")
# Match release-2026.12.30.1 (d6dd053b) by full digest for recovery after
# the bundled release record advances. Never identify a binary by its name.
PREVIOUS = {
    "v100c": "171fe2a1cbacadd8eefd033fb3ca9712e894587d3b672c7e37299bcb980cd6a4",
    "v100n": "5fb959791ce8358c084d59f13f0ecf0691962cf5d9eee9e9a2afd4c61e4ffa73",
    "v100s": "749e9ea396f52762a616fd135998b496ce94e0809704517ad39de8b65caa535f",
    "v100f": "64762c10b746f06a71a64675a3b538a6959290cd93dfd2c433fb07b82354b897",
    "v100o": "9375f57b436656259f1ad9c0bc6131a51abed75be983a970a1f0c1eab00a28b4",
}
WORDS = (0x55101A01, 0x55101A02, 0x55101A03, 0x55101A05, 0x55101A04)
BASE = 0x08008000
SIZE = 0xF8000
SHOE = 0xF0000
OFFSET = 0xE1400
MAGIC = b"LumaFlash:V100M1"
HEADER = MAGIC + struct.pack("<7I", BASE, SIZE, *WORDS)
END = b"V100M1:End"
DIGEST = OFFSET + len(HEADER)
LIMIT = DIGEST + 32 + len(END)
VECTORS = bytes.fromhex("b8d60a209d820008312e010833f10008")
# BL at startup to the five-way selector. Also catches truncation before
# the descriptor or damage to both markers in the reserved space.
CALL = 0x3B67E
LINK = bytes.fromhex("a4f0bffe")


def detected(data):
    return (data[OFFSET:OFFSET + len(MAGIC)] == MAGIC or data[DIGEST + 32:LIMIT] == END or
            (data[:len(VECTORS)] == VECTORS and
             (len(data) < CALL + len(LINK) or data[CALL:CALL + 4] == LINK)))


def _digest(data):
    h = hashlib.sha256(memoryview(data)[:DIGEST])
    h.update(b"\xff" * 32)
    h.update(memoryview(data)[DIGEST + 32:])
    return h.digest()


def validate(data):
    if (len(data) != SIZE or data[:len(VECTORS)] != VECTORS or data[CALL:CALL + 4] != LINK or
            data[OFFSET:DIGEST] != HEADER or data[DIGEST + 32:LIMIT] != END or
            data[SHOE:] != b"\xff" * (SIZE - SHOE) or data[DIGEST:DIGEST + 32] != _digest(data)):
        raise ValueError("V100 单触点文件损坏或结构不受支持，请重新获取完整文件。")


def reseal(body):
    """Refresh the field after a checked, typed pairing edit."""
    body[DIGEST:DIGEST + 32] = _digest(body)
    validate(body)


def stamp(body):
    if body[OFFSET:LIMIT] != b"\xff" * (LIMIT - OFFSET):
        raise ValueError("V100 image descriptor would overwrite application data")
    body[OFFSET:DIGEST] = HEADER
    body[DIGEST + 32:LIMIT] = END
    reseal(body)
