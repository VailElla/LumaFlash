"""Optional polling HID on the three B1 numeric transmitters.

Their application initializes SP to 0x3fff (8 KiB SRAM), selects the
external oscillator and uses the 128 KiB application identified by the
G1 B1 update profile. Preserve the original startup copy and all vectors.
"""
from . import g1_fri as avr, panel_fri, x1t_numeric

USB = 16
LIMIT = 0x20000
# Foreground LDS of the existing scheduler flag, immediately before its
# AND/CPI. Reload it after polling so an interrupt cannot lose a tick.
POLL = {
    "x1tc": (0x9AD8, 0x232A, "8823d1f3"),
    "x1tn": (0xA24A, 0x2619, "813021f4"),
    "x1ts": (0x73B6, 0x2192, "8823d1f3"),
}
SLEEP = {"x1tc": 0xB97C, "x1tn": 0xC2A2, "x1ts": 0x8F9A}
RESET = bytes.fromhex("11241fbecfefdfe3debfcdbf00e00cbf")


def size(spec, enabled):
    old = x1t_numeric.size(spec)
    if not enabled:
        return old
    # Extra room for the wrapped poll and compact backup, including the
    # original panel. All records are contiguous across the address change.
    return old + 2304


def add(device, spec):
    from .dial_usb import option
    device["options"].append(option())
    start = spec["payload_size"]
    device["out_size_usb"] = spec["fri_size"] + panel_fri.extra_length(size(spec, True), start)


def attach(spec, body, rom, ops):
    from trigger_usb_hid import build_usb_data_block

    did = spec["id"]
    module = x1t_numeric.MODULES[did]
    address, flag, after = POLL[did]
    read = avr._avr_lds(24, flag)
    reset = int.from_bytes(rom[:2], "little")
    entry = ((reset & 0x7FF)+1)*2
    if (spec["arch_flag"] != 1 or reset & 0xF800 != 0xC000 or rom[entry:entry+16] != RESET
            or address in ops or rom[address:address+8] != read+bytes.fromhex(after)):
        raise ValueError("Unexpected X1T B1 startup or foreground")
    base = module.USB_BASE
    if base < len(rom)+len(body):
        raise ValueError("X1T USB overlaps the Fn controls")
    data, meta = build_usb_data_block()
    if meta["desc_tbl_off"] != 88 or meta["btable_off"] != 104:
        raise ValueError("USB descriptor layout changed")
    # The B1 peripheral uses its own endpoint table in SRAM.
    usb = data[:104].ljust(128, b"\xff") + module.USB
    ops[address] = avr._avr_call(base+len(usb))
    regs = (0, 1, *range(18, 28), 30, 31)
    wrapper = (b"".join(avr._avr_push(r) for r in regs)
               + avr._avr_in(0, 0x3F) + avr._avr_push(0)
               + avr._avr_call(base+128)
               + avr._avr_pop(0) + avr._avr_out(0x3F, 0)
               + b"".join(avr._avr_pop(r) for r in reversed(regs))
               + read + avr._avr_ret())
    # Deep sleep gates the USB peripheral along with all other clocks.
    # Detach first. A report that was pending before sleep must not fire
    # after wakeup. The next foreground pass reinitializes the endpoint table.
    sleep = SLEEP[did]
    store = avr._avr_sts(0x70, 24)
    if sleep in ops or rom[sleep-2:sleep+8] != avr._avr_ldi(24, 255)+store+avr._avr_sts(0x71, 24):
        raise ValueError("Unexpected X1T B1 power-down")
    ops[sleep] = avr._avr_call(base+len(usb)+len(wrapper))
    shutdown = (avr._avr_push(24) + avr._avr_in(24, 0x3F) + avr._avr_push(24)
                + avr._avr_ldi(24, 0)
                + b"".join(avr._avr_sts(addr, 24) for addr in (0x4C1, 0x4C0, 0x44, 0x60))
                + avr._avr_lds(24, 0x50) + avr._avr_andi(24, 0xFD) + avr._avr_sts(0x50, 24)
                + avr._avr_pop(24) + avr._avr_out(0x3F, 24)
                + avr._avr_pop(24) + store + avr._avr_ret())
    return body.ljust(base-len(rom), b"\xff") + usb + wrapper + shutdown
