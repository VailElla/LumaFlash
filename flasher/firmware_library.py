"""Read-only, versioned libraries of finished device images. Never import code from a library."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

from . import app_release, online, pairing
from .firmware_probe import inspect_firmware

ENGINE = 1
MAX_PACKAGE = 32 * online.MIB
MAX_EXPANDED = 64 * online.MIB
MAX_CATALOG = online.MIB
DEVICE_FIELDS = ("model", "mount", "board", "generation", "input_version", "input_sha256",
                 "format", "container", "family", "category")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def checked(data, digest, size=None):
    if (size is not None and len(data) != size) or sha(data) != digest:
        raise ValueError("离线固件库的长度或 SHA-256 不符。")
    return data


def read(path, limit):
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError("离线固件库文件缺失或超限。")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("离线固件库文件超限。")
    return data


def root():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))


def pin():
    return json.loads((root() / "studio/firmware_library.json").read_bytes())


def filename(version):
    app_release.version_key(version)
    return f"LumaFlash-Firmware-{version}.zip"


def embedded_path():
    return root() / "changes" / filename(pin()["version"])


def verified_zip(raw):
    # Only the package with the exact published or signed digest reaches this
    # reader. No extraction to disk, even for a signed but malformed archive.
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = {i.filename.casefold() for i in z.infolist()}
    if (len(names) != len(z.infolist()) or len(names) > 512 or
            sum(i.file_size for i in z.infolist()) > MAX_EXPANDED):
        z.close()
        raise ValueError("离线固件库存在重复文件或超出大小限制。")
    return z


def member(z, name, limit):
    if not isinstance(name, str) or "\\" in name or any(x in ("", ".", "..") for x in name.split("/")):
        raise ValueError("离线固件库路径无效。")
    try:
        info = z.getinfo(name)
    except KeyError:
        raise ValueError("离线固件库缺少所选文件。") from None
    if not 0 < info.file_size <= limit:
        raise ValueError("离线固件库成员长度无效。")
    return z.read(info)


def inspect_image(image, data, key="D798"):
    checked(data, image["sha256"], image["size"])
    fw = inspect_firmware(data, filename=image["filename"])
    if (not fw.valid or fw.from_zip or fw.protocol != image["generation"] or
            fw.format_id != image["format"] or fw.g3_is_v2_container != image["container"] or
            not fw.flash_segments(fw.protocol)):
        raise ValueError("离线固件与设备的升级方式不匹配。")
    return pairing.personalize(fw, image["pairing_plan"], key)


@dataclass
class Catalog:
    version: str
    digest: str
    targets: dict
    images: dict

    @classmethod
    def parse(cls, data, version, digest, base=None):
        app_release.version_key(version)
        doc = online._parse(checked(data, digest))
        online._check_official(doc)
        if doc.get("profile") != "author-default" or doc["version"] != version:
            raise ValueError("离线固件库与声明的版本不一致。")
        targets = {row["id"]: row for row in doc["targets"]}
        images = {}
        for target, row in targets.items():
            images[target, False] = row
            if "linked" in row:
                images[target, True] = {**row, **row["linked"]}
        if base and (images.keys() != base.images.keys() or any(
                any(image.get(k) != base.images[name].get(k) for k in DEVICE_FIELDS)
                for name, image in images.items())):
            raise ValueError("机型或硬件版本有变化，请先升级完整应用。")
        if (len({r["sha256"] for r in images.values()}) != len(images) or
                sum(r["size"] for r in images.values()) > MAX_EXPANDED):
            raise ValueError("离线固件库镜像重复或超出大小限制。")
        return cls(version, digest, targets, images)


class Embedded:
    """Keep verified bytes private. A custom KEY always operates on a fresh copy."""

    def __init__(self, path=None, spec=None):
        spec = pin() if spec is None else spec
        path = path or embedded_path()
        raw = checked(read(path, MAX_PACKAGE), spec["sha256"], spec["size"])
        self.archive = verified_zip(raw)
        self.catalog = Catalog.parse(member(self.archive, "manifest.json", MAX_CATALOG),
                                     spec["version"], spec["manifest"])
        self.by_digest = {image["sha256"]: image for image in self.catalog.images.values()}

    def image(self, digest):
        image = self.by_digest[digest]
        return checked(member(self.archive, image["path"], image["size"]), digest, image["size"])

    def verify_all(self, *, personalize=False):
        for image in self.by_digest.values():
            data = self.image(image["sha256"])
            if personalize:
                inspect_image(image, data, "2867")
