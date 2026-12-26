"""Guard only the physical shoe branch. Leave the PC jack and TEST untouched."""

F = 0x08000000

# Digital/legacy fork, displaced instructions, native acknowledge/exit,
# MULTI byte. C tests the setting directly. L preloads the GPIO pointer.
XPRO2 = {
    "xpro2s": (0xAE6C, "00780128", 0xAF6A, 0x17D),
    "xpro2n": (0xAB86, "00780128", 0xAC70, 0x17E),
    "xpro2f": (0xAA62, "00780128", 0xABB6, 0x17D),
    "xpro2o": (0xAA12, "00780128", 0xABA8, 0x17D),
    "xpro2c": (0xAE9A, "E0790028", 0xAFB0, 0x17E),
    "xpro2l": (0xA8FC, "01788D48", 0xAB02, 0x187),
}


def shoe(a, patches, name, fn, site, signature, end):
    from .trigger_cm0_m4 import _t_bl

    old = bytes.fromhex(signature)
    patches.append((F + site, old, _t_bl(F + site, a.pc()), name + " shoe input"))
    a.push(0x11F)
    a.bl(fn)
    a.cmp_imm(0, 2)
    a.bcc("bne", "permit")
    a.ldr_lit(0, F + end + 1)
    a.emit16(0x9005)  # return to the native acknowledge, including PRIMASK
    a.pop(0x11F)
    a.label("permit")
    a.cmp_imm(0, 1)
    a.pop(0x1F)  # flags survive POP
    a.bcc("beq", "manual")
    a.raw(old[:2])
    a.b("compare")
    a.label("manual")
    a.movs(int(name == "xpro2l"), int(name == "xpro2c"))
    a.label("compare")
    if name == "xpro2l":
        a.ldr_lit(0, 0x48001000)
    else:
        a.raw(old[2:])
    a.pop(0x100)
