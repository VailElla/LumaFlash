#!/usr/bin/env python3
"""Package verified Studio images and replay every transfer without network or USB."""
from __future__ import annotations

import argparse
from collections import Counter
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
from urllib.parse import quote
import zipfile

import public_release as compat
from check_compliance import check_bytes, check_text, rules
from firmware import archive, build, v100_single
from flasher import online, release_contract as contract, v100_catalog

ROOT = Path(__file__).resolve().parents[1]
REPO = "VailElla/LumaFlash"
CATEGORIES = {"机顶闪": ("speedlights", 65), "独立闪光灯": ("strobes", 18),
              "引闪器": ("triggers", 38), "接收器": ("receivers", 8)}
MENU = ("category", "family", "name", "version", "board", "mount", "base", "container")

# The client manifest binds the private input identifiers needed for upgrades.
# Standalone file summaries only identify the finished image.
INFO_FIELDS = ("id", *(key for key in MENU if key != "base"), "generation")


def archive_url(version):
    return f"{contract.DOWNLOAD}{contract.PREFIX}{contract.published_version(version)}/LumaFlash-Firmware-{version}.zip"


def replay_downloads(doc, assets):
    version = doc["version"]
    url = archive_url(version)
    source = url.rsplit("/", 1)[0] + "/" + contract.FULL_MANIFEST
    data = {url: (assets / url.split("/")[-1]).read_bytes(), source: (assets / "manifest.json").read_bytes()}
    with tempfile.TemporaryDirectory() as cache:
        feed = online.OnlineFirmware(cache, fetch=lambda path, limit: data[path])
        if feed.catalog(source)["offline"]:
            raise ValueError("Unexpected offline fallback")
        for row in [*doc["targets"], doc[v100_catalog.FIELD]]:
            fw = feed.load(source, row["id"], row["sha256"], official=True)
            if fw.raw_bytes != (assets.parent / "tree" / row["path"]).read_bytes():
                raise ValueError(f"Studio readback failed for {row['id']}")



