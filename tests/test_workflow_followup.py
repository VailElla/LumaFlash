"""Exercise each open item in the original model workflow inventory.

Each receipt is emitted *after* its scenario's assertions. The public suite
uses the Studio model. References to native checks name the separate tests
requiring local input images, never a promotion of model output to hardware.
"""
from __future__ import annotations

import csv
import io
import sys
import unittest
from collections import Counter

import test_model_workflows as first
from studio.sim import modeling
from studio.sim.manager import SimError
import devices
import feature_catalog as c
import feature_config
import feature_evidence

LEDGER = first.ROOT / "docs" / "workflow-followup.csv"
COLUMNS = ("目标 ID", "型号", "输入版本", "功能码", "功能", "原评估", "回放范围", "操作与观察点", "本地专项", "回放边界")
OPEN = {(d, code) for d in devices.DEVICE_IDS
        for code, value in feature_evidence.assessments(d).items()
        if value != "不适用" and code not in first.workflow_evidence(d)[3]}
WRITE = __name__ == "__main__" and sys.argv[1:] == ["--write"]


def inventory(rows):
    if set(rows) != OPEN or len(OPEN) != 1306:
        raise ValueError(("Unexpected follow-up coverage", sorted(OPEN - set(rows)), sorted(set(rows) - OPEN)))
    for suite in {value[2] for value in rows.values()} - {"—"}:
        if not any((first.ROOT / folder / (suite + ".py")).is_file() for folder in ("tests", "keypatch")):
            raise ValueError(("Missing workflow reference", suite))
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(COLUMNS)
    for (did, code), result in sorted(rows.items()):
        name, assessments = feature_evidence.FEATURES[code]
        writer.writerow((did, devices.load(did).DEVICE["model"], first.target_identity.TARGETS[did].version,
                         code, name, assessments[did], *result))
    return stream.getvalue()


def targets(code):
    return sorted(d for d, k in OPEN if k == code)


def payloads(out):
    return [f["payload_hex"] for f in out["frames"]]


