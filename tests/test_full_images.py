"""Synthetic checks for directory safety, linked editions and in-memory pairing."""
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from zlib import crc32

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from firmware.pairing_plan import plan
from flasher import local_patch, online, pairing
from flasher.firmware_probe import inspect_firmware, pack_g3_v2_container
from full_release import component, directory


class FullImages(unittest.TestCase):
    def test_safe_studio_directories(self):
        base = dict(category="引闪器", family="X2T", mount="C", name="X2T-C",
                    generation="G3", version="V1.4")
        names = {directory(dict(base, board=b, container=v2)) for b, v2 in (("候选 1", False), ("候选 2", False), ("", True))}
        self.assertEqual(len(names), 3)
        self.assertTrue(all(n.startswith("引闪器/X2T/") and n.endswith("V1.4") for n in names))
        self.assertEqual(component("AD600/AD600B"), "AD600／AD600B")
        for bad in ("..", "NUL", "PRN.txt"):
            with self.assertRaises(ValueError):
                component(bad)

    def test_selection_uses_protocol_base_and_numbered_candidates(self):
        import subprocess
        from firmware import build
        from full_release import menu_paths, readme
        root = Path(__file__).resolve().parents[1]
        build.configure(root)
        sys.path.insert(0, str(root / "studio"))
        import guide
        paths = menu_paths(guide.models())
        self.assertEqual(set(paths), set(build.registry()))
        record = json.loads((root / "scripts/firmware/release.json").read_bytes())["targets"]
        self.assertEqual(paths, {did: item["directory"] for did, item in record.items()})
        self.assertEqual(len(set(paths.values())), len(paths))
        self.assertEqual({d for d in paths if d.startswith("v1mid")}, {"v1mid" + m for m in "cnsfo"})
        doc = dict(version="2027.1.1", count=len(paths), commit="b" * 40, targets=list(guide.models().values()))
        self.assertNotRegex(readme(doc).decode(), "贴纸|Z0[12]|板号")
        for target in ("ad200", "ad200a", "x2tc_v1", "x2tc_z01", "x2ts", "x2ts_v1"):
            self.assertRegex(paths[target], "候选 [12]")
            self.assertNotRegex(paths[target], "贴纸|Z0[12]|板号")
            text = subprocess.check_output([sys.executable, "keypatch/keypatch.py", "info", "--device", target],
                                           cwd=root, encoding="utf8")
            for phrase in ("候选 1", "候选 2", "同基版", "恢复原固件"):
                self.assertIn(phrase, text)
            self.assertNotIn("贴纸", text)
        self.assertIn("G3 V2.0", paths["x2tc"])
        self.assertNotIn("Z02", paths["x2tc"])
        self.assertNotIn("候选", paths["x2tn_z01"])

    @staticmethod
    def synthetic(key):
        body = bytearray(struct.pack("<II", 0x20004000, 0x08004101) + bytes(2040))
        values = pairing.fields(key)
        for i, (name, value) in enumerate(values.items(), 1):
            if name not in pairing.PANEL_FIELDS:
                body[i * 32:i * 32 + len(value)] = value
        struct.pack_into("<I", body, len(body) - 4, crc32(body[:1024]))
        # Segment images can reuse a slot inside the CRC boundary.
        # AVR controls live after that boundary. Neither is in the original panel CRC.
        for pos, name in ((800, "link"), (1600, "avr_link")):
            body[pos:pos + len(values[name])] = values[name]
        return inspect_firmware(pack_g3_v2_container(body, "Test.bin"), filename="Test.bin")

    def test_all_fields_footer_and_container(self):
        public = self.synthetic(pairing.PUBLIC)
        recipe = plan(public, self.synthetic(pairing.PROBE), 1024)
        self.assertEqual({kind for _, kind in recipe["sites"]}, set(pairing.fields(pairing.PUBLIC)))
        for key in ("D789", "A17C", "B5E1", "94de"):
            fw = pairing.personalize(public, recipe, key)
            self.assertEqual(fw.raw_bytes, self.synthetic(int(key, 16)).raw_bytes)
            self.assertTrue(fw.g3_is_v2_container)
        for bad in ("", "123", "0000", "fFfF", "C368", "62!!", None):
            with self.assertRaises(ValueError):
                pairing.personalize(public, recipe, bad)
        for update in (dict(source="0" * 64), dict(test_sha256="0" * 64),
                       dict(sites=[[-1, "sync"]]), dict(crc=[6, 5]), dict(crc=[1608, 1024]),
                       dict(sites=[[32, "unknown"]])):
            with self.assertRaises(ValueError):
                pairing.personalize(public, dict(recipe, **update), "B5E1")

    def test_x1t_panel_footer_sizes(self):
        def panel(key, size):
            body = bytearray(self.synthetic(key).payload)
            body[-size:-size + 6] = b"X1M2" + bytes((1, 254))
            body[-size + 6:-size + 10] = body[-4:]
            body[-4:] = bytes(4)
            return inspect_firmware(pack_g3_v2_container(body, "Test.bin"), filename="Test.bin")

        for size in (96, 112):
            public = panel(pairing.PUBLIC, size)
            recipe = plan(public, panel(pairing.PROBE, size), 1024)
            self.assertEqual(recipe["crc"], [len(public.payload) - size + 6, 1024])
            self.assertEqual(pairing.personalize(public, recipe, "A17C").raw_bytes, panel(0xA17C, size).raw_bytes)

    def test_relay_link_overlaps_an_unrelated_footer_offset(self):
        def relay(key):
            raw = bytearray(struct.pack("<II", 0x20004000, 0x08004101) + bytes(2040))
            raw[-92:-76] = pairing.fields(key)["link"]
            return inspect_firmware(bytes(raw), filename="relay.bin")

        public = relay(pairing.PUBLIC)
        recipe = plan(public, relay(pairing.PROBE), 1024)
        self.assertNotIn("crc", recipe)
        actual = pairing.personalize(public, recipe, "B5E1")
        self.assertEqual(actual.raw_bytes, relay(0xB5E1).raw_bytes)

    def test_client_keeps_public_bytes_and_rejects_cross_mount_link(self):
        ref = local_patch.X3_PRO_SOURCES["x3pros"]
        main = struct.pack("<II", 0x20004000, 0x08004101) + bytes(ref.size - 8)
        linked = main[:-1] + b"\x01"
        url = "https://example.org/fw.bin"
        row = dict(id="x3pros", model=ref.model, mount="S", generation="G3", input_version=ref.version,
                   input_sha256=ref.digest, filename="fw.bin", sha256=local_patch.sha(main), size=len(main),
                   url=url, linked=dict(size=len(linked), sha256=local_patch.sha(linked),
                                        filename="fw_LumaSync.bin", url=url + "?linked"))
        doc = dict(schema=1, count=1, targets=[row], version="test")
        source = "https://example.org/archive-v1.json"
        data = {source: json.dumps(doc).encode(), url: main, url + "?linked": linked}
        with tempfile.TemporaryDirectory() as folder:
            client = online.OnlineFirmware(folder, fetch=lambda path, limit: data[path])
            catalog = client.catalog(source)
            for panel, expected in ((True, linked), (False, main)):
                item = row["linked"] if panel else row
                fw = client.load(catalog["source"], row["id"], item["sha256"], panel=panel)
                self.assertEqual(fw.raw_bytes, expected)
            with self.assertRaises(ValueError):
                client.load(catalog["source"], row["id"], row["sha256"], panel=True)
        for update in (dict(mount="N"), dict(id="x3pron"), dict(input_sha256="0" * 64)):
            invalid = copy.deepcopy(doc)
            invalid["targets"][0].update(update)
            with self.assertRaises(ValueError):
                online._parse(json.dumps(invalid).encode())
        doc["profile"] = "author-default"
        row["pairing_plan"] = {"source": row["sha256"]}
        row["linked"]["pairing_plan"] = {"source": row["linked"]["sha256"]}
        online._parse(json.dumps(doc).encode())
        for key in ("ordinary", "linked"):
            invalid = copy.deepcopy(doc)
            selected = invalid["targets"][0]
            if key == "linked":
                selected = selected["linked"]
            del selected["pairing_plan"]
            with self.assertRaisesRegex(ValueError, "配对记录"):
                online._parse(json.dumps(invalid).encode())
