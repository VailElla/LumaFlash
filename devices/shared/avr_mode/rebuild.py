"""Build position-independent G1 radio adapters with Zig 0.16.0."""

import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import textwrap

HERE = Path(__file__).resolve().parent
FAMILY = HERE.parents[2] / "keypatch/families"
SOURCES = ("radio.c", "../mode_link/codec.h")
TARGETS = {"tcm": ("TCM",), "dual": ("TX", "RX"), "tx": ("TX",), "rx": ("RX",)}


def compile_at(folder, start, features):
    script = folder / "radio.ld"
    elf = folder / "radio.elf"
    output = folder / "radio.bin"
    script.write_text(f"""ENTRY(_start)
SECTIONS {{
    . = {start:#x};
    .text : {{ *(.start) *(.text*) }}
    .data : {{ *(.data*) *(.bss*) *(.rodata*) *(COMMON) }}
    ASSERT(SIZEOF(.data) == 0, "unexpected radio state")
}}""")
    subprocess.run(
        [
            "zig",
            "cc",
            "-target",
            "avr-freestanding",
            "-mcpu=atxmega128a1",
            "-mmcu=atxmega128a1",
            "-std=gnu11",
            "-Oz",
            "-nostdlib",
            "-ffreestanding",
            "-fno-builtin",
            "-fno-unwind-tables",
            "-fno-jump-tables",
            *("-DMODE_" + name for name in features),
            "-T",
            script,
            HERE / ("tcm.c" if "TCM" in features else SOURCES[0]),
            "-o",
            elf,
        ],
        check=True,
    )
    image = elf.read_bytes()
    if image[:6] != b"\x7fELF\x01\x01" or struct.unpack_from("<I", image, 24)[0] != start:
        raise ValueError("unexpected XMEGA entry point")
    subprocess.run(["zig", "objcopy", "-O", "binary", "-j", ".text", elf, output], check=True)
    return output.read_bytes()


def build(folder, features):
    # Link at two different origins. Only the low 16-bit word addresses of
    # internal CALL/JMP instructions may depend on the installation address.
    code = compile_at(folder, 0, features)
    origin = 0x18000
    relocated = compile_at(folder, origin, features)
    if not code or len(code) % 2 or len(relocated) != len(code):
        raise ValueError("unexpected radio image size")
    offsets = []
    for i in range(0, len(code), 2):
        if code[i : i + 2] == relocated[i : i + 2]:
            continue
        target = int.from_bytes(code[i : i + 2], "little")
        if (
            code[i - 2 : i] not in (b"\x0e\x94", b"\x0c\x94")
            or target * 2 >= len(code)
            or relocated[i : i + 2] != (target + origin // 2).to_bytes(2, "little")
        ):
            raise ValueError(f"unexpected radio relocation at {i:#x}")
        offsets.append(i)
    files = ("tcm.c", "../tcm.h", "../scene_fields.h") if "TCM" in features else SOURCES
    source = b"".join((HERE / name).read_bytes() for name in files)
    return "\n".join(
        [
            f'"""Generated from devices/shared/avr_mode/{files[0]} by rebuild.py."""',
            f'SOURCE_SHA256 = "{hashlib.sha256(source).hexdigest()}"',
            f'SHA256 = "{hashlib.sha256(code).hexdigest()}"',
            f"OFFSETS = {tuple(offsets)}",
            "CODE = bytes.fromhex(",
            *(f'    "{s}"' for s in textwrap.wrap(code.hex(), 96)),
            ")",
            "",
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    for name, features in TARGETS.items():
        target = FAMILY / f"avr_mode_{name}_code.py"
        with TemporaryDirectory() as directory:
            result = build(Path(directory), features)
        if args.write:
            target.write_text(result, encoding="utf-8", newline="\n")
        if target.read_text(encoding="utf-8") != result:
            raise SystemExit(f"XMEGA {name} module differs from source")
        print(f"XMEGA {name} module matches source")
