"""Build first-generation XPro pages from the control sources alone."""
import argparse
import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from textwrap import wrap

HERE = Path(__file__).resolve().parent
TARGET = HERE.parents[2] / "keypatch/families/xpro_pages_code.py"
SOURCES = ("entry.S", "highlight.c", "pages.c", "banks.h", "journal.h",
           "../../shared/trigger_menu.h", "../../shared/dial_menu.h",
           "../../shared/lamp_sequence.h", "../../shared/quiet_channels.h",
           "display.c", "display.S", "usb_display.c", "usb_display.S")


def link(folder, kind, base):
    elf = folder / "pages.elf"
    binary = folder / "pages.bin"
    panel = kind == "PANEL"
    start = "highlight" if panel else "pages"
    sources = [HERE / path for path in (SOURCES[:2] if panel else SOURCES[2:3])]
    subprocess.run([
        "arm-none-eabi-gcc", "-mcpu=cortex-m0", "-mthumb", "-nostdlib", "-Oz", "-ffreestanding",
        "-fno-jump-tables", "-fno-tree-switch-conversion", "-ffunction-sections", "-Wall", "-Wextra",
        "-Werror", "-DXPRO_" + kind, f"-Wl,-Ttext={base:#x},-e,{start},--build-id=none",
        *sources, "-o", elf,
    ], check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", elf, binary], check=True)
    body = binary.read_bytes()
    lines = subprocess.check_output(["arm-none-eabi-nm", "-ng", elf], text=True)
    offsets = {name: int(val, 16)-base for val, section, name in map(str.split, lines.splitlines())
               if section == "T" and not name.startswith("_") and int(val, 16)-base < len(body)}
    if not body or start not in offsets or (panel and (offsets[start] or len(body) > 624)):
        raise ValueError("invalid controller layout")
    return body + b"\xff" * (-len(body) % 4), offsets


# The C image ends twelve bytes below the updater limit. Only reclaim the
# verified display routines, keeping earlier STEP data and the normal power,
# radio and settings helpers between them. The two menu and two group entries
# must remain reachable at the original addresses.
C_ROWS = (
    (0x3BA4, 0x3DB4, "menu_entry menu_fields mark radio_icon"),
    (0x3DFC, 0x40D6, "pages .rodata.labels .rodata.pages"),
    (0x4130, 0x4532, "dm_event .rodata.shoot"),
    (0x52E0, 0x5378, "fill_screen mode_label valid"),
    (0x54E4, 0x5600, "survey_add"),
    (0x570C, 0x5800, "sample"),
    (0x5CA0, 0x5DE8, "single_group"),
    (0x627C, 0x65B0, "zoom times_hz cue_valid.* fec.* multi_label"),
    (0x662C, 0x68A0, "multi_entry draw_groups checksum .rodata.times_text"),
    (0x68A0, 0x6D72, "groups_entry compensation dash footer_icon icon ready .rodata.captions "
                     "word.* button invert_large text dm_next put tm_stop .rodata.group .rodata.tcm "
                     "bulb dm_stop .rodata.dist .rodata.light battery_icon .rodata.step fast_icon "
                     "hot_icon lamp_icon speaker standby status_icon .rodata.beep .rodata.stby "
                     ".rodata.sync .rodata.title .rodata.zoom_auto"),
    (0x6F24, 0x7294, "bank .rodata.options"),
    (0x73F6, 0x75E4, "info_tail draw .rodata.off"),
)
C_HELPERS = {
    "glyph": 0x6134, "invert_menu": 0x46D8, "beeper": 0x53B0, "finish_menu": 0x4532,
    "group_name": 0x543C, "manual": 0x5800, "multi_info": 0x7294, "mark_group": 0x5A18,
    "footer": 0x5DE8, "digit_odd": 0x6190, "digit_even": 0x60E4, "digit_large": 0x5F78,
    "digit_medium": 0x5EC4, "big_letter": 0x56BC, "big_manual": 0x6DD8, "big_mode": 0x6D72,
    "times_unit": 0x5FD4, "hz_unit": 0x6094,
}


def canon(folder, panel):
    elf, binary, script = (folder / name for name in ("split.elf", "split.bin", "split.ld"))
    targets = {**C_HELPERS, "invert": C_HELPERS["mark_group"] + panel["invert"]}
    sections = [f"{k} = {0x08000001+v:#x};" for k, v in targets.items()]
    sections += ["ENTRY(menu_entry)", "SECTIONS {"]
    for i, (start, end, labels) in enumerate(C_ROWS):
        names = [s if s.startswith(".") else ".text."+s for s in labels.split()]
        parts = " ".join(f"*({name})" for name in names)
        sections.append(f"  .row{i} {0x08000000+start:#x} : {{ {parts} }}")
        sections.append(f'  ASSERT(SIZEOF(.row{i}) <= {end-start}, "LCD row {i} overflow")')
    sections += [
        "  .rest : { *(.text*) *(.rodata*) *(.data*) *(.bss*) *(COMMON) }",
        '  ASSERT(SIZEOF(.rest) == 0, "unplaced control or display section")', "}",
    ]
    script.write_text("\n".join(sections)+"\n")
    cc = ["arm-none-eabi-gcc", "-mcpu=cortex-m0", "-mthumb", "-nostdlib"]
    flags = ["-Oz", "-ffreestanding", "-fno-jump-tables", "-fno-tree-switch-conversion",
             "-ffunction-sections", "-fdata-sections", "-Wall", "-Wextra", "-Werror",
             "-fno-forward-propagate", "-fno-move-loop-invariants"]
    objects = []
    for name, args in (("display.S", ()), ("display.c", (*flags, "-fno-tree-sink")),
                       ("pages.c", (*flags, "-DXPRO_C", "-fno-inline-functions-called-once"))):
        obj = folder / (name+".o")
        subprocess.run([*cc, *args, "-c", HERE / name, "-o", obj], check=True)
        objects.append(obj)
    subprocess.run([*cc, "-Wl,--build-id=none", "-T", script, *objects, "-o", elf], check=True)
    lines = subprocess.check_output(["arm-none-eabi-nm", "-ng", elf], text=True)
    symbols = {name: int(address, 16) for address, typ, name in map(str.split, lines.splitlines())
               if typ == "T"}
    for label, addr in (("menu_entry", 0x3BA4), ("fill_screen", 0x52E0), ("multi_entry", 0x662C),
                        ("groups_entry", 0x68A0), ("info_tail", 0x73F6)):
        if symbols[label] != 0x08000000 + addr:
            raise ValueError(f"{label} moved")
    out = ["C_SYMBOLS = {", *(f'    "{k}": {v:#x},' for k, v in symbols.items()), "}", "C_ROWS = ("]
    for i, (start, end, _) in enumerate(C_ROWS):
        subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "-j", f".row{i}", elf, binary], check=True)
        body = binary.read_bytes()
        if not 0 < len(body) <= end-start:
            raise ValueError("Invalid display row")
        out.extend([f"    ({start:#x}, {end:#x}, bytes.fromhex(",
                    *(f'        "{s}"' for s in wrap(body.hex(), 96)), "    )),"])
    return [*out, ")"]


