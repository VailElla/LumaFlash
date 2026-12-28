"""Rebuild the checked X5 Thumb-1 segments without an input image."""

import argparse
import subprocess
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parents[2] / "keypatch/families/x5_code.py"


def assemble(tmp, sections, symbols, sources, defines=()):
    elf = tmp / "x5.elf"
    ld = tmp / "x5.ld"
    script = [f"{name} = 0x{value:x};" for name, value in symbols.items()]
    script.append("SECTIONS {")
    for name, (addr, size) in sorted(sections.items(), key=lambda entry: entry[1][0]):
        script += [
            f".{name} 0x{addr:x} : {{ *(.{name}) }}",
            f'ASSERT(SIZEOF(.{name}) <= {size}, "{name} exceeds its slot")',
        ]
    script += [
        ".extra : { *(.text* .rodata* .bss* .data*) *(COMMON) }",
        'ASSERT(SIZEOF(.extra)==0, "unplaced section")',
        "/DISCARD/ : { *(.comment .ARM.exidx* .ARM.extab*) }",
        "}",
    ]
    ld.write_text("\n".join(script))
    subprocess.run(
        [
            "arm-none-eabi-gcc",
            "-mcpu=cortex-m0",
            "-mthumb",
            "-ffreestanding",
            "-Wall",
            "-Werror",
            "-nostdlib",
            "-Wl,--build-id=none",
            "-T",
            ld,
            *defines,
            *(ROOT / name for name in sources),
            "-o",
            elf,
        ],
        check=True,
    )
    labels = {}
    for line in subprocess.check_output(
        ["arm-none-eabi-nm", "-n", elf], text=True
    ).splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[1] == "T" and fields[2].startswith("x5_"):
            labels[fields[2]] = int(fields[0], 16)
    rows = [f"    {labels!r},", "    ("]
    for name, (start, limit) in sections.items():
        target = tmp / f"{name}.bin"
        subprocess.run(
            ["arm-none-eabi-objcopy", "-O", "binary", "-j", "." + name, elf, target],
            check=True,
        )
        data = target.read_bytes()
        assert 0 < len(data) <= limit
        rows.append(f'        ("{name}", 0x{start:08X}, bytes.fromhex(')
        rows += [f'            "{line}"' for line in textwrap.wrap(data.hex(), 88)]
        rows.append("        )),")
    return "\n".join(rows + ["    ),"])


def center(tmp, i, wz, secure=False):
    import sys

    sys.path.insert(0, str(ROOT.parents[2] / "keypatch"))
    from families.it32_direct import _SLOTS
    from families.shoot_x5 import SHOES
    from families.x5_center import BOARDS

    from devices import load

    b = BOARDS[i]
    shoe = SHOES[i]
    slot = load("it32_wz" if wz else "it32").SPEC.x5_subs[i]
    mount, _, _, send, _ = _SLOTS[i]
    first = int(mount != 1)
    f, r = 0x08000000, 0x20000000
    macros = dict(
        SHOE=i,
        INPUT=0x48000810 if i == 2 else 0x48000010,
        SHIFT=31 if i == 2 else 20,
        BUSY_REG=f"r{b.busy_reg}",
        OFFSET=first,
        CAMERA=hex(r + (0x137, 0x138, 0x17F, 0x156, 0x11E, 0x13A, 0x156)[i]),
        FIRST=15 + 2 * first,
        WORK=hex(r + b.record),
        JR=hex(r + b.journal),
        ACCEPTED=hex(r + shoe.accepted),
        DOCKED=hex(r + b.docked),
        PULSE=hex(f + b.pulse),
    )
    symbols = dict(
        load_settings=f + (b.stock if wz else b.extended),
        release=f + b.release,
        command=f + b.command,
        pack=f + b.pack,
        persist=f + b.poll,
        sense=f + b.sense,
        send=f + send,
        wait_us=slot.delay_va,
        fire=f + send + 32,
    )
    start = f + b.room
    parts = dict(
        tick=(start, 128),
        irq=(start + 128, 112),
        restore=(start + 240, 68),
        accept=(slot.sub_base + slot.sub_len - 188, 188),
    )
    if i == 4:
        parts.update(
            tick=(f + (0xBD64 if wz else b.room), 128),
            irq=(f + 0x83BC, 112),
            restore=(f + 0x86E4, 68),
        )
    sources = ("center.S",)
    if secure:
        from families.x5_radio import layout
        macros.update(WITH_AR=1, COUNTER=hex(r+0xE00))
        extra, links = layout(i, slot)
        parts.update(extra)
        symbols.update(links)
        sources = ("radio.S", "center.S")
    return assemble(
        tmp, parts, symbols, sources, [f"-D{k}={v}" for k, v in macros.items()]
    )


def build():
    with tempfile.TemporaryDirectory() as tmp:
        transport = assemble(
            Path(tmp),
            {"status": (0x0800830C, 288), "hello": (0x080086DC, 76)},
            dict(
                command=0x08008990,
                select_slave=0x080089D2,
                put_byte=0x08008198,
                get_byte=0x080080C8,
                gap=0x08008258,
                release=0x08008A10,
            ),
            ("dock.S",),
        )
        profiles = []
        for secure in (False, True):
            shoes = []
            for i in range(7):
                for wz in (False, True):
                    shoes += [
                        f"    ({i}, {wz}): (",
                        textwrap.indent(center(Path(tmp), i, wz, secure), "    "),
                        "    ),",
                    ]
            profiles.append(("SECURE" if secure else "CENTER") + " = {\n" + "\n".join(shoes) + "\n}\n")
    return (
        '"""Generated by devices/it32/x5/rebuild.py with Arm GCC 14.2.1."""\n\n'
        f"TRANSPORT = (\n{transport}\n)\n\n" + "\n".join(profiles)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    text = build()
    if args.write:
        OUT.write_text(text)
    elif OUT.read_text() != text:
        raise SystemExit("Stale X5 code. Rebuild with --write")
