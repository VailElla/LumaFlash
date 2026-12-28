"""Model the D1 and D3 destinations observed in the registered A9 handlers.

A level slot is a digital setting. It does not predict emitted light, and it
does not grant access to a controller page or a flash-synchronous LED mode.
"""

from __future__ import annotations

import feature_catalog as catalog

# Three-step heads share the live byte between the switch and the step.
# OFF saves a nonzero step, ON copies the saved byte even when it is zero.
THREE = {"ad200", "ad200_v1", "ad200a", "ad600bm_g3"}
# These two use the same saved-step switch but edit levels locally.
LOCAL_STEP = {"ad600", "ad600m"}
QUIET = catalog.LAMP_QUIET
# The receiver retains D1 and D3, but the native settings and the release
# output are independent. Do not turn a stored request into an LED reading.
STATE_ONLY = catalog.LAMP_STATE_ONLY
RESTORE_DIM = {"ad100proii", "ad1200", "ad400", "ad600pro", "p2400"}
TEN = catalog.DOT | catalog.IT30 | catalog.V100 | catalog.V480 | catalog.X5
TEN_WITH_ZERO = {"ad100", "ad100proii", "ad300", "luxmaster"}
PERCENT = catalog.PRO_II | {"ad1200", "ad400", "ad600bmii", "ad600pro", "p2400"}
SWITCH = TEN | TEN_WITH_ZERO | PERCENT
LEVEL = SWITCH | THREE


def switch(did: str, value: int) -> bool | None:
    """Decode D3 only for boards with a confirmed destination."""
    if did not in LEVEL | LOCAL_STEP or (did == "ad200proii_mask" and value not in (0, 1)):
        return None
    return bool(value & 3)


def slot(did: str, value: int) -> int | None:
    """Return the target for a valid D1 request, or None to retain the slot."""
    if not 0 <= value <= 100:
        return None
    if did in PERCENT:
        return value if value >= 10 else None
    if did in THREE:
        return 1 + int(value > 30) + int(value > 60)
    if did in TEN_WITH_ZERO or (value and did in TEN):
        return max(0, value - 1) // 10
    return None


ACTIONS = ("preview_light", "confirm_light", "cancel_light")


def panel_available(node):
    return (node.firmware_mode == "patched" and node.wireless_mode == "TX" and not node.x5_sha256
            and (node.device_id not in catalog.AVR or node.mode != "MULTI")
            and (node.device_id not in catalog.MANUAL_DIAL or node.mode == "M"))


def available(node):
    return panel_available(node) and node.build_caps["standalone_lights"]


CCT_STEP = 100
DIM_RANGES = {"direct": (0, 100), "head": (10, 100), "light": (1, 100)}


def color_limits(node, flash=False):
    """Bounds for the selected controller, distinct from the receiving head."""
    if flash or node.device_id in catalog.IT30 | catalog.X3_PRO:
        return 1800, 10000
    if node.device_id in catalog.V480 | catalog.V100:
        if node.device_id in catalog.V100 and not node.gr_enabled:
            return 1800, 10000
        return 2800, 6000
    return 2800, 6500


def preview(node, params):
    """Validate one addressed lamp-strip edit without transmitting it."""
    from . import protocol as wire

    group = params.get("group")
    field = params.get("field")
    value = params.get("value")
    if group not in wire.GROUP_NAMES:
        raise ValueError("请选择一个灯具组")
    if node.device_id in catalog.IT30 | catalog.V100 | catalog.X3 and group not in "ABCDEF123":
        raise ValueError("灯具组不在本页范围内")
    if node.device_id in catalog.HEAD_ROWS and group not in "ABCDEF":
        raise ValueError("灯具组不在本页范围内")
    if node.device_id in catalog.V480 and group not in ("ABCDE" if node.device_id == "v480c" else "ABCD"):
        raise ValueError("灯具组不在本页范围内")
    low_dim, high_dim = DIM_RANGES["light"]
    if field == "on" and type(value) is bool:
        key, raw = wire.PROP_LED_SWITCH, int(value)
    elif field == "dim" and type(value) is int and low_dim <= value <= high_dim:
        key, raw = wire.PROP_LED_DIM, value
    elif field in ("cct", "flash_cct") and type(value) is int:
        flash = field == "flash_cct"
        if flash and node.build_caps["controls"].get("C07", {}).get("state") != "enabled":
            raise ValueError("当前构建未提供独立灯具的闪光色温")
        low, high = color_limits(node, flash)
        if value % CCT_STEP or not low <= value <= high:
            raise ValueError("色温超出本页范围或步进不符")
        key, raw = (wire.PROP_FLASH_CCT if flash else wire.PROP_LED_CCT), value // 100
    else:
        raise ValueError("无效灯具属性或取值")
    packet = wire.encode_prop_frame(group, key, raw)
    return {"group": group, "field": field, "value": value, "payload_hex": packet.hex().upper()}


def edit(node, action, params):
    """The journal records requests only. A D8 can also reach a flash on this group."""
    if not available(node):
        raise ValueError("当前角色或构建未提供独立常亮灯管理")
    frames = []
    if action == "preview_light":
        node.light_draft = preview(node, params)
    elif action == "cancel_light":
        node.light_draft = None
    else:
        draft = node.light_draft
        if not draft or params.keys() - {"action", "cmd"}:
            raise ValueError("请先预览本次灯具编辑，确认时不再更改参数")
        if node.meter.pending is not None:
            raise ValueError("拍摄准备中不能发送灯具设置")
        frames = node.build_tx_burst(bytes.fromhex(draft["payload_hex"]), kind="prop")
        group = draft["group"]
        node.light_requests.setdefault(group, {})[draft["field"]] = draft["value"]
        node.light_draft = None
        node.tx_count += len(frames)
    return frames
