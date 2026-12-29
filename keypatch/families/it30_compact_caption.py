"""Chinese captions for the iT30 Pro native carousel without Gr."""
from . import it_display, ttl_labels
from .lvgl_menu_font import build_menu_font
from .touch_glyphs import IT30_COMPACT_TTL

# These banks hold preset title/actions only in a Gr build. The native
# compact presenter reuses those erased banks; the build never emits both.
FONT = it_display.CARD
TEXT = 0x080AB800
END = 0x080AC000


def font(ext):
    face = build_menu_font(FONT, ext.lv_get_glyph_dsc_fmt_va,
                           ext.lv_get_bitmap_fmt_va, 24, 5, 4, IT30_COMPACT_TTL)
    if FONT + len(face) > TEXT:
        raise ValueError("iT30 compact MENU24 glyphs exceed the preset bank")
    return face


def captions(role):
    if role == "tx":
        title, default, alternate = ttl_labels.TX_CN, ttl_labels.STANDARD_CN, ttl_labels.LINEAR_CN
    elif role == "rx":
        title, default, alternate = ttl_labels.RX_CN, ttl_labels.AUTO_CN, ttl_labels.STANDARD_ONLY_CN
    else:
        raise ValueError("Unknown compact TTL caption")
    return f"{title} · {default}", f"{title} · {alternate}"


def build(a, ext, roles):
    # r0 is the label, r1 is the original English string, r2 is the
    # existing masked preference, and r3 is the current LCD language.
    # Only the presentation branch changes; keep the English tail call.
    for role in roles:
        a.label("text_" + role)
        a.cmp_i(3, 0)
        a.bcc16("ne", "render_" + role)
        a.cmp_i(2, 0)
        a.bcc16("ne", "alternate_" + role)
        a.adr(1, "default_string_" + role)
        a.b16("render_" + role)
        a.label("alternate_" + role)
        a.adr(1, "alternate_string_" + role)
        a.label("render_" + role)
        a.b(ext.lv_label_set_text_va)
    for role in roles:
        default, alternate = captions(role)
        a.cstr("default_string_" + role, default)
        a.cstr("alternate_string_" + role, alternate)
    return a.build()
