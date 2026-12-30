# -*- coding: utf-8 -*-
"""BaseSimNode 公共基类与 Tier-3 精确协议数学模型（平滑降级）。

支持全部 14 台既有设备及 100+ 台官网新增设备：
- 当设备缺原版固件、无 Unicorn 或模块未提供 Unicorn 执行钩子时，ProtocolModelNode
  自动按 DEVICE["kind"] / DEVICE["usage"] / DEVICE["options"] 与同步字公式接管，
  并在快照中显式标注 tier = 3, exec_mode = "protocol_model"。
"""
from __future__ import annotations

import os
from copy import copy, deepcopy
import re
import struct
import sys
import threading
import time
import zlib
from typing import Any

from . import protocol
from .firmware_store import FirmwareStore, REPO_ROOT

_KEYPATCH_DIR = os.path.join(REPO_ROOT, "keypatch")
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)
from dataclasses import replace
import common
import display_version
import radio_settings
import mode_link
from . import mode_control
import exposure
import feature_config
from . import battery, channel_scan, lamp_sequence, manual_banks, modeling, panel_lights, shooting, usb, x5
import feature_catalog as catalog
import antireplay  # noqa: E402

GROUP_COLORS: dict[str, str] = {
    "A": "#EF4444",
    "B": "#22C55E",
    "C": "#3B82F6",
    "D": "#EAB308",
    "E": "#A855F7",
    "F": "#06B6D4",
    "0": "#F97316",
    "1": "#EC4899",
    "2": "#14B8A6",
    "3": "#84CC16",
    "4": "#6366F1",
    "5": "#F43F5E",
    "6": "#0EA5E9",
    "7": "#D946EF",
    "8": "#10B981",
    "9": "#F59E0B",
    "ALL": "#94A3B8",
}


TRIGGER_GROUPS: tuple[str, ...] = protocol.GROUP_NAMES
DEFAULT_ACTIVE_GROUPS: tuple[str, ...] = ("A", "B", "C", "D", "E")
GROUP_MODES: tuple[str, ...] = ("M", "TTL", "MULTI", "OFF")
SYNC_MODES: tuple[str, ...] = ("FRONT", "REAR", "HSS")

RADIO_MODES: tuple[str, ...] = ("rx", "on_camera", "tx", "opt_tx", "opt_rx")
WIRELESS_MODES_ALL = radio_settings.MODES
WIRELESS_MODES_NO_OPT: tuple[str, ...] = ("ONCAM", "TX", "RX")
_RADIO_TO_WIRELESS: dict[str, str] = {
    "on_camera": "ONCAM",
    "opt_tx": "OPT_TX",
    "opt_rx": "OPT_RX",
    "tx": "TX",
    "rx": "RX",
}
_WIRELESS_TO_RADIO: dict[str, str] = {v: k for k, v in _RADIO_TO_WIRELESS.items()}
WIRELESS_MODE_LABELS: dict[str, str] = {
    "ONCAM": "机顶正常",
    "OPT_TX": "光控发射",
    "OPT_RX": "光控接收",
    "TX": "无线发射",
    "RX": "无线接收",
}


normalize_speedlite_wireless_mode = radio_settings.wireless_mode


def is_speedlite(device_id: str, kind: str = "flash") -> bool:
    """判断是否为机顶闪光灯（支持机顶正常 / 无线 RX 接收引闪双模式切换）。"""
    if str(kind or "").strip().lower() != "flash":
        return False
    return device_id in catalog.DUAL | {"luxmaster"}


def infer_patched_fw_version(
    device_id: str,
    panel_style: str = "",
    info: dict[str, Any] | None = None,
) -> str:
    """返回设备运行补丁固件时的机内版本号。"""
    if isinstance(info, dict):
        explicit = info.get("patched_fw_version") or info.get("patched_firmware_version")
        if isinstance(explicit, str) and explicit.strip():
            return explicit.strip()
    return display_version.for_device(device_id)


_STOCK_VER_RE = re.compile(r"[Vv](\d+(?:[._]\d+)*)")


def infer_stock_fw_version(info: dict[str, Any] | None, fallback: str = "") -> str:
    """从原版固件文件名推断原版基础版本号（供 original 模式区分展示）。"""
    if isinstance(info, dict):
        base = info.get("base_firmware_version")
        if isinstance(base, str) and base.strip():
            return base.strip()
        fw = info.get("firmware") if isinstance(info.get("firmware"), dict) else {}
        for cand in (info.get("image"), fw.get("path"), info.get("out_name")):
            if isinstance(cand, str) and cand:
                m = _STOCK_VER_RE.search(os.path.basename(cand))
                if m:
                    return "V" + m.group(1).replace("_", ".")
    if fallback and fallback not in ("V9.1.2", display_version.TEXT, display_version.SEGMENT, display_version.for_device("x1rc")):
        return fallback
    return "Original"


def normalize_node_group(group: Any, *, is_trigger: bool = False) -> str:
    """将分组规范化为Godox 16 分组 A..F / 0..9 或（引闪器）ALL。"""
    if group is None:
        return "ALL" if is_trigger else "A"
    return protocol.radio.target_label(group, allow_all=is_trigger)


def get_group_color(group: str | None) -> str:
    """返回Godox 16 分组统一识别色值。"""
    g = str(group or "A").strip().upper()
    return GROUP_COLORS.get(g, "#94A3B8")


def _clamp_in_bounds(tenths: int, lo: int = protocol.MIN_POWER_TENTHS, hi: int = protocol.MAX_POWER_TENTHS) -> int:
    lo_c = protocol.clamp_power_tenths(lo)
    hi_c = protocol.clamp_power_tenths(hi)
    if lo_c > hi_c:
        lo_c, hi_c = hi_c, lo_c
    return max(lo_c, min(hi_c, protocol.clamp_power_tenths(tenths)))


def _step_power_tenths(
    cur_tenths: int,
    delta: int,
    lo: int = protocol.MIN_POWER_TENTHS,
    hi: int = protocol.MAX_POWER_TENTHS,
) -> int:
    """按步进调整功率刻度，严格在 [lo, hi] 量程内，并经过 90 ('1/1') 再进出 91 ('1.1/1')，绝不跳档。"""
    lo_c = protocol.clamp_power_tenths(lo)
    hi_c = protocol.clamp_power_tenths(hi)
    if lo_c > hi_c:
        lo_c, hi_c = hi_c, lo_c
    cur = max(lo_c, min(hi_c, protocol.clamp_power_tenths(cur_tenths)))
    d = int(delta)
    if d > 0:
        if cur < 90 <= hi_c:
            nxt = 90 if (cur + d) >= 90 else (cur + d)
        else:
            nxt = cur + d
        return max(lo_c, min(hi_c, protocol.clamp_power_tenths(nxt)))
    if d < 0:
        if cur >= protocol.MAX_POWER_TENTHS and lo_c <= 90:
            nxt = 90
        else:
            nxt = cur + d
        return max(lo_c, min(hi_c, protocol.clamp_power_tenths(nxt)))
    return cur


def encode_rgb_png(w: int, h: int, rgb_bytes: bytes, compress_level: int = 4) -> bytes:
    """纯 stdlib 把紧致 RGB24 字节编码成合法 PNG。"""
    stride = w * 3
    raw = bytearray((stride + 1) * h)
    pos = 0
    for y in range(h):
        raw[pos] = 0
        pos += 1
        row_start = y * stride
        raw[pos:pos + stride] = rgb_bytes[row_start:row_start + stride]
        pos += stride

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), compress_level))
        + chunk(b"IEND", b"")
    )


