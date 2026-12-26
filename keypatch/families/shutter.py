"""Version-bound entry points for the interrupt/packet rendezvous.

All sites belong to a pinned image.  The first and third replace calls,
the second is the camera parser's final index reset and function return.
No camera parser, radio or exposure table is replaced.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib


@dataclass(frozen=True)
class Layout:
    start: int
    limit: int
    state: int
    accepted: int
    original: int
    done: int
    exit_bytes: str
    edge: int
    contact: int
    digital: int
    clock: int


def _it(accepted, original, done, exit_bytes, edge, contact, digital, clock):
    # Above all Gr constants, below the normal extension. The last 24 bytes
    # in the TX16 arena are cleared on every reset, also with Gr disabled.
    return Layout(0x0809F800, 0x080A0000, 0x2001FF28, accepted, original, done, exit_bytes,
                  edge, contact, digital, clock)


def _v(accepted, original, done, exit_bytes, edge, contact, digital, clock):
    return Layout(0x080E7800, 0x080E8000, 0x1000FE08, accepted, original, done, exit_bytes,
                  edge, contact, digital, clock)


SITES = {
    "v100s": _v(0x080196CE, 0x08092D00, 0x080195B2, "89f819606fe7",
                0x0800DC90, 0x0800ECEC, 0x0800B588, 0x20000AE4),
    "v100c": _v(0x0801936C, 0x08092D00, 0x08019260, "88f8187086e7",
                0x0800D286, 0x0800E338, 0x0800AB84, 0x20000AE0),
    "v100n": _v(0x0801897E, 0x0809EE20, 0x08018868, "7576bee7",
                0x0800D22E, 0x0800E1D4, 0x0800AC6C, 0x20000AA4),
    "v100f": _v(0x080195A4, 0x08092D00, 0x08019482, "7476bfe7",
                0x0800D84C, 0x0800EDD4, 0x0800B1EC, 0x20000A94),
    "v100o": _v(0x08018A74, 0x08092D00, 0x08018970, "7476b5e7",
                0x0800D300, 0x0800E30C, 0x0800AD24, 0x20000AE0),
    "it30pros": _it(0x0801D20C, 0x080216F0, 0x0801D0D2, "88f819606fe7",
                    0x0800FAF2, 0x08010620, 0x0800DA80, 0x20000B10),
    "it30proc": _it(0x0801D1A4, 0x080216C4, 0x0801D080, "88f8197086e7",
                    0x0800FC0A, 0x08010800, 0x0800DB1C, 0x20000B0C),
    "it30pron": _it(0x0801C87E, 0x08020BD0, 0x0801C750, "7576bee7",
                    0x0800F726, 0x08010210, 0x0800D66C, 0x20000ACC),
    "it30prof": _it(0x0801D186, 0x0802145C, 0x0801D062, "7476bfe7",
                    0x0800FA92, 0x08010B80, 0x0800D9F8, 0x20000AC0),
    "it30proo": _it(0x0801CE30, 0x0802126C, 0x0801CD0C, "7476bee7",
                    0x0800FA72, 0x0801055C, 0x0800DA20, 0x20000B08),
    "it30prol": _it(0x0801CD5E, 0x08020FEC, 0x0801CC30, "8bf8194084e7",
                    0x0800F95E, 0x08010448, 0x0800D8E0, 0x20000B10),
}


# Native expiration of an unsent preloaded strobe. The routine flushes
# the FIFO and restores normal packet length; zeroing its flag alone
# would leave a live D5 armed in the peripheral.
EXPIRE = {
    "it30pron": 0x0801B90C, "it30prof": 0x0801C1E0, "it30proo": 0x0801BEB8, "it30prol": 0x0801BD2C,
    "v100n": 0x0801761C, "v100f": 0x08018228, "v100o": 0x0801772C,
}


RECHECK = {
    "it30proc": (0x0800DB62, "34480069"),
    "v100c": (0x0800ABD4, "35480068"),
}


def patches(did, base, gr):
    from .cm4_proii import t32_bl, t32_bw
    from .shutter_code import MODULES

    s = SITES[did]
    entries, digest, raw = MODULES[did, bool(gr)]
    expected = {"shot_packet", "shot_done", "shot_contact"}
    if did in RECHECK:
        expected.add("shot_pin")
    if (len(raw) > s.limit - s.start or not raw or hashlib.sha256(raw).hexdigest() != digest
            or set(entries) != expected
            or any(addr & 1 or not s.start <= addr < s.start + len(raw) for addr in entries.values())):
        raise ValueError(f"Invalid camera dispatcher for {did}")
    yield s.start - base, b"\xff" * len(raw), raw, "Shutter dispatch"
    if did in RECHECK:
        site, signature = RECHECK[did]
        yield site - base, bytes.fromhex(signature), t32_bl(site, entries["shot_pin"]), "Latched contact sample"
    for address, original, name in (
        (s.accepted, s.original, "shot_packet"), (s.done, None, "shot_done"), (s.edge, s.contact, "shot_contact"),
    ):
        before = bytes.fromhex(s.exit_bytes) if original is None else t32_bl(address, original)
        branch = t32_bw if original is None else t32_bl
        yield (address - base, before, branch(address, entries[name]) + b"\x00\xbf" * ((len(before) - 4) // 2),
               f"Shutter {name}")
