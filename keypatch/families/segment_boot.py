"""350-C fixed startup profiles. Keep all callbacks except verified empty IRQs."""
from hashlib import sha256
import struct

from . import cm0_dfuse as thumb, mode_space, segment_boot_code as boot, segment_c
from .mode_space import BASE, F, Region

# ADC HAL and caller, RTC setter pair and caller, GPIO setup.
BLOCKS = {
    "v350c": (
        (0x6928, 452, "18e27d5efa3f8e47b5c6f1dc3c7e7d2e92e843a398b14a772b69310402b186f1"),
        (0x9A20, 52, "f024d422c9fff9154c66fe0077c04242578b30905cd74134737022ee18516dfe"),
        (0x8014, 444, "eb75ca10e746b506c96485c4d8ad330afd7b145373e17a6f7e3a7fbd3e708fc4"),
        (0x9D34, 144, "57f99794305eb247af6e666687d26ab80ba754323d837ddeb84fc680af725ebf"),
        (0x9AF4, 480, "a1dc1fee7b871d5815d8ca15c4abea2ca8dcbbe7d11899dad99610d29565090d"),
    ),
    "tt350c": (
        (0x68B4, 452, "18e27d5efa3f8e47b5c6f1dc3c7e7d2e92e843a398b14a772b69310402b186f1"),
        (0x9924, 52, "1e87939feb7ffdb8c3dfeb9bd2f7d2119082d868972b2ba7416a780133814ca5"),
        (0x7F90, 444, "18c161d3c0934c174ccc4ff3e0ca77a5a2f83f31ad5fd208c2d5015e4b092070"),
        (0x9BF4, 144, "3967c822fa62fb821d60829542059e07c58644a8de92593fbd769842dcdb4699"),
    ),
}
# Port index, pin mask, initial level or mode/pull/speed field.
OUTPUT = ((2, 0x7C40, 0), (7, 2, 1), (0, 15, 1), (1, 0xCD04, 0),
          (1, 0x2000, 1), (2, 512, 1), (0, 0x6400, 0), (3, 4, 1))
CONFIG = ((2, 0x7E40, 1), (2, 0x8000, 0), (7, 1, 0), (7, 2, 1), (2, 3, 10),
          (2, 0x19C, 2), (0, 15, 5), (1, 0xED04, 1), (1, 0x12C0, 2), (0, 0x8300, 2),
          (0, 0x6400, 1), (3, 4, 1), (1, 0x28, 10))


def pins(rows):
    return b"".join(struct.pack("<HBB", mask, port, mode) for port, mask, mode in rows)


def layout(did, rom, edit, irq, tail):
    blocks = BLOCKS[did]
    adc, caller, rtc, init = [F + pc for pc, _, _ in blocks[:4]]
    date, time = init + 100, init + 66
    if rom is not None:
        for pc, length, digest in blocks:
            pos = pc + F - BASE
            if sha256(rom[pos:pos + length]).hexdigest() != digest:
                raise ValueError(f"{did}: unexpected 350-C boot block {pc:#x}")
        sites = [(i + BASE, mode_space._dec_bl(rom, i + BASE))
                 for i in range(0, len(rom)-3, 2) if rom[i+1] & 248 == 240]
        actual = [(pc, to) for pc, to in sites if to and
                  (adc <= to < adc+452 or rtc <= to < rtc+444)]
        if actual != [(caller+48, adc), (time, rtc+204), (date, rtc)]:
            raise ValueError(f"{did}: unverified ADC or calendar request")
    edit(time-8, bytes.fromhex("0122"), bytes.fromhex("0022"))
    edit(time, thumb.t_bl(time, rtc+204), thumb.t_bl(time, rtc))
    code = boot.CODE
    if sha256(code).hexdigest() != boot.SHA256:
        raise ValueError("Damaged 350-C boot module")
    for src, dest in ((0xABC1, adc + 453), (0xABE1, F + (0xAB4B if did == "v350c" else 0xA9D7)),
                      (0xABF1, rtc + 445)):
        code = code.replace(struct.pack("<I", F+src), struct.pack("<I", dest))
    a, b = boot.OFFSETS["calendar"], boot.OFFSETS["gpio"]
    settings = Region(adc, 452, code[:a])
    clock = Region(rtc, 444, code[a:b])
    # Both sites are linker-owned alignment space in the authored LCD rows.
    free = []
    for pc, data in segment_c.ROWS[did]:
        for n in (20, 60):
            if data.endswith(b"\xff" * n) and not data.endswith(b"\xff" * (n+1)):
                free.append(Region(pc+len(data)-n, n, b""))
    wire, table = free
    if did == "v350c":
        code = code.replace(struct.pack("<I", F+0xACC0), struct.pack("<I", table.put(pins(OUTPUT))))
        code = code.replace(struct.pack("<I", F+0xAD00), struct.pack("<I", irq.address+92+144))
        project = Region(F+0x9AF4, 480, code[b:])
    else:
        project = tail
    return settings, clock, project, wire, table
