"""Image-free B06 replay. Run python tests/test_preset_preview.py -v.

The b06-sample/1 envelope is confined to these tests. The projection covers
mode, manual power, TTL compensation and zoom. A separate Studio model replays the
chosen edits, without touching a device, a firmware image or a slot.
"""

from __future__ import annotations

import binascii
import json
import struct
import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT)]

import common
import exposure
import feature_catalog as catalog
import feature_config
import radio_values as radio
import x3_preset

import devices
from studio.sim import shooting
from studio.sim.firmware_store import FirmwareStore
from studio.sim.tier3_model import ProtocolModelNode


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def x3_rows(record, slot):
    """Read a synthetic X3 v3 Scene, see devices/x3s/controls/scenes.c."""
    try:
        raw = bytes.fromhex(record)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid X3 sample") from exc
    if len(raw) != x3_preset.PRESET_RECORD_SIZE:
        raise ValueError("X3 size")
    magic, version, index, present, count, crc = struct.unpack_from("<H4BH", raw)
    if (magic, version, index, present) != (0x3450, 3, slot - 1, 1):
        raise ValueError("X3 header")
    if x3_preset.crc16_ccitt(raw[8:]) != crc:
        raise ValueError("X3 checksum")
    if not 24 <= raw[62] <= 200 or raw[63] > 1:
        raise ValueError("X3 zoom")
    rows = {}
    # The nine stored ordinals skip native group 0. SHOW and ARMED are
    # independent. A disarmed row can still hold a valid manual power.
    for i, label in enumerate(shooting.PICKER):
        mode, code, fec, flags, lamp, follow = struct.unpack_from("6B", raw, 8 + i * 6)
        if not flags & 0x80:
            continue
        zoom, cct = raw[64 + i], raw[73 + i]
        if (
            mode > 1
            or (mode == 1 and i >= 5)
            or fec > 60
            or not 10 <= (lamp & 127) <= 100
            or follow > 1
            or (cct and not 28 <= cct <= 60)
            or (zoom and not 24 <= zoom <= 200)
        ):
            raise ValueError("X3 row")
        radio.validate_manual(code)
        if not flags & 0x40:
            rows[label] = {"mode": "OFF"}
        elif mode == 1:
            rows[label] = {"mode": "TTL", "ttl_comp": (fec - 30) / 10, "zoom": zoom}
        else:
            rows[label] = {"mode": "M", "power_code": code, "zoom": zoom}
    if len(rows) != count:
        raise ValueError("X3 selected count")
    return rows


def parse_sample(raw):
    """Validate the entire scene before selection. Drop source-local state."""
    data = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(data, dict) or data.get("schema") != "b06-sample/1":
        raise ValueError("unknown sample format")
    did, slot = data.get("device_id"), data.get("slot")
    if (
        not isinstance(did, str)
        or type(slot) is not int
        or not 1 <= slot <= catalog.SLOTS.get(did, 0)
    ):
        raise ValueError("source slot")
    rows = data.get("groups")
    if "x3_record" in data:
        if did not in catalog.X3 or "groups" in data:
            raise ValueError("ambiguous X3 source")
        rows = x3_rows(data["x3_record"], slot)
    if not isinstance(rows, dict) or not rows:
        raise ValueError("missing groups")
    for label in shooting.groups(list(rows)):
        row = rows[label]
        if not isinstance(row, dict) or row.get("mode") not in ("M", "TTL", "OFF"):
            raise ValueError("invalid mode")
        allowed = {"mode"}
        if row["mode"] == "M":
            allowed.update(("power_code", "zoom"))
            if radio.validate_manual(row.get("power_code")) == radio.OFF:
                raise ValueError("OFF is not a manual level")
        elif row["mode"] == "TTL":
            allowed.update(("ttl_comp", "zoom"))
            ev = row.get("ttl_comp")
            if type(ev) not in (int, float) or not -3 <= ev <= 3 or shooting.compensation(ev) != ev:
                raise ValueError("invalid compensation")
        if row.keys() - allowed:
            raise ValueError("unexpected group field")
        zoom = row.get("zoom", 0)
        if type(zoom) is not int or (zoom and not 24 <= zoom <= 200):
            raise ValueError("invalid zoom")
    return {"slot": slot, "groups": rows}


