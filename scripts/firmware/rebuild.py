"""Recompile the tracked control modules in a disposable source snapshot."""

from __future__ import annotations

import hashlib
import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

# Each entry owns its outputs. Unlisted source trees or generated modules are errors.
ARM = {
    "ad100/controls": "ad100_panel",
    "ad200/controls": "strobe_segment",
    "ad400/controls": "studio_panel",
    "it30pros/gr_scroll": "it30pros_gr it30pros_header it30pros_lamps it30pros_retained",
    "it32/controls": "it32_panel",
    "it32/lighting": "it32_lights it32r_lights",
    "it32/x5": "x5",
    "it32_wz/controls": "it32_wz",
    "shared/shutter": "shutter",
    "shared/mode_link": (
        "ad100ii_radio mode_sender mode_radio mode_receiver mode_bitmap mode_compact "
        "mode_button mode_pro mode_pro_page mode_rotary mode_strobe mode_snapshot mode_eeprom "
        "mode_relay relay_ttl mode_clock mode_clock_f0 mode_dma mode_dma_f0 mode_bus mode_segment "
        "mode_segment_p mode_segment_menu mode_segment_menu_p mode_segment_receive segment_tcm segment_tcm_c segment_tcm_ten segment_timer segment_timer_f0 segment_boot"
    ),
    "shared/m0_dial": "m0_dial m0_g3_dial m0_segment m0_segment_p m0_segment_c",
    "shared/studio_lamp": "studio_lamp pack_lamp ad100ii_lamp",
    "tt350s/controls": "segment_panel",
    "v100s/gr_controls": "v100s_gr v100s_lamps v100s_strip",
    "v1s/controls": "speedlite_menu",
    "v480s/controls": "compact_lamps compact_panel",
    "v860iin_g3/controls": "g3_panel ad600bm_groups",
    "x1tf/controls": "x1t_panel",
    "x2tc/controls": "x2t_panel",
    "x3pros/continuous": "x3pro_continuous",
    "x3pros/battery": "x3pro_battery",
    "x3pros/controls": "x3pro_panel x3pros_legacy_ttl_panel x3pro_step_ttl_panel",
    "x3pros/group_controls": "x3pros_group x3pros_plain",
    "x3pros/scenes": "x3pro_scene",
    "x3pros/usb": "x3pro_usb",
    "x3s/controls": "x3_detail x3_group x3_link x3_meter x3_power x3_scene",
    "x3s/program": "x3_program",
    "xpro2c/controls": "xpro2_panel",
    "xproc/controls": "xpro_panel",
    "xproc/pages": "xpro_pages",
}
AVR = {
    "tt685c/controls": "avr_dial",
    "x1tc/controls": "x1tc_pages x1tn_pages x1ts_pages",
    "shared/avr_mode": "avr_mode_dual avr_mode_tx avr_mode_rx avr_mode_tcm",
}
MODULES = ARM | AVR
SHARED_HEADERS = {
    "shared/hid_dispatch.h": ("x1tc/controls", "x3pros/usb"),
    "shared/runtime_hid.h": ("x1tc/controls", "x3pros/usb"),
    "x3pros/scenes/screen.h": ("x3pros/continuous", "x3pros/controls"),
    "shared/tcm.h": ("xproc/controls", "it30pros/gr_scroll", "v100s/gr_controls", "x2tc/controls", "xpro2c/controls",
                     "x3s/controls", "x3pros/controls", "shared/shutter", "shared/m0_dial", "x1tf/controls", "shared/avr_mode", "shared/mode_link"),
    "shared/scene_fields.h": ("xproc/controls", "it30pros/gr_scroll", "v100s/gr_controls", "x3s/program", "xpro2c/controls",
                              "x2tc/controls", "x3s/controls", "x3pros/controls", "shared/shutter", "shared/m0_dial", "x1tf/controls", "shared/avr_mode", "shared/mode_link"),
    "shared/it32_slider.h": ("it32/controls", "it32_wz/controls"),
    "shared/mode_link/codec.h": ("shared/m0_dial", "shared/avr_mode"),
    "shared/mode_link/dot.h": ("shared/m0_dial",),
    "shared/manual_power.h": ("it30pros/gr_scroll", "v100s/gr_controls", "v480s/controls",
                              "x3s/controls", "x3pros/controls", "x2tc/controls", "xpro2c/controls",
                              "it32/controls", "it32_wz/controls"),
    "shared/manual_detents.h": ("it32/controls", "it32_wz/controls"),
    "it32/x5/host.h": ("it32/controls", "it32_wz/controls"),
    "it32/controls/echo_rx.h": ("it32/controls", "it32_wz/controls"),
    "shared/x3_updates.h": ("x3s/controls", "x3pros/controls"),
    "shared/x3_round.h": ("x3s/controls", "x3pros/controls"),
    "shared/scene_capture.h": ("x3s/controls", "x3pros/scenes", "x2tc/controls",
                               "xpro2c/controls", "it30pros/gr_scroll"),
    "shared/trigger_preferences.h": ("x2tc/controls", "xpro2c/controls"),
    "shared/lamp_sequence.h": ("x2tc/controls", "xpro2c/controls", "it30pros/gr_scroll",
                               "v100s/gr_controls", "v480s/controls", "tt685c/controls", "shared/m0_dial",
                               "it32/lighting", "it32_wz/controls", "x1tf/controls", "x1tc/controls",
                               "xproc/pages"),
    "shared/dial_menu.h": ("tt685c/controls", "shared/m0_dial", "it32/lighting",
                           "it32_wz/controls", "x1tf/controls", "x1tc/controls", "xproc/pages"),
    "shared/trigger_menu.h": ("x1tf/controls", "x1tc/controls", "xproc/pages"),
    "shared/quiet_channels.h": ("x1tf/controls", "x1tc/controls", "xproc/pages"),
    "shared/x1t_screen.h": ("x1tf/controls",),
    "it32/lighting/lights.h": ("it32/lighting", "it32_wz/controls"),
    "shared/compact_tools.h": ("it30pros/gr_scroll", "v100s/gr_controls"),
    "shared/compact_meter.h": ("it30pros/gr_scroll", "v100s/gr_controls", "shared/shutter"),
    "shared/touch_steps.h": ("it30pros/gr_scroll", "v100s/gr_controls", "v480s/controls"),
    "shared/button_lights.h": ("x2tc/controls", "xpro2c/controls"),
    "shared/button_continuous_state.h": ("x2tc/controls", "xpro2c/controls"),
    "shared/button_continuous.h": ("x2tc/controls", "xpro2c/controls"),
}
FONTS = {
    "shared/rebuild_display_fonts.py": "touch_glyphs.py",
    "v100s/gr_controls/rebuild_labels.py": "v100_menu_glyphs.py",
    "x3pros/group_controls/rebuild_ttl_glyphs.py": "x3_ttl_glyphs.py",
}
HISTORICAL = {
    "standby": "975156c1239435c35c649532cd3427c63996a7275cc7832a38dc08911ac8801d",
    "preset": "5224dc87280c61d3552e1e2ce20cbc498bfaea83e9aaf84a3208d46da1aa2185",
    "stable": "9d4f97d13b800c192f454c015ce9a79692b96384ba0a464fdb7ec8d98f4d6fd8",
}
FONT_SHA256 = "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da"
LEGACY_SHA256 = "ce337c5dcf193bffb5cebb07eebff469286819a96628b083ba1006f29f57d192"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def checked(command, *, cwd: Path) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    if result.returncode:
        raise RuntimeError(
            f"Build step {Path(command[0]).name} exited {result.returncode}"
        )
    return result.stdout


