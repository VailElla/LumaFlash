"""Read the device UI fields back from an unpacked, built application.

The device verifiers exercise the renderers. This separate check makes a new
target without a known display path a build error, even if its RF tests pass.
"""
import struct


def verify(name, mod, image):
    import display_version as dv

    base = mod.DEVICE["base"] or 0
    spec = getattr(mod, "SPEC", None)

    def at(va, expected):
        off = va - base
        if off < 0 or image[off:off + len(expected)] != expected:
            raise ValueError(f"{name}: unexpected version field at {va:#x}")

    def glyph_table(data):
        # Relocatable tables have no fixed absolute address. The corresponding
        # emulator checks the calls that consume them, including coordinates.
        if data not in image:
            raise ValueError(f"{name}: missing release glyphs for {dv.TEXT}")

    def labels(en, cn):
        at(en, ("Ver:" + dv.TEXT).encode() + b"\0")
        at(cn, ("版本:" + dv.TEXT).encode() + b"\0")

    def menu(va, arg):
        fmt = image[va - base:va - base + 12]
        if len(fmt) != 12 or fmt[-1]:
            raise ValueError(f"{name}: unterminated menu version")
        text = fmt.split(b"\0")[0]
        if text.endswith(b".%d"):
            # Decode MOVW r2, #revision, independently of the assembler.
            a, b = struct.unpack_from("<HH", image, arg - base)
            if a & 0xFBF0 != 0xF240 or b & 0x8F00 != 0x0200:
                raise ValueError(f"{name}: unexpected menu argument instruction")
            revision = (a & 15) << 12 | (a & 0x400) << 1 | (b >> 12 & 7) << 8 | (b & 255)
            text = text % revision
        if text != dv.TEXT.encode():
            raise ValueError(f"{name}: incorrect menu version")

    if name in dv.SEGMENT_IDS:
        if name.startswith("x1r") and name.endswith("_g1"):
            ext = spec["x1r_ext"]
            at(ext["ver_tens"], bytes((0x80 + dv.TENS, 0xE0)))
            at(ext["ver_ones"], bytes((0x80 + dv.ONES, 0xE0)))
        elif name.startswith("x1r"):
            for (addr, *_), digit in zip(spec.ver_patches, (dv.TENS, dv.ONES), strict=True):
                at(addr, bytes((digit, 0x20)))
        elif name in ("x1tc", "x1tn", "x1ts"):
            ext = spec["x1t_ext"]
            for key in ("ver_v1_addr", "ver_v2_addr") if "ver_v1_addr" in ext else ("ver_v2_addr",):
                at(ext[key] + 18, bytes((0x80 + dv.TENS, 0xE0)))
                at(ext[key] + 26, bytes((0x80 + dv.ONES, 0xE0)))
        elif name in ("x1tf", "x1to"):
            at(mod.X1T_SPEC.row2_va + 6, bytes((dv.TENS, 0x20)))
            at(mod.X1T_SPEC.row2_va + 22, bytes((dv.ONES, 0x20)))
        else:
            first = mod.TT350_SPEC.ver_maj if hasattr(mod, "TT350_SPEC") else {
                "ad200": 0x08009334, "ad300": 0x080090D4, "ad200a": 0x080091C0,
                "ad200_v1": 0x080087B2, "tt350p": 0x080094DC,
            }[name]
            at(first, bytes((dv.TENS, 0x20)))
            at(first + 8, bytes((dv.ONES, 0x20)))
    elif name == "ad100":
        glyph_table(dv.glyphs(0x48))
    elif name == "ad100proii":
        for site in (0x0802F9FC, 0x08030484):
            at(site, struct.pack("<I", mod.VERSION_ADDR))
        at(mod.VERSION_ADDR, dv.cstring(16))
    elif name == "ad200proii_mask":
        labels(0x0803ADCC, 0x0803AE14)
        menu(0x080384F8, 0x080383E4)
    elif name in ("ad300proii", "ad400proii", "ad600proii", "ad600bmii"):
        string, pointer = spec.ext.ver_vas
        at(string, dv.cstring(16))
        at(pointer, struct.pack("<I", string))
    elif name in ("ad400", "ad1200", "ad600pro"):
        glyph_table(dv.table(210 if name == "ad600pro" else 222, 8, 4, 0x3F))
    elif name in ("ad600bm_g3", "v860iin_g3"):
        glyph_table(dv.glyphs(0x3F if name == "ad600bm_g3" else 0x40))
    elif name == "p2400":
        glyph_table(bytes(255 if c == "." else 4 * int(c) for c in dv.TEXT))
    elif name.startswith("x3pro"):
        ptr = struct.unpack_from("<I", image, spec.extras.ver_ptr_addr - base)[0]
        at(ptr, (dv.TEXT + "\0").encode("utf-16le").ljust(28, b"\0"))
    elif name.startswith("x3"):
        ui = getattr(mod, "UI_SPEC", spec)
        at(ui.version_table_addr, dv.cstring(len(ui.version_table_orig)))
    elif name.startswith("xpro"):
        glyph_table(dv.glyphs(0x46 if name.startswith("xpro2") else 0x40))
    elif name.startswith("x2t"):
        # First dot separates the year and month. Subsequent dots
        # advance one line within the right-hand column.
        table = dv.glyphs(0x45)
        head, tail = table.split(b"\x45", 1)
        glyph_table(head + b"\x45" + tail.replace(b"\x45", b"\xc5") + b"\xff")
        if name == "x2tc":
            width = sum(3 if c == "." else 7 for c in dv.TEXT)
            glyph_table(dv.table(width, 7, 3) + b"\xff")
        else:
            width = sum(4 if c == "." else 8 for c in dv.TEXT)
            glyph_table(dv.table(80 + width // 2, 8, 4) + b"\xff")
    elif name in ("xr", "xrs"):
        at(spec.xr_ver_fn + 16, dv.cstring(24))
    elif name.startswith(("v100", "v480", "v1mid")) or name == "luxmaster":
        from families.cm4_v100 import _MENU_ARGS
        if spec.ext_sl:
            addr, en, cn = spec.ext_sl.ver_sites
            labels(en - len(b"Version: "), cn - len("固件版本: ".encode()))
        else:
            addr = spec.ext_lm.ver_site
        menu(addr, _MENU_ARGS[name])
    elif name.startswith(("it30", "it32")):
        if name == "it32r":
            labels(0x0805B374, 0x0805B3C0)
        else:
            labels(spec.ext.ver_en_va, spec.ext.ver_cn_va)
    elif name in ("ad600", "ad600m"):
        glyph_table(dv.table(1, 6, 3, 0x3F, reverse=True, digit_base=0x80))
    elif name.startswith(("ad360ii", "tt685", "v860ii")) and not name.startswith("v860iii"):
        glyph_table(dv.table(0, 6, 3, reverse=True))
    elif name.startswith(("v1", "v860iii")):
        glyph_table(dv.table(168, 7, 3))
    else:
        raise ValueError(f"{name}: no device version check")