def slot_status(caps, slot, occupied):
    if caps["preset_capacity"] is None:
        return "client_only"
    if not caps["preset_slots"]:
        return "disabled"
    if slot is None:
        return "choose_slot"
    if type(slot) is not int or slot not in caps["preset_slots"]:
        return "out_of_range"
    return "confirm_overwrite" if slot in occupied else "available"


def preview(scene, target, *, selected=(), slot=None, occupied=()):
    """Report all differences first. Only an explicit, valid subset can replay."""
    rows = scene["groups"]
    chosen = shooting.groups(selected)
    status = slot_status(target.build_caps, slot, occupied)
    allowed = set(target.selected_groups)
    if target.device_id in catalog.SCENE_PAGES:
        from studio.sim import manual_banks
        allowed.intersection_update(manual_banks.layout(target))
    if target.device_id in catalog.X3 | catalog.V100 | catalog.IT30:
        allowed.intersection_update(shooting.PICKER)
    ttl = shooting.limits(target)
    issues = {g: "missing_group" for g in chosen if g not in rows}
    differences = {}
    edits = {}
    for group, row in rows.items():
        current = target.groups_state[group]
        before = {key: current[key] for key in row if key != "power_code"}
        if "power_code" in row:
            before["power_code"] = radio.panel_to_wire(current["power_tenths"])
        differences[group] = {"before": before, "requested": dict(row)}
        edit = dict(row)
        if group not in allowed:
            issues[group] = "unsupported_group"
        elif target.device_id in catalog.MANUAL_BANKS and (row["mode"] == "TTL" or row.get("zoom")):
            issues[group] = "manual_only"
        elif target.device_id in catalog.MIXED_BANKS and row.get("zoom"):
            issues[group] = "zoom_not_retained"
        elif row["mode"] == "TTL":
            if not ttl or group not in ttl["selectable"] or target.single_contact:
                issues[group] = "ttl_group"
        elif row["mode"] == "M":
            code = edit.pop("power_code")
            if target.device_id in catalog.MANUAL_BANKS and (code > 100 or code % 10 not in (0, 3, 7)):
                issues[group] = "manual_range"
                continue
            decision = radio.resolve_power(
                code,
                floor=radio.panel_to_wire(target.min_power_tenths),
                overdrive=target.max_power_tenths == radio.PANEL_OD,
                unsupported_od=None,
            )
            # A suggested fallback would silently brighten the imported scene.
            if decision.effective != code:
                issues[group] = decision.reason
            edit["power_tenths"] = radio.wire_to_panel(code)
            if group not in issues and edit["power_tenths"] > target.max_power_tenths:
                issues[group] = "ceiling"
        if group in chosen and group not in issues:
            edits[group] = edit
    if ttl:
        active = [
            g for g in ttl["effective"] if edits.get(g, target.groups_state[g])["mode"] == "TTL"
        ]
        if len(active) > ttl["simultaneous"]:
            issues.update({g: "ttl_limit" for g in active if g in edits})
    if status != "available" or issues.keys() & set(chosen):
        edits.clear()
    return {
        "source_slot_on_target": slot_status(target.build_caps, scene["slot"], occupied),
        "slot_status": status,
        "issues": issues,
        "edits": edits,
        "groups": differences,
    }


def target_model(spec):
    node = ProtocolModelNode(
        "preview",
        spec["device_id"],
        FirmwareStore(),
        wireless_mode="TX",
        options=spec.get("options"),
        channel=17,
        rf_id=18,
        tx_id=2,
        anti_replay=True,
    )
    node.configure(spec.get("config", {}))
    # Seed an unselected group through the model's normal metering path.
    if group := spec.get("meter_group"):
        seq = node.meter.prepare(
            {group: exposure.Target.linear(150)},
            "FRONT",
            "standard",
            allowed=shooting.limits(node)["effective"],
            now_ms=1,
        )
        node.meter.finish(seq, main=True, ready=True, fired={group}, now_ms=2)
    return node


class PresetPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).with_name("vectors") / "preset_preview.json"
        cls.cases = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
        cls.eight = cls.cases["eight_to_three"]
        cls.four = cls.cases["four_to_four"]

    def test_preview_then_replay_only_selected_rows(self):
        for name, case in self.cases.items():
            with self.subTest(case=name):
                source, spec = case["source"], case["target"]
                scene = parse_sample(json.dumps(source))
                self.assertEqual(
                    scene,
                    {"slot": source["slot"], "groups": case.get("decoded", source.get("groups"))},
                )
                node = target_model(spec)
                before = deepcopy(node.snapshot())
                history = deepcopy(node.meter.last)
                self.assertEqual(set(history), {spec["meter_group"]})
                review = preview(scene, node, occupied=spec["occupied"])
                self.assertEqual(review["slot_status"], "choose_slot")
                self.assertEqual(review["source_slot_on_target"], case["source_slot_on_target"])
                self.assertEqual(review["issues"], case["issues"])
                self.assertEqual(review["edits"], {})
                self.assertEqual(
                    {g: row["requested"] for g, row in review["groups"].items()}, scene["groups"]
                )
                self.assertEqual(
                    review["groups"]["A"]["before"]["mode"],
                    spec["config"]["groups_state"]["A"]["mode"],
                )
                plan = preview(
                    scene,
                    node,
                    selected=case["select"],
                    slot=case["slot"],
                    occupied=spec["occupied"],
                )
                self.assertEqual(plan["slot_status"], "available")
                self.assertEqual(plan["issues"], case["issues"])
                self.assertEqual(set(plan["edits"]), set(case["select"]))
                # Compare every field of every group, including hidden and OFF
                # rows, and all radio, build, meter and transmission state.
                scratch = target_model(spec)
                expected = deepcopy(before)
                for group, fields in case["expected_edits"].items():
                    expected["groups_state"][group].update(fields)
                scratch.configure({"groups_state": plan["edits"]})
                self.assertEqual(scratch.snapshot(), expected)
                self.assertEqual(scratch.meter.last, history)
                self.assertEqual(node.snapshot(), before)
                self.assertEqual(node.meter.last, history)

    def test_ttl_limit_uses_unselected_groups_and_the_final_selection(self):
        scene = parse_sample(json.dumps(self.eight["source"]))
        node = target_model({"device_id": "it30pros", "options": {"tx_gr_scroll": True}})
        node.configure(
            {"selected_groups": list("ABCD09"), "groups_state": {g: {"mode": "TTL"} for g in "ABC"}}
        )
        before = deepcopy(node.snapshot())
        conflict = preview(scene, node, slot=1, selected=["D"])
        self.assertEqual(conflict["issues"]["D"], "ttl_limit")
        self.assertFalse(conflict["edits"])
        with self.assertRaises(ValueError):
            node.configure({"groups_state": {"D": scene["groups"]["D"]}})
        self.assertEqual(node.snapshot(), before)
        # Release C in the same selection. D can now use the third position.
        plan = preview(scene, node, slot=1, selected=["D", "C"])
        self.assertEqual(set(plan["edits"]), {"C", "D"})
        self.assertEqual(plan, preview(scene, node, slot=1, selected=["C", "D"]))
        node.configure({"groups_state": plan["edits"]})
        after = node.snapshot()
        self.assertEqual(
            [after["groups_state"][g]["mode"] for g in "ABCD"], ["TTL", "TTL", "OFF", "TTL"]
        )
        self.assertEqual(after["archived_groups"], ["0", "9"])
        self.assertEqual(after["saved_groups"], before["saved_groups"])

    def test_power_requests_do_not_change_target_permissions_or_clamp(self):
        node = target_model(self.eight["target"])
        # The X2T panel can narrow its range, but cannot override a build limit.
        node.configure({"options": {"min_power": "8192"}})
        for minimum, maximum, floor, od in (
            ("1/256", "1/1", 80, False),
            ("1/8192", "1.1/1", 130, True),
        ):
            node.configure({"min_power": minimum, "max_power": maximum})
            before = deepcopy(node.snapshot())
            for code in (*range(131), radio.OVERDRIVE):
                with self.subTest(code=code, floor=floor):
                    source = dict(
                        self.eight["source"], groups={"A": {"mode": "M", "power_code": code}}
                    )
                    scene = parse_sample(json.dumps(source))
                    plan = preview(scene, node, slot=1, selected=["A"])
                    self.assertEqual(plan["groups"]["A"]["requested"]["power_code"], code)
                    self.assertEqual(plan["groups"]["A"]["before"]["power_code"], 10)
                    if code == radio.OVERDRIVE and not od:
                        self.assertEqual(plan["issues"], {"A": "overdrive"})
                    elif code > floor and code != radio.OVERDRIVE:
                        self.assertEqual(plan["issues"], {"A": "floor"})
                    else:
                        self.assertEqual(plan["issues"], {})
                        self.assertEqual(
                            plan["edits"]["A"]["power_tenths"],
                            91 if code == radio.OVERDRIVE else 90 - code,
                        )
                    self.assertEqual(bool(plan["edits"]), not plan["issues"])
            self.assertEqual(node.snapshot(), before)
        node.configure({"max_power": "1/32"})
        scene = parse_sample(json.dumps(self.eight["source"]))
        plan = preview(scene, node, slot=1, selected=["A"])
        self.assertEqual(plan["issues"]["A"], "ceiling")
        self.assertFalse(plan["edits"])

    def test_unverified_or_disabled_target_still_allows_client_review(self):
        scene = parse_sample(json.dumps(self.eight["source"]))
        for did, options, status in (
            *((did, {}, "client_only") for did in sorted(catalog.TX - catalog.SLOTS.keys())),
            ("x3s", {"preset": False}, "disabled"),
        ):
            with self.subTest(device=did):
                node = target_model({"device_id": did, "options": options})
                plan = preview(scene, node, selected=["A"], slot=1)
                self.assertEqual(plan["slot_status"], status)
                self.assertEqual(plan["groups"]["A"]["requested"], scene["groups"]["A"])
                self.assertFalse(plan["edits"])

    def test_native_group_preview(self):
        scene = parse_sample(json.dumps(self.eight["source"]))
        for did in sorted(catalog.IT30 | catalog.V100):
            with self.subTest(device=did):
                node = target_model({"device_id": did, "options": {"tx_gr_scroll": False}})
                plan = preview(scene, node, selected=["A"], slot=1)
                self.assertEqual(plan["slot_status"], "available")
                self.assertEqual(plan["edits"]["A"]["mode"], "M")

    def test_cancel_conflict_or_occupied_never_yields_partial_edits(self):
        scene = parse_sample(json.dumps(self.eight["source"]))
        spec = self.eight["target"]
        node = target_model(spec)
        node.meter.prepare({"C": exposure.Target.linear(123)}, "FRONT", "standard", now_ms=3)
        staged = deepcopy(node.meter.staged)
        before = deepcopy(node.snapshot())
        for slot, status in (
            (None, "choose_slot"),
            (8, "out_of_range"),
            (2, "confirm_overwrite"),
            (1, "available"),
        ):
            with self.subTest(slot=slot):
                plan = preview(scene, node, slot=slot, selected=["A"], occupied=spec["occupied"])
                self.assertEqual(plan["slot_status"], status)
                self.assertEqual(bool(plan["edits"]), status == "available")
        for group, reason in {**self.eight["issues"], "9": "missing_group"}.items():
            with self.subTest(group=group):
                plan = preview(scene, node, slot=1, selected=["A", group])
                self.assertEqual(plan["issues"][group], reason)
                self.assertEqual(plan["edits"], {})
        self.assertEqual(preview(scene, node, slot=1, selected=[])["edits"], {})
        for selection in (None, "A", ["A", "A"], ["ALL"], ["*"], ["G"], [0], [False]):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                preview(scene, node, selected=selection, slot=1)
        self.assertEqual(node.snapshot(), before)
        self.assertEqual(node.meter.staged, staged)

    def test_channel_protocol_power_and_history_are_local(self):
        source = self.eight["source"]
        clean = {key: source[key] for key in ("schema", "device_id", "slot", "groups")}
        self.assertEqual(parse_sample(json.dumps(source)), parse_sample(json.dumps(clean)))
        node = target_model(self.eight["target"])
        info = devices.load(node.device_id).DEVICE
        for data in (feature_config.build_profile(info, {}), node.snapshot()["radio_record"]):
            with self.assertRaises(ValueError):
                parse_sample(json.dumps(data))
        with self.assertRaises(common.PatchError):
            feature_config.import_options(info, source)
        for key in source.keys() - clean.keys():
            contaminated = deepcopy(clean)
            contaminated["groups"]["A"][key] = source[key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "group field"):
                parse_sample(json.dumps(contaminated))

    def test_compact_slots_do_not_auto_import_old_banks(self):
        # X2T retired five slots, X3 and V100 retired eight. Even in-range
        # legacy indices are not implicit imports of the current sample schema.
        for did, old_count in (("x2ts", 5), ("x3s", 8), ("v100s", 8)):
            with self.subTest(device=did):
                data = dict(self.eight["source"], device_id=did, groups={"A": {"mode": "OFF"}})
                for slot in (1, old_count):
                    with self.assertRaisesRegex(ValueError, "format"):
                        parse_sample(json.dumps(dict(data, schema="legacy", slot=slot)))
                with self.assertRaisesRegex(ValueError, "source slot"):
                    parse_sample(json.dumps(dict(data, slot=old_count)))
        # A current P8 remains P8 in the source. The user can independently
        # choose any available destination, such as P3.
        scene = parse_sample(json.dumps(self.eight["source"]))
        node = target_model(self.eight["target"])
        self.assertFalse(preview(scene, node, selected=["A"], slot=8)["edits"])
        self.assertTrue(preview(scene, node, selected=["A"], slot=3)["edits"])
        self.assertEqual(scene["slot"], 8)

    def test_each_slot_to_shutter(self):
        # Importing a valid selection must reach the virtual radio. This
        # exercises the preview format, not writes to physical scene memory.
        for did, count in sorted(catalog.SLOTS.items()):
            options = {k: True for k in catalog.SLOT_DEPS.get(did, ())}
            spec = dict(device_id=did, options=options, config=dict(
                key_enabled=False, shoot_mode="ALL", selected_groups=list("ABC"),
                groups_state={g: {"mode": "M", "power": "1/8"} for g in "ABC"},
                **({"mount": "S"} if did in catalog.X5 else {})))
            target = target_model(spec)
            for slot in range(1, count + 1):
                with self.subTest(device=did, slot=slot):
                    level = 30 + (10 if did in catalog.MANUAL_BANKS else 5) * slot
                    scene = parse_sample(json.dumps({
                        "schema": "b06-sample/1", "device_id": did, "slot": slot,
                        "groups": {"A": {"mode": "M", "power_code": level},
                                   "B": {"mode": "OFF"}, "C": {"mode": "M", "power_code": 70}},
                    }))
                    current = deepcopy(target.snapshot())
                    occupied = preview(scene, target, selected=["A", "B"], slot=slot, occupied=[slot])
                    self.assertEqual(occupied["slot_status"], "confirm_overwrite")
                    self.assertFalse(occupied["edits"])
                    self.assertEqual(target.snapshot(), current)
                    plan = preview(scene, target, selected=["A", "B"], slot=slot)
                    self.assertEqual(set(plan["edits"]), {"A", "B"})
                    target.configure({"groups_state": plan["edits"]})
                    self.assertEqual(target.snapshot()["radio_record"], current["radio_record"])
                    out = target.perform_action("shutter_fire")
                    expected = ["a90ab101", f"a90abc{level:02x}", "a90bbcff", "a90cb101", "a90cbc1e"]
                    if did == "it32_wz":
                        expected.insert(2, "a90bb101")
                        expected = ["a950b300", *expected, "a950b200", "a950b402"]
                    self.assertEqual([f["payload"].hex() for f in out["tx_burst"]], [*expected, "d5190000"])

    def test_capacity_is_not_build_availability(self):
        families = (
            (catalog.X2T | catalog.MANUAL_BANKS.keys(), 3),
            (catalog.X3 | catalog.V100 | catalog.IT30 | catalog.MIXED_BANKS.keys(), 4),
            (catalog.XPRO_II, 5),
            (catalog.X3_PRO | catalog.IT32, 8),
        )
        known = set()
        for family, count in families:
            for did in sorted(family):
                with self.subTest(device=did):
                    known.add(did)
                    info = devices.load(did).DEVICE
                    switch = (
                        "preset" if did in catalog.X3 else "tx_gr_scroll" if did in catalog.IT30 | catalog.V100 else None
                    )
                    if switch:
                        off = feature_config.project(info, {switch: False})["capabilities"]
                        self.assertEqual(off["preset_capacity"], count)
                        self.assertEqual(slot_status(off, 1, ()), "disabled" if switch == "preset" else "available")
                    caps = feature_config.project(info, {switch: True} if switch else {})[
                        "capabilities"
                    ]
                    self.assertEqual(caps["preset_slots"], list(range(1, count + 1)))
                    for slot in (1, count):
                        self.assertEqual(slot_status(caps, slot, ()), "available")
                        self.assertEqual(slot_status(caps, slot, (slot,)), "confirm_overwrite")
                    for slot in (False, True, -1, 0, 1.0, "1", count + 1):
                        self.assertEqual(slot_status(caps, slot, ()), "out_of_range")
        for did in sorted(catalog.TX - known):
            with self.subTest(unverified=did):
                caps = feature_config.project(devices.load(did).DEVICE)["capabilities"]
                self.assertIn("B06", caps["unverified"])
                self.assertEqual(slot_status(caps, 1, ()), "client_only")

    def test_damaged_or_wrong_x3_record(self):
        source = self.four["source"]
        raw = bytes.fromhex(source["x3_record"])
        for broken in (
            raw[:-1],
            raw + b"\0",
            raw[:2] + b"\2" + raw[3:],
            raw[:4] + b"\0" + raw[5:],
            raw[:5] + b"\4" + raw[6:],
            raw[:8] + bytes([raw[8] ^ 1]) + raw[9:],
        ):
            with self.subTest(raw=broken[:9]), self.assertRaisesRegex(ValueError, "X3"):
                parse_sample(json.dumps(dict(source, x3_record=broken.hex())))
        for fields in ({"slot": 3}, {"device_id": "v100s"}, {"groups": {}}):
            with self.assertRaisesRegex(ValueError, "X3"):
                parse_sample(json.dumps({**source, **fields}))

    def test_valid_checksum_does_not_excuse_invalid_lighting(self):
        source = self.four["source"]
        for offset, value in (
            (8, 2),
            (9, 131),
            (10, 61),
            (12, 9),
            (13, 2),
            (38, 1),
            (62, 201),
            (63, 2),
            (64, 23),
            (73, 61),
        ):
            with self.subTest(offset=offset, value=value):
                raw = bytearray.fromhex(source["x3_record"])
                raw[offset] = value
                struct.pack_into("<H", raw, 6, binascii.crc_hqx(raw[8:], 0xFFFF))
                with self.assertRaises(ValueError):
                    parse_sample(json.dumps(dict(source, x3_record=raw.hex())))

    def test_invalid_samples_rejected_before_selecting_a_valid_row(self):
        source = self.eight["source"]
        for raw in ("{", "null", "[]"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_sample(raw)
        duplicated = json.dumps(source).replace('"A":', '"A": {"mode": "OFF"}, "A":', 1)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            parse_sample(duplicated)
        for slot in (0, -1, 9, True, 1.0, "1", None):
            with self.subTest(slot=slot), self.assertRaisesRegex(ValueError, "source slot"):
                parse_sample(json.dumps(dict(source, slot=slot)))
        for groups in ([], {}, None, {"ALL": {"mode": "OFF"}}, {"a": {}}, {"0": None}):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                parse_sample(json.dumps(dict(source, groups=groups)))
        invalid = [{}, {"mode": "UNKNOWN"}, {"mode": "M"}, {"mode": "OFF", "power_code": 0}]
        invalid += [
            {"mode": "M", "power_code": v} for v in (-1, 131, 253, 255, 256, True, "1", 1.0)
        ]
        invalid += [{"mode": "TTL", "ttl_comp": v} for v in (-3.1, 3.1, 0.15, False, None)]
        invalid += [{"mode": "M", "power_code": 1, "zoom": v} for v in (23, 201, False)]
        for bad in invalid:
            with self.subTest(row=bad), self.assertRaises(ValueError):
                parse_sample(
                    json.dumps(dict(source, groups={"A": source["groups"]["A"], "B": bad}))
                )


if __name__ == "__main__":
    unittest.main()
