"""Read-only, versioned libraries of finished device images. Never import code from a library."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import zipfile

from . import app_release, local_patch, online, pairing, v100_catalog
from .firmware_probe import inspect_firmware

ENGINE = 1
MAX_PACKAGE = 32 * online.MIB
MAX_EXPANDED = 64 * online.MIB
MAX_CATALOG = online.MIB
DEVICE_FIELDS = ("model", "mount", "board", "generation", "input_version", "input_sha256",
                 "format", "container", "family", "category", "kind", "source", "catalog_matched")


# Exact, one-way metadata migration. Input digest, protocol, mount and ID remain mandatory.
LABELS = {
    "ad200": ("无 Version A 贴纸", "候选 1", "AD200 Pro", "AD200 Pro"),
    "ad200a": ("有 Version A 贴纸", "候选 2", "AD200 Pro (VerA)", "AD200 Pro"),
    "x2tc": ("Z02", "G3 V2.0", "X2T-C Z02", "X2T-C"),
    "x2tc_v1": ("早期无标", "候选 1", "X2T-C", "X2T-C"),
    "x2tc_z01": ("Z01", "候选 2", "X2T-C Z01", "X2T-C"),
    "x2ts_v1": ("无 Z01", "候选 1", "X2T-S", "X2T-S"),
    "x2ts": ("Z01", "候选 2", "X2T-S Z01", "X2T-S"),
    "x2tn": ("无 Z01", "", "X2T-N", "X2T-N"),
    "x2tn_z01": ("Z01", "", "X2T-N Z01", "X2T-N"),
}


def source_reference(name):
    """Preserve exact legacy name comparisons without exporting a local filename."""
    if re.fullmatch(r"ref-[a-f0-9]{64}", name):
        return name
    return "ref-" + sha(name.encode("utf-8"))


def current_labels(row):
    if row["id"] not in local_patch.X3_PRO_SOURCES and isinstance(row.get("source"), str):
        row = dict(row, source=source_reference(row["source"]))
    labels = LABELS.get(row["id"])
    if labels and (row.get("board"), row.get("model")) == (labels[0], labels[2]):
        return dict(row, board=labels[1], model=labels[3])
    return row


class UpgradeRequired(ValueError):
    """Only an application release may change supported devices or interpretation."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def checked(data, digest, size=None):
    if (size is not None and len(data) != size) or sha(data) != digest:
        raise ValueError("离线固件库的长度或 SHA-256 不符。")
    return data


