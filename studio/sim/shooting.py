"""Per-node setup and shutter replay. Does not infer physical light output."""

from __future__ import annotations

import math
import time
from dataclasses import replace
from fractions import Fraction

import exposure
import feature_catalog as catalog
import ttl_groups
import x5_link

from . import protocol as wire

PICKER = "ABCDEF123"
MULTI_SETTINGS = {"multi_times": (1, 40), "multi_hz": (1, 100)}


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
    selected = groups(raw, PICKER if node.device_id in catalog.X3 else exposure.GROUPS)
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
        node.packet_layout,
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
        packet_layout=node.packet_layout,
        shifted=node.shifted_groups,
    )


def manual_layout(device_id, mount=None):
    if device_id in catalog.X3:
        # The X3 panel reserves 0 and 4–9. Its BC filter
        # replaces a manual power request for those rows with OFF.
        return PICKER
    if device_id in catalog.X5:
        return x5_link.groups(device_id, mount)
    if device_id == "v860iin_g3":
        return "ABC"
    return exposure.GROUPS


def original_x2t_ceiling(did, firmware_mode):
    """The stock M maximum is the same even when C.Fn STEP changes."""
    if firmware_mode == "original" and did in catalog.X2T:
        return wire.parse_power("1/1")
    return None


def original_studio_head_bounds(did):
    # These four image-backed head adapters were checked on their OEM dials.
    if did in {"ad300proii", "ad400proii", "ad600proii", "ad600bmii"}:
        return wire.parse_power("1/512"), wire.parse_power("1/1")
    return None


def manual_ranges(did, normalized, *, firmware_mode="patched"):
    """Return local and external panel bounds, independent of the RX clamp.

    Only the external LOW switch on the Gr and X5 hosts reaches BC 130.
    BC FE represents a single request even on a build with a 1.3 ceiling.
    """
    stock_head = original_studio_head_bounds(did) if firmware_mode == "original" else None
    if stock_head is not None:
        return stock_head, stock_head
    if did in catalog.TRIGGERS:
        if "min_power" in normalized:
            value = normalized["min_power"]
            low = wire.parse_power("1/" + ("512" if value == "stock" else value))
        elif normalized.get("unlock_1024") is False:
            low = 20 if did in catalog.X1T else 10
        else:
            low = -10
        od = normalized.get("overdrive_11", True) and normalized.get("overdrive_level") != "off"
    elif did in catalog.LAMPS:
        floor, od = catalog.manual_receiver(did, normalized)
        low = 90 - floor
    else:
        # No local flash output on an external receiver.
        low, od = -10, True
    maximum = original_x2t_ceiling(did, firmware_mode)
    head = (low, maximum if maximum is not None else (91 if od else 90))
    external = head
    if did in catalog.X5 or (did in catalog.IT30 | catalog.V100 and normalized.get("tx_gr_scroll")):
        external = (-40, 91)
    return head, external


def ordinary_all_step_blocked(node, groups, delta):
    """Match the X3 Pro native ALL dial without compressing group ratios."""
    if (node.device_id not in catalog.X3_PRO or node.firmware_mode != "patched"
            or node.key_enabled or node.rf_id == 99 or not delta):
        return False
    low, high = node.group_bounds
    edge = high if delta > 0 else low
    return any(row["power_tenths"] == edge or not low <= row["power_tenths"] <= high
               for group in groups if (row := node.groups_state[group])["mode"] == "M")


def check_panel_group(device_id, group):
    if device_id in catalog.X3 and group != "ALL" and group not in PICKER:
        raise ValueError("X3 面板只能选择 A–F 和 1–3 组")


