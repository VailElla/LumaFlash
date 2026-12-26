"""Per-node setup and shutter replay. Does not infer physical light output."""

from __future__ import annotations

import math
import time
from fractions import Fraction

import exposure
import feature_catalog as catalog
import ttl_groups

from . import protocol as wire

PICKER = "ABCDEF123"


def groups(raw, allowed=exposure.GROUPS):
    """A group list is ordered by wireless address, not its current screen row."""
    if (
        not isinstance(raw, (list, tuple))
        or any(not isinstance(g, str) or len(g) != 1 or g not in allowed for g in raw)
        or len(raw) != len(set(raw))
    ):
        raise ValueError("分组必须是有效且不重复的地址")
    return [g for g in allowed if g in raw]


def restore(node, raw):
    """The iT30 record archives seven bits, while V100 can retain live old rows."""
    selected = groups(raw)
    if node.device_id in catalog.IT30 and node.gr_enabled:
        return [g for g in selected if g in PICKER], [
            g for g in selected if g not in PICKER
        ]
    return selected, []


def selection(node, requested, remove_hidden):
    current = node.selected_groups
    hidden = [g for g in current if g not in PICKER]
    if type(remove_hidden) is bool:
        retire = hidden if remove_hidden else []
    else:
        retire = groups(remove_hidden, hidden)
    if node.archived_groups and remove_hidden:
        raise ValueError("旧存档组不参与发射，选组页不能删除存档位")
    visible = groups(requested, PICKER)
    retained = [g for g in hidden if g not in retire]
    selected = groups(visible + retained)
    return {
        "selected": selected,
        "retained": retained,
        "archived": list(node.archived_groups),
        "removed": [g for g in current if g not in selected],
    }


def destination(node):
    return (
        node.firmware_mode,
        node.key,
        node.key_enabled,
        node.anti_replay,
        node.channel,
        node.rf_id,
        node.tx_id,
        node.wireless_mode,
        node.mount,
        node.x5_sha256,
    )


def context(node):
    """Fields that change the meaning or destination of a pending exposure."""
    return (
        destination(node),
        node.sync_mode,
        node.ttl_protocol,
        node.three_group_limit,
        node.shifted_groups,
        node.single_contact,
        node.shoot_mode,
    )


def protocol(node):
    return node.radio_state()["effective"]["ttl_protocol"] or "standard"


def compensation(value):
    ev = float(value)
    if not math.isfinite(ev):
        raise ValueError("无效的曝光补偿")
    return max(-3.0, min(3.0, round(ev, 1)))


def limits(node, sync=None):
    return ttl_groups.limits(
        node.profile["identity"],
        protocol(node),
        sync or node.sync_mode,
        mount=node.mount,
        component_sha256=node.x5_sha256,
        restricted=node.three_group_limit,
        shifted=node.shifted_groups,
    )


def sync_groups(node, *, include_off=True):
    """Do not replay an undocked host or rows outside the linked radio layout."""
    layout = exposure.GROUPS
    if node.device_id in catalog.X5:
        profile = limits(node)
        if not profile:
            raise ValueError("请先选择配对卡口或 X5 子镜像")
        layout = (
            "ABC" if node.device_id == "it32_wz" and profile["mount"] != "C" else "ABCD"
        )
    elif node.device_id == "v860iin_g3":
        layout = "ABC"
    return [
        g
        for g in node.selected_groups
        if g in layout
        and (include_off or g in "ABCDE" or node.groups_state[g]["mode"] != "OFF")
    ]


