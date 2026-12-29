"""Persistent, loopback-only workspaces. Each card owns one CPU and a radio node."""
from __future__ import annotations

import base64
import re
import secrets
import sys
import threading
import time
from pathlib import Path

import antireplay
import common
import feature_catalog as catalog

from . import lamp_sequence, modeling, protocol, shooting
from .panels import DISPLAY_LIMITS, ScreenUnavailable
from .practice import Practice
from .tier3_model import ProtocolModelNode

NODES = re.compile(r"(tx|rx)[0-9]{1,8}")
MAX_NODES = 40
MAX_DESKS = 4
IDLE = 1800
BUILD_OPTIONS = {"led_mgr", "usb_trigger", "unlock_8192", "min_power", "overdrive_level",
                 "overdrive_11", "led_flash_mode", "tx_gr_scroll", "native_ttl", "group_controls",
                 "touch_ui", "ui_redesign", "canon_ttl", "mode", "id99_ttl"}
SETTINGS = {"channel", "rf_id", "key_enabled", "anti_replay", "group", "mode", "power", "tx_id",
            "shoot_mode", "ttl_protocol", "ttl_receive", "selected_groups", "groups_state", "mount",
            "single_contact", "sync_mode", "head_ready", "protected", "muted", "hide_optical",
            "zoom_mm", "multi_times", "multi_hz", "led_dim", "led_cct", "led_flash_mode", "modeling_lamp",
            "beeper", "wireless_mode", "local_fec", "three_group_limit", "shifted_groups"}
DETAILS = ("device_id", "powered", "model", "tier", "exec_mode", "firmware_mode", "display_limit", "key_enabled", "anti_replay",
           "anti_replay_active", "mode_link", "tx_id", "atk_alarm", "atk_count", "ar_ctr", "ar_epoch", "ar_resync_count",
           "dual_send", "channel", "rf_id", "group", "power", "power_tenths", "min_power", "max_power", "mode",
           "wireless_mode", "sync_mode", "zoom_mm", "multi_times", "multi_hz", "beeper", "modeling_lamp",
           "led_dim", "led_cct", "ttl_protocol", "ttl_receive", "mount", "standby", "shoot_mode", "shoot_modes",
           "single_contact", "head_ready", "protected", "muted", "led_flash_mode", "scene_slots_used",
           "selected_groups", "sync_hex", "sync_source", "flash_count", "tx_count", "rx_count", "led_live_dim",
           "wireless_mode_choices", "hide_optical", "ttl_limits", "local_fec")
FRAME_FIELDS = ("seq", "tx_node_id", "channel", "sync_hex", "payload_hex", "pktlen", "ar_ctr",
                "ar_tx_id", "anti_replay", "is_replay_attack", "burst_tag", "uc_source", "now_ms")


def _display_state(n):
    """The bridge invalidates only registers that changed outside the display CPU."""
    state = {k: getattr(n, k) for k in ("channel", "rf_id", "key_enabled", "anti_replay", "mode_link", "wireless_mode", "group", "mode",
                                        "power_tenths", "head_ready", "protected", "muted", "led_dim", "led_cct",
                                        "modeling_lamp", "beeper", "atk_alarm", "shoot_mode", "sync_mode")}
    if n.wireless_mode == "TX":
        state["selected_groups"] = tuple(n.selected_groups)
        state["groups_state"] = tuple(tuple(row.items()) for row in n.groups_state.values())
    return state


def _local_stops(bounds):
    low, high = bounds
    return [label for denom in protocol.POWER_DENOMS_ALL
            if low <= protocol.parse_power(label := f"1/{denom}") <= high]


def _frame(row):
    return {**{k: row.get(k) for k in FRAME_FIELDS},
            "summary": row.get("decoded", {}).get("summary", ""),
            "deliveries": [{k: r.get(k) for k in ("node_id", "status", "effect", "reason")}
                           for r in row.get("deliveries", [])]}


def _identifier(body):
    name = body.get("node")
    if not isinstance(name, str) or not NODES.fullmatch(name):
        raise ValueError("无效的设备编号。")
    return name


