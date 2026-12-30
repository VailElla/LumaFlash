"""Rebuild the relocatable menu. No device image is required."""

import argparse
import hashlib
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import wrap

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "panel.S"
TARGET = HERE.parents[2] / "keypatch/families/xpro_panel_code.py"


SOURCES = (SOURCE, HERE / "meter.c", HERE / "../../shared/tcm.h", HERE / "../../shared/scene_fields.h")


def leaves(directory):
    """Use identical compiled conversion bytes in both X3 emitters and split XPro slots."""
    obj = Path(directory) / "meter.o"
    subprocess.run(["arm-none-eabi-gcc", "-mcpu=cortex-m0", "-mthumb", "-Os", "-ffunction-sections",
                    "-ffreestanding", "-c", SOURCES[1], "-o", obj], check=True)
    if "R_ARM_" in subprocess.check_output(["arm-none-eabi-objdump", "-r", obj], text=True):
        raise ValueError("TCM leaf is not relocatable")
    for name in ("e5", "lock", "sample", "grid", "lookup"):
        dest = obj.with_name(name + ".bin")
        subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "-j", ".text." + name, obj, dest], check=True)
        raw = dest.read_bytes()
        if name in ("grid", "lookup"):
            if bytes.fromhex("10bd" if name == "grid" else "7047") not in raw or len(raw) % 2:
                raise ValueError("Invalid TCM return")
        elif name == "sample":
            if not raw.endswith(bytes.fromhex("10bd")):
                raise ValueError("Expected tail return")
        else:
            if not raw.endswith(bytes.fromhex("7047")):
                raise ValueError("TCM leaf must end in BX LR")
            dest.write_bytes(raw[:-2])
    return obj.with_name("e5.bin").read_bytes(), obj.with_name("grid.bin").read_bytes()


def build(directory):
    linear, grid = leaves(directory)
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in SOURCES)).hexdigest()
    elf = Path(directory) / "panel.elf"
    raw = elf.with_suffix(".bin")
    subprocess.run(
        [
            "arm-none-eabi-gcc",
            "-mcpu=cortex-m0",
            "-mthumb",
            "-nostdlib",
            "-Wl,-Ttext=0,-e,render,--build-id=none",
            "-Wa,-I" + str(directory),
            SOURCE,
            "-o",
            elf,
        ],
        check=True,
    )
    subprocess.run(
        ["arm-none-eabi-objcopy", "-O", "binary", "-j", ".text", elf, raw], check=True
    )
    symbols = subprocess.check_output(
        ["arm-none-eabi-nm", "-ng", elf], text=True
    ).splitlines()
    body = raw.read_bytes()
    names = {
        name: int(value, 16)
        for value, kind, name in map(str.split, symbols)
        if kind == "T" and int(value, 16) < len(body) and not name.startswith("_")
    }
    if not names or not body or len(body) % 4:
        raise ValueError("unexpected menu layout")
    return "\n".join(
        [
            '"""Generated from devices/xproc/controls/panel.S by rebuild.py."""',
            f'SOURCE_SHA256 = "{digest}"',
            f'SHA256 = "{hashlib.sha256(body).hexdigest()}"',
            f'E5 = bytes.fromhex("{linear.hex()}")',
            f'GRID = bytes.fromhex("{grid.hex()}")',
            "OFFSETS = {",
            *(f'    "{k}": {v},' for k, v in names.items()),
            "}",
            "CODE = bytes.fromhex(",
            *(f'    "{line}"' for line in wrap(body.hex(), 96)),
            ")",
            "",
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        result = build(tmp)
    if args.write:
        TARGET.write_text(result, encoding="utf-8", newline="\n")
    if TARGET.read_text(encoding="utf-8") != result:
        raise SystemExit("Rebuild the XPro menu after changing panel.S")
    print("XPro menu matches panel.S")
