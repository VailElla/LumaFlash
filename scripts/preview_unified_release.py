"""An offline transport for release-info. It never opens HTTP, an app or USB."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import tempfile

from flasher import app_release, library_updates, online
from flasher import release_contract as contract


class Fixture:
    def __init__(self, root: Path):
        if root.is_symlink() or not root.is_dir():
            raise ValueError("Invalid release fixture directory")
        self.root = root
        raw = self._read(contract.DESCRIPTOR, 128 * 1024)
        doc = json.loads(raw, object_pairs_hook=contract.pairs)
        if (not isinstance(doc, dict) or doc.keys() != {"schema", "tag", "version", "source", "assets"}
                or doc["schema"] != contract.SCHEMA or (not isinstance(doc["source"], str) or not re.fullmatch(r"[a-f0-9]{40}", doc["source"]))
                or not isinstance(doc["version"], str) or doc["tag"] != contract.PREFIX + doc["version"]
                or doc["version"] != contract.normalized(doc["version"])
                or not isinstance(doc["assets"], dict) or len(doc["assets"]) > 126):
            raise ValueError("Invalid release fixture descriptor")
        names = {p.name for p in root.iterdir()}
        for file in root.iterdir():
            if file.is_symlink() or not file.is_file() or not contract.NAME.fullmatch(file.name):
                raise ValueError("Invalid fixture file")
        if len({n.casefold() for n in names}) != len(names) or names != doc["assets"].keys() | {
                contract.DESCRIPTOR, "SHA256SUMS"}:
            raise ValueError("Incomplete or ambiguous fixture")
        for name, row in doc["assets"].items():
            if (not isinstance(row, dict) or row.keys() != {"section", "size", "sha256"}
                    or type(row["size"]) is not int or row["size"] <= 0
                    or not isinstance(row["sha256"], str) or not contract.SHA.fullmatch(row["sha256"])):
                raise ValueError(f"Invalid fixture entry: {name}")
        self.document = doc
        self.prefix = f"{contract.DOWNLOAD}{doc['tag']}/"
        self.index = json.dumps([{"tag_name": doc["tag"], "draft": False, "prerelease": False,
                                  "assets": [{"name": n} for n in sorted(names)]}]).encode()
        if contract.official_firmware(self.index) is None:
            raise ValueError("No eligible staged release")
        self.requests = []

    def _read(self, name, limit):
        if not contract.NAME.fullmatch(name):
            raise ValueError("Invalid fixture asset name")
        file = self.root / name
        if file.is_symlink() or not file.is_file():
            raise ValueError(f"Missing fixture asset: {name}")
        with file.open("rb") as stream:
            data = stream.read(limit + 1)
        if not 0 < len(data) <= limit:
            raise ValueError(f"Missing or oversized fixture asset: {name}")
        return data

    def fetch(self, url, limit):
        self.requests.append(url)
        if url == contract.INDEX:
            return self.index
        if not url.startswith(self.prefix):
            raise ValueError("Release fixture has no network transport")
        name = url.removeprefix(self.prefix)
        if name in (contract.DESCRIPTOR, "SHA256SUMS"):
            return self._read(name, limit)
        row = self.document["assets"].get(name)
        if row is None:
            raise ValueError(f"Missing staged asset: {name}")
        raw = self._read(name, limit)
        if len(raw) != row["size"] or hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError(f"Staged asset differs from its descriptor: {name}")
        return raw


def info(root, *, device=None, lane="full", old_index=None, current="2000.1.1", bridge_tag=None):
    fixture = Fixture(root)
    contract.version_key(current)
    selected = contract.official_firmware(fixture.index)
    report = {"ok": True, "mode": "fixture-only", "tag": selected.tag,
              "version": selected.version, "source": fixture.document["source"]}
    if lane in {"full", "patch"}:
        with tempfile.TemporaryDirectory(prefix="release-info-", dir=root.parent) as folder:
            fw = online.OnlineFirmware(folder, fixture.fetch, release_listing=lambda: fixture.index)
            result = fw.patch_catalog() if lane == "patch" else fw.catalog(online.DEFAULT_SOURCE)
        rows = [row for row in result["targets"] if device is None or row["id"] == device]
        if not rows:
            raise ValueError("Target not in release")
        report.update(firmware_version=result["version"], targets=len(result["targets"]),
                      selected=rows[0] if device else None)
    elif lane == "app":
        raw = fixture.fetch(selected.url(contract.APP_MANIFEST), app_release.MANIFEST_LIMIT)
        applications = app_release.verify(raw, selected.version)
        report["application_targets"] = sorted(applications)
    elif lane == "library":
        raw = fixture.fetch(selected.url(contract.LIBRARY_MANIFEST), app_release.MANIFEST_LIMIT)
        meta = library_updates.verify(raw, contract.firmware_version(selected.version))
        report.update(library_version=meta["version"], delta_bases=len(meta["deltas"]))
    else:
        raise ValueError("Invalid release section")
    if old_index is not None:
        if old_index.is_symlink() or not old_index.is_file() or old_index.stat().st_size > 2 * 1024 * 1024:
            raise ValueError("Invalid legacy release index")
        bridge = contract.legacy_bootstrap(old_index.read_bytes(), current)
        report["old_client_app_tag"] = bridge.tag if bridge else None
        # A real signed historical app is not automatically a bridge. The
        # rehearsal operator may identify an independently verified one.
        report["old_client_needs_manual_bridge"] = bridge is None or bridge.tag != bridge_tag
    report["published"] = False
    return report