def validate(node, changes):
    """Validate the proposed final state, so swapping two active groups works."""
    if node.device_id not in catalog.TX and node.shoot_mode != "ONE":
        raise ValueError("该设备不支持主控群拍")
    if node.single_contact:
        if (
            node.device_id not in catalog.IT30
            or node.firmware_mode != "patched"
            or not node.gr_enabled
        ):
            raise ValueError("当前版本无已验证的 Gr 单触点入口")
        if node.shoot_mode != "ONE" or node.sync_mode == "HSS":
            raise ValueError("单触点模式不能使用群拍或高速同步")
        if node.mode not in ("M", "OFF") or any(
            v["mode"] not in ("M", "OFF") for v in node.groups_state.values()
        ):
            raise ValueError("请先将各组切换到手动或关闭")
    rule = limits(node)
    if node.device_id not in catalog.TX:
        return
    if any(
        node.groups_state[g]["mode"] != "OFF"
        for g in changes
        if g not in node.selected_groups
    ):
        raise ValueError("请先选择此组")
    new_ttl = [g for g in changes if node.groups_state[g]["mode"] == "TTL"]
    if not new_ttl:
        return
    if rule is None or any(g not in rule["selectable"] for g in new_ttl):
        raise ValueError("当前版本、组件或同步方式不支持该 TTL 组")
    if (
        sum(node.groups_state[g]["mode"] == "TTL" for g in rule["effective"])
        > rule["simultaneous"]
    ):
        raise ValueError("请先释放一个 TTL 位置")


def require_ttl(node, group):
    profile = limits(node)
    if (
        node.single_contact
        or not profile
        or group not in node.selected_groups
        or group not in profile["selectable"]
    ):
        raise ValueError("当前组不能使用 TTL")
    if group in profile["effective"] and node.groups_state[group]["mode"] != "TTL":
        used = sum(node.groups_state[g]["mode"] == "TTL" for g in profile["effective"])
        if used >= profile["simultaneous"]:
            raise ValueError("请先释放一个 TTL 位置")


def reading(value):
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("测光数据必须使用有效的 EV 数值") from exc


def targets(node, params, sync):
    """Accept raw, uncompensated readings or final wire levels. Never add FEC twice."""
    for key in ("meter_ev", "input_ev", "e5"):
        values = params.get(key, {})
        if not isinstance(values, dict):
            raise ValueError("按组提供主闪数据")
        if key != "input_ev":
            groups(list(values))
    profile = limits(node, sync)
    if node.single_contact or not profile:
        return {}
    modes = {g: node.groups_state[g]["mode"] for g in node.selected_groups}
    by_slot = params.get("input_ev", {})
    by_group = params.get("meter_ev", {})
    if by_slot and by_group:
        raise ValueError("输入位置与分组读数不能混用")
    if by_slot and "shared" in by_slot and len(by_slot) > 1:
        raise ValueError("共用参考与分位置读数不能混用")
    mapping = (
        ttl_groups.sources(node.device_id, modes, profile, shared="shared" in by_slot)
        if by_slot
        else {}
    )
    targets = {}
    for group in profile["effective"]:
        if modes.get(group) != "TTL":
            continue
        if protocol(node) == "linear" and group in params.get("e5", {}):
            targets[group] = exposure.Target.linear(params["e5"][group])
            continue
        if by_slot:
            slot = mapping[group]
            if slot not in by_slot:
                continue
            sample = by_slot[slot]
        elif group in by_group:
            slot, sample = group, by_group[group]
        else:
            continue
        fec = reading(node.groups_state[group]["ttl_comp"])
        targets[group] = exposure.Target.metered(
            reading(sample), fec, source=slot if by_slot else "meter"
        )
    return targets


def manual_code(node, code):
    """Resolve an addressed M value. A local OFF sentinel is never a pulse."""
    did = node.device_id
    floor = 90 - node.min_power_tenths
    od = node.max_power_tenths > 90
    fallback = 0
    if (
        node.firmware_mode == "patched"
        and did in catalog.DOT | catalog.V480 | catalog.V100
    ):
        compact = did in catalog.V480 | catalog.V100
        if (100 if compact else 130) < code < exposure.OVERDRIVE:
            return exposure.OFF
        floor = min(floor, node.receiver_floor)
        od = od and node.receiver_od
        if compact:
            fallback = exposure.OFF
    elif 130 < code < exposure.OVERDRIVE:
        return None
    return exposure.receive_manual(
        code, floor=floor, overdrive=od, unsupported_od=fallback
    )


def receive(node, raw):
    if not isinstance(raw, list) or any(not isinstance(x, str) for x in raw):
        raise ValueError("请提供本次主闪准备阶段的十六进制报文")
    if node.device_id not in catalog.RX or node.wireless_mode != "RX":
        raise ValueError("需要可接收 TTL 的接收端")
    allowed = ttl_groups.receive_groups(node.device_id)
    standard = node.radio_state()["effective"]["ttl_receive"] != "auto"
    frames = [bytes.fromhex(item) for item in raw]
    return exposure.choose_measurement(
        frames,
        address=exposure.group_address(node.group),
        standard_only=standard,
        allowed=allowed,
    )


