"""Runtime EP1 contract. Bootloader reports and BLE notifications are separate."""
from __future__ import annotations

if __package__:
    from . import radio_values as radio
else:
    import radio_values as radio

REPORT_SIZE = 64
MAGIC = b"\x5a\xa5"
FIRE, PROP, SHORT, CH_ID, MIRROR = range(1, 6)
EVT_PROP, EVT_SHORT, PONG = 0x81, 0x82, 0x85
VERSION = 2
DOWNLINK = (FIRE, PROP, SHORT, CH_ID)
FIRE_CODE, REPEAT = 9, 2
ALL, LAST_GROUP, FIRST_LETTER = radio.ALL, len(radio.GROUPS) - 1, radio.group_address("A")
POWER, LAST_POWER, OVERDRIVE = radio.POWER, radio.MAX_ATTENUATION, radio.OVERDRIVE
LAST_CHANNEL, LAST_ID = 31, 99


def build_usb_packet(cmd: int, arg1: int = 0, arg2: int = 0, arg3: int = 0, seq: int = 0) -> bytes:
    fields = bytes(x & 255 for x in (cmd, arg1, arg2, arg3))
    return (MAGIC + fields + bytes((checksum(*fields), seq & 255))).ljust(REPORT_SIZE, b"\0")


def checksum(cmd, a, b, c):
    return cmd ^ a ^ b ^ c


def valid_header(report):
    return (len(report) == REPORT_SIZE and report.startswith(MAGIC)
            and report[6] == checksum(*report[2:6]))


def pong(flag, seq):
    return build_usb_packet(PONG, int(bool(flag)), VERSION, 0, seq)


def emit_dispatch(a, *, cmd, done, fallback, send_short, send_prop, map_row=None):
    """Thumb dispatch with arguments in r0..r2. Fall through to board-specific tuning.

    OUT-only X3 passes done as fallback. PMA boards implement MIRROR there.
    The caller has already snapshotted and checked the report.
    """
    a.cmp_i(cmd, FIRE)
    a.bne("hid_prop")
    a.cmp_i(0, REPEAT)
    a.blo("last_fire")
    a.movs(0, FIRE_CODE)
    a.bl(send_short)
    a.label("last_fire")
    a.movs(0, FIRE_CODE)
    a.b("short_send")

    a.label("hid_prop")
    a.cmp_i(cmd, PROP)
    a.bne("hid_short")
    a.cmp_i(0, ALL)
    a.beq("prop_addr")
    a.cmp_i(0, LAST_GROUP)
    a.bcond(8, done)
    a.label("prop_addr")
    a.cmp_i(1, POWER)
    a.bne("prop_send")
    a.cmp_i(2, LAST_POWER)
    a.bcond(9, "prop_send")
    a.cmp_i(2, OVERDRIVE)
    a.blo(done)
    a.label("prop_send")
    if map_row:
        map_row()
    a.bl(send_prop)
    a.b(done)

    a.label("hid_short")
    a.cmp_i(cmd, SHORT)
    a.bne("hid_ch_id")
    a.label("short_send")
    a.bl(send_short)
    a.b(done)

    a.label("hid_ch_id")
    a.cmp_i(cmd, CH_ID)
    a.bne(fallback)
    for reg, limit in enumerate((LAST_CHANNEL, LAST_ID)):
        a.cmp_i(reg, limit)
        a.bcond(8, done)