def sync_groups(node, *, include_off=True):
    """Do not replay an undocked host or rows outside the linked radio layout."""
    mount = None
    if node.device_id in catalog.X5:
        profile = limits(node)
        if not profile:
            raise ValueError("请先选择配对卡口或 X5 子镜像")
        mount = profile["mount"]
    layout = manual_layout(node.device_id, mount)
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
        if node.firmware_mode != "patched" or not node.build_caps["center_input"]:
            raise ValueError("当前版本没有可用的热靴单触点入口")
        if node.shoot_mode != "ONE" or node.sync_mode == "HSS":
            raise ValueError("单触点模式不能使用群拍、应用控制或高速同步")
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
    for key in ("meter_ev", "input_ev", "e5", "b9"):
        values = params.get(key, {})
        if not isinstance(values, dict):
            raise ValueError("按组提供主闪数据")
        if key != "input_ev":
            groups(list(values))
    profile = limits(node, sync)
    if node.single_contact:
        raise ValueError("单触点仅支持手动功率")
    targets = {}
    if "local_ev" in params:
        if node.device_id not in catalog.DUAL or node.mode != "TTL" or node.x5_sha256:
            raise ValueError("当前没有可测光的本机灯头")
        local = exposure.Target.metered(
            reading(params["local_ev"]),
            reading(node.local_fec),
            included=params.get("local_fec_included", False),
            source="head",
        )
        if profile and node.build_caps["linear_head"] and protocol(node) == "linear":
            scale = catalog.head_scale(node.device_id, profile["mount"], sync == "HSS")
            local = replace(local, ev=scale.effective(local.ev))
        targets[exposure.LOCAL] = local
    if node.wireless_mode != "TX" or not profile:
        return targets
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
    included = set(groups(params.get("fec_included", [])))
    for group in profile["effective"]:
        if modes.get(group) != "TTL":
            continue
        fec = reading(node.groups_state[group]["ttl_comp"])
        if protocol(node) == "linear" and group in params.get("e5", {}):
            level = exposure.Target.linear(params["e5"][group])
            targets[group] = exposure.Target.metered(
                level.requested,
                fec,
                included=True,
                source="E5",
                standard_byte=params.get("b9", {}).get(group),
            )
            continue
        if group in params.get("b9", {}):
            if node.device_id in catalog.IT30:
                value = exposure.b9_ev_it30(
                    params["b9"][group], profile["mount"], sync == "HSS"
                )
            elif (node.device_id == "it32_wz" and protocol(node) == "standard"
                  and group in by_group and group in included):
                # WZ can replay a recorded standard byte paired with a
                # final reading. The byte alone has no shared EV scale.
                value = reading(by_group[group])
            else:
                raise ValueError("该版没有此 B9 标定，请提供分组 EV")
            targets[group] = exposure.Target.metered(
                value,
                fec,
                included=True,
                source="B9",
                standard_byte=params["b9"][group],
            )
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
        targets[group] = exposure.Target.metered(
            reading(sample),
            fec,
            included=group in included,
            source=slot if by_slot else "meter",
        )
    return targets


def zoom_stop(value):
    if type(value) is not int or not 0 <= value <= 200:
        raise ValueError("变焦值应为 0（自动）或不超过 200 的正整数")
    return min(catalog.ZOOM_STOPS[1:], key=lambda z: abs(z - value)) if value else 0



def zoom_groups(node, menu=False):
    """The selectable group rows of this simulator surface."""
    if menu or node.device_id in catalog.MENU_ZOOM:
        return [] if node.x5_sha256 else list(catalog.HEAD_ROWS[node.device_id])
    # iT32 and iT32R publish B2 from the host's full zoom bank. Only
    # the X5 power request is limited to the docked component's slots.
    layout = node.selected_groups if node.device_id in catalog.IT32 else sync_groups(node)
    if node.device_id in catalog.X3:
        layout = [g for g in layout if g in PICKER]
    elif node.device_id in catalog.V480:
        layout = [g for g in layout if g in ("ABCDE" if node.device_id.endswith("c") else "ABCD")]
    return list(layout)


def zoom_controls(node):
    groups = zoom_groups(node)
    if node.device_id == "it32_wz":
        mode = "temporary"
        values = {g: node.light_editor.zoom.get(g, 0) for g in groups}
    elif node.device_id in catalog.MENU_ZOOM:
        mode = "single"
        values = {}
    else:
        mode = "stored"
        values = {g: node.groups_state[g]["zoom"] for g in groups}
    return {"groups": groups, "stops": catalog.ZOOM_STOPS, "mode": mode,
            "values": values, "lens": node.zoom_mm}


def zoom_edit(node, params):
    """Edit the selected groups without overwriting the camera focal length.

    A zero setting follows the current lens. No focal length is transmitted
    until one is known. Address automatic rows separately to keep manual
    overrides and unselected groups intact.
    """
    if node.wireless_mode != "TX" or "set_zoom" not in node.supported_actions():
        raise ValueError("当前角色不支持逐组变焦")
    if node.device_id in catalog.MENU_ZOOM or (
        node.device_id in catalog.IT32 and params.get("source") == "menu"
    ):
        if node.x5_sha256:
            raise ValueError("分离的 X5 没有灯体变焦设置页")
        group = params.get("group")
        value = params.get("zoom_mm")
        if (not isinstance(group, str) or len(group) != 1
                or group not in zoom_groups(node, menu=True)
                or type(value) is not int or value not in catalog.ZOOM_STOPS):
            raise ValueError("在变焦设置页选择一个远程组和一个可用的焦距档位")
        if node.meter.pending is not None:
            raise ValueError("拍摄准备中不能发送单组变焦")
        if node.device_id == "it32_wz":
            editor = node.light_editor
            if value:
                editor.zoom[group] = value
            else:
                editor.zoom.pop(group, None)
            editor.next_zoom = ord(group) - ord("A")
        return value, [wire.encode_prop_frame(group, wire.PROP_ZOOM, value)]
    layout = zoom_groups(node)
    group = params.get("group", "ALL")
    selected = layout if group == "ALL" else [group]
    if not selected or any(g not in layout for g in selected):
        raise ValueError("变焦组超出当前主控范围")
    current = node.groups_state[selected[0]]["zoom"]
    stops = catalog.ZOOM_STOPS
    value = (zoom_stop(params["zoom_mm"]) if params.get("zoom_mm") is not None
             else stops[(stops.index(current) + 1) % len(stops)])
    effective = value or node.zoom_mm
    frames = []
    for g in selected:
        row = node.groups_state[g]
        row["zoom"] = value
        if row["mode"] in ("M", "TTL") and effective:
            frames.append(wire.encode_prop_frame(g, wire.PROP_ZOOM, effective))
    return value, frames


