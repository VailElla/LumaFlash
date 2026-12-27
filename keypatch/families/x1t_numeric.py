"""Board-specific code placement and guards for numeric X1T Fn pages."""
from __future__ import annotations

import hashlib

import fri
from . import g1_fri as avr, x1tn_pages_code, x1ts_pages_code

MODULES = {"x1tn": x1tn_pages_code, "x1ts": x1ts_pages_code}
TICKS = {"x1tn": (0xA2FC, 0x69B2), "x1ts": (0x73D4, 0x43E2)}
PROGRAM = 8
# Fingerprints of the unmodified scale routines. These are the only parts of
# the original image that do not remain recoverable from the patch footer.
SCALES = {
    "x1tn": (
        "b7783c1e1af7f5990d75ad99a5cb88330101d69ed30565a022cba6ae75eeb463",
        "34de735f820e66a3af1921cc8e69c5bacf07fe3d5779dc80cf1c3f3d52e204ce",
        "f02b4e3404c6f8371684ebb8111e8866393f5ea9dcc9a7edc7cf4d87a3540b8a",
    ),
}
# Digest after reverting the base builder and zeroing only those ranges.
REST = {
    "x1tn": "e156192676ba6557fb1867fc0d99c77571f2ddcda1f3fa4af05089c0ca212175",
    "x1ts": "d07c2c5fb7e428abe14915edecd27f2c1f783cb381ba2cdf6280ec3e7b01fd07",
}


def replacements(did):
    m = MODULES.get(did)
    if not m:
        return
    for i, (start, end, body) in enumerate(m.ROWS):
        code = avr._avr_ldi(20, i) + avr._avr_jmp(m.ROWS[0][0] + 6) + body
        if len(code) > end-start:
            raise ValueError("X1T scale placement overflow")
        yield start, end, code.ljust(end-start, b"\xff"), SCALES[did][i]


def fit(spec, data, report=None):
    did = spec["id"]
    if did not in SCALES:
        return data
    rom = bytearray(fri.unpack_fri(data)["payload"])
    for start, end, new, digest in replacements(did):
        if hashlib.sha256(rom[start:end]).hexdigest() != digest:
            raise ValueError("Unexpected X1T compensation scale")
        if report is not None:
            report.append({"addr": start, "offset": start, "desc": "X1T compensation / Fn pages",
                           "before": digest, "after": hashlib.sha256(new).hexdigest()})
        rom[start:end] = new
    return fri.repack_fri(data, bytes(rom))


def check(spec, base, key, opts):
    did = spec["id"]
    if did not in MODULES:
        return
    actual = fri.unpack_fri(base)["payload"]
    unpatched = bytearray(avr._unpatch_payload(spec, actual, key, opts))
    for start, end, new, _ in replacements(did):
        if actual[start:end] != new or unpatched[start:end] != new:
            raise ValueError("Incorrect X1T scale or overlapping base patch")
        unpatched[start:end] = bytes(end-start)
    if hashlib.sha256(unpatched).hexdigest() != REST[did]:
        raise ValueError("X1T bytes outside approved regions changed")


def size(spec):
    m = MODULES.get(spec["id"])
    if not m:
        return 1120
    end = m.ENTRY + len(m.CODE) + 192
    return (end - spec["payload_size"] + 15) & ~15


def invoke(a, did, mask, action):
    a.emit(avr._avr_ldi(22, 134 if mask & PROGRAM else 6))
    a.emit(avr._avr_ldi(24, action) + avr._avr_call(MODULES[did].ENTRY))


def edit(a, e, did, first, mask):
    a.emit(avr._avr_cpi(24, first+3))
    a.brcs("toggle_preference")
    a.emit(avr._avr_push(25))
    a.emit(avr._avr_ldi(22, 134 if mask & PROGRAM else 6))
    a.emit(avr._avr_mov(24, 25) + avr._avr_inc(24) + avr._avr_call(MODULES[did].ENTRY))
    a.emit(avr._avr_pop(25))
    a.rjmp("return_edit")
    a.label("toggle_preference")


def draw(a, e, did, first, mask, ver):
    a.emit(avr._avr_cpi(30, first+3))
    a.brcs("draw_preference_" + ver)
    invoke(a, did, mask, 3)
    if ver == "v1":
        a.emit(avr._avr_movw(28, 24) + avr._avr_jmp(e["cfn_disp_v1_draw"]))
    else:
        glyph = avr._avr_call(e["draw7_v2_fn"])
        a.emit(avr._avr_push(25) + avr._avr_ldi(22, 8) + glyph)
        a.emit(avr._avr_pop(24) + avr._avr_ldi(22, 10) + glyph)
        a.emit(avr._avr_jmp(e["cfn_disp_v2_done"]))
    a.label("draw_preference_" + ver)


def finish(a, ops, rom, did, mask):
    site, old = TICKS[did]
    if rom[site:site+4] != avr._avr_call(old):
        raise ValueError("X1T foreground service changed")
    ops[site] = avr._avr_call(a.pc)
    a.emit(avr._avr_call(old))
    invoke(a, did, mask, 4)
    a.emit(avr._avr_ret())
    body = a.link()
    m = MODULES[did]
    if len(rom) + len(body) > m.ENTRY:
        raise ValueError(f"X1T overlap at menu entry, need {len(body)} bytes")
    return body.ljust(m.ENTRY-len(rom), b"\xff") + m.CODE
