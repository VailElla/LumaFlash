"""On-device release text. Hardware and transport versions never enter this module."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path


def parse(value: str, offset: int = 0) -> tuple[str, tuple[int, int]]:
    """Return calendar text and the two physical digits for segment LCDs."""
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:20)?[0-9]{2}\.[1-9][0-9]?\.[1-9][0-9]?(?:\.[1-9][0-9]{0,2})?", value
    ):
        raise ValueError(f"Invalid unified firmware release {value!r}")
    if type(offset) is not int or offset not in (0, -1):
        raise ValueError("Invalid segment offset")
    year, month, day, *revision = map(int, value.split("."))
    days = (date(2000 + year % 100, month, day) - date(2000, 1, 1)).days
    return f"{year % 100:02}." + value.split(".", 1)[1], divmod((days * 37 + sum(revision) + offset) % 100, 10)


def next_offset(previous: dict, version: str) -> int:
    """Avoid reusing the preceding code even after skipped dates or many revisions."""
    _, last = parse(previous["version"], previous.get("segment_offset", 0))
    return -1 if parse(version)[1] == last else 0


def release() -> tuple[str, int]:
    here = Path(__file__).resolve().parent
    source = here.parent / "scripts/firmware/release.json"
    if not source.is_file():
        source = here.parent / "studio/firmware_release.json"
    if not source.is_file():
        source = here / "firmware_release.json"  # Android staging
    record = json.loads(source.read_bytes())
    return record["version"], record.get("segment_offset", 0)


RELEASE, SEGMENT_OFFSET = release()
TEXT, (TENS, ONES) = parse(RELEASE, SEGMENT_OFFSET)
SEGMENT = f"{TENS}.{ONES}"


# Two writable numeric cells. X1R has a fixed U prefix, without a point.
SEGMENT_IDS = frozenset("""
    ad200 ad200a ad200_v1 ad300
    tt350c tt350n tt350s tt350f tt350o tt350p v350c v350n v350s v350f v350o
    x1tc x1tn x1ts x1tf x1to x1rc x1rn x1rs x1rc_g1 x1rn_g1 x1rs_g1
""".split())


def for_device(device_id: str) -> str:
    if device_id not in SEGMENT_IDS:
        return TEXT
    if device_id.startswith("x1r"):
        return f"U{TENS}{ONES}"
    if device_id in ("x1tc", "x1tn", "x1ts"):
        return f"U-{TENS}{ONES}"
    return SEGMENT


def display_note(device_id: str, text: str) -> str:
    """Update legacy help text only. Leave image names and protocol fields intact."""
    value = for_device(device_id)
    text = re.sub(r"(?:[Vv]er |[Vv])?9\.1\.2(?![0-9])", value, text)
    if device_id in SEGMENT_IDS:
        text = re.sub(r"9\.1（U 91）|9\.1 \(U91\)|U91 \(9\.1\)|U ?91|[Vv]?9 ?\. ?1(?![0-9.])", value, text)
    return text


def cstring(capacity: int, prefix: str = "") -> bytes:
    """Capacity is in bytes, including the NUL, even for a UTF-8 prefix."""
    raw = (prefix + TEXT).encode()
    if len(raw) >= capacity:
        raise ValueError(f"Release text exceeds {capacity} bytes")
    return raw.ljust(capacity, b"\0")


def glyphs(dot: int = 0x40, digit_base: int = 0) -> bytes:
    return bytes(dot if c == "." else digit_base + int(c) for c in TEXT)


def positions(end: int, digit: int, point: int, *, reverse=False) -> list[int]:
    """Right-aligned glyph origins. Reverse panels count from right to left."""
    widths = [point if c == "." else digit for c in TEXT]
    edge = end + sum(widths) if reverse else end - sum(widths)
    out = []
    for width in widths:
        out.append(edge)
        edge += -width if reverse else width
    if min(out) < 0 or max(out) > 255:
        raise ValueError("Version outside LCD")
    return out


def table(end: int, digit: int, point: int, dot=0x40, *, reverse=False, digit_base=0) -> bytes:
    xs = positions(end, digit, point, reverse=reverse)
    return bytes(v for pair in zip(xs, glyphs(dot, digit_base), strict=True) for v in pair)


def menu_format() -> tuple[bytes, int]:
    """The LVGL format slot is 12 bytes. A three-digit revision fits as %d."""
    if len(TEXT) < 12:
        return cstring(12), 0
    date_part, revision = TEXT.rsplit(".", 1)
    fmt = (date_part + ".%d").encode() + b"\0"
    if len(fmt) != 12 or (fmt[:-1] % int(revision)).decode() != TEXT:
        raise ValueError("Invalid menu release format")
    return fmt, int(revision)


def info_labels(en: int, cn: int):
    """Both LVGL labels retain their original byte bounds, NUL included."""
    for address, old, prefix in (
        (en, "Version: V%d.%d%d", "Ver:"),
        (cn, "固件版本: V%d.%d%d", "版本:"),
    ):
        raw = old.encode() + b"\0"
        yield address, raw, cstring(len(raw), prefix), f"设备信息 {prefix}{TEXT}"
