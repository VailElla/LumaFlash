"""Compare Studio/CLI/Android outputs using a local, hash-pinned set of images.

Usage: python scripts/check_feature_builds.py <root-containing-devices> [--json | --report]
No discovery, download, flash, real pairing or permanent image export.
"""
from __future__ import annotations

from collections import Counter
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
KEY = 0xD789  # public selftest fixture


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def run(inputs, scratch, phone=None):
    if phone:
        sys.path.insert(0, str(phone))
        import mobile_studio_api as mobile
        rows = {r["id"]: r for r in json.loads(mobile.list_devices_json())}
    else:
        sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT)]
        import keypatch as cli
        from studio import server
        rows = {r["id"]: r for r in server._device_rows()}
    import antireplay
    import common
    import devices
    import feature_config
    assert set(rows) == set(devices.DEVICE_IDS)
    assert Path(devices.__file__).resolve().is_relative_to((phone or ROOT / "keypatch").resolve())
    output = {}
    for did in devices.DEVICE_IDS:
        mod = devices.load(did)
        info = mod.DEVICE
        raw = (inputs / info["image"]).read_bytes()
        assert sha(raw) == info["sha256"], did
        defaults = common.normalize_options(rows[did])
        cases = {"new": ({}, None)}
        if "led_mgr" in defaults:
            assert defaults["led_mgr"] is did.startswith("x3pro"), did
            cases["standalone_lights"] = ({"led_mgr": True}, None)
            if any("program" in opt.get("lighting_features", ()) for opt in info["options"]):
                cases["import_program"] = ({"led_prog": True}, None)
                cases["import_suite_off"] = ({"led_mgr": False, "led_prog": True}, None)
        if "unlock_8192" in defaults:
            cases["retained_minimum"] = ({"unlock_1024": False, "unlock_8192": True}, None)
        if "led_flash_mode" in defaults:
            assert defaults["led_flash_mode"] is True, did
        if "tx_id" in defaults:
            cases["keep_tx"] = ({"tx_id": "2"}, "stock")
            cases["inactive_tx"] = ({"anti_replay": False, "tx_id": "2"}, None)
        if any(s["id"] == "min_power" and "256" in common._enum_choices(s)
               for s in rows[did].get("options", [])):
            cases["explicit_256"] = ({}, "256")
        # Check the non-default firmware paths too. Select axes from the
        # original device schema, independently of the catalog under test.
        for key in ("native_ttl", "tx_gr_scroll", "preset", "touch_ui", "key_menu14"):
            if key in defaults:
                cases["without_" + key] = ({key: False}, None)
        if "native_ttl" in defaults:
            for layout in ("touch_ui", "tx_gr_scroll"):
                if layout in defaults:
                    cases["without_ttl_and_" + layout] = ({"native_ttl": False, layout: False}, None)
        if did == "x3pros":
            cases["legacy_id"] = ({"mode": "id99"}, None)
            cases["legacy_id_no_ttl"] = ({"mode": "id99", "id99_ttl": False}, None)
            cases["legacy_id_no_native"] = ({"mode": "id99", "native_ttl": False}, None)
            cases["key_button_no_legacy"] = ({"mode": "keybtn", "id99_ttl": False}, None)

            for mode in ("keybtn", "id99"):
                for touch in (True, False):
                    for enabled in (True, False):
                        cases[f"{mode}_touch{int(touch)}_ttl{int(enabled)}"] = (
                            {"mode": mode, "touch_ui": touch, "native_ttl": enabled}, None)
                cases[mode + "_conflict"] = ({"mode": mode, "id99_ttl": False, "native_ttl": True}, None)

        def preview(request):
            if phone:
                return json.loads(mobile.preview_options_json(did, json.dumps(request)))
            return feature_config.preview_request(info, request)

        for case, (current, minimum) in cases.items():
            if phone:
                change = json.loads(mobile.map_unified_power_json(did, minimum))
            else:
                change = rows[did]["power"]["min_power"][minimum]["patch"] if minimum else {}
            options = common.normalize_options(info, {**current, **change})
            draft = preview({"current": current, "edits": change})
            result = preview({"profile": draft["profile"]})
            assert options == draft["after"] == result["after"], (did, case)
            assert result["saved"] == draft["saved"] and result["states"] == draft["states"]
            assert "led_prog" not in result["saved"]
            if case == "new":
                assert not result["saved"] and result["capabilities"] == rows[did]["capabilities"]
            if case in ("standalone_lights", "import_program"):
                assert options == {**defaults, "led_mgr": True}, did
            if case == "import_suite_off":
                assert options == {**defaults, "led_mgr": False} and result["saved"] == {"led_mgr": False}
            if case == "inactive_tx":
                assert result["states"]["tx_id"]["effective"] is None and result["saved"]["tx_id"] == "2"
            if case == "retained_minimum":
                assert result["saved"]["unlock_1024"] is False and result["states"]["unlock_1024"]["effective"]
            if case == "keep_tx":
                assert options["tx_id"] == "2", did
            elif case == "explicit_256":
                assert options["min_power"] == "256", did
            if phone:
                generated = mobile.generate_firmware(did, raw, KEY, options_json=json.dumps(result["saved"]))
                assert generated["ok"], (did, case, generated.get("error"))
                name, data = generated["filename"], generated["bytes"]
                assert len(data) == generated["size"] and sha(data) == generated["sha256"]
                assert options == generated["applied_options"]
            else:
                data, _, norm = server._apply_patch(mod, raw, KEY, result["saved"], "")
                name = common.format_output_names(info, KEY, norm, antireplay.classify_ar_secret("")["fingerprint"])[0]
                assert options == norm
                # Exercise the real CLI input lookup and digest check. Keep all writes in scratch.
                with patch.dict(os.environ, {"GODOX_DATA_DIR": str(inputs)}):
                    ok, dst = cli._patch_one(did, f"{KEY:04X}", str(scratch), False, quiet=True,
                                             options=feature_config.import_options(info, result["profile"]))
                assert ok and Path(dst).name == name and Path(dst).read_bytes() == data, (did, case)
                Path(dst).unlink()
            if not phone and (case in ("new", "without_touch_ui", "without_tx_gr_scroll")
                              or "native_ttl" in current or "id99_ttl" in current):
                with common.local_input_dir(str(inputs)):
                    checks = list(mod.verify(data, KEY, options=options))
                failed = [why for passed, why in checks if not passed]
                assert checks and not failed, (did, case, failed[:2])
            for role, menu in result["capabilities"]["ttl_menu"].items():
                enabled = not menu["selectable"] or options["native_ttl"]
                assert enabled == menu["enabled"] == result["capabilities"]["linear_" + role], (did, case)
                assert menu["initial"] == ("standard" if role == "tx" else "enhanced")
            if did == "x3pros":
                import x3pro_native_ttl
                actual = x3pro_native_ttl.detect_native_ttl(data, base=info["base"])
                expected = options["native_ttl"]
                caps = result["capabilities"]
                assert actual == expected == caps["linear_tx"] == caps["ttl_menu"]["tx"]["enabled"], (did, case)
            profile_hash = sha(json.dumps(result, sort_keys=True).encode())
            output[did + "/" + case] = [sha(data), len(data), name, options, profile_hash]
    return output