def tools(root: Path) -> dict:
    from PIL import features

    versions = {
        name: importlib.metadata.version(name)
        for name in ("capstone", "unicorn", "pillow", "keystone-engine")
    }
    versions.update(python=sys.version.split()[0], freetype=features.version("freetype2"))
    versions["arm_gcc"] = checked(["arm-none-eabi-gcc", "--version"], cwd=root).splitlines()[0]
    versions["zig"] = checked(["zig", "version"], cwd=root).strip()
    if "14.2.1" not in versions["arm_gcc"] or versions["zig"] != "0.16.0":
        raise ValueError(f"Expected Arm GCC 14.2.1 and Zig 0.16.0, got {versions}")
    for tool in ("arm-none-eabi-nm", "arm-none-eabi-objcopy"):
        if not shutil.which(tool):
            raise FileNotFoundError(tool)
    return versions


def includes(folder: Path) -> set[Path]:
    """Quoted includes are relative to the including file, including nested headers."""
    root = folder.resolve().parents[1]
    pending = [p.resolve() for p in folder.iterdir() if p.suffix in (".c", ".h", ".S")]
    seen = set()
    headers = set()
    while pending:
        source = pending.pop()
        if source in seen or not source.is_relative_to(root) or not source.is_file():
            continue
        seen.add(source)
        for ref in re.findall(r'^\s*#\s*include\s*"([^"]+)"', source.read_text(), re.MULTILINE):
            header = (source.parent / ref).resolve()
            headers.add(header)
            if header.suffix == ".h":
                pending.append(header)
    return headers