def component(value):
    name = unicodedata.normalize("NFC", value).replace("/", "／")
    name = re.sub(r'[\\:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    if not name or re.fullmatch(r"(?i:con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        raise ValueError(f"Invalid path component {value!r}")
    return name


def directory(row):
    # Studio list() shows family, then row.name and describe(row).
    marker = row["board"] if row["board"].startswith("候选 ") else ""
    if row.get("id") in {"it32", "it32_wz", "ad100proii"}:
        marker = row["board"].removesuffix(" " + row["version"])
    parts = [row["name"]]
    if row["mount"]:
        parts.append(row["mount"] + " 卡口")
    if marker and marker not in row["name"]:
        parts.append(marker)
    protocol = row["generation"]
    if row["family"] == "X2T":
        protocol = "G3 V2.0" if row.get("container") else "G3 Legacy"
    parts += [protocol, row["version"]]
    return "/".join(map(component, (row["category"], row["family"], " · ".join(parts))))


def menu_paths(models):
    counts = Counter(m["category"] for m in models.values())
    if counts != {k: v[1] for k, v in CATEGORIES.items()}:
        raise ValueError(f"Review changed Studio categories: {counts}")
    paths = {key: directory(row) for key, row in models.items()}
    folded = {unicodedata.normalize("NFD", p.casefold()) for p in paths.values()}
    if (len(folded) != len(models) or len({p.rsplit("/", 1)[0] for p in folded}) != 40
            or len({m["family"] for m in models.values()}) != 40):
        raise ValueError("Studio family count changed or output paths collide")
    return paths


def readme(doc):
    lines = [
        "# LumaFlash 完整增强固件", "",
        f"**{doc['version']}** · 40 个型号 · {doc['count']} 个版本 · 默认配对 KEY D789", "",
        f"[整包与分类下载](https://github.com/{REPO}/releases/tag/{contract.PREFIX}{contract.published_version(doc['version'])}) · "
        f"[构建源码](https://github.com/VailElla/LumaFlash/tree/{doc['commit']}) · "
        "[刷写注意事项](https://github.com/VailElla/LumaFlash/blob/main/DISCLAIMER.md)", "",
        f"想安装 LumaFlash？[下载 Windows、macOS 或 Android 应用](https://github.com/{REPO}/releases/latest)。"
        "以下文件用于更新闪光灯、引闪器和接收器。", "",
        "1. 按型号、卡口、升级协议和基版选择。AD200 Pro 一代 G3 V1.60、X2T-C 和 X2T-S 的 G3 Legacy V1.4"
        " 各有候选 1、候选 2。根据原文件摘要选择。若不匹配，重新进入升级模式，换用同型号、同协议、同卡口、"
        "同基版的另一候选或恢复原固件。X2T-C G3 V2.0 和 X2T-N 的不同基版不可混用。",
        "2. 解压后找到所选版本的 .bin、.dfu 或 .fri 文件。"
        "比对 info.json 中的 SHA-256 和文件大小，或在解压目录运行 shasum -a 256 -c SHA256SUMS。",
        "3. 备份回退固件并确保供电稳定。在 LumaFlash 中选择本地固件，核实设备、版本和协议，再确认写入。"
        "请勿写入 ZIP、JSON 或其他卡口的文件。", "",
        "**X3 Pro** 各卡口标准固件已包含 LumaSync 联动与常亮灯控制。"
        "**刷入 X3 Pro N 会改写热靴固件**，基于 1,939,048 字节的 V1.14。若需保留热靴，请改用桌面向导的本地制作并关闭双芯片 TTL。", "",
        "本项目由社区维护，与设备制造商无隶属关系。仅在有权使用的设备上操作。", "",
    ]
    if v100_catalog.FIELD in doc:
        lines += ["**V100 单触点** · 机顶闪 / V100 / 单触点 · G3 Legacy。"
                  + v100_catalog.HELP + " 需要品牌协议时继续选择相应的标准版。", ""]
    for category in CATEGORIES:
        rows = [r for r in doc["targets"] if r["category"] == category]
        families = Counter(r["family"] for r in rows)
        lines += [f"## {category} · {len(families)} 个型号 · {len(rows)} 个版本", ""]
        for family, n in sorted(families.items()):
            folder = quote(category + "/" + component(family))
            lines.append(f"- [{family}](./{folder}/)（{n}）")
        lines.append("")
    return "\n".join(lines).encode()


def bundle(files, name, assets):
    payload = dict(files)
    payload["SHA256SUMS"] = archive.checksums({k: compat.patch.sha(v) for k, v in files.items()})
    with zipfile.ZipFile(assets / name, "x") as z:
        for path, data in sorted(payload.items()):
            entry = zipfile.ZipInfo(path)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(assets / name) as z:
        if sorted(z.namelist()) != sorted(payload) or any(z.read(k) != v for k, v in payload.items()):
            raise ValueError(f"Archive readback failed for {name}")
    return payload["SHA256SUMS"]


def generate(local, inputs, terms):
    build.configure(ROOT)
    sys.path.insert(0, str(ROOT / "studio"))
    os.environ["LUMAFLASH_BASELINES"] = str(inputs / "baselines")
    from firmware.pairing_plan import build_image
    import guide
    from flasher.tests.test_catalog_flash import TestCatalogFlash

    devices, models = build.registry(), guide.models()
    paths = menu_paths(models)
    original = archive.verify(local, local.name, devices)
    if (original["profile"] != "shared-default" or original["pairing"] != "D789"
            or original["inputs"] != build.expected() or models.keys() != devices.keys()
            or not re.fullmatch("[a-f0-9]{40}", original["commit"])):
        raise ValueError("Wrong profile, input registry, menu or source revision")
    build.check_inputs(inputs, original["inputs"])
    forbidden = set(original["inputs"].values())
    doc = {k: original[k] for k in compat.PUBLIC_FIELDS}
    doc.update(targets=[], pairing="D789", profile="author-default")
    import display_version
    if display_version.SEGMENT_OFFSET:
        doc["segment_offset"] = display_version.SEGMENT_OFFSET
    files = {}
    replay = TestCatalogFlash()
    for index, item in enumerate(original["targets"]):
        key = item["id"]
        menu, meta = models[key], devices[key]
        if (item["input_sha256"] != meta["sha256"] or item["source"] != menu["base"]
                or item["input_version"] != menu["version"] or not item["catalog_matched"]
                or any(item[k] != menu[k] for k in ("board", "mount", "generation"))):
            raise ValueError(f"Wrong input or Studio target for {key}")
        row = {k: item[k] for k in compat.TARGET_FIELDS}
        row.update({k: menu[k] for k in MENU if k != "base"}, directory=paths[key])
        row["source"] = compat.public_source(key, item["source"])
        name = item["filename"]
        folder = paths[key]
        data = (local / "firmware" / name).read_bytes()
        digest = compat.patch.sha(data)
        path = folder + "/" + name
        if (digest in forbidden or digest != row["sha256"]
                or len(data) != row["size"] or path in files
                or build.EXTENSIONS[Path(name).suffix] != row["generation"]):
            raise ValueError(f"Unexpected firmware bytes or path for {key}")
        compat.exposure.check_image(key, data)
        reference = compat.inspect_firmware(data, filename=name)
        fw, plan = build_image(reference, key, inputs)
        data, digest = fw.raw_bytes, fw.sha256
        if digest in forbidden or digest != reference.sha256:
            raise ValueError(f"Unmodified input or inconsistent pairing profile for {key}")
        if (not fw.valid or fw.from_zip or fw.sha256 != digest or fw.g3_is_v2_container != menu["container"]
                or (fw.protocol == "G3" and not fw.arm_vector_ok) or not fw.flash_segments(row["generation"])):
            raise ValueError(f"Invalid flash image for {key}")
        replay.replay(index, key, meta, fw)
        image = dict(filename=name, sha256=digest, size=len(data), path=path, format=fw.format_id,
                     url=archive_url(local.name))
        image["pairing_plan"] = plan
        row.update(image)
        info = {k: row[k] for k in INFO_FIELDS}
        info.update({k: v for k, v in image.items() if k != "pairing_plan"}, release=local.name, commit=doc["commit"], pairing=doc["pairing"],
                    edition="标准版")
        files[path] = data
        files[folder + "/info.json"] = archive.json_bytes(info)
        doc["targets"].append(row)
    single = v100_single.build(doc, local, inputs)
    for key in v100_catalog.image.MODELS:
        replay.replay(0, key, devices[key], single)
    files[doc[v100_catalog.FIELD]["path"]] = single.raw_bytes
    files[v100_catalog.FOLDER + "/info.json"] = v100_single.info(doc)
    manifest = archive.json_bytes(doc)
    if len(manifest) > online.MIB or online._parse(manifest) != doc:
        raise ValueError("Full manifest is incompatible with Studio")
    if len(files) != 2 * (len(devices) + 1):
        raise ValueError("Expected one image and info.json per target")
    files.update({"manifest.json": manifest, "README.md": readme(doc)})
    for path, data in files.items():
        check_text(path, terms)
        check_bytes(data, terms)
        if path.endswith((".json", ".md")):
            check_text(data.decode(), terms)
    return doc, files


def package(local, inputs, output, terms):
    doc, files = generate(local, inputs, terms)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "distribution"
        tree, assets = stage / "tree", stage / "assets"
        assets.mkdir(parents=True)
        prefix = f"LumaFlash-Firmware-{local.name}"
        for category, (slug, _) in CATEGORIES.items():
            subset = {k: v for k, v in files.items() if k.startswith(category + "/")}
            bundle(subset, f"{prefix}-{slug}.zip", assets)
        files["SHA256SUMS"] = bundle(files, prefix + ".zip", assets)
        for name, data in files.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            if path.read_bytes() != data:
                raise ValueError(f"Readback failed for {name}")
        (assets / "manifest.json").write_bytes(files["manifest.json"])
        sums = archive.checksums({p.name: archive.file_sha(p) for p in assets.iterdir()})
        (assets / "SHA256SUMS").write_bytes(sums)
        replay_downloads(doc, assets)
        stage.rename(output)
    targets = doc["targets"]
    print(f"Verified {len(targets) + 1} Studio downloads, {len(targets) + len(v100_catalog.image.MODELS)} virtual transfers, "
          f"{len(CATEGORIES) + 1} ZIPs and {len({r['family'] for r in targets})} families")
    print(Counter(r["format"] for r in doc["targets"]))
    return doc


if __name__ == "__main__":
    # Never send a traceback with input or build paths to automated logs.
    import sys
    sys.excepthook = lambda kind, value, tb: print(
        f"Build failed ({kind.__name__})", file=sys.stderr)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("local", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--inputs", type=Path, default=ROOT / ".local/inputs")
    parser.add_argument("--denylist", type=Path, default=os.environ.get("LOCAL_DENYLIST_FILE"))
    args = parser.parse_args()
    package(args.local.resolve(), args.inputs.resolve(), args.output.absolute(), rules(args.denylist))
