"""Bindings for the 350 four-digit group editor and its settings writes."""

import struct

from families import cm0_dfuse as thumb
from families import m0_segment_code, m0_segment_p_code, segment_c
from families.panel_image import BASE

F, R = 0x08000000, 0x20000000
WORK = R + 0xD00
# Settings poll, cold boot, EEPROM program, pending byte, record family.
# EEPROM[0..49] and the 52-byte P record remain under the native writer.
BOARDS = {
    "tt350f": (0xB54C, 0xA4E8, 0x56B0, 0xC4, 1),
    "tt350n": (0xAE10, 0x9F7C, 0x5274, 0xAE, 2),
    "tt350o": (0xB2E0, 0xA800, 0x5908, 0xB8, 3),
    "tt350p": (0x9D18, 0xA8F8, 0, 0x21E, 4),
    "tt350s": (0xB488, 0xA64C, 0x5950, 0xBE, 5),
    "v350f":  (0xB698, 0xA634, 0x5704, 0x1C0, 6),
    "v350n":  (0xAFA0, 0xA108, 0x52E8, 0xB2, 7),
    "v350o":  (0xB458, 0xA97C, 0x5958, 0xBA, 8),
    "v350s":  (0xB640, 0xA810, 0x59F8, 0xBA, 9),
    "tt350c": (0xBA34, 0xAA80, 0x5C7C, 0xB2, 10),
    "v350c":  (0xBBA4, 0xABF4, 0x5CFC, 0xD0, 11),
}
PROGRAM = 1 << 8


def module(did):
    return m0_segment_p_code if did == "tt350p" else m0_segment_code


def size(did):
    return len(module(did).CODE) if did in BOARDS and did not in segment_c.ROWS else 0


def rows(did, value):
    return (15 if value & PROGRAM else 7) if did in BOARDS else 0


def hooks(did):
    tick, boot, write, _, _ = BOARDS[did]
    if did == "tt350p":
        return {
            "foreground": (tick + 2, 0xB95C),
            "read_slot": (boot + 30, 0x59E8),
            "changed": (tick + 18, 0xD72C),
            "finish_slot": (0x5A80, 0x6B64),
        }
    return {"foreground": (tick + 2, tick - 52), "read_slot": (boot + 4, write - 12)}


def calls(did, body, start, report=None, *, undo=False):
    address = start - size(did)
    for label, (where, original) in hooks(did).items():
        site = F + where
        pos = site - BASE
        before = thumb.t_bl(site, F + original)
        target = (segment_c.LABELS[did][label] if did in segment_c.ROWS
                  else address + module(did).OFFSETS[label])
        after = thumb.t_bl(site, target)
        if undo:
            before, after = after, before
        if body[pos:pos+4] != before:
            raise ValueError(f"Unexpected {did} settings call {label}")
        body[pos:pos+4] = after
        if report is not None:
            report.append(dict(addr=site, offset=pos, before=before.hex(" "), after=after.hex(" "),
                               desc="C.Fn " + label))


def install(self, body, start, cfg, value, first, tx, names, locations, report):
    did = self.did
    if did in segment_c.ROWS:
        segment_c.place(self, body, value, report)
        address, code = BASE, body
        offsets = {name: pc - BASE for name, pc in segment_c.LABELS[did].items()}
    else:
        image = module(did)
        address = start - len(image.CODE)
        offsets, code = image.OFFSETS, bytearray(image.CODE)
    for old, new in (("inc", "inc"), ("dec", "dec"), ("render", "menu"), ("reset", "clear")):
        struct.pack_into("<I", code, offsets["old_" + new], start + names[old] + 1)
        locations[old] = address + offsets[new]
    _, _, write, dirty, family = BOARDS[did]
    io = hooks(did)
    spec = self.spec
    ident = spec.settings_base + (spec.cfn_id_idx if self.p else spec.id_idx)
    options = 3 | 64 | (128 if value & PROGRAM else 0)
    struct.pack_into(
        "<19IH3B", code, offsets["profile"], WORK, cfg["index"], cfg["blink"], cfg["mode"],
        cfg["groups"], cfg["policy"], R + 0xFF0, cfg["block"], cfg["meter"], cfg["buffer"] - 6,
        R + dirty, cfg["index"] + 10 + int(did.endswith("f")), ident,
        cfg["segment"], cfg["digit"], tx + 1, F + io["foreground"][1] + 1,
        F + io["read_slot"][1] + 1, F + write + 1 if write else 0,
        0xB900 | family, first, options, value & 4,
    )
    calls(did, body, start, report)
    if code is body:
        return
    body[address - BASE : start - BASE] = code
    if report is not None:
        report.append(dict(addr=address, offset=address - BASE, before="", after=f"+{len(code)} B",
                           desc="C.Fn 分组灯光、变焦和三组手动预设"))
