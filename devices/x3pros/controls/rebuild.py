"""Rebuild the shared Cortex-M33 panel. Requires no input firmware or user key."""

import argparse
import hashlib
import subprocess
import tempfile
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULE = HERE.parents[2] / "keypatch/families/x3pro_panel_code.py"
LEGACY_MODULE = MODULE.with_name("x3pros_legacy_ttl_panel_code.py")
STEP_MODULE = MODULE.with_name("x3pro_step_ttl_panel_code.py")
START, END = 0x081E2100, 0x081E6000


def compile_panel(tmp, *, legacy_ttl=False, shared_ttl=False):
    ld, elf, binary = (tmp / f"panel.{suffix}" for suffix in ("ld", "elf", "bin"))
    ld.write_text(f"""SECTIONS {{
    . = {START:#x};
    .text : {{ *(.text*) *(.rodata*) }}
    .data : {{ *(.data*) *(.bss*) *(COMMON) }}
    ASSERT(SIZEOF(.data) == 0, "unexpected static allocation")
    ASSERT(. <= {END:#x}, "panel exceeds reserved space")
    /DISCARD/ : {{ *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }}
}}""")
    subprocess.run(
        [
            "arm-none-eabi-gcc",
            "-std=c11",
            *(["-DX3PRO_LEGACY_TTL"] if legacy_ttl or shared_ttl else []),
            *(["-DX3PRO_SHARED_TTL"] if shared_ttl else []),
            "-Os",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-mcpu=cortex-m33",
            "-mthumb",
            "-mfloat-abi=soft",
            "-ffreestanding",
            "-fno-builtin",
            "-fno-stack-protector",
            "-nostdlib",
            "-Wl,--build-id=none",
            "-T",
            ld,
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
        if kind == "T" and name.startswith("panel_")
    }
    code = binary.read_bytes()
    if not entries or not 0 < len(code) <= END - START:
        raise ValueError("Invalid X3 Pro section")
    source = "".join(
        (HERE / f).read_text(encoding="utf-8")
        for f in ("panel.c", "screen.h", "../scenes/screen.h", "../../shared/x3_round.h",
                  "../../shared/manual_power.h", "../../shared/x3_updates.h", "../../shared/tcm.h", "../../shared/scene_fields.h")
    )
    return "\n".join(
        [
            '"""Generated X3 Pro controls only. Rebuild with devices/x3pros/controls/rebuild.py."""',
            "",
            f'SOURCE_SHA256 = "{hashlib.sha256(source.encode()).hexdigest()}"',
            f'SHA256 = "{hashlib.sha256(code).hexdigest()}"',
            f"START = {START:#010x}",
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
    for legacy, shared, module in ((False, False, MODULE), (True, False, LEGACY_MODULE),
                                   (False, True, STEP_MODULE)):
        with tempfile.TemporaryDirectory() as tmp:
            generated = compile_panel(Path(tmp), legacy_ttl=legacy, shared_ttl=shared)
        if args.write:
            module.write_text(generated, encoding="utf-8", newline="\n")
        if generated != module.read_text(encoding="utf-8"):
            raise SystemExit(f"{module.name}: mismatch. Use Arm GNU 14.2.1 and review the generated module")
    print("X3 Pro controls match their camera and panel sources")


if __name__ == "__main__":
    main()
