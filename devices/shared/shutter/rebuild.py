"""Rebuild the verified camera and edge dispatchers without a device image."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT / "devices/it30pros/gr_scroll")]
from families.shutter import CHOICES, COMPACT, EXPIRE, GR_PREPARE, LOCAL_METER, PANEL_CLOCKS, SITES, SMALL_CONTACT, TRIGGERS, contact_route
from families import v100_contact
import targets as it30

spec = importlib.util.spec_from_file_location("v100", ROOT / "devices/v100s/gr_controls/targets.py")
v100 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v100)

OUTPUT = ROOT / "keypatch/families/shutter_code.py"


def parameters(did, layout, gr):
    if did in COMPACT:
        from devices import load
        from families import cm4_v100, compact_preferences

        spec = load(did).SPEC
        # Camera packet, shoe state and busy byte in each pinned controller.
        packet, shoe, busy = {
            "v1midc": (0x200012AE, 0x20000478, 0x200005DC),
            "v480c": (0x200012B2, 0x2000047C, 0x200005E0),
            "v480s": (0x200012B6, 0x20000478, 0x200005DE),
            "v480n": (0x20001276, 0x20000438, 0x2000059C),
            "v480f": (0x20001266, 0x20000428, 0x2000058E),
            "v1mido": (0x200012B2, 0x20000478, 0x200005D8),
            "v480o": (0x200012AE, 0x20000478, 0x200005D8),
            "v1midn": (0x20001276, 0x20000438, 0x2000059C),
            "v1mids": (0x200012B6, 0x20000478, 0x200005DE),
            "v1midf": (0x20001266, 0x20000428, 0x2000058E),
        }[did]
        shot = cm4_v100.NATIVE_TTL_RX_SPECS[did]["ttl_arr"] - 1
        return dict(packet=packet, role=spec.rf_cfg_base, shoe=shoe, signal=shoe + 6,
                    shot=shot, ready=shot - 6, busy=busy,
                    shoe_mode=spec.ext_sl.mode_byte_ram, channel=spec.rf_cfg_base + 1, id=spec.id_addr,
                    it30=0, mount_c=int(did.endswith("c")), gr=0, clock=PANEL_CLOCKS[did], state=layout.state,
                    original=layout.original, contact=layout.contact, digital=layout.digital, tcm=0,
                    compact=1, tx=spec.ext_sl.ext_sram + compact_preferences.TX,
                    preload=22 if did.startswith("v1mid") else 24)
    if did in v100.DEVICES:
        hw = v100.profile(did)
        i = v100.DEVICES.index(did)
        return dict(packet=(0x2000123E, 0x2000123A, 0x200011FE, 0x200011EE, 0x2000123A)[i],
                    role=hw.role, shoe=hw.shoe, signal=hw.shoe + 5 + hw.first_row, shot=hw.flash_state,
                    ready=hw.flash_state - 6, busy=v100_contact.BOARDS[did].busy,
                    shoe_mode=hw.local_mode, channel=hw.channel, id=hw.id, it30=0, mount_c=int(did == "v100c"),
                    gr=int(gr), clock=layout.clock, state=layout.state, original=layout.original,
                    contact=layout.contact, digital=layout.digital, tcm=0)
    hw = it30.profile(did)
    params = {name: getattr(hw, name) for name in (
        "packet", "role", "shoe", "signal", "shot", "ready", "busy", "shoe_mode", "channel", "id",
    )}
    return dict(params, it30=1, mount_c=int(did == "it30proc"), gr=int(gr), tcm=hw.other_setting,
                clock=layout.clock, state=layout.state, original=layout.original, contact=layout.contact,
                digital=layout.digital)


def trigger_parameters(did, layout):
    from families.shoot_x3 import _clock

    params = dict(fire=layout.fire, parser=layout.parser, state=layout.state, clock=_clock(did),
                  c=int(did == "x3c"), n=int(did == "x3n"), pro=int(did.startswith("x3pro")))
    params.update(selector=CHOICES[did][0], shoot_ui=CHOICES[did][1], pro_c=int(did=="x3pro"))
    params["expire"] = {
        "x3pros": 0x0802FC88, "x3pro": 0x0802FC28, "x3pron": 0x0802FC04,
        "x3prof": 0x0802FC24, "x3proo": 0x0802FBEC,
        "x3s": 0x080128AC, "x3c": 0x08012910, "x3n": 0x080128AC,
        "x3f": 0x080128AC, "x3o": 0x0801286C, "x3l": 0x08012900,
    }[did]
    if params["pro"]:
        import x3pro_native_ttl as ttl

        n = ttl.get_spec(did)
        shift = 4 if did == "x3proo" else 0
        assert n.spi_rx_fn == layout.parser
        return dict(params, index=0x20000EB2 + shift, length=0x20000EB1 + shift, packet=n.rx_buf_ram,
                    groups=n.g_groups, flags=n.glob_flags_ram, block=0x20000F1E + shift,
                    block2=n.tcm_en_base_ram - 0x5B, config=n.g_sys_cfg,
                    channel=n.g_sys_cfg + 36, protocol=ttl.TTL_PROTO_RAM, shoot=n.tcm_en_base_ram + 1,
                    mute=n.rf_mute_ram, alt=n.tcm_en_base_ram + 2, control=0x20000084,
                    sync=n.rx_hss_ram, preload=n.prearm_flag_ram)
    from devices import load

    m = load(did)
    s = m.UI_SPEC if did in ("x3c", "x3s") else m.SPEC
    assert s.hotshoe_fire == layout.fire and s.id_ram == s.channel_ram + 1
    return dict(params, index=0x200000A2, length=0x200000A3, packet=0x20000C6E if did=="x3o" else 0x20000C72,
                groups=s.grp_ram, flags=0x20000034, block=0x20000022, block2=0x20000036, config=0,
                channel=s.channel_ram, protocol=s.save_shadow_ram + 0x6f, shoot=0x20000059,
                mute=s.tx_gate_ram, alt=0x2000005A, control=0x200000A7 + (did == "x3c") - (did == "x3o"),
                preload=s.prearm_flag_ram,
                sync=0x200000A0 + {"x3c": 15, "x3o": 13}.get(did, 14))


def build(folder, did, layout, gr, *, base=False, contact=None):
    for dep in ("shared/tcm.h", "shared/scene_fields.h"):
        if not (HERE.parents[1] / dep).is_file():
            raise FileNotFoundError(dep)
    if gr is None:
        header = HERE.parents[1] / "shared/x3_round.h"
        if not header.is_file():
            raise FileNotFoundError(header)
        params = trigger_parameters(did, layout)
    else:
        header = HERE / "../compact_meter.h"
        if not header.is_file():
            raise FileNotFoundError(header)
        params = parameters(did, layout, gr)
        params.setdefault("compact", 0)
        params["updates"] = GR_PREPARE["it30" if params["it30"] else "v100"] if gr else 0
        resume, sample, fec, switch = LOCAL_METER[did]
        params.update(resume=resume, sample=sample, fec=fec, switch=switch)
        from families import head_direct, shoot_touch

        # The Canon sender switch is separate from the Nikon group mask.
        if did.endswith(("c", "n")):
            if did.endswith("c"):
                enable = {"v100c": 0x20000547, "v480c": 0x200005A3, "v1midc": 0x2000059F,
                          "it30proc": 0x200005B3}[did]
            elif params["compact"]:
                enable = shoot_touch._LAYOUTS[did].enabled
            elif params["it30"]:
                enable = it30.profile(did).enabled
            else:
                enable = v100.profile(did).flag_first
            params.update(calculate=head_direct.REFRESH[did], head_enable=enable)
        else:
            params.update(calculate=0, head_enable=0)
        params["head_code"] = head_direct._layout(did)[0]
        # IT_LINEAR normalizes the menu bit to a C boolean.
        params["head_linear"] = 1 if params["it30"] else head_direct.preference(did, gr)[2]
        params["expire"] = EXPIRE.get(did, 0)
        if not (params["it30"] and gr):
            from families.compact_preferences import CENTER
            from families.shoot_touch import FLAG
            from devices import load

            site, _, digital, alternate = contact_route(did)
            params.update(route_m=site + 4, route_d=digital, alternate=alternate)
            if params["it30"]:
                params.update(center=0x2001FF9C, shoot=0x2001FF94, slots=4, persist=0)
            else:
                ext = load(did).SPEC.ext_sl
                params.update(center=ext.ext_sram + CENTER, shoot=ext.ext_sram + FLAG, slots=5,
                              persist=ext.ext_sram + 0x13)
    if gr is not None:
        params["mount_o"] = int(did in ("it30proo", "v480o", "v1mido", "v100o"))
    source = "trigger.c" if gr is None else "shutter.c"
    start, limit = layout.start, layout.limit
    if did in v100.DEVICES:
        board = v100_contact.BOARDS[did]
        hw = v100.profile(did)
        if board.parser != hw.parser or hw.clock != layout.clock or hw.status != ext.ext_sram:
            raise ValueError(f"{did}: camera and board maps disagree")
        params.update(gpio=board.gpio, mask=board.mask)
        if base:
            source = "v100_contact.c"
            start, limit = v100_contact.START, v100_contact.POLICY
            # Only the board's physical and output interface is visible to
            # the base. Neither the parser nor a camera callback is linked.
            params = {key: params[key] for key in (
                "contact", "gpio", "mask", "clock", "state", "busy", "ready",
                "role", "shoe_mode", "shot", "mount_c", "gr", "slots")}
            params.update(tick=hw.tick, latch=hw.status + v100_contact.LATCH, imr=board.imr,
                          aux_gpio=board.aux_gpio, aux_mask=board.aux_mask, valid=board.busy - 4,
                          protection=board.busy - 7,
                          head=board.head, enabled=hw.flag_first, c_master=0x20000547,
                          pending=board.pending, inhibit=board.inhibit, policy=v100_contact.POLICY,
                          preload=0x15, radio=0x20000035, groups=0x1000FD18)
        else:
            params.update(manual_fn=contact["contact_manual"], ready_fn=contact["contact_ready"],
                          digital_fn=contact["contact_digital"])
    return compile_code(folder, source, params, start, limit, split=gr is None and not params["pro"])


def compile_code(folder, source, params, start, limit, *, split=False):
    (folder / "layout.h").write_text("".join(f"#define K_{k.upper()} {v:#x}\n" for k, v in params.items()))
    script, elf, binary = (folder / f"shot.{suffix}" for suffix in ("ld", "elf", "bin"))
    if split:
        contact = f"""
        .manual {SMALL_CONTACT:#x} : {{ *(.manual) }}
        ASSERT(SIZEOF(.manual) <= 1024, "contact exceeds TTL tail")
        """
    else:
        contact = ""
    script.write_text(f"""SECTIONS {{
        {contact}
        . = {start:#x};
        .text : {{ *(.text*) *(.rodata*) *(.manual) }}
        .data : {{ *(.data*) *(.bss*) *(COMMON) }}
        ASSERT(SIZEOF(.data) == 0, "unexpected static RAM allocation")
        ASSERT(. <= {limit:#x}, "shutter exceeds reserved space")
        /DISCARD/ : {{ *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }}
    }}""")
    subprocess.run(["arm-none-eabi-gcc", "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror",
                    "-mcpu=cortex-m4", "-mthumb", "-mfloat-abi=soft", "-ffreestanding",
                    "-nostdlib", "-Wl,--build-id=none", "-I", folder, "-T", script, HERE / source,
                    "-o", elf], check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-j", ".text", "-O", "binary", elf, binary], check=True)
    symbols = subprocess.check_output(["arm-none-eabi-nm", "-n", elf], text=True).splitlines()
    entries = {name: int(addr, 16) for addr, kind, name in map(str.split, symbols)
               if kind == "T" and name.startswith(("shot_", "contact_", "record_"))}
    code = binary.read_bytes()
    menu = b""
    if split:
        subprocess.run(["arm-none-eabi-objcopy", "-j", ".manual", "-O", "binary", elf, binary], check=True)
        menu = binary.read_bytes()
    return entries, code, menu


def records(folder):
    from devices import load
    from families import v100_single as single
    from families.v100s_gr_code import VARIANTS

    hw = v100.profile(single.LAYOUT)
    ext = load(single.LAYOUT).SPEC.ext_sl
    hooks = VARIANTS[single.LAYOUT][0]
    params = dict(load=hooks["gr_load"], pack=hooks["gr_pack"], groups=0x1000FD18,
                  write=hw.record, read=hw.read_record, multi=ext.multi_arr_ram,
                  identity=v100_contact.IDENTITY, valid=v100_contact.BOARDS[single.LAYOUT].busy - 4,
                  saved=hw.status + v100_contact.LATCH + 4,
                  **{k: v100_contact.STARTUP["v100" + k].word for k in "cnso"})
    return compile_code(folder, "v100_records.c", params, single.RECORDS, single.RECORD_END)


def generate(folder):
    entries, code, _ = records(folder)
    lines = ['"""Camera dispatchers generated by devices/shared/shutter/rebuild.py."""', '',
             'RECORD_MODULE = (', f'    {entries},', f'    "{hashlib.sha256(code).hexdigest()}",',
             '    bytes.fromhex(', *(f'        "{line}"' for line in textwrap.wrap(code.hex(), 96)),
             '    ),', ')', '', 'CONTACT_MODULES = {']
    contacts = {}
    for did in v100.DEVICES:
        for gr in (False, True):
            entries, code, _ = build(folder, did, SITES[did], gr, base=True)
            contacts[did, gr] = entries
            lines.extend([f'    ("{did}", {gr}): (', f'        {entries},',
                          f'        "{hashlib.sha256(code).hexdigest()}",', '        bytes.fromhex(',
                          *(f'            "{line}"' for line in textwrap.wrap(code.hex(), 96)),
                          f'        ), {v100.profile(did).tick:#x},', '    ),'])
    lines.extend(["}", "", "MODULES = {"])
    for models, layers in ((SITES, (False, True)), (COMPACT, (False,)), (TRIGGERS, (None,))):
        if models is TRIGGERS:
            lines.extend(["}", "", "TRIGGER_MODULES = {"])
        for did, layout in models.items():
            for gr in layers:
                key = f'"{did}"' if gr is None else f'("{did}", {gr})'
                entries, code, menu = build(folder, did, layout, gr, contact=contacts.get((did, gr)))
                lines.extend([f'    {key}: (', f'        {entries},',
                              f'        "{hashlib.sha256(code + menu).hexdigest()}",', '        bytes.fromhex(',
                              *(f'            "{line}"' for line in textwrap.wrap(code.hex(), 96)),
                              '        ),'])
                if gr is None:
                    lines.extend(['        bytes.fromhex(',
                                  *(f'            "{line}"' for line in textwrap.wrap(menu.hex(), 96)),
                                  '        ),'] if menu else ['        b"",'])
                lines.append('    ),')
    return "\n".join([*lines, "}", ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        result = generate(Path(work))
        if args.write:
            OUTPUT.write_text(result, encoding="utf-8", newline="\n")
        elif result != OUTPUT.read_text(encoding="utf-8"):
            raise SystemExit("Check the compiler or review the shutter module rebuild.")
