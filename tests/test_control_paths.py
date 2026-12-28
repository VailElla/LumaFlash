"""Reconcile the 502 partial or missing paths with the current build and bus.

Earlier spreadsheets are historical snapshots. Rebuild this one only after
the model replay passes. Its named board suites require the local inputs.
"""
from __future__ import annotations

import csv
from collections import Counter
import io
import sys
import unittest

import test_model_workflows as first
import test_workflow_followup as second
import test_device_controls as third
import devices
import feature_catalog as c
import feature_config
from scripts.feature_matrix import rows as matrix
from studio.sim import modeling
from studio.sim.manager import SimError

LEDGER = first.ROOT / "docs" / "control-paths.csv"
COLUMNS = (*third.COLUMNS[:6], "前次结论", "本轮结论", "操作与观察点", "本地专项", "范围与边界")
WRITE = __name__ == "__main__" and sys.argv[1:] == ["--write"]
BUILT, SWITCH, OPTION = "内置操作", "默认构建可选", "需选用构建项"
MONITOR, STORED, QUIET, SERIAL = "电池采样页", "仅存灯控请求", "所测灯控无响应", "未见模块直连"
TOTALS = {BUILT: 242, SWITCH: 32, OPTION: 175, MONITOR: 5, STORED: 7, QUIET: 24, SERIAL: 17}


def previous():
    with third.LEDGER.open(encoding="utf-8", newline="") as f:
        table = csv.reader(f)
        if tuple(next(table)) != third.COLUMNS:
            raise ValueError("Unexpected previous columns")
        rows = [r[:7] for r in table if r[6] not in ("固件操作", "角色不适用")]
    index = {(r[0], r[3]): r for r in rows}
    partial = sum(r[6] not in ("本版未接入", "未响应灯控") for r in rows)
    if (len(index), len(rows), partial, sum(r[6] == "未响应灯控" for r in rows)) != (502, 502, 321, 24):
        raise ValueError("Previous control inventory changed")
    return index


OPEN = previous()


def targets(code):
    return {d for d, k in OPEN if k == code}


def inventory(records):
    if records.keys() != OPEN.keys():
        raise ValueError(("Path coverage", sorted(OPEN.keys() ^ records.keys())))
    if Counter(v[0] for v in records.values()) != TOTALS:
        raise ValueError("Review the path totals and scope before publishing")
    stream = io.StringIO()
    out = csv.writer(stream, lineterminator="\n")
    out.writerow(COLUMNS)
    suites = set()
    for key, row in sorted(records.items()):
        if len(row) != 4 or not all(row):
            raise ValueError(("Incomplete path evidence", key))
        suites.update(row[2].split("+"))
        out.writerow([*OPEN[key], *row])
    for name in suites:
        if not (first.ROOT / "keypatch" / (name + ".py")).is_file():
            raise ValueError(("Missing firmware replay", name))
    return stream.getvalue()


def native(did):
    if did in c.NUMERIC_X1T:
        return "verify_x1t_numeric"
    if did in c.X1T:
        return "verify_x1t_pages"
    if did in c.XPRO:
        return "verify_xpro_pages"
    if did in c.AVR:
        return "verify_dial_paths"
    if did in c.DOT:
        return "verify_speedlite_pages"
    if did in c.COMPACT:
        return "verify_segment_dial"
    if did == "v860iin_g3":
        return "verify_g3_pages"
    if did in c.X5:
        return "verify_it32_lights"
    if did in c.BUTTON_MODULE:
        return "verify_button_lights"
    if did in c.IT30 | c.V480 | c.V100:
        return "verify_touch_steps"
    raise AssertionError(did)


def banks(did):
    if did in c.AVR:
        return "verify_dial_banks"
    if did in c.V480:
        return "verify_compact_scenes"
    if did == "it32_wz":
        return "verify_wz_scenes"
    return native(did)


