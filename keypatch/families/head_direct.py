"""Direct EV at the *local* final metering stage, before the head table.

The local path has already closed the preflash loop and applied FEC, zoom
and sync corrections. It does not carry a serialized B9, so never subtract
a radio offset or unwrap Nikon HSS a second time. C and N still have the
native 8/12 units per stop at the scale instruction. The other mounts have
calibrated tenths at the first of two stores (working index, TCM sample).
"""
from __future__ import annotations

from feature_catalog import head_scale

from . import compact_preferences, it30pro_gr_hooks, proii_direct, shutter

F = 0x08000000
# Native normal meter jobs on the fixed shoe. X5 dispatches by attached
# mount in digital.c. All of them share finish() in shutter.c.
REFRESH = {
    "v100c": 0x08008F1C, "v100n": 0x08012C0C, "v480c": 0x08008EBC, "v1midc": 0x08008EBC,
    "v480n": 0x08012C24, "v1midn": 0x08012A40, "it30proc": 0x0800CE58, "it30pron": 0x080173F0,
}

# Normal / HSS instruction offsets. For tenths also pin both PC-relative
# LDR encodings. A dock shares the Canon decoder between its two C slots.
SITES = {
    "it30proc": (0xCFD2, 0xD186),
    "it30prof": (0x104BE, 0x10770, 0x37, 0x33),
    "it30prol": (0x15BAC, 0x15DCC, 0x32, 0x2f),
    "it30pron": (0x17524, 0x17692),
    "it30proo": (0x17E08, 0x1807C, 0x35, 0x35),
    "it30pros": (0x1C3F0, 0x1C606, 0x2e, 0x2d),
    "it32:c": (0xDD9A, 0xDF7C),
    "it32:f": (0x177D4, 0x17A54, 0x31, 0x32),
    "it32:l": (0x1EACE, 0x1ECD8, 0x2d, 0x2f),
    "it32:n": (0x2159E, 0x2170E),
    "it32:o": (0x21EB6, 0x2210A, 0x2f, 0x31),
    "it32:s": (0x279EA, 0x27CA4, 0x30, 0x31),
    "it32_wz:c": (0xDD9A, 0xDF7C),
    "it32_wz:f": (0x177C0, 0x17A40, 0x31, 0x32),
    "it32_wz:l": (0x1EB02, 0x1ED0C, 0x2d, 0x2f),
    "it32_wz:n": (0x21626, 0x21796),
    "it32_wz:o": (0x21F3E, 0x22192, 0x2f, 0x31),
    "it32_wz:s": (0x27A7E, 0x27D38, 0x30, 0x31),
    "it32r:c": (0xDD9A, 0xDF84),
    "it32r:f": (0x1768C, 0x1790C, 0x31, 0x32),
    "it32r:l": (0x1EB02, 0x1ED0C, 0x2d, 0x2f),
    "it32r:n": (0x2162A, 0x2179A),
    "it32r:o": (0x21F42, 0x22196, 0x2f, 0x31),
    "it32r:s": (0x279B0, 0x27C64, 0x2f, 0x31),
    "v100c": (0x902A, 0x91D2),
    "v100f": (0xE816, 0xEA98, 0x32, 0x32),
    "v100n": (0x12D26, 0x12E80),
    "v100o": (0x1307E, 0x132CE, 0x30, 0x31),
    "v100s": (0x1857C, 0x18764, 0x29, 0x2c),
    "v1midc": (0x8FE6, 0x91BA),
    "v1midf": (0xE7EC, 0xEA70, 0x33, 0x32),
    "v1midn": (0x12B5A, 0x12CB4),
    "v1mido": (0x12E70, 0x130C2, 0x31, 0x31),
    "v1mids": (0x18462, 0x18656, 0x29, 0x30),
    "v480c": (0x8FE6, 0x91BA),
    "v480f": (0xE7D0, 0xEA54, 0x33, 0x32),
    "v480n": (0x12D3E, 0x12E98),
    "v480o": (0x13034, 0x13286, 0x31, 0x31),
    "v480s": (0x186F2, 0x188E6, 0x29, 0x30),
}


def preference(did, gr=False):
    """Use the exact same flag and encoding as the board's TX menu."""
    if did.startswith("v100"):
        return 0x1000FE88, 2, 2
    if did.startswith("it30"):
        return it30pro_gr_hooks.preference_address(gr), 8, 8
    if did in compact_preferences.LAYOUT:
        return compact_preferences.LAYOUT[did][0] + compact_preferences.TX, 255, 1
    return {
        "it32": (0x1000FA56, 255, 1),
        "it32r": (0x1000FC00, 2, 2),
        "it32_wz": (0x2001FD00, 14, 6),
    }[did]