def manual_code(node, code):
    """Resolve an addressed request to the native display detent."""
    if 130 < code < exposure.OVERDRIVE:
        return None
    if node.firmware_mode != "patched":
        return exposure.receive_manual(
            code, floor=90 - node.min_power_tenths, overdrive=node.max_power_tenths > 90
        )
    if node.receiver_floor is None:
        return None
    local = exposure.receive_manual(code, floor=node.receiver_floor, overdrive=node.receiver_od)
    if local <= 130 and node.device_id in catalog.RX_THIRDS:
        third = (local * 3 + 1) // 10
        return (third * 10 + 1) // 3
    return local


def receive(node, raw):
    if not isinstance(raw, list) or any(not isinstance(x, str) for x in raw):
        raise ValueError("请提供本次主闪准备阶段的十六进制报文")
    if node.device_id not in catalog.RX or node.wireless_mode != "RX":
        raise ValueError("需要可接收 TTL 的接收端")
    allowed = ttl_groups.receive_groups(node.device_id, original=node.firmware_mode == "original")
    standard = node.radio_state()["effective"]["ttl_receive"] != "auto"
    frames = [bytes.fromhex(item) for item in raw]
    return exposure.choose_measurement(
        frames,
        address=exposure.group_address(node.group),
        standard_only=standard,
        allowed=allowed,
    )


def fec_payloads(node, group, *, idle):
    """Build display updates separately from the metering transaction.

    The three iT32 hosts queue a mode refresh and an E6 when idle.
    Do not add one to a shutter burst. Other Studio adapters keep the
    D2 display control, which does not establish native E6 support.
    """
    row = node.groups_state[group]
    if row["mode"] != "TTL" or node.wireless_mode != "TX":
        return []
    if node.build_caps["fec_echo"] != "E6":
        return (
            [wire.encode_fec_frame(group, row["ttl_comp"])]
            if idle and node.kind == "trigger"
            else []
        )
    if not idle or node.x5_sha256 or not node.mount or group not in "ABCD":
        return []
    if group not in limits(node)["effective"]:
        return []
    frames = [wire.encode_mode_frame(group, "TTL")]
    if protocol(node) == "linear":
        frames.append(wire.encode_fec_frame(group, row["ttl_comp"], echo=True))
    elif node.device_id == "it32_wz":
        return []
    return frames


def group_payloads(node, groups, sync=None, *, idle=False):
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
        elif mode == "TTL" and node.build_caps["fec_echo"] == "E6" and idle:
            frames.extend(
                f for f in fec_payloads(node, g, idle=idle) if f[2] != wire.PROP_MODE
            )
    return frames


EXPOSURE_ACTIONS = {
    "test",
    "test_fire",
    "shutter_fire",
    "hss_fire",
    "preflash",
    "multi_fire",
    "test_flash",
    "tcm_convert",
    "begin_exposure",
    "contact_fire",
    "app_fire",
    "prepare_exposure",
    "cancel_exposure",
}


def _ignored(act, reason):
    return {"result": {"action": act, "ignored": reason}, "tx_burst": []}


def _head(node):
    return (
        node.device_id in catalog.DUAL
        and not node.x5_sha256
        and node.wireless_mode in ("ONCAM", "TX")
    )


def _ready(node, params, *, remote, local):
    if (
        not all(params.get(k, True) is True for k in ("ready", "main"))
        or params.get("busy", False) is not False
    ):
        return exposure.Edge(False, False)
    fired = frozenset(groups(params["fired"])) if "fired" in params else None
    return exposure.Edge(
        local
        and node.mode != "OFF"
        and node.head_ready
        and not node.protected
        and params.get("local_ready", True) is True,
        remote and params.get("radio_ready", True) is True,
        fired,
    )


def _refresh(node, sync):
    if node.shoot_mode == "APP":
        return []
    if node.shoot_mode == "ALL" or node.restore_after_multi:
        return group_payloads(node, sync_groups(node), sync)
    if node.pending_manual:
        dirty = [
            g
            for g in sync_groups(node)
            if g in node.pending_manual and node.groups_state[g]["mode"] == "M"
        ]
        return group_payloads(node, dirty, sync)
    return []


def _report(samples):
    # Compensation echo is metadata, never an input to a second adjustment.
    return {
        g: dict(
            source=t.source,
            requested_ev=str(t.requested),
            effective_ev=str(t.ev),
            display_fec=str(t.compensation),
            applied_fec=str(0 if t.included else t.compensation),
            included=t.included,
            manual_code=t.manual(),
        )
        for g, t in samples.items()
    }


