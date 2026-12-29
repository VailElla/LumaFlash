"""Exact relative exposure and shot lifecycle for desktop replay and adapters.

Values are fractions of a stop relative to full power. A manual overdrive
request has no calibrated EV value. Neither it nor OFF is a metering sample.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from fractions import Fraction

if __package__:
    from . import radio_values as radio
else:
    import radio_values as radio

# Keep existing adapter imports stable.
GROUPS, POWER, OVERDRIVE, OFF = radio.GROUPS, radio.POWER, radio.OVERDRIVE, radio.OFF
group_address, validate_manual = radio.group_address, radio.validate_manual
LED_DIM = 0xD1
LED_CCT = 0xD8
FLASH_CCT = 0xC3


def receive_manual(
    code: int,
    *,
    floor: int,
    overdrive: bool,
    ready: bool = True,
    protected: bool = False,
    matched: bool = True,
    unsupported_od: int = 0,
) -> int | None:
    """Resolve a local request, not a driver pulse. None means ignore.

    An unsupported FE resolves to ordinary full power. The explicit fallback
    parameter also supports old recordings. No result establishes firing.
    """
    return radio.resolve_power(
        code,
        floor=floor,
        overdrive=overdrive,
        ready=ready,
        protected=protected,
        matched=matched,
        unsupported_od=unsupported_od,
    ).effective


def _round(value: Fraction) -> int:
    """Nearest, ties away from zero, like the firmware's signed conversion."""
    a = abs(value)
    result = (2 * a.numerator + a.denominator) // (2 * a.denominator)
    return -result if value < 0 else result


def b9_ev_it30(value: int, mount: str, hss: bool) -> Fraction:
    """Native B9 calibration for this family only, before manual rounding."""
    if type(value) is not int or not 0 <= value <= 255:
        raise ValueError("Expected B9 byte")
    if mount == "C":
        return Fraction(value - 192, 8)
    if mount == "N":
        delta = ((value + 128) % 256 - 75) if hss else value - 59
        return Fraction(delta, 12) - 10
    base = {"S": (17, 17), "O": (10, 9), "F": (11, 2), "L": (10, 5)}
    if mount not in base:
        raise ValueError("Uncalibrated B9 profile")
    return Fraction(value - 100 - base[mount][int(hss)], 10)


@dataclass(frozen=True)
class Target:
    requested: Fraction
    ev: Fraction
    source: str
    compensation: Fraction = Fraction(0)
    included: bool = False
    standard_byte: int | None = None

    @classmethod
    def metered(
        cls,
        reading: Fraction,
        compensation: Fraction,
        *,
        included=False,
        source="meter",
        standard_byte=None,
    ):
        """Apply group compensation once and retain the command's provenance."""
        if (
            type(reading) not in (Fraction, int)
            or type(compensation) not in (Fraction, int)
            or type(included) is not bool
            or (
                standard_byte is not None
                and (
                    type(standard_byte) is not int
                    or not 0 <= standard_byte <= 255
                    or not included
                )
            )
        ):
            raise ValueError("Use exact EV units")
        requested = Fraction(reading) if included else Fraction(reading) + compensation
        return cls(
            requested,
            max(Fraction(-13), min(Fraction(0), requested)),
            source,
            Fraction(compensation),
            included,
            standard_byte,
        )

    @classmethod
    def linear(cls, code: int):
        if type(code) is not int or not 0 <= code <= 255:
            raise ValueError("Expected E5 byte")
        return cls.metered(Fraction(code - 192, 8), 0, included=True, source="E5")

    def linear_byte(self) -> int:
        # A supplied E5 is already a final byte. Keep saturation and the
        # manual display range separate from replay of the captured byte.
        value = self.requested if self.source == "E5" else self.ev
        return max(0, min(255, 192 + _round(value * 8)))

    def manual(self) -> int:
        return _round(-self.ev * 10)


@dataclass(frozen=True)
class Shot:
    command: Target
    sync: str
    protocol: str
    sequence: int


# LOCAL is intentionally outside the radio address space. In particular,
# the on-camera head and addressed group A never share a TCM slot.
LOCAL = "LOCAL"
SYNCS = ("FRONT", "REAR", "HSS")
MAX_PREPARATION_MS = 250