def group_payloads(node, groups, sync=None):
    """Send this controller's own settings. OFF must not revive a previous M level."""
    frames = []
    rule = limits(node, sync)
    for g in groups:
        row = node.groups_state[g]
        mode = row["mode"]
        if mode == "TTL" and (not rule or g not in rule["effective"]):
            mode = "OFF"
        frames.append(wire.encode_mode_frame(g, mode))
        if mode == "M":
            frames.append(wire.encode_power_frame(g, row["power_tenths"]))
    return frames


def _prepare(node, params, sync):
    if node.wireless_mode != "TX" or node.single_contact:
        raise ValueError("需要数字主控模式")
    samples = targets(node, params, sync)
    allowed = "BCDEF" if node.shifted_groups else "ABCDE"
    return node.meter.prepare(samples, sync, protocol(node), allowed=allowed)


_FIRE_CMDS = {
    "test_fire": wire.CMD_TEST_FIRE,
    "test": wire.CMD_TEST_FIRE,
    "shutter_fire": wire.CMD_SHUTTER_FIRE,
    "hss_fire": wire.CMD_HSS_FIRE,
    "preflash": wire.CMD_PREFLASH,
    "multi_fire": wire.CMD_MULTI_FIRE,
}

EXPOSURE_ACTIONS = {
    *_FIRE_CMDS,
    "test_flash",
    "tcm_convert",
    "prepare_exposure",
    "cancel_exposure",
}