def _protocol_tag(node, sync):
    mount = limits(node, sync)["mount"]
    # E0 is a protocol tag, not the C0 camera number. The P variants
    # of X2T and V1 share 0x60 with L, while XPro P and TT350 P use 0x70.
    family = 6 if node.device_id in ("x2tp", "v1p") else "CSNFOLP".index(mount) + 1
    return family << 4


def _wz_digital(node, sync, seq):
    """Project the WZ digital shutter onto selected Studio groups.

    Keep the camera identification and the short HSS strobe on the
    native bench. Both ONE and ALL open a fresh B3/B4 exposure. ONE
    interleaves active manual levels with the metered groups. ALL
    refreshes the entire bank and broadcasts zoom before metering.
    """
    rule = limits(node, sync)
    prefix, bank, readings = [], [], []
    all_shoot = node.shoot_mode == "ALL"
    for group in sync_groups(node):
        row = node.groups_state[group]
        mode = row["mode"]
        if mode == "TTL" and group not in rule["effective"]:
            mode = "OFF"
        select = wire.encode_mode_frame(group, "TTL" if mode == "TTL" else "M")
        if all_shoot:
            bank.append(select)
        elif rule["mount"] == "S" or node.restore_after_multi:
            prefix.append(select)
        if mode == "M":
            bank.append(wire.encode_power_frame(group, row["power_tenths"]))
        elif mode == "OFF" and (all_shoot or node.restore_after_multi):
            bank.append(wire.encode_mode_frame(group, "OFF"))
        elif mode == "TTL" and seq is not None and group in node.meter.staged:
            target = readings if all_shoot else bank
            target.extend(_metered(node, group, node.meter.staged[group], sync))
    if all_shoot:
        # Keep the native single-frame slot. Broadcast resumes when the last
        # manual row returns to AUTO. Other rows follow the lens in rotation.
        editor = node.light_editor
        target = "ALL"
        if editor.zoom:
            target = "ABCD"[editor.next_zoom]
            editor.next_zoom = (editor.next_zoom + 1) % (4 if rule["mount"] == "C" else 3)
        bank.append(wire.encode_prop_frame(target, wire.PROP_ZOOM, editor.zoom.get(target, node.zoom_mm)))
    return [
        *prefix,
        wire.encode_prop_frame("ALL", wire.PROP_PREPARE, int(sync == "HSS")),
        *bank,
        *readings,
        wire.encode_prop_frame("ALL", wire.PROP_PREPARED, 2),
    ]


def _metered(node, group, shot, sync, *, early_header=False):
    """Encode only measurements supplied for this group."""
    direct = shot.protocol == "linear" and shot.command.source != "B9"
    x3 = node.device_id in catalog.X3 | catalog.X3_PRO
    # TT350/V350 select normal or HSS from E0, independently of B3.
    # Dot-matrix speedlights put it after the standard byte.
    marker = None
    if direct and not early_header:
        marker = wire.encode_prop_frame("ALL", 0xE0, _protocol_tag(node, sync) | int(sync == "HSS"))
        if node.device_id not in catalog.DOT:
            yield marker
    # X3 linear mode sends E5 alone. A standard-only lamp has no
    # eligible measurement, even if the caller supplied both bytes.
    if shot.command.standard_byte is not None and not (direct and x3):
        yield wire.encode_prop_frame(group, wire.PROP_STANDARD, shot.command.standard_byte)
    if direct:
        if marker is not None and node.device_id in catalog.DOT:
            yield marker
        yield wire.encode_prop_frame(group, wire.PROP_LINEAR, shot.command.linear_byte())


def _radio_levels(node, seq):
    """Only encode known levels. Standard EV readings do not imply a
    calibration for the bytes used by every camera family.
    """
    if seq is None:
        return []
    frames = []
    sync = node.meter.pending_sync
    x3 = node.device_id in catalog.X3 | catalog.X3_PRO
    # F/O only encode the HSS boolean. A delayed ordinary edge keeps
    # the ordinary early header, without inventing a curtain bit.
    early_header = x3 or node.device_id in {"v100f", "v100o"}
    for group, shot in node.meter.staged.items():
        if group == exposure.LOCAL:
            continue
        frames.extend(_metered(node, group, shot, sync, early_header=early_header))
    if not frames:
        return []
    header = []
    if early_header and node.meter.protocol == "linear":
        # The main header carries the camera protocol
        # (distinct from the receiver's C0 profile) and curtain. Keep
        # optional Gr / camera FEC telemetry out of inferred EV samples.
        marker = "FRONT" if sync == "REAR" and not x3 else sync
        flags, code = {"FRONT": (0, 0x3D), "REAR": (4, 0x2D), "HSS": (1, 0x25)}[marker]
        header = [
            wire.encode_prop_frame("ALL", 0xE0, _protocol_tag(node, sync) | flags),
            wire.encode_prop_frame("ALL", 0xE1, code),
        ]
    return [
        *header,
        wire.encode_prop_frame("ALL", wire.PROP_PREPARE, int(sync == "HSS")),
        *frames,
        wire.encode_prop_frame("ALL", wire.PROP_PREPARED, 2),
    ]


