"""Bounded AVR application extensions using the source IHEX address window.

The G1 base builder and verifier still run on the original-length image.
Keep its IHEX layout, header and untouched records. When a B1 application
explicitly permits the next window, split the boundary row and insert its
segment selector before the next byte. Do not extend the startup data copy.
"""

from __future__ import annotations

import hashlib
import struct
from zlib import crc32

import fri

EOF = b":00000001FF\r\n"
HIGH = b":020000021000EC\r\n"
MAGIC = b"LFP1"
FOOTER = struct.Struct("<4sIIIHH")
RECORD = struct.Struct("<IB")


def extra_length(size, start=0):
    if size <= 0 or size % 16:
        raise ValueError("AVR extension must consist of whole 16-byte records")
    length = size // 16 * 45
    if start <= 65536 < start+size:
        # The extra row header and checksum cost 13 ASCII bytes. Its
        # payload bytes were already counted in the unsplit record.
        length += len(HIGH) + (13 if start % 16 else 0)
    return length


def _frame(info, ihex):
    return fri.encode_bytes(info["header16"] + hashlib.md5(ihex).digest() + ihex)


def _tail(info):
    text = info["ihex"]
    if info["base"] != 0 or not text.endswith(EOF):
        raise ValueError("Unexpected AVR start address or EOF")
    return text[: -len(EOF)]


def extend(data, extra, limit, *, second_bank=False):
    info = fri.unpack_fri(data)
    start = len(info["payload"])
    end = start + len(extra)
    added = extra_length(len(extra), start)
    cross = start <= 65536 < end
    permit = second_bank and info["arch_flag"] == 1 and cross and end <= 0x20000
    if end > limit or start % 2 or ((cross or (start >> 16) != ((end-1) >> 16)) and not permit):
        raise ValueError("AVR menu is outside the last program window")
    rows = bytearray(_tail(info))
    offset = 0
    while offset < len(extra):
        address = start + offset
        if cross and address == 65536:
            rows.extend(HIGH)
        n = min(16, len(extra)-offset, 65536-(address & 65535))
        entry = (
            struct.pack(">BHB", n, address & 65535, 0)
            + extra[offset : offset + n]
        )
        entry += bytes([-sum(entry) & 255])
        rows.extend(b":" + entry.hex().upper().encode("ascii") + b"\r\n")
        offset += n
    out = _frame(info, bytes(rows) + EOF)
    if (
        len(out) != len(data) + added
        or fri.unpack_fri(out)["payload"] != info["payload"] + extra
    ):
        raise ValueError("AVR program window changed")
    return out


def _startup_data_end(payload):
    """Decode the G1 X1R startup copy loop, which has no panel footer."""
    if len(payload) < 2:
        return None
    reset = int.from_bytes(payload[:2], "little")
    if reset & 0xF800 != 0xC000:  # forward RJMP to the reset handler
        return None
    pc = 2 * (1 + (reset & 0x7FF)) + 16  # skip stack and zero-register setup
    if pc + 26 > len(payload):
        return None
    # LDI r17,hi(end); X=0x2000; Z=flash source; RAMPZ=0;
    # ELPM r0,Z+; ST X+,r0; CPI r26,lo(end); CPC r27,r17; BRNE.
    hi, xlo, xhi, zlo, zhi, zero, out, jump, load, store, lo, cmp_hi, branch = (
        struct.unpack_from("<13H", payload, pc)
    )
    if (
        (hi & 0xF0F0, xlo, xhi, zlo & 0xF0F0, zhi & 0xF0F0)
        != (0xE010, 0xE0A0, 0xE2B0, 0xE0E0, 0xE0F0)
        or (zero, out, jump, load, store, lo & 0xF0F0, cmp_hi, branch)
        != (0xE000, 0xBF0B, 0xC002, 0x9007, 0x920D, 0x30A0, 0x07B1, 0xF7D9)
    ):
        return None

    def immediate(word):
        return ((word >> 4) & 0xF0) | (word & 15)

    source = (immediate(zhi) << 8) | immediate(zlo)
    size = ((immediate(hi) << 8) | immediate(lo)) - 0x2000
    if size > 0 and pc + 26 <= source < source + size <= len(payload):
        return source + size
    return None


