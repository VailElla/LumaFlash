"""Read one local reference file against the built-in input catalog."""
from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import target_identity  # Firmware loaders resolve the bundled keypatch path.

MAX_REFERENCE_BYTES = 16 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
NOTICE = "这只是文件线索，设备型号和版本仍需另行核对。"


def _file_digest(path: Path) -> str:
    if not path.is_file():
        raise ValueError("请选择本机上的固件文件。")
    total = 0
    digest = sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(min(CHUNK_BYTES, MAX_REFERENCE_BYTES - total + 1)):
            total += len(chunk)
            if total > MAX_REFERENCE_BYTES:
                raise ValueError("请选择大小不超过 16 MiB 的固件文件。")
            digest.update(chunk)
    if not total:
        raise ValueError("固件文件为空。")
    return digest.hexdigest()


def catalog_reference(path: str | Path) -> list[dict[str, str]]:
    """Match registered input bytes, never a basename or a connected device."""
    digest = _file_digest(Path(path))
    hints = []
    for did in target_identity.devices.DEVICE_IDS:
        row = target_identity.TARGETS.get(did)
        if row is None or row.sha256 != digest:
            continue
        device = target_identity.devices.load(did)
        identity = target_identity.identify(device.DEVICE) if device else {}
        if not identity.get("matched") or identity.get("target_id") != did:
            raise ValueError("固件目录条目无法核对，请更新完整的 LumaFlash。")
        label = {"ad200": "普通版", "ad200a": "Version A 版"}.get(did, row.board)
        hints.append({
            "id": did, "name": device.DEVICE["model"].removesuffix(" (VerA)"),
            "version": row.version, "mount": row.mount, "board": label,
        })
    return hints


def print_catalog_reference(path: str | Path, *, json_output: bool = False) -> None:
    hints = catalog_reference(path)
    if json_output:
        print(json.dumps({"scope": "file", "matches": hints, "notice": NOTICE}, ensure_ascii=False, indent=2))
        return
    if not hints:
        print("该文件未匹配 LumaFlash 固件目录。可查本机以前的升级记录，或请设备售后确认版本。")
        return
    print("匹配 LumaFlash 目录登记项：" if len(hints) == 1 else "同一文件匹配多个 LumaFlash 目录登记项：")
    for hint in hints:
        mount = hint["mount"] + " 卡口" if hint["mount"] else ""
        parts = (hint["name"], mount, hint["board"], hint["version"], "(" + hint["id"] + ")")
        print("  " + " · ".join(it for it in parts if it))
    print(NOTICE)
