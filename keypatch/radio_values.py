"""Transport-neutral group addresses and manual flash requests.

Ordinary BC values are attenuation in tenths of a stop below full power.
OFF and overdrive have no numeric EV value. Group indices are display order,
never wire addresses. Only 0x50 selects all bound groups.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

GROUPS = "ABCDEF0123456789"
ALL = 0x50
UNBOUND = 0xFF
POWER = 0xBC
OVERDRIVE = 0xFE
OFF = 0xFF
MAX_ATTENUATION = 130
PANEL_FULL = 90
PANEL_OD = PANEL_FULL + 1


def third_tenths(index):
    """Nearest wire attenuation at a third-stop detent."""
    return (10 * index + 1) // 3


class GroupKind(str, Enum):
    SINGLE = "single"
    ALL = "all"
    UNBOUND = "unbound"
    INVALID = "invalid"


@dataclass(frozen=True)
class Group:
    kind: GroupKind
    index: int | None = None

    def __post_init__(self):
        if self.kind == GroupKind.SINGLE:
            if type(self.index) is not int or not 0 <= self.index < len(GROUPS):
                raise ValueError("Invalid group index")
        elif not isinstance(self.kind, GroupKind) or self.index is not None:
            raise ValueError("Expected a group kind without a single-group index")

    @classmethod
    def from_wire(cls, value):
        if type(value) is int:
            if 0 <= value <= 15:
                return cls(GroupKind.SINGLE, (value + 6) % 16)
            if value == ALL:
                return cls(GroupKind.ALL)
            if value == UNBOUND:
                return cls(GroupKind.UNBOUND)
        return cls(GroupKind.INVALID)

    @classmethod
    def from_label(cls, label):
        if label is None:
            return cls(GroupKind.UNBOUND)
        if isinstance(label, str):
            if label == "ALL":
                return cls(GroupKind.ALL)
            if len(label) == 1 and label in GROUPS:
                return cls(GroupKind.SINGLE, GROUPS.index(label))
        return cls(GroupKind.INVALID)

    @property
    def label(self) -> str:
        if self.kind == GroupKind.SINGLE:
            return GROUPS[self.index]
        return {GroupKind.ALL: "ALL", GroupKind.UNBOUND: "NONE", GroupKind.INVALID: "?"}[self.kind]

    def address(self, *, allow_all=True) -> int:
        if self.kind == GroupKind.SINGLE:
            return int(self.label, 16)
        if allow_all and self.kind == GroupKind.ALL:
            return ALL
        raise ValueError("Expected an addressable group")

    def selects(self, bound: Group) -> bool:
        return bound.kind == GroupKind.SINGLE and (self.kind == GroupKind.ALL or self == bound)


def group_address(group: str) -> int:
    return Group.from_label(group).address()


def target_label(value, *, allow_all=True) -> str:
    """Normalize an explicit UI selection. Omitted fields are handled by the caller."""
    if type(value) is int and 0 <= value <= 9:
        value = str(value)
    if isinstance(value, str):
        value = value.strip().upper()
    group = Group.from_label("ALL" if value == "*" else value)
    group.address(allow_all=allow_all)
    return group.label


def validate_manual(code: int) -> int:
    if type(code) is not int or (not 0 <= code <= MAX_ATTENUATION and code not in (OFF, OVERDRIVE)):
        raise ValueError("Invalid M command")
    return code


def power_kind(code) -> str:
    if type(code) is not int:
        return "invalid"
    if 0 <= code <= MAX_ATTENUATION:
        return "manual"
    return {OFF: "off", OVERDRIVE: "overdrive"}.get(code, "invalid")


def power_label(code: int) -> str:
    kind = power_kind(code)
    if kind != "manual":
        return {"invalid": "?", "overdrive": "1.1/1", "off": "OFF"}[kind]
    stop, rem = divmod(code, 10)
    return f"1/{1 << stop}" if not rem else f"1/{1 << (stop + 1)}+0.{10 - rem}"


def panel_to_wire(tenths: int) -> int:
    if type(tenths) is not int or not PANEL_FULL - MAX_ATTENUATION <= tenths <= PANEL_OD:
        raise ValueError("Invalid power step")
    return OVERDRIVE if tenths == PANEL_OD else PANEL_FULL - tenths


def wire_to_panel(code: int) -> int | None:
    if power_kind(code) == "manual":
        return PANEL_FULL - code
    return PANEL_OD if power_kind(code) == "overdrive" else None


class OperationState(str, Enum):
    PREVIEW = "preview"
    IGNORED = "ignored"
    BLOCKED = "blocked"
    UNSUPPORTED = "unsupported"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"


@dataclass(frozen=True)
class PowerDecision:
    requested: int
    effective: int | None
    state: OperationState
    reason: str = ""
    actual: int | None = None

    def submitted(self):
        if self.state != OperationState.PREVIEW or self.effective is None:
            raise ValueError("No command to submit")
        return replace(self, state=OperationState.SUBMITTED)

    def confirmed(self, readback: int):
        """Readback is a code from a device, never an optical measurement."""
        if self.state != OperationState.SUBMITTED:
            raise ValueError("No command awaiting a response")
        return replace(self, state=OperationState.CONFIRMED, actual=validate_manual(readback))


def resolve_power(code: int, *, floor: int | None, overdrive: bool, ready: bool = True,
                  protected: bool = False, matched: bool = True, unsupported_od: int | None = 0) -> PowerDecision:
    """Apply a known endpoint limit only. Preserve the wire request on all paths."""
    if not matched:
        return PowerDecision(code, None, OperationState.IGNORED, "unmatched")
    validate_manual(code)
    if code == OFF:
        return PowerDecision(code, OFF, OperationState.PREVIEW)
    if protected or not ready:
        return PowerDecision(code, None, OperationState.BLOCKED, "protected" if protected else "not_ready")
    if floor is None:
        return PowerDecision(code, None, OperationState.UNSUPPORTED, "unknown_limit")
    if type(floor) is not int or not 0 <= floor <= MAX_ATTENUATION:
        raise ValueError("Unknown receiver floor")
    if code == OVERDRIVE:
        if not overdrive and unsupported_od is None:
            return PowerDecision(code, None, OperationState.UNSUPPORTED, "overdrive")
        if unsupported_od is not None and (type(unsupported_od) is not int or unsupported_od not in (0, OFF)):
            raise ValueError("Unsupported OD fallback")
        value = code if overdrive else unsupported_od
        return PowerDecision(code, value, OperationState.PREVIEW, "" if overdrive else "overdrive_fallback")
    return PowerDecision(code, min(code, floor), OperationState.PREVIEW, "floor" if code > floor else "")
