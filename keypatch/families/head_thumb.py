"""Local pre-table adapters on the M0 speedlights. No radio slots are used."""

from __future__ import annotations

from feature_catalog import head_scale
from native_ttl_rx import t16_bl, t16_ldr_pc
from trigger_native_ttl import _T1Asm

F = 0x08000000
EXTRA = 128
DIV = F + 0x30F0

# C: native division by eight. N: BL to the native 12-unit divider.
# Others: first STRB of the compensated level, before the TCM store.
DIAL = {
    "v1c": (0x42EA, 0x447C), "v1proc": (0x42DC, 0x4460), "v860iiic": (0x42B0, 0x4438),
    "v1n": (0xDD54, 0xDE62), "v1pron": (0xE5B0, 0xE6BE), "v860iiin": (0xDFD8, 0xE0E6),
    "v860iin_g3": (0xDD26, 0xDE06),
    "v1s": (0xF9CC, 0xFBD2), "v1pros": (0x10254, 0x10462), "v860iiis": (0xFC40, 0xFE46),
    "v1f": (0x8FA8, 0x91E2), "v1prof": (0x9620, 0x985E), "v860iiif": (0x91EC, 0x942A),
    "v1o": (0xDEE0, 0xE106), "v1proo": (0xE7CC, 0xE9F2), "v860iiio": (0xE1C0, 0xE3E6),
    "v1p": (0xE3F2, 0xE5E0),
}

# C/N normally cache a pulse in the foreground. The digital TTL dispatch
# is after local-head enable/mode selection and before either pulse driver.
# (BL to the native driver, driver, native calculation), all ROM offsets.
REFRESH = {
    "v1c": (0x5C4A, 0x5548, 0x4214), "v1proc": (0x5D92, 0x553C, 0x4214),
    "v860iiic": (0x5CFA, 0x54E4, 0x41E8), "v1n": (0x4F7A, 0x4A64, 0xDC80),
    "v1pron": (0x4FEE, 0x4AA0, 0xE4DC), "v860iiin": (0x4F62, 0x4A64, 0xDF04),
    "v860iin_g3": (0x4AA6, 0x4598, 0xDC78),
    "tt350n": (0x3EE0, 0x3AF0, 0x597C), "v350n": (0x3F62, 0x3B84, 0x59E0),
    "tt350c": (0x4766, 0x40D0, 0x6418), "v350c": (0x47F2, 0x416C, 0x648C),
}


def project(a, reg, scratch, profile):
    # Fused round-trip through eighths. For t in 0..110,
    # (5*((4*t+2)//5)+1)//4 = t - (t%5 == 3).
    # 205 is the inverse of 5 modulo 256. A residue of 3 maps to
    # 0..21, and every other residue to at least 51. No division call.
    # For 12-unit tables the same identity uses [t%3 == 2].
    inv, bias, count, change = profile.correction()
    if change != -1:
        raise ValueError("Expected a native-scale table")
    a.movs(scratch, inv)
    a.muls(scratch, reg)
    a.subs_imm8(scratch, bias)
    a.uxtb(scratch, scratch)
    a.cmp_imm(scratch, count)
    a.movs(scratch, 0)  # MOVS immediate leaves C intact
    a.emit16(0x4180 | scratch << 3 | reg)  # SBC reg, scratch


def compare_role(a, reg, label):
    """Leave Z set for the camera (0) and radio sender (3) only."""
    a.cmp_imm(reg, 0)
    a.bcc("beq", label)
    a.cmp_imm(reg, 3)
    a.label(label)


def camera_role(a, role, stock, *, ptr=3):
    # The old camera calculation can also run while receiving a group.
    if ptr == 3:
        a.ldr_lit(3, role)
    a.ldrb_imm(3, ptr)
    compare_role(a, 3, stock + "_local")
    a.bcc("bne", stock)


def _selected(a, flags, tag, stock, role, *, literal=None):
    # Both 350 C callers keep the role pointer in r5. Share the panel's
    # checked preference literal so the wrapper fits in its 40-byte slot.
    camera_role(a, role, stock, ptr=5 if literal else 3)
    if literal:
        a.raw(t16_ldr_pc(3, a.pc(), literal))
    else:
        a.ldr_lit(3, flags)
    a.ldrb_imm(3, 3)
    a.lsls(3, 3, 31)
    a.bcc("beq", stock)
    if literal:
        a.movs(3, tag - role)
        a.ldrb_reg(3, 5, 3)
    else:
        a.ldr_lit(3, tag)
        a.ldrb_imm(3, 3)


