"""Camera TTL → Direct EV on G1. Addresses use the AVR byte PC.

Keep the native gate driver, zoom, ADC guard and separate HSS tables.
The legacy UI stores remote groups only. Keep the head's working sample
separate from the A9 capture, including on boards without a native STS.
"""
from feature_catalog import head_scale
from . import avr_mode, avr_shoe, g1_fri as v

# Native LD ... Z / LDD ... Z+1 pairs. Both sync modes select the table
# after the camera and lens corrections, before the timer driver.
LOAD = {
    "ad360iic": (0x7AA0, 0x81D0), "ad360iin": (0x6746, 0x6E70),
    "tt685c": (0x80C2, 0x8A88), "tt685n": (0x6FBC, 0x77F8),
    "tt685f": (0x73B6, 0x7EEE), "tt685o": (0x7054, 0x7BD4), "tt685s": (0x70D8, 0x7CA8),
    "v860iic": (0x8126, 0x8AEC), "v860iin": (0x7020, 0x785C),
    "v860iif": (0x7476, 0x8100), "v860iio": (0x7108, 0x7DDA), "v860iis": (0x718A, 0x7EAA),
}
# Last byte between the 50-byte radio binding and the TCM board at 0x3D10.
SAMPLE = 0x3D0F

# First LDS of the shot byte inside the TTL driver, native meter job.
# The local and TX head paths have already passed the enable checks.
REFRESH = {
    "ad360iic": (0x8BBA, 0x7988), "ad360iin": (0x74E0, 0x6608),
    "tt685c": (0xA112, 0x88E6), "tt685n": (0x88DC, 0x7650),
    "v860iic": (0xA176, 0x894A), "v860iin": (0x8940, 0x76B4),
}


def _selected(a, spec, flags, high, done, reg):
    out = a.emit
    out(v._avr_lds(reg, flags) + v._avr_andi(reg, 1))
    a.breq(done)
    out(v._avr_lds(reg, avr_shoe.SHOT[spec["id"]]) + v._avr_cpi(reg, 10 + 16 * high))
    a.brne(done)
    out(v._avr_lds(reg, spec["flash_ext"]["wireless_ram"]) + v._avr_cpi(reg, 0))
    a.breq(done + "_local")
    out(v._avr_cpi(reg, 3))
    a.brne(done)
    a.label(done + "_local")


def target(did, high):
    """Return the instruction pair, source register and displaced bytes."""
    pc = LOAD[did][high]
    if did == "ad360iic":
        return pc - 12, 30, bytes.fromhex("e056f0e0")  # E5 - 96, eighths
    if did == "ad360iin":
        return pc - 14, 24, v._avr_sts(0x386D, 24)  # native twelfths
    if did.endswith("c"):
        return pc - 36, 18, bytes.fromhex("35952795")  # 10*d8 >> 3
    if did.endswith("n"):
        return pc - 68, 24, bytes.fromhex("9c01220f")  # d12 before *10/12
    reg = 18 if high and did.endswith("f") else 30
    return pc - (10 if reg == 18 else 8), reg, v._avr_lsl(reg) + v._avr_adc(reg + 1, reg + 1)


def install(a, ops, rom, spec, flags):
    did = spec["id"]
    if did in REFRESH:
        site, meter = REFRESH[did]
        old = v._avr_lds(24, avr_shoe.SHOT[did])
        if site in ops or rom[site:site+4] != old:
            raise ValueError(f"{did}: unexpected TTL driver at {site:#x}")
        ops[site] = v._avr_call(a.pc)
        # Do not depend on an intervening background tick. Keep the native
        # HSS, preflash and standard paths, including the displaced LDS.
        avr_mode._save(a)
        _selected(a, spec, flags, False, "head_fire", 24)
        a.emit(v._avr_call(meter))
        a.label("head_fire")
        avr_mode._restore(a)
        a.emit(old + v._avr_ret())
    for high in (0, 1):
        site, reg, old = target(did, high)
        if site in ops or rom[site:site+4] != old:
            raise ValueError(f"{did}: unexpected head scale at {site:#x}")
        ops[site] = v._avr_call(a.pc)
        done, save = f"head_done{high}", f"head_save{high}"
        profile = head_scale(did, did[-1].upper(), high)
        out = a.emit
        out(v._avr_push(16) + v._avr_in(16, 0x3F) + v._avr_push(16))
        _selected(a, spec, flags, high, done, 16)
        if did == "ad360iic":
            # The compensated byte is already E5. Capture the native index.
            out(v._avr_mov(16, reg) + v._avr_subi(16, 96) + v._avr_sts(SAMPLE, 16))
        elif did.endswith("c"):
            # (10*d8 + 2) >> 3. The native STS follows the last shift.
            out(v._avr_subi(reg, 254) + v._avr_sbci(reg + 1, 255))
        else:
            # Fused projection to eighths and back. For a 12→10 board
            # floor(10*(d12 + [d12%3 == 1])/12) is exactly the Direct EV
            # index. A 12→12 or 10→10 table keeps its native resolution.
            inv, bias, count, change = profile.correction()
            out(v._avr_push(0) + v._avr_push(1) + v._avr_ldi(16, inv))
            out(v._avr_mul(16, reg) + v._avr_mov(16, 0))
            out(v._avr_pop(1) + v._avr_pop(0))
            out(v._avr_subi(16, bias) + v._avr_cpi(16, count))
            a.brcc(save)
            out(v._avr_inc(reg) if change == 1 else v._avr_dec(reg))
            a.label(save)
            if profile.units == 10:
                out(v._avr_sts(SAMPLE, reg))
        a.label(done)
        out(v._avr_pop(16) + v._avr_out(0x3F, 16) + v._avr_pop(16))
        out(old + v._avr_ret())
