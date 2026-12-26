"""Bounds shared by the AVR flash and trigger assemblies."""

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
