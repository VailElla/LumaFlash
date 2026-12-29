"""Bounds shared by the AVR flash and trigger assemblies."""

from radio_values import third_tenths
from families import g1_fri as v


def detent(a, reg, unit, skip):
    """Reject holes in a native third-stop table before replacing an old tick."""
    emit = a.emit
    if unit == 8:
        # floor(n*8/3) mod 8 has exactly these residues.
        emit(v._avr_andi(reg, 7))
        a.breq("tick_ok")
        emit(v._avr_cpi(reg, 2))
        a.breq("tick_ok")
        emit(v._avr_cpi(reg, 5))
        a.brne(skip)
        a.label("tick_ok")
    else:
        emit(v._avr_sbrc(reg, 0))
        a.rjmp(skip)


def transmit(a, state, low_bit, od_bit, native=None):
    """r22 = BC or BD. Bound only manual BC. Preserve the Multi rejection rule."""
    emit = a.emit
    a.label("check_od")
    if od_bit is not None:
        emit(v._avr_lds(25, state) + v._avr_sbrc(25, od_bit))
        a.rjmp("send")
    emit(v._avr_ldi(20, 0))
    a.rjmp("send")
    a.label("range")
    emit(v._avr_cpi(20, 71))
    a.brcs("send")
    emit(v._avr_cpi(20, 131))
    a.brcc("disable")
    if low_bit is not None:
        emit(v._avr_lds(25, state) + v._avr_sbrs(25, low_bit))
        a.rjmp("native_limit")
        emit(v._avr_ldi(25, 100))
        a.rjmp("test_range")
    a.label("native_limit")
    if native is not None:
        emit(v._avr_lds(25, native) + v._avr_cpi(25, 1))
        a.brne("minimum_128")
        emit(v._avr_ldi(25, 80))
        a.rjmp("test_range")
    a.label("minimum_128")
    emit(v._avr_ldi(25, 70))
    a.label("test_range")
    emit(v._avr_cp(25, 20))
    a.brcc("send")
    emit(v._avr_cpi(22, 0xBC))
    a.brne("disable")
    emit(v._avr_mov(20, 25))
    a.rjmp("send")
    a.label("disable")
    emit(v._avr_ldi(20, 255))
    a.label("send")


def _relay_original(base, canon):
    """Match the complete original 24-third comparator and all return sites."""
    a = v._AvrAsm(base)
    a.emit(v._avr_cpi(24, 255))
    a.breq("off")
    for tick in range(24, 0, -1):
        a.emit(v._avr_cpi(24, third_tenths(tick)))
        if tick == 1:
            a.brcs("0")
        else:
            a.brcc(str(tick))
    for tick in (1, "off", *range(24, 1, -1), 0):
        a.label(str(tick))
        value = 255 if tick == "off" else (8 * tick // 3 if canon else third_tenths(tick))
        a.emit(v._avr_ldi(24, value) + v._avr_ret())
    return a.link()


def relay(device):
    """Replace the G1 BC converter in place. Reuse its space for the shoe extension."""
    from families import relay_power

    base = {"x1rc_g1": 0x24A8, "x1rn_g1": 0x2848, "x1rs_g1": 0x2332}[device]
    canon = device == "x1rc_g1"
    original = _relay_original(base, canon)
    a = v._AvrAsm(base)
    a.emit(v._avr_cpi(24, 255))
    a.breq("return")
    # The address-filtered handler already maps FE to full and invalid BC to OFF.
    # Split each decade at 3 and 7. Preserve the original register contract.
    a.emit(v._avr_push(25) + v._avr_ldi(25, 0))
    unit = 8 if canon else 10
    a.emit(v._avr_cpi(24, 100))
    a.brcs("decade")
    a.emit(v._avr_ldi(25, 10 * unit))
    a.rjmp("done")
    a.label("decade")
    a.emit(v._avr_cpi(24, 10))
    a.brcs("fraction")
    a.emit(v._avr_subi(24, 10) + v._avr_subi(25, 256 - unit))
    a.rjmp("decade")
    a.label("fraction")
    a.emit(v._avr_cpi(24, 3))
    a.brcs("done")
    a.emit(v._avr_subi(25, 256 - (2 if canon else 3)) + v._avr_cpi(24, 7))
    a.brcs("done")
    a.emit(v._avr_subi(25, 256 - (3 if canon else 4)))
    a.label("done")
    a.emit(v._avr_mov(24, 25) + v._avr_pop(25))
    a.label("return")
    a.emit(v._avr_ret())

    if not canon:
        # Stock N/S jump tables end at 80. Only extend the six new inputs;
        # TTL, legacy detents, OFF and other callers retain their original table.
        nikon = device == "x1rn_g1"
        entry = 0x2424 if nikon else 0x1CE2
        first = v._avr_mov(30, 24) if nikon else v._avr_cpi(22, 1)
        yield entry, first, v._avr_rjmp(entry, a.pc), "X1R shoe low-power dispatch"
        table = relay_power.NIKON if nikon else relay_power.SONY
        for threshold, *_ in table:
            if threshold <= 80:
                break
            a.emit(v._avr_cpi(24, threshold))
            a.breq(str(threshold))
        a.emit(first)
        a.rjmp(entry + 2)
        for threshold, primary, *alt in table:
            if threshold <= 80:
                break
            a.label(str(threshold))
            a.emit(v._avr_ldi(24, primary))
            if not nikon:
                a.emit(v._avr_cpi(22, 1))
                a.breq("finish")
                a.emit(v._avr_ldi(24, alt[0]))
            a.rjmp("finish")
        a.label("finish")
        a.emit(v._avr_ldi(25, 0))
        if nikon:
            # Retain native mode and compensation. At minimum trim, subtracting
            # 60 (+12 in mode 1) from the new codes 48..68 can wrap to 232..255.
            a.rcall(0x24D2)
            a.emit(v._avr_cpi(24, 232))
            a.brcs("shoe_return")
            a.emit(v._avr_ldi(24, 0))
            a.label("shoe_return")
        a.emit(v._avr_ret())
    code = a.link()
    if len(code) > len(original):
        raise ValueError("X1R manual converter exceeds the native block")
    yield base, original, code.ljust(len(original), b"\0"), "X1R manual thirds through 1/1024"
