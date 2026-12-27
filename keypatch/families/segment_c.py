"""Bindings for TT350-C / V350-C LCD, detents and byte settings."""
from hashlib import sha256

from families import cm0_dfuse as thumb
from families.m0_segment_c_code import LABELS, ROWS
from families.panel_image import BASE

F = 0x08000000
REFERENCE = {
    "tt350c": "50fc23ed6c4c4aec04e44fd3ec6f8d840042ab52474c70baf9697a1c7ded048b",
    "v350c": "e7f1f75a32e5e33cf9f9c3acb616b477ab683315798268dbae230122dccb8185",
}


def routes(panel, value):
    v = panel.did == "v350c"
    t, u, z = (0x8C, 0x90, 0x174) if v else (0, 0, 0)
    label = LABELS[panel.did]
    for where, old, name in (
        (0x4B4A+t, "062a", "reverse"), (0x8B96+u, "062a", "clockwise"),
        (0x521E+t, "2348", "factory_tail"), (0xABA6+z, "1046", "from_eeprom"),
    ):
        pc = F + where
        yield pc, bytes.fromhex(old), thumb.t_bn(pc, label[name]), name
    for name, dest, sites in (
        ("zoom", 0x52DC+t, (0x52D2+t, 0x53CE+t, 0x562E+t, 0x5836+t)),
        ("fec", 0x53E8+t, (0x53DA+t,)),
        ("multi", 0x5980+t, (0x583A+t,)),
        ("icon", 0x5AB0+t, (0x53D6+t, 0x563A+t)),
        ("wireless", 0x5AD0+t, (0x9662 if v else 0x959E,)),
    ):
        for site in sites:
            pc = F + site
            yield pc, thumb.t_bl(pc, F + dest), thumb.t_bl(pc, label[name]), name
    # LOW or OD already supplies the four power branches. The plain
    # build still needs its original range and both wrap directions.
    if not value & 12:
        e = panel.controls
        for direction in ("ku", "kd"):
            exit_pc = getattr(e, direction + "_exit")
            for side in ("_m", "_l"):
                name = direction + side
                pc = getattr(e, name)
                before = getattr(e, "orig_" + name)[:6]
                yield pc, before, thumb.t_bl(pc, label["basic"]) + thumb.t_bn(pc+4, exit_pc), name


def place(panel, body, value, report=None, undo=False):
    did = panel.did
    for pc, before, after, name in routes(panel, value):
        pos = pc - BASE
        if undo:
            before, after = after, before
        if body[pos:pos+len(before)] != before:
            raise ValueError(f"Unexpected {did} entry {name} at {pc:#x}")
        body[pos:pos+len(before)] = after
        if report is not None:
            report.append(dict(addr=pc, offset=pos, before=before.hex(" "), after=after.hex(" "),
                               desc="LCD " + name))
    # Obtain the reference only on the independent verification path.
    # Building uses the supplied input. Never embed the displaced rows.
    reference = thumb._original_payload(panel.spec) if undo else body
    digest = sha256()
    for pc, code in ROWS[did]:
        pos = pc - BASE
        before = reference[pos:pos+len(code)]
        digest.update(before)
        body[pos:pos+len(code)] = before if undo else code
        if report is not None:
            report.append(dict(addr=pc, offset=pos, before="", after=f"{len(code)} B",
                               desc="C.Fn 分组灯光、变焦和三组手动预设"))
    if digest.hexdigest() != REFERENCE[did]:
        raise ValueError(f"Unexpected {did} display or controls")