def dispatch(node, act, p):
    result = {"action": act}
    tx_burst = []
    if act == "prepare_exposure":
        result["sequence"] = _prepare(node, p, node.sync_mode)
    elif act == "cancel_exposure":
        result["cancelled"] = node.meter.cancel(p.get("sequence"))
    elif act in _FIRE_CMDS:
        # 热靴灯只有 2.4G TX 模式可以引闪其他节点，test_flash 始终仅本机试闪。
        if node.wireless_mode != "TX":
            if act not in ("test_fire", "test"):
                raise ValueError("无线引闪需要 2.4G TX 模式")
            node.flash_count += 1
            result["flash_count"] = node.flash_count
            if node.led_flash_mode:
                result.update(node._trigger_led_pulse())
        else:
            if node.single_contact and (
                act in ("hss_fire", "preflash", "multi_fire") or "sequence" in p
            ):
                raise ValueError("单触点仅支持手动触发")
            cmd_code = _FIRE_CMDS[act]
            arg0 = 0
            arg1 = 0
            if act == "shutter_fire" and node.sync_mode == "HSS":
                cmd_code = wire.CMD_HSS_FIRE
            elif act == "multi_fire":
                arg0 = max(1, min(40, int(p.get("times", node.multi_times))))
                arg1 = max(1, min(100, int(p.get("hz", node.multi_hz))))
                node.multi_times = arg0
                node.multi_hz = arg1
            sync = "HSS" if cmd_code == wire.CMD_HSS_FIRE else node.sync_mode
            shutter = act in ("shutter_fire", "hss_fire")
            digital = shutter and not node.single_contact
            resend = []
            if shutter and (node.shoot_mode == "ALL" or node.pending_manual):
                resend = [
                    g
                    for g in sync_groups(node)
                    if node.shoot_mode == "ALL"
                    or (
                        g in node.pending_manual and node.groups_state[g]["mode"] == "M"
                    )
                ]
            if (
                shutter
                and not digital
                and (
                    p.get("ready", True) is not True or p.get("main", True) is not True
                )
            ):
                return {"result": {"action": act, "ignored": "no_main"}, "tx_burst": []}
            if digital:
                fired = set(groups(p["fired"])) if "fired" in p else None
                if "sequence" in p:
                    seq = p["sequence"]
                    if type(seq) is not int or node.meter.pending != seq:
                        return {
                            "result": {"action": act, "ignored": "stale"},
                            "tx_burst": [],
                        }
                    if node.meter.pending_sync != sync:
                        node.meter.cancel(seq)
                        return {
                            "result": {"action": act, "ignored": "sync"},
                            "tx_burst": [],
                        }
                else:
                    seq = _prepare(node, p, sync)
                if p.get("ready", True) is not True or p.get("main", True) is not True:
                    node.meter.cancel(seq)
                    return {
                        "result": {"action": act, "ignored": "no_main"},
                        "tx_burst": [],
                    }
                if fired is None:
                    fired = set(node.meter.staged)
            payload = wire.encode_short_frame(cmd_code, arg0=arg0, arg1=arg1)
            for frame in group_payloads(node, resend, sync):
                tx_burst.extend(node.build_tx_burst(frame, kind="prop"))
            tx_burst.extend(node.build_tx_burst(payload, kind="short"))
            if shutter:
                node.pending_manual = frozenset()
            if digital:
                result["sequence"] = seq
                result["metered"] = sorted(node.meter.staged.keys() & fired)
                node.meter.finish(seq, main=True, ready=True, fired=fired)
            result["payload_hex"] = payload.hex().upper()
            result["sync_mode"] = sync
            if node.led_flash_mode:
                pulse_info = node._trigger_led_pulse()
                result.update(pulse_info)
                target_grp = str(p.get("group") or "ALL").upper()
                pulse_payload = wire.encode_prop_frame(
                    target_grp, wire.PROP_LED_DIM, pulse_info["led_last_restore_dim"]
                )
                tx_burst.extend(
                    node._build_tagged_tx_burst(
                        pulse_payload,
                        kind="prop",
                        primary_tag="led_flash_pulse",
                        compat_tag="led_flash_pulse_compat",
                    )
                )
                result["led_pulse_payload_hex"] = pulse_payload.hex().upper()
            node.tx_count += len(tx_burst)
    elif act == "test_flash":
        node.flash_count += 1
        result["flash_count"] = node.flash_count
        if node.led_flash_mode:
            result.update(node._trigger_led_pulse())
    elif act == "tcm_convert":
        req_grp = str(p.get("group") or "").strip().upper()
        if req_grp and req_grp not in (*wire.GROUP_NAMES, "ALL"):
            raise ValueError("无效组地址")
        convert_groups = (
            [req_grp]
            if req_grp in wire.GROUP_NAMES
            else [
                gk
                for gk in wire.GROUP_NAMES
                if node.groups_state[gk].get("mode") == "TTL"
            ]
        )
        converted = []
        emitted_hex_tcm: list[str] = []
        for gk in convert_groups:
            entry = node.groups_state[gk]
            shot = node.meter.lookup(gk, node.sync_mode, protocol(node))
            if entry["mode"] != "TTL" or shot is None:
                continue
            m_tenths = 90 - shot.command.manual()
            if not node.min_power_tenths <= m_tenths <= node.max_power_tenths:
                continue
            node.meter.clear(gk)
            entry["mode"] = "M"
            entry["power_tenths"] = m_tenths
            entry["power"] = wire.format_power(m_tenths)
            entry["ttl_comp"] = 0.0
            converted.append(
                {
                    "group": gk,
                    "source": shot.command.source,
                    "mode": "M",
                    "power": entry["power"],
                    "power_tenths": m_tenths,
                }
            )
            if node.kind == "trigger":
                p_m = wire.encode_mode_frame(gk, "M")
                p_p = wire.encode_power_frame(gk, m_tenths)
                tx_burst.extend(node.build_tx_burst(p_m, kind="prop"))
                tx_burst.extend(node.build_tx_burst(p_p, kind="prop"))
                emitted_hex_tcm.extend([p_m.hex().upper(), p_p.hex().upper()])
        if converted and (node.group in convert_groups or node.group == "ALL"):
            node._sync_active_trigger_mirror(converted[0]["group"])
        if tx_burst:
            node.tx_count += len(tx_burst)
        node.tcm_last = (
            {"ts": round(time.time() * 1000), "converted": converted}
            if converted
            else None
        )
        if not converted:
            result["reason"] = "需要该组在当前协议和同步方式下的有效主闪指令"
        result.update(
            {
                "converted": converted,
                "tcm_last": node.tcm_last,
                "payloads_hex": emitted_hex_tcm,
                "groups_state": node._export_groups_state(),
            }
        )
    return {"result": result, "tx_burst": tx_burst}