def _footer_end(payload):
    if len(payload) >= FOOTER.size:
        magic, end, _, _, count, _ = FOOTER.unpack_from(
            payload, len(payload) - FOOTER.size
        )
        if (
            magic == MAGIC
            and count
            and 0 < end < len(payload) - FOOTER.size
            and (len(payload) - end) % 16 == 0
        ):
            return end
    return None


def data_end(payload):
    """An X1R base may already carry the AR tail before the new footer.
    Startup never copies either extension to SRAM.
    """
    return _startup_data_end(payload) or _footer_end(payload) or len(payload)


def install(data, size, limit, options, program, report=None, *, compact=False, second_bank=False):
    profile = fri.unpack_fri(data)
    old = profile["payload"]
    payload = bytearray(old)
    code, ops = program(old)
    if not ops or not code or len(code) % 2:
        raise ValueError("Empty or unaligned AVR module")
    saved = bytearray()
    previous = 0
    for start, body in sorted(ops.items()):
        end = start + len(body)
        if start % 2 or not body or end % 2 or start < previous or end > len(old):
            raise ValueError(f"Invalid AVR menu hook at {start:#x}")
        previous = end
        before = old[start:end]
        if compact:
            # X1T-C has eight bytes left below 64 KiB. Encode the length
            # (one or two words) in the unused address bit for these hooks.
            if start >= 65536 or len(body) not in (2, 4):
                raise ValueError("Invalid compact AVR hook")
            saved.extend(struct.pack("<H", start | (len(body) == 4)) + before)
        else:
            saved.extend(RECORD.pack(start, len(body)) + before)
        payload[start:end] = body
        if report is not None:
            report.append(
                {
                    "addr": start,
                    "offset": start,
                    "desc": "C.Fn / A9",
                    "before": before.hex(" "),
                    "after": body.hex(" "),
                }
            )
    footer = FOOTER.pack(
        MAGIC,
        len(old),
        crc32(old),
        options,
        len(ops) | (0x8000 if compact else 0),
        len(saved),
    )
    fence = size - len(footer) - len(saved)
    if len(code) > fence:
        raise ValueError(f"AVR menu needs {len(code)} bytes, available {fence}")
    extra = code.ljust(fence, b"\xff") + saved + footer
    if report is not None:
        report.append(
            {
                "addr": len(old),
                "offset": len(old),
                "desc": "C.Fn",
                "before": "",
                "after": f"+{size} B",
            }
        )
    return extend(fri.repack_fri(data, bytes(payload)), bytes(extra), limit, second_bank=second_bank)


def restore(data, size):
    info = fri.unpack_fri(data)
    image = info["payload"]
    start = len(image) - size
    if start <= 0 or _footer_end(image) != start:
        raise ValueError("Missing AVR settings footer")
    _, _, check, opts, count, total = FOOTER.unpack_from(
        image, len(image) - FOOTER.size
    )
    payload = bytearray(image[:start])
    stop = len(image) - FOOTER.size
    pos = stop - total
    prev = 0
    if pos < start:
        raise ValueError("Invalid AVR settings backup length")
    for _ in range(count & 0x7FFF):
        if count & 0x8000:
            word = struct.unpack_from("<H", image, pos)[0]
            addr, n = word & ~1, 2 + 2 * (word & 1)
            pos += 2
        else:
            addr, n = RECORD.unpack_from(image, pos)
            pos += RECORD.size
        if not n or addr < prev or addr + n > start or pos + n > stop:
            raise ValueError("Invalid AVR settings backup address")
        payload[addr : addr + n] = image[pos : pos + n]
        prev = addr + n
        pos += n
    if pos != stop or crc32(payload) != check:
        raise ValueError("Damaged AVR settings backup")
    old = _frame(info, _tail(info)[: -extra_length(size, start)] + EOF)
    if fri.unpack_fri(old)["payload"] != image[:start]:
        raise ValueError("Source IHEX layout changed")
    return fri.repack_fri(old, bytes(payload)), opts
