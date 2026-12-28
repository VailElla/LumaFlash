#!/usr/bin/env python3
"""Offline three-client migration replay. Never creates bridge publication evidence."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INDEX = "https://api.github.com/repos/VailElla/LumaFlash/releases?per_page=30"
DOWNLOAD = "https://github.com/VailElla/LumaFlash/releases/download/"
MANIFEST = "LumaFlash-updates.json"
TARGETS = {"Windows-x64": ".exe", "macOS-arm64": ".zip", "Android": ".apk"}


def read(path, size=2 * 1024 * 1024):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= size:
        raise ValueError(f"Invalid local replay input: {path.name}")
    data = path.read_bytes()
    if not 0 < len(data) <= size:
        raise ValueError("Input size changed")
    return data


def edition(archive, release, version):
    verified = release.verify(read(archive / MANIFEST, release.MANIFEST_LIMIT), version)
    for platform in TARGETS:
        asset = verified[platform]
        data = read(archive / asset.name, asset.size)
        if len(data) != asset.size or hashlib.sha256(data).hexdigest() != asset.sha256:
            raise ValueError(f"Historical asset differs from signed manifest: {asset.name}")
    return {p: {"bytes": verified[p].size, "sha256": verified[p].sha256} for p in TARGETS}


def apk_identity(sdk_tools, path):
    aapt = sdk_tools / "aapt"
    signer = sdk_tools / "apksigner"
    import re
    package = subprocess.run([aapt, "dump", "badging", path], text=True, capture_output=True, check=True, timeout=30)
    parsed = re.match(r"package: name='([^']+)' versionCode='([0-9]+)' versionName='([^']+)'", package.stdout)
    if parsed is None or parsed[1] != "io.github.vailella.lumaflash.flasher":
        raise ValueError("Unexpected Android application ID")
    pkg, code, version = parsed.groups()
    public = subprocess.run([signer, "verify", "--print-certs-pem", path], text=True, capture_output=True, check=True, timeout=30)
    cert, = re.findall(r"-----BEGIN CERTIFICATE-----[\s\S]+?-----END CERTIFICATE-----", public.stdout)
    return {"package": pkg, "code": int(code), "version": version, "certificate": cert + "\n"}


def prepare(args):
    sys.path.insert(0, str(ROOT))
    from flasher import app_release as release
    from scripts.preview_unified_release import Fixture
    from scripts.stage_unified_release import published_asset

    old, replacement, unified = args.versions
    if not release.version_key(old) < release.version_key(replacement) < release.version_key(unified):
        raise ValueError("Rehearsed releases must advance in order")
    first_page = json.loads(read(args.index))
    if not isinstance(first_page, list) or len(first_page) > 30:
        raise ValueError("Expected the public first page read by these app builds")
    signed_archives = dict(zip(args.versions, (args.old_assets, args.historical_bridge_proxy, args.unified_assets)))
    by_version = {version: edition(folder, release, version) for version, folder in signed_archives.items()}
    proxy_tag = "apps-" + replacement
    proxy_row, = [row for row in first_page if row.get("tag_name") == proxy_tag and row["draft"] is False
                  and row["prerelease"] is False and row.get("published_at")]
    ceiling = datetime.datetime.fromisoformat(proxy_row["published_at"])
    first_hop = [row for row in first_page if row.get("published_at") and
                 datetime.datetime.fromisoformat(row["published_at"]) <= ceiling]
    candidate = Fixture(args.unified_assets)
    if candidate.document["version"] != unified:
        raise ValueError("Unified historical bundle version disagrees")
    unified_only = json.loads(candidate.index)
    second_hop = unified_only + [proxy_row]
    identity = {}
    for version, folder in signed_archives.items():
        row = apk_identity(args.android_build_tools, folder / f"LumaFlash-{version}-Android.apk")
        if row["version"] != version:
            raise ValueError("Android APK version does not agree with signed manifest")
        identity[version] = row
    if len({row["certificate"] for row in identity.values()}) != 1 or len({row["package"] for row in identity.values()}) != 1:
        raise ValueError("APK app identity changed between archived packages")
    if [identity[v]["code"] for v in args.versions] != sorted({row["code"] for row in identity.values()}):
        raise ValueError("APK version codes do not increase")
    historical_manual = {}
    for version, folder in signed_archives.items():
        name = f"LumaFlash-{version}-macOS-arm64.dmg"
        rows = [row for row in first_page if row.get("tag_name") == "apps-" + version
                and row.get("draft") is False and row.get("prerelease") is False and row.get("published_at")]
        if len(rows) == 1 and (folder / name).is_file():
            historical_manual[version] = {"status": "published-bytes-verified", **published_asset(rows[0], name, folder / name)}
        else:
            historical_manual[version] = {"status": "not-verified", "name": name}
    args.output.mkdir()
    for name, value in (("historical-first-hop", first_hop), ("fixture-unified-only", unified_only), ("fixture-unified", second_hop)):
        (args.output / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
    for version, row in identity.items():
        (args.output / (version + ".pem")).write_text(row["certificate"], encoding="ascii")
        row["certificate"] = hashlib.sha256(row["certificate"].encode()).hexdigest()
    report = {"schema": "lumaflash-historical-bridge-replay-2", "published_bridge_verified": False,
              "signed_historical_automatic_assets": by_version, "historical_mac_manual_dmg": historical_manual,
              "android_signed_app_identity": identity,
              "legacy_proxy_tag": proxy_tag, "proxy_source": proxy_row.get("target_commitish"),
              "synthetic_unified_tag": "release-" + unified, "first_hop_captured_rows": len(first_hop),
              "missing": ["signed bridge build from candidate source", "actual newer signed unified release",
                          "future bridge manual installer availability and OS installer replay",
                          "native application launch"]}
    (args.output / "observed.json").write_text(json.dumps(report, sort_keys=True, indent=2), encoding="utf-8")
    print(json.dumps(report, sort_keys=True))


def desktop(args):
    sys.path.insert(0, str(args.source))
    from flasher import app_payload, app_release, app_updates

    expected_source = (args.source / "flasher" / "app_release.py").resolve()
    if Path(app_release.__file__).resolve() != expected_source:
        raise RuntimeError("Different updater source loaded")
    index = read(args.index)
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.mkdir()
    result = []
    for platform in ("Windows-x64", "macOS-arm64"):
        cache = args.output / platform
        requests = []
        name = f"LumaFlash-{args.expected_version}-{platform}{TARGETS[platform]}"
        mapping = {DOWNLOAD + args.tag + "/" + leaf: args.assets / leaf for leaf in (MANIFEST, name)}

        def fetch(url, limit):
            requests.append(url)
            if url == INDEX:
                return index
            if args.expect_no_candidate or url not in mapping:
                raise RuntimeError(f"Unexpected offline update path: {url}")
            data = read(mapping[url], limit)
            if args.corrupt and url.endswith("/" + name):
                return data[:-1] + bytes([data[-1] ^ 1])
            return data

        client = app_updates.Updates(cache, platform, args.current, "0" * 64)
        with patch.object(app_release, "get", side_effect=fetch), patch.object(app_updates, "_launch", side_effect=RuntimeError("no launch")):
            if args.corrupt:
                try:
                    client._download()
                except ValueError:
                    if len(requests) != 3 or cache.exists() and any(cache.iterdir()):
                        raise ValueError("Rejected asset affected cache") from None
                    result.append({"target": platform, "rejected_changed_payload": True})
                    continue
                raise ValueError("Altered bytes passed existing client verifier")
            asset = client._download()
            if args.expect_no_candidate:
                if asset is not None or requests != [INDEX]:
                    raise ValueError("Original client accepted a unified-only tag")
                result.append({"target": platform, "unified_only_rejected_by_legacy": True})
                continue
            if asset is None or asset.version != args.expected_version or requests != [INDEX, *mapping]:
                raise ValueError(f"Wrong candidate or update paths: {platform}")
            app_payload.load(cache, asset)
            result.append({"target": platform, "next": asset.version, "size": asset.size,
                           "sha256": asset.sha256, "tag": args.tag, "requests": len(requests)})
    print(json.dumps({"mode": "source-replay-no-launch", "published_bridge_verified": False, "rows": result}, sort_keys=True))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    stage = sub.add_parser("prepare")
    stage.add_argument("--versions", required=True, nargs=3)
    for name in ("index", "old-assets", "historical-bridge-proxy", "unified-assets", "android-build-tools", "output"):
        stage.add_argument("--" + name, required=True, type=Path)
    tgt = sub.add_parser("desktop")
    for name in ("source", "index", "assets", "output"):
        tgt.add_argument("--" + name, required=True, type=Path)
    for name in ("current", "expected-version", "tag"):
        tgt.add_argument("--" + name, required=True)
    opts = tgt.add_mutually_exclusive_group()
    opts.add_argument("--expect-no-candidate", action="store_true")
    opts.add_argument("--corrupt", action="store_true")
    args = cli.parse_args()
    (prepare if args.command == "prepare" else desktop)(args)


if __name__ == "__main__":
    main()
