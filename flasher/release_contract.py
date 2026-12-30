"""One staged GitHub Release envelope. Existing signed feeds retain their trust rules."""
from __future__ import annotations

import datetime
import json
import re
from dataclasses import dataclass

OWNER = "VailElla/LumaFlash"
DOWNLOAD = f"https://github.com/{OWNER}/releases/download/"
INDEX = f"https://api.github.com/repos/{OWNER}/releases?per_page=30"
PREFIX = "release-"
DESCRIPTOR = "LumaFlash-release.json"
SCHEMA = "lumaflash-release-1"
APP_MANIFEST = "LumaFlash-updates.json"
LIBRARY_MANIFEST = "LumaFlash-library.json"
FULL_MANIFEST = "LumaFlash-firmware.json"
PATCH_MANIFEST = "LumaFlash-patches.json"
FULL_CATEGORIES = ("receivers", "speedlights", "strobes", "triggers")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}")
SHA = re.compile(r"[a-f0-9]{64}")


def version_key(value: str) -> tuple[int, int, int, int]:
    if not isinstance(value, str) or not re.fullmatch(
            r"(?:20)?[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}(?:\.[1-9][0-9]{0,5})?", value):
        raise ValueError("Invalid release version")
    year, month, day, *rev = map(int, value.split("."))
    date = datetime.date(2000 + year % 100, month, day)
    return date.year, month, day, rev[0] if rev else 0


def normalized(value, *, short=True):
    year, month, day, rev = version_key(value)
    year_text = f"{year % 100:02}" if short else str(year)
    base = f"{year_text}.{month}.{day}"
    return base if not rev else f"{base}.{rev}"


def pairs(values):
    result = dict(values)
    if len(result) != len(values):
        raise ValueError("Duplicate release metadata")
    return result


FIRST_UNIFIED = "2026.12.29.4"


def published_version(version):
    """Recover the immutable tag of a historical app from its displayed date."""
    return normalized(version, short=version_key(version) > version_key("26.12.30.1"))


def firmware_version(version):
    """The first unified release kept short firmware names under a long app tag."""
    return normalized(version) if version_key(version) <= version_key(FIRST_UNIFIED) else version


def producer_files(version):
    # Producers still prove each channel independently before assembly.
    fw = firmware_version(version)
    return {
        "app": {APP_MANIFEST, "App-SHA256SUMS", "NOTICES.txt",
                *(f"LumaFlash-{version}-{name}" for name in (
                    "Windows-x64.exe", "macOS-arm64.dmg", "macOS-arm64.zip", "Android.apk"))},
        "full": {FULL_MANIFEST, "Firmware-SHA256SUMS", f"LumaFlash-Firmware-{fw}.zip",
                 *(f"LumaFlash-Firmware-{fw}-{name}.zip" for name in FULL_CATEGORIES)},
        "patch": {PATCH_MANIFEST, "Patches-SHA256SUMS", f"LumaFlash-{fw}.zip", f"LumaFlash-{fw}.zip.sha256"},
        "library": {LIBRARY_MANIFEST},
    }


def private_check(name):
    return name in {"App-SHA256SUMS", "Firmware-SHA256SUMS", "Patches-SHA256SUMS"} or name.endswith(".zip.sha256")


def required(version):
    files = producer_files(version)
    if version_key(version) <= version_key(FIRST_UNIFIED):
        return files
    return {section: {n for n in names if not private_check(n)} for section, names in files.items()}


@dataclass(frozen=True)
class Release:
    tag: str
    version: str
    names: frozenset[str]

    @property
    def unified(self):
        return self.tag == PREFIX + self.version

    def url(self, name):
        # Never trust a URL from the unsigned listing. Only known sibling assets.
        if not NAME.fullmatch(name) or name not in self.names:
            raise ValueError(f"Missing or invalid release asset: {name}")
        return f"{DOWNLOAD}{self.tag}/{name}"


def _asset_names(items):
    if not isinstance(items, list) or len(items) > 128:
        raise ValueError("Invalid release asset listing")
    found = set()
    folded = set()
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("Invalid release asset name")
        if name.casefold() in folded:
            raise ValueError(f"Duplicate release asset: {name}")
        folded.add(name.casefold())
        found.add(name)
    return frozenset(found)


def releases(index: bytes, current: str, legacy: str, *, accept_unified=True):
    """Recognize both discovery forms; unified candidates require their entire core."""
    rows = json.loads(index, object_pairs_hook=pairs)
    if not isinstance(rows, list):
        raise ValueError("Invalid release index")
    installed = version_key(current)
    for row in rows:
        if (not isinstance(row, dict) or row.get("draft") is not False
                or row.get("prerelease") is not False):
            continue
        tag = row.get("tag_name")
        if not isinstance(tag, str):
            continue
        if tag.startswith(PREFIX) and not accept_unified:
            continue
        prefix = PREFIX if tag.startswith(PREFIX) else legacy if tag.startswith(legacy) else ""
        if not prefix:
            continue
        version = tag[len(prefix):]
        try:
            newer = version_key(version) > installed
            canonical = prefix != PREFIX or version == published_version(version)
        except ValueError:
            continue
        if not newer or not canonical:
            continue
        if prefix != PREFIX:
            # Historical listing entries without assets were never selectable.
            if not isinstance(row.get("assets"), list):
                continue
            names = frozenset(a["name"] for a in row["assets"] if isinstance(a, dict)
                              and isinstance(a.get("name"), str))
        else:
            names = _asset_names(row.get("assets"))
            must = {DESCRIPTOR, "SHA256SUMS"}
            groups = required(version)
            must.update(groups["app"] | groups["full"] | groups["patch"])
            if not must.issubset(names):
                raise ValueError(f"Incomplete unified release {tag}: {sorted(must - names)}")
        yield Release(tag, version, names)


def sort_releases(entries):
    # Stable variants with the same date are not silently interchanged. The new
    # release wins during migration; no fallback after a failed verification.
    chosen = {}
    for entry in entries:
        key = version_key(entry.version)
        previous = chosen.get(key)
        if previous is None or entry.unified and not previous.unified:
            chosen[key] = entry
    return [chosen[key] for key in sorted(chosen, reverse=True)]


def official_firmware(index, current="2000.1.1"):
    """A first-party unified release, never an untrusted download URL in the index."""
    return next(iter(sort_releases(releases(index, current, ""))), None)


def unified_asset_version(url, name):
    """Bind a sibling read to the exact canonical first-party release host and path."""
    prefix = DOWNLOAD + PREFIX
    suffix = "/" + name
    if not isinstance(url, str) or not url.startswith(prefix) or not url.endswith(suffix):
        return None
    version = url.removeprefix(prefix).removesuffix(suffix)
    try:
        if version == published_version(version):
            return firmware_version(version)
    except ValueError:
        pass
    return None


def legacy_bootstrap(index, current):
    """Compatibility audit: what a shipped apps-only client can actually discover."""
    found = []
    for entry in releases(index, current, "apps-", accept_unified=False):
        if (not entry.unified and APP_MANIFEST in entry.names
                and all(f"LumaFlash-{entry.version}-{asset}" in entry.names for asset in (
                    "Windows-x64.exe", "macOS-arm64.zip", "Android.apk"))):
            found.append(entry)
    return next(iter(sort_releases(found)), None)
