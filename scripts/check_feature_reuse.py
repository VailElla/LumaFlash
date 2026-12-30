"""Audit feature ownership across Python emitters, embedded sources and clients."""
from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "keypatch")]
from scripts.firmware import rebuild
from scripts.generate_radio_contract import projections
import feature_catalog as catalog
from devices import DEVICE_IDS

# A space-separated list names direct consumers. Paths are Python modules
# relative to keypatch. A transitive import alone does not establish ownership.
MOTION_PLANS = ("families.x3_family families.x3pro_family families.cm4_v100 families.cm4_proii "
                "devices.ad100proii devices.ad200proii_mask")
OWNERS = {
    "families.ui_motion": MOTION_PLANS + " common",
    "hid_protocol": "trigger_usb_hid x3_usb_trigger studio.sim.usb",
    "trigger_usb_hid": "families.trigger_cm0_m4 families.dial_usb families.x1t_usb families.x3pro_usb",
    "tcm": "x3_meter families.shutter families.xpro2_panel families.xpro_meter families.avr_tcm families.segment_tcm families.x1t_panel families.x2t_panel families.speedlite_pages families.g3_panel",
    "ttl_meter": ("tcm trigger_native_ttl speedlite_cm4_native_ttl exposure feature_catalog radio_settings "
                  "families.avr_direct families.legacy_direct families.compact_direct families.it32_direct"),
    "native_ttl_rx": ("trigger_native_ttl cm0_dfuse_native_ttl speedlite_cm0_native_ttl "
                      "speedlite_cm4_native_ttl families.proii_direct families.studio_direct "
                      "families.avr_direct families.legacy_direct families.compact_direct families.it32_direct x3_meter"),
    "x3_meter": "x3c_canon_ttl x3_brand_ttl x3pro_native_ttl",
    "families.proii_multi": "devices.ad200proii_mask families.proii_round",
    "families.compact_direct": "families.cm0_dfuse",
    "families.ad_radio": "devices.ad100 devices.ad200 devices.ad300",
    "families.cm0_flash": "devices.ad400 devices.ad1200",
    "families.x3_slider": "ext_8192 families.x3_family",
    "families.hss_curve": "families.hss_speedlite families.hss_studio families.hss_cm0",
    "families.shoot_plan": ("families.shoot_touch families.shoot_v100 families.shoot_speedlite "
                            "families.shoot_avr families.shoot_trigger"),
    "families.lighting": "families.x3_family x3pro_led_prog x3pro_cct_program",
    "radio_values": "families.manual_cm0 families.hss_g3 families.avr_manual",
    "thumb_encoding": ("native_ttl_rx families.cm4_proii families.cm0_dfuse families.cm0_speedlite devices.ad200proii_mask "
                       "devices.ad100 devices.ad200 devices.ad300 devices.x3c devices.x3s "
                       "families.x3_family families.x3pro_family x3pro_native_ttl"),
}

# Preserve independent replay oracles. An extra copy, even of an exempt body,
# is a new finding. Never allowlist a directory or a production protocol.
REPLAY = (
    {"x3_brand_ttl.call_m", "x3c_canon_ttl.call_main"},
    {"devices.ad600pro.new_uc", "devices.ad200_v1.new_uc"},
    {"devices.ad200._format_calls", "devices.ad100._format_calls", "families.cm0_speedlite._format_calls",
     "families.cm0_dfuse._fmt_calls", "families.g1_fri._fmt_calls"},
    {"devices.ad200._expected_freq24", "devices.ad300._expected_freq24"},
    {"devices.ad200._expected_calls", "devices.ad300._expected_calls"},
    {"devices.x3s.hook", "devices.x3c.hook"},
)


def production(root):
    generated = {root / "keypatch/families" / f"{stem}_code.py"
                 for group in rebuild.MODULES.values() for stem in group.split()}
    for path in sorted((root / "keypatch").rglob("*.py")):
        if path.name.startswith("verify_") or path in generated:
            continue
        name = ".".join(path.relative_to(root / "keypatch").with_suffix("").parts)
        yield name, path
    yield "studio.sim.usb", root / "studio/sim/usb.py"


