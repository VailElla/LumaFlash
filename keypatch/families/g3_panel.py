"""Independent controls on V860II-N V2.0. The G1 version uses a different MCU."""

from __future__ import annotations

import hashlib
import struct

import common
import tcm

from families import cm0_flash as family
from families import g3_panel_code as asm, head_thumb, mode_dot
from families import m0_g3_dial_code as dial

F = 0x08000000
RAM = 0x200000F0
LIMIT = 0x0801F000  # First settings bank. Firmware and records never share a page.
SIZE = ((len(asm.CODE) + len(dial.CODE) + mode_dot.EXTRA + head_thumb.EXTRA + 8 + 31) // 32) * 32
PROGRAM = 16
WORK = 0x20001700
# Check the output of the preceding patch, not just the input. The last
# two calls only exist in a build with extended manual steps.
HOOKS = {
    "group_next": (0xC806, "1048032c"),
    "group_prev": (0x5614, "56480178"),
    "group_inc": (0xC1DA, "5d48f3e7"),
    "group_pack": (0x4DFC, "0022ca70"),
    "address": (0xF368, "09339842"),
    "optical_cycle": (0x1242E, "521cd2b2"),
    "pin": (0x82F6, "20480078"),
    "fire": (0x8354, "00f068fb"),
    "front": (0x13C1E, "fcf743fe"),
    "high": (0x13C30, "fcf7d8ff"),
    "render": (0x43AE, "00990822"),
    "dec": (0x516C, "0af0acf8"),
    "inc": (0xBD3E, "03f0c8fa"),
    "save": (0x4ED0, "0af00afa"),
    "load": (0xE910, "00f0effc"),
    "reset": (0x3012, "0cf079f9"),
    "clear": (0xCBDA, "02f09cfb"),
    "wire": (0xE5C4, "03f0eefd"),
    "receive": (0xF36E, "f7f7d7fa"),
    "dim": (0x5272, "09f0d8ff"),
    "bright": (0xBE32, "03f006fa"),
    "foreground": (0xD3DE, "02f065ff"),
    "changed": (0xD3FC, "06f0b4fa"),
    "read_slot": (0xE8F2, "faf71df8"),
    "finish_slot": (0x89C8, "01f0daf9"),
    "factory": (0xCB46, "f6f763fa"),
}


def flags(opts):
    return (PROGRAM if opts.get("led_mgr") else 0) | (4 if opts["unlock_1024"] else 0) | (
        8 + int(opts["tx_id"]) if opts["anti_replay"] else 0
    )


def detect(mask):
    return {
        "unlock_1024": bool(mask & 4),
        "anti_replay": bool(mask & 8),
        "tx_id": str(mask & 3),
        "led_mgr": bool(mask & PROGRAM),
    }


def dial_image(start, mask, spec, data, key):
    """G3 uses six ticks per stop, a separate M enable and bottom-up glyphs."""
    if hashlib.sha256(dial.CODE).hexdigest() != dial.SHA256:
        raise ValueError("G3 dial module differs from the checked build")
    code = bytearray(dial.CODE)
    labels = dial.OFFSETS
    for label in ("inc", "dec", "menu", "clear"):
        old = "render" if label == "menu" else label
        struct.pack_into("<I", code, labels["old_" + label], start + asm.OFFSETS[old] + 1)
    # Role, camera, contact, radio and flash-service guards mirror the
    # native control paths. Group rows begin one byte past the local head.
    r = 0x20000000
    fields = (
        WORK, r+0x42E, r+0x42F, r+0x430, r+0x431, r+0x1030, RAM, r+0x476,
        r+0x402, r+0x40E, r+0x446, 0, r+0x497, r+0x47A, r+0x46C, r+0x455, r+0x4D1,
        r+0x4FB, r+0x7E4, r+0xF64, r+0x39C, F+0x64C5, F+0xE5B1, F+0x102AD,
        F+0x13969, F+0x8931, F+0x3011, F+0x9D95, F+0x9D81,
        0x4C46D3DC, 15 + int(bool(mask & 4)), mask & 4, 0, 67 | (128 if mask & PROGRAM else 0), 60,
    )
    struct.pack_into("<31I4B", code, labels["profile"], *fields)
    tcm.dial_profile(code, labels, "v860iin_g3", 0x2000042A, start + asm.OFFSETS["wire"],
                     F + 0xE6DC, F + 0x121D0)
    mode_dot.attach(code, data, start + len(asm.CODE), dial, key=key, secure=mask & 8,
                    station=mask & 3, digest=spec.device["sha256"], mode=spec.key_flag_addr,
                    fifo=spec.anti_replay.tx_buf_addr, sync=spec.sync_fn, inc=F + 0xBD68)
    return bytes(code)


def _head(start):
    entry = start + len(asm.CODE) + len(dial.CODE) + mode_dot.EXTRA
    return head_thumb.dial_program("v860iin_g3", entry, RAM, 0x20000455, 0x20000431)


def ops(start, mask):
    yield from _head(start)[1]
    low = bool(mask & 4)
    for name, (offset, old) in HOOKS.items():
        if name in ("dim", "bright") and not low:
            continue
        addr = F + offset
        label = {"render": "menu", "wire": "meter_wire"}.get(name, name)
        dest = (start + len(asm.CODE) + dial.OFFSETS[label] if label in dial.OFFSETS
                else start + asm.OFFSETS[name])
        yield addr, bytes.fromhex(old), family.t_bl(addr, dest)
    for offset, dest, label in zip(tcm.DIAL_MAINS["v860iin_g3"], (0xE6DC, 0x121D0),
                                   ("meter_normal", "meter_fast"), strict=True):
        addr = F + offset
        yield addr, family.t_bl(addr, F + dest), family.t_bl(addr, start + len(asm.CODE) + dial.OFFSETS[label])
    # Native key and encoder continuations. Keep all three receive screens.
    yield F + 0xC80A, bytes.fromhex("0470"), bytes.fromhex("f0bd")
    yield F + 0x5618, bytes.fromhex("0129"), family.t_b(F + 0x5618, F + 0x56FC)
    for offset in (0x7ADE, 0x8024, 0x8070):
        addr = F + offset
        yield addr, family.t_bl(addr, F + 0x5EE0), family.t_bl(addr, start + asm.OFFSETS["group_draw"])
    # The native unpacker is a leaf. Preserve LR and the next word transfer.
    addr = F + 0x14628
    yield (addr, bytes.fromhex("484bc2781a70ca680260"),
           b"\x00\xb5" + family.t_bl(addr + 2, start + asm.OFFSETS["group_unpack"]) + bytes.fromhex("08bc9e46"))
    site = start + len(asm.CODE) + len(dial.CODE)
    for addr, expected, offset in ((0x5196, "0a23fbe7", mode_dot.BACK),
                                   (0xBD66, "01700a29", mode_dot.FAST),
                                   (0xF35E, "c04b5028", mode_dot.RECEIVE)):
        yield F + addr, bytes.fromhex(expected), family.t_bl(F + addr, site + offset)


def install(spec, data, mask, key, report=None):
    start = spec.base + spec.image_size
    if (len(data) != spec.image_size or start != 0x08016B60
            or start + SIZE > LIMIT or mask & ~31 or int.from_bytes(data[:4], "little") > WORK
            or any(WORK <= v < WORK + 256 or start < v < start + SIZE
                   for (v,) in struct.iter_unpack("<I", data))):
        raise ValueError("G3 panel outside the application area")
    out = bytearray(data)
    for addr, old, new in ops(start, mask):
        i = addr - spec.base
        if out[i : i + len(old)] != old:
            raise ValueError(f"V860II-N G3 panel conflict at {addr:#x}")
        out[i : i + len(new)] = new
        if report is not None:
            report.append(
                {
                    "addr": addr,
                    "offset": i,
                    "before": old.hex(),
                    "after": new.hex(),
                    "desc": "G3 C.Fn / TX / RX",
                }
            )
    code = bytearray(asm.CODE)
    code[asm.OFFSETS["compiled"]] = 11 | (mask & 4)
    code.extend(dial_image(start, mask, spec, data, key))
    code.extend(_head(start)[0])
    out.extend(code.ljust(SIZE - 8, b"\xff"))
    out.extend(struct.pack("<6sBB", b"PG3V02", mask, mask ^ 255))
    if report is not None:
        report.append(
            {
                "addr": start,
                "offset": len(data),
                "before": "",
                "after": f"{SIZE} B",
                "desc": "G3 C.Fn TX STD/LIN, RX AUT/STD, PIN, OPT"
                + (", LOW" if mask & 4 else ""),
            }
        )
    return bytes(out)


def apply(spec, source, key, options):
    opts = common.normalize_options(spec.device, options)
    body, report = family.apply(spec, source, key, options=opts)
    return install(spec, body, flags(opts), key, report), report


def verify(spec, patched, key, options):
    if len(patched) != spec.image_size + SIZE:
        return [(False, "V860II-N G3 application length")]
    mask = patched[-2]
    opts = common.normalize_options(
        spec.device, detect(mask) if options is None else options
    )
    data = bytearray(patched[: spec.image_size])
    for addr, old, _ in ops(spec.base + len(data), mask):
        i = addr - spec.base
        data[i : i + len(old)] = old
    if flags(opts) != mask or install(spec, data, mask, key) != patched:
        return [(False, "V860II-N G3 panel or build settings changed")]
    return [(True, f"V860II-N G3 C.Fn TX/RX/PIN/OPT, {SIZE} B")] + family.verify(
        spec, bytes(data), key, options=opts
    )