def tick(value=None):
    if value is None:
        return (time.monotonic_ns() // 1_000_000) & 0xFFFFFFFF
    if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
        raise ValueError("Expected an unsigned millisecond tick")
    return value


@dataclass(frozen=True)
class Edge:
    """One qualified main edge. A missing fired mask selects all prepared outputs."""

    local: bool = False
    remote: bool = True
    fired: frozenset[str] | None = None

    def __post_init__(self):
        if type(self.local) is not bool or type(self.remote) is not bool:
            raise ValueError("Expected separate local and radio readiness")
        if self.fired is not None and (
            type(self.fired) is not frozenset
            or any(
                not isinstance(g, str) or len(g) != 1 or g not in GROUPS
                for g in self.fired
            )
        ):
            raise ValueError("Expected an explicit fired group mask")

    def selected(self, staged):
        fired = set()
        if self.remote:
            fired.update(
                g
                for g in staged
                if g != LOCAL and (self.fired is None or g in self.fired)
            )
        if self.local and LOCAL in staged:
            fired.add(LOCAL)
        return fired


class Meter:
    """A camera preparation and a single edge rendezvous, in either order.

    The pending window uses a wrapping firmware clock. Committed TCM slots
    are independent and survive an abandoned preparation. A change of the
    destination, calibration or sync invalidates the corresponding history.
    """

    def __init__(self):
        self.sequence = 0
        self.pending: int | None = None
        self.pending_sync: str | None = None
        self.protocol = None
        self.staged: dict[str, Shot] = {}
        self.last: dict[str, Shot] = {}
        self.edge: Edge | None = None
        self.armed = False
        self.started = self.armed_at = 0
        self.window = MAX_PREPARATION_MS

    def clear(self, group: str | None = None):
        # Never combine a new row with the remainder of a prepared packet.
        self.cancel()
        if group is None:
            self.last.clear()
        else:
            self.last.pop(group, None)

    def begin(self, sync: str, protocol: str, *, now_ms=None, rear_ms=0):
        if sync not in SYNCS or protocol not in ("standard", "linear"):
            raise ValueError("Unknown exposure mode")
        if (
            type(rear_ms) is not int
            or not 0 <= rear_ms <= 0x7FFFFFFF - MAX_PREPARATION_MS
            or (rear_ms and sync != "REAR")
        ):
            raise ValueError("Only rear sync has a delayed curtain")
        now = tick(now_ms)
        self.cancel()
        self.sequence += 1
        self.pending = self.sequence
        self.pending_sync = sync
        self.protocol = protocol
        self.started, self.window = now, MAX_PREPARATION_MS + rear_ms
        return self.sequence

    def _status(self, sequence, now_ms):
        if type(sequence) is not int or sequence != self.pending:
            return "stale"
        # A slow curtain can delay the release of an armed shot. It
        # cannot extend the checksum, metering or preload deadline.
        limit = self.window if self.armed else MAX_PREPARATION_MS
        if ((tick(now_ms) - self.started) & 0xFFFFFFFF) > limit:
            self.cancel(sequence)
            return "expired"
        return None

    @staticmethod
    def validate(targets, allowed):
        if not isinstance(targets, dict) or any(
            not isinstance(g, str)
            or (g != LOCAL and (len(g) != 1 or g not in "ABCDEF" or g not in allowed))
            or not isinstance(t, Target)
            for g, t in targets.items()
        ):
            raise ValueError("Expected a local or addressed TTL reading")

    def arm(self, sequence, targets, *, allowed="ABCDE", now_ms=None):
        """Publish a complete preparation, after B4 and any required preload."""
        status = self._status(sequence, now_ms)
        if status or self.armed:
            return status or "duplicate"
        try:
            self.validate(targets, allowed)
        except ValueError:
            self.cancel(sequence)
            raise
        self.staged = {
            g: Shot(t, self.pending_sync, self.protocol, sequence)
            for g, t in targets.items()
        }
        self.armed_at = tick(now_ms)
        self.armed = True
        return "dispatch" if self.edge is not None else "armed"

    def latch(self, sequence, edge, *, now_ms=None):
        status = self._status(sequence, now_ms)
        if status or self.edge is not None:
            return status or "duplicate"
        if not isinstance(edge, Edge):
            raise ValueError("Expected a qualified edge")
        if not edge.local and not edge.remote:
            self.cancel(sequence)
            return "no_main"
        self.edge = edge
        return "dispatch" if self.armed else "queued"

    def prepare(
        self,
        targets: dict[str, Target],
        sync: str,
        protocol: str,
        *,
        allowed: str = "ABCDE",
        now_ms=None,
        rear_ms=0,
    ) -> int:
        self.validate(targets, allowed)
        sequence = self.begin(sync, protocol, now_ms=now_ms, rear_ms=rear_ms)
        self.arm(sequence, targets, allowed=allowed, now_ms=self.started)
        return sequence

    def cancel(self, sequence: int | None = None) -> bool:
        if self.pending is None:
            return False
        if sequence is not None and (
            type(sequence) is not int or sequence != self.pending
        ):
            return False
        self.pending = self.pending_sync = self.edge = self.protocol = None
        self.armed = False
        self.staged.clear()
        return True

    def finish(
        self, sequence: int, *, main: bool, ready: bool, fired: set[str], now_ms=None
    ) -> bool:
        if self._status(sequence, now_ms):
            return False
        complete = main is True and ready is True and self.armed
        if complete:
            accepted = (
                self.edge.selected(self.staged) if self.edge else self.staged.keys()
            )
            self.last.update(
                {g: v for g, v in self.staged.items() if g in fired and g in accepted}
            )
        self.cancel(sequence)
        return complete

    def lookup(self, group: str, sync: str, protocol: str) -> Shot | None:
        shot = self.last.get(group)
        return shot if shot and (shot.sync, shot.protocol) == (sync, protocol) else None


def pulses(sync, *, times=1, hz=1, rear_ms=0, cancel_us=None, received=False):
    """Logical requests only. HSS is one train. Avoid cumulative rounding
    drift in a MULTI train by rounding each absolute offset independently.
    """
    if sync not in (*SYNCS, "MULTI", "TEST", "PREFLASH"):
        raise ValueError("Unknown flash synchronization")
    if type(rear_ms) is not int or rear_ms < 0 or (rear_ms and sync != "REAR"):
        raise ValueError("Unexpected curtain delay")
    maximum = 90 if received else 40
    if (
        type(times) is not int
        or type(hz) is not int
        or not 1 <= times <= maximum
        or not 1 <= hz <= 100
    ):
        raise ValueError(f"Expected 1–{maximum} pulses at 1–100 Hz")
    if sync != "MULTI" and (times, hz) != (1, 1):
        raise ValueError("Only MULTI accepts a count and frequency")
    if cancel_us is not None and (type(cancel_us) is not int or cancel_us < 0):
        raise ValueError("Expected an elapsed time in microseconds")
    offsets = (
        rear_ms * 1000 + _round(Fraction(i * 1_000_000, hz)) for i in range(times)
    )
    return tuple(t for t in offsets if cancel_us is None or t < cancel_us)


class MeasurementWindow:
    """One receiver and one address. Resolve energy once, independently of display."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.open = False
        self.complete = False
        self.sample = None
        self.owner = None
        self.invalid = False
        self.cancelled = False
        self.consumed = False
        self.high = False
        self.started = None
        self.prefix = None
        self.awaiting_main = False

    def feed(
        self, frame, *, address, standard_only, allowed="ABCDE", owner=None, now_ms=None
    ):
        """Return True only for an OFF byte clearing a TTL group's M fallback."""
        if (
            type(address) is not int
            or not 0 <= address <= 15
            or f"{address:X}" not in allowed
            or not isinstance(frame, (bytes, bytearray))
            or len(frame) != 4
            or frame[0] != 0xA9
        ):
            return
        _, dst, key, value = frame
        if dst not in (80, address):
            return
        # X1T N V25 can send C0 02, B1 TTL, B9 and optional E5 before
        # B3. Never move a bare, cancelled or foreign sample into B3.
        tag, first = (
            self.prefix[1:]
            if self.prefix and self.prefix[0] == (owner, address)
            else (None, None)
        )
        if tag == "TTL fallback" or not 0xE0 <= key <= 0xE5:
            self.prefix = None
        # X3 can refresh the group table *before* B3. After the B4 08
        # header and camera profile, a directed B1 TTL + BC FF
        # disables the manual fallback only. An isolated FF still mutes.
        if dst == 80 and key == 0xB4 and value == 8:
            # This starts a new group refresh even when a previous main
            # was truncated before B4. Only a new B3 can arm it.
            self.clear()
            self.awaiting_main = True
            self.owner = (owner, address)
            self.started = tick(now_ms)
            self.prefix = (self.owner, key, self.started)
            return
        if dst == 80 and key == 0xC0 and tag == 0xB4 and value in (1, 3, 4, 5, 7):
            self.prefix = ((owner, address), "X3 profile", first)
            return
        if dst == 80 and key == 0xB6:
            self.prefix = ((owner, address), key, tick(now_ms))
            return
        if dst == 80 and key == 0xC0 and value in (1, 2):
            if value == 1 and tag == 0xB6:
                return  # X1T C repeats the profile before BE after B3.
            self.prefix = ((owner, address), "C profile" if value == 1 else key, tick(now_ms))
            return
        if tag == "C profile" and key in (0xBD, 0xBE, 0xBF):
            # A level or timing directly after C0 means B1 was lost.
            # An old TTL or M selection cannot stand in for Multi.
            self.clear()
            self.invalid = True
            return
        if dst == 80 and key == 0xB3:
            now = tick(now_ms)
            previous = (
                self.sample
                if (
                    tag == 0xB9
                    and self.owner == (owner, address)
                    and ((now - first) & 0xFFFFFFFF) <= MAX_PREPARATION_MS
                )
                else None
            )
            self.clear()
            if value in (0, 1):
                self.open = True
                self.owner = (owner, address)
                self.high = bool(value)
                self.sample = previous
                self.started = first if previous else now
            else:
                self.invalid = True
            return
        if key == 0xB1 and value in (0, 1, 2):
            # An old C lamp starts a fresh train without B3. V100 can
            # instead put B1/BD after B4, so B1=2 alone is insufficient.
            legacy_multi = value == 2 and tag == "C profile"
            if value == 2 and not legacy_multi and self.complete and self.owner == (owner, address):
                return
            if legacy_multi or not self.open or self.owner != (owner, address):
                # Older M/Multi controllers can legitimately complete
                # their own fresh bank without ever transmitting B3.
                started = self.started
                waiting = (value == 0 and self.awaiting_main and self.owner == (owner, address)
                           and ((tick(now_ms) - started) & 0xFFFFFFFF) < MAX_PREPARATION_MS)
                self.clear()
                # A different controller may have just changed the mode
                # between two copies of the old controller's D5.
                self.owner = (owner, address)
                self.awaiting_main = waiting
                if legacy_multi:
                    self.open = True
                    self.started = tick(now_ms)
                elif waiting:
                    self.started = started
                if dst == address and tag == 0xC0 and value == 0:
                    self.prefix = ((owner, address), key, first)
                elif dst == address and tag == "X3 profile" and waiting:
                    self.prefix = (self.owner, "TTL fallback", first)
            elif dst == address and value == 0:
                self.prefix = (self.owner, "TTL fallback", self.started)
            return
        if self.owner is not None and self.owner != (owner, address):
            return
        if self.invalid or self.consumed:
            return
        if dst == address and key == 0xBC and value == OFF:
            # The prefix was consumed above. A later standalone OFF is
            # never exempt just because this early request is still open.
            return (tag == "TTL fallback"
                    and ((tick(now_ms) - first) & 0xFFFFFFFF) < MAX_PREPARATION_MS)
        if key == 0xB4:
            if value == 8:
                return
            if value == 2:
                if self.awaiting_main:
                    return  # the preselection alone cannot arm a shutter
                # Older M/Multi packets can close their bank without B3.
                if not (self.open or self.complete or self.sample):
                    return
                if (
                    self.started is not None
                    and ((tick(now_ms) - self.started) & 0xFFFFFFFF)
                    > MAX_PREPARATION_MS
                ):
                    self.clear()
                    self.invalid = True
                    return
                self.complete = True
                self.open = False
            else:
                self.clear()
                self.cancelled = True
        elif dst == address and key in (0xB9, 0xE5):
            if self.complete or self.cancelled:
                # The legacy unframed path is a new preparation.
                self.clear()
            if self.owner is None:
                self.owner = (owner, address)
            if key == 0xB9 and tag == 0xB1:
                self.prefix = ((owner, address), key, first)
            if key == 0xE5:
                if not standard_only:
                    self.sample = (key, value)
            elif not self.sample or self.sample[0] != 0xE5:
                self.sample = (key, value)

    def take(self, *, owner=None, close=False):
        if self.owner is not None and self.owner[0] != owner:
            return None
        sample = None if self.open or self.awaiting_main else self.sample
        closed = close and self.complete
        self.clear()
        self.consumed = closed
        return sample


def choose_measurement(
    frames, *, address: int, standard_only: bool, allowed: str = "ABCDE"
):
    """A complete B3/B4 transaction, or a caller-delimited legacy sample list."""
    window = MeasurementWindow()
    for frame in frames:
        window.feed(
            frame, address=address, standard_only=standard_only, allowed=allowed
        )
    return window.take()


@dataclass
class MultiWindow:
    """One receiver's addressed Multi settings for a single preparation.

    A broadcast mode cannot enable a lamp whose BD was absent or OFF.
    Timing and level can arrive on either side of the mode refresh.
    """

    owner: tuple | None = None
    power: int | None = None
    times: int | None = None
    hz: int | None = None
    armed: bool = False
    selected: bool = False
    framed: bool = False
    started: int = 0
    directed: bool = False
    preset: tuple | None = None
    c_profile: tuple | None = None
    repeated: bool = False
    group_setup: bool = False

    def clear(self, *, retain=None):
        if self.preset and self.preset[0] != retain:
            self.preset = None
        self.owner = self.power = self.times = self.hz = None
        self.c_profile = None
        self.selected = self.armed = self.framed = self.directed = self.repeated = False
        self.group_setup = False
        self.started = 0

    def _expire(self, now):
        if (
            self.owner is not None
            and ((now - self.started) & 0xFFFFFFFF) > MAX_PREPARATION_MS
        ):
            self.clear()

    def feed(self, key, value, *, owner, broadcast, ad200=False, now_ms=None):
        if owner is None:
            return
        now = tick(now_ms)
        self._expire(now)
        # Unframed C starts a new bank with C0=1 and B1=2. X1T C
        # repeats C0 after B3 without another mode or power update.
        legacy = self.c_profile == owner and key == 0xB1 and value == 2
        self.c_profile = owner if key == 0xC0 and broadcast and value == 1 else None
        # X1T and some XPro/flash heads refresh the bank *before* B3.
        # Older heads may omit B3 entirely. Only one unarmed bank from
        # this owner can cross the first B3. A second B3 starts over.
        if key == 0xB3 and broadcast:
            if value != 0:
                self.clear()
                return
            if self.owner != owner or self.framed or self.armed:
                self.clear(retain=owner)
                self.owner, self.started = owner, now
            self.framed = True
        elif key == 0xB1:
            if value != 2:
                self.clear()
                return
            # A V100 ONE exposure may refresh its power *after* the
            # directed B4, following B3, BE and BF for the current shot.
            # The older C lamps repeat B1 at most once after a level.
            # Another B1 without the next C0/BD cannot borrow that level.
            repeat = not self.framed and self.selected and self.power is not None
            if (legacy or self.owner != owner or (repeat and self.repeated)
                    or (self.armed and (not self.directed or self.selected))):
                self.clear()
                self.owner, self.started = owner, now
                self.group_setup = legacy and not broadcast
            elif repeat:
                self.repeated = True
            self.selected = True
            self.preset = None
        elif self.owner == owner:
            if key == 0xB4:
                if value == 2:
                    self.armed = True
                    self.directed = (not broadcast and self.framed
                                     and self.times is not None and self.hz is not None)
                elif value != 8 or self.armed or self.framed:
                    # B4 08 is used during the early bank refresh on N.
                    self.clear()
            elif key == 0xBD:
                # G1 C first sends individual previews. In common-power
                # mode a second B1, BE/BF and broadcast BD replace them.
                # X1T's later addressed OFFs still take priority.
                common = (self.group_setup and self.repeated
                          and self.times is not None and self.hz is not None)
                if not broadcast or self.power is None or common:
                    self.power = value
                self.group_setup = self.group_setup and not self.repeated
            elif key == 0xBE:
                self.times = min(90, max(1, value)) if ad200 else value
            elif key == 0xBF:
                self.hz = min(99, max(1, value)) if ad200 else value

    def take(self, owner, *, now_ms=None):
        self._expire(tick(now_ms))
        if self.owner is None or owner != self.owner:
            return None
        # Touch ONE can omit both B1 and BD. Only a successful shot for
        # the same identified owner may supply that unchanged level.
        # An explicit B1 must always have its own power.
        power = self.power if self.selected else None
        if (self.directed and not self.selected and self.power is None
                and self.preset and self.preset[0] == owner):
            power = self.preset[1]
        times, hz, armed = self.times, self.hz, self.armed
        self.clear()
        if not armed or power in (None, OFF) or times is None or hz is None:
            return None
        if not (1 <= times <= 90 and 1 <= hz <= 100 and 0 <= power <= 90):
            return None
        if owner[0] is not None:
            self.preset = (owner, power)
        return power, times, hz