def main():
    if not __debug__:
        raise SystemExit("Enable Python assertions for verification")
    with TemporaryDirectory(prefix="feature-builds-") as temp:
        tmp = Path(temp)
        os.environ["GODOX_DATA_DIR"] = os.environ["OPENFLASH_DATA_DIR"] = temp
        os.environ.pop("OPENFLASH_ACTIVE_CONTENT", None)
        os.environ.pop("GODOX_AR_SECRET", None)
        if len(sys.argv) == 4 and sys.argv[1] == "--mobile":
            with redirect_stdout(io.StringIO()):
                result = run(Path(sys.argv[2]), tmp, Path(sys.argv[3]))
            print(json.dumps(result))
            return
        if len(sys.argv) != 2 and not (len(sys.argv) == 3 and sys.argv[2] in ("--json", "--report")):
            raise SystemExit(__doc__)
        inputs = Path(sys.argv[1]).resolve()
        os.environ["LUMAFLASH_BASELINES"] = str(inputs / "baselines")
        sys.path.insert(0, str(ROOT))
        from scripts import sync_android_python as sync
        bundle = tmp / "python"
        bundle.mkdir()
        shutil.copy2(sync.DST / "mobile_studio_api.py", bundle)
        with patch.object(sync, "DST", bundle), redirect_stdout(io.StringIO()):
            sync.sync()
        with redirect_stdout(io.StringIO()):
            desktop = run(inputs, tmp)
        phone = json.loads(subprocess.check_output([
            sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()),
            "--mobile", str(inputs), str(bundle)], cwd=temp))
        different = sorted(k for k in desktop.keys() | phone.keys() if desktop.get(k) != phone.get(k))
        assert not different, different
        counts = dict(Counter(k.split("/")[1] for k in desktop))
        if "--report" in sys.argv:
            defaults = {k.removesuffix("/new"): v[0] for k, v in desktop.items() if k.endswith("/new")}
            print(json.dumps({"counts": counts, "defaults": defaults}, sort_keys=True))
        elif "--json" in sys.argv:
            print(json.dumps(counts, sort_keys=True))
        else:
            print("Matching Studio, CLI and Android builds:", counts)


if __name__ == "__main__":
    main()