def connection(did):
    if did in c.X3_PRO:
        return "verify_x3pro_usb"
    if did in c.NUMERIC_X1T:
        return "verify_x1t_usb"
    if did in c.USB_ARM_DIAL:
        return "verify_dial_usb"
    if did in c.X3:
        return "verify_usb_dispatch"
    raise AssertionError(did)


class Paths(unittest.TestCase):
    manager_class = first.ModelStudio
    add = first.Workflows.add
    controller = first.Workflows.controller
    shoot = first.Workflows.shoot
    written = {}

    def setUp(self):
        self.studio = self.manager_class()
        self.addCleanup(self.studio.close)
        self.records = {}

    def note(self, did, code, scope, path, suite, limit):
        key = did, code
        self.assertIn(key, OPEN)
        self.assertNotIn(key, self.records)
        self.records[key] = scope, path, suite, limit

    @staticmethod
    def stored():
        with LEDGER.open(encoding="utf-8", newline="") as f:
            rows = csv.reader(f)
            next(rows)
            return {(r[0], r[3]): tuple(r[7:]) for r in rows}

    def complete(self, *codes):
        self.assertEqual(set(self.records), {key for key in OPEN if key[1] in codes})
        if WRITE:
            self.assertFalse(self.records.keys() & self.written.keys())
            self.written.update(self.records)
        else:
            self.assertEqual(self.records, {k: v for k, v in self.stored().items() if k[1] in codes})

    def act(self, action, **kwargs):
        return self.studio.node_action("master", action, kwargs)

    def expect(self, action, *packets, **kwargs):
        out = self.act(action, **kwargs)
        self.assertEqual(second.payloads(out), list(packets))
        return out

    def edit(self, **kwargs):
        return self.studio.update_node_config("master", kwargs)["node"]

    def test_inventory(self):
        self.assertEqual(len({d for d, _ in OPEN}), 114)
        self.assertEqual(len({k for _, k in OPEN}), 11)
        self.assertEqual(targets("B06"), set(c.SCENE_PAGES))
        self.assertEqual(targets("B09"), set(c.MENU_ZOOM))
        self.assertEqual(targets("C01"), c.LOCAL_PULSE | modeling.QUIET | modeling.STATE_ONLY)
        self.assertEqual(targets("C02"), set(c.HEAD_ROWS))
        self.assertEqual(targets("C03"), targets("C02"))
        self.assertEqual(targets("C06"), c.HEAD_EDITOR)
        self.assertEqual(targets("C08"), c.LAMP_STEPS)
        self.assertEqual(targets("C09"), c.USB_OPTIONAL)
        self.assertEqual(targets("C10"), c.TRIGGERS - c.BLUETOOTH)
        self.assertEqual(targets("C11"), c.BATTERY_BARS | c.X1T)
        self.assertEqual(targets("C12"), c.SHORT_SURVEY)
        if WRITE:
            return
        stored = self.stored()
        self.assertEqual(LEDGER.read_text(encoding="utf-8"), inventory(stored))
        doc = (first.ROOT / "docs" / "MODEL-WORKFLOWS.md").read_text(encoding="utf-8")
        for scope, count in TOTALS.items():
            self.assertIn(f"| {scope} | {count} |", doc)
        current = {(r["目标 ID"], r["功能码"]): r for r in matrix()}
        for (d, code), (scope, *_) in stored.items():
            with self.subTest(board=d, feature=code):
                row = current[d, code]
                self.assertEqual(row["默认构建"], {BUILT: "built_in", MONITOR: "built_in", SWITCH: "enabled",
                                               OPTION: "disabled"}.get(scope, ""))
                self.assertTrue(row["补充说明"])
                self.assertEqual(row["输入版本"], OPEN[d, code][2])
                if scope in (OPTION, SWITCH):
                    option = {"C01": "led_flash_mode", "C06": "led_mgr", "C08": "led_mgr", "C09": "usb_trigger"}[code]
                    self.assertEqual(row["构建依赖"], option)
                    for on in (False, True):
                        caps = feature_config.project(devices.load(d).DEVICE, {option: on})["capabilities"]
                        self.assertEqual(caps["controls"][code]["state"], "enabled" if on else "disabled")

    def test_presets_and_lens(self):
        # Store two banks, reboot, recall in reverse order and check the
        # receiving head. A lens edit may not change either saved power.
        for d in sorted(targets("B06")):
            with self.subTest(board=d):
                try:
                    self.controller(d)
                    self.add("lamp", "v1s", group="A")
                    self.add("other", "tt350s", group="B")
                    for slot, power in ((1, "1/32"), (2, "1/8")):
                        self.edit(groups_state={"A": {"mode": "M", "power": power}})
                        self.expect("save_scene", slot=slot)
                    self.assertEqual(self.expect("reboot_node")["node"]["scene_slots_used"], [1, 2])
                    self.edit(wireless_mode="TX", mode="M")
                    for slot, power, value in ((2, "1/8", 105), (1, "1/32", 35)):
                        self.edit(groups_state={"A": {"mode": "M", "power": "1/2"}})
                        self.expect("load_scene", slot=slot)
                        if d in c.MENU_ZOOM:
                            out = self.expect("set_zoom", f"A90AB2{value:02X}", group="A", zoom_mm=value)
                            self.assertEqual([n["zoom_mm"] for n in out["nodes"][1:]], [value, 0])
                        out = self.act("shutter_fire")
                        self.assertEqual(out["nodes"][1]["power"], power)
                        self.assertEqual(out["nodes"][2]["flash_count"], 0)
                    if d in c.MENU_ZOOM:
                        self.expect("set_zoom", "A90AB200", group="A", zoom_mm=0)
                        self.note(d, "B09", BUILT,
                                  f"主控单组变焦 A–{c.MENU_ZOOM[d][-1]}，前后两档 B2 改变本组目标，不改异组和预设功率",
                                  native(d) + "+verify_zoom+verify_manual_banks",
                                  ("WZ 在快门原焦距位置轮发，清空后恢复跟随。" if d == "it32_wz" else "单次请求。")
                                  + "未测镜头位置和马达行程")
                    if d in c.MANUAL_BANKS:
                        path = f"无线主控 A–{c.MANUAL_BANKS[d][-1]} 三个手动槽，保存、重启、读取后快门核对功率和关组"
                        limit = "限手动和关闭组"
                        if d in {"tt350c", "v350c"} or d in c.AVR and d.endswith("c"):
                            limit += "，须关闭本灯并使用独立分组"
                    else:
                        path = "四个混合槽，保存手动、TTL 补偿和关组，重启后读取并核对快门输出"
                        limit = ("X5 部件对应的组宽须匹配" if d == "it32_wz" else
                                 "五组和十六组分别读取" if d in c.XPRO else "仅覆盖此版可用组")
                    if d in {"xprop", "it32_wz"}:
                        limit += "，单页整体擦除时断电可能丢失记录"
                    self.note(d, "B06", BUILT, path, banks(d) + "+verify_manual_banks", limit)
                finally:
                    self.studio.close()
        self.complete("B06", "B09")

    def test_lighting(self):
        for d in sorted(targets("C08")):
            with self.subTest(board=d):
                try:
                    self.controller(d)
                    self.add("lamp", "ad300proii", group="A")
                    self.add("other", "ad300proii", group="B")
                    suite = native(d) + "+verify_lamp_steps"
                    if d in c.HEAD_ROWS:
                        for group, key, value, packets in (
                            ("A", "on", True, ["A90AD301"]), ("A", "dim", 65, ["A90AD600", "A90AD141"]),
                            ("A", "cct", 3800, ["A90AD826"]), ("B", "cct", 4000, ["A90BD828"]),
                        ):
                            self.expect("preview_head", group=group, field=key, value=value)
                            head = self.expect("confirm_head", *packets)["nodes"][1]
                        self.assertEqual((head["modeling_lamp"], head["led_dim"], head["led_cct"]), (True, 65, 3800))
                        self.note(d, "C02", BUILT, "造型灯页确认本组亮度，依次发送 D6 常亮和 D1，检查接收档位",
                                  suite, "需接收端支持，未测亮度")
                        self.note(d, "C03", BUILT, "造型灯页分组发送 D8，检查本组色温请求和异组隔离",
                                  suite, "需接收端支持，未测发光色温")
                    with self.assertRaises(SimError):
                        self.act("run_lights")
                    self.edit(options={"led_mgr": True})
                    self.expect("preview_light", group="A", field="on", value=False)
                    self.expect("cancel_light")
                    with self.assertRaises(SimError):
                        self.act("confirm_light")
                    self.expect("preview_light", group="A", field="on", value=False)
                    dark = self.expect("confirm_light", "A90AD300")
                    self.assertFalse(dark["nodes"][1]["modeling_lamp"])
                    if d in c.HEAD_EDITOR:
                        groups = "A–F 与 0–9" if d in c.BUTTON_MODULE else "A–F"
                        self.note(d, "C06", OPTION, f"选用 led_mgr 后进入独立灯具页，{groups} 选组、取消与确认，核对 A9",
                                  suite, "只验证所选属性的控制帧与模拟接收，不推断其他灯具支持")
                    for i, (group, field, value) in enumerate((
                            ("A", "on", True), ("A", "dim", 55), ("B", "cct", 4300), ("A", "on", False)), 1):
                        self.expect("preview_light", group=group, field=field, value=value)
                        self.expect("store_light_step", slot=i, gap=i)
                    self.assertTrue(self.expect("run_lights", "A90AD301")["nodes"][1]["modeling_lamp"])
                    for i, packet in enumerate(("A90AD137", "A90BD82B", "A90AD300"), 1):
                        self.expect("step_lights", periods=i*100-1)
                        state = self.expect("step_lights", packet)
                        if i == 1:
                            self.assertEqual(state["nodes"][1]["led_dim"], 55)
                        elif i == 2:
                            self.assertEqual(state["nodes"][2]["led_cct"], 4300)
                    self.assertFalse(state["nodes"][1]["modeling_lamp"])
                    self.assertFalse(state["action_result"]["program"]["playing"])
                    self.expect("reboot_node")
                    with self.assertRaises(SimError):
                        self.act("run_lights")
                    self.note(d, "C08", OPTION, "选用 led_mgr，存四步开关、亮度和色温，逐间隔核对分组输出与停止",
                              suite, "限连续四步，每步一个属性。间隔按前台周期计，重启清空")
                finally:
                    self.studio.close()
        self.complete("C02", "C03", "C06", "C08")


    def test_local_outputs(self):
        self.controller("x3pros")
        act = self.studio.node_action
        for d in sorted(targets("C01")):
            with self.subTest(board=d):
                try:
                    start = self.add("lamp", d, group="A", power="1/8", modeling_lamp=False)
                    active = d in c.LOCAL_PULSE
                    self.assertEqual("toggle_led_flash_mode" in start["supported_actions"], active)
                    if active:
                        if d in modeling.LOCAL_STEP:
                            act("lamp", "cycle_modeling_step")
                        act("lamp", "toggle_led_flash_mode", {"enabled": True})
                    else:
                        with self.assertRaises(SimError):
                            act("lamp", "toggle_led_flash_mode", {"enabled": True})
                    self.shoot("send_raw", hex="A90AD301")
                    on = self.shoot("send_raw", hex="A90AD137")
                    self.assertEqual(on["modeling_lamp"], d not in modeling.QUIET)
                    if not active:
                        self.assertIsNone(on["led_live_dim"])
                    for protected, expected in ((True, 0), (False, 1)):
                        self.studio.update_node_config("lamp", {"protected": protected})
                        out = self.shoot()
                        self.assertEqual((out["flash_count"], out["led_pulse_count"]), (expected, expected*active))
                    self.shoot("send_raw", hex="A90AD300")
                    dark = self.shoot("test_fire")
                    self.assertEqual((dark["flash_count"], dark["led_pulse_count"]), (2, int(active)))
                    self.assertFalse(act("lamp", "reboot_node")["node"]["led_flash_mode"])
                    if d in modeling.QUIET:
                        self.note(d, "C01", QUIET, "接收队列送入本组、异组与全组灯控包，前后用两档手动功率验证接收仍工作",
                                  "verify_lamp_radio", "D3、D1、D6、D8 及 D5 总开关未见灯控变化，不推断硬件配置")
                    elif d in modeling.STATE_ONLY:
                        trace = "编码器修改内部字段，比较主闪门控" if d in c.IT30 else "比较普通和高速的门控与定时器写入"
                        self.note(d, "C01", STORED, "收包后保存并恢复开关和亮度，" + trace,
                                  "verify_lamp_state+verify_lamp_radio",
                                  "命令状态不代表存在可选的本机造型灯页或发光输出")
                    else:
                        if d in c.DOT:
                            entry, suite = "C.Fn / PULS", "verify_speedlite_pulse"
                        elif d in c.X5:
                            entry, suite = "TTL / LED / FL", "verify_it32_pulse"
                        elif d in modeling.LOCAL_STEP:
                            entry, suite = "本机三档灯键关后再开", "verify_ad600_lamp"
                        elif d == "p2400":
                            entry, suite = "A、B 两路灯键分别关后再开", "verify_pack_lamp"
                        elif d == "ad100proii":
                            entry, suite = "造型灯页或首页长按关后再开", "verify_ad100ii_lamp"
                        else:
                            entry, suite = "本机灯键关后再开", "verify_studio_lamp"
                        self.note(d, "C01", SWITCH, entry + "，对照主闪门控、照明输出、保护、关灯和重启",
                                  suite + "+verify_control_paths",
                                  "构建含 led_flash_mode，运行时默认关闭。仅测数字输出，不换算实际光量或脉宽")
                finally:
                    self.studio.remove_node("lamp")
        self.complete("C01")

    def test_connections(self):
        def report(*values):
            return self.act("usb_report", **second.Followup.hid(*values))

        for d in sorted(targets("C09") | targets("C10")):
            with self.subTest(board=d):
                try:
                    master = self.controller(d)
                    self.add("lamp", "ad200proii_mask", group="A")
                    if d in c.USB_OPTIONAL:
                        self.assertNotIn("usb_report", master["supported_actions"])
                        with self.assertRaises(SimError):
                            report(1, 1)
                        self.edit(options={"usb_trigger": True})
                        pong = report(5, 1)
                        self.assertEqual(pong["action_result"]["reply_hex"], "5AA58501020086B2" + "00"*56)
                        self.assertFalse(pong["frames"])
                    for raw in ("00"*64, "f0a1060a012a37460217".ljust(128, "0")):
                        self.expect("usb_report", report_hex=raw)
                    for ch, ident, reason in ((0, 0, "blocked_channel"), (31, 99, "blocked_sync")):
                        result = report(4, ch, ident)
                        self.assertEqual((result["node"]["channel"], result["node"]["rf_id"]), (ch+1, ident))
                        blocked = report(1, 1)
                        self.assertEqual(blocked["frames"][0]["deliveries"][0]["status"], reason)
                        self.assertEqual(blocked["nodes"][1]["flash_count"], 0)
                    report(4, 31, 98)
                    self.assertEqual(report(2, 10, 188, 50)["nodes"][1]["power"], "1/32")
                    self.assertTrue(report(3, 137)["nodes"][1]["modeling_lamp"])
                    self.assertFalse(report(3, 136)["nodes"][1]["modeling_lamp"])
                    trial = report(1, 2)
                    self.assertEqual(second.payloads(trial), ["D5090000"]*2)
                    self.assertEqual(trial["nodes"][1]["flash_count"], 1)
                    if d in c.USB_OPTIONAL:
                        self.assertEqual(second.payloads(report(2, 10, 188, 130)), ["A90ABC64"])
                        self.edit(options={"usb_trigger": False})
                        with self.assertRaises(SimError):
                            report(1, 1)
                        self.note(d, "C09", OPTION, "选用 usb_trigger，运行期 HID 枚举，应答、错包、选频、分组、总开关和试闪补发",
                                  connection(d), "模拟 USB 外设与无线数字输出，未测物理接线、主机驱动或电气时序")
                    if d not in c.BLUETOOTH:
                        self.assertFalse(master["has_bluetooth"])
                        with self.assertRaises(ValueError):
                            self.edit(options={"bluetooth_control": True})
                        self.assertEqual(self.shoot()["flash_count"], 2)
                        port = ("热靴串口对照模块帧、空数据和有效相机命令" if d in {"x1to", "xproo", "xprop", "x3o"}
                                else "回放未分配的串口接收中断向量")
                        self.note(d, "C10", SERIAL, port + "，另查有效 HID 和无线快门",
                                  "verify_trigger_serial+" + connection(d),
                                  "未见已知模块的接收和应答路径，不据此判定整机硬件或其他协议")
                finally:
                    self.studio.close()
        self.complete("C09", "C10")

    def test_settings(self):
        for d in sorted(targets("C11")):
            with self.subTest(board=d):
                try:
                    initial = self.controller(d)
                    low = self.expect("battery_sample", adc=0, periods=201)["action_result"]
                    high = self.expect("battery_sample", adc=4095, periods=201)["action_result"]
                    self.assertEqual((low["low_blink"], high["low_blink"]), (True, False))
                    if d in c.BATTERY_BARS:
                        self.assertEqual((low["bars"], high["bars"]), (0, 4))
                        self.note(d, "C11", BUILT, "ADC 越过四档阈值，设置页同步 0–4 格和低电闪烁",
                                  "verify_button_battery", "沿用设备既有档位，不估算剩余百分比")
                    else:
                        self.assertIsNone(low["bars"])
                        self.assertIsNone(high["bars"])
                        arm = d not in c.NUMERIC_X1T
                        self.assertEqual(low["monitor_display"], "0000")
                        self.assertEqual(high["monitor_display"], "1023" if arm else "7860")
                        raw = [4095, 591, 0, 593] if arm else [4095, 1924, 0, 1926]
                        reading = self.expect("battery_sample", samples=raw)["action_result"]
                        self.assertEqual(reading["monitor_display"], "0148" if arm else "3520")
                        self.note(d, "C11", MONITOR, "Fn 最后一页按 SET 查看滤波值，持续低电 201 周期闪烁并核对回升",
                                  "verify_button_battery", "四位诊断值用于本机低电判定，无电量格数、电压或百分比")
                    if d in c.SHORT_SURVEY:
                        third.Controls.scan(self, d)
                        self.note(d, "C12", BUILT, "操作扫描与推荐页，32 频道各四轮，核对八个推荐、取消和恢复",
                                  native(d) + "+verify_button_channel", "沿用手选频道。SPI 读数为模拟输入，未测现场干扰")
                    final = self.edit()
                    for field in ("radio_record", "groups_state", "tx_count"):
                        self.assertEqual(final[field], initial[field])
                finally:
                    self.studio.close()
        self.complete("C11", "C12")


if __name__ == "__main__":
    if WRITE:
        run = unittest.main(argv=[sys.argv[0]], exit=False, verbosity=2)
        if not run.result.wasSuccessful():
            raise SystemExit(1)
        LEDGER.write_text(inventory(Paths.written), encoding="utf-8")
    else:
        unittest.main()
