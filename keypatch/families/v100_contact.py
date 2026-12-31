"""Checked V100 board adapters for the common manual shoe and optional camera path."""
from __future__ import annotations

import hashlib
from typing import NamedTuple


class Board(NamedTuple):
    # Tick BL, camera byte parser, native suspend flag, native output inhibit,
    # and the two literal loads at suspend entry and the second sync input.
    tick_call: int
    parser: int
    busy: int
    inhibit: int
    suspend: int
    aux: int
    head: int
    gpio: int = 0x40020410
    mask: int = 1 << 12
    aux_gpio: int = 0x40020810
    aux_mask: int = 1 << 8
    imr: int = 0x40013C00
    pending: int = 0x40013C14


BOARDS = {
    "v100s": Board(0x0801F07A, 0x08019314, 0x20000586, 0x2000058C, 0x0801E190, 0x0800DFA0, 0x0800EE1C),
    "v100c": Board(0x0801EE22, 0x08018FDC, 0x20000584, 0x2000058B, 0x0801DF3C, 0x0800D500, 0x0800E4AC),
    "v100n": Board(0x0801E532, 0x08018660, 0x20000544, 0x2000054A, 0x0801D64C, 0x0800D4A8, 0x0800E308),
    "v100f": Board(0x0801EEDA, 0x08019270, 0x20000536, 0x2000053C, 0x0801E000, 0x0800DB56, 0x0800EF78),
    "v100o": Board(0x0801E44E, 0x08018758, 0x20000580, 0x20000586, 0x0801D574, 0x0800D60A, 0x0800E514),
}

# Directly above the camera dispatcher. The LCD scatter loader clears the
# four bytes between NTTL state and menu objects on all five RC9 builds.
START = 0x080E8000
POLICY = 0x080E83F0
LATCH = 0x118


class Startup(NamedTuple):
    word: int
    call: int
    identify: int
    shoe_update: int
    shoe_init: int
    spi_irq: int


IDENTITY = 0x08007000
STARTUP = {
    "v100c": Startup(0x55101A01, 0x08043FEE, 0x08014774, 0x0802D0B0, 0x0802CF9C, 0x08018B38),
    "v100n": Startup(0x55101A02, 0x080438CA, 0x080149A0, 0x0802C8E0, 0x0802C7CC, 0x080181EC),
    "v100s": Startup(0x55101A03, 0x080441EA, 0x080152C0, 0x0802D27C, 0x0802D168, 0x08018E70),
    "v100f": Startup(0x55101A05, 0x0804417A, 0x08015548, 0x0802D21C, 0x0802D100, 0x08018E14),
    "v100o": Startup(0x55101A04, 0x0804367E, 0x08014AA4, 0x0802C720, 0x0802C604, 0x08018318),
}


class ShoeLink(NamedTuple):
    # First load after SPI ACK (also the C4 no-ACK target), firmware
    # checksum query BL and target, D0 checksum seed (r8 == sp).
    dispatch: int
    load: str
    query: int
    checksum: int
    d1: int
    four_byte: int  # the other command of B1/B2 has three bytes


LINKS = {
    "v100c": ShoeLink(0x08019362, "2878b021", 0x08019246, 0x08018B74, 0x08018E8A, 0xB2),
    "v100n": ShoeLink(0x08018970, "99f80000", 0x08018850, 0x08018228, 0x08018510, 0xB2),
    "v100s": ShoeLink(0x080196C2, "98f80000", 0x08019598, 0x08018EAC, 0x080191BE, 0xB2),
    "v100f": ShoeLink(0x08019580, "2878b021", 0x0801946A, 0x08018E50, 0x08019120, 0xB2),
    "v100o": ShoeLink(0x08018A6A, "2878b021", 0x08018958, 0x08018354, 0x0801860A, 0xB1),
}


