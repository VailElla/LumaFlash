"""Bounded, per-glyph storage for the two iT32 lighting pages.

Keep the glyph metrics, code-point mapping, host length and X5 slots in place.
Only the bitmap callback needs to translate the original byte offsets.
"""
from __future__ import annotations

import hashlib
import struct

from . import it32_lights_code, it32r_lights_code
from .cm4_proii import BASE, t32_bw

# Bitmap, font, original bitmap callback, draw entry, local program.
BOARDS = {
    "it32": (0x0806B248, 0x0806FFD0, 0x08047999, 0x0809658E, it32_lights_code),
    "it32r": (0x0806AFD0, 0x0806FD58, 0x08047921, 0x080980F0, it32r_lights_code),
}
RAW = 17585
LIMIT = 0x2E60
PIXELS = "3a95558fb5bd0dbda0e3501ce92670922d4efe13cf0002b0f4f8d103551e81aa"
METRICS = "84f020e637ed3e6ee20bd16e708a89d214a15c34ed0fe19ea92a78ebdc4a2a59"
# Antialiasing tends to leave one half-byte transparent or opaque.
ALPHABET = bytes(sorted(range(256), key=lambda i: (
    (i >> 4) not in (0, 15) and (i & 15) not in (0, 15), i
))[:112])
DIRECT = {v: i for i, v in enumerate(ALPHABET)}
HEADER = 125 * 4 + len(ALPHABET)


def _encode(glyph):
    out = bytearray()
    start = pos = 0

    def flush():
        nonlocal start
        while start < pos:
            n = min(16, pos - start)
            out.append(111 + n)
            out.extend(glyph[start:start + n])
            start += n

    while pos < len(glyph):
        value = glyph[pos]
        count = 1
        if value in (0, 255):
            while count < 33 and pos + count < len(glyph) and glyph[pos + count] == value:
                count += 1
        src = glyph.rfind(glyph[pos:pos + 3], 0, pos + 2) if pos + 2 < len(glyph) else -1
        length = 3
        if src >= 0:
            while length < 66 and pos + length < len(glyph) and glyph[src + length] == glyph[pos + length]:
                length += 1
        if count >= 2 and (src < 0 or length <= count + 1):
            flush()
            out.append((160 if value else 128) + count - 2)
            pos += count
        elif src >= 0:
            flush()
            out.extend((189 + length, pos - src))
            pos += length
        elif value in DIRECT:
            flush()
            out.append(DIRECT[value])
            pos += 1
        else:
            pos += 1
            continue
        start = pos
    flush()
    return bytes(out)


def _decode(data, count):
    out = bytearray()
    pos = 0
    while pos < len(data):
        token = data[pos]
        pos += 1
        if token < 112:
            out.append(ALPHABET[token])
        elif token < 128:
            end = pos + token - 111
            if end > len(data):
                raise ValueError("short glyph literal")
            out.extend(data[pos:end])
            pos = end
        elif token < 192:
            out.extend(bytes([0 if token < 160 else 255]) * (2 + (token & 31)))
        else:
            if pos >= len(data) or not 0 < data[pos] <= len(out):
                raise ValueError("invalid glyph distance")
            for _ in range(token - 189):
                out.append(out[-data[pos]])
            pos += 1
        if len(out) > count:
            raise ValueError("glyph overflow")
    if len(out) != count:
        raise ValueError("incomplete glyph")
    return out


def _rows(payload, base, font):
    if struct.unpack_from("<I", payload, font + 16 - BASE)[0] != font - 24:
        raise ValueError("iT32 font descriptor")
    origin, metrics = struct.unpack_from("<II", payload, font - 24 - BASE)
    if origin != base or metrics != base + RAW + 3:
        raise ValueError("iT32 glyph data")
    data = payload[metrics - BASE:metrics - BASE + 126 * 16]
    if hashlib.sha256(data).hexdigest() != METRICS:
        raise ValueError("iT32 glyph metrics")
    offsets = []
    length = 0
    for off, _, width, height, _, _ in struct.iter_unpack("<IIHHhh", data):
        size = (width * height + 1) // 2
        if length != off or size > 242:
            raise ValueError("iT32 glyph bounds")
        if size:
            offsets.append(off)
            length += size
    if length != RAW or len(offsets) != 124:
        raise ValueError("iT32 glyph count")
    return offsets + [length]


def _pack(rows, pixels):
    if hashlib.sha256(pixels).hexdigest() != PIXELS:
        raise ValueError("iT32 glyph pixels")
    out = bytearray(500) + ALPHABET
    struct.pack_into("<HH", out, 0, 0, len(out))
    for i, (start, end) in enumerate(zip(rows, rows[1:])):
        out.extend(_encode(pixels[start:end]))
        struct.pack_into("<HH", out, 4 * i + 4, end, len(out))
    if len(out) > LIMIT or _unpack(rows, out) != pixels:
        raise ValueError("iT32 glyph round trip")
    return out


def _unpack(rows, data):
    out = bytearray()
    if data[500:HEADER] != ALPHABET:
        raise ValueError("iT32 glyph alphabet")
    for i, (start, end) in enumerate(zip(rows, rows[1:])):
        x, a, y, b = struct.unpack_from("<4H", data, 4 * i)
        if (x, y) != (start, end) or not HEADER <= a < b <= min(LIMIT, len(data)) or (not i and a != HEADER):
            raise ValueError("iT32 glyph index")
        out.extend(_decode(data[a:b], end - start))
    return bytes(out)


def parts(d, payload, reading, enabled, host):
    base, font, callback, draw, program = BOARDS[d]
    if (program.START != base + LIMIT + 32 or program.START + len(program.CODE) > base + RAW
            or hashlib.sha256(program.CODE).hexdigest() != program.SHA256
            or any(p & 1 or not program.START <= p < program.START + len(program.CODE)
                   for p in program.ENTRIES.values())):
        raise ValueError("iT32 lighting program")
    initial_sp, = struct.unpack_from("<I", payload)
    if initial_sp != (0x2001FBC0 if d == "it32r" else 0x2001FB80):
        raise ValueError("iT32 lighting scratch overlaps stack")
    rows = _rows(payload, base, font)
    data = payload[base - BASE:base - BASE + RAW]
    pixels = _unpack(rows, data) if reading else data
    packed = _pack(rows, pixels).ljust(RAW, b"\xff")
    if reading and enabled is None:
        enabled = data[LIMIT + 12]
    if enabled not in (0, 1):
        raise ValueError("iT32 lighting option")
    struct.pack_into("<6I", packed, LIMIT, host["it_target"] | 1, host["it_choose"] | 1,
                     host["it_x5_refresh"] | 1, enabled, host["it_boot"] | 1, host["it_reset"] | 1)
    begin = program.START - base
    packed[begin:begin + len(program.CODE)] = program.CODE
    if reading and packed != data:
        raise ValueError("iT32 lighting, option or glyph data mismatch")
    hooks = program.ENTRIES
    return {**host, **{"it_" + key: hooks["lamp_" + key]
                       for key in ("target", "choose", "x5_refresh", "boot", "reset")}}, [
        (base, pixels, packed, "lighting and glyphs"),
        (font + 4, struct.pack("<I", callback), struct.pack("<I", hooks["lamp_bitmap"] | 1), "bitmap reader"),
        (draw, bytes.fromhex("2de9f04f"), t32_bw(draw, hooks["lamp_draw"]), "lighting page"),
    ]