def read(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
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


def source_path():
    return root() / "changes" / f'LumaFlash-Sources-{pin()["version"]}.zip'


def verified_zip(raw):
    # Only the package with the exact published or signed digest reaches this
    # reader. No extraction to disk, even for a signed but malformed archive.
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = {i.filename.casefold() for i in z.infolist()}
    if (len(names) != len(z.infolist()) or len(names) > 512 or
            any(i.orig_filename != i.filename or i.flag_bits & 1 or
                i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or
                "\\" in i.filename or any(p in ("", ".", "..") for p in i.filename.split("/"))
                for i in z.infolist()) or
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


def inspect_image(image, data, key=pairing.DEFAULT):
    checked(data, image["sha256"], image["size"])
    fw = inspect_firmware(data, filename=image["filename"])
    if (not fw.valid or fw.from_zip or fw.protocol != image["generation"] or
            (fw.protocol == "G3" and not fw.arm_vector_ok) or
            fw.format_id != image["format"] or fw.g3_is_v2_container != image["container"] or
            not fw.flash_segments(fw.protocol)):
        raise ValueError("离线固件与设备的升级方式不匹配。")
    return pairing.personalize(fw, image["pairing_plan"], key, source=image.get("source_pairing", pairing.DEFAULT))


@dataclass
class Catalog:
    version: str
    digest: str
    targets: dict
    images: dict
    raw: bytes
    single: dict | None = None

    @classmethod
    def parse(cls, data, version, digest, base=None):
        app_release.version_key(version)
        checked(data, digest)
        if len(data) > MAX_CATALOG:
            raise ValueError("固件清单超出大小限制。")
        app_release._object(data)  # Reject duplicate JSON keys, including inside pairing records.
        doc = online._parse(data)
        online._check_official(doc)
        if (doc.get("profile") != "author-default" or doc["version"] != version
                or "distribution" in doc):
            raise ValueError("离线固件库与声明的版本不一致。")
        targets = {row["id"]: row for row in doc["targets"]}
        images = {}
        for target, row in targets.items():
            if (not re.fullmatch("[a-z][a-z0-9_]{0,63}", target) or "lumasync" in row or
                    type(row.get("container")) is not bool or
                    not app_release.DIGEST.fullmatch(row["input_sha256"])):
                raise ValueError("离线固件库硬件记录无效。")
            images[target, False] = row
            if "linked" in row:
                linked = row["linked"]
                if linked.keys() != {"filename", "format", "pairing_plan", "path", "sha256", "size", "url"}:
                    raise ValueError("联动版记录无效。")
                images[target, True] = {**row, **linked}
        for (target, panel), image in images.items():
            suffix = f"_LumaFlash_{target}_{version}" + ("_LumaSync" if panel else "")
            image["source_pairing"] = doc["pairing"]
            plan = image["pairing_plan"]
            if (not Path(image["filename"]).stem.endswith(suffix) or
                    not image["path"].endswith("/" + image["filename"]) or
                    plan.keys() - {"source", "sites", "crc", "test_sha256"} or
                    not app_release.DIGEST.fullmatch(plan["test_sha256"])):
                raise ValueError("离线固件的名称或配对记录不符。")
        retired = {(target, True) for target in local_patch.PANEL_MOUNTS}
        consolidated = bool(base and base.images.keys() - images.keys() == retired
                            and not any(panel for _, panel in images)
                            and all((target, False) in images for target, _ in retired))
        expected = base.images.keys() - retired if consolidated else base.images.keys() if base else set()
        if base and (images.keys() != expected or any(
                any(current_labels(image)[k] != current_labels(base.images[name])[k] for k in DEVICE_FIELDS)
                for name, image in images.items())):
            raise UpgradeRequired("机型或硬件版本有变化，请先升级完整应用。")
        if base:
            owners = {image["sha256"]: name for name, image in base.images.items()}
            if consolidated:
                for target, panel in retired:
                    owners[base.images[target, panel]["sha256"]] = (target, False)
            if any(owners.get(image["sha256"], name) != name for name, image in images.items()):
                raise ValueError("完整固件所属型号或版本发生变化。")
        if (len({r["sha256"] for r in images.values()}) != len(images) or
                sum(r["size"] for r in images.values()) > MAX_EXPANDED):
            raise ValueError("离线固件库镜像重复或超出大小限制。")
        return cls(version, digest, targets, images, data, doc.get(v100_catalog.FIELD))


class Library:
    """An immutable catalog with bytes resolved only by the catalog's verified hashes."""

    def select(self, target, panel=False, key=pairing.DEFAULT):
        if target == v100_catalog.image.TARGET:
            row = self.catalog.single
            if panel or not row:
                raise ValueError("当前库没有 V100 单触点。可直接导入已有单触点文件。")
            return v100_catalog.materialize(row, self.image(row["reference"]), key)
        image = self.catalog.images[target, panel]
        return inspect_image(image, self.image(image["sha256"]), key)

    def verify_all(self, *, personalize=False):
        if self.catalog.single:
            self.select(v100_catalog.image.TARGET, key="2867" if personalize else pairing.DEFAULT)
        for image in self.catalog.images.values():
            data = self.image(image["sha256"])
            if personalize:
                inspect_image(image, data, "2867")


class Embedded(Library):
    """Keep verified bytes private. A custom KEY always operates on a fresh copy."""

    def __init__(self, path=None, spec=None):
        spec = pin() if spec is None else spec
        path = path or embedded_path()
        raw = checked(read(path, MAX_PACKAGE), spec["sha256"], spec["size"])
        self.archive = verified_zip(raw)
        self.catalog = Catalog.parse(member(self.archive, "manifest.json", MAX_CATALOG),
                                     spec["version"], spec["manifest"])
        self.by_digest = {image["sha256"]: image for image in self.catalog.images.values()}
        if row := self.catalog.single:
            actual = member(self.archive, row["path"], row["size"])
            if self.select(row["id"]).raw_bytes != actual:
                raise ValueError("V100 单触点完整文件与增量重建结果不符。")

    def image(self, digest):
        image = self.by_digest[digest]
        return checked(member(self.archive, image["path"], image["size"]), digest, image["size"])