def _node_spec(name, config):
    import guide

    sender = name.startswith("tx")
    row, spec = guide._practice_node(config, "transmitter" if sender else "receiver")
    spec.update(node_id=name, anti_replay=config.get("ar", False))
    if type(spec["anti_replay"]) is not bool:
        raise ValueError("请检查抗重放选项。")
    if sender:
        if row["attachment"]:
            spec["mount"] = config.get("mount", "S")
        allowed = shooting.manual_layout(row["id"], spec.get("mount"))
        bank = config.get("powers", {})
        if not isinstance(bank, dict) or not set(bank) <= set(allowed):
            raise ValueError("所选机型没有这个分组。")
        # A scene saved with enhanced output still opens in stock mode.
        # Only the stock upper limit is invariant across C.Fn STEP settings.
        ceiling = shooting.original_x2t_ceiling(row["id"], spec["firmware_mode"])
        if ceiling is not None:
            bank = {g: protocol.format_power(min(ceiling, protocol.parse_power(level)))
                    for g, level in bank.items()}
        rows = {g: dict(mode="M", power=bank[g]) if g in bank else dict(mode="OFF")
                for g in allowed}
        spec.update(wireless_mode="TX", shoot_mode="ALL", groups_state=rows,
                    selected_groups=list(allowed))
    else:
        group = config.get("group")
        if group not in protocol.GROUP_NAMES:
            raise ValueError("接收组请选择 A–F 或 0–9。")
        spec.update(group=group, mode="M", power=config.get("localPower", "1/16"))
    return row, spec


def _credentials(config):
    import guide

    key = config.get("pairKey", "")
    secret = config.get("arSecret", "")
    if not isinstance(key, str) or key and not re.fullmatch(r"[a-fA-F0-9]{4}", key):
        raise ValueError("配对密钥须为四位十六进制数。")
    if not isinstance(secret, str) or len(secret) > 128:
        raise ValueError("抗重放密钥不能超过 128 个字符。")
    options = config.get("options", {})
    if not isinstance(options, dict) or options.keys() - BUILD_OPTIONS:
        raise ValueError("未知模拟构建选项。")
    if options.keys() & {"mode", "id99_ttl"}:
        if config.get("model") != "x3pros" or options.get("mode", "keybtn") not in ("keybtn", "id99"):
            raise ValueError("请选择 X3 Pro S 的独立 KEY 或 ID=99 兼容构建。")
        if options.get("id99_ttl", False) is not False and options.get("mode") != "id99":
            raise ValueError("ID=99 线性 TTL 需要先选择 ID=99 兼容构建。")
        if options.get("mode") == "id99" and config.get("ar") is True:
            raise ValueError("ID=99 兼容构建与抗重放分开使用。请先关闭此模拟设备的抗重放选项。")
    if (key or secret or options) and ("imageToken" in config or config.get("firmware") == "original"):
        raise ValueError("自定义构建需要自动准备增强固件。")
    try:
        pairing = common.validate_key(int(key, 16)) if key else guide.PROFILE
    except common.PatchError:
        raise ValueError("此配对密钥与保留值或原版同步配置冲突，请换一个值。") from None
    return pairing, antireplay.normalize_ar_secret(secret), options


