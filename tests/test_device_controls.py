"""Replay exactly the 549 version/feature pairs left open by the second pass.

The public tests drive Studio without local images. Native references point
to separate, mandatory offline suites. Scope is limited to the named path.
"""
from __future__ import annotations

import csv
from collections import Counter
from copy import deepcopy
import io
import json
import sys
import unittest

import test_model_workflows as first
import test_workflow_followup as second
import feature_catalog as c
from families import x3_scan
from studio.sim import modeling
from studio.sim.manager import SimError

LEDGER = first.ROOT / "docs" / "device-controls.csv"
COLUMNS = (*second.COLUMNS[:6], "核对结论", "操作与观察点", "本地专项", "范围与边界")
WRITE = __name__ == "__main__" and sys.argv[1:] == ["--write"]


def previous():
    with second.LEDGER.open(encoding="utf-8", newline="") as f:
        rows = [r for r in list(csv.reader(f))[1:] if r[6] == "入口待核"]
    index = {(r[0], r[3]): r[:6] for r in rows}
    if len(index) != 549 or len(rows) != len(index):
        raise ValueError("Unexpected number of device controls")
    return index


OPEN = previous()


def targets(code):
    return sorted(d for d, k in OPEN if k == code)


def inventory(records):
    if records.keys() != OPEN.keys():
        raise ValueError(("Device control coverage", sorted(OPEN.keys() ^ records.keys())))
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(COLUMNS)
    suites = set()
    for key, row in sorted(records.items()):
        if len(row) != 4 or not all(row):
            raise ValueError(("Incomplete control evidence", key))
        suites.update(row[2].split("+"))
        writer.writerow([*OPEN[key], *row])
    for name in suites:
        if not (first.ROOT / "keypatch" / (name + ".py")).is_file():
            raise ValueError(("Missing board replay", name))
    return stream.getvalue()


