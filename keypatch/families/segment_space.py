"""Zero-tail compression for the two 350 C camera correction tables.

The first eleven bytes at each base are the bounded flash-head index,
followed by 256 camera corrections. Only camera IDs 0 through 21 can
have a nonzero correction. Keep the whole prefix in place. A separate
HSS pulse lookup uses data *before* the HSS table.
"""

from __future__ import annotations

from cm0_dfuse_native_ttl import _MODEL_SPECS

from families import cm0_dfuse as thumb
from families.panel_image import BASE

BLOCK = 228
STUB = 16
FREE = BLOCK - STUB
TABLES = (
    ("norm", 4, 3, bytes.fromhex("1b5d1818")),
    ("hss", 7, 1, bytes.fromhex("c95d0818")),
)


def space(did):
    vm = _MODEL_SPECS[did]["vmeta"]
    for key, index, result, instructions in TABLES:
        head = vm[key + "_tbl_base"]
        start = (head + 11 + 22 + 3) & ~3
        if start + BLOCK > head + 11 + 256:
            raise ValueError("Camera correction tail is too small")
        # CMP id,#22 / BLO lookup. Both paths end with the same ADD,
        # including its register and flag side effects.
        stub = (
            thumb.t_cmp_imm(index, 22)
            + b"\x02\xd3"
            + thumb.t_movs_imm(result, 0)
            + instructions[2:]
            + thumb.t_bx_lr()
            + instructions
            + thumb.t_bx_lr()
        )
        if len(stub) != STUB:
            raise ValueError("Invalid camera correction reader")
        yield start, vm["oncam_" + key + "_tbl_va"], instructions, stub


def reserve(body, did, value, undo=False):
    free = []
    for start, load, old, stub in space(did):
        pos = start - BASE
        site = load - BASE
        if not (value & 1):
            branch = thumb.t_bl(load, start)
            if body[site : site + 4] != (branch if undo else old):
                raise ValueError("Unexpected camera correction reader")
            body[site : site + 4] = old if undo else branch
        else:
            # The enhanced path omits the camera bias altogether.
            stub = bytes(STUB)
            if body[site : site + 4] != thumb.t_nop() * 2:
                raise ValueError("Unexpected enhanced camera correction reader")
        if undo:
            if body[pos : pos + STUB] != stub:
                raise ValueError("Damaged camera correction reader")
            body[pos : pos + BLOCK] = bytes(BLOCK)
        else:
            if body[pos : pos + BLOCK] != bytes(BLOCK):
                raise ValueError("Expected zero camera corrections")
            body[pos : pos + STUB] = stub
        free.append(start + STUB)
    return tuple(free)