def _train(node, times, hz):
    # Forward only the currently enabled groups. Never treat FE as
    # a pulse duration or reuse a value cached by another transmitter.
    frames = [
        wire.encode_prop_frame("ALL", wire.PROP_PREPARE, 0),
        wire.encode_mode_frame("ALL", "MULTI"),
    ]
    for g in sync_groups(node):
        row = node.groups_state[g]
        power = wire.encode_power_byte(row["power_tenths"])
        if row["mode"] == "OFF" or power > 90:
            power = exposure.OFF
        frames.append(wire.encode_prop_frame(g, wire.PROP_MULTI_POWER, power))
    frames.extend(
        (
            wire.encode_prop_frame("ALL", wire.PROP_MULTI_COUNT, times),
            wire.encode_prop_frame("ALL", wire.PROP_MULTI_HZ, hz),
            wire.encode_prop_frame("ALL", wire.PROP_PREPARED, 2),
        )
    )
    return frames


def _predischarge(node, sync):
    rule = limits(node, sync)
    if not rule:
        return []
    selected = [
        g
        for g in sync_groups(node)
        if g in rule["effective"] and node.groups_state[g]["mode"] == "TTL"
    ]
    # Direct each TTL preflash so an inactive or hidden group stays dark.
    return [
        frame
        for g in selected
        for frame in (
            wire.encode_mode_frame(g, "TTL"),
            wire.encode_prop_frame(g, wire.PROP_PREPARED, 1),
        )
    ]


def _dispatch(node, act, params, edge, sync, *, sequence=None, kind="main"):
    result = {"action": act, "sync_mode": sync, "source": kind}
    bursts = []
    if not edge.local and not edge.remote:
        return _ignored(act, "no_main")
    multi = kind == "multi"
    times = params.get("times", node.multi_times) if multi else 1
    hz = params.get("hz", node.multi_hz) if multi else 1
    rear_ms = 0
    if kind in ("main", "app", "center") and sync == "REAR":
        rear_ms = (
            node.meter.window - exposure.MAX_PREPARATION_MS
            if sequence is not None
            else params.get("rear_ms", 0)
        )
    pulses = exposure.pulses(
        {"multi": "MULTI", "test": "TEST", "preflash": "PREFLASH"}.get(kind, sync),
        times=times,
        hz=hz,
        rear_ms=rear_ms,
        cancel_us=params.get("cancel_us"),
    )
    if not pulses:
        if sequence is not None:
            node.meter.cancel(sequence)
        return _ignored(act, "cancelled")
    if multi:
        node.multi_times, node.multi_hz = times, hz
    result.update(
        local_pulses_us=list(pulses) if edge.local else [],
        remote_pulses_us=list(pulses) if edge.remote else [],
    )
    if edge.remote:
        refresh = kind in ("main", "center") and node.shoot_mode != "APP"
        if kind == "preflash":
            setup = _predischarge(node, sync)
            payload = None
            if not setup:
                result["remote_pulses_us"] = []
        elif multi:
            setup = _train(node, len(pulses), hz)
            payload = wire.encode_short_frame(wire.CMD_SHUTTER_FIRE)
            node.restore_after_multi = True
        elif kind == "main" and node.device_id == "it32_wz":
            setup = _wz_digital(node, sync, sequence)
            payload = wire.encode_short_frame(wire.CMD_SHUTTER_FIRE)
        else:
            setup = _refresh(node, sync) if refresh else []
            levels = _radio_levels(node, sequence)
            if sync == "HSS" and not levels and kind == "main":
                levels = [
                    wire.encode_prop_frame("ALL", wire.PROP_PREPARE, 1),
                    wire.encode_prop_frame("ALL", wire.PROP_PREPARED, 2),
                ]
            setup.extend(levels)
            payload = wire.encode_short_frame(
                wire.CMD_TEST_FIRE
                if kind in ("test", "center")
                else wire.CMD_SHUTTER_FIRE
            )
        for frame in setup:
            bursts.extend(node.build_tx_burst(frame, kind="prop"))
        if payload is not None:
            bursts.extend(node.build_tx_burst(payload, kind="short"))
        result.update(
            payload_hex=payload.hex().upper()
            if payload
            else (setup[-1].hex().upper() if setup else None),
            preparation=[f.hex().upper() for f in setup],
        )
        if refresh:
            node.pending_manual = frozenset()
            node.restore_after_multi = False
    if edge.local:
        node.flash_count += len(pulses)
        result["flash_count"] = node.flash_count
    if sequence is not None:
        fired = edge.selected(node.meter.staged)
        result.update(
            sequence=sequence,
            metered=sorted(fired),
            exposure=_report({g: node.meter.staged[g].command for g in fired}),
        )
        # A camera edge can still release a normal main after the native
        # reading expires. Only the X3 BA rear header extends that reading.
        d = node.device_id
        x3 = d in catalog.X3 | catalog.X3_PRO
        meter = node.meter
        now = params.get("now_ms")
        if x3 or d in catalog.XPRO_II | catalog.XPRO | catalog.TCM_HEAD:
            start = meter.started if d in catalog.TCM_HEAD else meter.armed_at
            late = ((exposure.tick(now) - start) & 0xFFFFFFFF) > 250
            if late and not (x3 and sync == "REAR" and meter.protocol == "linear"):
                fired = set()
            result["history_saved"] = sorted(fired)
        node.meter.finish(
            sequence, main=True, ready=True, fired=fired, now_ms=now
        )
    if edge.remote and node._remote_lighting():
        levels = node._light_pulses(params.get("group", "ALL"))
        if levels:
            result.update(node._trigger_led_pulse(next(iter(levels.values()))))
        for target, level in levels.items():
            pulse = wire.encode_prop_frame(target, wire.PROP_LED_DIM, level)
            bursts.extend(
                node._build_tagged_tx_burst(
                    pulse,
                    kind="prop",
                    primary_tag="led_flash_pulse",
                    compat_tag="led_flash_pulse_compat",
                )
            )
            result["led_pulse_payload_hex"] = pulse.hex().upper()
    elif edge.local and node.led_flash_mode and node.modeling_lamp:
        result.update(node._trigger_led_pulse())
    node.tx_count += len(bursts)
    return {"result": result, "tx_burst": bursts}


