"""Local timing edits for colour displays. Addresses are Thumb VAs in the
verified working image (including RC9/PR3), never offsets into a G3 footer.

Keep this module usable by the desktop and Android builders without Capstone.
Each family consumes the same reversible plan in its normal apply/verify path.
The firmware suite independently executes the timing instructions.
"""
from __future__ import annotations

from dataclasses import dataclass
from struct import pack

# LVGL time is in its original millisecond tick domain. The 20 ms cadence
# already ships on the BM II. This is a scheduling target, not a panel rating.
FRAME = 20
PAGE = 5 * FRAME
DELAY = 10
FADE = 4 * FRAME
UNLOCK = 8 * FRAME
SCROLL_MIN = 3 * FRAME
SCROLL_MAX = 5 * FRAME

# TouchGFX advances once per GUI tick. Leave VSYNC and the tick source alone.
SLIDE_TICKS = 7
WHEEL_TICKS = 8
FLING_FACTOR = 2
GROUP_TICKS = 8
GROUP_STEP = 640 // GROUP_TICKS


@dataclass(frozen=True)
class LVGL:
    kind: str
    period: int
    anim: int
    refresh: int
    scroll: int
    page: int
    extra: tuple[int, ...] = ()


# anim/refresh: MOVS r1,period at lv_timer_create. scroll: first X clamp.
# page: first direct screen call (iT32: RAM timings, X3: paired object slide).
# X3 extras: opacity, two slide sites, fade. RC9: relocated case, unlock override.
LV = {
    "ad100proii": LVGL("studio", 30, 0x08017F18, 0x08021CEE, 0x0802A190, 0),
    "ad200proii_mask": LVGL("studio", 30, 0x0801A34C, 0x08028E42, 0x08032B78, 0x08018F34),
    "ad300proii": LVGL("proii", 30, 0x080212D0, 0x0802B452, 0x08033736, 0x08014A14),
    "ad400proii": LVGL("proii", 30, 0x08021A84, 0x0802BC5A, 0x0803407E, 0x080162E0),
    "ad600proii": LVGL("proii", 30, 0x080212B0, 0x0802B3DE, 0x08033802, 0x08015D44),
    "ad600bmii": LVGL("proii", 20, 0x0801EFF0, 0x08028E2E, 0x08031212, 0x08014AEC),
    "x3c": LVGL("x3", 28, 0x08017460, 0x080280FC, 0x08030FF8, 0x0803437A, (0x080061C2, 0x0800FF3C, 0x080159A0, 0x0802587C)),
    "x3s": LVGL("x3", 28, 0x08017348, 0x08027FE4, 0x08030EE0, 0x0803425A, (0x080061C6, 0x0800FED8, 0x08015888, 0x08025764)),
    "x3n": LVGL("x3", 28, 0x08017348, 0x08027FE4, 0x08030EE0, 0x0803425A, (0x080061C6, 0x0800FED8, 0x08015888, 0x08025764)),
    "x3f": LVGL("x3", 28, 0x08017348, 0x08027FE4, 0x08030EE0, 0x0803425A, (0x080061C6, 0x0800FED8, 0x08015888, 0x08025764)),
    "x3o": LVGL("x3", 28, 0x08017304, 0x08027FA0, 0x08030E9C, 0x08034216, (0x080061C2, 0x0800FEA8, 0x08015850, 0x08025720)),
    "x3l": LVGL("x3", 28, 0x0801739C, 0x08028044, 0x08030F40, 0x080342BA, (0x080061C6, 0x0800FF20, 0x080158DC, 0x080257C4)),
    "v100c": LVGL("v100", 30, 0x08020688, 0x08031432, 0x0803DDC8, 0x0801D04C, (0x08082602, 0x0809F96E)),
    "v100n": LVGL("v100", 30, 0x0801FDE8, 0x08030C62, 0x0803D5F4, 0x0801C444, (0x08081AFA, 0x0809ECE4)),
    "v100s": LVGL("v100", 30, 0x080208A4, 0x08031582, 0x0803DF14, 0x0801D30C, (0x0808257E, 0x0809F8EA)),
    "v100f": LVGL("v100", 30, 0x08020780, 0x08031512, 0x0803DEA4, 0x0801D1B8, (0x080825EE, 0x0809F95A)),
    "v100o": LVGL("v100", 30, 0x0801FD0C, 0x08030A16, 0x0803D3A8, 0x0801C56C, (0x080818AA, 0x0809EC16)),
    "v480c": LVGL("v480", 30, 0x08021068, 0x080322E6, 0x0803EC7C, 0x0801D760),
    "v480n": LVGL("v480", 30, 0x08020548, 0x08031822, 0x0803E1B8, 0x0801C8E0),
    "v480s": LVGL("v480", 30, 0x08021070, 0x080322A2, 0x0803EC38, 0x0801D7C4),
    "v480f": LVGL("v480", 30, 0x08020E0C, 0x0803209E, 0x0803EA34, 0x0801D59C),
    "v480o": LVGL("v480", 30, 0x080202B4, 0x080314D2, 0x0803DE68, 0x0801CA2C),
    "v1midc": LVGL("v480", 30, 0x08020D00, 0x08031F7E, 0x0803E914, 0x0801D400),
    "v1midn": LVGL("v480", 30, 0x0802023C, 0x08031516, 0x0803DEAC, 0x0801C5B0),
    "v1mids": LVGL("v480", 30, 0x08020D48, 0x08031F7A, 0x0803E910, 0x0801D478),
    "v1midf": LVGL("v480", 30, 0x08020B44, 0x08031DD6, 0x0803E76C, 0x0801D2AC),
    "v1mido": LVGL("v480", 30, 0x080201D0, 0x080313EE, 0x0803DD84, 0x0801C760),
    "luxmaster": LVGL("lux", 30, 0x08012F18, 0x080230D2, 0x0802F9BC, 0x08011448),
    "it30proc": LVGL("it30", 30, 0x08023C10, 0x08033D4A, 0x080403E0, 0x08020772),
    "it30pron": LVGL("it30", 30, 0x08023124, 0x080332D2, 0x0803F968, 0x0801FBEE),
    "it30pros": LVGL("it30", 30, 0x08023BB8, 0x08033C96, 0x0804032C, 0x08020792),
    "it30prof": LVGL("it30", 30, 0x080239A4, 0x08033B02, 0x08040198, 0x08020592),
    "it30proo": LVGL("it30", 30, 0x080237B8, 0x080338A2, 0x0803FF38, 0x080201F6),
    "it30prol": LVGL("it30", 30, 0x08023540, 0x080336CA, 0x0803FD60, 0x08020136),
    "it32": LVGL("it32", 30, 0x08031E90, 0x08042E32, 0x0804F5A0, 0x0802D69C, (0x0802DA2C,)),
    "it32_wz": LVGL("it32", 30, 0x08032054, 0x08042FF6, 0x0804F764, 0x0802D860, (0x0802DBF0,)),
    "it32r": LVGL("it32", 30, 0x08031E50, 0x08042DBA, 0x0804F528, 0x0802D686, (0x0802DA14,)),
}


