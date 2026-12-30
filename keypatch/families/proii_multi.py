"""Address-filtered Multi fields shared by both radios on all four Pro II receivers."""

POWER, COUNT, RATE, SAVED = 1, 2, 4, 8
MODE, FRAMED, ARMED, DIRECTED = 16, 32, 64, 128
BANK = MODE | POWER | COUNT | RATE


def observe(a, offset):
    """r4 points at the bank. r0..r2 are address/key/value. Clobber r1/r3/r5."""
    a.ldrb_i(3, 4, offset)
    a.cmp_i(1, 0xB3)
    a.bcc16("ne", "multi_mode")
    # X1T and older lamps can send the bank before the first B3.
    # The first directed ONE may follow a complete ALL preparation
    # without D5. Only its level can survive, never the timing fields.
    a.cmp_i(3, FRAMED)
    a.bcc16("lo", "multi_frame")
    a.and_i(3, 3, ARMED | BANK)
    a.cmp_i(3, ARMED | BANK)
    a.raw(bytes.fromhex("0cbf"))  # ITE EQ
    a.movs(3, SAVED)
    a.movs(3, 0)
    a.label("multi_frame")
    a.movs(5, FRAMED)
    a.b16("multi_add")
    a.label("multi_mode")
    a.cmp_i(1, 0xB1)
    a.bcc16("ne", "multi_end")
    a.cmp_i(2, 2)
    a.bcc16("ne", "multi_clear")
    # V100 may refresh B1/BD after a directed timing-only B4.
    # Legacy C repeats B1 after its directed level but before timing.
    a.lsls_i(5, 3, 27)  # bit 4: already selected
    a.bcc16("pl", "multi_select")
    a.cmp_i(3, FRAMED)
    a.raw(bytes.fromhex("28bf"))  # IT HS
    a.movs(3, 0)
    a.label("multi_select")
    a.movs(5, MODE)
    a.b16("multi_add")
    a.label("multi_end")
    a.cmp_i(1, 0xB4)
    a.bcc16("ne", "multi_field")
    a.cmp_i(2, 8)
    a.bcc16("ne", "multi_arm")
    a.cmp_i(3, FRAMED)
    a.bcc16("lo", "multi_done")  # N pre-bank
    a.label("multi_clear")
    a.movs(3, 0)
    a.b16("multi_save")
    a.label("multi_arm")
    a.cmp_i(2, 2)
    a.bcc16("ne", "multi_clear")
    a.movs(5, ARMED)
    a.cmp_i(0, 80)
    a.raw(bytes.fromhex("18bf"))  # IT NE
    a.movs(5, ARMED | DIRECTED)
    a.b16("multi_add")
    a.label("multi_field")
    # BE/BF arrive in either order, and may be repeated.
    a.subs_i(1, 0xBD)
    a.cmp_i(1, 2)
    a.bcc16("hi", "multi_done")
    a.movs(5, 1)
    a.raw(bytes.fromhex("8d40"))  # LSLS r5,r1
    a.label("multi_add")
    a.orrs_r(3, 5)
    a.label("multi_save")
    a.strb_i(3, 4, offset)
    a.label("multi_done")


def consume(a, ptr, offset, reject, *, filter_echo=False):
    """Check at release, after possible late B1 and BD. Clobber r0/r3."""
    a.ldrb_i(3, ptr, offset)
    if filter_echo:
        # The larger boards lack AD200's separate D5 duplicate filter.
        a.cmp_i(3, SAVED)
        a.bcc16("eq", reject)
    a.movs(0, 0)
    a.strb_i(0, ptr, offset)
    # Only a directed ONE with both fresh timing fields can omit the
    # unchanged level. Explicit mode selection always needs its own BD.
    a.cmp_i(3, FRAMED | ARMED | DIRECTED | SAVED | COUNT | RATE)
    a.bcc16("eq", "multi_valid")
    a.and_i(3, 3, ARMED | BANK)
    a.cmp_i(3, ARMED | BANK)
    a.bcc16("ne", reject)
    a.label("multi_valid")
    a.movs(0, SAVED)
    a.strb_i(0, ptr, offset)