def _convert(node, params):
    requested = params.get("group", "ALL")
    scope = params.get("scope", "local" if node.wireless_mode == "ONCAM" else "groups")
    if scope not in ("local", "groups", "both") or (
        scope == "local" and "group" in params
    ):
        raise ValueError("请选择本机、外灯组或二者")
    group_keys = []
    if scope != "local" and node.wireless_mode == "TX":
        group_keys = [g for g in node.selected_groups if requested in ("ALL", g)]
    candidates = list(group_keys)
    if scope != "groups" and _head(node):
        candidates.insert(0, exposure.LOCAL)
    changed = []
    bursts = []
    sent = []
    for g in candidates:
        head = g == exposure.LOCAL
        row = None if head else node.groups_state[g]
        shot = node.meter.lookup(g, node.sync_mode, protocol(node))
        if shot is None or (node.mode if head else row["mode"]) != "TTL":
            continue
        code = 90 - shot.command.manual()
        low, high = node.local_bounds() if head else (node.min_power_tenths, node.max_power_tenths)
        if not low <= code <= high:
            continue
        power = wire.format_power(code)
        if head:
            node.mode, node.power_tenths, node.local_fec = "M", code, 0.0
        else:
            row.update(mode="M", power=power, power_tenths=code, ttl_comp=0.0)
            if node.shoot_mode != "APP":
                for payload in (
                    wire.encode_mode_frame(g, "M"),
                    wire.encode_power_frame(g, code),
                ):
                    sent.append(payload.hex().upper())
                    bursts.extend(node.build_tx_burst(payload, kind="prop"))
        changed.append(
            dict(
                group=g,
                sequence=shot.sequence,
                source=shot.command.source,
                mode="M",
                power=power,
                power_tenths=code,
            )
        )
        node.meter.clear(g)
    if changed:
        if node.kind == "trigger" and any(
            row["group"] == node.group for row in changed
        ):
            node._sync_active_trigger_mirror(node.group)
        node.tcm_last = {"ts": round(time.time() * 1000), "converted": changed}
    node.tx_count += len(bursts)
    result = dict(
        action="tcm_convert",
        native_paths=dict(node.build_caps["tcm"])
        if node.firmware_mode == "patched"
        else None,
        converted=changed,
        tcm_last=node.tcm_last,
        payloads_hex=sent,
        groups_state=node._export_groups_state(),
    )
    if not changed:
        result["reason"] = "需要对应灯头或组在当前协议和同步方式下的有效主闪指令"
    return {"result": result, "tx_burst": bursts}


