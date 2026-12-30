"""One optional V100 image, without adding or changing a hardware target.

Full releases include the actual file. The manifest also carries a bounded LFP1
delta from a verified *finished* image. This lets existing immutable library
snapshots and change bundles deliver the same bytes with their old inventory.
The compression reference is never selected for flashing by this module.
"""
from __future__ import annotations

import base64
import re

from . import local_patch, pairing, release_contract
from .firmware_probe import inspect_firmware, v100_image as image

FIELD = "v100_single"
REFERENCE = "v100o"
FOLDER = "机顶闪/V100/单触点 · G3 Legacy"
MAX_EDIT = 128 * 1024
HELP = ("五款 V100 共用一份文件。普通同步、手动功率，无相机 TTL 或高速同步。"
        "需有可用的中心触点和地。仅通过离线回放，实机兼容性待验证。")


def metadata(rows, version):
    targets = {r["id"]: r for r in rows}
    if image.TARGET in targets or len(targets) != len(rows):
        raise ValueError("V100 单触点与硬件目录重名。")
    outputs = {}
    for name in image.MODELS:
        row = targets.get(name, {})
        digest = row.get("sha256")
        if (row.get("generation") != "G3" or row.get("container", False) is not False or
                row.get("mount") != name[-1].upper() or not isinstance(digest, str) or
                not re.fullmatch("[0-9a-f]{64}", digest) or digest in outputs.values()):
            raise ValueError("V100 单触点缺少已核对的五款成品。")
        outputs[name] = digest
    filename = f"V100_SingleContact_LumaFlash_v100_{version}.bin"
    tag = release_contract.PREFIX + release_contract.published_version(version)
    return dict(id=image.TARGET, model=image.TITLE, family="V100", category="机顶闪",
                generation="G3", container=False, format="G3_RAW_BIN", board="", mount="",
                size=image.SIZE, filename=filename, path=FOLDER + "/" + filename,
                url=f"{release_contract.DOWNLOAD}{tag}/LumaFlash-Firmware-{version}.zip",
                outputs=outputs, reference=outputs[REFERENCE])


def _edit(row):
    text = row["delta"]
    if not isinstance(text, str) or len(text) > MAX_EDIT * 4 // 3:
        raise ValueError("V100 单触点增量长度无效。")
    raw = base64.b64decode(text, validate=True)
    if (base64.b64encode(raw).decode("ascii") != text or len(raw) <= local_patch.HEADER.size
            or local_patch.sha(raw) != row["delta_sha256"]):
        raise ValueError("V100 单触点增量校验失败。")
    return raw


def validate(doc):
    if FIELD not in doc:
        return
    row = doc[FIELD]
    fixed = metadata(doc["targets"], doc["version"])
    if (doc.get("pairing") != pairing.DEFAULT or not isinstance(row, dict)
            or row.keys() != fixed.keys() | {"delta", "delta_sha256", "sha256", "pairing_plan"}
            or any(type(row[k]) != type(v) or row[k] != v for k, v in fixed.items())):
        raise ValueError("V100 单触点清单与已核对的版本不符。")
    sha = row["sha256"]
    plan = row["pairing_plan"]
    if (not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha)
            or any(r["sha256"] == sha or r.get("input_sha256") == sha for r in doc["targets"])
            or not isinstance(plan, dict) or plan.keys() != {"source", "test_sha256", "sites"}
            or plan.get("source") != sha or not isinstance(plan["test_sha256"], str)
            or not re.fullmatch("[0-9a-f]{64}", plan["test_sha256"])
            or not isinstance(plan["sites"], list) or not 1 <= len(plan["sites"]) <= 32):
        raise ValueError("V100 单触点摘要或配对记录无效。")
    ref = next(r for r in doc["targets"] if r["id"] == REFERENCE)
    header = (b"LFP1", ref["size"], image.SIZE, bytes.fromhex(row["reference"]), bytes.fromhex(sha))
    if local_patch.HEADER.unpack_from(_edit(row)) != header:
        raise ValueError("V100 单触点增量与目标不符。")


def materialize(row, base, key=pairing.DEFAULT):
    if local_patch.sha(base) != row["reference"]:
        raise ValueError("V100 单触点的压缩参考文件已改变。")
    data = local_patch.upgrade_image(_edit(row), base, image.SIZE, row["sha256"])
    image.validate(data)
    fw = inspect_firmware(data, filename=row["filename"])
    fw.flash_segments("G3")
    return pairing.personalize(fw, row["pairing_plan"], key)
