"""Cross-family ownership and independent wire/calibration fixtures."""
import ast
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import check_feature_reuse as reuse
import hid_protocol
import native_ttl_rx as rx
import thumb_encoding
import ttl_meter as ttl
from families.hss_curve import low_end


class Ownership(unittest.TestCase):
    def test_repository(self):
        self.assertEqual(list(reuse.audit()), [])

    def test_local_import_and_unused_dependency(self):
        tree = ast.parse("def emit():\n    from . import dial_usb\n    import x3_meter as m\n    m.tcm(a)")
        self.assertIn("families.dial_usb", set(reuse.imports("families.board", tree)))
        self.assertEqual(list(reuse.check_calls({"x3_brand_ttl": tree})),
                         ["x3_brand_ttl must call x3_meter.saturate",
                          "x3_brand_ttl must call x3_meter.telemetry",
                          "x3_brand_ttl must call x3_meter.nikon_sync"])

    def test_both_nikon_emitters_require_shared_sync(self):
        for name in ("x3_brand_ttl", "x3pro_native_ttl"):
            with self.subTest(name=name):
                source = (ROOT / "keypatch" / (name + ".py")).read_text()
                tree = ast.parse(source.replace("meter.nikon_sync(", "private_sync("))
                self.assertEqual(list(reuse.check_calls({name: tree})),
                                 [f"{name} must call x3_meter.nikon_sync"])

    def test_real_consumer_cannot_keep_only_the_import(self):
        name = "families.hss_speedlite"
        source = (ROOT / "keypatch/families/hss_speedlite.py").read_text()
        tree = ast.parse(source.replace("low_end(word, count)", "private_curve(word, count)"))
        self.assertIn("families.hss_curve", set(reuse.imports(name, tree)))
        self.assertEqual(list(reuse.check_calls({name: tree})),
                         [f"{name} must call families.hss_curve.low_end"])

    def test_meter_consumer_cannot_keep_only_the_header(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in reuse.METER_USES:
                path = root / "devices" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                source = (ROOT / "devices" / name).read_text()
                if name == "v100s/gr_controls/metering.h":
                    source = source.replace("LF_TCM_SPEEDLITE", "/* LF_TCM_SPEEDLITE(val) */ private_level")
                path.write_text(source)
            self.assertEqual(list(reuse.check_meters(root)),
                             ["v100s/gr_controls/metering.h must use LF_TCM_SPEEDLITE"])

    def test_parallel_tcm_outside_registry(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / "devices/board/new.c"
            file.parent.mkdir(parents=True)
            file.write_text("int other(int v) { return ((192-v)*10+4)/8; }")
            trees = {"board": ast.parse("def tcm_level(v): return v")}
            errors = list(reuse.check_tcm_owners(root, trees))
            self.assertEqual(len(errors), 2)
            self.assertIn("board/new.c", errors[0])
            self.assertIn("board.tcm_level", errors[1])
            file.write_text("/* LF_THIRD(v) */ int other(int v) { return LF_E5_TENTHS(v); }")
            self.assertEqual(len(list(reuse.check_tcm_owners(root, {}))), 1)

    def test_renamed_conversion_and_unused_binding(self):
        with TemporaryDirectory() as tmp:
            trees = {"board": ast.parse("def project(v): return (10 * (0xC0 - v) + 4) >> 3")}
            self.assertIn("shared TCM projection", next(reuse.check_tcm_owners(Path(tmp), trees)))
        self.assertEqual(list(reuse.check_calls({"families.xpro_meter": ast.parse("import tcm")})),
                         ["families.xpro_meter must call tcm.bind_calibration"])

    def test_renamed_transaction_and_equivalent_projections(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            header = root / "devices/shared/tcm.h"
            header.parent.mkdir(parents=True)
            source = (ROOT / "devices/shared/tcm.h").read_text()
            header.write_text(source)
            clone = source[source.index("static inline void lf_tcm_frame"):source.index("static inline void lf_tcm_main")]
            board = root / "devices/board.hpp"
            for body in (clone.replace("lf_tcm_", "alt_").replace("phase", "stage"),
                         "return (10 * (192u - value) + 4) >> 3;",
                         "return (1206 - 10 * delta) / 12;",
                         "int table[] = {0,0,3,3,3,7,7,7,7,10};"):
                with self.subTest(body=body[:48]):
                    board.write_text("/* shared/tcm.h */\n" + body)
                    self.assertIn("board.hpp", next(reuse.check_tcm_owners(root, {})))
            board.unlink()
            for body in ("(960 - 5 * v + 2) // 4", "(1206 - delta * 10) // 12",
                         "bytes((0, 0, 3, 3, 3, 7, 7, 7, 7, 10))"):
                tree = ast.parse("def alias(v): return " + body)
                self.assertIn("shared TCM projection", next(reuse.check_tcm_owners(root, {"alias": tree})))

    def test_shortened_copy_in_unregistered_code_file(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "keypatch/devices"
            folder.mkdir(parents=True)
            copy = folder / "new_code.py"
            copy.write_text("def copied():\n    a()\n    b()\n    c()\n    d()\n")
            self.assertIn(("devices.new_code", copy), list(reuse.production(Path(tmp))))
            trees = {"devices.new_code": ast.parse(copy.read_text()),
                     "shared": ast.parse("def original():\n    'doc'\n    a()\n    b()\n    c()\n    d()")}
            self.assertIn("devices.new_code.copied", next(reuse.duplicates(trees)))

    def test_extra_copy_even_of_replay_helper(self):
        body = "def {}():\n    'doc'\n    a()\n    b()\n    c()\n    d()\n"
        trees = {name: ast.parse(body.format("new_uc")) for name in ("devices.ad600pro", "devices.ad200_v1")}
        self.assertEqual(list(reuse.duplicates(trees)), [])
        trees["other"] = ast.parse(body.format("clone").replace("'doc'", "'changed'"))
        self.assertIn("other.clone", next(reuse.duplicates(trees)))


class ReferenceCases(unittest.TestCase):
    def test_pong(self):
        for row in (ROOT / "tests/vectors/usb_pong.csv").read_text().splitlines():
            flag, header = row.split(",")
            packet = bytes.fromhex(header).ljust(64, b"\0")
            self.assertEqual(hid_protocol.pong(int(flag), 51), packet)
            self.assertTrue(hid_protocol.valid_header(packet))
            self.assertFalse(hid_protocol.valid_header(packet[:-1]))
            self.assertFalse(hid_protocol.valid_header(packet[:6] + b"\0" + packet[7:]))

    def test_b9_stages(self):
        for profiles, offsets in (
            (ttl.SPEEDLITE, dict(C=(112,112), N=(59,75), S=(17,17), O=(10,9), F=(11,2), L=(10,5))),
            (ttl.COMPACT, dict(C=(112,112), N=(58,68), S=(23,5), O=(7,3), F=(10,0), P=(17,6))),
            (ttl.TRIGGER, dict(C=(112,112), N=(58,68), S=(23,5), O=(10,3), F=(10,0), P=(17,6), L=(10,3))),
        ):
            for mount, pair in offsets.items():
                units = {"C": 8, "N": 12}.get(mount, 10)
                for high, zero in enumerate(pair):
                    for b9 in range(256):
                        raw = b9 ^ (128 if high and mount == "N" else 0)
                        expected = round(112 + (raw - zero) * 8 / units)
                        self.assertEqual(profiles[mount].effective(b9, high), max(0, min(255, expected)))

    def test_frames_and_menu(self):
        self.assertEqual(rx.group_plan(), (224, 185, 229))
        self.assertEqual(rx.group_plan(stock_first=True), (185, 224, 229))
        self.assertEqual(rx.group_plan(broadcast=True, stock_brand=1), (224, 185))
        self.assertEqual(rx.group_plan(broadcast=True, stock_brand=2), (224, 192, 185))
        self.assertEqual(tuple(ttl.THIRDS), (0, 0, 3, 3, 3, 7, 7, 7, 7, 10))
        self.assertEqual(ttl.menu_defaults("tx"), {"default_enabled": True, "initial": "standard"})
        self.assertEqual(ttl.menu_defaults("rx"), {"default_enabled": True, "initial": "enhanced"})
        for compiled in (False, True):
            for patched in (False, True):
                self.assertEqual(ttl.active_choice("auto", compiled, patched),
                                 "auto" if compiled and patched else "standard")

    def test_narrow_access_and_literal(self):
        for emit, stride, expected in ((thumb_encoding.ldrh, 2, "d18f"), (thumb_encoding.strh, 2, "d187"),
                                       (thumb_encoding.ldr, 4, "d16f"), (thumb_encoding.str_word, 4, "d167")):
            target = Mock()
            emit(target, 1, 2, 31 * stride)
            target.emit.assert_called_once_with(bytes.fromhex(expected))
            for bad in (-stride, 1, 32 * stride):
                with self.assertRaises(ValueError):
                    emit(target, 1, 2, bad)
        self.assertEqual(thumb_encoding.ldr_literal(3, 0x102, 0x500), b"\xff\x4b")
        for bad in (0x100, 0x105, 0x504):
            with self.assertRaises(AssertionError):
                thumb_encoding.ldr_literal(3, 0x102, bad)

    def test_timer_and_bl_boundaries(self):
        self.assertEqual(low_end(0xAB19, 1), [0xAB18])
        self.assertEqual(low_end(0xAB19, 1, strategy="absolute"), [0xAB19])
        self.assertEqual(low_end(0xAB13, 2, floor=18, strategy="anchored"), [0xAB12, 0xAB12])
        addr = 0x08000000
        for offset in (-0x400000, -2, 0, 0x3FFFFE):
            target = addr + 4 + offset
            code = thumb_encoding.bl(addr, target)
            self.assertEqual(thumb_encoding.decode_bl(code, addr, addr), target)
            self.assertIsNone(thumb_encoding.decode_bl(code[:-1], addr, addr))


if __name__ == "__main__":
    unittest.main()