def _layout(did):
    if did.startswith("it32"):
        shift = 2 * (did == "it32r")
        # Adjacent to the existing host RX code in unused X5 padding on
        # the two overlays. WZ has room before its own menu resources.
        start = 0x080A6300 if did == "it32_wz" else 0x080B3400
        return start, 0x20000B4A + shift, 0x20000B90 + shift
    if did.startswith("it30"):
        from .cm4_proii import IT_NTTL_SPECS
        start, tag = 0x080ABC00, IT_NTTL_SPECS[did]["ttl"] - 1
    else:
        from .cm4_v100 import NATIVE_TTL_RX_SPECS
        start = 0x080CE400 if did.startswith("v100") else 0x080A5200
        tag = NATIVE_TTL_RX_SPECS[did]["ttl_arr"] - 1
    return start, tag, shutter.LOCAL_METER[did][1]


def _role(did):
    if did.startswith("it32"):
        return 0x20000828
    if did.startswith("it30"):
        from .cm4_proii import IT_NTTL_SPECS
        return IT_NTTL_SPECS[did]["rx_s"]
    from .cm4_v100 import NATIVE_TTL_RX_SPECS
    return NATIVE_TTL_RX_SPECS[did]["rx_s"]


def patches(did, gr=False):
    from .cm4_proii import _ThumbAsm, t32_bw
    from speedlite_cm4_native_ttl import t32_sdiv

    start, shot, sample = _layout(did)
    flags, mask, selected = preference(did, gr)
    dock = did.startswith("it32")
    a = _ThumbAsm(start, start + (0x300 if dock else 0x200))
    calls = []
    # The local path can be a leaf. Do not steal LR with a BL at the site.
    for mount in ("cnsofl" if dock else did[-1]):
        sites = SITES[did + ":" + mount if dock else did]
        for high, off in enumerate(sites[:2]):
            profile = head_scale(did, mount.upper(), high)
            site, label = F + off, mount + str(high)
            a.label(label)
            a.push([0, 1, 2, 3, 4], lr=True)
            # The Canon normal decoder can publish either 0A or 2A.
            a.movs(2, 42 if mount == "c" and not high else 10 + 16 * high)
            a.bl("selected")
            a.bcc16("ne", label + "_stock")
            if profile.units == 10:
                reg = 4 if dock else int(not high and mount in "sl")
                ptr = 0 if reg else 1
                old = bytes((reg | ptr << 3, 0x70, sites[2 + high], 0x48 | ptr))
                a.ldr_sp(0, reg * 4)
            else:
                old = bytes.fromhex("00eb8000")  # ADD.W r0,r0,r0,LSL #2
                reg = 0
            n, den = profile.scale
            if den != 1:
                a.lsls_i(0, 0, n.bit_length() - 1)
                a.adds_i(0, den // 2)
                a.movs(1, den)
                a.raw(t32_sdiv(0, 0, 1))
            a.adds_i(0, profile.zero)
            a.bl("convert")
            if profile.units == 10:
                a.str_sp(0, reg * 4)
                a.label(label + "_stock")
                a.pop([0, 1, 2, 3, 4], lr=True)
                a.strb_i(reg, ptr)
                a.ldr_lit(ptr, sample)
            else:
                # Rejoin the original 16-bit UBFX, including the literal
                # preceding it if the ROM needs a pointer to the head.
                a.lsls_i(0, 0, 3)
                a.str_sp(0, 0)
                a.pop([0, 1, 2, 3, 4], lr=True)
                a.b(site + 12)
                a.label(label + "_stock")
                a.pop([0, 1, 2, 3, 4], lr=True)
                a.raw(old)
            a.b(site + 4)
            calls.append((site, old, label))
    # Every mount and sync mode passes the native shot tag in r2. Return
    # Z set only for the local or master head. RX uses its own protocol.
    a.label("selected")
    a.ldr_lit(1, _role(did))
    a.ldrb_i(1, 1)
    a.cmp_i(1, 0)
    a.bcc16("eq", "camera")
    a.cmp_i(1, 3)
    a.bcc16("ne", "checked")
    a.label("camera")
    a.ldr_lit(1, shot)
    a.ldrb_i(1, 1)
    if dock or did.endswith("c"):
        a.cmp_i(2, 42)
        a.bcc16("ne", "exact")
        a.cmp_i(1, 42)
        a.bcc16("eq", "protocol")
        a.movs(2, 10)
        a.label("exact")
    a.cmp_r(1, 2)
    a.bcc16("ne", "checked")
    a.label("protocol")
    a.ldr_lit(1, flags)
    a.ldrb_i(1, 1)
    if mask != 255:
        a.and_i(1, 1, mask)
    a.cmp_i(1, selected)
    a.label("checked")
    a.bx_lr()
    proii_direct.emit_conversion(a)
    code, labels = a.build()
    yield start, b"\xff" * len(code), code, "On-camera Direct EV and head TCM"
    for site, old, label in calls:
        yield site, old, t32_bw(site, labels[label]), "Head Direct EV " + label
