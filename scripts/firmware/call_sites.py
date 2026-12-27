"""Check a specific relocation error in each release and option image.

A new call can accidentally consume just half of an existing wide call.
Returning into that trailing word is invalid even when the inserted helper
passes its own tests. This supplements execution of the real entry points.
"""
import struct


def _call(data, pos, avr):
    first, second = struct.unpack_from("<HH", data, pos)
    if avr:
        return first == 0x940E and 2 * second < len(data)
    # Thumb BL T1. Ignore patterns that do not point into this image.
    if first & 0xF800 != 0xF000 or second & 0xD000 != 0xD000:
        return False
    sign = first >> 10 & 1
    i1 = (second >> 13 & 1) ^ sign ^ 1
    i2 = (second >> 11 & 1) ^ sign ^ 1
    offset = ((i1 << 23) | (i2 << 22) | ((first & 1023) << 12) | ((second & 2047) << 1))
    return 0 <= pos + 4 + offset - (sign << 24) < len(data)


def check(old, new, *, avr=False):
    for end in range(4, min(len(old), len(new)) - 1, 2):
        if old[end - 1] == new[end - 1] and old[end - 2] == new[end - 2]:
            continue
        if old[end:end + 2] != new[end:end + 2] or not _call(old, end - 2, avr):
            continue
        short = avr and (new[end - 1] & 0xF0) == 0xD0  # RCALL
        if short or _call(new, end - 4, avr):
            raise ValueError(f"Call returns into an earlier call at application offset {end:#x}")


def payload(mod, raw):
    if mod.DEVICE["image"].lower().endswith(".fri"):
        import fri
        return fri.unpack_fri(raw)["payload"]
    if raw.startswith(b"DfuSe"):
        import dfuse
        return dfuse.unpack_dfu(raw)["payload"]
    if getattr(getattr(mod, "SPEC", None), "container_builtin", False):
        from families import trigger_cm0_m4
        return trigger_cm0_m4.split_container(raw)["payload"]
    return raw
