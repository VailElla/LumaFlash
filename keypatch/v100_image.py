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
# Keep the last public pre-contact release usable as a recovery file after
# the bundled release record advances. Never identify a binary by its name.
PREVIOUS = {
    "v100c": "f138603c28126fb0537269529e6f1fce976ae881bc82d7d21e5e6360dcfaeeae",
    "v100n": "858691a03476d60b2b643a0b84c56a8faada9139e493f2869e1a66431b27f4d1",
    "v100s": "9f78720156e71a8145e7542dc70269b3f9f39bf2a6b9180aef0f5f586db80290",
    "v100f": "206939f3f2cbbc889d98bbab9360996b7442580ef6f3c2837d4bcafaf670fb90",
    "v100o": "72490c64438ea9d0fbdddf5338f2239d7ed77a5b1e390c7be471849459918328",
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
