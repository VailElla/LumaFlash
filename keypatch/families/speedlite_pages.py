"""Attach the dial pages below the two native settings sectors."""
from __future__ import annotations

import hashlib
import struct

from . import m0_dial_code as dial, speedlite_menu
from .speedlite_menu import BASE, word

SETTINGS = 0x0801F000
WORK = 0x20001700
PROGRAM = 128
# Foreground settings service. Its first call advances the delayed-save counter.
TICK = {
    "v1c": 0xE9A0, "v1f": 0xDB94, "v1n": 0xD428, "v1o": 0xD2E4, "v1p": 0xD6CC, "v1s": 0xD7EC,
    "v1proc": 0xF140, "v1prof": 0xE468, "v1pron": 0xDC78, "v1proo": 0xDBC4, "v1pros": 0xE020,
    "v860iiic": 0xEAF4, "v860iiif": 0xDE60, "v860iiin": 0xD634, "v860iiio": 0xD54C, "v860iiis": 0xD9C8,
}


def rows(led):
    return 15 if led else 7


def output_size(spec):
    size = spec["image_size"] + len(dial.CODE)
    if spec["id"] not in TICK or size % 4 or BASE + size > SETTINGS:
        raise ValueError("Dial pages do not fit before settings")
    return size


def detected(image, spec):
    return bool(image[spec["image_size"] + dial.OFFSETS["profile"] + 126] & PROGRAM)


def attach(spec, rom, dm, ext, patches, led, low):
    from speedlite_cm0_native_ttl import _dec_ldr_pc
    from .cm0_speedlite import _dec_bl, _t_bl

    def raw(va, count):
        return rom[va - BASE:va - BASE + count]

    def literal(va):
        pair = _dec_ldr_pc(rom, va)
        if not pair:
            raise ValueError(f"Expected load at {va:#x}")
        return pair[1]

    def target(va):
        func = _dec_bl(rom, va)
        if not func or not BASE <= func < end:
            raise ValueError(f"Expected application call at {va:#x}")
        return func

    def redirect(site, key):
        old = target(site)
        patches.append((site, _t_bl(site, old), _t_bl(site, end + offsets[key]), "C.Fn " + key))
        return old | 1

    end = BASE + len(rom)
    code, offsets = bytearray(dial.CODE), dial.OFFSETS
    if (hashlib.sha256(code).hexdigest() != dial.SHA256 or len(rom) + len(code) != output_size(spec)
            or word(rom, BASE) > WORK or WORK + 80 > 0x20001800
            or any(WORK <= v < WORK + 80 or end < v < end + len(code)
                   for (v,) in struct.iter_unpack("<I", rom))):
        raise ValueError("Unexpected menu workspace or image boundary")
    did = spec["id"]
    tick = 0x08000000 + TICK[did]
    boot = ext["fl_caller"] - 0x3C
    write = target(target(tick + 62) + 40)
    if (raw(tick, 2) != b"\x70\xb5" or raw(tick + 8, 4) != bytes.fromhex("01780129")
            or raw(tick + 50, 4) != bytes.fromhex("142803d3")
            or raw(write + 40, 8) != bytes.fromhex("641ce4b2122cefd3")
            or literal(write + 10) != ext["fl_src"] or literal(boot + 26) != SETTINGS
            or literal(tick + 40) != literal(write + 8)):
        raise ValueError("Unexpected settings writer layout")
    reset = target(boot + 126)
    reset_calls = [BASE + i for i in range(0, len(rom) - 3, 2)
                   if rom[i + 1] & 0xf8 == 0xf0 and _dec_bl(rom, BASE + i) == reset]
    if len(reset_calls) != 2 or reset_calls[-1] != boot + 126:
        raise ValueError("Unexpected reset layout")
    # A blank-settings boot already initialized the new RAM while scanning
    # slots. Only the front-panel CLEAR needs to schedule an empty write.
    redirect(reset_calls[0], "factory")
    irq = word(rom, BASE + 21 * 4) & ~1
    contact = literal(irq + (0x14 if did[-1] in "fp" else 0x12))
    first_group = int(not ext["is_canon"])
    send = ext["rf_tx_a9"]
    if raw(send + 12, 2) != bytes((10 - first_group, 0x30)):
        raise ValueError("Unexpected group conversion")
    cache = literal(ext["tx_diff_st_site"] - 2) + ext["tx_cache_off"]
    # The old handlers keep all existing options, including CENTER.
    # Route the three calls through the new first-row check.
    sites = {ext["inc_wrap"] - 34: "inc", ext["dec_wrap"] - 32: "dec", ext["hdr_end"]: "menu"}
    limits = {ext["inc_wrap"], ext["dec_wrap"]}
    previous = set()
    font = (word(rom, spec["draw_glyph16"] + 96) + 3) & ~3
    for i, (addr, before, after, desc) in enumerate(patches):
        if addr in sites:
            name = sites.pop(addr)
            old = font + speedlite_menu.blob.OFFSETS[name]
            if after != _t_bl(addr, old):
                raise ValueError("Unexpected dial handler")
            struct.pack_into("<I", code, offsets["old_" + name], old | 1)
            after = _t_bl(addr, end + offsets[name])
        elif addr in limits:
            limits.remove(addr)
            previous.add(after[0])
            after = bytes([after[0] + rows(led)])
        else:
            continue
        patches[i] = (addr, before, after, desc)
    if sites or limits or len(previous) != 1:
        raise ValueError("Incomplete menu linkage")
    first = previous.pop() + 1
    flags = spec["settings_base"] + speedlite_menu.FLAG
    fields = ext["shoot_storage"][-1]
    args = (
        WORK, spec["cfn_open_ram"], spec["val_edit_ram"], spec["cfn_idx_ram"], spec["cfn_idx_ram"] + 1,
        spec["settings_base"], flags, literal(tick + 6), fields[3] - 1, fields[0], fields[5],
        0x200000FC, spec["busy_ram"], contact, contact - 14, ext["nttl_ttl_ram"] - 1,
        literal(tick + 14), cache, dm["fb_addr"], ext["fl_src"], literal(write + 8) + 4,
        spec["draw_glyph16"] | 1, send | 1, redirect(tick + 2, "foreground"),
        redirect(tick + 32, "changed"), redirect(boot + 30, "read_slot"), reset | 1,
        target(write + 26) | 1, redirect(write + 48, "finish_slot"),
        0x4c460000 | TICK[did], first,
        4 if low else 0, first_group, 4 - first_group | 64 | (PROGRAM if led else 0), 100,
    )
    struct.pack_into("<31I4B", code, offsets["profile"], *args)
    return bytes(code)
