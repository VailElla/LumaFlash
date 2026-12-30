"""In-place startup edits shared by the LVGL and TouchGFX main images.

The surrounding family layer authenticates the complete source and verifies
the restored image. Pixel data stays in the local input, never in patch logs
or generated Python. All addresses are absolute and refer to main flash.
"""
from __future__ import annotations

from hashlib import sha256
from struct import pack
from typing import NamedTuple

import common
from thumb_encoding import bl, branch_offset, enc_bw


class Countdown(NamedTuple):
    call: int
    screen: int
    pixels: int


_X3_FNS = Countdown(0x08033F62, 0x08006138, 0x08094A6C)
X3 = {
    "x3c": Countdown(0x08034080, 0x08006134, 0x08094B8C),
    "x3f": _X3_FNS,
    "x3l": Countdown(0x08033FC2, 0x08006138, 0x08094ACC),
    "x3n": _X3_FNS,
    "x3o": Countdown(0x08033F1E, 0x08006134, 0x08094A28),
    "x3s": _X3_FNS,
}


class Transition(NamedTuple):
    create: int
    create_op: bytes
    after_create: int
    first: int
    first_op: bytes
    start: int
    animate: int
    ready: int
    hide: int
    duration: int
    pixels: int
    size: int
    digest: str


LVGL = {
    "luxmaster": Transition(
        0x0803904A, bytes.fromhex("d4f8a800"), 0x08039096, 0x08039158, bytes.fromhex("1f48"),
        0x08039198, 0x08020F4C, 0x08037244,
        0x080112A0, 0x080391B4, 0x0808DEB8, 162 * 45 // 2,
        "3251a57d050181aeab1b97cda29120ff529629a8a86340f4d6875971c4a22dc0",
    ),
    "it32_wz": Transition(
        0x0805BAAE, bytes.fromhex("00b3a06d"), 0x0805BAF2, 0x0805BBD8, bytes.fromhex("4248"),
        0x0805BC1A, 0x08040E5C, 0x0805AF54,
        0x0802D6EC, 0x0805BC36, 0x080947E8, 270 * 35 // 2,
        "37b8319c14d51235371b5c1e4456796484c14932ba551a036694c741e640d827",
    ),
}


class Presenter(NamedTuple):
    active: int
    route: int
    bitmaps: int
    pixels: int
    palettes: int


PRO = {
    "x3pro":  Presenter(0x08090C62, 0x08090D32, 0x080B8E64, 0x081A9164, 0x0815C5F8),
    "x3prof": Presenter(0x0808E39E, 0x0808E46E, 0x080B633C, 0x081BC6FC, 0x0815811C),
    "x3pron": Presenter(0x0808E866, 0x0808E934, 0x080B6840, 0x081A4A48, 0x0815BBFC),
    "x3proo": Presenter(0x0808E44E, 0x0808E51C, 0x080B63DC, 0x081BE4B4, 0x08157E8C),
    "x3pros": Presenter(0x0808E4EA, 0x0808E5BA, 0x080B6484, 0x081C0600, 0x08157EBC),
}


