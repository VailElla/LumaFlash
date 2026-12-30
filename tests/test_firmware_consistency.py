"""Pin the current per-image contract separately from historical migration ledgers.

Use --write after reviewing native replays. The CSV is an inventory, not proof
that a model's controls exist on physical equipment.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "keypatch"))

import common
import devices
import feature_catalog as c
import feature_config
import feature_evidence
from radio_settings import Preferences, restore
from scripts.feature_matrix import rows

LEDGER = ROOT / "docs/firmware-consistency.csv"
RELEASE = json.loads((ROOT / "scripts/firmware/release.json").read_text(encoding="utf-8"))
STATES = {"built_in": "内置", "enabled": "开启", "disabled": "未选", "unavailable": "互斥"}


def inventory():
    buf = io.StringIO()
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(("系列", "目标 ID", "输入版本", "板型", "卡口", "角色", "TTL 发射", "TTL 接收",
                  "收发设置入口", "KEY 入口", "AR", "手动接收下限", "手动接收回放组数", "机内 TCM", "机内 TCM 入口",
                  "光控屏蔽对象", "预设容量", "本机造型灯闪光", "独立灯具", "灯光编程", "闪光色温"))
    for did, record in sorted(RELEASE["targets"].items(), key=lambda item: (item[1]["family"], item[0])):
        info = devices.load(did).DEVICE
        row = feature_config.project(info)
        ident, caps = row["identity"], row["capabilities"]
        if not ident["matched"] or ident["input_sha256"] != record["input_sha256"]:
            raise ValueError(f"{did} input mismatch")
        radio, tcm = caps["radio"], caps["tcm"]

        def state(key):
            return STATES[caps["controls"][key]["state"]] if key in caps["controls"] else "—"

        role = ("外接接收" if did in c.RELAY else "收发" if did in c.DUAL else
                "主控" if did in c.TX else "手动灯" if did in c.MANUAL else "接收灯")
        conversion = (["本灯"] if tcm["local"] else [])
        if tcm["groups"]:
            conversion.append({"individual": "逐组", "bank": "整套"}[tcm["groups"]])
        optical = ("S1/S2" if did in c.PHOTOCELL_SKIP else "光控角色" if did in c.OPTICAL_ROLE_SKIP else
                   "固定跳过光控角色" if did in c.RADIO_ONLY_CYCLE else "—")
        floor = groups = "—"
        if caps["receiver"]:
            limit, _ = c.manual_receiver(did, common.normalize_options(info))
            floor = f"1/{2 ** (limit // 10)}"
            groups = 16
        out.writerow((record["family"], did, ident["input_version"], ident["board"], ident["mount"],
                      role, state("A03"), state("A04"), radio["preference_path"], radio["entry"],
                      state("A13"), floor, groups, "、".join(conversion) or "—", caps["tcm_path"] or "—", optical,
                      caps["preset_capacity"] or "—", state("C01"), state("C06"), state("C08"), state("C07")))
    return buf.getvalue()


class Consistency(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(set(RELEASE["targets"]), set(devices.DEVICE_IDS))
        self.assertEqual(RELEASE["pairing"], "D789")
        self.assertEqual(inventory(), LEDGER.read_text(encoding="utf-8"))
        matrix = [(r["目标 ID"], r["功能码"]) for r in rows()]
        self.assertEqual(len(set(matrix)), len(matrix))
        self.assertEqual(len(matrix), 42 * len(devices.DEVICE_IDS))

    def test_optical_controls(self):
        self.assertFalse(c.PHOTOCELL_SKIP & c.OPTICAL_ROLE_SKIP)
        self.assertEqual(c.OPTICAL_SKIP, c.DUAL - c.RADIO_ONLY_CYCLE)
        for did in ("v860iin_g3", "it32r"):
            self.assertEqual(feature_evidence.assessments(did)["B08"], "待查代码")
            self.assertIn(did, c.OPTICAL_SKIP)
        for did in c.DUAL:
            caps = feature_config.project(devices.load(did).DEVICE)["capabilities"]
            control = caps["controls"].get("B08")
            if did in c.OPTICAL_SKIP:
                self.assertEqual(control["state"], "built_in", did)
                kind = "S1/S2" if did in c.PHOTOCELL_SKIP else "跳过光控发射和接收"
                self.assertIn(kind, control["limitation"], did)
            else:
                self.assertIsNone(control, did)

    def test_default_and_alternate_builds(self):
        for did in devices.DEVICE_IDS:
            with self.subTest(device=did):
                info = devices.load(did).DEVICE
                row = feature_config.project(info)
                caps = row["capabilities"]
                radio = caps["radio"]
                self.assertTrue(radio["entry"] and radio["persistence"])
                self.assertEqual((radio["pairing"], radio["ar"]), ("key", "full"))
                cold = Preferences(wireless_mode="TX" if did in c.TX else "RX")
                settings = cold.resolve(caps)
                self.assertEqual(settings["pairing_mode"], "ordinary")
                self.assertEqual(settings["selectable"], {"tx": did in c.TX, "rx": did in c.RX})
                changes = dict(key_enabled=True, anti_replay=True, channel=32, rf_id=98)
                if did in c.TX:
                    changes["ttl_protocol"] = "linear"
                if did in c.RX:
                    changes["ttl_receive"] = "standard"
                if did in c.OPTICAL_SKIP:
                    changes["hide_optical"] = True
                prefs = cold.edit(changes, caps)
                saved = prefs.record(row["identity"])
                self.assertEqual(restore(saved, row["identity"], caps, defaults=cold), prefs)
                if did in c.RELAY:
                    self.assertEqual(c.manual_receiver(did, common.normalize_options(info))[0], 100)
                if did not in c.TX:
                    continue
                self.assertEqual(caps["standalone_lights"], did in c.X3_PRO)
                for enabled in (False, True):
                    other = feature_config.project(info, {"led_mgr": enabled})["capabilities"]
                    for code in ("C06", "C08"):
                        self.assertEqual(other["controls"][code]["state"], "enabled" if enabled else "disabled")
                    for code in ("A03", "B01", "B02", "B06", "B07", "C02", "C03"):
                        self.assertEqual(other["controls"][code], caps["controls"][code], code)
                    self.assertEqual(restore(saved, row["identity"], other, defaults=cold), prefs)


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        LEDGER.write_text(inventory(), encoding="utf-8")
    else:
        unittest.main()