def small_menu(folder, model):
    """Keep the title/version, KEY, editing, scroll bar and native settings."""
    p = model == "P"
    entry, body, end = (0x3728, 0x3734, 0x3c18) if p else (0x3850, 0x3ddc, 0x41de)
    addresses = {
        "glyph": 0x59d8 if p else 0x5a0c, "invert_menu": 0x425c if p else 0x4384,
        "beeper": 0x4c6c if p else 0x4ca0, "standby": 0x5e18 if p else 0x5e4c,
        "lamp_icon": 0x5d44 if p else 0x5d78, "finish_menu": 0x40b6 if p else 0x41de,
        "p_key": 0x4044,
    }
    elf, binary, script = (folder / name for name in ("menu.elf", "menu.bin", "menu.ld"))
    lines = [f"{k} = {0x08000001+v:#x};" for k, v in addresses.items()]
    lines.extend([
        "ENTRY(menu_entry)", "SECTIONS {",
        f"  .entry {0x08000000+entry:#x} : {{ *(.text.menu_entry) }}",
        f"  .body {0x08000000+body:#x} : {{ *(.text*) *(.rodata*) }}",
        f'  ASSERT(SIZEOF(.body) <= {end-body}, "C.Fn field overflow")',
        "  .rest : { *(.data*) *(.bss*) *(COMMON) }",
        '  ASSERT(SIZEOF(.rest) == 0, "unexpected menu state")', "}",
    ])
    script.write_text("\n".join(lines)+"\n")
    subprocess.run([
        "arm-none-eabi-gcc", "-mcpu=cortex-m0", "-mthumb", "-nostdlib", "-Oz", "-ffreestanding",
        "-fno-jump-tables", "-fno-tree-switch-conversion", "-ffunction-sections", "-fdata-sections",
        "-Wall", "-Wextra", "-Werror", "-DMENU_" + model, "-Wl,--gc-sections,--build-id=none",
        "-T", script, HERE / "display.S", HERE / "display.c", "-o", elf,
    ], check=True)
    result = [f"MENU_{model} = ("]
    for name, start in ((".entry", entry), (".body", body)):
        subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "-j", name, elf, binary], check=True)
        raw = binary.read_bytes()
        if not raw:
            raise ValueError(f"missing {name}")
        result.extend([f"    ({start:#x}, bytes.fromhex(",
                       *(f'        "{s}"' for s in wrap(raw.hex(), 96)), "    )),"])
    return [*result, ")"]