def inventory(root: Path) -> dict[str, list[str]]:
    devices = root / "devices"
    sources = {f.parent.relative_to(devices).as_posix() for f in devices.glob("*/*/rebuild.py")}
    if sources != set(MODULES):
        raise ValueError(f"Rebuild entries differ from the inventory: {sorted(sources ^ MODULES.keys())}")
    covered = [devices / name for name in (*MODULES, "it32/modeling_standby", "it32/preset_page")]
    for header, consumers in SHARED_HEADERS.items():
        shared = devices / header
        for name in consumers:
            folder = devices / name
            if not shared.is_file() or name not in MODULES or shared.resolve() not in includes(folder):
                raise ValueError(f"Missing shared include: {header} for {name}")
            recipe = (folder / "rebuild.py").read_text()
            if header not in recipe and os.path.relpath(shared, folder) not in recipe:
                raise ValueError(f"Missing rebuild dependency: {header} for {name}")
        covered.append(shared)
    for path in devices.rglob("*"):
        if (
            path.suffix.lower() in (".c", ".s", ".ld", ".h", ".inc")
            and path.is_file()
            and not any(path.is_relative_to(base) for base in covered)
        ):
            raise ValueError(f"No source recipe for {path.relative_to(root)}")
    recipes = {
        f"{name}/rebuild.py": [f"{key}_code.py" for key in keys.split()] for name, keys in MODULES.items()
    }
    outputs = [out for group in recipes.values() for out in group]
    actual = {f.name for f in (root / "keypatch/families").glob("*_code.py")}
    actual.discard("control_code.py")  # hand-written runtime decoder
    if set(outputs) != actual or len(outputs) != len(actual):
        raise ValueError(f"Missing or duplicate output recipe: {sorted(set(outputs) ^ actual)}")
    recipes.update({name: [module] for name, module in FONTS.items()})
    return recipes


def rebuild(root: Path, inputs: Path, jobs: int) -> dict:
    """The supplied root must be the pipeline's temporary copy, never the user's checkout."""
    recipes = inventory(root)
    versions = tools(root)
    python = [sys.executable, "-B"]
    font = inputs / "fonts/NotoSansSC.ttf"
    if sha(font.read_bytes()) != FONT_SHA256:
        raise ValueError("Unexpected Noto Sans SC font")
    modules = root / "keypatch/families"
    old = {name: sha((modules / name).read_bytes()) for group in recipes.values() for name in group}
    # Some generators import a sibling module. Keep files readable until their writer runs.
    for name in old:
        os.utime(modules / name, (1, 1))

    def compile_one(script: str):
        extra = [font] if script in FONTS else []
        checked([*python, root / "devices" / script, *extra, "--write"], cwd=root)
        result = {}
        for name in recipes[script]:
            path = modules / name
            if path.stat().st_mtime < 10 or sha(path.read_bytes()) != old[name]:
                raise ValueError(f"{script}: missing or stale generated module {name}")
            result[name] = old[name]
        return "devices/" + script, result

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        generated = dict(pool.map(compile_one, sorted(recipes)))
    device = root / "devices/it32"
    stock = inputs / "devices/it32/firmware/iT32_app.bin"
    legacy = inputs / "baselines/it32-legacy.bin"
    with TemporaryDirectory(prefix="lf-layers-") as temp:
        out = {name: Path(temp) / (name + ".bin") for name in HISTORICAL}
        checked(
            [*python, device / "modeling_standby/build.py", stock, out["standby"], "--legacy", legacy],
            cwd=root,
        )
        checked([*python, device / "preset_page/build.py", out["standby"], out["preset"]], cwd=root)
        checked(
            [
                *python,
                device / "stable_release/build_stable.py",
                "--input",
                stock,
                "--output",
                out["stable"],
            ],
            cwd=root,
        )
        for name, path in out.items():
            if sha(path.read_bytes()) != HISTORICAL[name]:
                raise ValueError(f"Unexpected historical image: {name}")
    print(
        f"Source matches: {len(ARM)} Arm projects, {len(AVR)} AVR projects, {len(FONTS)} font generators, "
        f"{len(old)} generated modules, {len(HISTORICAL)} historical builds",
        flush=True,
    )
    return {"toolchain": versions, "modules": generated, "historical": HISTORICAL, "font": FONT_SHA256}
