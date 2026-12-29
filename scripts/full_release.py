#!/usr/bin/env python3
"""Package verified Studio images and replay every transfer without network or USB."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
from urllib.parse import quote
import zipfile

import public_release as compat
from check_compliance import check_bytes, check_text, rules
from firmware import archive, build
from flasher import online

ROOT = Path(__file__).resolve().parents[1]
REPO = "VailElla/LumaFlash"
CATEGORIES = {"机顶闪": ("speedlights", 63), "独立闪光灯": ("strobes", 18),
              "引闪器": ("triggers", 38), "接收器": ("receivers", 8)}
MENU = ("category", "family", "name", "version", "board", "mount", "base", "container")
SOURCE = f"https://raw.githubusercontent.com/{REPO}/firmware/manifest.json"


def component(value):
    name = unicodedata.normalize("NFC", value).replace("/", "／")
    name = re.sub(r'[\\:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    if not name or re.fullmatch(r"(?i:con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        raise ValueError(f"Invalid path component {value!r}")
    return name


def directory(row):
    # Studio list() shows family, then row.name and describe(row).
    marker = row["board"].removesuffix(" " + row["version"])
    parts = [row["name"]]
    if row["mount"]:
        parts.append(row["mount"] + " 卡口")
    if marker and marker not in row["name"]:
        parts.append(marker)
    parts += [row["generation"], row["version"]]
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
        f"**{doc['version']}** · 40 个型号 · {doc['count']} 个版本 · 默认配对 KEY D798", "",
        f"[整包与分类下载](https://github.com/{REPO}/releases/tag/fw-{doc['version']}) · "
        f"[构建源码](https://github.com/VailElla/LumaFlash/tree/{doc['commit']}) · "
        "[风险说明](https://github.com/VailElla/LumaFlash/blob/main/DISCLAIMER.md)", "",
        f"想安装 LumaFlash？[下载 Windows、macOS 或 Android 应用](https://github.com/{REPO}/releases/latest)。"
        "以下文件用于更新闪光灯、引闪器和接收器。", "",
        "1. 按分类、型号、卡口和升级协议选择版本。AD200 Pro 一代和 X2T-S、C、N 的 G3 Legacy 两版分不清时，"
        "可先试一版。写入完成后若功能异常，重新进入升级模式，换刷同型号、同卡口、同协议的另一版。"
        "X2T-C Z02 使用 G3 V2.0，单独选择。",
        "2. 打开 .bin、.dfu 或 .fri 文件，选择 Download raw file。整包用户先解压。"
        "比对 info.json 中的 SHA-256 和文件大小，或在解压目录运行 shasum -a 256 -c SHA256SUMS。",
        "3. 备份回退固件并确保供电稳定。在 LumaFlash 中选择本地固件，核实设备、版本和协议，再确认写入。"
        "请勿写入 ZIP、JSON 或其他卡口的文件。软件回放不能确认实机兼容性。", "",
        "**X3 Pro** 各卡口目录内另有 LumaSync 联动试用版，二选一即可。蓝牙转发与实灯响应仍待实测。"
        "**刷入 X3 Pro N 任一版本都会改写热靴固件**，两者均基于 1,939,048 字节的 V1.14。若需保留热靴，请改用桌面向导的本地制作并关闭双芯片 TTL。", "",
        "本项目由社区维护，与设备制造商无隶属关系。仅在有权使用的设备上操作。", "",
    ]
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
    import os
    os.environ["LUMAFLASH_BASELINES"] = str(inputs / "baselines")
    from firmware.pairing_plan import build_image
    import guide
    from flasher.tests.test_catalog_flash import TestCatalogFlash

    devices, models = build.registry(), guide.models()
    paths = menu_paths(models)
    original = archive.verify(local, local.name, devices)
    if (original["profile"] != "shared-default" or original["pairing"] != "6B21"
            or original["inputs"] != build.expected() or models.keys() != devices.keys()
            or not re.fullmatch("[a-f0-9]{40}", original["commit"])):
        raise ValueError("Wrong profile, input registry, menu or source revision")
    build.check_inputs(inputs, original["inputs"])
    forbidden = set(original["inputs"].values())
    doc = {k: original[k] for k in compat.PUBLIC_FIELDS}
    doc.update(targets=[], pairing="D798", profile="author-default")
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
        row.update({k: menu[k] for k in MENU}, directory=paths[key])
        if "components" in item:
            row["components"] = item["components"]
        for linked in ([False, True] if key in compat.patch.PANEL_MOUNTS else [False]):
            name = item["filename"]
            folder = paths[key]
            if linked:
                name = Path(name).stem + "_LumaSync.bin"
                folder += "/LumaSync联动"
                data = compat.build_panel(item, (inputs / meta["image"]).read_bytes(), inputs)
            else:
                data = (local / "firmware" / name).read_bytes()
            digest = compat.patch.sha(data)
            path = folder + "/" + name
            if (digest in forbidden or (not linked and digest != row["sha256"])
                    or len(data) != row["size"] or path in files
                    or build.EXTENSIONS[Path(name).suffix] != row["generation"]):
                raise ValueError(f"Unexpected firmware bytes or path for {key}")
            reference = compat.inspect_firmware(data, filename=name)
            fw, plan = build_image(reference, key, inputs, linked)
            data, digest = fw.raw_bytes, fw.sha256
            if digest in forbidden or digest == reference.sha256:
                raise ValueError(f"Unmodified input or legacy profile for {key}")
            if (not fw.valid or fw.from_zip or fw.sha256 != digest or fw.g3_is_v2_container != menu["container"]
                    or (fw.protocol == "G3" and not fw.arm_vector_ok) or not fw.flash_segments(row["generation"])):
                raise ValueError(f"Invalid flash image for {key}")
            replay.replay(index, key, meta, fw)
            image = dict(filename=name, sha256=digest, size=len(data), path=path, format=fw.format_id,
                         url=f"https://raw.githubusercontent.com/{REPO}/fw-{local.name}/{quote(path)}")
            image["pairing_plan"] = plan
            if linked:
                row["linked"] = image
            else:
                row.update(image)
            info = {k: row[k] for k in ("id", *MENU, "generation", "input_sha256")}
            info.update({k: v for k, v in image.items() if k != "pairing_plan"}, release=local.name, commit=doc["commit"], pairing=doc["pairing"],
                        edition="LumaSync 联动试用版" if linked else "普通版")
            files[path] = data
            files[folder + "/info.json"] = archive.json_bytes(info)
        doc["targets"].append(row)
    manifest = archive.json_bytes(doc)
    if len(manifest) > online.MIB or online._parse(manifest) != doc:
        raise ValueError("Full manifest is incompatible with Studio")
    urls = {entry["url"]: files[entry["path"]] for row in doc["targets"]
            for entry in (row, row.get("linked")) if entry}
    if len(urls) != 132 or len(files) != 264:
        raise ValueError("Missing firmware, metadata or linked edition")
    with tempfile.TemporaryDirectory() as cache:
        feed = online.OnlineFirmware(cache, fetch=lambda url, limit: manifest if url == SOURCE else urls[url])
        if feed.catalog(SOURCE)["offline"]:
            raise ValueError("Unexpected offline fallback")
        for row in doc["targets"]:
            if feed.load(SOURCE, row["id"], row["sha256"]).raw_bytes != files[row["path"]]:
                raise ValueError(f"Studio readback failed for {row['id']}")
            if "linked" in row:
                linked = row["linked"]
                fw = feed.load(SOURCE, row["id"], linked["sha256"], panel=True)
                if fw.raw_bytes != files[linked["path"]]:
                    raise ValueError(f"Linked readback failed for {row['id']}")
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
        stage.rename(output)
    print("Verified 127 Studio downloads, 132 virtual transfers, 5 ZIPs and 40 families")
    print(Counter(r["format"] for r in doc["targets"]))
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("local", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--inputs", type=Path, default=ROOT / ".local/inputs")
    parser.add_argument("--denylist", type=Path)
    args = parser.parse_args()
    package(args.local.resolve(), args.inputs.resolve(), args.output.absolute(), rules(args.denylist))