class Desk:
    def __init__(self, files):
        import guide

        self.lock = threading.RLock()
        self.touched = time.monotonic()
        self.files = files
        self.sim = Practice(files, guide.PROFILE)
        self.closed = False
        self.serial = {}
        self.generation = 0

    def close(self):
        with self.lock:
            self.closed = True
            self.sim.close()

    def _attach(self, name, config, *, retry=None):
        import guide

        _, spec = _node_spec(name, config)
        key, secret, options = _credentials(config)
        if retry is not None and (retry.device_id != spec["device_id"] or
                                  retry.firmware_mode != spec["firmware_mode"] or "imageToken" in config):
            raise ValueError("请先确认当前机型和固件配置。")
        # Every automatic attach, edit, reboot and new tab is local-only. A user
        # can request a download for this one attachment, never for the desk.
        download = config.get("download", False)
        if type(download) is not bool or (download and "imageToken" in config):
            raise ValueError("请为当前设备选择本地文件或联网获取。")
        if download and spec["device_id"] in DISPLAY_LIMITS:
            raise ValueError(DISPLAY_LIMITS[spec["device_id"]])
        spec.update(key=key, options=options)
        if name not in self.sim._nodes and len(self.sim._nodes) >= MAX_NODES:
            raise ValueError("模拟工作室最多可同时使用 40 台设备。")
        # Prepare privately before swapping. Rejected edits leave the previous
        # CPU, cursor, display, counter and replay window intact.
        with antireplay.ar_secret_context(secret):
            def resolve(model, mode):
                return guide.practice_selection(model, mode, download=download, key=key, options=options,
                                                private=bool(secret))

            candidate = Practice(self.files, key, resolver=resolve)
            candidate.bind(name, config, spec)
            if download and name not in candidate.images:
                raise ValueError("未能获取匹配的固件，请检查网络或选择本地文件。")
            if retry is not None and name not in candidate.images:
                raise ValueError("本机没有匹配的固件。原设备仍可试闪，可在设置中选择本地文件。")
            if (secret or options or key != guide.PROFILE) and name not in candidate.images:
                raise ValueError("自定义镜像未完成校验，请检查本机输入和构建选项。")
            candidate.add_node(spec)
            node = candidate._nodes.pop(name)
            if isinstance(node, ProtocolModelNode) and (
                    retry is not None or "imageToken" in config or secret or options or key != guide.PROFILE):
                node.close()
                raise ValueError("指定固件未能启动，请检查镜像和构建选项。")
            if retry is not None:
                # Replacing a protocol-only node with verified pixels is not a
                # new practice session. Carry over activity, never pairing state.
                try:
                    node.native_display()
                except Exception:
                    node.close()
                    raise
                for field in ("flash_count", "tx_count", "rx_count", "beep_count", "led_pulse_count"):
                    setattr(node, field, getattr(retry, field))
            if name in self.sim._nodes:
                self._remove(name)
            self.sim._nodes[name] = node
            if name in candidate.images:
                self.sim.images[name] = candidate.images.pop(name)
        self.generation += 1
        self.serial[name] = self.generation
        return {"node": self.describe(name, include_caps=True)}

    def _remove(self, name):
        self.sim.remove_node(name)
        self.sim.images.pop(name, None)
        self.sim.reasons.pop(name, None)
        self.serial.pop(name, None)

    def describe(self, name, *, event=None, refresh=False, known=None, include_caps=False, image=True):
        n = self.sim._get_node(name)
        selection = self.sim.images.get(name)
        native = selection is not None and not isinstance(n, ProtocolModelNode)
        out = dict(node=name, generation=self.serial[name], execution="firmware" if native else "model")
        if selection is not None and selection.release:
            out["firmwareRelease"] = selection.release
        if not n.powered:
            out.update(displayExecution="off", controls=[])
        elif n.device_id in DISPLAY_LIMITS:
            out.update(displayExecution="unavailable", reason=DISPLAY_LIMITS[n.device_id], controls=[])
            if native:
                out["digest"] = selection.digest
        elif native:
            out["digest"] = selection.digest
            if image:
                try:
                    panel = n.native_display(event, refresh=refresh)
                    out.update(panel.describe())
                    out["displayExecution"] = "firmware"
                    if panel.frame.digest != known:
                        out["screen"] = base64.b64encode(panel.frame.png()).decode("ascii")
                    if panel.packets:
                        out["panelPackets"] = panel.packets[-16:]
                        panel.packets.clear()
                except ScreenUnavailable as exc:
                    out.update(displayExecution="unavailable", reason=str(exc), controls=[])
        else:
            out.update(displayExecution="unavailable", reason=n.fallback_reason or "没有可执行的固件。", controls=[])
        data = n.snapshot()
        out.update({k: data[k] for k in DETAILS if k in data})
        out["actions"] = n.supported_actions() if n.powered else []
        if name.startswith("rx") and n.device_id in catalog.LAMPS:
            stock_head = shooting.original_studio_head_bounds(n.device_id)
            if stock_head is not None:
                out["stockLocalPowerChoices"] = _local_stops(stock_head)
            if n.firmware_mode == "patched" or stock_head is not None:
                # Only whole stops in the head's range; native readback can be a fine setting.
                out["localPowerChoices"] = _local_stops(n.local_bounds())
        out["multiSettings"] = {name: {"min": low, "max": high, "step": 1}
                                for name, (low, high) in shooting.MULTI_SETTINGS.items()}
        if n.wireless_mode == "TX" and "set_zoom" in out["actions"]:
            out["zoomControls"] = shooting.zoom_controls(n)
        # The direct endpoint's color check is role-dependent. Unlike the
        # catalog's modeling_cct, this does not describe the TX preview menu.
        out["directModelingCct"] = "led_control" in out["actions"] and n._lamp_color()
        ranges = {}
        if out["directModelingCct"]:
            ranges["direct"] = n._modeling_cct_range()
        for preview in ("head", "light"):
            if "preview_" + preview in out["actions"]:
                ranges[preview] = (*modeling.color_limits(n), modeling.CCT_STEP)
        out["modelingCctRanges"] = {
            kind: {"min": low, "max": high, "step": step}
            for kind, (low, high, step) in ranges.items()
        }
        dim_actions = {"direct": "led_control", "head": "preview_head", "light": "preview_light"}
        out["modelingDimRanges"] = {
            kind: {"min": low, "max": high, "step": 1}
            for kind, (low, high) in modeling.DIM_RANGES.items()
            if dim_actions[kind] in out["actions"]
        }
        if n.device_id in catalog.X2T and "preview_head" in out["actions"]:
            out["modelingHeadGroups"] = list(lamp_sequence.head_groups(n))
        out["radioPolicy"] = n.build_caps["radio"]
        if n.wireless_mode == "TX":
            out["groups"] = {k: data["groups_state"][k] for k in shooting.manual_layout(n.device_id, n.mount)}
        if include_caps:
            out["capabilities"] = n.build_caps
            out["buildOptions"] = [item for item in n.available_options if item["id"] in BUILD_OPTIONS]
        return out

    def exchange(self, body):
        with self.lock:
            if self.closed:
                raise ValueError("模拟工作室已关闭，请重新载入。")
            self.touched = time.monotonic()
            op = body.get("op")
            if op == "log":
                return {"frames": [_frame(frame) for frame in self.sim.bus.get_log(80)],
                        "stats": self.sim.bus.stats()}
            name = _identifier(body)
            if op == "attach":
                return self._attach(name, body.get("config"))
            n = self.sim._get_node(name)
            if body.get("generation") != self.serial[name]:
                raise ValueError("设备已被替换，请刷新屏幕。")
            if op == "remove":
                self._remove(name)
                return {}
            if op == "power":
                prior_power = n.powered
                n.switch_power(body.get("on"))
                if n.powered != prior_power:
                    # Stale drag samples and background reads must never cross a power cycle.
                    self.generation += 1
                    self.serial[name] = self.generation
                return {"node": self.describe(name, include_caps=True)}
            if not n.powered:
                raise ValueError("模拟设备已关机，请先长按电源键开机。")
            if op == "reload":
                if n.device_id in DISPLAY_LIMITS:
                    raise ValueError(DISPLAY_LIMITS[n.device_id])
                if name not in self.sim.images or isinstance(n, ProtocolModelNode):
                    return self._attach(name, body.get("config"), retry=n)
                # A failed screen can be restarted without losing this radio,
                # its message history, exposure counters or pairing window.
                n.reset_display()
                return {"node": self.describe(name, include_caps=True)}
            if op in ("frame", "input"):
                event = body.get("input") if op == "input" else None
                if op == "input" and (not isinstance(event, dict) or not event.get("key")):
                    raise ValueError("请选择触摸或按键输入。")
                if op == "frame":
                    return {"node": self.describe(name, refresh=True, known=body.get("known"))}
                prior = {k: _display_state(v) for k, v in self.sim._nodes.items()
                         if k != name and v._display is not None}
                result = self.describe(name, event=event, known=body.get("known"))
                if result["displayExecution"] != "firmware":
                    return {"node": result}
                frames = self.sim.panel_frames(n, n._display)
                if not frames:
                    return {"node": result}
                for key, old in prior.items():
                    other = self.sim._nodes[key]
                    other.display_changed({k for k, v in _display_state(other).items() if old.get(k) != v})
                result["tx_count"] = n.tx_count
                return {"node": result, "frames": [_frame(f) for f in frames],
                        "nodes": {k: self.describe(k, image=bool(v._display_changes))
                                  for k, v in self.sim._nodes.items() if k != name}}
            params = body.get("params", {})
            if not isinstance(params, dict):
                raise ValueError("设备参数无效。")
            frames, result = [], {}
            prior = {k: _display_state(v) for k, v in self.sim._nodes.items() if v._display is not None}
            if op == "configure":
                if not params or params.keys() - SETTINGS:
                    raise ValueError("设置项目不可用。")
                n.configure(params)
            elif op == "action":
                action = body.get("action")
                if action not in n.supported_actions():
                    raise ValueError("该机型当前没有此操作。")
                before = {k: v.flash_count for k, v in self.sim._nodes.items()}
                record = self.sim.node_action(name, action, params)
                result = record["action_result"]
                frames = record["frames"]
                if action == "battery_sample":
                    result["sampleExecution"] = "model"
                    if n._display is not None:
                        from .panels import capture
                        try:
                            panel = capture(n, battery=params)
                            result.update(panel.reading, sampleExecution="firmware")
                        except ScreenUnavailable as exc:
                            result.update(sampleExecution="unavailable", note=str(exc))
                if action in ("reset", "reboot_node", "power_cycle"):
                    n.reset_display()
                result["flashes"] = {k: v.flash_count - before[k] for k, v in self.sim._nodes.items()}
            elif op == "replay":
                seq = params.get("seq")
                if type(seq) is not int or seq < 1:
                    raise ValueError("请选择当前工作室中的同步帧。")
                result = self.sim.bus.replay_attack(list(self.sim._nodes.values()), frame_seq=seq)
                if result.get("frame"):
                    frames = [result.pop("frame")]
            else:
                raise ValueError("未知的模拟操作。")
            for key, previous in prior.items():
                node = self.sim._nodes[key]
                changed = {k for k, v in _display_state(node).items() if previous.get(k) != v}
                node.display_changed(changed)
            return {"node": self.describe(name, known=body.get("known")), "result": result,
                    "nodes": {k: self.describe(k, image=bool(v._display_changes))
                              for k, v in self.sim._nodes.items() if k != name},
                    "frames": [_frame(f) for f in frames], "stats": self.sim.bus.stats()}