def refresh(a, did, flags, tag, role, *, shared=False, literal=None):
    """Refresh only a normal camera main, then enter the original driver."""
    site, driver, calc = (F + off for off in REFRESH[did])
    hook = site, t16_bl(site, driver), t16_bl(site, a.pc())
    # Preserve arguments and keep 8-byte alignment across the native BL.
    a.push(0x11F)
    if shared:
        a.movs(4, 10)
        a.bl("selected")
    else:
        _selected(a, flags, tag, "fire", role, literal=literal)
        a.cmp_imm(3, 10)
    a.bcc("bne", "fire")
    a.bl(calc)
    a.label("fire")
    a.pop(0x0F)
    a.bl(driver)
    a.pop(0x110)
    return hook


def dial_program(did, start, flags, tag, role, rom=None):
    """The two continuations are in framed functions. Preserve live registers."""
    from speedlite_cm0_native_ttl import BASE, _dec_ldr_pc

    a = _T1Asm(start)
    hooks = []
    brand = "n" if did == "v860iin_g3" else did[-1]
    extra = []
    if did in REFRESH:
        extra.append(refresh(a, did, flags, tag, role, shared=True))
    # Share the selection across lookup sites and the pre-driver refresh.
    # r4 is the requested tag. All rejected paths return Z clear.
    a.label("selected")
    _selected(a, flags, tag, "reject", role)
    a.cmp_reg(3, 4)
    a.bx_lr()
    a.label("reject")
    a.movs(3, 1)
    a.bx_lr()
    for high, off in enumerate(DIAL[did]):
        profile = head_scale(did, brand.upper(), high)
        label = "high" if high else "normal"
        stock = label + "_stock"
        site = F + off
        a.label(label)
        a.push(0x138)  # r3-r5, lr
        a.movs(4, 26 if high else 10)
        if profile.units == 12 and not high:
            a.b("divide")
            hooks.append((site, t16_bl(site, DIV), label))
            continue
        a.label("divide" if profile.units == 12 else label + "_select")
        a.bl("selected")
        a.bcc("bne", stock)
        if profile.units == 12:
            # r0 = compensated d12 * 10, r1 = 12. Scaling the same
            # numerator by 1/15 gives eighths, without truncating to tenths.
            old = t16_bl(site, DIV)
            a.adds_imm8(0, 5)
            a.movs(1, 15)
            a.bl(DIV)
            a.movs(1, 5)
            a.muls(0, 1)
            a.adds_imm8(0, 1)
            a.lsrs(0, 0, 2)
            a.pop(0x138)
            a.label(stock)
            a.bl(DIV)
            a.pop(0x138)
        elif profile.units == 8:
            # The head already subtracted 112 and multiplied by ten.
            # Midpoints round toward lower output, like Direct EV RX.
            reg = int(high and did == "v1c")
            old = bytes.fromhex("4903090c" if reg else "4003000c")
            a.adds_imm8(reg, 2)
            a.label(stock)
            a.raw(old)
            a.pop(0x138)
        else:
            site -= 2
            reg = 2 if high and brand in "op" else 0
            ptr = reg + 1
            dest = _dec_ldr_pc(rom, site)
            pos = site - BASE
            if not dest or rom[pos+1] != (0x48 | ptr) or not 0x20000000 <= dest[1] < 0x20001800:
                raise ValueError(f"{did}: invalid head pointer at {site:#x}")
            old = rom[pos:pos+2] + bytes((ptr << 3 | reg, 0x70))
            project(a, reg, 3, profile)
            a.label(stock)
            a.pop(0x38)
            a.ldr_lit(ptr, dest[1])
            a.strb_imm(reg, ptr)
            a.pop(0x100)
        hooks.append((site, old, label))
    code, labels = a.finish()
    if len(code) > EXTRA:
        raise ValueError("Head selectors exceed dial area")
    return code.ljust(EXTRA, b"\xff"), extra + [
        (site, old, t16_bl(site, labels[name])) for site, old, name in hooks
    ]