class Followup(unittest.TestCase):
    manager_class = first.ModelStudio
    add = first.Workflows.add
    shoot = first.Workflows.shoot
    controller = first.Workflows.controller
    written = {}

    def setUp(self):
        self.studio = self.manager_class()
        self.addCleanup(self.studio.close)
        self.receipts = {}

    def note(self, did, code, kind, observed, suite, boundary):
        key = did, code
        self.assertIn(key, OPEN)
        self.assertNotIn(key, self.receipts)
        self.receipts[key] = kind, observed, suite, boundary

    def complete(self, *codes):
        self.assertEqual(set(self.receipts), {k for k in OPEN if k[1] in codes})
        if WRITE:
            self.assertFalse(self.receipts.keys() & self.written.keys())
            self.written.update(self.receipts)
        else:
            self.assertEqual(self.receipts, {k: v for k, v in self.stored().items() if k[1] in codes})

    @staticmethod
    def stored():
        with LEDGER.open(encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            next(reader)
            return {(r[0], r[3]): tuple(r[6:]) for r in reader}

    def test_inventory(self):
        if not WRITE:
            rows = self.stored()
            self.assertEqual(LEDGER.read_text(encoding="utf-8"), inventory(rows))
            summary = (first.ROOT / "docs" / "MODEL-WORKFLOWS.md").read_text(encoding="utf-8")
            for kind, count in Counter(row[0] for row in rows.values()).items():
                self.assertIn(f"| {kind} | {count} |", summary)

    def test_external_power(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        for did in targets("A07"):
            with self.subTest(master=did):
                try:
                    original = self.controller(did, group="A")
                    self.add("lamp", "ad200proii_mask", group="A", options={"unlock_8192": True})
                    enabled = did in c.X2T | c.XPRO_II | c.X5 | c.IT30 | c.V100
                    if did in c.X2T | c.XPRO_II:
                        with self.assertRaises(SimError):
                            act("master", "set_power_bounds", {"min_power": "1/8192"})
                        cfg("master", {"options": {"min_power": "8192"}})
                    elif enabled:
                        act("master", "set_power_bounds", {"min_power": "1/8192"})
                    else:
                        for action, data in (("set_power_bounds", {"min_power": "1/8192"}),
                                             ("set_group_power", {"group": "A", "power": "1/8192"})):
                            with self.assertRaises(SimError):
                                act("master", action, data)
                        same = cfg("master", {})["node"]
                        self.assertEqual((same["tx_count"], same["groups_state"]), (0, original["groups_state"]))
                    power, packet = ("1/8192", "A90ABC82") if enabled else ("1/1024", "A90ABC64")
                    edited = act("master", "set_group_power", {"group": "A", "power": power})
                    self.assertEqual(payloads(edited), [packet])
                    self.assertEqual(edited["nodes"][1]["power"], power)
                    self.assertEqual(edited["node"]["groups_state"]["B"]["mode"], "OFF")
                    for count, action in enumerate(("shutter_fire", "hss_fire", "shutter_fire"), 1):
                        out = act("master", action)
                        self.assertIn(packet, payloads(out))
                        self.assertEqual(payloads(out).count("D5190000"), 1)
                        self.assertEqual((out["nodes"][1]["flash_count"], out["nodes"][1]["power"]), (count, power))
                    if did in c.DUAL:
                        self.assertEqual(out["node"]["power"], original["power"])
                        local = act("master", "set_power", {"power": "1/8192"})
                        self.assertEqual(local["node"]["power"], "1/1024")
                        self.assertEqual(local["node"]["groups_state"]["A"]["power"], power)
                        self.assertFalse(local["frames"])
                    if enabled:
                        cfg("master", {"shoot_mode": "ONE"})
                        if did in c.X2T | c.XPRO_II:
                            cfg("master", {"options": {"min_power": "256"}})
                        else:
                            act("master", "set_power_bounds", {"min_power": "1/256"})
                        once = act("master", "shutter_fire")
                        self.assertIn("A90ABC50", payloads(once))
                        self.assertEqual(once["nodes"][1]["power"], "1/256")
                        again = act("master", "shutter_fire")
                        if did == "it32_wz":
                            self.assertEqual(payloads(again), ["A90AB101", "A90BB101", "A950B300",
                                                              "A90ABC50", "A950B402", "D5190000"])
                            self.assertEqual(again["nodes"][1]["flash_count"], once["nodes"][1]["flash_count"] + 1)
                        else:
                            self.assertEqual(payloads(again), ["D5190000"])
                    dial = did in c.X2T | c.XPRO_II
                    self.note(did, "A07", "固件发包" if dial else "协议操作" if enabled else "限制回放",
                              ("外灯 1/8192，收窄后 ONE 每次准备发送启用组功率" if did == "it32_wz" else
                               "外灯 1/8192，收窄后 ONE 仅刷新一次" if enabled else
                               "拒绝越界，保留组表，改用 1/1024") + "，普通和高速均只释放一次",
                              "verify_external_limits" if dial else "verify_manual_receive",
                              "拨轮值和快门之间的整机调度、实际能量" if dial else "主控面板与灯端实际能量")
                finally:
                    self.studio.close()
        self.complete("A07")

    def test_local_and_received_power(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        extended = {"ad100", "ad200", "ad200_v1", "ad200a"}
        self.controller("x3pros", options={"min_power": "8192"})
        for did in targets("A08"):
            with self.subTest(lamp=did):
                try:
                    self.add("lamp", did, group="A", mode="M")
                    if did in extended:
                        cfg("lamp", {"options": {"unlock_8192": True}})
                    else:
                        with self.assertRaises(ValueError):
                            cfg("lamp", {"min_power": "1/8192"})
                    floor = "1/8192" if did in extended else "1/256" if did == "ad600bm_g3" else "1/1024"
                    low = act("lamp", "set_power", {"power": "1/8192"})
                    self.assertEqual((low["node"]["power"], low["node"]["min_power"]), (floor, floor))
                    self.assertFalse(low["frames"])
                    self.assertEqual(act("lamp", "test_flash")["node"]["flash_count"], 1)
                    self.assertEqual(act("lamp", "power_down", {"step": 10})["node"]["power"], floor)
                    act("master", "set_group_power", {"group": "A", "power": "1/8192"})
                    for count, action in enumerate(("shutter_fire", "hss_fire", "shutter_fire"), 2):
                        out = act("master", action)
                        self.assertEqual("A950B301" in payloads(out), action == "hss_fire")
                        lamp = out["nodes"][1]
                        self.assertEqual((lamp["mode"], lamp["power"], lamp["flash_count"]), ("M", floor, count))
                    cfg("lamp", {"head_ready": False})
                    self.assertEqual(self.shoot("hss_fire")["flash_count"], 4)
                    cfg("lamp", {"head_ready": True})
                    self.assertEqual(self.shoot()["flash_count"], 5)
                    if did in extended:
                        restored = cfg("lamp", {"options": {"unlock_8192": False}})["node"]
                        self.assertEqual(restored["power"], "1/1024")
                        self.assertEqual(self.shoot()["power"], "1/1024")
                    if did == "ad100proii":
                        for minimum in ("256", "512", "1024"):
                            cfg("lamp", {"options": {"min_power": minimum}})
                            self.assertEqual(self.shoot()["power"], "1/" + minimum)
                    suite = "verify_dual_manual" if did == "p2400" else "verify_manual_receive"
                    self.note(did, "A08", "固件档位" if did in extended else "限制回放",
                              f"本机试闪及 BC 82 接收，最低档 {floor}", suite, "低档校准和实际发光")
                    if (did, "A09") in OPEN:
                        native = did in c.HSS_M
                        self.note(did, "A09", "固件档位" if native else "协议操作",
                                  f"普通、高速、普通均保留 {floor}，未就绪拦截后恢复" +
                                  ("，接收档位送入高速查表" if native else "，限协议与接收值"),
                                  "verify_low_hss" if native else suite,
                                  "释放时序、能量和遮幅" if native else "高速定时器、能量和遮幅")
                finally:
                    self.studio.remove_node("lamp")
        self.complete("A08", "A09")

    def test_upper_limit(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        for did in targets("A10"):
            with self.subTest(device=did):
                try:
                    info = devices.load(did).DEVICE
                    high = feature_config.power_axis(info, "max_power", "1.3")
                    extended = did in c.XPRO_II | c.X2T | {"ad100", "ad200", "ad200a", "ad200_v1"}
                    self.assertEqual(high["status"], "exact" if extended else "unmapped")
                    if did in c.TX:
                        self.controller(did, group="A")
                        self.add("lamp", "ad200proii_mask", group="A")
                        if extended:
                            cfg("master", {"options": high["patch"]})
                        act("master", "set_group_power", {"group": "A", "power": "1/2"})
                        full = act("master", "set_group_power", {"group": "A", "delta": 20})
                        self.assertEqual(payloads(full), ["A90ABC00"])
                        plus = act("master", "set_group_power", {"group": "A", "delta": 10})
                        allowed = did != "v860iin_g3"
                        self.assertEqual(plus["node"]["groups_state"]["A"]["power"],
                                         "1.1/1" if allowed else "1/1")
                        self.assertEqual(payloads(plus), ["A90ABCFE" if allowed else "A90ABC00"])
                        self.assertFalse(plus["nodes"][1]["flash_count"])
                        # Narrow the range and check that a stale FE is never emitted.
                        act("master", "set_power_bounds", {"max_power": "1/1"})
                        with self.assertRaises(SimError):
                            act("master", "set_group_power", {"group": "A", "power": "1.1/1"})
                        out = act("master", "shutter_fire")
                        self.assertIn("A90ABC00", payloads(out))
                        self.assertNotIn("A90ABCFE", payloads(out))
                        self.assertEqual(out["nodes"][1]["power"], "1/1")
                        self.studio.close()
                    if did in c.LAMPS:
                        self.add("lamp", did, group="A", mode="M", power="1/2")
                        if extended:
                            cfg("lamp", {"options": high["patch"]})
                        self.assertEqual(act("lamp", "power_up", {"step": 20})["node"]["power"], "1/1")
                        plus = act("lamp", "power_up", {"step": 10})["node"]
                        available = did not in c.IT32 | c.V100 | {"v860iin_g3", "ad600bm_g3"}
                        self.assertEqual(plus["power"], "1.1/1" if available else "1/1")
                        if available:
                            off = feature_config.power_axis(info, "max_power", "stock")["patch"]
                            self.assertTrue(off)
                            self.assertEqual(cfg("lamp", {"options": off})["node"]["power"], "1/1")
                        self.controller("x3pros")
                        got = self.shoot("set_group_power", group="A", power="1.1/1")
                        self.assertEqual((got["power"], got["flash_count"]), ("1/1", 0))
                        self.assertEqual(self.shoot()["flash_count"], 1)
                    dial = did in c.X2T | c.XPRO_II
                    self.note(did, "A10", "固件发包" if dial else "协议操作" if extended else "限制回放",
                              ("上限 1.3 仍共用 FE 请求" if extended else "不开放 1.3") +
                              "，逐档经过 1/1，关闭或受限后保持普通上限",
                              "verify_external_limits" if dial else
                              "verify_manual_receive" if did in c.LAMPS else "verify_model_operations",
                              "驱动使能、保护与实际能量")
                finally:
                    self.studio.close()

        self.complete("A10")

    def test_compensation(self):
        act = self.studio.node_action
        for did in targets("B14"):
            with self.subTest(device=did):
                try:
                    if did in c.TX:
                        self.controller(did, ttl_protocol="linear",
                                        groups_state={"A": {"mode": "TTL"}, "B": {"mode": "OFF"}})
                        self.add("lamp", "ad300", group="A")
                        for ev, expected in ((1, 184), (-1, 168), (0, 176)):
                            edit = act("master", "set_group_ev", {"group": "A", "ev": ev})
                            self.assertEqual(edit["node"]["groups_state"]["A"]["ttl_comp"], ev)
                            self.assertEqual(payloads(edit), [f"A90AD2{30+ev*10:02X}"] if did in c.TRIGGERS else [])
                            self.assertIsNone(edit["nodes"][1]["fec_echo"])
                            main = act("master", "shutter_fire", {"meter_ev": {"A": -2}})
                            self.assertIn(f"A90AE5{expected:02X}", payloads(main))
                            self.assertFalse(any(p[4:6] in ("D2", "E6") for p in payloads(main)))
                            sample = main["nodes"][1]["last_measurement"]
                            self.assertEqual((sample["value"], sample["applied_fec"]), (expected, 0))
                            final = self.shoot("hss_fire", e5={"A": 152})
                            self.assertEqual(final["last_measurement"]["value"], 152)
                            self.assertIsNone(final["fec_echo"])
                        self.note(did, "B14", "协议操作", "正负及零补偿只计一次，高速直传保持给定值，主闪无回显包",
                                  "verify_model_operations", "面板空闲时的原生回显入口")
                    else:
                        self.controller("x3pros", ttl_protocol="linear", selected_groups=["A"],
                                        groups_state={"A": {"mode": "TTL"}})
                        lamp = self.add("lamp", did, group="A", mode="TTL")
                        for key, values in ((0xD2, (0, 30, 60)), (0xE6, (159, 160, 169, 178, 179))):
                            for value in values:
                                got = self.shoot("send_raw", hex=f"A90A{key:02X}{value:02X}")
                                self.assertEqual((got["ttl_comp"], got["fec_echo"], got["flash_count"]),
                                                 (lamp["ttl_comp"], None, 0))
                        sample = self.shoot(e5={"A": 152})["last_measurement"]
                        self.assertEqual((sample["value"], sample["applied_fec"]), (152, 0))
                        self.note(did, "B14", "限制回放", "D2 与 E6 不改本机补偿，随后 E5 测光保持原值",
                                  "verify_lamp_properties", "面板显示及其他协议")
                finally:
                    self.studio.close()
        self.complete("B14")

    def test_group_layout(self):
        act = self.studio.node_action
        three = {"x3n", "x2tn", "x2tn_z01", "x2tp", "x2ts", "x2ts_v1", "xpro2s", "xpro2n", "xpro2l"}
        for did in targets("B04"):
            with self.subTest(master=did):
                try:
                    layout = "ABCDEF123" if did in c.X3 else "ABCDEF0123456789"
                    allowed = "ABC" if did in three else "ABCDE"
                    master = self.controller(did, selected_groups=list(layout))
                    self.assertEqual(master["ttl_limits"]["selectable"], allowed)
                    self.add("lamp", "ad200proii_mask", group="A")
                    for group in "ABCDEF0123456789":
                        self.studio.update_node_config("lamp", {"group": group})
                        if group not in layout:
                            with self.assertRaises(SimError):
                                act("master", "set_group_power", {"group": group, "power": "1/4"})
                            continue
                        change = act("master", "set_group_power", {"group": group, "power": "1/4"})
                        self.assertEqual(payloads(change)[-1], f"A90{group}BC14")
                        self.assertEqual(change["nodes"][1]["power"], "1/4")
                        if group in allowed:
                            entered = act("master", "set_group_mode", {"group": group, "mode": "TTL"})
                            self.assertEqual(payloads(entered), [f"A90{group}B100"])
                        else:
                            with self.assertRaises(SimError):
                                act("master", "set_group_mode", {"group": group, "mode": "TTL"})
                        off = act("master", "set_group_mode", {"group": group, "mode": "OFF"})
                        self.assertEqual(payloads(off), [f"A90{group}BCFF"])
                        self.assertEqual((off["nodes"][1]["mode"], off["nodes"][1]["flash_count"]), ("OFF", 0))
                    suite = ("verify_x3_controls" if did in c.X3 else "verify_x2t_panel"
                             if did in c.X2T else "verify_trigger_groups")
                    self.note(did, "B04", "协议操作",
                              f"逐地址改档和关闭，手动可选 {layout}，TTL 可选 {allowed}",
                              suite, "实体按键及独立预闪路数")
                finally:
                    self.studio.close()
        self.complete("B04")

    def test_single_group(self):
        act = self.studio.node_action
        for did in targets("B05"):
            with self.subTest(master=did):
                try:
                    self.controller(did, ttl_protocol="linear",
                                    groups_state={"A": {"mode": "M", "power": "1/8"},
                                                  "B": {"mode": "M", "power": "1/32"}})
                    for group in "AB":
                        self.add(group, "ad300", group=group)
                    before = act("master", "shutter_fire")
                    a, b = before["nodes"][1:]
                    self.assertEqual((a["power"], b["power"]), ("1/8", "1/32"))
                    for action, params in (("set_group_power", {"power": "1/4"}),
                                           ("set_group_mode", {"mode": "TTL"}),
                                           ("set_group_ev", {"ev": -1})):
                        change = act("master", action, {"group": "A", **params})
                        self.assertEqual(change["node"]["groups_state"]["B"], before["node"]["groups_state"]["B"])
                        self.assertTrue(all(p.startswith("A90A") for p in payloads(change)))
                        self.assertEqual(change["nodes"][2]["power"], "1/32")
                    screen, _ = self.studio.node_screen("master")
                    rows = screen["status_panel"]["groups_state"]
                    self.assertEqual((rows["A"]["mode"], rows["A"]["ttl_comp"]), ("TTL", -1))
                    self.assertEqual((rows["B"]["mode"], rows["B"]["power"]), ("M", "1/32"))
                    out = act("master", "shutter_fire", {"meter_ev": {"A": -2}})
                    self.assertEqual(out["nodes"][1]["last_measurement"]["value"], 168)
                    self.assertEqual(out["nodes"][2]["power"], "1/32")
                    self.assertEqual([node["flash_count"] for node in out["nodes"][1:]], [2, 2])
                    self.note(did, "B05", "协议操作", "同一状态屏改 A 组手动、TTL 及补偿，B 组功率和出光次数保持独立",
                              "verify_x3pro_display" if did in c.X3_PRO else "—",
                              "同屏页面布局、按键及刷新")
                finally:
                    self.studio.close()
        self.complete("B05")

    def test_unconfirmed_editors(self):
        from test_preset_preview import preview

        act = self.studio.node_action
        cfg = self.studio.update_node_config
        # A known scene source does not grant the destination any capacity.
        sample = {"slot": 1, "groups": {"A": {"mode": "M", "power_code": 50}}}
        for did in targets("B06"):
            with self.subTest(master=did):
                try:
                    before = self.controller(did)
                    node = self.studio._get_node("master")
                    native = did in c.SCENE_PAGES
                    self.assertEqual(node.build_caps["preset_capacity"], c.SLOTS[did] if native else None)
                    for slot in (1, 3, 8):
                        plan = preview(sample, node, selected=["A"], slot=slot, occupied=[1])
                        if native:
                            self.assertEqual(plan["slot_status"],
                                             {1: "confirm_overwrite", 3: "available", 8: "out_of_range"}[slot])
                        else:
                            self.assertEqual((plan["slot_status"], plan["edits"]), ("client_only", {}))
                    with self.assertRaises(ValueError):
                        cfg("master", {"options": {"preset": True}})
                    self.note(did, "B06", "入口待核", "向 P1、P3、P8 预览，容量未确认，不应用覆盖或写入",
                              "test_preset_preview", "存储容量、持久化及断电恢复")
                    if (did, "B09") in OPEN:
                        single = did in c.MENU_ZOOM
                        self.assertEqual("set_zoom" in before["supported_actions"], single)
                        self.add("lamp", "v1s", group="A")
                        for group in (("0", "ALL") if single else ("A", "ALL")):
                            with self.assertRaises(SimError):
                                act("master", "set_zoom", {"group": group, "zoom_mm": 105})
                        self.assertEqual(cfg("lamp", {})["node"]["rx_count"], 0)
                        # Test the opposite role too. A received zoom target
                        # is independent of this unit having a TX editor.
                        self.studio.remove_node("lamp")
                        cfg("master", {"wireless_mode": "RX", "group": "A"})
                        self.add("other", "v480s", wireless_mode="TX", group="A",
                                 selected_groups=["A", "B"],
                                 groups_state={"A": {"mode": "M"}, "B": {"mode": "M"}})
                        for group, mm in (("A", 35), ("B", 70), ("A", 105), ("A", 200)):
                            result = act("other", "set_zoom", {"group": group, "zoom_mm": mm})
                            self.assertEqual(payloads(result), [f"A90{group}B2{mm:02X}"])
                            target = c.zoom_target(did, mm) if group == "A" else None
                            delivery = result["frames"][0]["deliveries"][0]
                            self.assertEqual(delivery["detail"].get("target_byte"), target)
                            self.assertEqual(result["nodes"][0]["flash_count"], 0)
                        self.assertEqual(result["nodes"][0]["zoom_mm"], 200 if did in c.ZOOM_INDEXED else 0)
                        self.note(did, "B09", "入口待核", "拒绝主控变焦，切回接收后" +
                                  ("本组 B2 写目标，异组忽略" if did in c.ZOOM_INDEXED else "无对应 B2 目标"),
                                  "verify_zoom", "主控操作入口与马达位置")
                    after = act("master", "reboot_node")["node"]
                    self.assertEqual((after["groups_state"], after["tx_count"]), (before["groups_state"], 0))
                finally:
                    self.studio.close()
        self.complete("B06", "B09")

    def test_optical_switch(self):
        for did in targets("B08"):
            with self.subTest(lamp=did):
                before = self.add("lamp", did, group="A", power="1/16")
                for field, value in (("hide_optical", True), ("wireless_mode", "OPT_RX"),
                                     ("wireless_mode", "OPT_TX")):
                    with self.assertRaises(ValueError):
                        self.studio.update_node_config("lamp", {"power": "1/4", field: value})
                for action in ("set_hide_optical", "toggle_hide_optical"):
                    self.assertNotIn(action, before["supported_actions"])
                    with self.assertRaises(SimError):
                        self.studio.node_action("lamp", action, {"enabled": True})
                out = self.studio.node_action("lamp", "test_flash")
                self.assertEqual((out["node"]["power"], out["node"]["wireless_mode"],
                                  out["node"]["flash_count"], out["frames"]), ("1/16", "RX", 1, []))
                self.note(did, "B08", "入口待核", "屏蔽开关与光控角色未开放，错误配置回滚后仍可本机试闪",
                          "verify_radio_settings", "光控硬件和独立设置路径")
                self.studio.remove_node("lamp")
        self.complete("B08")

    def test_lamp_properties(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        self.controller("x3pros")
        for did in sorted(c.LAMPS):
            with self.subTest(lamp=did):
                try:
                    initial = self.add("lamp", did, group="A", power="1/8")
                    # Verify the bus is live before testing silent properties.
                    self.assertEqual(self.shoot("send_raw", hex="A90ABC32")["power"], "1/32")
                    wrong = self.shoot("send_raw", hex="A90BD144")
                    self.assertEqual(wrong["led_dim"], initial["led_dim"])
                    on = self.shoot("send_raw", hex="A90AD301")
                    self.assertEqual(on["modeling_lamp"], did in modeling.SWITCH)
                    for packet, slot in (("0AD600", 1), ("0BD601", 1), ("0AD601", 2), ("0AD602", 2),
                                         ("0AD300", 0), ("0AD600", 0), ("0AD301", 2),
                                         ("50D600", 2 if did == "p2400" else 1), ("0AD600", 1)):
                        state = self.shoot("send_raw", hex="A9" + packet)
                        self.assertEqual(state["led_mode_slot"], slot if did in modeling.PERCENT else None)
                        self.assertFalse(state["led_flash_mode"])
                    broad = self.shoot("send_raw", hex="A950D300")
                    self.assertEqual(broad["modeling_lamp"], did == "p2400")
                    broad = self.shoot("send_raw", hex="A950D15C")
                    expected = modeling.slot(did, 80 if did == "p2400" else 92)
                    self.assertEqual(broad["led_target_slot"], expected)
                    for level in (1, 10, 11, 30, 31, 60, 61, 100, 0, 74):
                        before = cfg("lamp", {})["node"]
                        after = self.shoot("send_raw", hex=f"A90AD1{level:02X}")
                        slot = modeling.slot(did, level)
                        expected = before["led_target_slot"] if slot is None else slot
                        self.assertEqual((after["led_target_slot"], after["flash_count"]), (expected, 0))
                    before = self.shoot("send_raw", hex="A90AD300")
                    self.assertFalse(before["modeling_lamp"])
                    if did in modeling.THREE:
                        self.assertEqual(before["led_target_slot"], 0)
                        restored = self.shoot("send_raw", hex="A90AD301")
                        self.assertEqual((restored["modeling_lamp"], restored["led_target_slot"]), (True, 3))
                        before = self.shoot("send_raw", hex="A90AD300")
                        self.assertEqual(before["led_target_slot"], 0)
                    for packet in ("A90BD828", "A90AD811", "A90AD865", "A90AC32B", "A90AD602"):
                        got = self.shoot("send_raw", hex=packet)
                        self.assertEqual((got["led_cct"], got["flash_cct"], got["led_flash_mode"]),
                                         (before["led_cct"], before["flash_cct"], False))
                    if (did, "C05") in OPEN:
                        for address in ("0A", "50"):
                            for value in (18, 28, 40, 55, 60, 100):
                                got = self.shoot("send_raw", hex=f"A9{address}D8{value:02X}")
                                self.assertEqual((got["led_cct"], got["power"], got["led_target_slot"]),
                                                 (before["led_cct"], "1/32", before["led_target_slot"]))
                                self.assertFalse(got["modeling_lamp"])
                        self.note(did, "C05", "限制回放", "本组、异组和广播 D8 不改色温，手动功率和亮度档独立",
                                  "verify_lamp_properties", "其他灯头组合、接收入口与灯光色温")
                    if (did, "C04") in OPEN:
                        with self.assertRaises(ValueError):
                            cfg("lamp", {"power": "1/2", "led_cct": 4200})
                        with self.assertRaises(SimError):
                            act("lamp", "led_control", {"dim": 80, "cct": 4200})
                        same = cfg("lamp", {})["node"]
                        self.assertEqual((same["power"], same["led_dim"]), ("1/32", before["led_dim"]))
                        self.note(did, "C04", "限制回放", "本机调色入口未开放，复合编辑回滚，D1 亮度可独立变化",
                                  "verify_lamp_properties", "灯头型号与双色温硬件")
                    if (did, "C01") in OPEN:
                        self.pulse(did)
                finally:
                    self.studio.remove_node("lamp")
        self.complete("C01", "C04", "C05")

    def pulse(self, did):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        switches = c.V480 | c.V100 | c.PRO_II | {"ad600bmii"}
        if did in switches:
            active = act("lamp", "led_control", {"flash_mode": True, "dim": 55})
            self.assertEqual((active["frames"], active["node"]["led_live_dim"]), ([], 0))
            for busy, count in ((True, 0), (False, 1)):
                cfg("lamp", {"protected": busy})
                shot = act("lamp", "test_flash")["node"]
                self.assertEqual((shot["led_pulse_count"], shot["led_live_dim"]), (count, 0))
            self.assertEqual(shot["led_last_restore_dim"], 55)
            disabled = cfg("lamp", {"options": {"led_flash_mode": False}})["node"]
            self.assertFalse(disabled["led_flash_mode"])
            self.assertEqual(disabled["led_live_dim"], 55)
            self.assertEqual(act("lamp", "test_flash")["node"]["led_pulse_count"], 1)
            trace = "DAC 设值、使能和归零" if did in c.V100 | c.V480 else "PWM 首帧、保持、禁止输出和结束"
            self.note(did, "C01", "固件档位", "试闪与待机切换，本组接收、异组隔离，核对" + trace,
                      "verify_lamp_pulse", "实际脉冲、亮度与保持时间")
        else:
            if did in c.LOCAL_PULSE:
                cfg("lamp", {"options": {"led_flash_mode": False}})
            self.note(did, "C01", "入口待核", "D6 不自动启用本机闪光，未登记独立闪光开关",
                      "verify_lamp_properties", "本机灯头、闪光模式入口及实际响应")
        with self.assertRaises(SimError):
            act("lamp", "toggle_led_flash_mode", {"enabled": True})
        with self.assertRaises(ValueError):
            cfg("lamp", {"led_flash_mode": True})
        current = cfg("lamp", {})["node"]
        self.assertNotIn("toggle_led_flash_mode", current["supported_actions"])
        self.assertFalse(current["led_flash_mode"])

    def test_unconfirmed_lighting(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        for did in targets("C08"):
            with self.subTest(master=did):
                try:
                    master = self.controller(did)
                    self.add("lamp", "ad300", group="A")
                    if did not in c.MODELING_REMOTE:
                        for field, value, code in (("dim", 55, "C02"), ("cct", 4200, "C03")):
                            with self.assertRaises(SimError):
                                act("master", "led_control", {"group": "A", "on": True, field: value})
                            self.assertEqual(cfg("lamp", {})["node"]["rx_count"], 0)
                            if did not in c.USB_DEFAULT:
                                self.note(did, code, "入口待核", f"拒绝未登记的 {field} 复合编辑，接收灯无报文",
                                          "—", "机内入口与发射路径")
                        if did in c.HEAD_EDITOR:
                            self.assertTrue(cfg("master", {"options": {"led_mgr": True}})["node"]["standalone_lights"])
                            cfg("master", {"options": {"led_mgr": False}})
                        else:
                            with self.assertRaises(ValueError):
                                cfg("master", {"options": {"led_mgr": True}})
                        with self.assertRaises(SimError):
                            act("master", "preview_light", {"group": "A", "field": "dim", "value": 40})
                        self.assertEqual(cfg("master", {})["node"]["standalone_lights"], False)
                        self.note(did, "C06", "入口待核", "拒绝独立灯具构建选项和预览，保留现有分组", "verify_lighting_options",
                                  "机内独立灯具管理入口")
                    else:
                        cfg("master", {"options": {"led_mgr": True}})
                    node = self.studio._get_node("master")
                    if did in c.LAMP_STEPS:
                        self.assertIn("C08", node.build_caps["controls"])
                        previous = node.build_caps["standalone_lights"]
                        cfg("master", {"options": {"led_prog": True}})
                        self.assertEqual(node.build_caps["standalone_lights"], previous)
                    else:
                        self.assertNotIn("C08", node.build_caps["controls"])
                        with self.assertRaises(ValueError):
                            cfg("master", {"options": {"led_prog": True}})
                    after = act("master", "reboot_node")["node"]
                    self.assertEqual((after["groups_state"], after["tx_count"]), (master["groups_state"], 0))
                    self.assertEqual(self.shoot()["power"], "1/8")
                    self.note(did, "C08", "入口待核", "无编程控件，拒绝旧版编程开关，重启后手动快门正常",
                              "verify_lighting_options", "时间轴入口、存储和播放")
                    if did in c.USB_DEFAULT:
                        self.usb_lighting(did)
                finally:
                    self.studio.close()
        self.complete("C02", "C03", "C06", "C08")

    def usb_lighting(self, did):
        # No panel editor. Verify the separate EP1 property route without
        # inventing a scene store or treating a C3 as flash-head temperature.
        for i, (group, key, value) in enumerate((
            (10, 0xD3, 1), (10, 0xD1, 55), (10, 0xD8, 42), (11, 0xD1, 99),
            (11, 0xD8, 60), (10, 0xD8, 86), (10, 0xC3, 48), (10, 0xD3, 0),
        )):
            lamp = self.shoot("usb_report", **self.hid(2, group, key, value))
            self.assertEqual((lamp["modeling_lamp"], lamp["flash_count"]), (i < 7, 1))
            if i >= 2:
                self.assertEqual((lamp["led_target_slot"], lamp["led_cct"]), (5, 4000 if i < 5 else 6000))
        self.note(did, "C02", "USB 转发", "机内编辑未开放，USB 发送本组开关、亮度和异组报文，AD300 落在第 5 档",
                  "verify_trigger_ports", "机内调光入口、物理 USB 和实际亮度")
        self.note(did, "C03", "USB 转发", "机内编辑未开放，USB 发送 4200、8600 K，AD300 取 4000、6000 K，异组不改",
                  "verify_trigger_ports", "机内调色入口、物理 USB 和实际色温")

    def test_independent_light_targets(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config

        def preview(field, value, group="A"):
            result = act("master", "preview_light", {"field": field, "value": value, "group": group})
            self.assertFalse(result["frames"])
            return result["node"]["light_draft"]

        def confirm(packet):
            result = act("master", "confirm_light", {"action": "confirm_light"})
            self.assertEqual(payloads(result), [packet])
            self.assertIsNone(result["node"]["light_draft"])
            with self.assertRaises(SimError):
                act("master", "confirm_light")
            return result

        for did in sorted(c.MODELING_REMOTE):
            with self.subTest(master=did):
                try:
                    original = self.controller(did)
                    self.add("lamp", "ad300", group="A")
                    self.assertEqual("preview_light" in original["supported_actions"], did in c.X3_PRO)
                    original = cfg("master", {"options": {"led_mgr": False}})["node"]
                    self.assertNotIn("preview_light", original["supported_actions"])
                    with self.assertRaises(SimError):
                        preview("cct", 4300)
                    with self.assertRaises(SimError):
                        act("master", "led_control", {"group": "A", "flash_cct": 5700})
                    enabled = cfg("master", {"options": {"led_mgr": True}})["node"]
                    self.assertIn("preview_light", enabled["supported_actions"])
                    self.assertFalse(enabled["tx_count"])
                    draft = preview("cct", 4300)
                    for field, value in (("cct", 4301), ("dim", True), ("on", 1), ("flash_cct", 10100)):
                        with self.assertRaises(SimError):
                            preview(field, value)
                        self.assertEqual(cfg("master", {})["node"]["light_draft"], draft)
                    with self.assertRaises(SimError):
                        act("master", "confirm_light", {"group": "B"})
                    self.assertFalse(act("master", "cancel_light")["frames"])
                    with self.assertRaises(SimError):
                        act("master", "confirm_light")
                    for edit in ({"channel": 31}, {"rf_id": 97}, {"group": "B"}, {}):
                        preview("on", True)
                        if edit:
                            cfg("master", edit)
                        else:
                            act("master", "reboot_node")
                        with self.assertRaises(SimError):
                            act("master", "confirm_light")
                    cfg("master", {"channel": 32, "rf_id": 98, "group": "A"})
                    self.assertEqual(cfg("lamp", {})["node"]["rx_count"], 0)
                    for field, value, packet in (("on", True, "D301"), ("dim", 51, "D133"), ("cct", 4300, "D82B")):
                        self.assertEqual(preview(field, value)["payload_hex"], "A90A" + packet)
                        out = confirm("A90A" + packet)
                    lamp = out["nodes"][1]
                    self.assertEqual((lamp["modeling_lamp"], lamp["led_target_slot"], lamp["led_cct"]), (True, 5, 4500))
                    self.assertFalse(out["node"]["groups_state"]["A"]["modeling"])
                    if did in c.X3:
                        with self.assertRaises(SimError):
                            preview("flash_cct", 5700)
                        self.assertIsNone(cfg("master", {})["node"]["light_draft"])
                        self.note(did, "C07", "限制回放", "确认 D8 后保留常亮档，拒绝独立 C3，未触发快门",
                                  "verify_x3_program", "兼容灯具响应")
                    else:
                        for value in (1800, 5700, 10000):
                            preview("flash_cct", value)
                            out = confirm(f"A90AC3{value//100:02X}")
                            journal = out["node"]["light_requests"]["A"]
                            self.assertEqual((journal["cct"], journal["flash_cct"]), (4300, value))
                            lamp = out["nodes"][1]
                            self.assertEqual((lamp["led_cct"], lamp["flash_cct"], lamp["flash_count"]), (4500, 5600, 0))
                        if (did, "C07") in OPEN:
                            suite = ("check_gr_pages" if did in c.IT30 else "check_v100_gr_pages"
                                     if did in c.V100 else "verify_compact_panel")
                            self.note(did, "C07", "固件发包", "常亮 D8 与闪光 C3 独立，确认才发送，取消及地址变化不补发",
                                      suite, "独立灯具收帧与实际色温")
                    preview("cct", 4900, "B")
                    other = confirm("A90BD831")
                    self.assertEqual(other["nodes"][1]["led_cct"], 4500)
                    preview("dim", 44)
                    off = cfg("master", {"options": {"led_mgr": False}})["node"]
                    self.assertIsNone(off["light_draft"])
                    self.assertFalse(off["light_requests"])
                    with self.assertRaises(SimError):
                        act("master", "confirm_light")
                    self.assertEqual(self.shoot("led_control", group="A", cct=5000)["led_cct"], 5000)
                finally:
                    self.studio.close()
        self.complete("C07")

    def test_light_strip_without_gr(self):
        act = self.studio.node_action
        for did in sorted(c.IT30 | c.V100):
            with self.subTest(master=did):
                try:
                    node = self.controller(did, options={"led_mgr": True, "tx_gr_scroll": False})
                    self.assertNotIn("led_control", node["supported_actions"])
                    self.assertIn("preview_light", node["supported_actions"])
                    self.add("lamp", "ad300", group="A")
                    for group in "ABCDEF123":
                        for field, value, code in (("on", True, "D301"), ("dim", 51, "D133"),
                                                   ("cct", 4300, "D82B"), ("flash_cct", 5700, "C339")):
                            params = {"group": group, "field": field, "value": value}
                            self.assertFalse(act("master", "preview_light", params)["frames"])
                            self.assertEqual(payloads(act("master", "confirm_light")), [f"A90{group}{code}"])
                    for group in "0456789":
                        with self.assertRaises(SimError):
                            act("master", "preview_light", {"group": group, "field": "flash_cct", "value": 5700})
                        act("master", "preview_light", {"group": group, "field": "dim", "value": 55})
                        self.assertEqual(payloads(act("master", "confirm_light")), [f"A90{group}D137"])
                finally:
                    self.studio.close()

    @staticmethod
    def hid(cmd, a=0, b=0, c=0, seq=0xB2):
        return {"report_hex": bytes([90, 165, cmd, a, b, c, cmd ^ a ^ b ^ c, seq]).ljust(64, b"\0").hex()}

    def check_usb(self, did):
        def ep(*values):
            return self.studio.node_action("master", "usb_report", self.hid(*values))

        cfg = self.studio.update_node_config
        for bad in ("", "00" * 8, "00" * 65, "?" * 128, 123):
            with self.assertRaises(SimError):
                self.studio.node_action("master", "usb_report", {"report_hex": bad})
        good = self.hid(1, 1)["report_hex"]
        for report in ("00" + good[2:], good[:12] + "ff" + good[14:]):
            bad = self.studio.node_action("master", "usb_report", {"report_hex": report})
            self.assertEqual((bad["frames"], bad["action_result"]["ignored"]), ([], "header"))
        self.assertFalse(ep(6)["frames"])
        pong = ep(5, 1)
        self.assertFalse(pong["frames"])
        if did in c.X3:
            self.assertEqual(pong["action_result"]["ignored"], "command")
        else:
            self.assertEqual(pong["action_result"]["reply_hex"], "5AA58501020086B2" + "00" * 56)
            self.assertEqual(ep(5, 0)["action_result"]["reply_hex"], "5AA58500020087B2" + "00" * 56)
        self.assertEqual(pong["node"]["tx_count"], 0)
        for ch, id_ in ((32, 9), (33, 9), (255, 9), (5, 100), (5, 255)):
            with self.assertRaises(SimError):
                ep(4, ch, id_)
        original = cfg("master", {})["node"]
        self.assertEqual((original["channel"], original["rf_id"]), (32, 98))
        for ch, id_, status in ((1, 0, "blocked_channel"), (12, 45, "blocked_channel"),
                                (32, 45, "blocked_sync")):
            tuned = ep(4, ch - 1, id_)
            self.assertFalse(tuned["frames"])
            self.assertEqual((tuned["node"]["channel"], tuned["node"]["rf_id"]), (ch, id_))
            blocked = ep(1, 1)
            self.assertEqual(blocked["frames"][0]["deliveries"][0]["status"], status)
            self.assertEqual(blocked["nodes"][1]["flash_count"], 0)
        self.assertFalse(ep(4, 31, 98)["frames"])
        for group, code in ((16, 50), (255, 30), (10, 131), (10, 253)):
            with self.assertRaises(SimError):
                ep(2, group, 188, code)
        self.assertEqual(payloads(ep(2, 4, 188, 30)), ["A904BCFF" if did in c.X3 else "A904BC1E"])
        self.assertEqual(payloads(ep(2, 10, 188, 130)), ["A90ABC64" if did in c.X3 else "A90ABC82"])
        if did in c.X3:
            cfg("master", {"options": {"min_power": "stock", "overdrive_level": "off"}})
            self.assertEqual(payloads(ep(2, 10, 188, 130)), ["A90ABC5A"])
            self.assertEqual(payloads(ep(2, 10, 188, 254)), ["A90ABC00"])
            cfg("master", {"options": {"min_power": "8192"}})
            self.assertEqual(payloads(ep(2, 10, 188, 130)), ["A90ABC82"])
        prop = ep(2, 10, 188, 50)
        self.assertEqual(payloads(prop), ["A90ABC32"])
        self.assertEqual(prop["nodes"][1]["power"], "1/32")
        self.assertEqual(ep(2, 11, 188, 40)["nodes"][1]["power"], "1/32")
        self.assertTrue(ep(3, 137)["nodes"][1]["modeling_lamp"])
        self.assertFalse(ep(3, 136)["nodes"][1]["modeling_lamp"])
        for index, copies in enumerate((1, 2, 255, 0), 1):
            shot = ep(1, copies)
            self.assertEqual(payloads(shot), ["D5090000"] * (1 + (copies >= 2)))
            self.assertEqual(shot["nodes"][1]["flash_count"], index)
            self.assertEqual(bool(shot["frames"][-1].get("usb_retry")), copies >= 2)
        cfg("lamp", {"head_ready": False})
        self.assertEqual(ep(1, 2)["nodes"][1]["flash_count"], 4)
        disabled = cfg("master", {"options": {"usb_trigger": False}})["node"]
        self.assertNotIn("usb_report", disabled["supported_actions"])
        with self.assertRaises(SimError):
            ep(1, 1)
        self.assertEqual(cfg("master", {})["node"]["tx_count"], disabled["tx_count"])
        enabled = cfg("master", {"options": {"usb_trigger": True}})["node"]
        self.assertIn("usb_report", enabled["supported_actions"])
        self.assertEqual(payloads(ep(2, 10, 188, 30)), ["A90ABC1E"])

    def test_sender_width_and_copies(self):
        # Compare the same edits and releases in the model and native adapters.
        for did in sorted(c.TRIGGERS):
            with self.subTest(master=did):
                try:
                    self.controller(did)
                    node = self.studio._get_node("master")
                    touch = did in c.X3 | c.X3_PRO
                    for led in ((False, True) if touch else (False,)):
                        if touch:
                            self.studio.update_node_config("master", {"options": {"led_mgr": led}})
                            node = self.studio._get_node("master")
                        for ident, key in ((98, False), (99, False), (37, True)):
                            if key and not touch:
                                continue
                            self.studio.update_node_config("master", {"rf_id": ident, "key_enabled": key})
                            # Ordinary X3 keeps historical compatibility with
                            # KEY OFF at ID=99; both families isolate with KEY ON.
                            dual = did in c.X3 and not key and ident == 99
                            for code in ("d5090000", "d5190000", "d5880000", "d5890000", "a90ad301"):
                                short = code.startswith("d5")
                                frames = node.build_tx_burst(bytes.fromhex(code), kind="short" if short else "prop")
                                single_lamp = did in c.X3 and not led and code in ("d5880000", "d5890000")
                                copies = 2 if dual and not single_lamp else 1
                                self.assertEqual([f["payload"].hex() for f in frames], [code] * copies,
                                                 (did, ident, key, led))
                                if did in c.X3_PRO and node.exec_mode != "protocol_model":
                                    for frame in frames:
                                        self.assertIn("TX_FIFO(2B)" if short else "TX_FIFO(4B)", frame["trace"][-1])
                finally:
                    self.studio.close()

    def test_trigger_ports(self):
        cfg = self.studio.update_node_config
        for did in sorted(c.TRIGGERS):
            with self.subTest(master=did):
                try:
                    master = self.controller(did)
                    self.add("lamp", "ad200proii_mask", group="A")
                    info = devices.load(did).DEVICE
                    active = feature_config.project(info)["capabilities"]
                    controls = active["controls"]
                    self.assertEqual(active["usb_trigger"], did in c.USB_DEFAULT)
                    self.assertEqual("usb_report" in master["supported_actions"], did in c.USB_DEFAULT)
                    self.assertEqual(master["has_bluetooth"], did in c.BLUETOOTH)
                    for code, known, key, boundary in (
                        ("C09", c.USB_DEFAULT, "usb_trigger", "USB 接口、枚举及引闪指令"),
                        ("C10", c.X3_PRO, "bluetooth_control", "直连端口、配对与回传"),
                        ("C11", c.X3 | c.X3_PRO, "devinfo_batt", "电量来源、取样与信息页"),
                        ("C12", c.X3 | c.X3_PRO, "channel_scan", "频道采样及选频页面"),
                    ):
                        if did in known:
                            self.assertIn(code, controls)
                            continue
                        if code == "C09" and did in c.USB_OPTIONAL:
                            self.assertEqual(controls[code]["state"], "disabled")
                            with self.assertRaises(SimError):
                                self.studio.node_action("master", "usb_report", self.hid(1, 1))
                            # Retain the original review before this opt-in route.
                            self.note(did, code, "入口待核", f"未登记 {key}，拒绝强开，配置和发送数不变", "—", boundary)
                            continue
                        # Preserve this historical check of build overrides.
                        # Several later controls are built in, with no switch.
                        if ((code in ("C10", "C12") and did in c.BUTTON_MODULE)
                                or (code == "C12" and did in c.SHORT_SURVEY)
                                or (code == "C11" and did in c.BATTERY_BARS | c.X1T)):
                            self.assertEqual(controls[code]["state"], "built_in")
                        else:
                            self.assertNotIn(code, controls)
                        self.assertNotIn(key, {opt["id"] for opt in master["available_options"]})
                        with self.assertRaises(ValueError):
                            cfg("master", {"options": {key: True}})
                        if code == "C09":
                            with self.assertRaises(SimError):
                                self.studio.node_action("master", "usb_report", self.hid(1, 1))
                        after = cfg("master", {})["node"]
                        for field in ("radio_record", "tx_count", "options", "groups_state"):
                            self.assertEqual(after[field], master[field])
                        self.note(did, code, "入口待核", f"未登记 {key}，拒绝强开，配置和发送数不变", "—", boundary)
                    if did in c.X3:
                        self.assertEqual(controls["C11"]["state"], "enabled")
                        for flag, state in ((False, "disabled"), (True, "enabled")):
                            x = cfg("master", {"options": {"devinfo_batt": flag}})["node"]
                            caps = feature_config.project(info, x["options"])["capabilities"]
                            self.assertEqual(caps["controls"]["C11"]["state"], state)
                            self.assertTrue(caps["usb_trigger"])
                        self.note(did, "C11", "构建选项", "信息页电量关闭和恢复，独立于 USB 开关",
                                  "verify_trigger_ports", "实际电池电压、温度与读数误差")
                    if did in c.USB_DEFAULT:
                        self.check_usb(did)
                        if (did, "C09") in OPEN:
                            self.note(did, "C09", "协议操作", "USB 应答、错包、频道与 ID、分组功率、造型灯和试闪补发",
                                      "verify_trigger_ports", "物理端口、主机驱动及无线时序")
                finally:
                    self.studio.close()
        self.complete("C09", "C10", "C11", "C12")

    def test_standby(self):
        cfg = self.studio.update_node_config
        act = self.studio.node_action

        def wait(setting, count):
            result = act("master", "standby_wait", {"setting": setting, "idle_ticks": count})
            self.assertFalse(result["frames"])
            return result["node"]

        for did in sorted(c.X5):
            with self.subTest(master=did):
                try:
                    original = self.controller(did)
                    self.add("lamp", "ad200proii_mask", group="A")
                    for setting, count in ((0, 1), (4, 1), (True, 1), (3, True), (1, -1)):
                        with self.assertRaises(SimError):
                            wait(setting, count)
                    with self.assertRaises(SimError):
                        act("master", "standby_wake", {"source": "button"})
                    for role in ("ONCAM", "RX", "TX"):
                        cfg("master", {"wireless_mode": role})
                        for selector, ticks in enumerate((4749, 6249, 9249), 1):
                            before = wait(selector, ticks - 1)
                            self.assertFalse(before["standby"])
                            at = wait(selector, ticks)
                            self.assertEqual(at["standby"], role != "RX")
                            if role == "RX":
                                continue
                            self.assertNotIn("shutter_fire", at["supported_actions"])
                            self.assertIn("standby_wake", at["supported_actions"])
                            screen, _ = self.studio.node_screen("master")
                            self.assertTrue(screen["status_panel"]["standby"])
                            with self.assertRaises(ValueError):
                                cfg("master", {"channel": 2})
                            for action in ("shutter_fire", "test_fire", "cycle_wireless_mode", "toggle_key"):
                                with self.assertRaises(SimError):
                                    act("master", action)
                            with self.assertRaises(SimError):
                                act("master", "standby_wake", {"source": "unknown"})
                            for source in ("maintenance", "usb" if selector == 2 else "button"):
                                out = act("master", "standby_wake", {"source": source})
                                self.assertFalse(out["frames"])
                                self.assertEqual(out["node"]["standby"], source == "maintenance")
                                self.assertEqual(out["nodes"][1]["rx_count"], 0)
                                for key in ("channel", "rf_id", "radio_record", "groups_state", "tx_count"):
                                    self.assertEqual(out["node"][key], before[key])
                    self.assertEqual(out["node"]["groups_state"], original["groups_state"])
                    edit = act("master", "set_group_power", {"group": "A", "power": "1/32"})
                    self.assertEqual(payloads(edit), ["A90ABC32"])
                    self.assertEqual(edit["nodes"][1]["power"], "1/32")
                    self.assertEqual(self.shoot()["flash_count"], 1)
                    self.assertTrue(wait(1, 4749)["standby"])
                    self.assertFalse(act("master", "reboot_node")["node"]["standby"])
                    if did in targets("C14"):
                        self.note(did, "C14", "协议操作", "三档待机、接收拦截、维护重睡、按键及 USB 唤醒，恢复后改功率试闪",
                                  "verify_it32_standby", "真实电平、功耗、充电、电池及唤醒时延")
                finally:
                    self.studio.close()
        self.complete("C14")

    def test_atomic_settings_during_preparation(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        for did in ("x2tc", "x3c", "it30pros", "v480c", "it32", "it32_wz"):
            with self.subTest(master=did):
                try:
                    model = self.controller(did, groups_state={"A": {"mode": "TTL"}},
                                            options={"led_mgr": True} if did in c.MODELING_REMOTE else {})
                    self.add("lamp", "ad300", group="A")
                    if model["standalone_lights"]:
                        act("master", "preview_light", {"group": "A", "field": "on", "value": True})
                    start = act("master", "begin_exposure", {"now_ms": 50})["node"]
                    seq = start["pending_shot"]
                    self.assertIsNotNone(seq)
                    for action, args in (("usb_report", self.hid(1, 1)), ("usb_report", self.hid(4, 1, 2)),
                                         ("standby_wait", {"setting": 1, "idle_ticks": 4749}), ("confirm_light", {})):
                        with self.assertRaises(SimError):
                            act("master", action, args)
                        after = cfg("master", {})["node"]
                        for key in ("radio_record", "groups_state", "standby", "tx_count", "light_draft", "pending_shot"):
                            self.assertEqual(after[key], start[key])
                    cancel = act("master", "cancel_exposure", {"sequence": seq, "now_ms": 51})
                    self.assertTrue(cancel["action_result"]["cancelled"])
                    if model["standalone_lights"]:
                        self.assertEqual(payloads(act("master", "confirm_light")), ["A90AD301"])
                    if did in c.USB_DEFAULT:
                        self.assertEqual(payloads(act("master", "usb_report", self.hid(1, 1))), ["D5090000"])
                finally:
                    self.studio.close()

    def test_initial_build_ranges(self):
        cfg = self.studio.update_node_config
        for settings in ({"min_power": "1/8192"}, {"min_power_tenths": -40}, {"min_power": "1/2", "max_power": "1/4"}):
            with self.assertRaises(ValueError):
                self.controller("x2tc", **settings)
        master = self.controller("x2tc", min_power="1/512", max_power="1/2")
        self.assertEqual((master["min_power"], master["max_power"], master["supports_1024"]), ("1/512", "1/2", False))
        low = cfg("master", {"min_power": "1/1024"})["node"]
        self.assertTrue(low["supports_1024"])
        narrow = cfg("master", {"options": {"min_power": "256"}})["node"]
        self.assertFalse(narrow["supports_1024"])
        with self.assertRaises(ValueError):
            cfg("master", {"min_power": "1/1024", "channel": 2})
        self.assertEqual(cfg("master", {})["node"]["channel"], 32)

    def test_remote_edit_never_arms_the_local_head(self):
        cfg = self.studio.update_node_config
        act = self.studio.node_action
        for did in sorted(c.IT30 | c.V100 | c.V480):
            with self.subTest(host=did):
                try:
                    self.add("host", did, group="A", wireless_mode="RX", led_dim=39)
                    cfg("host", {"wireless_mode": "TX"})
                    tx = act("host", "toggle_led_flash_mode", {"group": "A", "enabled": True})
                    self.assertTrue(tx["node"]["led_flash_mode"])
                    self.assertTrue(tx["frames"])
                    rx = act("host", "set_radio_mode", {"wireless_mode": "RX"})["node"]
                    self.assertEqual((rx["led_dim"], rx["led_flash_mode"]), (39, False))
                    self.assertEqual(act("host", "test_flash")["node"]["led_pulse_count"], 0)
                    tx = act("host", "set_radio_mode", {"wireless_mode": "TX"})["node"]
                    self.assertTrue(tx["led_flash_mode"])
                    group_b = cfg("host", {"group": "B"})["node"]
                    self.assertFalse(group_b["led_flash_mode"])
                    rx = cfg("host", {"wireless_mode": "RX", "group": "A"})["node"]
                    self.assertEqual((rx["led_dim"], rx["led_flash_mode"]), (39, False))
                    if did in c.V100 | c.V480:
                        act("host", "led_control", {"dim": 48, "flash_mode": True})
                        cfg("host", {"wireless_mode": "TX"})
                        act("host", "toggle_led_flash_mode", {"enabled": False, "group": "A"})
                        rx = cfg("host", {"wireless_mode": "RX"})["node"]
                        self.assertEqual((rx["led_saved_dim"], rx["led_flash_mode"]), (48, True))
                        cfg("host", {"wireless_mode": "TX", "options": {"led_flash_mode": False}})
                        cfg("host", {"options": {"led_flash_mode": True}})
                        rx = cfg("host", {"wireless_mode": "RX"})["node"]
                        self.assertEqual((rx["led_dim"], rx["led_flash_mode"]), (48, False))
                finally:
                    self.studio.close()


if __name__ == "__main__":
    if WRITE:
        run = unittest.main(argv=[sys.argv[0]], exit=False, verbosity=2)
        if not run.result.wasSuccessful():
            raise SystemExit(1)
        LEDGER.write_text(inventory(Followup.written), encoding="utf-8")
    else:
        unittest.main()
