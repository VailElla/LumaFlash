"""Per-device radio choices. No key material, counters, scene or shot data.

The portable record is used for offline replay and settings upgrades. Native
firmware retains its board-specific EEPROM/Flash formats and validation.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace

if __package__:
    from . import target_identity
else:
    import target_identity


MODES = ("ONCAM", "OPT_TX", "OPT_RX", "TX", "RX")
ALIASES = {
    "ON_CAMERA": "ONCAM", "NORMAL": "ONCAM", "LOCAL": "ONCAM", "OFF": "ONCAM",
    "OPTICAL_TX": "OPT_TX", "OPTTX": "OPT_TX", "OPTICAL_RX": "OPT_RX", "OPTRX": "OPT_RX",
    "RADIO_TX": "TX", "WIRELESS_TX": "TX", "RADIO_RX": "RX", "WIRELESS_RX": "RX",
}


def wireless_mode(value: str, *, hide_optical=False) -> str:
    if not isinstance(value, str):
        raise ValueError("无效无线模式")
    name = value.strip().upper()
    name = ALIASES.get(name, name)
    if name not in MODES:
        raise ValueError("无效无线模式")
    return name.removeprefix("OPT_") if hide_optical else name


def number(value, low: int, high: int, field: str) -> int:
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 3:
        value = int(value)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{field} 必须是 {low} 到 {high} 的整数")
    return value


@dataclass(frozen=True)
class Preferences:
    channel: int = 1
    rf_id: int = 5
    tx_id: int = 0
    key_enabled: bool = False
    anti_replay: bool = False
    mode_link: bool = False
    ttl_protocol: str = "standard"
    ttl_receive: str = "auto"
    wireless_mode: str = "RX"
    hide_optical: bool = False

    def __post_init__(self):
        for key, lo, hi in (("channel", 1, 32), ("rf_id", 0, 99), ("tx_id", 0, 3)):
            object.__setattr__(self, key, number(getattr(self, key), lo, hi, key))
        if any(type(v) is not bool for v in (self.key_enabled, self.anti_replay, self.mode_link, self.hide_optical)):
            raise ValueError("无线开关必须使用布尔值")
        if self.ttl_protocol not in ("standard", "linear") or self.ttl_receive not in ("auto", "standard"):
            raise ValueError("无效的发射或接收偏好")
        object.__setattr__(self, "wireless_mode", wireless_mode(self.wireless_mode))

    def edit(self, changes: dict, caps: dict, *, patched=True) -> Preferences:
        """Apply a single edit against the final build, independently of input order."""
        if not isinstance(changes, dict) or changes.keys() - FIELDS:
            raise ValueError("无效的无线设置字段")
        proposed = replace(self, **changes)
        radio = caps["radio"]
        for key, role in (("ttl_protocol", "tx"), ("ttl_receive", "rx")):
            if getattr(self, key) != getattr(proposed, key) and not can_select(caps, role, patched):
                raise ValueError("当前构建没有对应的收发偏好入口")
        if proposed.tx_id != self.tx_id and "B02" not in caps["controls"]:
            raise ValueError("当前版本没有独立机位编号")
        if "mode_link" in changes and not (patched and radio.get("mode_link_tx")
                                          and proposed.wireless_mode == "TX"):
            raise ValueError("只有无线主控可以设置模式联动")
        if proposed.anti_replay and not self.anti_replay and not (patched and radio.get("ar_selectable")):
            raise ValueError("当前版本未提供独立抗重放开关")
        if proposed.key_enabled and not self.key_enabled and radio.get("pairing") == "unavailable":
            raise ValueError("当前构建没有配对入口")
        if proposed.hide_optical and not self.hide_optical and not (patched and caps.get("optical_skip")):
            raise ValueError("当前版本未提供屏蔽光控开关")
        if proposed.wireless_mode not in radio.get("roles", MODES):
            raise ValueError("当前设备不支持此无线模式")
        if patched and radio.get("pairing") == "id99" and "rf_id" in changes:
            # The legacy adapter borrows ID 99, never overwriting the ordinary ID.
            if proposed.rf_id == 99:
                proposed = replace(proposed, rf_id=self.rf_id, key_enabled=changes.get("key_enabled", True))
            elif "key_enabled" not in changes:
                proposed = replace(proposed, key_enabled=False)
        return proposed

    def resolve(self, caps: dict, *, patched=True) -> dict:
        """A temporarily unavailable control never overwrites the saved choice."""
        radio = caps["radio"]
        key_on = patched and radio.get("pairing") != "unavailable" and self.key_enabled
        ar = bool(key_on and self.anti_replay and radio.get("ar_selectable"))
        legacy = patched and radio.get("pairing") == "id99"
        rf_id = (99 if key_on else 5 if self.rf_id == 99 else self.rf_id) if legacy else self.rf_id
        tx = self.ttl_protocol if patched and caps["linear_tx"] else "standard"
        rx = self.ttl_receive if patched and caps["linear_rx"] else "standard"
        hide = bool(patched and caps.get("optical_skip") and self.hide_optical)
        role = wireless_mode(self.wireless_mode, hide_optical=hide)
        active = {**asdict(self), "rf_id": rf_id, "key_enabled": key_on, "anti_replay": ar,
                  "mode_link": bool(patched and radio.get("mode_link_tx") and role == "TX" and self.mode_link),
                  "hide_optical": hide,
                  "tx_id": self.tx_id if ar and radio.get("tx_slot") else None,
                  "ttl_protocol": tx if caps["ttl_tx"] else None,
                  "ttl_receive": rx if caps["ttl_rx"] else None,
                  "wireless_mode": role}
        mode = radio["ar"] if ar else "paired" if key_on else "ordinary"
        return {"requested": asdict(self), "effective": active, "pairing_mode": mode,
                "selectable": {role: can_select(caps, role, patched) for role in ("tx", "rx")}}

    def record(self, identity: dict) -> dict:
        return {**_binding(identity), "schema": 1, "values": asdict(self)}


FIELDS = frozenset(field.name for field in fields(Preferences))


def can_select(caps: dict, role: str, patched: bool) -> bool:
    return bool(patched and caps["ttl_menu"].get(role, {}).get("enabled"))


def _binding(identity):
    if not target_identity.verified(identity):
        raise ValueError("当前版本未核实，不能迁移设备设置")
    return {"target_id": identity["target_id"], "input_sha256": identity["input_sha256"]}


def restore(record: dict, identity: dict, caps: dict, *, defaults: Preferences) -> Preferences:
    """Validate an entire record before publishing it. Missing fields use cold defaults.

    A legacy flat snapshot must carry the same image identity. In particular,
    labels and shared X5 components cannot grant a WZ host another host's data.
    """
    binding = _binding(identity)
    if not isinstance(record, dict) or any(record.get(k) != v for k, v in binding.items()):
        raise ValueError("设备设置与目标或底包摘要不符")
    if "schema" in record:
        if (type(record["schema"]) is not int or record["schema"] != 1
                or set(record) != {*binding, "schema", "values"}):
            raise ValueError("不支持的设备设置版本")
        values = record["values"]
    else:
        values = {k: v for k, v in record.items() if k not in binding}
    if not isinstance(values, dict) or values.keys() - FIELDS:
        raise ValueError("设备设置字段不匹配")
    preference = replace(defaults, **values)
    # Rebuilding without a codec can temporarily disable a known setting.
    # A different hardware role cannot acquire that setting from a record.
    if ((preference.ttl_protocol == "linear" and "tx" not in caps["ttl_menu"])
            or (preference.ttl_receive == "standard" and "rx" not in caps["ttl_menu"])
            or (preference.tx_id and "B02" not in caps["controls"])
            or (preference.anti_replay and "A13" not in caps["controls"])
            or (preference.mode_link and "TX" not in caps["radio"]["roles"])
            or (preference.hide_optical and not caps.get("optical_skip"))
            or preference.wireless_mode not in caps["radio"]["roles"]):
        raise ValueError("记录包含当前设备没有的设置")
    return preference