def imports(module, tree):
    """Resolve both local lazy imports and explicit relative imports."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            parts = module.split(".")[:-node.level] if node.level else []
            if node.module:
                parts.append(node.module)
                yield ".".join(parts)
            for alias in node.names:
                yield ".".join([*parts, alias.name])


def duplicates(trees):
    bodies = defaultdict(list)
    for module, tree in trees.items():
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = node.body[int(ast.get_docstring(node) is not None):]
            # Count the short side of an exact match too. Dropping a docstring
            # or compressing several statements must not hide a copied helper.
            if len(body) >= 2:
                bodies[ast.dump(ast.Module(body, []))].append((module, node.name, node.lineno, node.end_lineno))
    for matches in bodies.values():
        if len({m for m, *_ in matches}) < 2 or not any(end - start >= 5 for _, _, start, end in matches):
            continue
        names = {f"{m}.{f}" for m, f, _, _ in matches}
        if not any(names <= group and len(names) == len(matches) for group in REPLAY):
            yield "duplicated body " + ", ".join(f"{m}.{f}:{line}" for m, f, line, _ in matches)


# Check calls separately from import reachability. Some backends intentionally
# consume only a table (for example the AVR snapshot uses LEVEL_BASE).
CALLS = {
    "families.ui_motion": {"regions": MOTION_PLANS, "check": "common devices.ad100proii devices.ad200proii_mask"},
    "tcm": {"bind_local": "families.shutter", "trigger_offsets": "families.xpro2_panel",
            "bind_calibration": "families.xpro_meter", "compact_profile": "families.avr_tcm families.segment_tcm", "bind_main": "families.x1t_panel families.x2t_panel",
            "profile_word": "families.x2t_panel", "dial_profile": "families.speedlite_pages families.g3_panel"},
    "x3_meter": {"saturate telemetry tcm": OWNERS["x3_meter"],
                 "nikon_sync": "x3_brand_ttl x3pro_native_ttl"},
    "hid_protocol": {"emit_dispatch": "trigger_usb_hid x3_usb_trigger", "pong valid_header": "studio.sim.usb"},
    "ttl_meter": {"emit_trigger_b9 trigger_profile": "trigger_native_ttl", "menu_defaults": "feature_catalog",
                  "active_choice": "radio_settings"},
    "families.shoot_plan": {"emit_row": "families.shoot_touch families.shoot_v100 families.shoot_speedlite"},
    "families.hss_curve": {"low_end": OWNERS["families.hss_curve"]},
    "families.x3_slider": {"emit_power_slider": OWNERS["families.x3_slider"]},
    "families.ad_radio": {"emit_receive_check": "devices.ad100", "RadioLayout": "devices.ad200 devices.ad300"},
    "families.cm0_flash": {"emit_od_compensation": OWNERS["families.cm0_flash"]},
    "radio_values": {"third_tenths": OWNERS["radio_values"]},
}


def check_calls(trees):
    for owner, groups in CALLS.items():
        for required, consumers in groups.items():
            for name in consumers.split():
                if name not in trees:
                    continue
                nodes = list(ast.walk(trees[name]))
                modules, direct = set(), {}
                for node in nodes:
                    if isinstance(node, ast.Import):
                        modules.update(a.asname or a.name for a in node.names if a.name == owner)
                    elif isinstance(node, ast.ImportFrom):
                        prefix = name.split(".")[:-node.level] if node.level else []
                        if node.module:
                            prefix.append(node.module)
                        for alias in node.names:
                            local = alias.asname or alias.name
                            if ".".join(prefix + [alias.name]) == owner:
                                modules.add(local)
                            elif ".".join(prefix) == owner:
                                direct[local] = alias.name
                calls = set()
                for func in (n.func for n in nodes if isinstance(n, ast.Call)):
                    if isinstance(func, ast.Name) and func.id in direct:
                        calls.add(direct[func.id])
                    if isinstance(func, ast.Attribute) and ast.unparse(func.value) in modules:
                        calls.add(func.attr)
                for missing in sorted(set(required.split()) - calls):
                    yield f"{name} must call {owner}.{missing}"


# A recipe may include a header via a different UI, even if the active meter
# silently reintroduces its own table. Inspect each actual consumer as well.
TRANSACTION = "lf_tcm_begin lf_tcm_frame lf_tcm_main lf_tcm_take lf_tcm_lock"
METER_USES = {
    "shared/tcm.h": "LF_E5_TENTHS LF_N_NUMERATOR LF_10_TENTHS LF_THIRD",
    "shared/compact_tools.h": "LF_TCM_SPEEDLITE lf_tcm_packed lf_tcm_grid lf_tcm_consume",
    "shared/shutter/shutter.c": "lf_tcm_consume lf_tcm_publish lf_tcm_commit_packed",
    "it30pros/gr_scroll/compact.h": "lf_tcm_key lf_tcm_lock",
    "v100s/gr_controls/lamps.h": "lf_tcm_lock",
    "it30pros/gr_scroll/shoot.h": "lf_tcm_key LF_TCM_SPEEDLITE lf_tcm_packed",
    "it30pros/gr_scroll/groups.c": "lf_tcm_grid lf_tcm_pop",
    "v100s/gr_controls/metering.h": "LF_TCM_SPEEDLITE lf_tcm_consume lf_tcm_publish lf_tcm_sealed",
    "xpro2c/controls/panel.c": "LF_TCM_COMMIT lf_tcm_store lf_tcm_claim lf_tcm_matches lf_tcm_level lf_tcm_grid lf_tcm_key lf_tcm_sealed",
    "x3s/controls/meter.c": "LF_TCM_COMMIT lf_tcm_store_group lf_tcm_store lf_tcm_claim lf_tcm_key lf_tcm_sealed lf_tcm_matches",
    "x3pros/controls/panel.c": "LF_TCM_COMMIT lf_tcm_store_group lf_tcm_store lf_tcm_claim lf_tcm_key lf_tcm_sealed lf_tcm_matches",
    "xproc/controls/meter.c": "lf_tcm_store lf_tcm_level lf_tcm_lock lf_tcm_lookup lf_tcm_grid",
    "shared/avr_mode/tcm.c": TRANSACTION,
    "shared/mode_link/segment_tcm.c": TRANSACTION,
    "shared/m0_dial/dial.c": TRANSACTION,
    "x1tf/controls/pages.c": TRANSACTION,
    "x2tc/controls/panel.c": TRANSACTION,
}


def check_meters(root):
    for name, required in METER_USES.items():
        source = (root / "devices" / name).read_text()
        source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
        calls = set(re.findall(r"\b((?:LF_|lf_tcm_)\w+)\s*\(", source))
        for missing in sorted(set(required.split()) - calls):
            yield f"{name} must use {missing}"


def parallel_e5(node):
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Mult):
        return False
    for lhs, rhs in ((node.left, node.right), (node.right, node.left)):
        if (isinstance(rhs, ast.Constant) and rhs.value == 10 and isinstance(lhs, ast.BinOp)
                and isinstance(lhs.op, ast.Sub) and
                (isinstance(lhs.left, ast.Constant) and lhs.left.value == 192 or
                 isinstance(lhs.left, ast.Name) and lhs.left.id == "TCM_FULL")):
            return True
    return False


def c_bodies(source):
    """Fingerprint function bodies independently of helper, field and argument names."""
    for match in re.finditer(r"\b\w+\s*\([^;{}]*\)\s*\{", source):
        depth = 1
        for end in re.finditer(r"[{}]", source[match.end():]):
            depth += 1 if end[0] == "{" else -1
            if not depth:
                body = source[match.end():match.end() + end.start()]
                tokens = re.findall(r"\w+|\S", body)
                if len(tokens) >= 20:
                    yield tuple("_" if t.isidentifier() else t for t in tokens)
                break


def parallel_projection(source):
    # Include commuted and reduced E5 expressions, Nikon numerators and
    # copied detent tables. Strip whitespace and literal suffixes first.
    expr = re.sub(r"\s+|(?<=\d)[uUlL]+\b", "", source)
    return re.search(
        r"(?:10\*\(+(?:192|0x[cC]0|LF_TCM_FULL)-|(?:192|0x[cC]0|LF_TCM_FULL)-\w+\)+\*10)"
        r"|(?:96[02]-(?:5\*\w+|\w+\*5)|1206-(?:10\*\w+|\w+\*10))"
        r"|(?:^|[\[({])0,0,3,3,3,7,7,7,7,10,?[])}]", expr)


def check_tcm_owners(root, trees):
    # Walk unregistered sources too. A second private converter is a violation
    # even when the same file also calls a shared function.
    header = root / "devices/shared/tcm.h"
    comments = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
    canonical = set(c_bodies(comments.sub("", header.read_text()))) if header.is_file() else set()
    for path in sorted((root / "devices").rglob("*")):
        if path.suffix.lower() not in (".c", ".h", ".s", ".inc", ".cpp", ".hpp"):
            continue
        name = path.relative_to(root / "devices").as_posix()
        if name in ("shared/tcm.h", "shared/scene_fields.h"):
            continue
        source = comments.sub("", path.read_text())
        if (parallel_projection(source) or
                (canonical and not canonical.isdisjoint(c_bodies(source))) or
                re.search(r"\b(?:LF_E5_TENTHS|LF_N_NUMERATOR|LF_10_TENTHS|LF_N_TENTHS|LF_THIRD)\s*\("
                     r"|\b(?:int|void|unsigned|uint8_t)\s+lf_tcm_\w+\s*\([^;{}]*\)\s*\{", source)):
            yield f"{name} must use shared/tcm.h instead of a parallel TCM implementation"
    for name, tree in trees.items():
        if name == "tcm":
            continue
        for node in ast.walk(tree):
            if parallel_e5(node) or (
                    isinstance(node, (ast.Tuple, ast.List)) and len(node.elts) == 10
                    and all(isinstance(x, ast.Constant) for x in node.elts)
                    and parallel_projection(ast.unparse(node))) or (
                    isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub)
                    and isinstance(node.left, ast.Constant) and node.left.value in (960, 962, 1206)
                    and parallel_projection(ast.unparse(node))):
                yield f"{name}:{node.lineno} must use the shared TCM projection"
            if isinstance(node, ast.FunctionDef) and node.name in {"tcm", "tcm_level", "tcm_grid", "tcm_take"}:
                yield f"{name}.{node.name} must use keypatch/tcm.py"


def audit():
    trees = {name: ast.parse(path.read_text(), filename=str(path)) for name, path in production(ROOT)}
    edges = {name: set(imports(name, tree)) for name, tree in trees.items()}
    for owner, consumers in OWNERS.items():
        for consumer in consumers.split():
            if owner not in trees or owner not in edges.get(consumer, ()):
                yield f"missing shared import {consumer} -> {owner}"
    yield from check_calls(trees)
    yield from check_meters(ROOT)
    yield from check_tcm_owners(ROOT, trees)
    assembly = (ROOT / "devices/xproc/controls/panel.S").read_text()
    for leaf in ("e5", "lock", "sample", "lookup"):
        if not re.search(rf'^\s*\.incbin "{leaf}\.bin"$', assembly, re.M):
            yield f"XPro must include compiled TCM {leaf}"
    emitted = [ast.unparse(n) for n in ast.walk(trees["tcm"]) if isinstance(n, ast.Call)]
    for leaf in ("E5", "GRID"):
        if f"a.emit({leaf})" not in emitted:
            yield f"X3 must emit compiled TCM {leaf}"
    if (catalog.TCM_HEAD | catalog.TCM_GROUP | catalog.TCM_BANK != catalog.TX
            or catalog.TCM_GROUP & catalog.TCM_BANK or set(catalog.TCM_PATH) != catalog.TX):
        yield "Native TCM must cover every controller with unambiguous group semantics"
    yield from duplicates(trees)
    if set(DEVICE_IDS) != catalog.ALL:
        yield f"unclassified device IDs: {sorted(set(DEVICE_IDS) ^ catalog.ALL)}"
    for path, expected in projections():
        if not path.is_file() or path.read_text() != expected:
            yield f"regenerate {path.relative_to(ROOT)} with scripts/generate_radio_contract.py"
    # Follow nested includes and require each generated module's rebuild recipe.
    rebuild.inventory(ROOT)
    routes = {
        "families.x3pro_usb": catalog.X3_PRO,
        "families.x1t_usb": catalog.USB_DIAL - catalog.USB_ARM_DIAL,
        "x3_usb_trigger": catalog.X3,
        "trigger_usb_hid": catalog.BUTTON_MODULE | catalog.USB_ARM_DIAL,
    }
    if sum(map(len, routes.values())) != len(catalog.USB_TRIGGER) or set().union(*routes.values()) != catalog.USB_TRIGGER:
        yield "USB routes must partition all registered triggers"
    routes["tcm"] = catalog.TX
    routes["native_ttl_rx"] = catalog.TX | catalog.RX
    for adapter, devices in routes.items():
        for device in sorted(devices):
            pending, seen = [f"devices.{device}"], set()
            while pending:
                node = pending.pop()
                if node in seen or node not in trees:
                    continue
                seen.add(node)
                pending.extend(edges[node] - seen)
            if adapter not in seen:
                yield f"{device} has no import path to {adapter}"


if __name__ == "__main__":
    errors = list(audit())
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Checked {len(OWNERS)} shared modules, {len(catalog.USB_TRIGGER)} HID routes, "
          f"{len(catalog.TX)} TTL senders, {len(catalog.RX)} receivers and native rebuild inventory")
