"""S/O standard B6 conversion on the dual-MCU builds only."""
import struct


# Load of the decoded sync byte in the non-HSS per-group converter.
# All four routines save LR, then compare against 0A, 08, 18 and 1A.
_LOAD = {
    "x3s": (0x08002200, 1), "x3pros": (0x08002200, 1),
    "x3o": (0x0800213E, 3), "x3proo": (0x080021B2, 3),
}


def standard_regions(device, start, end, translate, bl):
    if device not in _LOAD:
        return []
    site, reg = _LOAD[device]
    # Keep the shared shot byte intact for BA and the IRQ. Normalize only
    # 2A in the working register, before the native raw/FEC lookup. Never
    # replace a zero output: zero itself can be a legitimate reading.
    load = 0x7800 | reg << 3 | reg
    stub = struct.pack("<6H", load, 0x282A | reg << 8, 0xD100,  # cmp #42; bne
                       0x200A | reg << 8, 0x2000, 0x4770)     # movs #10; movs r0,#0; bx lr
    if start + len(stub) > end:
        raise ValueError("No room after the BA serializer")
    return [
        (translate(start), bytes.fromhex("2d062d0ed4d1002080f31088"), stub,
         "S/O B6 rear sync in the unused SPI tail"),
        (translate(site), struct.pack("<HH", load, 0x2000), bl(site, start),
         "S/O B6 retain measured group values on 2A"),
    ]
