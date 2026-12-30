"""Native TCM patch bindings. Profiles always describe final, compensated bytes."""
import struct

from ttl_meter import COMPACT, trigger_offsets, trigger_profile


def bind_calibration(code, offsets, mount):
    """Native, pre-corrected XPro B9 indexes its board ROM calibration table."""
    profile = COMPACT[mount]
    struct.pack_into("<H", code, offsets["op_offset"], 0x2300 | (128 if profile.units == 8 else 0))
    struct.pack_into("<H", code, offsets["op_divisor"], 0x2200 | profile.units)


def compact_profile(did, count):
    p = COMPACT[did[-1].upper()]
    return bytes((p.units, p.normal, p.high, count))


def profile_word(spec, groups):
    p = trigger_profile(spec)
    return int.from_bytes(bytes((groups, p.units, p.normal, p.high)), "little")


def bind_local(resume, base, entry, branch):
    """Branch from the local setting check, six bytes before native resume."""
    convert = resume - 6
    return (convert - base, bytes.fromhex("002808bf"), branch(convert, entry),
            "Use only the last local main for TCM")


def bind_main(a, patches, sites, destination, bl, commit):
    """Wrap only verified main calls, preserving the driver result and arguments."""
    for site in sites:
        patches.append((site, bl(site, destination), bl(site, a.pc()), "TCM camera main"))
    a.push(0x110)
    a.bl(destination)
    a.push(3)
    a.bl(commit)
    a.pop(3)
    a.pop(0x110)


def tcm(a, spec, address=None):
    """E5 -> tenths -> optional thirds. Re-clamp after snapping to the grid."""
    pro = address is None
    from families.xpro_panel_code import E5, GRID
    a.emit(E5)
    if pro:
        a.mov_addr(2, spec.g_sys_cfg)
        a.ldrb(3, 2, 2)
        a.ldrb(2, 2, 1)
    else:
        address(a, 2, spec.min_power_ram)
        a.ldrb(2, 2, 0)
        address(a, 3, spec.step_mode_ram)
        a.ldrb(3, 3, 0)
    a.movs(1, 0 if pro else 1)
    a.emit(GRID)


# Normal/HSS main calls only. N and F use their preloaded radio strobe.
# Sites stay outside TEST, preflash and the local-only output branch.
DIAL_MAINS = {
    "v1c": (0x5B68, 0x5BA8), "v1proc": (0x5CB0, 0x5CF0), "v860iiic": (0x5C18, 0x5C58),
    "v1f": (0x4FD2, 0x11CF0), "v1prof": (0x5018, 0x126DC), "v860iiif": (0x4FC2, 0x120C8),
    "v1n": (0x4F3E, 0x11C54), "v1pron": (0x4FB2, 0x1259C), "v860iiin": (0x4F26, 0x11F58),
    "v1o": (0x4EE2, 0x4E10), "v1proo": (0x4F44, 0x4E8C), "v860iiio": (0x4ECE, 0x4E18),
    "v1s": (0x51AA, 0x51A2), "v1pros": (0x51DA, 0x51D2), "v860iiis": (0x5190, 0x5188),
    "v1p": (0x4EB2, 0x4E4C), "v860iin_g3": (0x4A48, 0x4A40),
}


def dial_profile(code, offsets, did, fec, wire, normal, fast):
    p = COMPACT["N" if did == "v860iin_g3" else did[-1].upper()]
    struct.pack_into("<I3B", code, offsets["meter_profile"], fec, p.units, p.normal, p.high)
    for name, old in (("wire", wire), ("normal", normal), ("fast", fast)):
        struct.pack_into("<I", code, offsets["old_" + name], old | 1)