@dataclass(frozen=True)
class TouchGFX:
    first: int
    wheel: int
    card: tuple[int, int]
    groups: tuple[int, int, int, int]
    drawer: tuple[int, int]
    slides: int = 9


GFX = {
    "x3pro": TouchGFX(0x0803AA16, 0x080967EE, (0x08054580, 0x08054458),
                      (0x08086C12, 0x08086CBC, 0x0808800E, 0x08088050), (0x080781C6, 0x08078268), 10),
    "x3pros": TouchGFX(0x0803A9FA, 0x08094082, (0x08052C44, 0x08052D34),
                       (0x080844C0, 0x080845C4, 0x08085A00, 0x08085A4E), (0x080762BA, 0x0807635C)),
    "x3pron": TouchGFX(0x0803AA72, 0x0809442A, (0x08052CD4, 0x08052DC4),
                       (0x0808489E, 0x08084948, 0x08085D18, 0x08085D66), (0x08076446, 0x080764E8)),
    "x3prof": TouchGFX(0x0803A982, 0x08093F3A, (0x08052BC4, 0x08052CB4),
                       (0x0808445E, 0x08084508, 0x080858D8, 0x08085926), (0x080761A2, 0x08076258)),
    "x3proo": TouchGFX(0x0803A95A, 0x08093FDA, (0x08052BB0, 0x08052CA0),
                       (0x08084476, 0x08084520, 0x0808597C, 0x080859CA), (0x080761DA, 0x0807627C)),
}


def _mov(reg, value):
    return bytes((value, 0x20 + reg))


def _wide(reg, value):
    # MOV.W, unrotated imm8. Preserve instruction width and condition flags.
    return bytes((0x4F, 0xF0, value, reg))