def _digital(node, act, p, sync):
    meter = node.meter
    now = p["now_ms"]
    seq = p.get("sequence")
    proto = protocol(node)
    if "sequence" in p:
        if type(seq) is not int or meter.pending != seq:
            return _ignored(act, "stale")
        if (sync, proto) != (meter.pending_sync, meter.protocol):
            meter.cancel(seq)
            return _ignored(act, "sync")
    if act == "begin_exposure":
        if "sequence" in p:
            raise ValueError("新一轮不能复用上一轮的序号")
        seq = meter.begin(sync, proto, now_ms=now, rear_ms=p.get("rear_ms", 0))
        return {
            "result": dict(action=act, sequence=seq, phase="preparing"),
            "tx_burst": [],
        }
    if act == "prepare_exposure" or seq is None:
        try:
            samples = targets(node, p, sync)
            allowed = "BCDEF" if node.shifted_groups else "ABCDE"
            if seq is None:
                seq = meter.prepare(
                    samples,
                    sync,
                    proto,
                    allowed=allowed,
                    now_ms=now,
                    rear_ms=p.get("rear_ms", 0),
                )
                status = "armed"
            else:
                status = meter.arm(seq, samples, allowed=allowed, now_ms=now)
        except ValueError:
            meter.cancel(seq)
            raise
        if status == "armed" and act == "prepare_exposure":
            return {
                "result": dict(
                    action=act, sequence=seq, phase=status, exposure=_report(samples)
                ),
                "tx_burst": [],
            }
        if status not in ("armed", "dispatch"):
            return _ignored(act, status)
    if act != "prepare_exposure":
        edge = _ready(node, p, remote=node.wireless_mode == "TX", local=_head(node))
        status = meter.latch(seq, edge, now_ms=now)
        if status == "queued":
            return {
                "result": dict(action=act, sequence=seq, phase=status),
                "tx_burst": [],
            }
        if status != "dispatch":
            return _ignored(act, status)
    # A latched edge remains subject to the final readiness check. A lamp
    # becoming ready after it was rejected cannot resurrect that exposure.
    edge = meter.edge
    if act == "prepare_exposure":
        current = _ready(node, p, remote=edge.remote, local=edge.local)
        edge = exposure.Edge(current.local, current.remote, edge.fired)
        if not edge.local and not edge.remote:
            meter.cancel(seq)
            return _ignored(act, "no_main")
    try:
        return _dispatch(
            node,
            act,
            p,
            edge,
            sync,
            sequence=seq,
            kind="app" if node.shoot_mode == "APP" else "main",
        )
    finally:
        meter.cancel(seq)


def dispatch(node, act, p):
    if act == "tcm_convert":
        return _convert(node, p)
    if act == "cancel_exposure":
        return {
            "result": dict(action=act, cancelled=node.meter.cancel(p.get("sequence"))),
            "tx_burst": [],
        }
    p = {**p, "now_ms": exposure.tick(p.get("now_ms"))}
    remote = node.wireless_mode == "TX"
    local = _head(node)
    if act in ("test", "test_fire", "test_flash", "preflash", "multi_fire"):
        test = act in ("test", "test_fire", "test_flash")
        if not test and not (remote or local):
            raise ValueError("需要机顶或主控模式")
        if not test and node.single_contact:
            raise ValueError("单触点仅支持手动触发")
        if act == "test_flash":
            remote = False
        kind = "test" if test else "multi" if act == "multi_fire" else "preflash"
        edge = _ready(node, p, remote=remote, local=(not remote if test else local))
        node.meter.cancel()
        return _dispatch(
            node,
            act,
            p,
            edge,
            "FRONT" if kind == "multi" else node.sync_mode,
            kind=kind,
        )
    if not (remote or local):
        raise ValueError("无线引闪需要切换到无线发射模式")
    if node.device_id in catalog.X5 and limits(node) is None:
        raise ValueError("请先选择合体卡口或已同步的 X5")
    if node.single_contact:
        if act not in ("shutter_fire", "contact_fire") or "sequence" in p:
            raise ValueError("单触点仅支持手动触发")
        validate(node, ())
        # A contact level represents a physical closure. Calls without it
        # are separate logical shutter requests, as in the Studio controls.
        if "closed" in p:
            if type(p["closed"]) is not bool:
                raise ValueError("触点状态必须是布尔值")
            was_down = node.contact_down
            node.contact_down = p["closed"]
            if node.dock and node.dock.attached:
                node.dock.closed = node.contact_down
            if not node.contact_down:
                return _ignored(act, "open")
            if was_down:
                return _ignored(act, "duplicate")
        if node.dock and not node.dock.ready(node):
            return _ignored(act, "unconfirmed")
        edge = _ready(node, p, remote=remote, local=local)
        return _dispatch(node, act, p, edge, node.sync_mode, kind="center")
    if act == "contact_fire":
        raise ValueError("请先启用单触点")
    if act == "app_fire" and node.shoot_mode != "APP":
        raise ValueError("请先启用应用控制")
    sync = "HSS" if act == "hss_fire" else node.sync_mode
    return _digital(node, act, p, sync)


def _owner(frame):
    return frame.get("tx_node_id") or frame.get("tx_label"), frame.get("ar_tx_id")


def display_fec(node):
    if node.rx_echo is not None:
        return node.rx_echo[1]
    if node.device_id in catalog.DUAL and node.wireless_mode == "RX":
        return node.local_fec
    return node.ttl_comp


