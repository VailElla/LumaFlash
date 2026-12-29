"""Audit feature ownership across Python emitters, embedded sources and clients."""
from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "keypatch")]
from scripts.firmware import rebuild
from scripts.generate_radio_contract import projections
import feature_catalog as catalog
from devices import DEVICE_IDS

# A space-separated list names direct consumers. Paths are Python modules
# relative to keypatch. A transitive import alone does not establish ownership.
OWNERS = {
    "hid_protocol": "trigger_usb_hid x3_usb_trigger studio.sim.usb",
    "trigger_usb_hid": "families.trigger_cm0_m4 families.dial_usb families.x1t_usb families.x3pro_usb",
    "ttl_meter": ("trigger_native_ttl speedlite_cm4_native_ttl exposure feature_catalog radio_settings "
                  "families.avr_direct families.legacy_direct families.compact_direct families.it32_direct"),
    "native_ttl_rx": ("trigger_native_ttl cm0_dfuse_native_ttl speedlite_cm0_native_ttl "
                      "speedlite_cm4_native_ttl families.proii_direct families.studio_direct "
                      "families.avr_direct families.legacy_direct families.compact_direct families.it32_direct x3_meter"),
    "x3_meter": "x3c_canon_ttl x3_brand_ttl x3pro_native_ttl",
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
    for path in sorted((root / "keypatch").rglob("*.py")):
        if path.name.startswith("verify_") or (path.name.endswith("_code.py") and path.name != "control_code.py"):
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
            if not isinstance(node, ast.FunctionDef) or node.end_lineno - node.lineno < 5:
                continue
            body = node.body[int(ast.get_docstring(node) is not None):]
            if len(body) >= 2:
                bodies[ast.dump(ast.Module(body, []))].append((module, node.name, node.lineno))
    for matches in bodies.values():
        if len({m for m, _, _ in matches}) < 2:
            continue
        names = {f"{m}.{f}" for m, f, _ in matches}
        if not any(names <= group and len(names) == len(matches) for group in REPLAY):
            yield "duplicated body " + ", ".join(f"{m}.{f}:{line}" for m, f, line in matches)


def check_calls(trees):
    # An unused import must not mask an inlined copy of the meter or command loop.
    for owner, required in (("x3_meter", {"saturate", "telemetry", "tcm"}),
                            ("hid_protocol", {"emit_dispatch"})):
        for name in OWNERS[owner].split():
            if name == "studio.sim.usb" or name not in trees:
                continue
            nodes = list(ast.walk(trees[name]))
            aliases = {a.asname or a.name for n in nodes if isinstance(n, ast.Import)
                       for a in n.names if a.name == owner}
            calls = {n.func.attr for n in nodes if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                     and n.func.value.id in aliases}
            for missing in sorted(required - calls):
                yield f"{name} must call {owner}.{missing}"


def audit():
    trees = {name: ast.parse(path.read_text(), filename=str(path)) for name, path in production(ROOT)}
    edges = {name: set(imports(name, tree)) for name, tree in trees.items()}
    for owner, consumers in OWNERS.items():
        for consumer in consumers.split():
            if owner not in trees or owner not in edges.get(consumer, ()):
                yield f"missing shared import {consumer} -> {owner}"
    yield from check_calls(trees)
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
