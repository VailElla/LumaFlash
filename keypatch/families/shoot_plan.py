"""Radio snapshot semantics after the board selects the rows due for refresh."""
from radio_values import POWER, OFF

MODE = 0xB1
MULTI_POWER = 0xBD
MANUAL = 1
MULTI = 2
LEVEL_BASE = POWER - MANUAL
assert LEVEL_BASE + MULTI == MULTI_POWER


def emit_row(*, set_value, if_ttl, if_not_manual, mark, send, read_power, next_row,
             off_first=True, jump=None):
    """r7 = native mode. Never manufacture a level from a TTL compensation.

    Some boards need a literal pool load for power. They branch over the OFF
    case instead of loading OFF first. Both paths send exactly one BC for M/OFF.
    """
    set_value(0)
    if_ttl("mode_send")
    set_value(MANUAL)
    mark("mode_send")
    send(MODE)
    if_ttl(next_row)
    if off_first:
        set_value(OFF)
        if_not_manual("power_send")
        read_power()
    else:
        if_not_manual("power_off")
        read_power()
        jump("power_send")
        mark("power_off")
        set_value(OFF)
    mark("power_send")
    send(POWER)
