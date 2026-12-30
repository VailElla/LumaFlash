#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同步纯 Python keypatch / flasher 核心 到 Android Chaquopy 目录。"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DST = REPO / "android_trigger" / "app" / "src" / "main" / "python"


def sync() -> None:
    kp_dst = DST / "keypatch"
    fl_dst = DST / "flasher"
    if kp_dst.exists():
        shutil.rmtree(kp_dst)
    if fl_dst.exists():
        shutil.rmtree(fl_dst)
    kp_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "scripts/firmware/release.json", kp_dst / "firmware_release.json")
    fl_dst.mkdir(parents=True, exist_ok=True)

    # 1. keypatch/*.py (排除测试/验证脚本)
    for pyf in (REPO / "keypatch").glob("*.py"):
        if pyf.name.startswith("verify_") or pyf.name in ("selftest.py", "call_harness.py"):
            continue
        shutil.copy2(pyf, kp_dst / pyf.name)

    for sub in ("devices", "families"):
        source = REPO / "keypatch" / sub
        for module in source.rglob("*.py"):
            target = kp_dst / sub / module.relative_to(source)
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(module, target)

    # 2. flasher 纯标准库模块（供统一功率范围映射与容器识别复用）
    (fl_dst / "__init__.py").write_text("# mobile flasher subset\n", encoding="utf-8")
    (fl_dst / "usb_transport.py").write_text(
        "from .usb_contract import (KNOWN_TARGETS, RECONNECT_HINT, DeviceDisconnected, "
        "DfuInterface, TransportError)\n"
        "class DfuControlTransport: pass\n"
        "class HidTransport: pass\n"
        # proto_g2 也在导入时引用 usb_step。手机端 Python 只做匹配和生成，不能操作 USB。
        "def usb_step(label):\n"
        "    raise TransportError(f'Android Python 不支持 USB 传输（{label}）')\n",
        encoding="utf-8",
    )
    for fname in ("usb_contract.py", "firmware_probe.py", "proto_g2.py", "auto_match.py"):
        src = REPO / "flasher" / fname
        shutil.copy2(src, fl_dst / fname)

    # Remove a stale generated index when refreshing an old local build.
    (DST / "official_sources.json").unlink(missing_ok=True)

    total_files = sum(1 for _ in DST.rglob("*.py"))
    total_kb = sum(p.stat().st_size for p in DST.rglob("*") if p.is_file()) / 1024.0
    print(f"Synced {total_files} Python files ({total_kb:.1f} KB)")


if __name__ == "__main__":
    try:
        sync()
    except Exception as exc:
        sys.exit(f"Mobile staging failed ({type(exc).__name__})")
