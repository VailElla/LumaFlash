"""Local head lookup on the 64 KiB segment LCD speedlights.

The F and C images may end exactly at the settings boundary. Allocate only
in compiler-owned space, including the last 16 unused bytes of the C/F panel
footer. The P clock replacement has its own bounded spare tail.
"""
from cm0_dfuse_native_ttl import _MODEL_SPECS
from feature_catalog import head_scale
from native_ttl_rx import t16_b, t16_bl
from trigger_native_ttl import _T1Asm

from . import head_thumb, segment_dial, segment_space, segment_tcm
from .mode_space import BASE, F

# Last native clamp or scale, after the preflash and sync-specific math.
SITES = {
    "tt350c": (0x650E, 0x66FA), "v350c": (0x6582, 0x676E),
    "tt350n": (0x5A7E, 0x5B9E), "v350n": (0x5AE2, 0x5C02),
    "tt350o": (0x6172, 0x63E6), "v350o": (0x61B2, 0x6426),
    "tt350s": (0x610A, 0x636C), "v350s": (0x61A6, 0x6408),
    "tt350f": (0x5F4A, 0x61EE), "v350f": (0x5F82, 0x6226),
    "tt350p": (0x5FA4, 0x61D8),
}
# Independent, volatile head index. A is a shared row on C, never a
# substitute for the camera sample. Keep clear of the replay block at +32.
INDEX = 31

# Underflow takes a separate MOVS #0 / B after the upper clamp. Route
# that zero through the same adapter. Sony HSS already rejoins upstream.
ZERO = {"f": (42, 26), "o": (42, 30), "s": (42, 0), "p": (28, 34)}

# These two suffixes are unreachable only when segment_space.reserve
# has checked both enhanced camera-bias NOP pairs. Pin and restore them
# exactly. Keep the eleven flash-head entries and the HSS table intact.
C_SUFFIX = (bytes.fromhex("0300fc000000fe00fffd00ff0000fc00"),
            bytes.fromhex("0000000000000300fe000000000000fd00000000fe000000"))


def size(did):
    return 160 if did.endswith("n") else 104 if did[-1] in "os" else 0


