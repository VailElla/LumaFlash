"""TT350/V350 bindings for the shared meter. Only wrap digital main calls."""
import struct

import tcm
from . import cm0_dfuse as thumb, segment_tcm_code, segment_tcm_c_code
from . import mode_space, segment_timer_code, segment_timer_f0_code, segment_tcm_ten_code
from .mode_space import F, BASE, Region

# Normal main, optional HSS main, and optional preloaded FIFO release.
MAINS = {
    "v350c": (0x476E, 0, 0), "tt350c": (0x46E2, 0, 0),
    "tt350p": (0x3E74, 0x3D9C, 0),
    "tt350f": (0x3FDC, 0x3FAE, 0xA85C), "v350f": (0x405C, 0x402E, 0xA9A8),
    "tt350n": (0x3EA4, 0x3ED6, 0xA4B4), "v350n": (0x3F26, 0x3F58, 0xA638),
    "tt350o": (0x426A, 0x41C0, 0), "v350o": (0x42EA, 0x423E, 0),
    "tt350s": (0x41E8, 0x4102, 0), "v350s": (0x42C0, 0x41DC, 0),
}
TIMER = {"tt350f": 0x80CE, "v350f": 0x8116, "tt350p": 0x81A6,
         "tt350c": 0x85B8, "v350c": 0x863C}
IRQ = (
    "4dc40073c0f78b1022c43846b164f1298a266acdd33138cbeeb21c36e300e9ae",
    "677edeb2caac7e42294ea01678148d030a1d92927c5db2c8f26734ec06de70c8",
    "0194d5eb4544589ddaf5233c96feac314961f52cd4f8016e831fc1b31e179645",
)


def timer(did, rom):
    from hashlib import sha256

    f0 = did.endswith("p")
    pc = F + TIMER[did]
    limit = 354 if f0 else 294
    module = segment_timer_f0_code if f0 else segment_timer_code
    out = Region(pc, limit, b"")
    if rom is not None:
        if sha256(rom[out.span()]).hexdigest() != IRQ["cfp".index(did[-1])]:
            raise ValueError(f"Unexpected {did} timer body")
        for i in range(0, limit-3, 2):
            dest = mode_space._dec_bl(rom, pc+i)
            if dest and rom[dest-BASE:dest-BASE+2] != bytes.fromhex("7047"):
                raise ValueError(f"{did}: timer callback is active")
    if pc & 2:
        out.put(thumb.t_nop())
    out.put(module.CODE)
    return out


def size(did):
    if did not in MAINS:
        return 0
    return {"v350c": 0, "tt350c": 284, "tt350f": 776, "v350f": 776, "tt350p": 176}.get(did, 1012)


def place(panel, body, tail, offsets, row, edit, undo, start, wire, rom):
    from . import segment_panel_code as asm
    from .segment_panel import SHOE
    did = panel.did
    if did not in MAINS:
        return offsets["dial_entry"]
    module = (segment_tcm_c_code if did.endswith("c") else
              segment_tcm_ten_code if did in TIMER else segment_tcm_code)
    region = Region(tail - size(did), size(did), b"")
    parts = [region]
    capture = commit = convert = region
    if did in TIMER:
        irq = timer(did, rom)
        parts.append(irq)
        if did == "tt350p":
            clock, _ = mode_space.banks(did, rom)
            capture, convert, region = irq, clock, clock
            parts.append(clock)
        else:
            commit = irq
    canon = did.endswith("c")
    if canon:
        from . import segment_boot
        commit, capture, project, wrap, table = segment_boot.layout(did, rom, edit, irq, region)
        parts.extend([commit, capture, project, wrap, table])
        convert = irq
        region = commit
    cfg = region.cursor
    region.put(struct.pack("<II", offsets["profile"], offsets["dial_entry"] | 1)
               + tcm.compact_profile(did, row))
    code = module.CODE.replace(struct.pack("<I", F + 0xABC0), struct.pack("<I", cfg))
    cut, end = module.OFFSETS["commit"], module.OFFSETS["convert"]
    observe = capture.put(code[:cut])
    publish = commit.put(code[cut:module.OFFSETS.get("project", end)])
    if canon:
        dest = project.put(code[module.OFFSETS["project"]:end])
        body_code = bytearray(code[end:])
        if body_code[128:132] != thumb.t_bl(BASE+end+128, BASE+module.OFFSETS["project"]):
            raise ValueError("Unexpected 350-C TCM projection")
        body_code[128:132] = thumb.t_bl(convert.cursor+128, dest)
        apply = convert.put(body_code)
        if did == "v350c":
            irq.put(segment_boot.pins(segment_boot.CONFIG))
    else:
        apply = convert.put(code[end:])
    for site, driver in zip(MAINS[did][:2], (SHOE[did][4], MAINS[did][2] or SHOE[did][4])):
        if not site:
            continue
        pc = F + site
        edit(pc, thumb.t_bl(pc, F + driver), thumb.t_bl(pc, region.cursor))
        region.put(b"\x10\xb5")  # PUSH {r4,lr}
        region.put(thumb.t_bl(region.cursor, F + driver))
        region.put(thumb.t_bl(region.cursor, publish))
        region.put(b"\x10\xbd")
    if canon:
        region = wrap
    pc = start + asm.OFFSETS["wire"]
    edit(wire, thumb.t_bl(wire, pc), thumb.t_bl(wire, region.cursor))
    region.put(b"\x1f\xb5")
    region.put(thumb.t_bl(region.cursor, observe))
    region.put(b"\x0f\xbc")
    region.put(thumb.t_bl(region.cursor, pc))
    region.put(b"\x10\xbd")
    for part in parts:
        if not undo:
            body[part.span()] = part.image()
        elif part.address < tail - size(did):
            from .mode_segment import reference
            body[part.span()] = reference(panel)[part.span()]
    return apply