def patches(did, gr, extension):
    """Bind a single EXTI policy. A bare build never references an extension entry."""
    from .cm4_proii import t32_bl, t32_bw
    from .shutter import SITES, contact_route
    from .shutter_code import CONTACT_MODULES

    board, layout = BOARDS[did], SITES[did]
    labels, digest, code, tick = CONTACT_MODULES[did, bool(gr)]
    if (not 0 < len(code) <= POLICY - START or hashlib.sha256(code).hexdigest() != digest
            or labels.keys() != {"contact_irq", "contact_tick", "contact_ready", "contact_manual",
                                 "contact_busy", "contact_aux", "contact_digital", "contact_local",
                                 "contact_role"}
            or any(a & 1 or not START <= a < START + len(code) for a in labels.values())):
        raise ValueError(f"{did}: invalid single-contact module")
    yield START, b"\xff" * len(code), code, "V100 X-sync base"
    yield board.tick_call, t32_bl(board.tick_call, tick), t32_bl(board.tick_call, labels["contact_tick"]), "X-sync release samples"
    # Replace one NOP and LDRB r0,[r4]. Preserve the original CBNZ, wake,
    # EXTI12 acknowledge and EXTI13..15 handlers.
    busy = layout.edge - 6
    yield busy, bytes.fromhex("00bf2078"), t32_bl(busy, labels["contact_busy"]), "X-sync suspend guard"
    for address, off, name in (
        (board.suspend, {"v100c": 0x8B, "v100n": 0x8B, "v100s": 0x8C,
                         "v100f": 0x88, "v100o": 0x88}[did], "contact_busy"),
        (board.aux, {"v100c": 0x22, "v100n": 0x22, "v100s": 0x19,
                     "v100f": 0x18, "v100o": 0x18}[did], "contact_aux"),
    ):
        # LDR r0,[pc,...] / LDRB r0,[r0]. The branch on its value remains.
        yield address, bytes([off, 0x48, 0, 0x78]), t32_bl(address, labels[name]), name
    edge = layout.edge
    yield edge, t32_bl(edge, layout.contact), t32_bl(edge, labels["contact_irq"]), "X-sync EXTI12"
    policy = labels["contact_manual"] if extension is None else extension["shot_contact"]
    yield POLICY, b"\xff" * 4, t32_bw(POLICY, policy), "X-sync policy"
    route, before, _, _ = contact_route(did)
    role = route + 0x22
    load = bytes.fromhex("9bf80000" if did == "v100c" else "99f80000")
    yield role, load, t32_bl(role, labels["contact_role"]), "X-sync delayed permissions"
    head = route + 0x34
    yield head, t32_bl(head, board.head), t32_bl(head, labels["contact_local"]), "X-sync local head permission"
    if extension is None:
        link = LINKS[did]
        # Keep native SPI3, PA15 framing, D0 status and checked ACKs. Both
        # the ACK tail and the C4 shortcut converge here, before wake,
        # settings, radio or shot handling. Use the parser's own reset exit.
        yield link.dispatch, bytes.fromhex(link.load), t32_bw(link.dispatch, layout.done), "Shoe ACK only"
        yield link.query, t32_bl(link.query, link.checksum), t32_bw(link.query, layout.done), "Ignore shoe CF"
        # Always take the vendor's erased-slot path, even on a reference
        # carrier with a populated slot. This preserves the boot pulse and
        # C5 01 sender with its bounded retries. No update negotiation.
        skip = STARTUP[did].shoe_update + 0x3C
        yield skip, bytes.fromhex("03d0"), bytes.fromhex("03e0"), "C5 only"
        signal = {"c": "6179", "n": "b179", "s": "b979", "f": "ba79", "o": "ba79"}[did[-1]]
        sample = route - (0x12 if did == "v100c" else 0x10)
        yield sample, bytes.fromhex(signal), bytes.fromhex("00bf"), "No camera state read"
        yield route, before, b"\x00\xbf" + before[2:], "Native manual contact only"
