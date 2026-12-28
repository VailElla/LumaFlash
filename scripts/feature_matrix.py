#!/usr/bin/env python3
"""Export the reviewed, per-image feature inventory without opening any firmware."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "keypatch"))
import feature_catalog as catalog  # noqa: E402
import feature_config  # noqa: E402
import feature_evidence as evidence  # noqa: E402
import target_identity  # noqa: E402

import devices  # noqa: E402


def rows():
    ids = devices.DEVICE_IDS
    if len(set(ids)) != len(ids) or set(ids) != catalog.ALL or set(ids) != set(target_identity.TARGETS):
        raise ValueError("Device registration, identity and role tables differ")
    for did in sorted(ids):
        row = feature_config.project(devices.load(did).DEVICE)
        identity, caps = row["identity"], row["capabilities"]
        if not identity["matched"] or identity["target_id"] != did:
            raise ValueError(f"Unverified input declaration for {did}")
        radio = caps["radio"]
        for code, (label, _) in evidence.FEATURES.items():
            control = caps["controls"].get(code, {})
            field = evidence.FIELDS.get(code)
            sources = []
            if control:
                sources.append("controls." + code)
            if field and caps.get(field):
                sources.append(field)
            detail = caps["unverified"].get(code, "")
            if code in ("A03", "A04") and control:
                detail = radio["preference_path"]
            if code == "A12":
                routes = [radio["entry"]]
                if radio["mode_link_tx"]:
                    routes.append("主控模式联动默认关，入口为" + radio["mode_link_entry"])
                    sources.append("radio.mode_link_tx")
                if radio["mode_link_rx"]:
                    routes.append("无线 RX 默认跟随同频道、同 ID 的模式")
                    sources.append("radio.mode_link_rx")
                if radio["mode_link_tx"] or radio["mode_link_rx"]:
                    routes.append("OFF / KEY / AR" if radio["ar_selectable"] else "OFF / KEY")
                detail = "。".join(s.rstrip("。") for s in routes if s)
            if code == "A13":
                detail = radio["ar_limit"] or radio["ar"]
            if code == "C13" and caps["touch"]:
                detail = "触控硬件，" + ("构建可选" if control else "无独立构建项")
            if code == "B01" and control:
                detail = f"{caps['shoot']} · {' / '.join(caps['shoot_modes'])}"
            if code == "B02" and did in catalog.TX:
                detail = "构建值 0–3，独立于频道和无线 ID" if control else "无独立机位编号"
            if code == "B07" and control:
                detail = caps["center_input"]
            if code == "B12" and control:
                detail = f"{len(identity['components'])} 个内置部件，合体回执与分离触发分别验证"
            if code == "B13" and control:
                detail = "按卡口、部件、协议和同步分列，机身独立路数待实测"
            if code == "B14" and did in catalog.TX | catalog.STUDIO:
                detail = "接收选「增强」时，TTL 本组 E6 只回显" if caps["fec_echo"] else "无已核实远端回报，仅显示本地设置"
            if code in ("A05", "A14") and did in catalog.TX:
                paths = caps["tcm"]
                entries = []
                if code == "A14" and paths["local"]:
                    entries.append("机顶本机灯头")
                if paths["groups"]:
                    entries.append("逐组记录，长按整组转换" if paths["groups"] == "bank" else "逐组记录与转换")
                detail = "，".join(entries) if entries else "仅验证公共模型，未确认本版机内入口"
            if code == "B06" and caps["preset_capacity"]:
                detail = f"容量 {caps['preset_capacity']}，当前 {caps['presets'] or 0}"
            if did in catalog.MANUAL_OUTPUTS:
                detail = catalog.MANUAL_OUTPUTS[did]["checks"].get(code, detail)
            if control.get("limitation") and control["limitation"] not in detail:
                detail = "。".join(x.rstrip("。") for x in (detail, control["limitation"]) if x)
            yield {
                "目标 ID": did,
                "机型": row["model"],
                "输入版本": identity["input_version"],
                "输入 SHA-256": identity["input_sha256"],
                "升级协议": identity["generation"],
                "板型": identity["board"],
                "卡口": identity["mount"],
                "功能码": code,
                "功能": label,
                "迁移判定": caps["assessments"][code],
                "目录依据": ", ".join(sources),
                "构建依赖": ", ".join(control.get("requires", ())),
                "默认构建": control.get("state", ""),
                "补充说明": detail,
                "实机证据": "未登记" if sources or caps["assessments"][code] != "不适用" else "",
            }


def main():
    writer = None
    for row in rows():
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)


if __name__ == "__main__":
    main()