def _scroll(layout):
    # lv_anim_speed_to_time still computes distance * 1000 / (dimension/2).
    # Only the two bounds change. Preserve the branches, both endpoints,
    # LV_EVENT_SCROLL_BEGIN and the native easing and completion functions.
    if layout.kind in ("studio", "proii"):
        stride = 0x50 if layout.kind == "studio" else 0x52
        yield (layout.scroll - (0x1A if stride == 0x50 else 0x1C), bytes.fromhex("4ff4c876"), _wide(6, SCROLL_MAX), "scroll limit")
        old = bytes.fromhex("c82801d2c82002e0b04200d930460b90")
    elif layout.kind == "lux":
        stride = 0x60
        old = bytes.fromhex("c82838bfc82004d3b0f5c87f88bf4ff4c8700b90")
    elif layout.kind == "x3":
        stride = 0x50
        old = bytes.fromhex("642800d26420c82800d9c8200b90")
    else:
        stride = 0x5C
        old = bytes.fromhex("642838bf642002d3c82888bfc8200b90")
    new = bytearray(old)
    new[0] = new[4] = SCROLL_MIN
    if layout.kind == "lux":
        new[8:12] = bytes((0xB0, 0xF1, SCROLL_MAX, 0x0F))  # CMP.W r0, imm8
        new[14:18] = _wide(0, SCROLL_MAX)
    elif layout.kind == "x3":
        new[6] = new[10] = SCROLL_MAX
    elif layout.kind not in ("studio", "proii"):
        new[8] = new[12] = SCROLL_MAX
    for delta, axis in ((0, "X"), (stride, "Y")):
        yield layout.scroll + delta, old, bytes(new), "scroll " + axis


# Offsets relative to the first BL. Some cases branch to a common call after
# pushing auto_del between delay and duration. Scanning for BL alone misses them.
_V_DIRECT = (-8, 0x1A, 0x3A, 0x54, 0x6C, 0xB4, 0xC8)
_V_SHARED = (-0x2E, 0x82, 0x92, 0xA2)


def _pages(layout):
    p = layout.page
    if layout.kind == "studio":
        # AD100 II uses an immediate load. AD200 II has zero motion, 20 ms
        # deferred load and a separate page re-entry timer.
        if p:
            yield p + 0xBE, _mov(1, 230), _mov(1, UNLOCK), "page unlock"
        return
    if layout.kind == "proii":
        yield p - 6, _mov(2, 100), _mov(2, FADE), "screen fade"
        return
    if layout.kind == "x3":
        opacity, east, west, fade = layout.extra
        yield opacity, bytes.fromhex("4ff4fa71"), _wide(1, PAGE), "opacity in/out"
        yield p, bytes.fromhex("4ff49677"), _wide(7, PAGE), "paired menu slide"
        for site in (east, west, p + 0x6B8):
            yield site, _mov(2, 200), _mov(2, PAGE), "screen slide"
        yield fade, _mov(2, 100), _mov(2, FADE), "screen fade"
        return
    if layout.kind == "it32":
        # The factory-reset dialog also reads this duration. Compensate its
        # ADD.W r1,r0,#600 so the default guard stays at 800 ms. The alternate
        # 30+20 ms motion keeps its timing, with a longer guard (630 -> 730).
        guard, = layout.extra
        yield p, _mov(0, 40), _mov(0, DELAY), "page delay"
        yield p + 4, _mov(0, 200), _mov(0, PAGE), "page duration"
        yield guard, bytes.fromhex("00f51671"), bytes.fromhex("00f52f71"), "confirmation guard"
        return
    if layout.kind == "lux":
        for offset in (-0x24, -8, 0x14, 0x32, 0x54, 0x76, 0x9A, 0xB2,
                       *range(0xD0, 0x184, 0x12), 0x184, 0x1AC, 0x1BE, 0x1D0, 0x1E6):
            yield p + offset, _mov(2, 200), _mov(2, PAGE), "page duration"
        yield p + 0x232, _mov(1, 230), _mov(1, UNLOCK), "page unlock"
        return
    if layout.kind == "it30":
        direct = (-8, 0x18, 0x38, 0x50, 0x68, 0xC0, 0xD4)
        shared = (-0x20, 0x7E, 0x8E, 0x9E, 0xAE)
        unlock = p + 0x214
    else:
        direct, shared = _V_DIRECT, _V_SHARED
        if layout.kind == "v100":
            # RC9 moves case 2 into two out-of-line fragments, and reassigns
            # the timer on each switch. Keep its 50/60 ms special mode intact.
            case, override = layout.extra
            yield case, _mov(3, 40), _mov(3, DELAY), "page delay"
            yield case + 0x1754, _mov(2, 200), _mov(2, PAGE), "page duration"
            yield override, bytes.fromhex("4ff49671"), _wide(1, UNLOCK), "page unlock override"
            unlock = p + 0x146
        elif layout.kind == "v480":
            shared += (-0x1E,)
            unlock = p + 0x148
        else:
            raise ValueError(f"Unknown LVGL layout {layout.kind}")
    for offset in direct + shared:
        yield p + offset, _mov(3, 40), _mov(3, DELAY), "page delay"
        yield p + offset + (4 if offset in shared else 2), _mov(2, 200), _mov(2, PAGE), "page duration"
    yield unlock, bytes.fromhex("4ff49671"), _wide(1, UNLOCK), "page unlock"


