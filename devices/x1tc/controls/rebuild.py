"""Build the X1T numeric controls at each board's checked AVR byte addresses."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import textwrap

HERE = Path(__file__).resolve().parent
FAMILY = HERE.parents[2] / "keypatch/families"
SOURCES = ("pages.c", "board.h", "glass.h", "monitor.S", "../../shared/trigger_menu.h",
           "../../shared/dial_menu.h", "../../shared/lamp_sequence.h",
           "../../shared/quiet_channels.h")

# Leave six bytes for LDI line / JMP compensation at each of the three
# original entries. Do not shift any camera, settings or display callers.
BOARDS = {
    "x1tc": (0x4192, (
        (0x233E, 0x2596, ".comp .text.fraction .text.digits .text.dm_check"),
        (0x2596, 0x27EE, ".display .text.cue_advance"),
        (0x27EE, 0x2A2C, ".text.survey_add .text.survey_sort .text.cue_arm"),
        (0x312E, 0x3CD2, ".groups .text.dm_event .text.bank .text.survey .text.show .text.cue_valid .text.ready"),
        (0x3CEC, 0x3E0E, ".normal_lookup .lookup .text.read_bank"),
        (0x3E22, 0x3FA8, ".normal_merge .text.level_ok .text.checksum .text.put .text.indicator "
                         ".text.tm_reset .text.dm_next .text.tm_stop"),
        (0x3FC6, 0x4152, ".fixed_lookup .text.dm_copy .text.dm_stop .text.dm_lens .text.cue_stop "
                         ".text.tm_count .text.tm_turn"),
        (0x4172, 0x4192, ".fixed_merge"),
        (0x4192, 0x43A4, ".start .text.battery"),
        (0x43A4, 0x444A, ".off .text.monitor_digits"),
    )),
    "x1tn": (0xECF4, (
        (0x1EFC, 0x214A, ".comp .text.fraction .text.digits"),
        (0x214A, 0x23A2, ".text.show .text.level_ok .text.checksum"),
        (0x23A2, 0x25E0, ".text.survey .text.survey_add"),
    )),
    "x1ts": (0xA362, ()),
}
USB = {"x1tc": 0x10000, "x1tn": 0xfd00, "x1ts": 0xb700}


def usb(folder, did):
    start = USB[did]
    elf, script, binary = (folder/name for name in ("usb.elf", "usb.ld", "usb.bin"))
    script.write_text(f"""ENTRY(_start)
