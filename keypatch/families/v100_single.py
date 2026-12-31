"""Build a single V100 main-CPU image from five verified target definitions.

The O *memory layout* is shared by the application, not the shoe firmware.
All five boot identity checks are copied from their own verified inputs.
Only their RAM references are linked to the common layout. The original
full-word comparisons and the native mismatch/error path remain intact.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import struct

import common
import display_version
import devices
import v100_image
from v100_image import SHOE, SIZE
from devices import v100_thiery_delta
from . import cm4_v100, v100_contact as contact
from .cm4_v100 import BASE, T2Asm, _t_bl, _t_bw

# O has the majority initial SP, M + A-D native rows, on-demand manual
# timing (no idle task needed) and no Sony/Canon camera exceptions.
# Its ordinary M power tables, pins and protection routines are checked
# against *each* other input in verify_v100_single.py.
LAYOUT = "v100o"
SELECTOR = 0x080E8400
RECORDS = 0x080E8800
RECORD_END = 0x080E9400
FILENAME = f"V100_SingleContact_LumaFlash_v100_{display_version.TEXT}.bin"
# Firmware-only build mode. Individual test carriers aren't offered for
# selection as universal images in the public five brand registries.
_INTERNAL = {"id": "single_contact", "type": "bool", "default": False}


def _slice(raw, address, size):
    start = address - BASE
    if start < 0 or start + size > len(raw):
        raise ValueError(f"V100 out of bounds: {address:#x}")
    return raw[start:start + size]


def _expect(raw, address, expected):
    if _slice(raw, address, len(expected)) != expected:
        raise ValueError(f"V100 incompatible instruction or data at {address:#x}")


def _boot(raw, did):
    """Get the original code followed by six aligned PC-relative words."""
    spec = contact.STARTUP[did]
    _expect(raw, spec.call, _t_bl(spec.call, spec.identify))
    _expect(raw, spec.call + 0x40, _t_bl(spec.call + 0x40, spec.shoe_update))
    size = 0x34 if did == "v100c" else 0x30
    code = _slice(raw, spec.identify, size)
    literals = struct.unpack("<6I", _slice(raw, spec.identify + size, 24))
    if (literals[0] != contact.IDENTITY or literals[5] != spec.word or
            literals[4] != contact.BOARDS[did].busy - 4 or
            not all(0x20000300 <= a < 0x20000600 for a in literals[1:5]) or
            not code.endswith(bytes.fromhex("884204bf7b2010707047"))):
        raise ValueError(f"{did}: incompatible boot profile")
    return code, literals


def _selector(profiles):
    a = T2Asm(SELECTOR)
    a.ldr_lit(0, contact.IDENTITY)
    a.ldr_i(0, 0, 0)
    for did, (_, words) in profiles.items():
        a.ldr_lit(1, words[5])
        a.cmp_r(0, 1)
        a.bcond_w("eq", did)
    # A missing, truncated or foreign tag takes the stock mismatch path.
    # The original comparator leaves the valid byte clear (native E9).
    a.bw_abs(contact.STARTUP[LAYOUT].identify)
    a.flush_pool()
    ram = profiles[LAYOUT][1][1:5]
    for did, (routine, words) in profiles.items():
        a.align(4)
        a.label(did)
        a.emit(routine)
        a.emit(struct.pack("<6I", words[0], *ram, words[5]))
    # The two short commands trade lengths between stock layouts. At
    # both length stores r0 still holds the command, r6 is the O parser
    # state and r1 must survive. Keep the native checksum seeds and ACK.
    length = a.label("shoe_length")
    a.ldr_lit(2, contact.IDENTITY)
    a.ldr_i(2, 2, 0)
    for did, (_, words) in profiles.items():
        a.ldr_lit(3, words[5])
        a.cmp_r(2, 3)
        a.bcond("eq", f"four_{contact.LINKS[did].four_byte}")
    # An unknown boot word may not select a frame layout.
    from .shutter import SITES
    a.bw_abs(SITES[LAYOUT].done)
    for cmd in (0xB1, 0xB2):
        a.label(f"four_{cmd}")
        a.cmp_i(0, cmd)
        a.bcond("eq", "long_frame")
        a.b("short_frame")
    a.label("long_frame")
    a.movs_i(0, 4)
    a.b("store_length")
    a.label("short_frame")
    a.movs_i(0, 3)
    a.label("store_length")
    a.strb_i(0, 6, 0x1A)
    a.bx_lr()
    a.flush_pool()
    code = a.finalize()
    if len(code) > RECORDS - SELECTOR:
        raise ValueError("V100 boot adapter overflow")
    return code, length


def sources(inputs):
    sources = {}
    for did in contact.STARTUP:
        device = devices.load(did)
        stock = (Path(inputs) / device.DEVICE["image"]).read_bytes()
        rc9 = v100_thiery_delta.apply_v100_baseline(did, stock)
        if _boot(stock, did) != _boot(rc9, did) or stock[SHOE:] != rc9[SHOE:]:
            raise ValueError(f"{did}: unexpected change in shoe or boot interface")
        sources[did] = rc9
    return sources


def carrier(did, rc9, key, *, gr=True, verify=False):
    """Reference build for the per-layout emulator and common linker."""
    mod = devices.load(did)
    config = dict(mod._APPLY_DEVICE, options=[*mod._APPLY_DEVICE["options"], _INTERNAL])
    options = dict(cm4_v100.rc9_overlay_options(mod.DEVICE, {"tx_gr_scroll": gr}), single_contact=True)
    raw, _ = cm4_v100.apply_spec(mod.SPEC, config, rc9, key, options)
    if verify:
        results = cm4_v100.verify_spec(mod.SPEC, config, raw, key, options)
        bad = [reason for ok, reason in results if not ok]
        if not results or bad:
            raise ValueError(f"{did}: invalid X-sync carrier {bad}")
    return raw


def _records():
    from .shutter_code import RECORD_MODULE
    from .v100_gr_hooks import HOOKS
    from .v100s_gr_code import VARIANTS

    labels, digest, code = RECORD_MODULE
    if (labels.keys() != {"record_pack", "record_load"} or
            not 0 < len(code) <= RECORD_END - RECORDS or
            hashlib.sha256(code).hexdigest() != digest or
            any(a & 1 or not RECORDS <= a < RECORDS + len(code) for a in labels.values())):
        raise ValueError("Invalid V100 settings adapter")
    yield RECORDS, b"\xff" * len(code), code
    # RC9 uses a single RAM byte both as live step state and as byte 78
    # in its write buffer. S stores that field at 79. Keep live state in
    # separate cleared RAM so multiple saves cannot feed TCM into RC9.
    status = devices.load(LAYOUT).SPEC.ext_sl.ext_sram
    yield 0x0807EAB0, struct.pack("<I", 0x2000105E), struct.pack("<I", status + contact.LATCH + 12)
    for address, _, kind, name in HOOKS[LAYOUT]:
        if name in ("gr_load", "gr_pack"):
            branch = _t_bl if kind == "bl" else _t_bw
            target = VARIANTS[LAYOUT][0][name]
            yield address, branch(address, target), branch(address, labels[name.replace("gr_", "record_")])


def _display_labels():
    # The common image must not report the layout donor as the mounted shoe.
    # These fixed, terminated UI strings are unrelated to identity and radio data.
    for offset, original, replacement in (
        (0x414B3, "V100 O", "V100 M"),
        (0x414F6, "V100 O", "V100 M"),
    ):
        old = original.encode() + b"\0"
        yield BASE + offset, old, (replacement.encode() + b"\0").ljust(len(old), b"\0")


def build(inputs, key=0xD789, *, verify=True):
    """Link one executable, including its explicitly empty shoe update slot."""
    with common.local_input_dir(str(inputs)):
        versions = sources(inputs)
        profiles = {did: _boot(data, did) for did, data in versions.items()}
        selector, length = _selector(profiles)
        app = bytearray(carrier(LAYOUT, versions[LAYOUT], key, verify=verify))
    call = contact.STARTUP[LAYOUT]
    for address, old, new in [
        (call.call, _t_bl(call.call, call.identify), _t_bl(call.call, SELECTOR)),
        (SELECTOR, b"\xff" * len(selector), selector),
        (0x0801882C, bytes.fromhex("0420b076"), _t_bl(0x0801882C, length)),
        (0x08018840, bytes.fromhex("86f81a80"), _t_bl(0x08018840, length)),
        *_records(),
        *_display_labels(),
    ]:
        _expect(app, address, old)
        if len(old) != len(new):
            raise ValueError("Unexpected V100 patch length")
        app[address - BASE:address - BASE + len(old)] = new
    # Include all 32 KiB, even on an updater that only erases sent blocks.
    # No secondary MCU firmware from any mount is present in this image.
    app[SHOE:] = b"\xff" * (SIZE - SHOE)
    if (len(app) != SIZE or app[:0x180] != versions[LAYOUT][:0x180] or
            tuple(contact.STARTUP) != v100_image.MODELS or
            tuple(s.word for s in contact.STARTUP.values()) != v100_image.WORDS or
            BASE != v100_image.BASE or RECORD_END - BASE != v100_image.OFFSET):
        raise ValueError("Unexpected V100 application envelope")
    v100_image.stamp(app)
    return bytes(app)