def exchange(files, body):
    """Bound session lifetime and resident CPUs, with separate locks for each tab."""
    if body.get("op") == "begin":
        key = secrets.token_urlsafe(24)
        if sys.platform == "win32" and getattr(sys, "frozen", False):
            from practice_worker import IsolatedDesk
            desk = IsolatedDesk(files, Path(sys._MEIPASS))
        else:
            desk = Desk(files)
        expired = []
        with files.lock:
            for token, existing in list(files.desks.items()):
                if time.monotonic() - existing.touched > IDLE:
                    expired.append(files.desks.pop(token))
            while len(files.desks) >= MAX_DESKS:
                expired.append(files.desks.popitem(last=False)[1])
            files.desks[key] = desk
        for old in expired:
            old.close()
        return {"session": key}
    key = body.get("session")
    with files.lock:
        desk = files.desks.get(key) if isinstance(key, str) else None
        if desk is None:
            raise ValueError("模拟工作室已过期，请重新载入。")
        expired = time.monotonic() - desk.touched > IDLE
        if expired or body.get("op") == "end":
            files.desks.pop(key)
        else:
            files.desks.move_to_end(key)
    if expired or body.get("op") == "end":
        desk.close()
        if expired:
            raise ValueError("模拟工作室已过期，请重新载入。")
        return {}
    return desk.exchange(body)