def place(did, image, start, flags, role, edit):
    from . import mode_segment, segment_panel_code

    tag = _MODEL_SPECS[did]["rx"]["ttl_ram"] - 1
    brand = did[-1]
    base = start - segment_dial.size(did)
    slot = base - mode_segment.size(did) - segment_tcm.size(did) - size(did)
    pad = 0
    if brand == "c":
        # segment_boot.layout leaves 28 or more bytes after the pin list.
        core = F + (0x5CD4 if did == "v350c" else 0x5C34)
        normal, high_speed = (pc for pc, *_ in segment_space.space(did))
        entries = [normal - len(C_SUFFIX[0]), normal]
    elif brand == "f":
        core = base + segment_dial.module(did).OFFSETS["profile"] + 84
        entries = [F + segment_tcm.TIMER[did] + 270, BASE + len(image) - 16]
        # Only P installs FLASH_STORE and uses these two words. Fuji uses
        # the EEPROM entry, leaving room for the HSS call and return.
        tail = start + segment_panel_code.OFFSETS["cfg_save"]
        if tail + 4 != start + segment_panel_code.OFFSETS["cfg_settings"]:
            raise ValueError("Non-contiguous flash settings slots")
    else:
        if brand == "p":
            slot, pad = F + 0x773C, 255
        core = slot
        entries = [slot + 60, slot + 84]

    def put(addr, code, limit, fill):
        if len(code) > limit:
            raise ValueError(f"{did}: local TTL needs {len(code)} / {limit} at {addr:#x}")
        edit(addr, bytes([fill]) * len(code), code)

    if brand in "cn":
        addr = high_speed - len(C_SUFFIX[1]) if brand == "c" else slot + 104
        a = _T1Asm(addr)
        literal = high_speed + segment_space.BLOCK - 12 if brand == "c" else None
        if literal and image[literal-BASE:literal-BASE+4] != flags.to_bytes(4, "little"):
            raise ValueError("Missing 350 C panel preference literal")
        edit(*head_thumb.refresh(a, did, flags, tag, role, literal=literal))
        code = a.finish()[0]
        if brand == "c":
            old = C_SUFFIX[1] + bytes(segment_space.STUB)
            if len(code) != len(old):
                raise ValueError("Unexpected 350 C refresh size")
            edit(addr, old, code)
        else:
            put(addr, code, size(did) - 104, 0)

    if brand == "c":
        # r2 (normal) or r1 (HSS) holds the role checked by the next
        # instructions in the ROM. Return through the wrapper's saved LR.
        guard = BASE + len(image) - 16
        a = _T1Asm(guard)
        head_thumb.compare_role(a, 3, "local")
        a.bcc("bne", "return")
        a.bl(core)
        a.label("return")
        a.pop(0x10E)
        put(guard, a.finish()[0], 16, 255)

    a = _T1Asm(core)
    if brand == "f":
        # Both wrappers pass Z set for camera or sender, r2 = expected tag.
        a.bcc("bne", "done")
    elif brand != "c":
        head_thumb.camera_role(a, role, "done")
    a.ldr_lit(3, tag)
    a.ldrb_imm(3, 3)
    a.cmp_reg(3, 2)
    a.bcc("bne", "done")
    a.ldr_lit(2, flags)
    a.ldrb_imm(3, 2)
    a.lsls(3, 3, 31)
    a.bcc("beq", "done")
    # Normal also covers the full (shorter) high-speed domain.
    profile = head_scale(did, brand.upper(), False)
    if profile.units != 8:
        head_thumb.project(a, 0, 3, profile)
    a.strb_imm(0, 2, INDEX)
    a.label("done")
    a.bx_lr()
    put(core, a.finish()[0], {"c": 28, "f": 44}.get(brand, 60), 255 if brand == "c" else pad)

    for high, off in enumerate(SITES[did]):
        pc, dest = F + off, entries[high]
        reg = 0
        a = _T1Asm(dest)
        if brand == "c":
            old = bytes.fromhex("6038c0b2")
            a.raw(old)  # Canon already addresses its 96-step table in eighths.
            a.push(0x10E)
            a.mov(3, 1 if high else 2)
        elif brand == "n":
            old = bytes.fromhex("40001f49" if high else "40002c31")
            a.push(0x11C)
        else:
            reg = int(not high or brand == "p")
            old = bytes.fromhex("6e2900d36e21" if not high else
                                "642900d96421" if reg else "642800d96420")
            # On F keep CMP in place. BL preserves its flags for BLO/BLS.
            a.raw(old[2:] if brand == "f" else old)
            # r0 is live on return from the P HSS clamp. Restore the
            # non-result register even when the enhanced path is off.
            a.push(0x10D if reg else 0x11C)
            if reg:
                a.mov(0, 1)
        a.movs(2, 10 + high * 16)
        if brand == "f":
            # r5 still holds the role in the Fuji camera ISR. Do not
            # include optical roles 1 and 2 in the 0/3 digital selection.
            head_thumb.compare_role(a, 5, "checked")
            if high:
                a.raw(t16_b(a.pc(), tail))
                put(dest, a.finish()[0], 16, 255)
                dest = tail
                a = _T1Asm(dest)
        a.bl(guard if brand == "c" else core)
        if brand == "n":
            a.lsls(0, 0, 1)
            if high:
                a.ldr_lit(1, F + (0xDA2E if did == "v350n" else 0xD866))
            else:
                a.adds_imm8(1, 44)
        elif reg:
            a.mov(1, 0)
        if brand != "c":
            a.pop(0x10D if reg else 0x11C)
        limit = 16 if brand == "c" else 8 if high and brand == "f" else 20 if high else 24
        fill = 255 if brand == "f" and not high else pad
        code = a.finish()[0]
        if brand == "c" and not high:
            if len(code) != len(C_SUFFIX[0]):
                raise ValueError("Unexpected 350 C head size")
            edit(dest, C_SUFFIX[0], code)
        else:
            put(dest, code, limit, fill)
        if brand in ZERO and (delta := ZERO[brand][high]):
            branch = pc + delta
            zero = bytes((0, 0x20 + reg))
            edit(branch - 2, zero + t16_b(branch, pc + 6), zero + t16_b(branch, pc))
        if brand == "f":
            edit(pc, old, old[:2] + t16_bl(pc + 2, entries[high]))
        else:
            edit(pc, old, t16_bl(pc, dest) + b"\x00\xbf" * (len(old) == 6))
