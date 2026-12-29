"""Calibration of *repaired* B9 bytes. Raw shoe readings use x3_meter instead."""
from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class B9:
    units: int
    normal: int
    high: int

    @property
    def offsets(self):
        return self.normal, self.high

    @property
    def scale(self):
        ratio = Fraction(8, self.units)
        return ratio.numerator, ratio.denominator

    def delta(self, value, hss):
        value &= 255
        if hss and self.units == 12:
            value ^= 128
        return value - (self.high if hss else self.normal)

    def effective(self, value, hss):
        n, d = self.scale
        return max(0, min(255, 112 + (self.delta(value, hss) * n + d // 2) // d))

    def ev(self, value, hss):
        return Fraction(self.delta(value, hss), self.units) - 10


# The two Nikon paths have different pre-processing. Never rebase one on the other.
CANON = B9(8, 112, 112)
SPEEDLITE = {"C": CANON, "N": B9(12, 59, 75), "S": B9(10, 17, 17),
             "O": B9(10, 10, 9), "F": B9(10, 11, 2), "L": B9(10, 10, 5)}
COMPACT = {"C": CANON, "N": B9(12, 58, 68), "S": B9(10, 23, 5),
           "O": B9(10, 7, 3), "F": B9(10, 10, 0), "P": B9(10, 17, 6)}
MOUNT = {"canon": "C", "sony": "S", "nikon": "N", "om": "O", "fuji": "F", "leica": "L"}
PROTO = {0x10: "C", 0x20: "S", 0x30: "N", 0x40: "F", 0x50: "O", 0x60: "L"}


def trigger_profile(spec):
    if spec.brand == "canon":
        return CANON
    if spec.brand == "nikon":
        return COMPACT["N"]
    # Trigger OM and Leica include board-specific corrections.
    return B9(10, spec.norm_off, spec.hss_off)


BUILD_DEFAULT = True
TX_INITIAL = "standard"
RX_INITIAL = "auto"


def menu_defaults(role):
    return {"default_enabled": BUILD_DEFAULT,
            "initial": TX_INITIAL if role == "tx" else {"auto": "enhanced", "standard": "standard"}[RX_INITIAL]}


def active_choice(requested, compiled, patched):
    return requested if patched and compiled else "standard"