def receive_fec(node, frame, detail):
    info = frame["decoded"]
    group, key, raw = info["group"], info["prop_key_int"], info["prop_val"]
    if group != node.group or group == "ALL":
        return "none", "非本组回显"
    if key == wire.PROP_TTL_COMP:
        # D2 is a Studio control. Expose its requested value in the
        # trace only. A received control is not a native panel report.
        if raw <= 60 and node.device_id not in catalog.X5:
            detail.update(
                requested_fec=round((raw - 30) / 10.0, 1), applied_fec=0, source="D2"
            )
        return "none", "模拟补偿请求，保留接收端本地值"
    value = wire.decode_fec_echo(raw)
    if (
        node.build_caps["fec_echo"] != "E6"
        or node.mode != "TTL"
        or node.radio_state()["effective"]["ttl_receive"] != "auto"
        or node.firmware_mode != "patched"
        or group not in ("A", "B", "C", "D")
        or value is None
    ):
        return "none", "当前组或接收设置不支持此补偿回显"
    node.rx_echo = (_owner(frame), value, "E6")
    detail.update(ttl_comp=value, applied_fec=0, source="E6")
    return "display", f"TTL 补偿回显 {value:+.1f} EV"


def rx_prepare(node, frame):
    """Feed one already addressed, decoded radio property. Each lamp has
    its own preference, destination and pending measurement."""
    if node.device_id not in catalog.RX:
        return
    return node.rx_window.feed(
        bytes.fromhex(frame["payload_hex"]),
        address=exposure.group_address(node.group),
        standard_only=node.radio_state()["effective"]["ttl_receive"] != "auto",
        allowed=ttl_groups.receive_groups(node.device_id, original=node.firmware_mode == "original"),
        owner=_owner(frame),
        now_ms=frame.get("now_ms"),
    )


def rx_release(node, frame, detail):
    decoded = frame["decoded"]
    cmd = decoded["cmd_int"]
    if cmd == wire.CMD_TEST_FIRE and frame.get("usb_retry"):
        return "none", "同一 USB 引闪请求的补发帧"
    preflash = (
        decoded["kind"] == "prop"
        and decoded.get("prop_key_int") == wire.PROP_PREPARED
        and decoded.get("prop_val") == 1
    )
    main = cmd == wire.CMD_SHUTTER_FIRE
    train = node.mode == "MULTI" and cmd in (wire.CMD_TEST_FIRE, wire.CMD_SHUTTER_FIRE)
    window = node.rx_window
    level = None
    if main:
        owner = _owner(frame)
        if window.consumed or window.invalid or window.cancelled:
            return "none", "本轮准备已使用、取消或无效"
        if window.owner and window.owner[0] != owner:
            return "none", "另一机位的主闪不能使用本轮测光"
        if window.open or window.awaiting_main:
            return "none", "测光准备尚未完成"
        missing = node.mode == "TTL" and window.complete and window.sample is None
        # Close the bracket even if this lamp was OFF, busy or had no
        # eligible reading. A second RF copy cannot be a bare legacy D5.
        level = window.take(owner=owner, close=True)
        if missing:
            return "none", "本组没有可用的测光值"
    elif preflash:
        if node.mode != "TTL":
            return "none", "非 TTL 组忽略预闪"
    if node.mode == "OFF":
        return "none", "本机组处于 OFF 模式"
    if not node.head_ready or node.protected:
        if train and node.rx_multi.owner == _owner(frame):
            # Consume the failed preparation without memorising its power.
            node.rx_multi.clear()
        return "none", "灯头尚未就绪或受保护"
    if train:
        multi = node.rx_multi.take(_owner(frame), now_ms=frame.get("now_ms"))
        if multi is None:
            return "none", "本轮没有完整的频闪准备"
        power, times, hz = multi
        node.multi_times, node.multi_hz = times, hz
        node.power_tenths = wire.decode_power_byte(power)
        pulses = exposure.pulses("MULTI", times=times, hz=hz, received=True)
        detail.update(hz=hz, times=times, level=power)
    else:
        pulses = (0,)
    if preflash:
        detail["preflash"] = True
    if main:
        node.last_measurement = None
        if level is not None and node.mode == "TTL":
            key, value = level
            sample = dict(
                group=node.group,
                source=f"{key:02X}",
                value=value,
                display_fec=display_fec(node),
                display_source=node.rx_echo[2] if node.rx_echo else "local",
                applied_fec=0,
            )
            if key == 0xE5:
                sample["command_ev"] = str(exposure.Target.linear(value).ev)
            node.last_measurement = sample
            detail["measurement"] = sample.copy()
    node.flash_count += len(pulses)
    detail.update(
        flash_count=node.flash_count,
        pulses_us=list(pulses),
        power=wire.format_power(node.power_tenths),
    )
    if node.led_flash_mode and node.modeling_lamp:
        detail["led_pulse"] = node._trigger_led_pulse()
    return (
        "flash",
        f"收到 {decoded['cmd_name']}，本轮 {len(pulses)} 次，累计 {node.flash_count} 次",
    )