class Controls(unittest.TestCase):
    manager_class = first.ModelStudio
    add = first.Workflows.add
    controller = first.Workflows.controller
    shoot = first.Workflows.shoot
    written = {}

    def setUp(self):
        self.studio = self.manager_class()
        self.addCleanup(self.studio.close)
        self.records = {}

    def note(self, did, code, result, observation, suites, boundary):
        key = did, code
        self.assertIn(key, OPEN)
        self.assertNotIn(key, self.records)
        self.records[key] = result, observation, suites, boundary

    @staticmethod
    def stored():
        with LEDGER.open(encoding="utf-8", newline="") as f:
            rows = csv.reader(f)
            next(rows)
            return {(r[0], r[3]): tuple(r[6:]) for r in rows}

    def complete(self, *codes):
        self.assertEqual(set(self.records), {key for key in OPEN if key[1] in codes})
        if WRITE:
            self.assertFalse(self.records.keys() & self.written.keys())
            self.written.update(self.records)
        else:
            self.assertEqual(self.records, {k: v for k, v in self.stored().items() if k[1] in codes})

    def test_inventory(self):
        if not WRITE:
            rows = self.stored()
            self.assertEqual(LEDGER.read_text(encoding="utf-8"), inventory(rows))
            self.assertEqual(len({d for d, _ in rows}), 117)
            self.assertEqual(len({k for _, k in rows}), 12)
            doc = (first.ROOT / "docs" / "MODEL-WORKFLOWS.md").read_text(encoding="utf-8")
            for result, count in Counter(r[0] for r in rows.values()).items():
                self.assertIn(f"| {result} | {count} |", doc)

    def scan(self, did):
        act = self.studio.node_action
        profile = (x3_scan.X3 if did in c.X3 else x3_scan.X3_PRO if did in c.X3_PRO
                   else x3_scan.SHORT_SCAN if did in c.SHORT_SURVEY
                   else x3_scan.BUTTON_SCAN)
        if did not in c.CHANNEL_SCAN:
            with self.assertRaises(SimError):
                act("master", "channel_scan", {"rssi_hex": "00" * profile.sweep_size})
            return
        # Known descending RSSI, unique scores. Capture order is by channel.
        capture = "".join(f"{i * 2:02x}" * (profile.rounds * profile.samples) for i in range(31, -1, -1))
        for raw, stop in ((capture[:-2], 0), ("zz" + capture[2:], 0),
                          (capture, True), (capture, -1), (capture, profile.rounds * 32 + 1)):
            with self.assertRaises(SimError):
                act("master", "channel_scan", {"rssi_hex": raw, "cancel_after": stop})
        for stop in (0, profile.rounds + 1, 32 * profile.rounds, None):
            out = act("master", "channel_scan", {"rssi_hex": capture, "cancel_after": stop})
            result = out["action_result"]
            self.assertEqual(result["cancelled"], stop is not None)
            self.assertEqual(result["rounds_completed"], stop if stop is not None else profile.rounds * 32)
            self.assertEqual(result["channels"], [] if stop is not None else [32, 31, 30, 29, 28, 16, 15, 14])
            self.assertEqual(result["sorted_scores"], [] if stop is not None else list(range(44, 76)))
            self.assertEqual((result["channel"], out["frames"]), (32, []))

    def test_trigger_controls(self):
        act = self.studio.node_action
        edit = self.studio.update_node_config
        self.assertEqual(c.BLUETOOTH, c.X3_PRO | c.X2T | c.XPRO_II)
        self.assertEqual(c.CHANNEL_SCAN, c.X3 | c.X3_PRO | c.X2T | c.XPRO_II | c.SHORT_SURVEY)
        for did in sorted(c.TRIGGERS):
            with self.subTest(master=did):
                try:
                    initial = self.controller(did)
                    self.add("lamp", "ad200proii_mask", group="A")
                    actions = initial["supported_actions"]
                    self.assertEqual("channel_scan" in actions, did in c.CHANNEL_SCAN)
                    self.assertEqual(initial["has_bluetooth"], did in c.BLUETOOTH)
                    self.scan(did)
                    if did not in c.USB_DEFAULT:
                        self.assertNotIn("usb_report", actions)
                        with self.assertRaises(SimError):
                            act("master", "usb_report", second.Followup.hid(1, 1))
                    else:
                        raw = "f0a1060a012a37460217".ljust(128, "0")
                        out = act("master", "usb_report", {"report_hex": raw})
                        self.assertEqual((out["frames"], out["action_result"]["ignored"]), ([], "header"))
                    same = edit("master", {})["node"]
                    for field in ("radio_record", "groups_state", "tx_count"):
                        self.assertEqual(same[field], initial[field])
                    # A live shooting path distinguishes an absent command
                    # route from a disconnected or inert test device.
                    edit("master", {"channel": 1})
                    self.assertEqual(self.shoot()["flash_count"], 0)
                    edit("master", {"channel": 32})
                    self.assertEqual(self.shoot()["flash_count"], 1)
                    if did in c.USB_DEFAULT:
                        fire = act("master", "usb_report", second.Followup.hid(1, 1))
                        self.assertEqual(fire["nodes"][1]["flash_count"], 2)
                    if (did, "C09") in OPEN:
                        pro = did in c.X3_PRO
                        self.note(did, "C09", "本版未接入",
                                  "拒绝 USB 试闪，模块串口忽略 HID，独立编程帧收到应答" if pro else
                                  "拒绝 USB 试闪，异频道不触发，同频道快门可达，手动选频写射频寄存器",
                                  "verify_trigger_ports" if pro else "verify_button_channel+verify_model_operations",
                                  "本版无已登记的运行期 USB 引闪入口，升级接口另计")
                    if did in c.BUTTON_MODULE:
                        self.note(did, "C10", "固件操作",
                                  "模块收包中断、分包、错校验、断开、应答、主开关及逐组调光到双路接收和 PWM",
                                  "verify_module_control+verify_lamp_master", "虚拟串口边界以外的无线配对和回传时序未测")
                        self.note(did, "C12", "固件操作",
                                  "按键确认、32 频道各 50 轮采样、正逆序评分、八个屏显结果、取消恢复",
                                  "verify_button_scan", "采样来自虚拟 SPI，不测环境噪声和天线")
                    elif (did, "C10") in OPEN:
                        usb = did in c.X3
                        self.note(did, "C10", "本版未接入",
                                  "USB 接收端不把模块帧当引闪指令，正确的 USB 报文可试闪" if usb else
                                  "无模块控制登记，拨轮两向换频、快门发射、错频隔离后恢复",
                                  "verify_trigger_ports" if usb else "verify_button_channel+verify_model_operations",
                                  "没有可回放的本版蓝牙模块收包入口，不推断硬件配置")
                    if did in c.XPRO | c.X1T:
                        self.note(did, "C12", "仅手动选频",
                                  "拨轮正反向遍历 32 个频道和两端回绕，逐次核对三个频率寄存器",
                                  "verify_button_channel", "本版未确认自动采样、排序或推荐页")
                    if (did, "C11") in OPEN:
                        if did in c.X1T:
                            text = "低电量连续 201 次触发，段码闪烁和回升清除"
                        else:
                            text = "四档阈值两侧、满格到零、异常采样过滤、显示像素及低电量闪烁"
                        self.note(did, "C11", "仅电量指示", text, "verify_button_battery",
                                  "虚拟 ADC 输入，未确认独立百分比页，不估算剩余电量")
                finally:
                    self.studio.close()
        self.complete("C09", "C10", "C11", "C12")

    def test_optical_role(self):
        self.assertEqual(set(targets("B08")), c.LAMPS - c.DUAL)
        for did in targets("B08"):
            with self.subTest(lamp=did):
                try:
                    self.controller("x3pro")
                    lamp = self.add("lamp", did, group="A", power="1/8")
                    roles = ["ONCAM", "RX"] if did == "luxmaster" else ["RX"]
                    self.assertEqual(lamp["wireless_mode_choices"], roles)
                    edit = self.studio.update_node_config
                    for mode in ("OPT_TX", "OPT_RX", "TX"):
                        with self.assertRaises(ValueError):
                            edit("lamp", {"wireless_mode": mode})
                    before = deepcopy(lamp["radio_record"])
                    bad = deepcopy(before)
                    bad["values"]["hide_optical"] = True
                    with self.assertRaises(ValueError):
                        edit("lamp", {"radio_record": bad})
                    self.assertEqual(edit("lamp", {})["node"]["radio_record"], before)
                    if did == "luxmaster":
                        edit("lamp", {"wireless_mode": "ONCAM"})
                        self.assertEqual(self.shoot()["flash_count"], 0)
                        edit("lamp", {"wireless_mode": "RX"})
                    self.assertEqual(self.shoot()["flash_count"], 1)
                    self.assertEqual(self.shoot("set_group_power", group="A", power="1/32")["power"], "1/32")
                    self.note(did, "B08", "角色不适用",
                              "机顶与接收切换，机顶不接收快门，接收可调功" if did == "luxmaster" else
                              "仅接收角色，拒绝光控角色与跨角色记录，仍能接收快门和调功",
                              "verify_radio_settings+verify_model_operations",
                              "没有双角色灯的光控轮换项，独立光感触发及 S1/S2 另计")
                finally:
                    self.studio.close()
        self.complete("B08")

    @staticmethod
    def lamp_scope(did):
        if did in modeling.QUIET:
            return ("未响应灯控", "手动功率往返后 D1、D3、D6 和总开关均未写入造型灯状态",
                    "verify_lamp_properties+verify_lamp_radio",
                    "本版接收入口没有对应写入，不据此断言没有光源")
        if did in modeling.LOCAL_STEP:
            return ("仅常亮与避光", "本机按键循环三档和关，遥控恢复前档，试闪抑制脚与 2500 次倒计时",
                    "verify_lamp_radio", "不支持 D1 连续调光，未确认独立闪光脉冲")
        if did in c.DOT | c.X5:
            return ("仅常亮与避光", "试闪与八路数字快门，普通及高速连续收包，核对避光、主闪门控或定时器及恢复",
                    "verify_lamp_properties+verify_lamp_blanking",
                    "开启避光时在主闪准备立即抑制常亮，未确认独立的造型灯闪光脉冲")
        if did in c.IT30:
            return ("仅命令状态", "分组切换和十档目标，手动和高速闪光门控独立于 D1、D3",
                    "verify_lamp_properties+verify_lamp_radio", "未定位独立造型灯输出驱动，不能据状态字认定点亮")
        if did == "luxmaster":
            return ("仅命令状态", "分组开关和亮度写入，接收模式、面板及手动功率独立核对",
                    "verify_lamp_properties+verify_lux_receiver", "本版无已登记的机内造型灯输出")
        if did == "ad100proii":
            return ("仅连续照明", "双接收入口开关与十档目标，延后开启、单组取消和输出驱动",
                    "verify_lamp_properties+verify_lamp_master", "未确认独立闪光脉冲，未测实际亮度")
        if did in {"ad400", "ad600pro", "ad1200", "ad600bm_g3", "p2400"}:
            return ("仅常亮与避光", "分组和总开关、亮度、试闪、两档主闪门控及避光计时恢复",
                    "verify_lamp_properties+verify_legacy_lamp", "避光是抑制连续输出，未确认独立闪光脉冲")
        if did in {"ad100", "ad300", "ad200", "ad200a", "ad200_v1"}:
            return ("仅连续照明", "分组和总开关、三档亮度输出、试闪与两档手动主闪的独立脉宽",
                    "verify_lamp_properties+verify_legacy_lamp",
                    "模块灯仅测 2 号灯头，未确认独立闪光脉冲" if did.startswith("ad200") else
                    "未确认独立闪光脉冲，未测实际亮度")
        raise AssertionError(did)

    def test_lamp_output(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        self.controller("x3pros")
        for did in targets("C01"):
            with self.subTest(lamp=did):
                try:
                    initial = self.add("lamp", did, group="A", power="1/8")
                    # Reproduce the prior inventory without the new local pulse option.
                    if did in c.LOCAL_PULSE:
                        cfg("lamp", {"options": {"led_flash_mode": False}})
                    with self.assertRaises(ValueError):
                        cfg("lamp", {"led_flash_mode": True})
                    with self.assertRaises(SimError):
                        act("lamp", "led_control", {"flash_mode": True})
                    if did in modeling.QUIET | modeling.STATE_ONLY:
                        self.assertNotIn("toggle_modeling", initial["supported_actions"])
                        self.assertNotIn("led_control", initial["supported_actions"])
                        with self.assertRaises(SimError):
                            act("lamp", "toggle_modeling")
                        with self.assertRaises(SimError):
                            act("lamp", "led_control", {"on": True, "dim": 55})
                    if did in modeling.LOCAL_STEP:
                        for step in (1, 2, 3, 0):
                            out = act("lamp", "cycle_modeling_step")["node"]
                            self.assertEqual((out["led_target_slot"], out["led_live_dim"]),
                                             (step, None if step else 0))
                        for enabled in (True, False):
                            given = cfg("lamp", {"modeling_lamp": enabled})["node"]
                            self.assertEqual(given["led_target_slot"], 3 if enabled else 0)
                    wrong = self.shoot("send_raw", hex="A90BD301")
                    self.assertFalse(wrong["modeling_lamp"])
                    self.assertEqual(wrong["led_dim"], initial["led_dim"])
                    on = self.shoot("send_raw", hex="A90AD301")
                    self.assertEqual(on["modeling_lamp"], did in modeling.SWITCH | modeling.LOCAL_STEP)
                    at = self.shoot("send_raw", hex="A90AD12D")
                    self.assertEqual(at["modeling_lamp"], did not in modeling.QUIET)
                    self.assertFalse(self.shoot("send_raw", hex="A90AD300")["modeling_lamp"])
                    dark = self.shoot("send_raw", hex="A90AD14B")
                    self.assertEqual(dark["modeling_lamp"], did in modeling.THREE)
                    restored = self.shoot("send_raw", hex="A90AD302")
                    expected = 45 if did in modeling.RESTORE_DIM | modeling.THREE else 75
                    step = 3 if did in modeling.LOCAL_STEP else modeling.slot(did, expected)
                    self.assertEqual(restored["led_target_slot"], step)
                    self.assertFalse(self.shoot("send_raw", hex="D5880000")["modeling_lamp"])
                    lit = self.shoot("send_raw", hex="D5890000")
                    self.assertEqual((lit["modeling_lamp"], lit["led_target_slot"]),
                                     (did not in modeling.QUIET, step))
                    if did in modeling.QUIET | modeling.STATE_ONLY:
                        self.assertIsNone(lit["led_live_dim"])
                    count = 0
                    for action in ("test_fire", "shutter_fire"):
                        for ready, protected in ((False, False), (True, True), (True, False)):
                            cfg("lamp", {"head_ready": ready, "protected": protected})
                            out = self.shoot(action)
                            count += int(ready and not protected)
                            self.assertEqual((out["flash_count"], out["led_pulse_count"]), (count, 0))
                            self.assertEqual((out["modeling_lamp"], out["led_target_slot"]),
                                             (lit["modeling_lamp"], step))
                    self.note(did, "C01", *self.lamp_scope(did))
                finally:
                    self.studio.remove_node("lamp")
        self.complete("C01")

    def test_zoom_controls(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        self.assertEqual(set(targets("B09")), c.DUAL - c.V100 - c.IT30 - c.V480 - c.IT32)
        for did in targets("B09"):
            with self.subTest(tx=did):
                try:
                    tx = self.controller(did)
                    single = did in c.MENU_ZOOM
                    self.assertEqual("set_zoom" in tx["supported_actions"], single)
                    self.add("lamp", "tt350s", group="A")
                    self.add("b", "v480c", group="B")
                    with self.assertRaises(SimError):
                        act("master", "set_zoom", {"group": "ALL" if single else "A", "zoom_mm": 105})
                    cfg("master", {"zoom_mm": 105})
                    result = act("master", "shutter_fire")
                    shared = did == "it32_wz"
                    changes = [p for p in second.payloads(result) if p[4:6] == "B2"]
                    self.assertEqual(changes, ["A950B269"] if shared else [])
                    self.assertEqual([v["zoom_mm"] for v in result["nodes"][1:]],
                                     [105, 105] if shared else [0, 0])
                    if shared:
                        for action, mode, mm in (("test_fire", "ALL", 50), ("shutter_fire", "ONE", 105),
                                                 ("hss_fire", "ALL", 0), ("shutter_fire", "ALL", 35)):
                            cfg("master", {"zoom_mm": mm, "shoot_mode": mode})
                            sent = second.payloads(act("master", action))
                            if mode == "ALL" and action != "test_fire":
                                self.assertEqual(sent[0], "A950B301" if action == "hss_fire" else "A950B300")
                                self.assertEqual(sent[-3:], [f"A950B2{mm:02X}", "A950B402", "D5190000"])
                            else:
                                self.assertFalse(any(p[4:6] == "B2" for p in sent))
                    for address, mm, pair in ((80, 24, [24, 24]), (10, 70, [70, 24]),
                                              (11, 105, [70, 105]), (80, 200, [200, 200])):
                        frame = f"A9{address:02X}B2{mm:02X}"
                        sent = act("master", "send_raw", {"hex": frame})
                        self.assertEqual(second.payloads(sent), [frame])
                        self.assertEqual([v["zoom_mm"] for v in sent["nodes"][1:]], pair)
                    suite = "verify_transmitter_controls+verify_zoom"
                    if shared:
                        self.note(did, "B09", "仅全组变焦",
                                  "七种接口普通和高速快门，ALL 刷新广播焦距，ONE 不广播，A、B 组同时更新",
                                  suite, "焦距为输入，独立组编辑未确认，未测马达位置")
                    elif did in c.ZOOM_INDEXED:
                        self.note(did, "B09", "仅接收与组帧",
                                  "本版打包 A、B 和全组 B2，本组与广播改变目标字节，异组保持，功率独立",
                                  suite, "组帧从发送函数开始，未确认机内逐组编辑与实际马达位置")
                    else:
                        self.note(did, "B09", "仅发送组帧",
                                  "B2 组帧送至 TT350S，本机接收功率保持且没有已登记的变焦目标",
                                  suite, "未确认本机分组编辑，外接灯头另计")
                finally:
                    self.studio.close()
        self.complete("B09")

    def test_button_lights(self):
        act = self.studio.node_action
        for did in sorted(c.XPRO | c.BUTTON_MODULE):
            with self.subTest(tx=did):
                try:
                    tx = self.controller(did)
                    self.assertEqual("module_lamp" in tx["supported_actions"], did in c.BUTTON_MODULE)
                    self.add("lamp", "ad100proii", group="A")
                    self.add("b", "ad300proii", group="B")

                    def key(**p):
                        return act("master", "toggle_modeling", p)

                    def module(**p):
                        return act("master", "module_lamp", p)

                    with self.assertRaises(SimError):
                        key(enabled=1)
                    with self.assertRaises(SimError):
                        key(group="F" if did not in c.X2T else "A")
                    self.assertEqual(key(enabled=False)["frames"], [])
                    begin = key()
                    self.assertEqual(second.payloads(begin)[0], "D5890000")
                    self.assertTrue(all(v["modeling_lamp"] for v in begin["nodes"][1:]))
                    if did in c.X2T:
                        self.assertEqual(second.payloads(begin), ["D5890000"])
                    else:
                        self.assertEqual(second.payloads(key(group="A")), ["A90AD300"])
                        self.assertEqual(key(group="A", enabled=False)["frames"], [])
                    self.assertEqual(second.payloads(key()), ["D5880000"])
                    if did not in c.X2T:
                        self.assertEqual(key(group="B")["frames"], [])
                        self.assertEqual([x["modeling_lamp"] for x in key()["nodes"][1:]], [False, True])
                        key()
                    if did in c.XPRO:
                        with self.assertRaises(SimError):
                            module(enabled=True)
                        continue
                    for bad in ({}, {"bank": True, "enabled": True}, {"enabled": 1}, {"group": "AB"},
                                {"group": "A", "mode": "OFF", "dim": 55}, {"group": "A", "mode": "FREE"},
                                {"enabled": True, "group": "A"}, {"group": "A", "mode": "FREE", "dim": -1},
                                {"group": "A", "mode": "FREE", "dim": True}, {"enabled": True, "cct": 3900}):
                        with self.assertRaises(SimError):
                            module(**bad)
                    for g in "ABCDEF"[:6 if did in c.X2T else 5]:
                        self.assertEqual(module(group=g, mode="OFF")["frames"], [])
                    for level in (85, 35):
                        self.assertEqual(module(group="A", mode="FREE", dim=level)["frames"], [])
                        live = module(enabled=True)
                        self.assertEqual([v["modeling_lamp"] for v in live["nodes"][1:]], [True, False])
                        self.assertEqual(live["nodes"][1]["led_target_slot"], level // 10)
                        self.assertEqual([f for f in second.payloads(live) if f.startswith("A90A")],
                                         ["A90AD301", "A90AD600", f"A90AD1{level:02X}"])
                        self.assertEqual(module(enabled=True)["frames"], [])
                        with self.assertRaises(SimError):
                            module(bank=16, enabled=True)
                        self.assertEqual(second.payloads(module(enabled=False)), ["D5880000"])
                    module(enabled=True, bank=16)
                    for mode, dims, frames in (("PROP", {}, ["A90AD601"]), ("PROP", {}, []),
                                               ("FREE", {"dim": 0}, ["A90AD600", "A90AD10A"]),
                                               ("FREE", {"dim": 255}, ["A90AD164"]),
                                               ("OFF", {}, ["A90AD300"])):
                        out = module(group="A", mode=mode, **dims)
                        self.assertEqual(second.payloads(out), frames)
                    self.assertEqual(second.payloads(module(group="0", mode="FREE", dim=77)),
                                     ["A900D301", "A900D600", "A900D14D"])
                    self.assertEqual(second.payloads(key()), ["D5880000"])
                    with self.assertRaises(SimError):
                        key(module_connected=1)
                    with self.assertRaises(SimError):
                        module(enabled=True, module_connected=False)
                    linked = key()
                    self.assertTrue(linked["action_result"]["module_connected"])
                    self.assertIn("A900D14D", second.payloads(linked))
                    self.assertIn("A90AD300", second.payloads(linked))
                    self.assertFalse(linked["nodes"][1]["modeling_lamp"])
                    key()
                    detached = key(module_connected=False)
                    self.assertFalse(detached["action_result"]["module_connected"])
                    if did in c.X2T:
                        self.assertEqual(second.payloads(detached), ["D5890000"])
                    else:
                        self.assertIn("A900D14D", second.payloads(detached))
                    key()
                    self.assertIn("A900D14D", second.payloads(key(module_connected=True)))
                    key()
                    act("master", "reboot_node")
                    self.assertFalse(key()["action_result"]["module_connected"])
                    for g in tx["groups_state"]:
                        before = tx["groups_state"][g]
                        after = out["node"]["groups_state"][g]
                        for field in ("mode", "power", "zoom", "ttl_comp"):
                            self.assertEqual(after[field], before[field])
                finally:
                    self.studio.close()

    def test_packet_lighting(self):
        act = self.studio.node_action
        self.assertEqual(set(targets("C02")), c.TX - c.MODELING_REMOTE - c.BUTTON_MODULE)
        self.assertEqual(targets("C02"), targets("C03"))
        for did in targets("C02"):
            with self.subTest(tx=did):
                try:
                    self.controller(did)
                    self.add("lamp", "ad300", group="A")
                    self.add("pro", "ad300proii", group="A")
                    for bad in ("module_lamp", "led_control"):
                        with self.assertRaises(SimError):
                            act("master", bad, {"group": "A", "mode": "FREE", "dim": 35})
                    for packets, legacy, pro in (
                            (("A90AD301", "A90AD12D", "A90AD821"), (4, True, 3500), (45, True, 3300)),
                            (("A90BD163", "A90BD83B", "A90BD300"), (4, True, 3500), (45, True, 3300)),
                            (("A950D150", "A950D84D"), (7, True, 6000), (80, True, 6000)),
                            (("A90AD811", "A90AD865"), (7, True, 6000), (80, True, 6000)),
                            (("A90AD300",), (7, False, 6000), (80, False, 6000))):
                        for packet in packets:
                            result = act("master", "send_raw", {"hex": packet})
                            self.assertEqual(second.payloads(result), [packet])
                        for rx, expected in zip(result["nodes"][1:], (legacy, pro), strict=True):
                            self.assertEqual((rx["led_target_slot"], rx["modeling_lamp"], rx["led_cct"]), expected)
                            self.assertEqual(rx["flash_count"], 0)
                    first_pro = did in c.XPRO
                    self.note(did, "C02", "仅分组开关与组帧" if first_pro else "仅发送组帧",
                              ("面板总开关与逐组开关，" if first_pro else "") +
                              "D1 从组帧函数送至九个接收入口，异组保持，广播更新，三款灯双路输出到 PWM",
                              "verify_transmitter_controls" + ("+verify_xpro_lamp" if first_pro else ""),
                              "亮度值由测试输入，未确认机内调光入口，未测光强")
                    self.note(did, "C03", "仅发送组帧",
                              "D8 从组帧函数送至九个接收入口，异组保持，广播限幅、无效值及三款灯双路 PWM",
                              "verify_transmitter_controls", "色温值由测试输入，未确认机内调色入口，未测实际色温")
                finally:
                    self.studio.close()
        self.complete("C02", "C03")

    def manual_strip(self, did):
        act = self.studio.node_action
        options = {"led_mgr": True}
        if did in c.IT30 | c.V100:
            options["tx_gr_scroll"] = False
        live = self.studio.update_node_config("master", {"options": options})["node"]
        self.assertTrue(live["standalone_lights"])
        # This editor and its journal contain single requests. The test,
        # not a device timer, chooses when to commit the next one.
        color, flash = (4200, 5600) if did in c.V480 else (4300, 5700)
        for field, value, key, raw in (("on", True, "D3", 1), ("dim", 51, "D1", 51),
                                       ("cct", color, "D8", color // 100),
                                       ("flash_cct", flash, "C3", flash // 100), ("on", False, "D3", 0)):
            params = {"field": field, "value": value, "group": "A"}
            self.assertEqual(act("master", "preview_light", params)["frames"], [])
            self.assertEqual(act("master", "cancel_light")["frames"], [])
            with self.assertRaises(SimError):
                act("master", "confirm_light")
            self.assertEqual(act("master", "preview_light", params)["frames"], [])
            confirmed = act("master", "confirm_light")
            self.assertEqual(second.payloads(confirmed), [f"A90A{key}{raw:02X}"])
            rx = confirmed["nodes"][1]
            self.assertEqual(rx["modeling_lamp"], value if field == "on" else True)
            if field in ("cct", "flash_cct"):
                self.assertEqual((rx["led_dim"], rx["led_cct"]), (51, color))
            self.assertEqual(rx["flash_count"], 0)
        self.assertEqual(act("master", "reboot_node")["frames"], [])
        with self.assertRaises(SimError):
            act("master", "confirm_light")
        self.note(did, "C08", "仅单次编辑",
                  "触摸调光、调色、切换闪光色温及关闭，队列取消与空闲观察，双路收到实发帧并驱动 PWM"
                  if did in c.V480 else
                  "独立灯条逐项预览与确认，开关、调光、双色温、关闭后空闲，双路收到实发帧并驱动 PWM",
                  "verify_touch_lights+verify_lighting_options",
                  "本版不提供机内时间轴，步骤由测试驱动，接收灯对闪光色温不改变连续光")

    def test_program_boundaries(self):
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        self.assertEqual(set(targets("C06")), c.TX - c.MODELING_REMOTE)
        self.assertEqual(set(targets("C08")), set(targets("C06")) | c.V480 | c.IT30 | c.V100)
        for did in targets("C08"):
            with self.subTest(tx=did):
                try:
                    initial = self.controller(did)
                    self.add("lamp", "ad300proii", group="A")
                    node = self.studio._get_node("master")
                    if did in c.LAMP_STEPS:
                        self.assertEqual(node.build_caps["controls"]["C08"]["state"], "disabled")
                    else:
                        self.assertNotIn("C08", node.build_caps["controls"])
                        with self.assertRaises(ValueError):
                            cfg("master", {"options": {"led_prog": True}})
                    if did in c.MODELING_REMOTE:
                        self.manual_strip(did)
                        continue
                    self.assertFalse(initial["standalone_lights"])
                    if did in c.HEAD_EDITOR:
                        self.assertEqual(node.build_caps["controls"]["C06"]["state"], "disabled")
                    else:
                        self.assertNotIn("C06", node.build_caps["controls"])
                        with self.assertRaises(ValueError):
                            cfg("master", {"options": {"led_mgr": True}})
                    with self.assertRaises(SimError):
                        act("master", "preview_light", {"group": "A", "field": "dim", "value": 51})
                    if did in c.BUTTON_MODULE:
                        for step, frames in (({"group": "A", "mode": "FREE", "dim": 51}, []),
                                             ({"enabled": True}, ["A90AD301", "A90AD600", "A90AD133"]),
                                             ({"group": "A", "mode": "PROP"}, ["A90AD601"]),
                                             ({"group": "A", "mode": "OFF"}, ["A90AD300"])):
                            result = act("master", "module_lamp", step)
                            self.assertEqual([p for p in second.payloads(result) if p[2:4] == "0A"], frames)
                        self.assertFalse(result["nodes"][1]["modeling_lamp"])
                        self.note(did, "C06", "仅模块调光",
                                  "模块 A0、A1 和面板按键分别回放，按组手动、比例、关闭与总关重开，接收双路到驱动",
                                  "verify_module_control+verify_panel_lights+verify_lamp_master",
                                  "仅造型灯控制字段，本版未接入独立灯具管理页")
                        self.note(did, "C08", "本版未接入",
                                  "模块收到四帧编程请求，首尾有应答，两条步骤无应答，空闲未发灯光帧，正常调光可达",
                                  "verify_panel_lights+verify_lighting_options", "只测指定编程格式，未确认其他私有格式")
                    else:
                        for packet in ("A90AD301", "A90AD133", "A90AD82B", "A90AD300"):
                            out = self.shoot("send_raw", hex=packet)
                        self.assertEqual((out["modeling_lamp"], out["led_dim"], out["led_cct"]), (False, 51, 4300))
                        self.note(did, "C06", "本版未接入",
                                  "独立灯具编辑不可用，分开注入开关、亮度和色温，各版组帧及接收端到 PWM",
                                  "verify_lighting_options+verify_transmitter_controls",
                                  "没有已登记的独立管理选项，单帧能力不证明管理页")
                        self.note(did, "C08", "本版未接入",
                                  "逐条发送开关、调光、调色和关闭，重启不重发，编程选项被拒绝",
                                  "verify_lighting_options+verify_transmitter_controls",
                                  "顺序由测试驱动，未确认机内时间轴、存储或自动播放")
                    self.assertEqual(act("master", "reboot_node")["frames"], [])
                    self.assertEqual(self.shoot()["power"], "1/8")
                finally:
                    self.studio.close()
        self.complete("C06", "C08")

    @staticmethod
    def current_record(node):
        # Client projection of two active rows only. This has no slot
        # identifier and is independent of the native record format.
        fields = ("mode", "power", "ttl_comp", "zoom")
        groups = node["selected_groups"]
        return json.loads(json.dumps({
            "selected_groups": groups,
            "groups_state": {g: {k: node["groups_state"][g][k] for k in fields} for g in groups},
        }))

    def test_current_settings(self):
        from test_preset_preview import preview

        self.assertEqual(set(targets("B06")), c.TX - set(c.SLOTS) | c.SCENE_PAGES.keys())
        act = self.studio.node_action
        cfg = self.studio.update_node_config
        sample = {"slot": 1, "groups": {"A": {"mode": "M", "power_code": 50}}}
        for did in targets("B06"):
            with self.subTest(tx=did):
                try:
                    initial = self.controller(did, group="A")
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
                    self.assertEqual(self.current_record(cfg("master", {})["node"]), self.current_record(initial))
                    for power, code in (("1/8", 30), ("1/32", 50), ("1/8", 30)):
                        edit = act("master", "set_group_power", {"group": "A", "power": power})
                        record = self.current_record(edit["node"])
                        self.assertEqual(record["groups_state"]["B"]["mode"], "OFF")
                        self.assertEqual(record["groups_state"]["A"]["power"], power)
                        bad = deepcopy(record)
                        bad["groups_state"]["A"]["power"] = "1/2"
                        bad["groups_state"]["B"]["zoom"] = 999
                        with self.assertRaises(ValueError):
                            cfg("master", bad)
                        self.assertEqual(self.current_record(cfg("master", {})["node"]), record)
                        self.studio.close()
                        restored = self.controller(did, group="A", **record)
                        self.assertEqual(self.current_record(restored), record)
                        self.assertEqual(restored["tx_count"], 0)
                        self.add("lamp", "ad200proii_mask", group="A")
                        self.add("off", "ad200proii_mask", group="B")
                        out = act("master", "shutter_fire")
                        self.assertIn(f"A90ABC{code:02X}", second.payloads(out))
                        self.assertIn("A90BBCFF", second.payloads(out))
                        lamp, off = out["nodes"][1:]
                        self.assertEqual((lamp["power"], lamp["flash_count"]), (power, 1))
                        self.assertEqual((off["mode"], off["flash_count"]), ("OFF", 0))
                    if did in c.X1T | c.XPRO:
                        suite = "verify_saved_triggers"
                        path = ("分组设置经存储与启动读回，前台发出 A、B 组新值"
                                if did in c.X1T else "拨轮调档、延时保存和重启读回，检查 A、B 组发包")
                    elif did in c.AVR:
                        suite = "verify_saved_avr"
                        path = "菜单与拨轮编辑，600 次轮询前后冷启动，单触点分开检查本灯和 A、B 组"
                    elif did in c.COMPACT:
                        suite = "verify_saved_segments"
                        path = "单触点和拨轮编辑，重启读回当前档位，分别检查本灯和外灯开关"
                    elif did == "it32_wz":
                        suite = "verify_saved_wz"
                        path = "七种接口拨轮调档、重启和数字快门，逐字检查追加失败、重试与页尾轮转"
                    elif did in c.V480:
                        suite = "verify_saved_panels"
                        path = "触摸滑条与点按自动置保存标志，重启后检查 A、B 组发包"
                    else:
                        self.assertIn(did, c.DOT | {"v860iin_g3"})
                        suite = "verify_saved_panels"
                        path = ("拨轮调档、保存并重启，检查 A、B 组发包" if did == "v860iin_g3" else
                                "菜单与当前组写入，记录页轮转和重启，检查 A、B 组发包")
                    self.note(did, "B06", "仅当前设置", path + "，接收端检查门控与脉宽", suite,
                              "仅恢复当前设置。P1、P3、P8 只作客户端预览，无已核实的多场景槽位或切换入口")
                finally:
                    self.studio.close()
        self.complete("B06")


if __name__ == "__main__":
    if WRITE:
        run = unittest.main(argv=[sys.argv[0]], exit=False, verbosity=2)
        if not run.result.wasSuccessful():
            raise SystemExit(1)
        LEDGER.write_text(inventory(Controls.written), encoding="utf-8")
    else:
        unittest.main()
