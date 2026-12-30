"""Calibrated B9 and compensated local head scales. Raw X3 data uses x3_meter."""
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


# Trigger OM and Leica include board-specific corrections. 0x60 is also
# used for Pentax, so select by the physical mount, never the wire ID alone.
TRIGGER = dict(COMPACT, O=B9(10, 10, 3), L=B9(10, 10, 3))


@dataclass(frozen=True)
class HeadScale:
    """Camera corrections have run. Zero is the bottom of the selected LUT."""
    units: int
    steps: int
    stops: int

    @property
    def scale(self):
        ratio = Fraction(8, self.units)
        return ratio.numerator, ratio.denominator

    @property
    def zero(self):
        return 192 - 8 * self.stops

    def e5(self, delta):
        n, den = self.scale
        x = max(0, min(delta, self.units * self.stops))
        return self.zero + (x * n + den // 2) // den

    def index(self, delta):
        # Direct EV rounds an exact half toward the lower optical output.
        return ((self.e5(delta) - self.zero) * self.steps + 3) // 8

    def effective(self, ev):
        # Studio receives a final, compensated EV instead of a camera byte.
        delta = int((ev + self.stops) * self.units + Fraction(1, 2))
        return Fraction(self.index(delta), self.steps) - self.stops

    def correction(self):
        """Fuse eighths into a native index or the input to AVR's /12.

        Multiplication by the inverse modulo 256 tests one residue with
        a single unsigned comparison. This avoids data-dependent loops
        in the release interrupt. The byte ranges are at most 0..132.
        """
        period, residue, change = {
            (10, 10): (5, 3, -1),
            (12, 12): (3, 2, -1),
            (12, 10): (3, 1, 1),
        }[self.units, self.steps]
        inv = pow(period, -1, 256)
        count = (self.stops * self.units - residue) // period + 1
        return inv, (inv * residue) & 255, count, change


def trigger_profile(spec):
    return TRIGGER["P" if spec.brand == "pentax" else MOUNT[spec.brand]]


def trigger_offsets(spec):
    profile = trigger_profile(spec)
    return profile.offsets if profile.units == 10 else (0, 0)


def emit_trigger_b9(a, profile):
    # 将 fixed_b9 (r5) 与 is_hss (r6) 换算为统一 8 units/EV eff_b0 -> r2
    if profile.units == 8:
        a.mov(2, 5)                   # Canon 已是原生 8 u/EV (0x70..0xC0)
    elif profile.units == 12:
        # Normal: d12 = r5 - 0x3A; HSS: d12 = ((r5 + 0x80) & 0xFF) - 0x44
        # eff = clamp(0x20 + (((d12 + 120) * 2 + 1) * 0xAAAB) >> 17, 0, 0xFF)
        a.cmp_imm(6, 0)
        a.bcc("bne", "nik_e5_hss")
        a.mov(0, 5)
        a.adds_imm8(0, 120 - profile.normal)    # r0 = d12 + 120 = r5 + 62 (always >= 62)
        a.b("nik_e5_scale")
        a.label("nik_e5_hss")
        a.mov(0, 5)
        a.adds_imm8(0, 0x80)
        a.uxtb(0, 0)                  # unwrapped in 0..255
        a.adds_imm8(0, 120 - profile.high)    # r0 = d12 + 120 = unwrapped + 52 (always >= 52)
        a.label("nik_e5_scale")
        a.lsls(0, 0, 1)
        a.adds_imm3(0, 0, 1)          # x = 2*(d12 + 120) + 1
        a.ldr_lit(1, 0x0000AAAB)
        a.muls(0, 1)
        a.lsrs(0, 0, 17)              # q = floor((2*(d12+120)+1)/3)
        a.adds_imm8(0, 0x20)          # 0x70 - 80 = 0x20
        a.cmp_imm(0, 0xFF)
        a.bcc("bls", "nik_e5_ok")
        a.movs(0, 0xFF)
        a.label("nik_e5_ok")
        a.mov(2, 0)
    else:
        # 10 u/EV 品牌（Sony / Fuji / OM / Leica / Pentax）：
        # idx = fixed_b9 - (is_hss ? hss_off : norm_off)
        # x = (idx + 30) * 4 + 2; eff = clamp(0x58 + ((x * 0xCCCD) >> 18), 0, 0xFF)
        a.mov(0, 5)
        a.adds_imm8(0, 30)
        a.cmp_imm(6, 0)
        a.bcc("bne", "u10_hss")
        if profile.normal:
            a.subs_imm8(0, profile.normal)
        a.b("u10_scale")
        a.label("u10_hss")
        if profile.high:
            a.subs_imm8(0, profile.high)
        a.label("u10_scale")
        a.lsls(0, 0, 2)
        a.adds_imm3(0, 0, 2)          # x = 4*(r5 - off + 30) + 2 (always >= 30)
        a.ldr_lit(1, 0x0000CCCD)
        a.muls(0, 1)
        a.lsrs(0, 0, 18)              # q = floor(x / 5)
        a.adds_imm8(0, 0x58)          # 0x70 - 24 = 0x58
        a.cmp_imm(0, 0xFF)
        a.bcc("bls", "u10_ok")
        a.movs(0, 0xFF)
        a.label("u10_ok")
        a.mov(2, 0)


# TCM uses eighths for E5 and Canon B9. At the midpoint between 3 and
# 7 tenths, round toward the lower output.
TCM_FULL = 192
THIRD_LIMITS = ((2, 0), (5, 3), (9, 7), (10, 10))
THIRDS = bytes(next(value for end, value in THIRD_LIMITS if r < end) for r in range(10))


BUILD_DEFAULT = True
TX_INITIAL = "standard"
RX_INITIAL = "auto"


def menu_defaults(role):
    return {"default_enabled": BUILD_DEFAULT,
            "initial": TX_INITIAL if role == "tx" else {"auto": "enhanced", "standard": "standard"}[RX_INITIAL]}


def active_choice(requested, compiled, patched):
    return requested if patched and compiled else "standard"
