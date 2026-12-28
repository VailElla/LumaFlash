"""A docked host and a detached radio have different lifetimes."""

from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import dataclass, replace

import antireplay
import exposure
import x5_link as x5

from . import lamp_sequence
from . import protocol as wire
from . import shooting

ACTIONS = ("x5_connect", "x5_sync", "x5_detach", "x5_reboot", "x5_fire")
FAULTS = (None, "before_write", "readback", "before_ack", "corrupt_ack")
STANDBY = ("standby_wait", "standby_wake")


def standby(node, action, params):
    """Replay one uninterrupted idle interval, not wall-clock time."""
    if not node.dock or node.firmware_mode != "patched" or node.wireless_mode not in ("TX", "ONCAM", "RX"):
        raise ValueError("当前构建或角色没有登记待机流程")
    if action == "standby_wait":
        setting, ticks = params.get("setting"), params.get("idle_ticks")
        if type(setting) is not int or setting not in (1, 2, 3) or type(ticks) is not int or ticks < 0:
            raise ValueError("请指定待机档位 1–3 和本次连续空闲的非负计数")
        threshold = (4749, 6249, 9249)[setting - 1]
        if node.meter.pending is not None or node.contact_down:
            raise ValueError("准备曝光或触点未释放，不能进入待机")
        node.standby = node.wireless_mode != "RX" and ticks >= threshold
        if node.standby:
            node.light_draft = None
        return {"standby": node.standby, "threshold": threshold}
    source = params.get("source")
    if not node.standby or source not in ("button", "usb", "maintenance"):
        raise ValueError("请在待机时指定按键、USB 或维护事件")
    node.standby = source == "maintenance"
    return {"standby": node.standby, "source": source}


def capture(node, component):
    active = node.single_contact
    tag = x5.CENTER if active else x5.DIGITAL
    layout = x5.groups(node.device_id, component["mount"])
    if active and (
        node.mode != "M"
        or node.shoot_mode != "ONE"
        or node.sync_mode == "HSS"
        or node.wireless_mode not in ("ONCAM", "TX")
        or node.power_tenths < -10
    ):
        tag = x5.INHIBIT
    levels = []
    for g in "ABCD":
        row = node.groups_state[g]
        enabled = (
            node.wireless_mode == "TX" and g in layout and g in node.selected_groups
        )
        if enabled and active and row["mode"] not in ("M", "OFF"):
            tag = x5.INHIBIT
        levels.append(
            wire.encode_power_byte(row["power_tenths"])
            if active and enabled and row["mode"] == "M"
            else 255
        )
    return x5.Request(
        component["sha256"],
        tag,
        node.channel - 1,
        node.rf_id | (128 if node.key_enabled else 0),
        tuple(levels) if tag == x5.CENTER else (255,) * 4,
    )


def signature(node, component):
    return (
        capture(node, component),
        node.is_anti_replay_active(),
        node.tx_id,
        shooting.context(node),
        node.mode,
        node.power_tenths,
        tuple(
            (
                g,
                node.groups_state[g]["mode"],
                node.groups_state[g]["power_tenths"],
                node.groups_state[g]["ttl_comp"],
            )
            for g in node.selected_groups
            if g in "ABCD"
        ),
    )


def refresh(sender, record):
    packets = []
    for g, v in zip("ABCD", record.levels, strict=True):
        for frame in (
            wire.encode_mode_frame(g, "M"),
            wire.encode_prop_frame(g, wire.PROP_POWER, v),
        ):
            packets.extend(sender.build_tx_burst(frame, kind="prop"))
    return packets


def _reserve(sender, page):
    if not 0 < page < 4095:
        raise ValueError("X5 计数超出范围")
    sender._ar_tx.epoch = page << (12 - antireplay.EPOCH_SHIFT)
    sender._ar_tx.seq = 0


def transmitter(node, part, page=0):
    # Model the persisted module as a separate radio endpoint. Do not
    # mutate a detached record when the host is edited or re-connected.
    sender = copy(node)
    sender.dock = None
    sender.node_id = node.node_id + "." + part["id"]
    sender.label = node.label + " · " + part["id"]
    sender.x5_sha256 = part["sha256"]
    sender.mount = part["mount"]
    sender.groups_state = deepcopy(node.groups_state)
    # The dock record carries no host editor, lens rotation or scene slots.
    sender.light_editor = lamp_sequence.Editor()
    sender.light_draft = None
    sender.light_requests = {}
    sender.manual_scenes = {}
    layout = x5.groups(node.device_id, part["mount"])
    sender.selected_groups = [g for g in node.selected_groups if g in layout]
    sender.meter = exposure.Meter()
    sender.rx_window = exposure.MeasurementWindow()
    sender._install_radio(replace(node._radio_choices(), anti_replay=bool(page), mode_link=False))
    sender._reset_antireplay_key()
    if page:
        _reserve(sender, page)
    sender.led_flash_mode = False
    sender.pending_manual = frozenset()
    return sender


@dataclass
class Saved:
    settings: x5.Request
    sender: object


