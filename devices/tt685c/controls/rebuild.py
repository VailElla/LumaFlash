"""Build the relocatable dial editor with the release toolchain's Zig 0.16.0."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import textwrap

HERE = Path(__file__).resolve().parent
TARGET = HERE.parents[2] / "keypatch/families/avr_dial_code.py"
SOURCES = ("dial.c", "scenes.h", "../../shared/dial_menu.h", "../../shared/lamp_sequence.h")


def compile_at(folder, start):
    script = folder / "dial.ld"
    elf = folder / "dial.elf"
    output = folder / "dial.bin"
    script.write_text(f"""ENTRY(_start)
SECTIONS {{
    . = {start:#x};
    .text : {{ *(.start) *(.text*) }}
    .data : {{ *(.data*) *(.bss*) *(.rodata*) *(COMMON) }}
    ASSERT(SIZEOF(.data) == 0, "unexpected dial state")
}}""")
    subprocess.run([
        "zig", "cc", "-target", "avr-freestanding", "-mcpu=atxmega128a1", "-mmcu=atxmega128a1",
        "-std=gnu11", "-Oz", "-nostdlib", "-ffreestanding", "-fno-builtin", "-fno-unwind-tables",
        "-fno-jump-tables", "-T", script, HERE / SOURCES[0], "-o", elf,
    ], check=True)
    image = elf.read_bytes()
    if image[:6] != b"\x7fELF\x01\x01" or struct.unpack_from("<I", image, 24)[0] != start:
        raise ValueError("unexpected XMEGA entry point")
    subprocess.run(["zig", "objcopy", "-O", "binary", "-j", ".text", elf, output], check=True)
    return output.read_bytes()


def build(folder):
    # Link at two different origins. Only the low 16-bit word addresses of
    # internal CALL/JMP instructions may depend on the installation address.
    code = compile_at(folder, 0)
    origin = 0x18000
    relocated = compile_at(folder, origin)
    if not code or len(code) % 2 or len(relocated) != len(code):
        raise ValueError("unexpected dial image size")
    offsets = []
    for i in range(0, len(code), 2):
        if code[i:i+2] == relocated[i:i+2]:
            continue
        target = int.from_bytes(code[i:i+2], "little")
        if (code[i-2:i] not in (b"\x0e\x94", b"\x0c\x94") or target * 2 >= len(code)
                or relocated[i:i+2] != (target + origin // 2).to_bytes(2, "little")):
            raise ValueError(f"unexpected dial relocation at {i:#x}")
        offsets.append(i)
    source = b"".join((HERE / name).read_bytes() for name in SOURCES)
    return "\n".join([
        '"""Generated from devices/tt685c/controls/dial.c by rebuild.py."""',
        f'SOURCE_SHA256 = "{hashlib.sha256(source).hexdigest()}"',
        f'SHA256 = "{hashlib.sha256(code).hexdigest()}"',
        f"OFFSETS = {tuple(offsets)}",
        "CODE = bytes.fromhex(",
        *(f'    "{s}"' for s in textwrap.wrap(code.hex(), 96)),
        ")", "",
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        result = build(Path(directory))
    if args.write:
        TARGET.write_text(result)
    if TARGET.read_text() != result:
        raise SystemExit("XMEGA dial module differs from dial.c")
    print("XMEGA dial module matches dial.c")
