"""Share the identical 16-column icon blitters on the 168 x 96 panels."""

import hashlib
import struct

from speedlite_cm0_native_ttl import _check_cave_no_internal_refs

BASE = 0x08003000
BODY = "1e9d7271e27d3115b491cf7945476063d1805421f337153d39dac0c15317c145"
SPACE = 48


def icons(rom, fb):
    # 52 bytes of instructions/padding, framebuffer literal, bitmap literal.
    # Other blitters have different widths or raster operations.
    signature = bytes.fromhex("f0b50c4ca82500220b4b")
    offset = rom.find(signature)
    while offset != -1:
        if (
            not offset & 3
            and hashlib.sha256(rom[offset : offset + 52]).hexdigest() == BODY
        ):
            target, pixels = struct.unpack_from("<II", rom, offset + 52)
            if target != fb or not BASE <= pixels <= BASE + len(rom) - 32:
                raise ValueError("Unexpected 16-column icon literals")
            yield BASE + offset
        offset = rom.find(signature, offset + 2)


def share(rom, fb):
    """Keep all public entry points, bitmap pointers and calling conventions."""
    sites = list(icons(rom, fb))
    if len(sites) not in (4, 6):
        raise ValueError("Missing identical icon loops")
    anchor, *reused = sites[:4]
    origin = anchor - BASE
    # LDR r3,pixels; PUSH; LDR r4,framebuffer; MOVS r5,#168; MOVS r2,#0
    body = bytes.fromhex("0d4bf0b50b4ca8250022")
    changes = [(anchor, rom[origin : origin + 10], body, "Share 16-column icon loop")]
    # A bitmap literal's low halfword may itself resemble LDR [PC].
    # Exclude only the data word after a proven POP + framebuffer literal
    # and before the next PUSH, only for the reference scan.
    scan = bytearray(rom)
    for offset in range(origin - 1024, reused[-1] - BASE, 4):
        if rom[offset - 5] != 0xBD and rom[offset - 7 : offset - 4] != b"\xbd\0\0":
            continue
        frame, image = struct.unpack_from("<II", rom, offset - 4)
        if frame == fb and BASE <= image < BASE + len(rom) and rom[offset + 5] == 0xB5:
            scan[offset : offset + 4] = bytes(4)
    slots = []
    for entry in reused:
        delta = anchor + 2 - (entry + 2 + 4)
        if not -2048 <= delta < 2048 or delta & 1:
            raise ValueError("Icon loop out of range")
        _check_cave_no_internal_refs(scan, entry, 52)
        # LDR r3,pixels; B to the common PUSH. Each literal is still local.
        offset = entry - BASE
        jump = struct.pack("<HH", 0x4B0D, 0xE000 | (delta // 2 & 0x7FF))
        changes.append(
            (entry, rom[offset : offset + 4], jump, "Share 16-column icon loop")
        )
        slots.append(entry + 4)
    return changes, slots