def _lvgl(layout):
    if layout.period > FRAME:
        for site, name in ((layout.anim, "animation"), (layout.refresh, "refresh")):
            yield site, _mov(1, layout.period), _mov(1, FRAME), name + " timer"
    yield from _scroll(layout)
    yield from _pages(layout)


def _gfx(g):
    # Each generated constructor packs {ticks, current=0} at +9. Cover and
    # slide use four vtables, all dispatch the same count-up/ease/finish ABI.
    offsets = (0, 0x254, 0x438, 0x61E, 0x1000, 0x11E6, 0x13CA, 0x15AE, 0x1792, 0x1976)
    for offset in offsets[:g.slides]:
        yield g.first + offset, _mov(3, 20), _mov(3, SLIDE_TICKS), "slide ticks"
    cover = g.first + (0x1B5A if g.slides == 10 else 0x1976)
    for n in range(15):
        yield cover + n * 0x220, _mov(3, 20), _mov(3, SLIDE_TICKS), "cover ticks"

    # Before min(abs(delta), ticks), cap both explicit and default requests.
    # Negative (use default) compares high unsigned. Zero still jumps directly.
    # CMP r5,N / SUB.W r3,r0,r6 / IT HS / MOVHS.W r5,N
    old = bytes.fromhex("002da0eb0603b8bfb4f98850")
    new = bytes((WHEEL_TICKS, 0x2D)) + old[2:6] + bytes.fromhex("28bf") + _wide(5, WHEEL_TICKS)
    yield g.wheel, old, new, "wheel ticks"
    # ScrollableContainer +0xb8/+0xba holds numerator/denominator. Keep
    # the original drag thresholds, signed displacement and final position.
    yield g.wheel + 0x1092, pack("<HH", 7, 1), pack("<HH", FLING_FACTOR, 1), "fling ratio"

    # Screen1_1View also animates its own children, independently of the
    # generated screen transitions. Both MoveAnimator directions use +0x32.
    for site in g.card:
        yield site, _mov(3, 12), _mov(3, SLIDE_TICKS), "group card"

    # The vertical preview starts at either end of a 640-pixel track. Keep
    # the original countdown, invalidations and final focus handoff together.
    # Replace -32*k with MOVS/MULS/RSBS for -80*k. The first sequence has
    # an unrelated ADD.W for the preview address between MULS and RSBS.
    up, down, forward, reverse = g.groups
    yield up, _mov(1, 20), _mov(1, GROUP_TICKS), "group up"
    yield down, _mov(3, 20), _mov(3, GROUP_TICKS), "group down"
    yield forward, bytes.fromhex("c4f11404c4ebc424"), (
        bytes((0xC4, 0xF1, GROUP_TICKS, 4)) + _mov(3, GROUP_STEP) + bytes.fromhex("6343")
    ), "group forward phase"
    yield forward + 12, bytes.fromhex("6301"), bytes.fromhex("5b42"), "group forward y"
    yield reverse, bytes.fromhex("c4ebc4246101"), _mov(1, GROUP_STEP) + bytes.fromhex("61434942"), "group reverse y"

    # Signed byte at drawer+0x1ffa. Both finger release and programmatic
    # actions use the same clamped update, leaving direct dragging untouched.
    show, hide = g.drawer
    for site, reg, sign in ((show, 3, 1), (hide, 3, -1), (hide + 0x1C4, 2, -1), (hide + 0x1F0, 2, 1)):
        yield site, _mov(reg, sign * 42 & 255), _mov(reg, sign * GROUP_STEP & 255), "drawer step"


def regions(device, *, base=0):
    """Return reversible (VA or payload offset, original, replacement, note)."""
    edits = _gfx(GFX[device]) if device in GFX else _lvgl(LV[device])
    result = []
    end = base
    for va, old, new, label in sorted(edits):
        if va < end or va % 2 or not old or len(old) != len(new) or old == new:
            raise ValueError(f"{device}: invalid UI timing edit at {va:#x}")
        end = va + len(old)
        result.append((va - base, old, new, "UI motion: " + label))
    return result


def check(device, image, base, *, patched):
    """Fail closed on mismatched timing instructions (also for legacy adapters)."""
    for offset, old, new, label in regions(device, base=base):
        if image[offset:offset + len(old)] != (new if patched else old):
            raise ValueError(f"{device} {label} mismatch at {base + offset:#x}")