def usb_lcd(folder):
    """Preserve each original C entry. Keep separate bounds for the font tables."""
    rows = (
        (0x5de8, 0x5ec4, ".text.footer .text.footer_fields"),
        (0x5f78, 0x600c, ".text.large"),
        (0x600c, 0x6044, ".text.digit_unit"),
        (0x6044, 0x6094, ".text.small"),
        (0x6094, 0x60e4, ".text.unit_half .text.error_label"),
        (0x61f4, 0x627c, ".text.lock_entry"),
        (0x65b0, 0x662c, ".text.reset_entry"),
        (0x6d0c, 0x6d72, ".text.banner"),
        (0x7630, 0x76c0, ".text.radio_test .rodata.label.1 .rodata.banners"),
        (0x7730, 0x77be, ".text.error_entry"),
        (0x9e56, 0x9ef8, ".text.lcd_prefix .text.lcd_entry"),
        (0xece4, 0xede7, ".rodata.label.0"),
    )
    targets = {"glyph": 0x6134, "digit": 0x60e4, "fill": 0x52e0, "flush": 0xe388,
               "command": 0xea90, "data": 0xead0, "resume": 0x9ef8}
    lines = [f"{k} = {0x08000001+v:#x};" for k, v in targets.items()]
    lines.append("SECTIONS {")
    for i, (start, end, names) in enumerate(rows):
        pieces = " ".join(f"*({name})" for name in names.split())
        lines.append(f"  .part{i} {0x08000000+start:#x} : {{ {pieces} }}")
        lines.append(f'  ASSERT(SIZEOF(.part{i}) <= {end-start}, "USB LCD {i} overflow")')
    lines.extend(["  .rest : { *(.text*) *(.rodata*) *(.data*) *(.bss*) *(COMMON) }",
                  '  ASSERT(SIZEOF(.rest) == 0, "unplaced USB LCD section")', "}"])
    elf, binary, script = (folder / name for name in ("lcd.elf", "lcd.bin", "lcd.ld"))
    script.write_text("\n".join(lines)+"\n")
    subprocess.run([
        "arm-none-eabi-gcc", "-mcpu=cortex-m0", "-mthumb", "-nostdlib", "-Oz", "-ffreestanding",
        "-ffunction-sections", "-fdata-sections", "-Wall", "-Wextra", "-Werror",
        "-Wl,--build-id=none", "-T", script, HERE/"usb_display.S", HERE/"usb_display.c", "-o", elf,
    ], check=True)
    result = ["USB_C = ("]
    for i, (start, end, _) in enumerate(rows):
        subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "-j", f".part{i}", elf, binary], check=True)
        raw = binary.read_bytes()
        if not 0 < len(raw) <= end-start:
            raise ValueError(f"invalid USB LCD range {i}")
        result.extend([f"    ({start:#x}, bytes.fromhex(",
                       *(f'        "{s}"' for s in wrap(raw.hex(), 96)), "    )),"])
    return [*result, ")"]


def build(folder):
    raw = b"".join((HERE / path).read_bytes() for path in SOURCES)
    result = ['"""Generated by devices/xproc/pages/rebuild.py. No device input."""',
              f'SOURCE_SHA256 = "{hashlib.sha256(raw).hexdigest()}"']
    for kind in ("PANEL", "EEPROM", "P"):
        code, offsets = link(folder, kind, 0)
        if kind == "PANEL":
            panel = offsets
        if (code, offsets) != link(folder, kind, 0x0800B74C):
            raise ValueError(f"address dependency in {kind}")
        result.extend([f"{kind}_OFFSETS = {{", *(f'    "{n}": {v},' for n, v in offsets.items()),
                       "}", f"{kind} = bytes.fromhex(", *(f'    "{s}"' for s in wrap(code.hex(), 96)), ")"])
    result.extend(canon(folder, panel))
    for model in ("F", "P"):
        result.extend(small_menu(folder, model))
    result.extend(usb_lcd(folder))
    return "\n".join(result) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    with TemporaryDirectory() as temp:
        source = build(Path(temp))
    if parser.parse_args().write:
        TARGET.write_text(source, encoding="utf-8", newline="\n")
    if TARGET.read_text(encoding="utf-8") != source:
        raise SystemExit("Regenerate XPro pages with Arm GNU 14.2.1")
    print("XPro pages match their sources")