class BaseSimNode:
    """全系（14 + 100+ 官网扩展）模拟设备的统一节点抽象。"""

    tier: int = 3
    exec_mode: str = "protocol_model"
    sync_source: str = "protocol_model"

    def __init__(
        self,
        node_id: str,
        device_id: str,
        store: FirmwareStore,
        *,
        label: str | None = None,
        firmware_mode: str = "patched",
        key: int = 0xD789,
        key_enabled: bool = True,
        channel: int = 1,
        rf_id: int = 5,
        group: str = "A",
        power: str | int = "1/16",
        mode: str = "M",
        radio_mode: str | None = None,
        wireless_mode: str | None = None,
        hide_optical: bool = False,
        anti_replay: bool = False,
        tx_id: int | None = None,
        beeper: bool = True,
        modeling_lamp: bool = False,
        muted: bool = False,
        options: dict | None = None,
        fallback_reason: str | None = None,
    ):
        self._lock = threading.RLock()
        self._display = None
        self._display_fault = None
        self._display_changes = set()
        self.node_id = str(node_id)
        self.device_id = str(device_id)
        self.store = store
        self.profile = store.get_profile(device_id)
        mod = store.get_module(device_id)
        info = dict(getattr(mod, "DEVICE", {}) or {}) if mod is not None else {}

        self._device_info = info
        self.name = info.get("name") or device_id
        self.model = info.get("model") or self.name
        raw_kind = info.get("kind") or self.profile.get("default_kind", "flash")
        self.panel_style = self.profile.get("panel_style", "dot_matrix_flash")
        self.kind = "receiver" if self.panel_style == "mini_receiver" else raw_kind
        self.is_speedlite = is_speedlite(self.device_id, self.kind)
        self.hide_optical = bool(hide_optical) if self.is_speedlite else False
        if self.kind == "trigger":
            self.wireless_mode = "TX"
            self.radio_mode = "tx"
        elif self.is_speedlite:
            init_wm = normalize_speedlite_wireless_mode(
                wireless_mode if wireless_mode is not None else (radio_mode or "RX"),
                hide_optical=self.hide_optical,
            )
            self.wireless_mode = init_wm
            self.radio_mode = _WIRELESS_TO_RADIO[init_wm]
        else:
            self.wireless_mode = "RX"
            self.radio_mode = "rx"
        self.firmware_version = info.get("firmware_version") or ""
        self.usage = info.get("usage")
        self.available_options = [dict(o) for o in (info.get("options") or []) if isinstance(o, dict)]

        self.label = label or self.model
        self.firmware_mode = "original" if str(firmware_mode).lower() == "original" else "patched"
        self.key = int(key) & 0xFFFF
        try:
            _, self.options, normalized = common.resolve_options(info, options)
            self._build_settings(normalized)
        except common.PatchError as exc:
            raise ValueError(str(exc)) from exc
        key_available = self.build_caps["radio"].get("pairing") != "unavailable"
        start = self._radio_defaults().edit({
            "key_enabled": key_enabled if key_available and self.firmware_mode == "patched" else False,
            "anti_replay": anti_replay if self.firmware_mode == "patched" else False,
            "channel": channel, "rf_id": rf_id,
            "wireless_mode": self.wireless_mode, "hide_optical": hide_optical if self.is_speedlite else False,
            "tx_id": normalized.get("tx_id", 0) if tx_id is None else tx_id,
        }, self.build_caps, patched=self.firmware_mode == "patched")
        self._install_radio(start)
        self.link = mode_control.Endpoint(self)
        self._ar_offset = antireplay.derive_freq_offset_steps(self.key)
        self._ar_tx = antireplay.AntiReplayTransmitter(key16=self.key, tx_id=self.tx_id)
        self._ar_rx = antireplay.AntiReplayReceiver(key16=self.key)
        self.group = normalize_node_group(group, is_trigger=(self.kind == "trigger"))
        shooting.check_panel_group(self.device_id, self.group)
        self.power_tenths = _clamp_in_bounds(protocol.parse_power(power), *self.local_bounds())
        self.mode = str(mode or "M").upper()
        self.ttl_comp: float = 0.0
        self.local_fec = 0.0
        self.sync_mode: str = "FRONT"
        self.zoom_mm: int = 0
        self.multi_times: int = 5
        self.multi_hz: int = 10
        self.meter = exposure.Meter()
        self.battery = battery.Indicator()
        self.rx_window = exposure.MeasurementWindow()
        self.rx_multi = exposure.MultiWindow()
        self.rx_echo = None
        self.rx_manual_pending = None
        self.restore_after_multi = False
        self.last_measurement = None
        self.head_ready = True
        self.protected = False
        self.pending_manual = frozenset()
        self.shoot_mode = "ONE"
        self.single_contact = False
        self.contact_down = False
        self.packet_layout = None
        self.three_group_limit = False
        self.shifted_groups = False
        self.mount = None
        self.x5_sha256 = None
        self.dock = x5.Dock() if self.device_id in catalog.X5 else None
        self.powered = True
        self.standby = False
        self.selected_groups = list(shooting.PICKER if self.gr_enabled or self.device_id in catalog.X3
                                    else TRIGGER_GROUPS)
        self.archived_groups = []
        self.group_draft = None
        self.light_draft = None
        self.light_editor = lamp_sequence.Editor()
        self.light_requests = {}
        self.manual_scenes = {}
        self.panel_lamp_bank = 6 if self.device_id in catalog.X2T else 5
        self.panel_module_connected = False
        self.flash_cct = 5600
        self.tcm_last: dict[str, Any] | None = None
        init_grp_mode = self.mode if self.mode in GROUP_MODES else "M"
        # Extra addresses in a preset start disabled until selected.
        page = catalog.SCENE_PAGES.get(self.device_id, TRIGGER_GROUPS)
        initial_rows = set(DEFAULT_ACTIVE_GROUPS).intersection(page)
        self.groups_state: dict[str, dict[str, Any]] = {
            g: {
                "group": g,
                "color": get_group_color(g),
                "mode": init_grp_mode if (g in initial_rows or g == self.group) else "OFF",
                "power_tenths": self.power_tenths,
                "power": protocol.format_power(self.power_tenths),
                "ttl_comp": 0.0,
                "zoom": self.zoom_mm,
                "modeling": bool(modeling_lamp),
            }
            for g in TRIGGER_GROUPS
        }
        if self.device_id in catalog.BUTTON_MODULE:
            for row in self.groups_state.values():
                row.update(lamp_mode="PROP" if self.device_id in catalog.X2T else "FREE", led_dim=25)
        self.beeper = bool(beeper)
        self.modeling_lamp = bool(modeling_lamp)
        self.led_dim = 80
        self.led_cct = 5600
        self.led_flash_mode: bool = False
        self.led_saved_dim: int = 80
        self._lamp_mode = self._saved_lamp_mode = 1
        self._retained_lamp_level = None
        self._local_lamp_step = None
        if self.device_id in modeling.LOCAL_STEP and self.modeling_lamp:
            self._local_lamp_step = self._retained_lamp_level = 1
        self.led_live_dim: int | None = 0
        self.led_pulse_count: int = 0
        self.led_pulse_ts: int = 0
        # The local programs count lamp service calls. Their elapsed
        # time and emitted light require an instrumented head.
        self.led_pulse_ms: int | None = None if self.device_id in catalog.LOCAL_PULSE else 260
        self.led_pulse_ticks = 16 if self.device_id in catalog.LOCAL_PULSE else None
        if self.device_id in modeling.LOCAL_STEP:
            self.led_pulse_ticks = 400
        self.led_last_restore_dim: int | None = None if self.device_id in modeling.LOCAL_STEP else 0
        self.led_last_restore_slot: int | None = None
        self._local_lamp = None
        self._sync_lamp_role()
        self._sync_led_live_dim()
        self.muted = bool(muted)
        self.fallback_reason = fallback_reason

        self.sync_word = protocol.encode_public_sync(self.rf_id)
        self.flash_count = 0
        self.beep_count = 0
        self.tx_count = 0
        self.rx_count = 0
        self.last_event: dict[str, Any] | None = None
        self.last_uc_trace: list[str] = []
        self.created_at = round(time.time() * 1000)

    def _is_id99_mode(self) -> bool:
        return self.build_caps["radio"].get("pairing") == "id99"

    def _allows_legacy_compat(self) -> bool:
        if self.device_id in catalog.X3 or self._is_id99_mode():
            return self.firmware_mode == "patched" and not self.key_enabled and self.rf_id == 99
        return bool(self.profile.get("dual_send"))

    def _dual_send_status(self, ar_active: bool) -> bool | None:
        if self.device_id in catalog.X3 and self.firmware_mode == "patched":
            # An attached older file never inherits the model's new policy.
            if not getattr(self.store, "selected_x3_key_isolation", True):
                return None
        if self.device_id in catalog.X3_PRO:
            if self.firmware_mode == "original":
                return False
            if self._is_id99_mode():
                return self._allows_legacy_compat()
            if hasattr(self.store, "selected_x3pro_legacy_compat"):
                # Current source policy does not describe arbitrary older images.
                selected_policy = self.store.selected_x3pro_legacy_compat
                return False if selected_policy is not None and ar_active else selected_policy
        return False if ar_active else self._allows_legacy_compat()

    def _radio_choices(self):
        # Native panel replays can change KEY and the active role directly.
        active_key = self.firmware_mode == "patched" and self.build_caps["radio"].get("pairing") != "unavailable"
        return replace(self._preferences, key_enabled=self.key_enabled if active_key else self._preferences.key_enabled,
                       hide_optical=self.hide_optical if self.firmware_mode == "patched" else self._preferences.hide_optical,
                       wireless_mode=self.wireless_mode)

    def radio_state(self):
        return self._radio_choices().resolve(self.build_caps, patched=self.firmware_mode == "patched")

    def _radio_defaults(self):
        return radio_settings.Preferences(tx_id=self.options.get("tx_id", 0),
                                          wireless_mode="TX" if self.kind == "trigger" else "RX")

    def _install_radio(self, choices):
        self._preferences = choices
        active = choices.resolve(self.build_caps, patched=self.firmware_mode == "patched")["effective"]
        self.channel, self.rf_id = choices.channel, active["rf_id"]
        self.key_enabled, self.anti_replay = active["key_enabled"], choices.anti_replay
        self.mode_link = active["mode_link"]
        self.tx_id = choices.tx_id
        self.ttl_protocol, self.ttl_receive = choices.ttl_protocol, choices.ttl_receive
        self.hide_optical = active["hide_optical"]
        self.wireless_mode = active["wireless_mode"]
        self.radio_mode = _WIRELESS_TO_RADIO[self.wireless_mode]

    def _edit_radio(self, choices, cfg):
        updates = {k: v for k, v in cfg.items() if k in radio_settings.FIELDS}
        if "radio_mode" in cfg:
            mode = radio_settings.wireless_mode(cfg["radio_mode"])
            if "wireless_mode" in cfg and radio_settings.wireless_mode(cfg["wireless_mode"]) != mode:
                raise ValueError("无线角色设置不一致")
            updates["wireless_mode"] = mode
        if "radio_record" in cfg:
            if updates:
                raise ValueError("请分别导入设备记录与编辑设备设置")
            choices = radio_settings.restore(cfg["radio_record"], self.profile["identity"],
                                             self.build_caps, defaults=self._radio_defaults())
        else:
            if "options" in cfg and "tx_id" in cfg["options"]:
                updates.setdefault("tx_id", self.options["tx_id"])
            choices = choices.edit(updates, self.build_caps, patched=self.firmware_mode == "patched")
        self._install_radio(choices)

    def is_anti_replay_active(self) -> bool:
        radio = self.build_caps["radio"]
        return bool(self.firmware_mode == "patched" and self.key_enabled and self.anti_replay
                    and radio.get("ar_selectable") and radio.get("ar") == "full")

    def _radio_actions(self, actions):
        radio = self.build_caps["radio"]
        if "toggle_key" in actions and self.firmware_mode == "patched" and radio.get("pairing") in ("key", "id99"):
            actions.append("set_pairing_mode")
            if self.wireless_mode == "TX" and radio.get("mode_link_tx"):
                actions.append("set_mode_link")
        if modeling.available(self) and "shutter_fire" in actions:
            actions.extend(modeling.ACTIONS)
            if lamp_sequence.enabled(self):
                actions.extend(lamp_sequence.STEPS)
        if lamp_sequence.head_available(self) and "shutter_fire" in actions:
            actions.extend(lamp_sequence.HEAD)
        if manual_banks.available(self) and "shutter_fire" in actions:
            actions.extend(manual_banks.ACTIONS)
        if usb.available(self) and "shutter_fire" in actions:
            actions.append("usb_report")
        if (self.device_id in catalog.BUTTON_MODULE and panel_lights.available(self)
                and "shutter_fire" in actions):
            actions.append("module_lamp")
        if "shutter_fire" in actions and channel_scan.available(self):
            actions.append("channel_scan")
        if battery.available(self):
            actions.append("battery_sample")
        disabled = set()
        if self.firmware_mode != "patched" or not radio.get("ar_selectable"):
            disabled.update(("toggle_anti_replay", "set_anti_replay", "advance_ar_counter", "clear_atk_alarm"))
        if self.firmware_mode != "patched" or radio.get("pairing") == "unavailable":
            disabled.update(("toggle_key", "touch_key_mode", "long_press_wheel", "set_tx_id"))
        if not radio.get("touch_key"):
            disabled.add("touch_key_mode")
        if not radio.get("long_press"):
            disabled.add("long_press_wheel")
        if not radio.get("tx_slot"):
            disabled.add("set_tx_id")
        if radio.get("ar") != "full":
            disabled.update(("advance_ar_counter", "clear_atk_alarm"))
        if "shutter_fire" in actions:
            if self.single_contact:
                actions.append("contact_fire")
                disabled.update(("hss_fire","preflash","multi_fire","prepare_exposure","cancel_exposure","tcm_convert"))
            else:
                actions.append("begin_exposure")
                if self.shoot_mode == "APP":
                    actions.append("app_fire")
        return [action for action in actions if action not in disabled]

    def _check_radio_action(self, action, params):
        if action in ("toggle_key", "touch_key_mode", "long_press_wheel", "toggle_anti_replay",
                      "set_anti_replay", "set_tx_id", "advance_ar_counter", "clear_atk_alarm"):
            if self.firmware_mode == "patched" and action not in self._radio_actions([action]):
                raise ValueError("当前版本不支持此无线操作")
            if any(type(params[k]) is not bool for k in ("enabled", "anti_replay") if k in params):
                raise ValueError("无线开关必须使用布尔值")

    @property
    def ar_ctr(self) -> int:
        if self.wireless_mode == "TX":
            return int(self._ar_tx.ctr)
        return int(max(self._ar_rx.last_ctr) if self._ar_rx.last_ctr else 0)

    @property
    def ar_epoch(self) -> int:
        if self.wireless_mode == "TX":
            return int(self._ar_tx.epoch)
        return int(max(self._ar_rx.persisted_epoch) if self._ar_rx.persisted_epoch else 0)

    @property
    def atk_alarm(self) -> bool:
        return bool(self._ar_rx.atk_alarm)

    @property
    def atk_count(self) -> int:
        return int(self._ar_rx.atk_count)

    def freq_offset_khz(self) -> int:
        if not self.is_anti_replay_active():
            return 0
        return int(self._ar_offset * 200)

    def _reset_antireplay_key(self) -> None:
        self._ar_offset = antireplay.derive_freq_offset_steps(self.key)
        self._ar_tx = antireplay.AntiReplayTransmitter(key16=self.key, tx_id=self.tx_id)
        self._ar_rx = antireplay.AntiReplayReceiver(key16=self.key)

    def pack_antireplay_frame(self, payload: bytes, channel: int) -> tuple[bytes, int, bytes]:
        """将 2..4 字节载荷封装为真实 12 字节 SPECK-64/128 抗重放滚动码帧。"""
        p4 = (bytes(payload) + b"\x00\x00\x00\x00")[:4]
        with self._lock:
            self._ar_tx.tx_id = self.tx_id & 0x03
            frame12, ctr = self._ar_tx.next_frame(p4, channel=channel, rf_id=self.rf_id)
        return frame12, ctr, p4

    def verify_antireplay_frame(self, frame12: bytes, channel: int) -> dict[str, Any]:
        """使用真实 AntiReplayReceiver 验签 + 解密 12B 安全帧并维护 4 槽滑动窗/重同步/ATK。"""
        with self._lock:
            return self._ar_rx.receive(bytes(frame12), channel=channel, rf_id=self.rf_id)

    def _filter_antireplay_burst(self, burst: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """开启抗重放后强制纯私有单发，剥离所有原版兼容帧以杜绝明文泄露。"""
        if not self.is_anti_replay_active() or not burst:
            return burst
        kept = [
            f for f in burst
            if str(f.get("burst_tag") or "") not in (
                "compat_public_frame", "led_compat_frame", "led_flash_pulse_compat"
            )
        ]
        if not kept:
            kept = [burst[0]]
        priv_sync = protocol.encode_private_sync(self.key, self.rf_id)
        first = dict(kept[0])
        first["sync"] = priv_sync
        first["burst_tag"] = "antireplay_frame"
        return [first]

    def _supports_long_press(self) -> bool:
        return self.build_caps["radio"].get("long_press", False)

    def _lamp_status_available(self) -> bool:
        """A TX row can display a request independently of local light output."""
        return not self.x5_sha256 and (
            self.wireless_mode == "TX" or self.device_id not in modeling.STATE_ONLY | modeling.QUIET
        )

    def _compute_led_live_dim(self) -> int | None:
        if not self._lamp_status_available():
            return None
        if not self.modeling_lamp:
            return 0
        if self.led_flash_mode:
            return 0
        if self.device_id in modeling.LOCAL_STEP:
            return None  # No percent scale for the local three-step button.
        return max(0, min(100, int(self.led_dim)))

    def _sync_led_live_dim(self) -> int | None:
        self.led_live_dim = self._compute_led_live_dim()
        return self.led_live_dim

    def _set_local_lamp(self, enabled):
        self.modeling_lamp = bool(enabled)
        if self.device_id in modeling.LOCAL_STEP:
            self._local_lamp_step = (self._retained_lamp_level or 1) if enabled else 0
            if enabled:
                self._retained_lamp_level = self._local_lamp_step

    def _trigger_led_pulse(self, level=None) -> dict[str, Any]:
        """记录释放时的设定值和本机档位。亮度请求不代表灯头实际光量。"""
        now_ms = round(time.time() * 1000)
        restore_dim = max(1, min(100, int(level or self.led_saved_dim or self.led_dim or 80)))
        self.led_pulse_count += 1
        self.led_pulse_ts = now_ms
        self.led_last_restore_dim = None if self.device_id in modeling.LOCAL_STEP else restore_dim
        self.led_last_restore_slot = self._modeling_level_slot() if level is None else None
        self._sync_led_live_dim()
        return {
            "led_pulse_count": self.led_pulse_count,
            "led_pulse_ts": self.led_pulse_ts,
            "led_pulse_ms": self.led_pulse_ms,
            "led_pulse_ticks": self.led_pulse_ticks,
            "led_last_restore_dim": self.led_last_restore_dim,
            "led_last_restore_slot": self.led_last_restore_slot,
        }

    def _build_tagged_tx_burst(
        self,
        payload: bytes,
        kind: str = "prop",
        primary_tag: str = "led_frame",
        compat_tag: str = "led_compat_frame",
    ) -> list[dict[str, Any]]:
        """复用各层子类的 build_tx_burst(payload, kind) 并安全打上帧类型标签。"""
        frames = self.build_tx_burst(payload, kind=kind)
        for idx, frame in enumerate(frames):
            frame["burst_tag"] = primary_tag if idx == 0 else compat_tag
        return frames

    def effective_fw_version(self) -> str:
        """当前运行固件版本号：补丁模式显示发布版本或断码屏短码，原版模式返回原版基础版本。"""
        if self.firmware_mode == "patched":
            return infer_patched_fw_version(self.device_id, self.panel_style, self._device_info)
        return self.profile["identity"].get("input_version") or infer_stock_fw_version(self._device_info, self.firmware_version)

    def _export_groups_state(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for g in TRIGGER_GROUPS:
            entry = self.groups_state.setdefault(
                g,
                {
                    "group": g,
                    "color": get_group_color(g),
                    "mode": "M" if g in DEFAULT_ACTIVE_GROUPS else "OFF",
                    "power_tenths": self.power_tenths,
                    "power": protocol.format_power(self.power_tenths),
                    "ttl_comp": 0.0,
                    "zoom": self.zoom_mm,
                    "modeling": bool(self.modeling_lamp),
                },
            )
            pt = protocol.clamp_power_tenths(entry.get("power_tenths", self.power_tenths))
            entry["color"] = get_group_color(g)
            entry["power_tenths"] = pt
            entry["power"] = protocol.format_power(pt)
            out[g] = dict(entry)
        return out

    @property
    def min_power_tenths(self):
        return (self.group_bounds if self.wireless_mode == "TX" else self.head_bounds)[0]

    @property
    def max_power_tenths(self):
        return (self.group_bounds if self.wireless_mode == "TX" else self.head_bounds)[1]

    def local_bounds(self):
        """A dual-role flash retains its own range while editing remote groups."""
        return self.group_bounds if self.kind == "trigger" else self.head_bounds

    def _apply_bounds(self):
        self.power_tenths = _clamp_in_bounds(self.power_tenths, *self.local_bounds())
        if self.device_id not in catalog.TX:
            return
        for g, entry in self.groups_state.items():
            if entry["mode"] not in ("M", "OFF"):
                continue
            value = _clamp_in_bounds(entry["power_tenths"], *self.group_bounds)
            if self.wireless_mode == "TX" and entry["mode"] == "M" and value != entry["power_tenths"]:
                self.pending_manual |= {g}
            entry["power_tenths"] = value
            entry["power"] = protocol.format_power(value)
        if self.kind == "trigger" and self.group in TRIGGER_GROUPS:
            self._sync_active_trigger_mirror()

    def _sync_active_trigger_mirror(self, active_grp: str | None = None) -> None:
        g = str(active_grp or self.group or "A").upper()
        ref = self.groups_state.get(g) or self.groups_state.get("A")
        if ref:
            self.power_tenths = protocol.clamp_power_tenths(ref.get("power_tenths", self.power_tenths))
            if ref.get("mode") in ("M", "TTL", "MULTI"):
                self.mode = str(ref["mode"])

    def _remote_lighting(self) -> bool:
        return (self.wireless_mode == "TX" and self.build_caps["modeling_control"]
                and (self.kind == "trigger" or self.firmware_mode == "patched"))

    def _local_flash_mode(self) -> bool:
        return (self.firmware_mode == "patched" and not self.x5_sha256
                and self.build_caps["controls"].get("C01", {}).get("state") == "enabled")

    def _lamp_color(self) -> bool:
        return self._remote_lighting() or self.device_id in catalog.MODELING_CCT

    def _sync_lamp_role(self):
        """Keep the head's settings apart from the selected remote row."""
        if self.kind == "trigger":
            return
        if self._remote_lighting():
            if self._local_lamp is None:
                self._local_lamp = (self.modeling_lamp, self.led_dim, self.led_saved_dim,
                                    self.led_cct, self.led_flash_mode)
                self.led_dim = self.led_saved_dim = 80
                self.led_cct = 5600
                self._load_light(self.group)
            if not self._local_flash_mode() and self._local_lamp[-1]:
                on, _, saved, color, _ = self._local_lamp
                self._local_lamp = (on, saved, saved, color, False)
        else:
            if self._local_lamp is not None:
                (self.modeling_lamp, self.led_dim, self.led_saved_dim,
                 self.led_cct, self.led_flash_mode) = self._local_lamp
                self._local_lamp = None
            if self.led_flash_mode and not self._local_flash_mode():
                self.led_flash_mode = False
                self.led_dim = self.led_saved_dim
            self._sync_led_live_dim()

    def _modeling_cct_range(self):
        # Match the native AD300 and Pro II driver slots on local edits,
        # option restores and D8 receipt. Controllers retain the wider range.
        if self.device_id == "ad300":
            return 3000, 6000, 500
        if self.device_id in catalog.PRO_II:
            return 2800, 6000, 100
        if self._remote_lighting():
            return (*modeling.color_limits(self), modeling.CCT_STEP)
        return 2800, 6500, 1

    def _modeling_cct(self, kelvin):
        low, high, step = self._modeling_cct_range()
        return max(low, min(high, (kelvin + step // 2) // step * step))

    def _modeling_level_slot(self):
        """Digital level from the native dimmer, never a light measurement."""
        if self.wireless_mode == "TX":
            return None
        if self.device_id in modeling.LOCAL_STEP:
            return self._local_lamp_step
        if self.device_id in modeling.THREE and not self.modeling_lamp:
            return 0
        value = self.led_saved_dim if self.led_flash_mode else self.led_dim
        return modeling.slot(self.device_id, value)

    def _modeling_mode_slot(self):
        """D3/D6 mode at an addressed receiver, separate from the local FL feature."""
        if self.wireless_mode == "TX" or self.device_id not in modeling.PERCENT:
            return None
        return self._lamp_mode if self.modeling_lamp else 0

    def _receive_switch(self, enabled):
        if self.device_id in modeling.LOCAL_STEP:
            if enabled:
                enabled = self._retained_lamp_level is not None
                self._local_lamp_step = self._retained_lamp_level
            elif self._local_lamp_step:
                self._retained_lamp_level = self._local_lamp_step
                self._local_lamp_step = 0
        elif self.device_id in modeling.THREE:
            if enabled:
                enabled = self._retained_lamp_level is not None
                if enabled:
                    self.led_dim = self.led_saved_dim = self._retained_lamp_level
            elif self.modeling_lamp:
                self._retained_lamp_level = self.led_saved_dim if self.led_flash_mode else self.led_dim
        elif self.device_id in modeling.RESTORE_DIM:
            if enabled and not self.modeling_lamp and self._retained_lamp_level is not None:
                self.led_dim = self.led_saved_dim = self._retained_lamp_level
            elif not enabled and self.modeling_lamp:
                self._retained_lamp_level = self.led_saved_dim if self.led_flash_mode else self.led_dim
        if enabled and not self.modeling_lamp:
            self._lamp_mode = self._saved_lamp_mode
        self.modeling_lamp = enabled
        self._sync_led_live_dim()

    def _receive_level(self, value):
        # Match the RF2 path in verify_studio_cct. RF1 can additionally
        # enable an unlit AD300/400/600 Pro II on a valid D1.
        if self.device_id == "ad200proii_mask":
            self.modeling_lamp = value != 0
            self._lamp_mode = 1
        elif self.device_id in modeling.THREE:
            self.modeling_lamp = True
        if modeling.slot(self.device_id, value) is not None:
            self.led_dim = value
            if value > 0:
                self.led_saved_dim = value
        self._sync_led_live_dim()

    def _load_light(self, target):
        """Show the addressed light's own settings before a relative edit."""
        if not self._remote_lighting():
            return
        if target == "ALL":
            # A mixed selection switches on as a whole. The last group
            # visited must not decide the next broadcast or its mode.
            self.modeling_lamp = all(row["modeling"] for row in self.groups_state.values())
            self.led_flash_mode = all(row.get("led_flash_mode") for row in self.groups_state.values())
            self._sync_led_live_dim()
            return
        row = self.groups_state[target]
        self.modeling_lamp = row["modeling"]
        self.led_dim = row.get("led_dim", 80)
        self.led_saved_dim = row.get("led_saved_dim", 80)
        self.led_flash_mode = row.get("led_flash_mode", False)
        self.led_cct = row.get("led_cct", 5600)
        self._sync_led_live_dim()

    def _save_light(self, target, *, switch=False, dim=False, mode=False, cct=False):
        """An ALL edit only overwrites the fields it actually sent."""
        if not (switch or dim or mode or cct) or not self._remote_lighting():
            return
        for g in TRIGGER_GROUPS if target == "ALL" else (target,):
            row = self.groups_state[g]
            if switch or (mode and self.led_flash_mode):
                row["modeling"] = self.modeling_lamp
            if dim:
                row.update(led_dim=self.led_dim, led_saved_dim=self.led_saved_dim)
            if mode:
                row["led_flash_mode"] = self.led_flash_mode
                row["led_saved_dim"] = row.get("led_saved_dim") or 80
                row["led_dim"] = 0 if self.led_flash_mode else row["led_saved_dim"]
            if cct:
                row["led_cct"] = self.led_cct

    @staticmethod
    def _coalesce_levels(levels):
        """Only coalesce a broadcast when all groups need the same level."""
        if len(levels) == len(TRIGGER_GROUPS) and len(set(levels.values())) == 1:
            return {"ALL": next(iter(levels.values()))}
        return levels

    def _light_pulses(self, target):
        return self._coalesce_levels({
            g: row["led_saved_dim"] for g, row in self.groups_state.items()
            if (target == "ALL" or target == g) and row["modeling"] and row.get("led_flash_mode")
        })

    def _edit_light_level(self, target, level):
        """Queue flash-mode levels for the shutter. Only dim continuous lights now."""
        if level > 0:
            self.led_saved_dim = level
        self.led_dim = 0 if self.led_flash_mode else level
        if not self._remote_lighting():
            return {}
        live = {}
        for group in TRIGGER_GROUPS if target == "ALL" else (target,):
            row = self.groups_state[group]
            if level > 0:
                row["led_saved_dim"] = level
            if row.get("led_flash_mode"):
                row["led_dim"] = 0
            else:
                row["led_dim"] = live[group] = level
        return self._coalesce_levels(live)

    def _apply_led_flash_mode(self, want_fm: bool, target_grp: str) -> tuple[list[dict[str, Any]], list[str]]:
        """开启/关闭常亮灯闪光模式，并在引闪器侧生成对应空中帧。"""
        tx_burst: list[dict[str, Any]] = []
        emitted_hex: list[str] = []
        if want_fm:
            if self.device_id in catalog.STUDIO_KEY and not self.led_flash_mode:
                # The OFF and immediate ON selection ends with a live
                # switch. Three-step heads restart their local cycle at 1.
                self._set_local_lamp(True)
                if self.device_id in modeling.THREE:
                    self.led_dim = 10
                elif self.device_id in modeling.LOCAL_STEP:
                    self._local_lamp_step = self._retained_lamp_level = 1
            if self.led_dim > 0:
                self.led_saved_dim = max(1, min(100, int(self.led_dim)))
            self.led_flash_mode = True
            if self.device_id not in catalog.LOCAL_PULSE:
                self.modeling_lamp = True
            self.led_dim = 0
            self._sync_led_live_dim()
            if self._remote_lighting():
                p_zero = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_DIM, 0)
                tx_burst.extend(self._build_tagged_tx_burst(p_zero, kind="prop"))
                emitted_hex.append(p_zero.hex().upper())
                p_mode = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_MODE, 2)
                tx_burst.extend(self._build_tagged_tx_burst(p_mode, kind="prop"))
                emitted_hex.append(p_mode.hex().upper())
        else:
            if self.device_id in catalog.STUDIO_KEY and self.led_flash_mode:
                self._set_local_lamp(False)
            self.led_flash_mode = False
            restore_dim = max(1, min(100, int(self.led_saved_dim or self.led_dim or 80)))
            self.led_dim = restore_dim
            self._sync_led_live_dim()
            if self._remote_lighting():
                p_mode = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_MODE, 0)
                tx_burst.extend(self._build_tagged_tx_burst(p_mode, kind="prop"))
                emitted_hex.append(p_mode.hex().upper())
                restored = self._coalesce_levels({
                    g: row.get("led_saved_dim") or 80 for g, row in self.groups_state.items()
                    if target_grp == "ALL" or target_grp == g
                })
                for group, level in restored.items():
                    p_dim = protocol.encode_prop_frame(group, protocol.PROP_LED_DIM, level)
                    tx_burst.extend(self._build_tagged_tx_burst(p_dim, kind="prop"))
                    emitted_hex.append(p_dim.hex().upper())
        return tx_burst, emitted_hex

    # ---- 子类可覆写 ----
    def refresh_sync(self) -> int:
        """重新计算/从硬件读取当前 16 位 CC2500 SYNC 字。"""
        if self.firmware_mode == "patched" and self.key_enabled:
            self.sync_word = protocol.encode_private_sync(self.key, self.rf_id)
        else:
            self.sync_word = protocol.encode_public_sync(self.rf_id)
        self.last_uc_trace = [
            "ModelSync(fw=%s, key_on=%d, id=%d) -> 0x%04X"
            % (self.firmware_mode, int(self.key_enabled), self.rf_id, self.sync_word)
        ]
        return self.sync_word

    def wireless_mode_choices(self) -> tuple[str, ...]:
        """返回当前设备允许切换的无线/光控同步模式列表（遵循 C.Fn 屏蔽光控开关）。"""
        if self.kind == "trigger":
            return ("TX",)
        modes = self.build_caps["radio"].get("roles", ("RX",))
        return tuple(m for m in modes if not self.hide_optical or not m.startswith("OPT_"))

    def _set_speedlite_wireless_mode(self, raw_mode: Any) -> str:
        """设置热靴闪光灯无线/光控模式，并同步 radio_mode。"""
        if self.kind == "trigger":
            self.wireless_mode = "TX"
            self.radio_mode = "tx"
            return self.wireless_mode
        if not self.is_speedlite:
            self.wireless_mode = "RX"
            self.radio_mode = "rx"
            return self.wireless_mode
        wm = normalize_speedlite_wireless_mode(raw_mode, hide_optical=self.hide_optical)
        if wm not in self.wireless_mode_choices():
            raise ValueError("本机不支持此无线模式")
        if self.wireless_mode != wm:
            self.meter.clear()
            self.rx_window.clear()
            self.rx_multi.clear()
            self.rx_echo = None
            self.rx_manual_pending = None
            self.restore_after_multi = False
            self.last_measurement = None
            self.pending_manual = frozenset()
            self.tcm_last = None
            self.group_draft = None
            self.light_draft = None
            self.light_editor = lamp_sequence.Editor()
        self.wireless_mode = wm
        self.radio_mode = _WIRELESS_TO_RADIO[wm]
        self._sync_lamp_role()
        return wm

    def supported_actions(self) -> list[str]:
        if self.standby:
            actions = ["standby_wake", "reboot_node", "reset"]
            if self.dock.component:
                actions.extend(("x5_reboot", "x5_detach" if self.dock.attached else "x5_fire"))
            return actions
        if self.kind == "trigger":
            acts = [
                "test_fire",
                "shutter_fire", "prepare_exposure", "cancel_exposure",
                "hss_fire",
                "preflash",
                "multi_fire",
                "set_power",
                "set_power_bounds",
                "power_up",
                "power_down",
                "set_group_mode",
                "set_group_power",
                "set_group_ev",
                "all_power_step",
                "tcm_convert",
                "set_sync_mode",
                "set_zoom",
                "set_multi_params",
                "sync_all_groups",
                "toggle_modeling",
                "toggle_beeper",
                "toggle_key",
                "toggle_anti_replay",
                "set_anti_replay",
                "set_tx_id",
                "reboot_node",
                "advance_ar_counter",
                "send_raw",
                "reset",
            ]
            if self._supports_long_press():
                acts.insert(0, "long_press_wheel")
            if self.profile.get("supports_led_ctrl"):
                acts.insert(0, "toggle_led_flash_mode")
                acts.insert(0, "led_control")
            if self.build_caps["radio"].get("touch_key"):
                acts.insert(0, "touch_key_mode")
            return self._radio_actions(acts)
        acts = [
            "toggle_key",
            "toggle_anti_replay",
            "set_anti_replay",
            "clear_atk_alarm",
            "reboot_node",
            "power_up",
            "power_down",
            "set_power",
            "test_flash",
            "toggle_beeper",
            "toggle_modeling",
            "reset",
        ]
        if self.dock and self.firmware_mode == "patched":
            acts.extend(x5.ACTIONS)
            if self.wireless_mode in ("TX", "ONCAM", "RX"):
                acts.append("standby_wait")
        if self.wireless_mode == "RX" and self.device_id in catalog.RX:
            acts.append("receive_preparation")
        if self.device_id in modeling.LOCAL_STEP:
            acts.append("cycle_modeling_step")
        if not self._lamp_status_available():
            acts.remove("toggle_modeling")
        if self.profile.get("is_touch"):
            acts.insert(0, "touch_cycle_mode")
            acts.insert(0, "touch_key_mode")
        if self.is_speedlite:
            if self.device_id in catalog.DUAL and self.wireless_mode in ("TX", "ONCAM"):
                acts.extend(("test_fire", "shutter_fire", "hss_fire", "preflash", "multi_fire",
                             "prepare_exposure", "cancel_exposure", "tcm_convert"))
                if self.wireless_mode == "TX":
                    acts.extend(("set_group_mode", "set_group_power", "set_group_ev",
                                 "all_power_step", "sync_all_groups", "set_tx_id",
                                 "set_sync_mode", "set_multi_params"))
                if (self.wireless_mode == "TX" and self.device_id in catalog.IT30 | catalog.V100 and self.gr_enabled
                        and self.firmware_mode == "patched"):
                    acts.extend(("preview_groups", "confirm_groups", "cancel_groups"))
                if (self.wireless_mode == "TX" and self.firmware_mode == "patched"
                        and (self.device_id in catalog.V480 | catalog.IT32
                             or self.device_id in catalog.MENU_ZOOM and lamp_sequence.head_available(self)
                             or self.gr_enabled and self.device_id in catalog.IT30 | catalog.V100)):
                    acts.append("set_zoom")
            if self.firmware_mode == "patched" and self.build_caps["optical_skip"]:
                acts.insert(0, "set_hide_optical")
                acts.insert(0, "toggle_hide_optical")
            acts.insert(0, "cycle_sync_mode")
            acts.insert(0, "cycle_wireless_mode")
            acts.insert(0, "set_radio_mode")
            acts.insert(0, "toggle_radio_mode")
        if self._remote_lighting() or (self.wireless_mode != "TX" and self._lamp_status_available() and (
                self.profile.get("supports_led_ctrl") or self._local_flash_mode())):
            if self._remote_lighting() or self._local_flash_mode():
                acts.insert(0, "toggle_led_flash_mode")
            acts.insert(0, "led_control")
        return self._radio_actions(acts)

    def _build_settings(self, normalized):
        self.build_caps = feature_config.project(self._device_info, self.options)["capabilities"]
        if getattr(self.store, "legacy_radio", False):
            # The pinned pre-link build has neither the settings byte nor the
            # foreground queue. Never drive those addresses on an old panel.
            radio = self.build_caps["radio"]
            radio.update(mode_link_tx=False, mode_link_rx=False, mode_link_entry=None)
            if self.device_id in catalog.X3:
                radio["key_beep"] = self.device_id == "x3c"
            if self.device_id == "ad100proii":
                self.build_caps["controls"].pop("A13", None)
                radio.update(ar="alias", ar_selectable=False, ar_limit="旧版 AR 档与 KEY 等效",
                             alarm=None, modes=["ordinary", "paired"])
        self._build_manual_ranges(normalized)
        self.gr_enabled = bool(normalized.get("tx_gr_scroll"))
        self.receiver_floor, self.receiver_od = (
            catalog.manual_receiver(self.device_id, normalized)
            if self.device_id in catalog.LAMPS | catalog.RELAY else (None, False)
        )

    def _build_manual_ranges(self, normalized):
        head, groups = shooting.manual_ranges(self.device_id, normalized, firmware_mode=self.firmware_mode)
        if head != getattr(self, "head_limit", None):
            self.head_limit = self.head_bounds = head
        if groups != getattr(self, "group_limit", None):
            self.group_limit = groups
            # A model starts with the common 1/1024 working range for
            # selectable external LOW. A user can then select its full range.
            self.group_bounds = (max(-10, groups[0]), groups[1]) if self.device_id in catalog.DUAL else groups

    def configure(self, cfg: dict[str, Any]) -> bool:
        """更新节点配置；返回 True 表示固件镜像/关键参数变更需要重建底层机。"""
        with self._lock:
            if self.standby and cfg:
                raise ValueError("请先唤醒灯体再修改配置")
            # Validate the complete edit before changing a live radio, image or
            # history. Only the editable containers are detached from the node.
            draft = copy(self)
            draft.groups_state = {g: dict(row) for g, row in self.groups_state.items()}
            draft.meter = deepcopy(self.meter)
            draft.rx_window = deepcopy(self.rx_window)
            draft.rx_multi = deepcopy(self.rx_multi)
            try:
                rebuild_needed = draft._edit_config(cfg)
            except (TypeError, OverflowError, common.PatchError) as exc:
                raise ValueError(str(exc)) from exc
            key_changed = draft.key != self.key
            role_changed = draft.wireless_mode != self.wireless_mode
            changed = {k for k in ("channel", "rf_id", "mode_link", "key_enabled", "anti_replay",
                                   "ttl_protocol", "ttl_receive")
                       if getattr(self, k) != getattr(draft, k)}
            cancel_link = (rebuild_needed or "radio_record" in cfg
                           or (draft.channel, draft.rf_id, draft.wireless_mode, draft.key_enabled, draft.anti_replay)
                           != (self.channel, self.rf_id, self.wireless_mode, self.key_enabled, self.anti_replay))
            # The lock, CPU, callbacks and radio remain shared. Publish only
            # attributes assigned on the validated draft.
            for field, value in vars(draft).items():
                if value is not getattr(self, field):
                    setattr(self, field, value)
            if key_changed:
                self._reset_antireplay_key()
                self.link = mode_control.Endpoint(self)
            elif cancel_link:
                self.link.decoder.cancel()
            self._ar_tx.tx_id = self.tx_id
            if cfg.get("atk_alarm") is False:
                self._ar_rx.clear_alarm()
            if self.dock and not self.dock.ready(self):
                self.dock.confirmed = None
            if rebuild_needed or role_changed:
                self.reset_display()
            elif changed:
                self.display_changed(changed)
            self._on_config_applied(rebuild_needed)
            self.link.service(self)
            return rebuild_needed

    def _edit_config(self, cfg):
        rebuild_needed = False
        range_changed = False
        mode_changed = False
        with self._lock:
            before = shooting.context(self)
            old_local = (self.mode, self.local_fec)
            old_selection = tuple(self.selected_groups)
            rx_before = (self.group, self.ttl_receive, self.mode)
            choices = self._radio_choices()
            destination = shooting.destination(self)
            original = {k: (v["mode"], v["ttl_comp"]) for k, v in self.groups_state.items()}
            if "label" in cfg and cfg["label"]:
                self.label = str(cfg["label"])
            if "firmware_mode" in cfg and cfg["firmware_mode"] is not None:
                new_mode = "original" if str(cfg["firmware_mode"]).lower() == "original" else "patched"
                if new_mode != self.firmware_mode:
                    self.firmware_mode = new_mode
                    rebuild_needed = mode_changed = True
            if "key" in cfg and cfg["key"] is not None:
                new_key = int(cfg["key"]) & 0xFFFF
                if new_key != self.key:
                    self.key = new_key
                    rebuild_needed = True
            if "options" in cfg:
                change = feature_config.edit_options(self._device_info, self.options, cfg["options"])
                self.options = change["saved"]
                old_range = self.head_limit, self.group_limit
                self._build_settings(change["after"])
                if old_range != (self.head_limit, self.group_limit):
                    range_changed = True
                    self._apply_bounds()
                if change["changed"]:
                    rebuild_needed = True
            elif mode_changed and shooting.original_studio_head_bounds(self.device_id) is not None:
                old_range = self.head_limit, self.group_limit
                self._build_manual_ranges(common.normalize_options(self._device_info, self.options))
                if old_range != (self.head_limit, self.group_limit):
                    range_changed = True
                    self._apply_bounds()
            self._edit_radio(choices, cfg)
            if not self.build_caps["standalone_lights"]:
                self.light_requests = {}
            if "shoot_mode" in cfg:
                if cfg["shoot_mode"] not in (self.build_caps["shoot_modes"] or ["ONE"]):
                    raise ValueError("当前版本不支持所选拍摄模式")
                self.shoot_mode = cfg["shoot_mode"]
            for flag in ("single_contact", "three_group_limit", "shifted_groups", "head_ready", "protected"):
                if flag in cfg:
                    if type(cfg[flag]) is not bool:
                        raise ValueError("开关必须为布尔值")
                    setattr(self, flag, cfg[flag])
            if cfg.get("single_contact") is False:
                self._release_contact()
            if cfg.get("single_contact") and "shoot_mode" not in cfg:
                self.shoot_mode = "ONE"
            if "packet_layout" in cfg:
                self.packet_layout = cfg["packet_layout"]
            if "mount" in cfg or "x5_sha256" in cfg:
                self.mount = cfg.get("mount")
                self.x5_sha256 = cfg.get("x5_sha256")
                if self.device_id not in catalog.X5:
                    raise ValueError("当前机型不支持 X5 联动")
            if "selected_groups" in cfg:
                # Restoring the exact saved mask is different from editing a
                # nine-tile picker. Inactive rows cannot retain a live mode.
                self.selected_groups, self.archived_groups = shooting.restore(self, cfg["selected_groups"])
                self.group_draft = None
                for g, entry in self.groups_state.items():
                    if g not in self.selected_groups:
                        entry["mode"] = "OFF"
            if "group" in cfg:
                self.group = protocol.radio.target_label(cfg["group"], allow_all=self.kind == "trigger")
                shooting.check_panel_group(self.device_id, self.group)
            self._sync_lamp_role()
            if "group" in cfg and self._remote_lighting():
                self._load_light(self.group)
            bounds_changed = False
            low, high = self.min_power_tenths, self.max_power_tenths
            if "min_power" in cfg and cfg["min_power"] is not None:
                low = protocol.parse_power(cfg["min_power"])
                bounds_changed = True
            elif "min_power_tenths" in cfg and cfg["min_power_tenths"] is not None:
                low = protocol.clamp_power_tenths(cfg["min_power_tenths"])
                bounds_changed = True
            if "max_power" in cfg and cfg["max_power"] is not None:
                high = protocol.parse_power(cfg["max_power"])
                bounds_changed = True
            elif "max_power_tenths" in cfg and cfg["max_power_tenths"] is not None:
                high = protocol.clamp_power_tenths(cfg["max_power_tenths"])
                bounds_changed = True
            if low > high:
                raise ValueError("最低功率不能大于最高功率")
            if low > 90:
                raise ValueError("最低功率不能设为超频")
            if bounds_changed:
                limit = self.group_limit if self.wireless_mode == "TX" else self.head_limit
                if low < limit[0] or high > limit[1]:
                    raise ValueError("功率范围超过当前构建的可用范围")
                if self.wireless_mode == "TX":
                    self.group_bounds = low, high
                else:
                    self.head_bounds = low, high
                self._apply_bounds()
            if "power" in cfg and cfg["power"] is not None:
                self.power_tenths = _clamp_in_bounds(protocol.parse_power(cfg["power"]), *self.local_bounds())
                if self.kind == "trigger":
                    if self.group in TRIGGER_GROUPS:
                        self.groups_state[self.group]["power_tenths"] = self.power_tenths
                        self.groups_state[self.group]["power"] = protocol.format_power(self.power_tenths)
                    elif self.group == "ALL":
                        for gk in TRIGGER_GROUPS:
                            if self.groups_state[gk]["mode"] != "OFF":
                                self.groups_state[gk]["power_tenths"] = self.power_tenths
                                self.groups_state[gk]["power"] = protocol.format_power(self.power_tenths)
            if "power_tenths" in cfg and cfg["power_tenths"] is not None:
                self.power_tenths = _clamp_in_bounds(cfg["power_tenths"], *self.local_bounds())
                if self.kind == "trigger":
                    if self.group in TRIGGER_GROUPS:
                        self.groups_state[self.group]["power_tenths"] = self.power_tenths
                        self.groups_state[self.group]["power"] = protocol.format_power(self.power_tenths)
                    elif self.group == "ALL":
                        for gk in TRIGGER_GROUPS:
                            if self.groups_state[gk]["mode"] != "OFF":
                                self.groups_state[gk]["power_tenths"] = self.power_tenths
                                self.groups_state[gk]["power"] = protocol.format_power(self.power_tenths)
            if "mode" in cfg and cfg["mode"] is not None:
                m = str(cfg["mode"]).strip().upper()
                if m not in GROUP_MODES:
                    raise ValueError("无效组模式")
                self.mode = m
                if self.kind == "trigger" and self.group in TRIGGER_GROUPS:
                    self.groups_state[self.group]["mode"] = m
            if "local_fec" in cfg:
                if self.device_id not in catalog.DUAL:
                    raise ValueError("当前设备没有机顶测光")
                self.local_fec = shooting.compensation(cfg["local_fec"])
                if old_local[1] != self.local_fec:
                    self.rx_echo = None
            if "sync_mode" in cfg and cfg["sync_mode"] is not None:
                sm = str(cfg["sync_mode"]).strip().upper()
                if sm not in SYNC_MODES:
                    raise ValueError("无效同步方式")
                self.sync_mode = sm
            if "zoom_mm" in cfg and cfg["zoom_mm"] is not None:
                self.zoom_mm = shooting.zoom_stop(cfg["zoom_mm"])
            for name, (low, high) in shooting.MULTI_SETTINGS.items():
                if name in cfg and cfg[name] is not None:
                    setattr(self, name, max(low, min(high, int(cfg[name]))))
            if "groups_state" in cfg:
                if not isinstance(cfg["groups_state"], dict):
                    raise ValueError("分组数据格式无效")
                for g_key, g_val in cfg["groups_state"].items():
                    gk = str(g_key).upper()
                    if gk not in TRIGGER_GROUPS or not isinstance(g_val, dict):
                        raise ValueError("无效分组或设置")
                    if "mode" in g_val and g_val["mode"] not in GROUP_MODES:
                        raise ValueError("无效组模式")
                    if g_val:
                        cur_e = self.groups_state[gk]
                        if g_val.get("mode") in GROUP_MODES:
                            cur_e["mode"] = str(g_val["mode"]).upper()
                        if g_val.get("power") is not None:
                            cur_e["power_tenths"] = protocol.parse_power(g_val["power"])
                        elif g_val.get("power_tenths") is not None:
                            cur_e["power_tenths"] = protocol.clamp_power_tenths(g_val["power_tenths"])
                        if (cur_e["mode"] == "M" and
                                not self.group_bounds[0] <= cur_e["power_tenths"] <= self.group_bounds[1]):
                            raise ValueError("手动功率超过当前可选范围")
                        cur_e["power"] = protocol.format_power(cur_e["power_tenths"])
                        if g_val.get("ttl_comp") is not None:
                            cur_e["ttl_comp"] = shooting.compensation(g_val["ttl_comp"])
                        if g_val.get("zoom") is not None:
                            cur_e["zoom"] = shooting.zoom_stop(g_val["zoom"])
            if "beeper" in cfg and cfg["beeper"] is not None:
                self.beeper = bool(cfg["beeper"])
            if "modeling_lamp" in cfg and cfg["modeling_lamp"] is not None:
                self._set_local_lamp(cfg["modeling_lamp"])
            if "led_dim" in cfg and cfg["led_dim"] is not None:
                self.led_dim = max(0, min(100, int(cfg["led_dim"])))
                if (not self.led_flash_mode or self.device_id in catalog.LOCAL_PULSE) and self.led_dim > 0:
                    self.led_saved_dim = self.led_dim
            if "led_saved_dim" in cfg and cfg["led_saved_dim"] is not None:
                self.led_saved_dim = max(0, min(100, int(cfg["led_saved_dim"])))
            if "led_cct" in cfg and cfg["led_cct"] is not None:
                if not self._lamp_color():
                    raise ValueError("当前角色没有已核对的造型灯调色入口")
                self.led_cct = self._modeling_cct(int(cfg["led_cct"]))
            if "led_flash_mode" in cfg and cfg["led_flash_mode"] is not None:
                want_fm = cfg["led_flash_mode"]
                if type(want_fm) is not bool:
                    raise ValueError("造型灯闪光开关必须为布尔值")
                if want_fm and not (self._remote_lighting() or self._local_flash_mode()):
                    raise ValueError("此灯未提供造型灯闪光模式")
                if want_fm and not self.led_flash_mode and self.led_dim > 0:
                    self.led_saved_dim = self.led_dim
                self.led_flash_mode = want_fm
                if self.led_flash_mode and self.device_id not in catalog.LOCAL_PULSE:
                    self.modeling_lamp = True
            self._save_light("ALL", switch="modeling_lamp" in cfg, mode="led_flash_mode" in cfg,
                             dim="led_dim" in cfg or "led_saved_dim" in cfg, cct="led_cct" in cfg)
            if "muted" in cfg and cfg["muted"] is not None:
                self.muted = bool(cfg["muted"])

            changed = {g for g, row in self.groups_state.items()
                       if (row["mode"], row["ttl_comp"]) != original[g]}
            shooting.validate(self, changed)
            # Compare only after applying the mount and component fields.
            # Pending edits and WZ lens overrides belong to the old radio.
            moved = shooting.destination(self) != destination
            if rebuild_needed or moved or "group" in cfg or "selected_groups" in cfg:
                self.light_draft = None
                self.light_editor = lamp_sequence.Editor()
            if rebuild_needed or moved or rx_before != (self.group, self.ttl_receive, self.mode):
                self.rx_window.clear()
                self.rx_multi.clear()
                self.rx_echo = None
                self.rx_manual_pending = None
                self.restore_after_multi = False
                self.last_measurement = None
            if rebuild_needed or shooting.context(self) != before:
                # Do not carry an unsent request to another controller/channel.
                if moved or (rebuild_needed and not range_changed):
                    self.pending_manual = frozenset()
                self.group_draft = None
                self.meter.clear()
                self.tcm_last = None
            else:
                for g in changed:
                    self.meter.clear(g)
                if self.device_id in catalog.DUAL and old_local != (self.mode, self.local_fec):
                    self.meter.clear(exposure.LOCAL)
                if old_selection != tuple(self.selected_groups) or bounds_changed or "power" in cfg or "power_tenths" in cfg or "groups_state" in cfg:
                    self.meter.cancel()
            self._sync_led_live_dim()
            return rebuild_needed

    def _on_config_applied(self, rebuild_needed: bool) -> None:
        self.refresh_sync()

    def build_tx_burst(self, payload: bytes, kind: str = "short") -> list[dict[str, Any]]:
        """构造引闪器待发送的空中帧列表（抗重放开启时强制纯私有单发，禁用双发泄露）。"""
        self.refresh_sync()
        pub_sync = protocol.encode_public_sync(self.rf_id)
        priv_sync = protocol.encode_private_sync(self.key, self.rf_id)
        if self.is_anti_replay_active():
            return [{
                "sync": priv_sync,
                "payload": payload,
                "burst_tag": "antireplay_frame",
                "uc_source": self.exec_mode,
                "trace": [
                    "AntiReplayTX(strict single): SYNC=0x%04X PKTLEN=12 WHITE=1 OFFSET=%+dkHz TX_ID=%d"
                    % (priv_sync, self.freq_offset_khz(), self.tx_id)
                ],
            }]
        dual = self._allows_legacy_compat()
        # Ordinary X3 keeps its historical KEY-OFF/ID=99 behavior.
        # Keep its existing short-command eligibility even without a copy.
        ordinary_x3 = self.device_id in catalog.X3
        compatible = (ordinary_x3 or self._is_id99_mode()) and self.rf_id == 99
        if self.firmware_mode == "patched" and (self.key_enabled or compatible) and (dual or ordinary_x3):
            if (self.device_id not in catalog.X3_PRO and kind == "short"
                    and len(payload) >= 2 and payload[0] == 0xD5):
                cmd = payload[1]
                lamp_pair = (self.device_id in catalog.X3 and self.options.get("led_mgr")
                             and cmd in (0x88, 0x89))
                if cmd not in (0x09, 0x19, 0x1A, 0x21, 0x29) and not lamp_pair:
                    return [{
                        "sync": pub_sync,
                        "payload": payload,
                        "burst_tag": "single",
                        "uc_source": self.exec_mode,
                        "trace": list(self.last_uc_trace),
                    }]
            frames = [{
                "sync": priv_sync,
                "payload": payload,
                "burst_tag": "key_frame",
                "uc_source": self.exec_mode,
                "trace": (["ModelDualTX(1/2): SYNC=0x%04X (KEY^ID%02d)" % (priv_sync, self.rf_id)]
                          if dual else list(self.last_uc_trace)),
            }]
            if dual:
                frames.append({
                    "sync": pub_sync,
                    "payload": payload,
                    "burst_tag": "compat_public_frame",
                    "uc_source": self.exec_mode,
                    "trace": ["ModelDualTX(2/2): SYNC=0x%04X" % pub_sync],
                })
            return frames
        return [{
            "sync": self.sync_word,
            "payload": payload,
            "burst_tag": "key_frame" if (self.firmware_mode == "patched" and self.key_enabled) else "single",
            "uc_source": self.exec_mode,
            "trace": list(self.last_uc_trace),
        }]

    def _group_selection(self, action, params):
        if (self.device_id not in catalog.IT30 | catalog.V100 or self.wireless_mode != "TX"
                or not self.gr_enabled or self.firmware_mode != "patched"):
            raise ValueError("当前机型或模式没有此选组页")
        if action == "preview_groups":
            self.group_draft = shooting.selection(self, params.get("groups"), params.get("remove_hidden", False))
            return deepcopy(self.group_draft)
        if action == "confirm_groups":
            if self.group_draft is None:
                raise ValueError("请先预览组清单")
            selected = self.group_draft["selected"]
            for g in set(self.selected_groups).symmetric_difference(selected):
                self.groups_state[g]["mode"] = "OFF"
                self.meter.clear(g)
            self.selected_groups = selected
            self.pending_manual = self.pending_manual.intersection(selected)
        self.group_draft = None
        return {"selected": list(self.selected_groups)}

    def perform_action(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Only a deliberate local radio edit can enqueue a mode broadcast."""
        act = str(action or "").strip().lower()
        with self._lock:
            if act in mode_control.ACTIONS:
                return mode_control.commit(self, act, params or {})
            if act in ("reset", "reboot_node", "power_cycle"):
                self.link.decoder.cancel()
            role = self.wireless_mode
            out = self._perform_action(act, params)
            if role != self.wireless_mode or self.standby:
                self.link.decoder.cancel()
                self.mode_link = self.radio_state()["effective"]["mode_link"]
            if act in mode_control.EDITS and self.mode_link:
                if act not in ("toggle_anti_replay", "set_anti_replay") or self.key_enabled:
                    out["tx_burst"].extend(self.link.burst(self))
            self.link.service(self, (params or {}).get("now_ms"))
            return out

    def _perform_action(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """执行设备动作，返回 {"result": {...}, "tx_burst": [...]}。"""
        act = str(action or "").strip().lower()
        p = dict(params or {})
        # Reject a malformed explicit target before editing any local state or
        # emitting the first frame of a compound action. Numeric group 0 is valid.
        if "group" in p:
            p["group"] = protocol.radio.target_label(p["group"])
            if act in ("set_power", "touch_cycle_mode"):
                shooting.check_panel_group(self.device_id, p["group"])
        self._check_radio_action(act, p)
        tx_burst: list[dict[str, Any]] = []
        result: dict[str, Any] = {"action": act}
        all_step_blocked = False

        with self._lock:
            if self.standby and act != "power_cycle" and act not in self.supported_actions():
                raise ValueError("灯体处于待机状态，请先唤醒")
            if act in ("set_group_mode", "set_group_power", "set_group_ev", "all_power_step", "sync_all_groups"):
                if self.wireless_mode != "TX":
                    raise ValueError("需要无线主控模式")
            if act in ("led_control", "toggle_led_flash_mode"):
                if act not in self.supported_actions():
                    raise ValueError("当前设备或模式不支持此造型灯操作")
                if p.get("flash_mode") is not None and not (self._remote_lighting() or self._local_flash_mode()):
                    raise ValueError("此灯未提供造型灯闪光模式")
                if p.get("cct") is not None and not self._lamp_color():
                    raise ValueError("当前角色没有已核对的造型灯调色入口")
            if act in x5.ACTIONS:
                if not self.dock:
                    raise ValueError("当前设备不支持 X5")
                outcome = self.dock.perform(self, act, p)
                self.last_event = {"kind": "action", "action": act, "result": outcome["result"]}
                return outcome
            if act in x5.STANDBY:
                result.update(x5.standby(self, act, p))
            elif act == "usb_report":
                response, tx_burst = usb.dispatch(self, p)
                result.update(response)
            elif act == "channel_scan":
                result.update(channel_scan.replay(self, p))
            elif act == "battery_sample":
                result.update(self.battery.sample(self, p))
            elif act in manual_banks.ACTIONS:
                result.update(manual_banks.edit(self, act, p))
            elif act in lamp_sequence.HEAD + lamp_sequence.STEPS:
                tx_burst = self.light_editor.edit(self, act, p)
                if act in lamp_sequence.HEAD:
                    self.light_editor.stop()
                result.update(head_preview=deepcopy(self.light_editor.head),
                              program=self.light_editor.snapshot(), frames_emitted=len(tx_burst))
            elif act in modeling.ACTIONS:
                tx_burst = modeling.edit(self, act, p)
                result.update(preview=deepcopy(self.light_draft), frames_emitted=len(tx_burst))
            elif act in ("preview_groups", "confirm_groups", "cancel_groups"):
                result.update(self._group_selection(act, p))
                if act == "confirm_groups":
                    self.light_draft = None
            elif act == "receive_preparation":
                selected = shooting.receive(self, p.get("frames"))
                result["measurement"] = list(selected) if selected else None
            elif act in shooting.EXPOSURE_ACTIONS:
                outcome = shooting.dispatch(self, act, p)
                if "ignored" in outcome["result"]:
                    return outcome
                result, tx_burst = outcome["result"], outcome["tx_burst"]
            elif act in ("toggle_key", "long_press_wheel", "touch_key_mode"):
                if self.firmware_mode == "original":
                    result["changed"] = False
                    result["note"] = "原版固件不含私有密钥开关"
                else:
                    want = (not self.key_enabled) if "enabled" not in p else bool(p["enabled"])
                    prev = self.key_enabled
                    self.configure({"key_enabled": want})
                    result["changed"] = (prev != self.key_enabled)
                    result["key_enabled"] = self.key_enabled
                    result["sync_hex"] = "0x%04X" % self.sync_word
                    sends_beep = self.build_caps["radio"].get("key_beep", False)
                    if sends_beep and not prev and self.key_enabled:
                        priv_sync = protocol.encode_private_sync(self.key, self.rf_id)
                        beep_payload = protocol.encode_short_frame(protocol.CMD_KEY_BEEP, length=2)
                        tx_burst = [{
                            "sync": priv_sync,
                            "payload": beep_payload,
                            "burst_tag": "key_beep_hint",
                            "uc_source": self.exec_mode,
                            "trace": ["ModelKeyOnBeep: SYNC=0x%04X -> [D5 00]" % priv_sync],
                        }]
                        self.tx_count += 1
                        result["beep_frame_sent"] = True
            elif act in ("toggle_anti_replay", "set_anti_replay"):
                if self.firmware_mode == "original":
                    result["changed"] = False
                    result["anti_replay"] = False
                    result["note"] = "原版固件不含 3 层抗重放保护"
                else:
                    if "enabled" in p:
                        want_ar = bool(p["enabled"])
                    elif "anti_replay" in p:
                        want_ar = bool(p["anti_replay"])
                    else:
                        want_ar = not self.anti_replay
                    prev_ar = self.anti_replay
                    self.configure({"anti_replay": want_ar})
                    result.update({
                        "changed": prev_ar != self.anti_replay,
                        "anti_replay": self.anti_replay,
                        "anti_replay_active": self.is_anti_replay_active(),
                        "tx_id": self.tx_id,
                        "freq_offset_khz": self.freq_offset_khz(),
                        "ar_ctr": self.ar_ctr,
                    })
            elif act == "set_tx_id":
                self.configure({"tx_id": p.get("tx_id", p.get("slot", (self.tx_id + 1) & 3))})
                result.update({"tx_id": self.tx_id, "ar_ctr": self.ar_ctr})
            elif act == "clear_atk_alarm":
                self._ar_rx.clear_alarm()
                result.update({"atk_alarm": self.atk_alarm, "atk_count": self.atk_count})
            elif act in ("reboot_node", "power_cycle"):
                self.light_draft = None
                self.light_editor = lamp_sequence.Editor()
                self.battery = battery.Indicator()
                self.panel_module_connected = False
                if self.profile["identity"]["matched"]:
                    record = self._radio_choices().record(self.profile["identity"])
                    self._edit_radio(self._radio_defaults(), {"radio_record": record})
                    self.refresh_sync()
                self.meter.clear()
                self.rx_window.clear()
                self.rx_multi.clear()
                self.rx_echo = None
                self.rx_manual_pending = None
                # Receivers stay powered. Keep the outstanding group refresh
                # until the next ordinary shot, but discard the input latch.
                self._release_contact()
                self.last_measurement = None
                self.pending_manual = frozenset()
                self.group_draft = None
                self.tcm_last = None
                # Both endpoints restart on dual-role cameras, even when
                # the user parked the flash in RX before power-off.
                if self.build_caps["transmitter"] and "B02" in self.build_caps["controls"]:
                    self._ar_tx.reboot()
                if self.build_caps["receiver"]:
                    self._ar_rx.reboot()
                result.update({
                    "rebooted": True,
                    "ar_epoch": self.ar_epoch,
                    "ar_ctr": self.ar_ctr,
                    "ar_last_ctrs": list(self._ar_rx.last_ctr),
                    "atk_alarm": self.atk_alarm,
                })
            elif act == "advance_ar_counter":
                steps = max(1, min(100_000, int(p.get("steps", p.get("delta", 4200)))))
                for _ in range(steps):
                    self._ar_tx.seq += 1
                    if self._ar_tx.seq >= (1 << antireplay.EPOCH_SHIFT):
                        self._ar_tx.seq = 0
                        self._ar_tx.epoch = (self._ar_tx.epoch + 1) & 0x3FFFF
                        self._ar_tx.flash_writes += 1
                result.update({
                    "steps": steps,
                    "ar_epoch": self.ar_epoch,
                    "ar_ctr": self.ar_ctr,
                    "ar_flash_writes": self._ar_tx.flash_writes,
                })
            elif act in ("toggle_radio_mode", "set_radio_mode"):
                if self.kind == "trigger":
                    self.wireless_mode = "TX"
                    self.radio_mode = "tx"
                elif not self.is_speedlite:
                    self.wireless_mode = "RX"
                    self.radio_mode = "rx"
                else:
                    req_raw = p.get("wireless_mode") if p.get("wireless_mode") is not None else p.get("radio_mode")
                    if req_raw is not None and str(req_raw).strip() != "":
                        self._set_speedlite_wireless_mode(req_raw)
                    else:
                        self._set_speedlite_wireless_mode("ONCAM" if self.wireless_mode == "RX" else "RX")
                result.update({
                    "radio_mode": self.radio_mode,
                    "wireless_mode": self.wireless_mode,
                    "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                    "wireless_mode_choices": list(self.wireless_mode_choices()),
                    "hide_optical": self.hide_optical,
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                    "min_power": protocol.format_power(self.min_power_tenths),
                    "max_power": protocol.format_power(self.max_power_tenths),
                })
            elif act in ("cycle_wireless_mode", "cycle_sync_mode"):
                choices = self.wireless_mode_choices()
                if self.is_speedlite and choices:
                    req_raw = p.get("wireless_mode") if p.get("wireless_mode") is not None else p.get("mode")
                    if req_raw is not None and str(req_raw).strip() != "":
                        self._set_speedlite_wireless_mode(req_raw)
                    elif self.device_id in catalog.RADIO_ONLY_CYCLE:
                        # Native F/O keys also advance an injected optical state to TX.
                        next_role = {"TX": "RX", "RX": "ONCAM"}.get(self.wireless_mode, "TX")
                        self._set_speedlite_wireless_mode(next_role)
                    else:
                        cur_idx = choices.index(self.wireless_mode) if self.wireless_mode in choices else -1
                        self._set_speedlite_wireless_mode(choices[(cur_idx + 1) % len(choices)])
                result.update({
                    "radio_mode": self.radio_mode,
                    "wireless_mode": self.wireless_mode,
                    "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                    "wireless_mode_choices": list(self.wireless_mode_choices()),
                    "hide_optical": self.hide_optical,
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                })
            elif act in ("toggle_hide_optical", "set_hide_optical"):
                if act not in self.supported_actions():
                    raise ValueError("当前版本未提供屏蔽光控开关")
                value = p.get("enabled", p.get("hide_optical", not self.hide_optical))
                if type(value) is not bool or ("hide_optical" in p and p["hide_optical"] is not value):
                    raise ValueError("光控开关必须使用一致的布尔值")
                self.configure({"hide_optical": value})
                result.update({
                    "hide_optical": self.hide_optical,
                    "radio_mode": self.radio_mode,
                    "wireless_mode": self.wireless_mode,
                    "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                    "wireless_mode_choices": list(self.wireless_mode_choices()),
                })
            elif act == "touch_cycle_mode":
                if self.single_contact:
                    raise ValueError("单触点仅支持手动触发")
                modes = ("M", "TTL", "MULTI")
                req_mode = str(p.get("mode") or "").strip().upper()
                if "mode" in p and req_mode not in modes:
                    raise ValueError("无效闪光模式")
                if req_mode in modes:
                    self.mode = req_mode
                else:
                    idx = modes.index(self.mode) if self.mode in modes else 0
                    self.mode = modes[(idx + 1) % len(modes)]
                result["mode"] = self.mode
                if self.kind == "trigger":
                    target_grp = str(p.get("group") or "ALL").upper()
                    payload = protocol.encode_mode_frame(target_grp, self.mode)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
            elif act == "toggle_led_flash_mode":
                target_grp = str(p.get("group") or ("ALL" if self.kind == "trigger" else self.group)).upper()
                if "enabled" in p and type(p["enabled"]) is not bool:
                    raise ValueError("enabled 必须为布尔值")
                self._load_light(target_grp)
                want_fm = (not self.led_flash_mode) if "enabled" not in p else bool(p["enabled"])
                fm_burst, emitted_hex = self._apply_led_flash_mode(want_fm, target_grp)
                self._save_light(target_grp, mode=True)
                tx_burst.extend(fm_burst)
                if tx_burst:
                    self.tx_count += len(tx_burst)
                result.update({
                    "group": target_grp,
                    "modeling_lamp": self.modeling_lamp,
                    "led_dim": self.led_dim,
                    "led_cct": self.led_cct,
                    "led_flash_mode": self.led_flash_mode,
                    "led_saved_dim": self.led_saved_dim,
                    "led_live_dim": self.led_live_dim,
                    "led_pulse_count": self.led_pulse_count,
                    "led_pulse_ts": self.led_pulse_ts,
                    "led_pulse_ms": self.led_pulse_ms,
                    "led_pulse_ticks": self.led_pulse_ticks,
                    "payloads_hex": emitted_hex,
                    "frames_emitted": len(tx_burst),
                })
            elif act == "led_control":
                if self.wireless_mode != "TX" and self.device_id in modeling.STATE_ONLY | modeling.QUIET:
                    raise ValueError("当前灯头没有已核对的本机常亮灯入口")
                # A single request can change several fields and emit several
                # frames. Validate all its inputs before touching the first one.
                if "flash_cct" in p:
                    raise ValueError("闪光色温请使用独立常亮灯管理")
                for field in ("global_on", "on", "flash_mode"):
                    if p.get(field) is not None and type(p[field]) is not bool:
                        raise ValueError(f"{field} 必须为布尔值")
                for field in ("dim", "cct"):
                    value = p.get(field)
                    if value is not None:
                        if type(value) not in (int, str):
                            raise ValueError(f"{field} 必须为整数")
                        p[field] = int(value)
                target_grp = str(p.get("group") or ("ALL" if self.kind == "trigger" else self.group)).upper()
                self._load_light(target_grp)
                emitted_hex: list[str] = []
                any_cmd = False
                # A D1 brightness edit can enable a dark head. If this
                # request also switches it off, send that switch last.
                final_off = ((p.get("dim") is not None or p.get("flash_mode") is not None)
                             and (p.get("on") is False or (p.get("on") is None and p.get("global_on") is False)))
                if "global_on" in p and p["global_on"] is not None:
                    any_cmd = True
                    self.modeling_lamp = bool(p["global_on"])
                    self._save_light("ALL", switch=True)
                    if self._remote_lighting():
                        cmd = protocol.CMD_MODEL_ON if self.modeling_lamp else protocol.CMD_MODEL_OFF
                        payload = protocol.encode_short_frame(cmd)
                        tx_burst.extend(self._build_tagged_tx_burst(payload, kind="short"))
                        emitted_hex.append(payload.hex().upper())
                if "on" in p and p["on"] is not None:
                    any_cmd = True
                    self.modeling_lamp = bool(p["on"])
                    if self._remote_lighting() and not final_off:
                        payload = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_SWITCH, 1 if self.modeling_lamp else 0)
                        tx_burst.extend(self._build_tagged_tx_burst(payload, kind="prop"))
                        emitted_hex.append(payload.hex().upper())
                if "dim" in p and p["dim"] is not None:
                    any_cmd = True
                    low, high = modeling.DIM_RANGES["direct"]
                    levels = self._edit_light_level(target_grp, max(low, min(high, p["dim"])))
                    # Leaving flash mode below already sends D6 and the saved D1.
                    if p.get("flash_mode") is not False:
                        for group, level in levels.items():
                            p_mode = protocol.encode_prop_frame(group, protocol.PROP_LED_MODE, 0)
                            tx_burst.extend(self._build_tagged_tx_burst(p_mode, kind="prop"))
                            emitted_hex.append(p_mode.hex().upper())
                            p_dim = protocol.encode_prop_frame(group, protocol.PROP_LED_DIM, level)
                            tx_burst.extend(self._build_tagged_tx_burst(p_dim, kind="prop"))
                            emitted_hex.append(p_dim.hex().upper())
                if "cct" in p and p["cct"] is not None:
                    any_cmd = True
                    self.led_cct = self._modeling_cct(p["cct"])
                    cct_code = round(self.led_cct / 100)
                    if self._remote_lighting():
                        p_cct = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_CCT, cct_code)
                        tx_burst.extend(self._build_tagged_tx_burst(p_cct, kind="prop"))
                        emitted_hex.append(p_cct.hex().upper())
                if "flash_mode" in p and p["flash_mode"] is not None:
                    any_cmd = True
                    fm_burst, fm_hex = self._apply_led_flash_mode(bool(p["flash_mode"]), target_grp)
                    tx_burst.extend(fm_burst)
                    emitted_hex.extend(fm_hex)
                if final_off:
                    self.modeling_lamp = False
                    if self._remote_lighting():
                        payload = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_SWITCH, 0)
                        tx_burst.extend(self._build_tagged_tx_burst(payload, kind="prop"))
                        emitted_hex.append(payload.hex().upper())
                if not any_cmd:
                    self.modeling_lamp = not self.modeling_lamp
                    if self._remote_lighting():
                        payload = protocol.encode_prop_frame(target_grp, protocol.PROP_LED_SWITCH, 1 if self.modeling_lamp else 0)
                        tx_burst.extend(self._build_tagged_tx_burst(payload, kind="prop"))
                        emitted_hex.append(payload.hex().upper())
                self._save_light(target_grp, switch=not any_cmd or p.get("on") is not None,
                                 mode=p.get("flash_mode") is not None, cct=p.get("cct") is not None)
                self._sync_led_live_dim()
                if tx_burst:
                    self.tx_count += len(tx_burst)
                result.update({
                    "group": target_grp,
                    "modeling_lamp": self.modeling_lamp,
                    "led_dim": self.led_dim,
                    "led_cct": self.led_cct,
                    "led_flash_mode": self.led_flash_mode,
                    "led_saved_dim": self.led_saved_dim,
                    "led_live_dim": self.led_live_dim,
                    "led_pulse_count": self.led_pulse_count,
                    "led_pulse_ts": self.led_pulse_ts,
                    "led_pulse_ms": self.led_pulse_ms,
                    "led_pulse_ticks": self.led_pulse_ticks,
                    "payloads_hex": emitted_hex,
                    "frames_emitted": len(tx_burst),
                })
            elif act == "set_power":
                step_val = p.get("power", p.get("value", self.power_tenths))
                self.power_tenths = _clamp_in_bounds(protocol.parse_power(step_val), *self.local_bounds())
                target_grp = str(p.get("group") or ("ALL" if self.kind == "trigger" else self.group)).strip().upper()
                result["power"] = protocol.format_power(self.power_tenths)
                result["power_tenths"] = self.power_tenths
                if self.kind == "trigger":
                    if target_grp in TRIGGER_GROUPS:
                        if self.groups_state[target_grp].get("mode") == "OFF":
                            self.groups_state[target_grp]["mode"] = "M"
                            tx_burst.extend(self.build_tx_burst(protocol.encode_mode_frame(target_grp, "M"), kind="prop"))
                        self.groups_state[target_grp]["power_tenths"] = self.power_tenths
                        self.groups_state[target_grp]["power"] = result["power"]
                    elif target_grp == "ALL":
                        for gk in TRIGGER_GROUPS:
                            if self.groups_state[gk]["mode"] != "OFF":
                                self.groups_state[gk]["power_tenths"] = self.power_tenths
                                self.groups_state[gk]["power"] = result["power"]
                    payload = protocol.encode_power_frame(target_grp, self.power_tenths)
                    tx_burst.extend(self.build_tx_burst(payload, kind="prop"))
                    self.tx_count += len(tx_burst)
                    result["group"] = target_grp
                    result["payload_hex"] = payload.hex().upper()
                    result["groups_state"] = self._export_groups_state()
            elif act == "set_power_bounds":
                fields = ("min_power", "min_power_tenths", "max_power", "max_power_tenths")
                self.configure({k: p[k] for k in fields if k in p})
                result.update({
                    "min_power_tenths": self.min_power_tenths,
                    "min_power": protocol.format_power(self.min_power_tenths),
                    "max_power_tenths": self.max_power_tenths,
                    "max_power": protocol.format_power(self.max_power_tenths),
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                    "groups_state": self._export_groups_state(),
                })
            elif act in ("power_up", "power_down"):
                delta = abs(int(p.get("step", 1))) * (1 if act == "power_up" else -1)
                current = self.power_tenths
                if self.kind == "trigger" and self.group in TRIGGER_GROUPS:
                    current = self.groups_state[self.group]["power_tenths"]
                self.power_tenths = _step_power_tenths(current, delta, *self.local_bounds())
                if self.kind == "trigger":
                    # Dial edits have no immediate burst. ONE must carry
                    # changed manual rows exactly once on the next shutter.
                    for g in shooting.sync_groups(self):
                        row = self.groups_state[g]
                        if self.group not in (g, "ALL") or row["mode"] != "M":
                            continue
                        if row["power_tenths"] != self.power_tenths:
                            self.pending_manual |= {g}
                            row.update(power_tenths=self.power_tenths, power=protocol.format_power(self.power_tenths))
                result["power"] = protocol.format_power(self.power_tenths)
                result["power_tenths"] = self.power_tenths
            elif act == "set_group_mode":
                grp = str(p.get("group") or "A").strip().upper()
                if grp not in TRIGGER_GROUPS:
                    raise ValueError("无效组地址")
                entry = self.groups_state[grp]
                req_m = str(p.get("mode") or "").strip().upper()
                if "mode" in p and req_m not in GROUP_MODES:
                    raise ValueError("无效组模式")
                if req_m in GROUP_MODES:
                    next_m = req_m
                else:
                    cur_m = str(entry.get("mode") or "M").upper()
                    idx = GROUP_MODES.index(cur_m) if cur_m in GROUP_MODES else 0
                    next_m = GROUP_MODES[(idx + 1) % len(GROUP_MODES)]
                if next_m == "M" and not self.min_power_tenths <= entry["power_tenths"] <= self.max_power_tenths:
                    raise ValueError("请先选择范围内的手动功率")
                if grp not in shooting.sync_groups(self):
                    raise ValueError("分组超出当前主控范围")
                if next_m == "TTL":
                    shooting.require_ttl(self, grp)
                if next_m == "MULTI" and self.single_contact:
                    raise ValueError("单触点模式不能使用频闪")
                previous_mode = entry["mode"]
                if next_m != previous_mode:
                    self.meter.clear(grp)
                entry["mode"] = next_m
                if self.kind == "trigger" and self.group == grp and next_m in ("M", "TTL", "MULTI"):
                    self._sync_active_trigger_mirror()
                payload = protocol.encode_mode_frame(grp, next_m)
                tx_burst = self.build_tx_burst(payload, kind="prop")
                if next_m == "M" and previous_mode != "M":
                    # An OFF receiver waits for a fresh M level from the
                    # owner of B1. ONE does not resend the entire group bank.
                    level = protocol.encode_power_frame(grp, entry["power_tenths"])
                    tx_burst.extend(self.build_tx_burst(level, kind="prop"))
                if next_m != previous_mode:
                    self.pending_manual -= {grp}
                self.tx_count += len(tx_burst)
                result["payload_hex"] = payload.hex().upper()
                result.update({
                    "group": grp,
                    "mode": next_m,
                    "groups_state": self._export_groups_state(),
                })
            elif act == "set_group_power":
                grp = str(p.get("group") or (self.group if self.group in TRIGGER_GROUPS else "A")).strip().upper()
                if grp not in TRIGGER_GROUPS:
                    raise ValueError("无效组地址")
                if grp not in shooting.sync_groups(self):
                    raise ValueError("分组超出当前主控范围")
                entry = dict(self.groups_state[grp])
                previous_mode = entry["mode"]
                cur_t = int(entry.get("power_tenths", self.power_tenths))
                has_ttl_delta = ("ttl_delta" in p and p["ttl_delta"] is not None)
                if has_ttl_delta:
                    shooting.require_ttl(self, grp)
                if p.get("power") is not None:
                    requested = protocol.parse_power(p["power"])
                    if not self.min_power_tenths <= requested <= self.max_power_tenths:
                        raise ValueError("手动功率超过当前可选范围")
                if entry.get("mode") == "OFF":
                    entry["mode"] = "TTL" if (has_ttl_delta and p.get("power") is None and p.get("delta") is None and p.get("step") is None) else "M"
                if has_ttl_delta:
                    comp = float(entry.get("ttl_comp", 0.0)) + float(p["ttl_delta"])
                    entry["ttl_comp"] = shooting.compensation(comp)
                if "power" in p and p["power"] is not None:
                    new_t = _clamp_in_bounds(protocol.parse_power(p["power"]), self.min_power_tenths, self.max_power_tenths)
                elif "delta" in p and p["delta"] is not None:
                    new_t = _step_power_tenths(cur_t, int(p["delta"]), self.min_power_tenths, self.max_power_tenths)
                elif "step" in p and p["step"] is not None:
                    new_t = _step_power_tenths(cur_t, int(p["step"]), self.min_power_tenths, self.max_power_tenths)
                else:
                    new_t = _clamp_in_bounds(cur_t, self.min_power_tenths, self.max_power_tenths)
                if entry != self.groups_state[grp] or new_t != cur_t:
                    self.meter.clear(grp)
                self.groups_state[grp] = entry
                entry["power_tenths"] = new_t
                entry["power"] = protocol.format_power(new_t)
                if self.kind == "trigger" and self.group in (grp,"ALL"):
                    self.power_tenths = new_t
                packets = []
                if has_ttl_delta and entry["mode"] == "TTL" and all(p.get(k) is None for k in ("power", "delta", "step")):
                    packets = shooting.fec_payloads(self, grp, idle=True)
                else:
                    packets = [protocol.encode_power_frame(grp, new_t)]
                if previous_mode == "OFF" and not any(pkt[2] == protocol.PROP_MODE for pkt in packets):
                    packets.insert(0, protocol.encode_mode_frame(grp, entry["mode"]))
                self.pending_manual -= {grp}
                for payload in packets:
                    tx_burst.extend(self.build_tx_burst(payload, kind="prop"))
                    result["payload_hex"] = payload.hex().upper()
                self.tx_count += len(tx_burst)
                result.update({
                    "group": grp,
                    "mode": entry["mode"],
                    "power": entry["power"],
                    "power_tenths": new_t,
                    "ttl_comp": entry["ttl_comp"],
                    "groups_state": self._export_groups_state(),
                })
            elif act == "set_group_ev":
                grp = str(p.get("group") or (self.group if self.group in TRIGGER_GROUPS else "A")).strip().upper()
                if grp not in TRIGGER_GROUPS:
                    raise ValueError("无效组地址")
                shooting.require_ttl(self, grp)
                entry = self.groups_state[grp]
                if "ttl_comp" in p and p["ttl_comp"] is not None:
                    comp = float(p["ttl_comp"])
                elif "ev" in p and p["ev"] is not None:
                    comp = float(p["ev"])
                elif "value" in p and p["value"] is not None:
                    comp = float(p["value"])
                else:
                    d_ev = float(p.get("delta", p.get("ttl_delta", p.get("step", 0.3))))
                    comp = float(entry.get("ttl_comp", 0.0)) + d_ev
                new_comp = shooting.compensation(comp)
                was_off = entry["mode"] == "OFF"
                if entry["mode"] == "OFF" or entry["ttl_comp"] != new_comp:
                    self.meter.clear(grp)
                if entry["mode"] == "OFF":
                    entry["mode"] = "TTL"
                entry["ttl_comp"] = new_comp
                if self.kind == "trigger" and self.group in (grp,"ALL"):
                    self.ttl_comp = entry["ttl_comp"]
                packets = shooting.fec_payloads(self, grp, idle=True)
                if was_off and not any(pkt[2] == protocol.PROP_MODE for pkt in packets):
                    packets.insert(0, protocol.encode_mode_frame(grp, "TTL"))
                for payload in packets:
                    tx_burst.extend(self.build_tx_burst(payload, kind="prop"))
                    result["payload_hex"] = payload.hex().upper()
                self.tx_count += len(tx_burst)
                result.update({
                    "group": grp,
                    "mode": entry["mode"],
                    "ttl_comp": entry["ttl_comp"],
                    "groups_state": self._export_groups_state(),
                })
            elif act == "all_power_step":
                delta = int(p.get("delta", p.get("step", 3)))
                if delta == 0:
                    delta = 3
                emitted_hex: list[str] = []
                updated_groups: list[str] = []
                groups = shooting.sync_groups(self)
                all_step_blocked = shooting.ordinary_all_step_blocked(self, groups, delta)
                if all_step_blocked:
                    groups = ()
                for gk in groups:
                    entry = self.groups_state[gk]
                    if entry.get("mode") == "OFF":
                        continue
                    if entry.get("mode") == "TTL":
                        self.meter.clear(gk)
                        comp = float(entry.get("ttl_comp", 0.0)) + delta / 10
                        entry["ttl_comp"] = shooting.compensation(comp)
                        packets = shooting.fec_payloads(self, gk, idle=True)
                    else:
                        new_t = _step_power_tenths(entry["power_tenths"], delta,
                                                   self.min_power_tenths, self.max_power_tenths)
                        entry["power_tenths"] = new_t
                        entry["power"] = protocol.format_power(new_t)
                        packets = [protocol.encode_power_frame(gk, new_t)]
                    updated_groups.append(gk)
                    self.pending_manual -= {gk}
                    for payload in packets:
                        tx_burst.extend(self.build_tx_burst(payload, kind="prop"))
                        emitted_hex.append(payload.hex().upper())
                if self.kind == "trigger" and updated_groups:
                    active = self.group if self.group in TRIGGER_GROUPS else updated_groups[0]
                    self.power_tenths = self.groups_state[active]["power_tenths"]
                if tx_burst:
                    self.tx_count += len(tx_burst)
                result.update({
                    "delta": delta,
                    "updated_groups": updated_groups,
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                    "payloads_hex": emitted_hex,
                    "groups_state": self._export_groups_state(),
                })
            elif act == "set_sync_mode":
                previous = self.sync_mode
                req_sm = str(p.get("sync_mode") or "").strip().upper()
                if "sync_mode" in p and req_sm not in SYNC_MODES:
                    raise ValueError("无效同步方式")
                if req_sm in SYNC_MODES:
                    self.sync_mode = req_sm
                else:
                    idx_s = SYNC_MODES.index(self.sync_mode) if self.sync_mode in SYNC_MODES else 0
                    self.sync_mode = SYNC_MODES[(idx_s + 1) % len(SYNC_MODES)]
                if self.single_contact and self.sync_mode == "HSS":
                    self.sync_mode = previous
                    raise ValueError("单触点模式不能使用高速同步")
                if self.sync_mode != previous:
                    self.meter.clear()
                    self.tcm_last = None
                if self.kind == "trigger":
                    sm_code = SYNC_MODES.index(self.sync_mode)
                    payload = protocol.encode_prop_frame("ALL", 0xC2, sm_code)
                    tx_burst = self.build_tx_burst(payload, kind="prop")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
                result["sync_mode"] = self.sync_mode
            elif act == "set_zoom":
                value, frames = shooting.zoom_edit(self, p)
                for payload in frames:
                    tx_burst.extend(self.build_tx_burst(payload, kind="prop"))
                self.tx_count += len(tx_burst)
                if len(frames) == 1:
                    result["payload_hex"] = frames[0].hex().upper()
                result.update(zoom_mm=value, groups_state=self._export_groups_state(),
                              frames=[raw.hex().upper() for raw in frames])
            elif act == "set_multi_params":
                self.configure({"multi_times": p.get("times"), "multi_hz": p.get("hz")})
                result.update({"multi_times": self.multi_times, "multi_hz": self.multi_hz})
            elif act == "sync_all_groups":
                include_off = bool(p.get("include_off") or p.get("all_16"))
                synced = shooting.sync_groups(self, include_off=include_off)
                payloads = shooting.group_payloads(self, synced, idle=True)
                for frame in payloads:
                    tx_burst.extend(self.build_tx_burst(frame, kind="prop"))
                self.pending_manual -= set(synced)
                if tx_burst:
                    self.tx_count += len(tx_burst)
                result.update({
                    "synced_groups": synced,
                    "payloads_hex": [frame.hex().upper() for frame in payloads],
                    "groups_state": self._export_groups_state(),
                })
            elif act == "cycle_modeling_step":
                if self.device_id not in modeling.LOCAL_STEP:
                    raise ValueError("此设备没有三档造型灯按键")
                self._local_lamp_step = ((self._local_lamp_step or 0) + 1) % 4
                if self._local_lamp_step:
                    self._retained_lamp_level = self._local_lamp_step
                self.modeling_lamp = bool(self._local_lamp_step)
                if not self.modeling_lamp and self.led_flash_mode:
                    self._apply_led_flash_mode(False, self.group)
                self._sync_led_live_dim()
                result.update(modeling_lamp=self.modeling_lamp, led_target_slot=self._local_lamp_step)
            elif act == "module_lamp" or (act == "toggle_modeling" and panel_lights.available(self)):
                response, tx_burst = panel_lights.dispatch(self, act, p)
                result.update(response)
            elif act == "toggle_modeling":
                if act not in self.supported_actions():
                    raise ValueError("当前角色没有已核对的造型灯开关")
                self._set_local_lamp(p.get("enabled", not self.modeling_lamp))
                if not self.modeling_lamp and self.device_id in catalog.STUDIO_KEY and self.led_flash_mode:
                    self._apply_led_flash_mode(False, self.group)
                self._save_light("ALL", switch=True)
                self._sync_led_live_dim()
                result["modeling_lamp"] = self.modeling_lamp
                result["led_live_dim"] = self.led_live_dim
                if self._remote_lighting():
                    cmd = protocol.CMD_MODEL_ON if self.modeling_lamp else protocol.CMD_MODEL_OFF
                    payload = protocol.encode_short_frame(cmd)
                    tx_burst = self.build_tx_burst(payload, kind="short")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
            elif act == "toggle_beeper":
                self.beeper = not self.beeper if "enabled" not in p else bool(p["enabled"])
                result["beeper"] = self.beeper
                if self.kind == "trigger":
                    cmd = protocol.CMD_BEEP_ON if self.beeper else protocol.CMD_BEEP_OFF
                    payload = protocol.encode_short_frame(cmd)
                    tx_burst = self.build_tx_burst(payload, kind="short")
                    self.tx_count += len(tx_burst)
                    result["payload_hex"] = payload.hex().upper()
            elif act == "send_raw":
                raw_hex = str(p.get("hex") or p.get("payload") or "D5090000").replace(" ", "")
                payload = bytes.fromhex(raw_hex)
                kind = "prop" if (payload and payload[0] == 0xA9) else "short"
                # Raw injection explicitly bypasses the native panel filter.
                # Keep it distinguishable from captured firmware output.
                tx_burst = BaseSimNode.build_tx_burst(self, payload, kind=kind)
                for packet in tx_burst:
                    packet.update(uc_source="raw_injection", trace=["Studio raw injection"])
                self.tx_count += len(tx_burst)
                result["payload_hex"] = payload.hex().upper()
            elif act == "reset":
                self.manual_scenes.clear()
                self.light_draft = None
                self.panel_module_connected = False
                self.light_requests = {}
                self.light_editor = lamp_sequence.Editor()
                self.battery = battery.Indicator()
                self.meter.clear()
                self.rx_window.clear()
                self.rx_multi.clear()
                self.rx_echo = None
                self.rx_manual_pending = None
                self.restore_after_multi = False
                self.last_measurement = None
                self.tcm_last = None
                self._install_radio(self._radio_defaults())
                self._sync_lamp_role()
                self._ar_tx.tx_id = self.tx_id
                self.shoot_mode = "ONE"
                self.local_fec = self.ttl_comp = 0.0
                self.single_contact = False
                self.contact_down = False
                self.pending_manual = frozenset()
                self.group_draft = None
                self.flash_count = 0
                self.beep_count = 0
                self.tx_count = 0
                self.rx_count = 0
                self.led_pulse_count = 0
                self.led_pulse_ts = 0
                self.led_last_restore_dim = None if self.device_id in modeling.LOCAL_STEP else 0
                self.led_last_restore_slot = None
                self._sync_led_live_dim()
                self.last_event = None
                self.refresh_sync()
                result["reset"] = True
            else:
                raise ValueError("不支持的动作: %s" % act)

            if act not in lamp_sequence.STEPS and act != "battery_sample":
                self.light_editor.stop()
            if act in ("power_cycle", "reboot_node", "reset") and self.device_id in catalog.LOCAL_PULSE:
                if self.led_flash_mode:
                    self.led_flash_mode = False
                    self.led_dim = self.led_saved_dim
                    self._sync_led_live_dim()
            if self.dock:
                if act in ("power_cycle", "reboot_node", "reset"):
                    self.standby = False
                    self.dock.reset()
                elif not self.dock.ready(self):
                    self.dock.confirmed = None
            if not all_step_blocked and act in ("set_group_power", "set_power", "power_up", "power_down",
                                                "all_power_step", "set_multi_params"):
                self.meter.cancel()
            self.last_event = {
                "ts": round(time.time() * 1000),
                "kind": "action",
                "action": act,
                "result": result,
            }
            return {"result": result, "tx_burst": tx_burst}

    def _apply_rx_frame_state(self, frame: dict[str, Any]) -> dict[str, Any]:
        """按Godox协议语义把收到的帧应用到闪光灯/接收器状态，返回 {effect, reason, detail}。"""
        dec = frame["decoded"]
        raw = bytes.fromhex(frame["payload_hex"])
        if mode_link.fragment(raw):
            self.link.receive(self, raw, exposure.tick(frame.get("now_ms")))
            return {"effect": "none", "reason": "模式联动", "detail": {}}
        btag = str(frame.get("burst_tag") or "")
        if self.is_speedlite and self.radio_mode != "rx":
            lbl = WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode)
            reason = "本机处于%s模式，只有无线接收模式会响应无线信号" % lbl
            self.last_event = {
                "ts": round(time.time() * 1000),
                "kind": "rf_rx",
                "seq": frame["seq"],
                "tx_label": frame["tx_label"],
                "sync_hex": frame["sync_hex"],
                "payload_hex": frame["payload_hex"],
                "effect": "none",
                "reason": reason,
            }
            return {
                "effect": "none",
                "reason": reason,
                "detail": {"radio_mode": self.radio_mode, "wireless_mode": self.wireless_mode},
            }
        self.rx_count += 1
        if (frame.get("pktlen") == 1 and frame["payload_hex"].upper()=="D5"
                and self.rx_window.complete and self.rx_window.high):
            # PKTLEN=1 has precisely one qualified fast command.
            dec = protocol.decode_frame("d519")
            frame = {**frame, "decoded":dec}
        effect = "none"
        reason = "已接收 %s" % dec.get("summary", frame["payload_hex"])
        detail: dict[str, Any] = {"cmd_name": dec.get("cmd_name")}

        if dec["kind"] == "short":
            cmd = dec.get("cmd_int")
            if cmd == protocol.CMD_KEY_BEEP:
                self.beep_count += 1
                effect = "beep"
                reason = "收到密钥开启提示短帧 [D5 00] → 嘀响一声！"
                detail["beep_count"] = self.beep_count
            elif cmd in (
                protocol.CMD_TEST_FIRE,
                protocol.CMD_SHUTTER_FIRE,
            ):
                effect, reason = shooting.rx_release(self, frame, detail)
            elif cmd == protocol.CMD_STOP:
                if self.rx_multi.owner == shooting._owner(frame):
                    self.rx_multi.clear()
                reason = "停止频闪"
            elif cmd == protocol.CMD_BEEP_ON:
                self.beeper = True
                self.beep_count += 1
                effect = "beep"
                reason = "远程开启蜂鸣器"
            elif cmd == protocol.CMD_BEEP_OFF:
                self.beeper = False
                effect = "none"
                reason = "远程关闭蜂鸣器"
            elif cmd in (protocol.CMD_MODEL_ON, protocol.CMD_MODEL_OFF) and self.device_id not in modeling.QUIET:
                self._receive_switch(cmd == protocol.CMD_MODEL_ON)
                effect = "model_lamp"
                reason = "远程开启造型灯" if self.modeling_lamp else "造型灯关闭"
                if self.device_id in modeling.STATE_ONLY:
                    reason = "已记录造型灯开关，未确认灯光输出"
        elif dec["kind"] == "prop":
            grp = dec.get("group")
            address = protocol.radio.Group.from_label(grp)
            if not address.selects(protocol.radio.Group.from_label(self.group)):
                effect = "none"
                reason = "属性帧目标组 %s ≠ 本机灯组 %s，忽略" % (grp, self.group)
            else:
                pkey = dec.get("prop_key_int")
                pval = dec.get("prop_val")
                if type(pval) is not int or not 0 <= pval <= 255:
                    return {"effect": "none", "reason": "无效属性值", "detail": detail}
                if (self.device_id == "p2400" and grp == "ALL"
                        and pkey in (protocol.PROP_LED_DIM, protocol.PROP_LED_MODE, protocol.PROP_LED_SWITCH)):
                    return {"effect": "none", "reason": "双通道造型灯按组寻址，忽略广播", "detail": detail}
                if (self.rx_echo and pkey in (protocol.PROP_MODE, protocol.PROP_PREPARE)
                        and (shooting._owner(frame) != self.rx_echo[0]
                             or (pkey == protocol.PROP_MODE and pval in (1, 2)))):
                    self.rx_echo = None
                self.rx_multi.feed(pkey, pval, owner=shooting._owner(frame), broadcast=grp=="ALL",
                                   ad200=self.device_id=="ad200proii_mask", now_ms=frame.get("now_ms"))
                keep_ttl = shooting.rx_prepare(self, frame)
                if pkey == protocol.PROP_PREPARED and pval == 1:
                    effect, reason = shooting.rx_release(self, frame, detail)
                elif pkey in (protocol.PROP_MULTI_POWER, protocol.PROP_MULTI_COUNT, protocol.PROP_MULTI_HZ):
                    if self.rx_multi.owner == shooting._owner(frame):
                        effect, reason = "power_sync", "本轮频闪设置"
                        if pkey == protocol.PROP_MULTI_POWER and grp != "ALL" and pval == exposure.OFF:
                            self.mode = "OFF"
                            self.rx_echo = None
                elif pkey == protocol.PROP_ZOOM:
                    target = catalog.zoom_target(self.device_id, pval)
                    detail.update(requested_mm=pval, target_byte=target, actual_mm=None)
                    if target is None:
                        effect, reason = "none", "此版本没有已核对的变焦目标"
                    else:
                        self.zoom_mm = pval
                        effect, reason = "zoom", f"变焦请求 {pval} mm，目标字节 {target}"
                elif pkey == protocol.PROP_POWER:
                    local = None
                    if protocol.radio.power_kind(pval) == "invalid":
                        reason = "无效手动功率码"
                    elif pval == exposure.OFF or self.mode == "M" or self.rx_manual_pending == shooting._owner(frame):
                        local = shooting.manual_code(self, pval)
                    detail.update(requested_code=pval, effective_code=local, actual_code=None,
                                  requested=protocol.radio.power_label(pval))
                    if local == exposure.OFF:
                        # X3 sends B1 TTL, BC FF, then the addressed
                        # measurement. FF disables only the M fallback.
                        self.rx_manual_pending = None
                        if not (self.mode == "TTL" and keep_ttl):
                            self.mode = "OFF"
                            self.rx_echo = None
                        effect, reason = "power_sync", "手动功率关闭"
                    elif local is not None:
                        self.rx_manual_pending = None
                        self.mode = "M"
                        self.power_tenths = protocol.decode_power_byte(local)
                        effect = "power_sync"
                        detail["power"] = protocol.format_power(self.power_tenths)
                        reason = "手动功率 → " + detail["power"]
                elif pkey == protocol.PROP_LED_DIM and pval <= 100:
                    if btag in ("led_flash_pulse", "led_flash_pulse_compat"):
                        # The shutter is the only release edge. A tagged
                        # restore updates its level, never arming an idle
                        # lamp or creating a second pulse after a long gap.
                        if not self.led_flash_mode or not self.modeling_lamp:
                            return {"effect": "none", "reason": "本组未启用造型灯闪光", "detail": detail}
                        restore = max(1, min(100, pval))
                        self.led_saved_dim = restore
                        if self.device_id not in catalog.LOCAL_PULSE:
                            self.led_last_restore_dim = restore
                        self.led_dim = 0
                        self._sync_led_live_dim()
                        effect = "model_lamp"
                        reason = "常亮灯闪光恢复脉冲 → %d%% → 0%%" % restore
                        detail["led_flash_mode"] = True
                        detail["led_saved_dim"] = self.led_saved_dim
                    else:
                        if (self.device_id != "ad200proii_mask"
                                and modeling.slot(self.device_id, pval) is None):
                            return {"effect": "none", "reason": "未核对该亮度的接收档位，保留当前值",
                                    "detail": {"requested_dim": pval, "led_target_slot": self._modeling_level_slot()}}
                        self._receive_level(pval)
                        effect = "model_lamp"
                        reason = "常亮灯亮度同步 → %d%%" % self.led_dim
                        if self.device_id in modeling.STATE_ONLY:
                            reason = "已记录亮度档位，未确认灯光输出"
                        detail["requested_dim"] = pval
                        detail["led_target_slot"] = self._modeling_level_slot()
                        detail["led_dim"] = self.led_dim
                        detail["led_live_dim"] = self.led_live_dim
                elif (pkey == protocol.PROP_LED_SWITCH
                      and (enabled := modeling.switch(self.device_id, pval)) is not None):
                    self._receive_switch(enabled)
                    effect = "model_lamp"
                    reason = "常亮灯开关 → %s" % ("ON" if self.modeling_lamp else "OFF")
                    if self.device_id in modeling.STATE_ONLY:
                        reason = "已记录造型灯开关，未确认灯光输出"
                    detail["modeling_lamp"] = self.modeling_lamp
                elif (pkey == protocol.PROP_LED_MODE and pval <= 2 and self._local_flash_mode()
                      and self.device_id not in catalog.LOCAL_PULSE
                      and btag in ("led_frame", "led_compat_frame")):
                    # Studio can coordinate a simulated pulse. A bare D6
                    # property does not prove that the local FL option is armed.
                    if pval == 2:
                        if self.led_dim > 0:
                            self.led_saved_dim = self.led_dim
                        self.led_flash_mode = True
                        self.modeling_lamp = True
                        self.led_dim = 0
                        self._sync_led_live_dim()
                        reason = "常亮调光模式 → 闪光同步(待机 0%)"
                    else:
                        self.led_flash_mode = False
                        if self.led_dim == 0 and self.led_saved_dim > 0:
                            self.led_dim = self.led_saved_dim
                        self._sync_led_live_dim()
                        reason = "常亮调光模式 → %s" % ("比例 PROP" if pval else "手动 DIM")
                    effect = "model_lamp"
                    detail["led_flash_mode"] = self.led_flash_mode
                elif (pkey == protocol.PROP_LED_MODE and pval in (0, 1)
                      and self.device_id in modeling.PERCENT and self.modeling_lamp):
                    self._lamp_mode = self._saved_lamp_mode = pval + 1
                    detail["led_mode_slot"] = self._lamp_mode
                    effect, reason = "model_lamp", "造型灯模式档 → %d" % self._lamp_mode
                elif (pkey == protocol.PROP_LED_CCT and 18 <= pval <= 100
                      and self.device_id in catalog.MODELING_CCT):
                    self.led_cct = self._modeling_cct(pval * 100)
                    effect = "model_lamp"
                    reason = "常亮灯色温同步 → %dK" % self.led_cct
                    detail["led_cct"] = self.led_cct
                elif pkey == protocol.PROP_FLASH_CCT and 18 <= pval <= 100:
                    # C3 is a request to a standalone light. No registered
                    # flash has a verified C3 temperature destination.
                    detail["requested_flash_cct"] = pval * 100
                    reason = "独立灯具色温请求，保留本机设置"
                    detail["flash_cct"] = self.flash_cct
                elif pkey in (protocol.PROP_TTL_COMP, protocol.PROP_FEC_ECHO):
                    effect, reason = shooting.receive_fec(self, frame, detail)
                elif pkey == protocol.PROP_MODE:
                    self.rx_manual_pending = shooting._owner(frame) if self.mode == "OFF" and pval == 1 else None
                    if not self.rx_manual_pending:
                        self.mode = {0: "TTL", 1: "M", 2: "MULTI"}.get(pval, self.mode)
                    effect = "power_sync"
                    reason = "模式同步 → %s" % self.mode
                else:
                    effect = "none"

        self.last_event = {
            "ts": round(time.time() * 1000),
            "kind": "rf_rx",
            "seq": frame["seq"],
            "tx_label": frame["tx_label"],
            "sync_hex": frame["sync_hex"],
            "payload_hex": frame["payload_hex"],
            "effect": effect,
            "reason": reason,
        }
        return {"effect": effect, "reason": reason, "detail": detail}

    def on_rf_receive(self, frame: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            return self._apply_rx_frame_state(frame)

    def _release_contact(self):
        self.contact_down = False
        if self.dock and self.dock.attached:
            self.dock.closed = False

    def switch_power(self, on: bool) -> None:
        """Simulated power only. Preserve the board and configuration across a restart."""
        if type(on) is not bool:
            raise ValueError("请选择开机或关机。")
        with self._lock:
            if on == self.powered:
                return
            if on:
                self.perform_action("reboot_node")
            self.link.decoder.cancel()
            self.reset_display()
            self.powered = on

    def reset_display(self):
        with self._lock:
            if self._display is not None:
                self._display.close()
            self._display = None
            self._display_fault = None
            self._display_changes.clear()

    def display_changed(self, fields):
        with self._lock:
            if self._display is not None:
                self._display_changes.update(fields)

    def native_display(self, event=None, *, refresh=False):
        from .panels import capture
        return capture(self, event, refresh=refresh)

    def get_screen(self, fmt: str = "json", **kwargs) -> tuple[Any, str]:
        """返回 (data, content_type)。json 返回 dict；png 返回 bytes。"""
        with self._lock:
            info = {
                "type": self.profile.get("screen_type", "lcd_status"),
                "panel_style": self.panel_style,
                "device_id": self.device_id,
                "model": self.model,
                "exec_mode": self.exec_mode,
                "status_panel": {
                    "mode": self.mode,
                    "radio_mode": self.radio_mode,
                    "wireless_mode": self.wireless_mode,
                    "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                    "wireless_mode_choices": list(self.wireless_mode_choices()),
                    "hide_optical": self.hide_optical,
                    "is_speedlite": self.is_speedlite,
                    "ttl_comp": shooting.display_fec(self),
                    "fec_source": self.rx_echo[2] if self.rx_echo else "local",
                    "power": protocol.format_power(self.power_tenths),
                    "power_tenths": self.power_tenths,
                    "min_power": protocol.format_power(self.min_power_tenths),
                    "min_power_tenths": self.min_power_tenths,
                    "max_power": protocol.format_power(self.max_power_tenths),
                    "max_power_tenths": self.max_power_tenths,
                    "sync_mode": self.sync_mode,
                    "zoom_mm": self.zoom_mm,
                    "multi_times": self.multi_times,
                    "multi_hz": self.multi_hz,
                    "tcm_last": self.tcm_last,
                    "groups_state": self._export_groups_state(),
                    "supported_groups": list(TRIGGER_GROUPS),
                    "channel": self.channel,
                    "freq_mhz": protocol.channel_to_freq_mhz(self.channel),
                    "rf_id": self.rf_id,
                    "supports_wireless_id": True,
                    "group": self.group,
                    "group_color": get_group_color(self.group),
                    "key_enabled": self.key_enabled,
                    "anti_replay": self.anti_replay,
                    "anti_replay_active": self.is_anti_replay_active(),
                    "tx_id": self.tx_id,
                    "atk_alarm": self.atk_alarm,
                    "atk_count": self.atk_count,
                    "ar_ctr": self.ar_ctr,
                    "ar_epoch": self.ar_epoch,
                    "ar_resync_count": self._ar_rx.resync_count,
                    "freq_offset_khz": self.freq_offset_khz(),
                    "ar_pktlen": antireplay.SECURE_PKTLEN if self.is_anti_replay_active() else 4,
                    "ar_white_data": bool(self.is_anti_replay_active()),
                    "ar_airtime_us": antireplay.AIRTIME_250K_12B_4PRE_US if self.is_anti_replay_active() else 384.0,
                    "firmware_mode": self.firmware_mode,
                    "firmware_version": self.firmware_version,
                    "patched_fw_version": self.effective_fw_version(),
                    "sync_hex": "0x%04X" % self.sync_word,
                    "beeper": self.beeper,
                    "modeling_lamp": self.modeling_lamp,
                    "led_dim": self.led_dim,
                    "led_cct": self.led_cct,
                    "led_flash_mode": self.led_flash_mode,
                    "led_saved_dim": self.led_saved_dim,
                    "led_live_dim": self._compute_led_live_dim(),
                    "led_target_slot": self._modeling_level_slot(),
                    "led_mode_slot": self._modeling_mode_slot(),
                    "led_pulse_count": self.led_pulse_count,
                    "led_pulse_ts": self.led_pulse_ts,
                    "led_pulse_ms": self.led_pulse_ms,
                    "led_pulse_ticks": self.led_pulse_ticks,
                    "led_last_restore_dim": self.led_last_restore_dim,
                    "led_last_restore_slot": self.led_last_restore_slot,
                    "has_bluetooth": bool(self.profile.get("has_bluetooth")),
                    "standalone_lights": self.build_caps["standalone_lights"],
                    "light_draft": deepcopy(self.light_draft),
                    "standby": self.standby,
                    "light_requests": deepcopy(self.light_requests),
                    "is_touch": bool(self.profile.get("is_touch")),
                    "supports_1024": self.min_power_tenths <= -10,
                    "supports_led_ctrl": "led_control" in self.supported_actions(),
                    "flash_count": self.flash_count,
                    "beep_count": self.beep_count,
                },
            }
        if fmt == "png":
            return self.native_display().frame.png(), "image/png"
        return info, "application/json"

    def mcu_command(self, cmd: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        c = str(cmd or "regs").strip().lower()
        with self._lock:
            if c == "call_sync":
                sync = self.refresh_sync()
                return {
                    "ok": True,
                    "cmd": c,
                    "exec_mode": self.exec_mode,
                    "sync_hex": "0x%04X" % sync,
                    "trace": list(self.last_uc_trace),
                }
            if c == "reset":
                self.refresh_sync()
                return {"ok": True, "cmd": c, "exec_mode": self.exec_mode, "mcu": self.mcu_summary()}
            return {
                "ok": True,
                "cmd": c,
                "exec_mode": self.exec_mode,
                "mcu": self.mcu_summary(),
                "note": "当前节点运行在 %s 模式" % self.exec_mode,
            }

    def mcu_summary(self) -> dict[str, Any]:
        return {
            "arch": self.profile.get("arch", "ARM"),
            "pc": None,
            "insn_count": 0,
            "ram_watch": {
                "rf_id": self.rf_id,
                "key_enabled": int(self.key_enabled),
                "anti_replay": int(self.anti_replay),
                "tx_id": self.tx_id,
                "ar_ctr": self.ar_ctr,
                "ar_epoch": self.ar_epoch,
                "atk_alarm": int(self.atk_alarm),
                "atk_count": self.atk_count,
            },
        }

    def snapshot(self) -> dict[str, Any]:
        from .panels import DISPLAY_LIMITS
        with self._lock:
            self.link.service(self)
            s1, s0 = protocol.sync_to_bytes(self.sync_word)
            sync_kind, sync_label = protocol.classify_sync(self.sync_word, self.key, rf_id=self.rf_id)
            radio = self.radio_state()
            ar_active = radio["pairing_mode"] == "full"
            return {
                "node_id": self.node_id,
                "powered": self.powered,
                "device_id": self.device_id,
                "name": self.name,
                "model": self.model,
                "kind": self.kind,
                "firmware_version": self.firmware_version,
                "patched_fw_version": self.effective_fw_version(),
                "label": self.label,
                "tier": self.tier,
                "exec_mode": self.exec_mode,
                "fallback_reason": self.fallback_reason,
                "display_limit": DISPLAY_LIMITS.get(self.device_id),
                "firmware_mode": self.firmware_mode,
                "key_hex": "0x%04X" % self.key,
                "key_enabled": self.key_enabled,
                "anti_replay": self.anti_replay,
                "anti_replay_active": ar_active,
                "mode_link": self.mode_link,
                "tx_id": self.tx_id,
                "atk_alarm": self.atk_alarm,
                "atk_count": self.atk_count,
                "ar_ctr": self.ar_ctr,
                "ar_epoch": self.ar_epoch,
                "ar_resync_count": self._ar_rx.resync_count,
                "ar_flash_writes": self._ar_tx.flash_writes if self.wireless_mode == "TX" else self._ar_rx.flash_writes,
                "ar_last_ctrs": list(self._ar_rx.last_ctr),
                "freq_offset_khz": self.freq_offset_khz(),
                "ar_pktlen": antireplay.SECURE_PKTLEN if ar_active else 4,
                "ar_white_data": bool(ar_active),
                "ar_airtime_us": antireplay.AIRTIME_250K_12B_4PRE_US if ar_active else 384.0,
                "switch_label": self.build_caps["radio"].get("entry") or "",
                "dual_send": self._dual_send_status(ar_active),
                "channel": self.channel,
                "freq_mhz": protocol.channel_to_freq_mhz(self.channel),
                "rf_id": self.rf_id,
                "supports_wireless_id": True,
                "group": self.group,
                "group_color": get_group_color(self.group),
                "supported_groups": list(TRIGGER_GROUPS),
                "power": protocol.format_power(self.power_tenths),
                "power_tenths": self.power_tenths,
                "min_power": protocol.format_power(self.min_power_tenths),
                "min_power_tenths": self.min_power_tenths,
                "max_power": protocol.format_power(self.max_power_tenths),
                "max_power_tenths": self.max_power_tenths,
                "mode": self.mode,
                "radio_mode": self.radio_mode,
                "wireless_mode": self.wireless_mode,
                "wireless_mode_label": WIRELESS_MODE_LABELS.get(self.wireless_mode, self.wireless_mode),
                "wireless_mode_choices": list(self.wireless_mode_choices()),
                "hide_optical": self.hide_optical,
                "is_speedlite": self.is_speedlite,
                "ttl_comp": shooting.display_fec(self),
                "fec_source": self.rx_echo[2] if self.rx_echo else "local",
                "sync_mode": self.sync_mode,
                "zoom_mm": self.zoom_mm,
                "multi_times": self.multi_times,
                "multi_hz": self.multi_hz,
                "tcm_last": self.tcm_last,
                "groups_state": self._export_groups_state(),
                "beeper": self.beeper,
                "modeling_lamp": self.modeling_lamp,
                "led_dim": self.led_dim,
                "led_cct": self.led_cct,
                "flash_cct": self.flash_cct,
                "ttl_protocol": self.ttl_protocol,
                "active_ttl_protocol": radio["effective"]["ttl_protocol"],
                "active_ttl_receive": radio["effective"]["ttl_receive"],
                "radio_state": radio,
                "radio_record": (self._radio_choices().record(self.profile["identity"])
                                 if self.profile["identity"]["matched"] else None),
                "ttl_receive": self.ttl_receive,
                "mount": self.mount,
                "x5_sha256": self.x5_sha256,
                "x5_link": self.dock.snapshot(self) if self.dock else None,
                "standby": self.standby,
                "packet_layout": self.packet_layout,
                "three_group_limit": self.three_group_limit,
                "shifted_groups": self.shifted_groups,
                "shoot_mode": self.shoot_mode,
                "shoot_modes": self.build_caps["shoot_modes"],
                "center_input": self.build_caps["center_input"] if self.firmware_mode == "patched" else None,
                "tcm_path": self.build_caps.get("tcm_path") if self.firmware_mode == "patched" else None,
                "native_tcm": dict(self.build_caps["tcm"]) if self.firmware_mode == "patched" else None,
                "native_fec_echo": self.build_caps["fec_echo"] if self.firmware_mode == "patched" else None,
                "single_contact": self.single_contact,
                "ttl_limits": shooting.limits(self),
                "selected_groups": list(self.selected_groups),
                "archived_groups": list(self.archived_groups),
                "saved_groups": shooting.groups(self.selected_groups + self.archived_groups),
                "pending_shot": self.meter.pending,
                "last_measurement": deepcopy(self.last_measurement),
                "head_ready": self.head_ready,
                "protected": self.protected,
                "exposure_phase": ("idle" if self.meter.pending is None else
                    "queued" if self.meter.edge else "armed" if self.meter.armed else "preparing"),
                "local_fec": self.local_fec,
                "fec_echo": self.rx_echo[2] if self.rx_echo else None,
                "tcm_available": sorted(self.meter.last),
                "led_flash_mode": self.led_flash_mode,
                "led_saved_dim": self.led_saved_dim,
                "led_live_dim": self._compute_led_live_dim(),
                "led_target_slot": self._modeling_level_slot(),
                "led_mode_slot": self._modeling_mode_slot(),
                "led_pulse_count": self.led_pulse_count,
                "led_pulse_ts": self.led_pulse_ts,
                "led_pulse_ms": self.led_pulse_ms,
                "led_pulse_ticks": self.led_pulse_ticks,
                "led_last_restore_dim": self.led_last_restore_dim,
                "led_last_restore_slot": self.led_last_restore_slot,
                "has_bluetooth": bool(self.profile.get("has_bluetooth")),
                "standalone_lights": self.build_caps["standalone_lights"],
                "light_draft": deepcopy(self.light_draft),
                "light_requests": deepcopy(self.light_requests),
                "scene_slots_used": sorted(self.manual_scenes),
                "is_touch": bool(self.profile.get("is_touch")),
                "supports_1024": self.min_power_tenths <= -10,
                "supports_led_ctrl": "led_control" in self.supported_actions(),
                "muted": self.muted,
                "sync_word": self.sync_word,
                "sync_hex": "0x%04X" % self.sync_word,
                "sync1_hex": "0x%02X" % s1,
                "sync0_hex": "0x%02X" % s0,
                "sync_kind": sync_kind,
                "sync_label": sync_label,
                "sync_source": self.sync_source,
                "flash_count": self.flash_count,
                "beep_count": self.beep_count,
                "tx_count": self.tx_count,
                "rx_count": self.rx_count,
                "last_event": self.last_event,
                "last_uc_trace": list(self.last_uc_trace[-16:]),
                "screen_type": self.profile.get("screen_type", "lcd_status"),
                "panel_style": self.panel_style,
                "usage": self.usage,
                "available_options": self.available_options,
                "mcu": self.mcu_summary(),
                "supported_actions": self.supported_actions(),
                "options": dict(self.options),
            }

    def close(self) -> None:
        pass


class ProtocolModelNode(BaseSimNode):
    """Tier-3 精确协议数学模型（缺原版固件 / 无 Unicorn / 无 Unicorn 钩子时自动启用）。"""

    tier = 3
    exec_mode = "protocol_model"
    sync_source = "protocol_model"

    def __init__(self, *args, **kwargs):
        if not kwargs.get("fallback_reason"):
            kwargs["fallback_reason"] = "使用精确协议数学模型（缺原版固件或无 Unicorn 钩子）"
        super().__init__(*args, **kwargs)
        self.refresh_sync()