class Dock:
    def __init__(self):
        self.component = None
        self.attached = False
        self.session = 0
        self.records = {}
        self.confirmed = None
        self.closed = False
        self.inhibited = False

    def reset(self):
        self.session += 1
        self.inhibited = False
        self.confirmed = None

    def current(self):
        return self.records.get(self.component["sha256"]) if self.component else None

    def ready(self, node):
        return (
            self.attached
            and self.component is not None
            and self.confirmed == signature(node, self.component)
        )

    def snapshot(self, node):
        saved = self.current()
        confirmed = self.ready(node)
        return dict(
            session=self.session,
            attached=self.attached,
            component=self.component and self.component["id"],
            sha256=self.component and self.component["sha256"],
            confirmed=confirmed,
            display=(
                "M ONLY" if self.inhibited else "X5 M OK" if confirmed else "X5 M ?"
            )
            if node.single_contact
            else ("X5 OFF" if confirmed else "X5 OFF?"),
            saved=None
            if not saved
            else dict(
                center=saved.settings.tag == x5.CENTER,
                channel=saved.settings.channel + 1,
                radio_id=saved.settings.radio_id & 127,
                effective_mode=("AR" if saved.settings.page else "KEY" if saved.sender.key_enabled else "OFF"),
                tx_id=saved.sender.tx_id if saved.settings.page else None,
                levels=list(saved.settings.levels),
            ),
        )

    def perform(self, node, act, p):
        if node.firmware_mode != "patched":
            raise ValueError("当前固件没有 X5 设置回执")
        result = dict(action=act)
        packets = []
        source = node
        if act == "x5_connect":
            part = x5.component(node.profile["identity"], p.get("sha256"))
            node.configure({"mount": part["mount"], "x5_sha256": None})
            self.closed = self.closed if self.component == part else False
            node.contact_down = self.closed or node.contact_down
            self.component = part
            self.attached = True
            self.reset()
            node.meter.clear()
        elif not self.component:
            raise ValueError("请先用子镜像 SHA-256 确认模块")
        elif act == "x5_sync":
            fault = p.get("interrupt")
            if fault not in FAULTS:
                raise ValueError("未知同步中断位置")
            if (
                not self.attached
                or node.mount != self.component["mount"]
                or node.x5_sha256
            ):
                raise ValueError("请先重新连接对应卡口")
            if self.ready(node) and fault is None:
                result.update(
                    unchanged=True,
                    dock=self.snapshot(node),
                    reply=self.current().settings.receipt().hex().upper(),
                )
                return {"result": result, "tx_burst": []}
            self.confirmed = None
            settings = capture(node, self.component)
            self.inhibited = settings.tag == x5.INHIBIT
            if fault not in ("before_write", "readback"):
                # The whole journal record has passed readback. A lost
                # reply can leave the host unaware of a successful write.
                if node.is_anti_replay_active():
                    page = (node.ar_ctr >> 12) + 1
                    prior = self.current()
                    if prior and prior.settings.page:
                        previous, used = divmod(prior.sender.ar_ctr, 4096)
                        page = max(page, previous + (2 if used else 0))
                    settings = replace(settings, page=page)
                self.records[settings.digest] = Saved(
                    settings, transmitter(node, self.component, settings.page)
                )
                if fault != "before_ack":
                    reply = settings.receipt()
                    if fault == "corrupt_ack":
                        reply = reply[:-1] + bytes([reply[-1] ^ 1])
                    result["reply"] = reply.hex().upper()
                    if settings.accepts(reply) and settings.tag != x5.INHIBIT:
                        if settings.page > (node.ar_ctr >> 12) + 1:
                            _reserve(node, settings.page - 1)
                        if settings.tag == x5.CENTER and node.wireless_mode == "TX":
                            packets = refresh(node, settings)
                        self.confirmed = signature(node, self.component)
            result["interrupted"] = fault
        elif act == "x5_detach":
            self.attached = False
            self.closed = self.closed or node.contact_down
            self.reset()
            node.meter.clear()
        elif act == "x5_reboot":
            self.reset()
            if saved := self.current():
                saved.sender.meter.clear()
                if saved.settings.page:
                    page = (saved.sender.ar_ctr >> 12) + 1
                    _reserve(saved.sender, page)
                    saved.settings = replace(saved.settings, page=page)
        elif act == "x5_fire":
            if self.attached:
                raise ValueError("合体时请使用灯体快门")
            saved = self.current()
            closed = p.get("closed")
            if closed is not None and type(closed) is not bool:
                raise ValueError("触点状态必须是布尔值")
            held = self.closed
            if closed is not None:
                self.closed = closed
            if closed is False or held:
                result["ignored"] = "open" if closed is False else "duplicate"
            elif not saved or saved.settings.tag == x5.INHIBIT:
                result["ignored"] = "no_record"
            elif saved.sender.wireless_mode != "TX":
                result["ignored"] = "local_only"
            elif saved.settings.tag == x5.DIGITAL:
                source = saved.sender
                if "closed" in p:
                    result["ignored"] = "digital_only"
                else:
                    out = shooting.dispatch(source, "shutter_fire", p)
                    result.update(out["result"], action=act, source="detached_digital")
                    packets = out["tx_burst"]
            elif p.get("ready", True) is not True or p.get("busy", False) is not False:
                result["ignored"] = "no_main"
            elif all(v == 255 for v in saved.settings.levels):
                result["ignored"] = "no_groups"
            else:
                source = saved.sender
                packets = refresh(source, saved.settings)
                packets.extend(
                    source.build_tx_burst(bytes.fromhex("d509"), kind="short")
                )
                result.update(
                    source="detached_center",
                    payload_hex="D509",
                    local_pulses_us=[],
                    remote_pulses_us=[0],
                )
        if source is not node and packets and source.is_anti_replay_active() and not source.ar_ctr % 4096:
            packets[:0] = source.build_tx_burst(bytes.fromhex("a9507b00"), kind="prop")
        if source is node:
            node.tx_count += len(packets)
        result["dock"] = self.snapshot(node)
        return {"result": result, "tx_burst": packets, "transmitter": source}