SECTIONS {{
    .text {start+128:#x} : {{ *(.start) *(.text*) }}
    .data : {{ *(.data*) *(.bss*) *(.rodata*) *(COMMON) }}
    ASSERT(SIZEOF(.data) == 0, "unexpected AVR USB state")
}}""")
    subprocess.run([
        "zig", "cc", "-target", "avr-freestanding", "-mcpu=atxmega128b1", "-mmcu=atxmega128b1",
        "-std=gnu11", "-Oz", "-nostdlib", "-ffreestanding", "-fno-builtin", "-fno-unwind-tables",
        "-fno-jump-tables", "-ffunction-sections", "-fno-inline-functions", "-Wall", "-Werror",
        "-DX1" + did[-1].upper(), f"-DUSB_FLASH={start}", "-T", script, HERE/"usb.c", "-o", elf,
    ], check=True)
    if struct.unpack_from("<I", elf.read_bytes(), 24)[0] != start+128:
        raise ValueError("unexpected USB entry")
    subprocess.run(["zig", "objcopy", "-O", "binary", "-j", ".text", elf, binary], check=True)
    body = binary.read_bytes()
    if not body or len(body) % 2:
        raise ValueError("invalid USB image")
    sources = ("usb.c", "board.h", "../../shared/runtime_hid.h", "../../shared/hid_dispatch.h")
    sha = hashlib.sha256(b"".join((HERE / f).read_bytes() for f in sources)).hexdigest()
    return "\n".join([f'USB_SHA256 = "{sha}"', f"USB_BASE = {start:#x}", "USB = bytes.fromhex(",
                      *(f'    "{s}"' for s in textwrap.wrap(body.hex(), 96)), ")", ""])


def build(folder, did):
    entry, slots = BOARDS[did]
    script = folder / "pages.ld"
    elf = folder / "pages.elf"
    output = folder / "pages.bin"
    layout = []
    for i, (pos, end, sections) in enumerate(slots):
        skip = 6 if i < 3 else 0
        keep = " ".join(f"KEEP(*({s}))" for s in sections.split())
        layout.append(f".row{i} {pos+skip:#x} : {{ {keep} }}")
        layout.append(f'ASSERT(SIZEOF(.row{i}) <= {end-pos-skip}, "row {i} overflow")')
        layout.append(f'ASSERT(SIZEOF(.row{i}) > 0, "missing row {i}")')
    internal = did == "x1tc"
    if internal:
        layout.append('.text : { *(.text*) } ASSERT(SIZEOF(.text) == 0, "orphan AVR code")')
    else:
        layout.append(f".text {entry:#x} : {{ *(.start) *(.text*) }}")
    script.write_text(f"""ENTRY(_start)
SECTIONS {{
    {chr(10).join(layout)}
    .data : {{ *(.data*) *(.bss*) *(.rodata*) *(COMMON) }}
    ASSERT(SIZEOF(.data) == 0, "unexpected AVR state")
}}""")
    subprocess.run([
        "zig", "cc", "-target", "avr-freestanding", "-mcpu=atxmega128a1", "-mmcu=atxmega128a1",
        "-std=gnu11", "-Oz", "-nostdlib", "-ffreestanding", "-fno-builtin", "-fno-unwind-tables",
        "-fno-jump-tables", "-ffunction-sections", "-fno-inline-functions",
        "-DX1" + did[-1].upper(), "-T", script, HERE / "pages.c", HERE / "monitor.S", "-o", elf,
    ], check=True)
    image = elf.read_bytes()
    if image[:6] != b"\x7fELF\x01\x01" or struct.unpack_from("<I", image, 24)[0] != entry:
        raise ValueError("unexpected XMEGA entry point")

    def extract(section):
        subprocess.run(["zig", "objcopy", "-O", "binary", "-j", section, elf, output], check=True)
        data = output.read_bytes()
        if not data or len(data) % 2:
            raise ValueError(f"invalid {section} size")
        return data

    def encoded(data, pad):
        return [f'{pad}"{s}"' for s in textwrap.wrap(data.hex(), 96) or [""]]

    code = b"" if internal else extract(".text")
    blocks = []
    for i, (start, end, _) in enumerate(slots):
        segment = extract(f".row{i}")
        if len(segment) > end-start-(6 if i < 3 else 0):
            raise ValueError("LCD row overflow")
        blocks += [f"    ({start:#x}, {end:#x}, bytes.fromhex(",
                   *encoded(segment, "        "), "    )),"]
    source = b"".join((HERE / name).read_bytes() for name in SOURCES)
    return "\n".join([
        '"""Generated by devices/x1tc/controls/rebuild.py. No device data."""',
        f'SOURCE_SHA256 = "{hashlib.sha256(source).hexdigest()}"',
        f'ENTRY = {entry:#x}',
        "ROWS = (", *blocks, ")",
        "CODE = bytes.fromhex(", *encoded(code, "    "), ")", "",
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    for target in BOARDS:
        with TemporaryDirectory() as tmp:
            generated = build(Path(tmp), target) + usb(Path(tmp), target)
        path = FAMILY / f"{target}_pages_code.py"
        if args.write:
            path.write_text(generated, encoding="utf-8", newline="\n")
        if path.read_text(encoding="utf-8") != generated:
            raise SystemExit(f"Rebuild {target} with Zig 0.16.0 and check generated code")
    print("X1T AVR pages match their sources")
