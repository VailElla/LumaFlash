"""Rebuild the shared Cortex-M4 panel. Requires no input firmware or user key."""

import argparse
import hashlib
import subprocess
import tempfile
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAMILY = HERE.parents[2] / "keypatch/families"
FILES = ("panel.c", "lights.h", "../../shared/dial_menu.h", "../../shared/lamp_sequence.h")


def compile_panel(tmp, name, start):
    end = start + 17585 - 0x2E80
    ld, elf, binary = (tmp / f"panel.{suffix}" for suffix in ("ld", "elf", "bin"))
    ld.write_text(f"""SECTIONS {{
    . = {start:#x};
    .text : {{ *(.text*) *(.rodata*) }}
    .data : {{ *(.data*) *(.bss*) *(COMMON) }}
    ASSERT(SIZEOF(.data) == 0, "unexpected static allocation")
    ASSERT(. <= {end:#x}, "panel exceeds reserved space")
    /DISCARD/ : {{ *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }}
}}""")
    subprocess.run(
        [
            "arm-none-eabi-gcc",
            "-std=c11",
            "-Os",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-mcpu=cortex-m4",
            "-mthumb",
            "-mfloat-abi=soft",
            "-ffreestanding",
            "-fno-builtin",
            "-fno-stack-protector",
            "-nostdlib",
            "-Wl,--build-id=none",
            "-T",
            ld,
            f"-DR_MODEL={int(name == 'it32r')}",
            HERE / "panel.c",
            "-o",
            elf,
        ],
        check=True,
    )
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", elf, binary], check=True)
    nm = subprocess.check_output(["arm-none-eabi-nm", "-n", elf], text=True)
    entries = {
        name: int(addr, 16)
        for addr, kind, name in map(str.split, nm.splitlines())
        if kind == "T" and name.startswith("lamp_")
    }
    code = binary.read_bytes()
    if not entries or not 0 < len(code) <= end - start:
        raise ValueError("Invalid iT32 light section")
    source = b"".join((HERE / f).read_bytes() for f in FILES)
    print(name, len(code), "free", end - start - len(code))
    return "\n".join(
        [
            '"""Generated iT32 lighting only. Rebuild with devices/it32/lighting/rebuild.py."""',
            "",
            f'SOURCE_SHA256 = "{hashlib.sha256(source).hexdigest()}"',
            f'SHA256 = "{hashlib.sha256(code).hexdigest()}"',
            f"START = {start:#010x}",
            "ENTRIES = {",
            *(f'    "{key}": {address:#010x},' for key, address in entries.items()),
            "}",
            "CODE = bytes.fromhex(",
            *(f'    "{chunk}"' for chunk in textwrap.wrap(code.hex(), 96)),
            ")",
            "",
        ]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    for name, start in (("it32", 0x0806E0C8), ("it32r", 0x0806DE50)):
        with tempfile.TemporaryDirectory() as tmp:
            generated = compile_panel(Path(tmp), name, start)
        module = FAMILY / f"{name}_lights_code.py"
        if args.write:
            module.write_text(generated, encoding="utf-8", newline="\n")
        if generated != module.read_text(encoding="utf-8"):
            raise SystemExit("Mismatch. Use Arm GNU 14.2.1 and review the generated module")


if __name__ == "__main__":
    main()