def _skip(site, target):
    distance = branch_offset(site, target)
    if not 0 <= distance <= 2046:
        raise ValueError("Short startup branch outside Thumb B range")
    return pack("<H", 0xE000 | distance // 2)


def _edits(name, source, base):
    def replace(addr, new, label):
        offset = addr - base
        old = source[offset:offset + len(new)]
        if offset < 0 or len(old) != len(new) or old == new:
            raise ValueError(f"{name} invalid boot site {addr:#x}")
        return addr, old, new, label

    def erase(addr, size, digest):
        edit = replace(addr, bytes(size), "clear boot artwork")
        if sha256(edit[1]).hexdigest() != digest:
            raise ValueError(f"{name} unexpected boot artwork at {addr:#x}")
        return edit

    if name in X3:
        s = X3[name]
        # The loop is do/while. Keep one watchdog feed and one LVGL service
        # pass, then let the stock code restore groups and choose the page.
        yield s.call, bl(s.call, s.screen), bytes.fromhex("00bf00bf"), "omit splash screen"
        yield s.call + 8, bytes.fromhex("40f6fc00"), bytes.fromhex("40f20000"), "2300 ms to zero"
        yield erase(s.pixels, 262 * 72 * 3, "5c3a827de62609f9881cab1faa811241bd0fc5470d8be2b0a8f597fa0dceeaa3")
    elif name in LVGL:
        s = LVGL[name]
        # Only the first label and animation belong to the logo. Its ready
        # callback either updates WZ state directly or schedules a 50 ms
        # one-shot. LVGL runs it after this constructor returns. The second
        # animation owns the unlock/battery widgets and their ready callback.
        yield s.create, s.create_op, enc_bw(branch_offset(s.create, s.after_create)), "omit splash label"
        yield s.first, s.first_op, _skip(s.first, s.start), "omit fade descriptor"
        yield s.start, bl(s.start, s.animate), bl(s.start, s.ready), "dispatch original ready callback"
        yield s.hide, bytes.fromhex("0121"), _skip(s.hide, s.hide + 10), "omit hide of absent label"
        yield s.duration, bytes.fromhex("c821"), bytes.fromhex("0121"), "finish controls on next LVGL tick"
        yield erase(s.pixels, s.size, s.digest)
    else:
        s = PRO[name]
        # Only enter for a nonzero 0x2e countdown. Keep the presenter's
        # setter and its native mode/charging decisions. This also covers
        # the second power-on path without changing either hardware check.
        # Keep the original visibility stores (including FLASHPOINT hidden).
        # mov.w lr,#0 hides all five letters. movs r6,#0 finishes the timer.
        yield s.active + 4, bytes.fromhex("4ff0010e"), bytes.fromhex("4ff0000e"), "hide splash letters"
        yield s.active + 10, bytes.fromhex("6e1e"), bytes.fromhex("0026"), "complete startup countdown"
        end = s.active + 90  # immediately after blx r3 (presenter setter)
        yield end, bytes.fromhex("302d"), _skip(end, s.route), "omit opacity updates"
        # Four unique compressed images (the O is shared). Keep the bitmap
        # IDs valid for the view constructor with transparent 1x1 ARGB8888
        # descriptors. Never point a compressed decoder at a cleared stream.
        blank = pack("<II6H", s.pixels, 0, 1, 1, 0, 0, 1, 0x4001)
        yield replace(s.bitmaps, blank * 4, "retire startup bitmaps")
        yield erase(s.pixels, 3492, "792b05d6710afd2835a9b6ab32ef88a3a8911937038cc20dc217aaf53bba8869")
        yield erase(s.palettes, 2776, "3f5a77ea282c795648819d51f47ec6518268ea0073fab888431907cb88350399")


def transform(name, base, image, log=None):
    """Install into a checked payload or verify and undo before family verification."""
    restoring = log is None
    source = image
    if restoring:
        from devices import load
        path = common.resolve_repo_path(load(name).DEVICE["image"])
        try:
            source = common.read_file(path)
        except OSError as exc:
            raise ValueError(f"{name} missing local startup reference") from exc
    out = bytearray(image)
    for addr, before, after, label in _edits(name, source, base):
        offset = addr - base
        old, new = (after, before) if restoring else (before, after)
        if offset < 0 or len(old) != len(new) or out[offset:offset + len(old)] != old:
            raise ValueError(f"{name} boot mismatch at {addr:#x} ({label})")
        out[offset:offset + len(new)] = new
        if not restoring:
            log.append(dict(addr=addr, offset=offset, before=before[:8].hex(), after=after[:8].hex(),
                            desc=f"Boot: {label} ({len(after)} B)"))
    return bytes(out)
