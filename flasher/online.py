"""Download schema-1 LumaFlash releases into a private, content-addressed cache."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import ssl
import tempfile
import urllib.error
import urllib.request
import zipfile
from http.client import HTTPException, IncompleteRead, RemoteDisconnected
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlsplit

from .firmware_probe import inspect_firmware
from . import local_patch, pairing, release_contract as contract, v100_catalog

RETIRED_SOURCE = "https://raw.githubusercontent.com/VailElla/LumaFlash/firmware/manifest.json"
PINNED = contract.Release(contract.PREFIX + contract.FIRST_UNIFIED, contract.FIRST_UNIFIED,
                          frozenset({contract.FULL_MANIFEST, contract.PATCH_MANIFEST}))
DEFAULT_SOURCE = PINNED.url(contract.FULL_MANIFEST)
MIB = 1024 * 1024


def _https(url):
    if not isinstance(url, str) or len(url) > 4096:
        raise ValueError("固件源地址无效")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise ValueError("请使用 HTTPS 固件源")
    return url


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, _https(newurl))


def download(url, limit):
    url = _https(url)
    # A release redirect can close during TLS setup. Restart only the GET,
    # never a device operation, and never reuse a partial response.
    interrupted = (ssl.SSLEOFError, ConnectionResetError, RemoteDisconnected, IncompleteRead)
    for attempt in range(3):
        try:
            with urllib.request.build_opener(_Redirect()).open(url, timeout=15) as stream:
                # HTTPResponse.read(n) can return a short body without raising.
                # Save the parsed length before read() mutates it. Chunked and
                # close-delimited responses have no declared length.
                expected = stream.length
                if stream.status != 200 or (expected is not None and expected > limit):
                    raise ValueError("固件源响应异常或文件超限")
                data = stream.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("固件源响应异常或文件超限")
                if expected is not None and len(data) < expected:
                    raise IncompleteRead(data, expected - len(data))
                return data
        except (OSError, HTTPException) as exc:
            cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            if attempt == 2 or not isinstance(cause, interrupted):
                raise


def _save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _linked(row):
    source = local_patch.X3_PRO_SOURCES.get(row["id"])
    linked = row.get("linked")
    if (not source or not isinstance(linked, dict) or "patch" in row or "lumasync" in row
            or row.get("mount") != source.mount or row.get("model") != source.model
            or row.get("input_version") != source.version or row.get("input_sha256") != source.digest
            or row.get("generation") != "G3" or row.get("size") != source.size
            or linked.get("size") != source.size or linked.get("sha256") == row["sha256"]
            or not re.fullmatch("[a-f0-9]{64}", linked.get("sha256", ""))
            or linked.get("filename") != row["filename"][:-4] + "_LumaSync.bin"
            or not row["filename"].endswith(".bin") or _https(linked.get("url")) == row.get("url")):
        raise ValueError("联动版与型号或卡口不符。")
    return {**row, **{k: linked[k] for k in ("filename", "size", "sha256", "url")},
            "path": linked.get("path"), "pairing_plan": linked.get("pairing_plan")}


def _parse(data):
    doc = json.loads(data.decode("utf-8"))
    if not isinstance(doc, dict) or doc.get("distribution") not in (None, local_patch.DISTRIBUTION):
        raise ValueError("未知固件发布格式")
    patches = doc.get("distribution") == local_patch.DISTRIBUTION
    rows = doc["targets"]
    if (type(doc["schema"]) is not int or doc["schema"] != 1
            or not isinstance(rows, list) or not 1 <= len(rows) <= 256
            or type(doc["count"]) is not int or doc["count"] != len(rows)
            or not isinstance(doc["version"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,55}", doc["version"])
            or ".." in doc["version"] or doc["version"].endswith(".")):
        raise ValueError("发布清单格式错误")
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or ("patch" in row) != patches:
            raise ValueError("变更包清单不完整")
        if (not isinstance(row["id"], str) or not row["id"] or row["id"] in ids
                or not isinstance(row["model"], str) or not row["model"]
                or row["generation"] not in ("G1", "G2", "G3")
                or not re.fullmatch(r"[a-z0-9A-Z][a-zA-Z0-9_.-]{0,250}\.(bin|dfu|fri)", row["filename"])
                or not re.fullmatch("[0-9a-f]{64}", row["sha256"])
                or type(row["size"]) is not int or not 1 <= row["size"] <= 16 * MIB):
            raise ValueError("固件目标或摘要无效")
        if patches:
            local_patch.validate(row)
        if "lumasync" in row:
            local_patch.panel_variant(row)
        if "linked" in row:
            _linked(row)
        if doc.get("profile") == "author-default":
            for image in (row, row["linked"]) if "linked" in row else (row,):
                plan = image.get("pairing_plan")
                if not isinstance(plan, dict) or plan.get("source") != image["sha256"]:
                    raise ValueError("完整固件缺少匹配的配对记录。")
        ids.add(row["id"])
    v100_catalog.validate(doc)
    return doc


def _check_official(full):
    commit = full.get("commit")
    if (full.get("distribution") is not None or full.get("pairing") not in (pairing.DEFAULT, pairing.PREVIOUS)
            or not isinstance(commit, str) or not re.fullmatch("[a-f0-9]{40}", commit)
            or not re.fullmatch(r"(?:[0-9]{2}|[0-9]{4})\.[0-9]{1,2}\.[0-9]{1,2}(?:\.[0-9]+)?", full["version"])):
        raise ValueError("完整固件清单缺少对应的更新包版本。")


def _check_standard(doc):
    _check_official(doc)
    if (doc.get("pairing") != pairing.DEFAULT or doc.get("profile") != "author-default"
            or any("linked" in row or "lumasync" in row for row in doc["targets"])):
        raise ValueError("完整固件清单必须使用标准版和默认配对。")


def _check_companion(full, changes):
    # Both editions are built with the same pairing value.
    def hardware(doc, option):
        fields = ("model", "generation", "mount", "board", "input_version", "input_sha256", "size", "sha256")
        return {r["id"]: (tuple(r.get(k) for k in fields), r.get(option, {}).get("sha256"))
                for r in doc["targets"]}

    if (changes.get("distribution") != local_patch.DISTRIBUTION
            or full.get("pairing") != pairing.DEFAULT or changes.get("pairing") != pairing.DEFAULT
            or changes["version"] != full["version"]
            or changes.get("commit") != full["commit"]
            or changes.get(v100_catalog.FIELD) != full.get(v100_catalog.FIELD)
            or hardware(full, "linked") != hardware(changes, "lumasync")):
        raise ValueError("更新包与当前完整固件版本不匹配，请稍后重新获取。")


class OnlineFirmware:
    def __init__(self, cache, fetch=download, *, release_listing=None):
        self.cache = Path(cache)
        self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.fetch = fetch
        self.preference = self.cache / "source.txt"
        self.release_listing = release_listing
        if release_listing is None and fetch is download:
            self.release_listing = lambda: self.fetch(contract.INDEX, 2 * MIB)

    def _standard(self, *, patches=False):
        cached = self.cache / "official-releases.json"
        entry = None
        live = False
        if self.release_listing is not None:
            try:
                index = self.release_listing()
            except (OSError, HTTPException):
                pass
            else:
                entry = contract.official_firmware(index)
                live = entry is not None
        if entry is None and cached.is_file():
            entry = contract.official_firmware(cached.read_bytes())
        if entry is None or contract.version_key(entry.version) < contract.version_key(PINNED.version):
            entry = PINNED
            live = False
        result = self.unified_catalog(entry, patches=patches)
        if live:
            _save(cached, index)
        return result

    def catalog(self, source=None):
        saved = source is None and self.preference.is_file()
        if saved:
            source = self.preference.read_text(encoding="utf8")
        source = _https(source or os.getenv("LUMAFLASH_MANIFEST_URL") or DEFAULT_SOURCE)
        if source in (DEFAULT_SOURCE, RETIRED_SOURCE):
            result = self.official_catalog()
            if self.preference.is_file():
                _save(self.preference, DEFAULT_SOURCE.encode())
            return result
        doc, offline = self._read_catalog(source)
        # Explicit historical imports must never become tomorrow's default.
        historical = doc.get("pairing") == pairing.PREVIOUS or any(
            "linked" in r or "lumasync" in r for r in doc["targets"])
        if historical and saved:
            _save(self.preference, DEFAULT_SOURCE.encode())
            return self.official_catalog()
        if not historical:
            _save(self.preference, source.encode())
        return self._summary(source, doc, offline)

    def official_catalog(self):
        return self._standard()

    def patch_catalog(self):
        return self._standard(patches=True)

    def unified_catalog(self, entry, *, patches=False):
        """Read one staged release without changing the saved or legacy mirror."""
        if not entry.unified:
            raise ValueError("Expected a unified firmware release")
        version = contract.firmware_version(entry.version)

        def check(doc):
            _check_standard(doc)
            if doc["version"] != version:
                raise ValueError("统一发布的固件版本与清单不符。")

        source = entry.url(contract.FULL_MANIFEST)
        full, offline = self._read_catalog(source, validate=check)
        if not patches:
            return self._summary(source, full, offline)
        source = entry.url(contract.PATCH_MANIFEST)
        changes, cached = self._read_catalog(source, validate=lambda doc: _check_companion(full, doc))
        return self._summary(source, changes, offline or cached)

    def _read_catalog(self, source, *, validate=None):
        path = self.cache / (hashlib.sha256(source.encode()).hexdigest() + ".json")
        offline = False
        try:
            data = self.fetch(source, MIB)
            doc = _parse(data)
        except (OSError, HTTPException, ValueError, TypeError, KeyError):
            if not path.is_file():
                raise
            data = path.read_bytes()
            doc = _parse(data)
            offline = True
        if validate is not None:
            validate(doc)
        if not offline:
            _save(path, data)
        return doc, offline

    @staticmethod
    def _summary(source, doc, offline):
        from .firmware_library import current_labels
        fields = ("id", "model", "mount", "input_version", "generation", "filename", "sha256", "patch", "input_sha256", "board")
        targets = []
        for raw in doc["targets"]:
            row = current_labels(raw)
            entry = {k: row.get(k) for k in fields}
            if "lumasync" in row:
                entry["lumasync"] = {"sha256": row["lumasync"]["sha256"]}
            if "linked" in row:
                entry["linked"] = {"sha256": row["linked"]["sha256"]}
            targets.append(entry)
        if single := doc.get(v100_catalog.FIELD):
            targets.append({k: single.get(k) for k in fields})
        return dict(source=source, version=doc["version"], offline=offline, targets=targets)

    def _change_file(self, source, version, row):
        spec = row["patch"]
        file = self.cache / (spec["sha256"] + ".lfp")
        if file.is_file() and file.stat().st_size == spec["size"]:
            previous = file.read_bytes()
            if local_patch.sha(previous) == spec["sha256"]:
                local_patch.verify_patch(row, previous)
                return previous
        url = urljoin(source, f"LumaFlash-{version}.zip")
        with zipfile.ZipFile(io.BytesIO(self.fetch(url, 32 * MIB))) as bundle:
            name = "patches/" + spec["filename"]
            matches = [m for m in bundle.infolist() if m.filename.casefold() == name.casefold()]
            if (len(bundle.infolist()) > 256 or len(matches) != 1 or matches[0].filename != name
                    or matches[0].file_size != spec["size"]):
                raise ValueError("变更文件缺失、重复或长度错误")
            data = bundle.read(matches[0])
        local_patch.verify_patch(row, data)
        _save(file, data)
        return data

    def _unified_image(self, source, row, version):
        # The consolidated release does not require a parallel fw-* tag. The
        # complete ZIP contains a single image for each registered board.
        if contract.unified_asset_version(source, contract.FULL_MANIFEST) != version:
            raise ValueError("完整固件清单和单页地址不匹配")
        member = row.get("path")
        if (not isinstance(member, str) or not 0 < len(member) <= 480
                or "\\" in member or any(ord(ch) < 32 for ch in member)):
            raise ValueError("无效的完整固件路径")
        path = PurePosixPath(member)
        if path.is_absolute() or path.as_posix() != member or ".." in path.parts or path.name != row["filename"]:
            raise ValueError("无效的完整固件路径")
        url = urljoin(source, f"LumaFlash-Firmware-{version}.zip")
        with zipfile.ZipFile(io.BytesIO(self.fetch(url, 64 * MIB))) as bundle:
            matches = [m for m in bundle.infolist() if m.filename.casefold() == member.casefold()]
            if (len(bundle.infolist()) > 4096 or len(matches) != 1 or matches[0].filename != member
                    or matches[0].file_size != row["size"] or matches[0].is_dir()):
                raise ValueError("完整固件 ZIP 中文件缺失、重复或长度不符")
            return bundle.read(matches[0])

    def load(self, source, target, digest, *, base=None, panel=False, pairing_key=pairing.DEFAULT,
             official=False):
        path = self.cache / (hashlib.sha256(_https(source).encode()).hexdigest() + ".json")
        doc = _parse(path.read_bytes())
        if official:
            _check_standard(doc)
            if contract.unified_asset_version(source, contract.FULL_MANIFEST) != doc["version"]:
                raise ValueError("完整固件来源与当前发布不符。")
        row = next((r for r in doc["targets"] if r["id"] == target), None)
        if target == v100_catalog.image.TARGET and v100_catalog.FIELD in doc:
            row = doc[v100_catalog.FIELD]
            if panel or digest != row["sha256"]:
                raise ValueError("V100 单触点清单已更新，请重新获取。")
            if doc.get("distribution") or contract.unified_asset_version(source, contract.FULL_MANIFEST) is None:
                reference = self.load(source, v100_catalog.REFERENCE, row["reference"], base=base, official=official)
                return v100_catalog.materialize(row, reference.raw_bytes, pairing_key)
        inline = None
        if row and panel:
            if "linked" in row:
                row = _linked(row)
            else:
                row, inline = local_patch.panel_variant(row)
        if not row or row["sha256"] != digest:
            raise ValueError("清单已更新，请刷新并重新选版")
        plan = row.get("pairing_plan")
        original = doc.get("pairing", pairing.DEFAULT)
        if original != pairing.DEFAULT and ("patch" in row or not plan):
            raise ValueError("固件源缺少可转换的配对记录，请使用新版更新包或完整固件。")
        if plan is not None and (not isinstance(plan, dict) or plan.get("source") != digest):
            raise ValueError("配对记录与所选固件不匹配，请重新获取。")
        # A digest alone cannot tell whether the bytes were fetched for this
        # mount and edition. Reuse across releases only for the same hardware.
        name = digest
        if "patch" not in row:
            identity = [row["id"], row["generation"], row.get("mount"), row.get("board"),
                        row.get("input_sha256"), row.get("input_version"), panel]
            name += "." + hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        file = self.cache / (name + ".fw")
        size = row["size"]
        data = file.read_bytes() if file.is_file() and file.stat().st_size == size else None
        cached = data is not None and hashlib.sha256(data).hexdigest() == digest
        if base is not None and "patch" not in row:
            raise ValueError("此固件源不接受输入文件")
        if "patch" in row:
            # A cached result can belong to a different mount. The selected LFP
            # header binds both input and output, even on a cache hit.
            change = inline if inline is not None else self._change_file(source, doc["version"], row)
            if base is not None:
                data = local_patch.apply(row, change, base)
            elif not cached:
                raise local_patch.LocalBaseRequired(row["patch"])
        elif not cached:
            if contract.unified_asset_version(source, contract.FULL_MANIFEST) is not None:
                data = self._unified_image(source, row, doc["version"])
            elif row.get("url") is not None:
                data = self.fetch(_https(urljoin(source, row["url"])), size)
            else:
                url = urljoin(source, f"LumaFlash-{doc['version']}.zip")
                with zipfile.ZipFile(io.BytesIO(self.fetch(url, 32 * MIB))) as bundle:
                    member = bundle.getinfo("firmware/" + row["filename"])
                    if member.file_size != size:
                        raise ValueError("包内固件长度错误")
                    data = bundle.read(member)
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("固件长度或 SHA-256 不符")
        fw = inspect_firmware(data, filename=row["filename"])
        if target == v100_catalog.image.TARGET and v100_catalog.FIELD in doc:
            v100_catalog.image.validate(data)
        if (not fw.valid or fw.from_zip or fw.protocol != row["generation"]
                or (fw.protocol == "G3" and not fw.arm_vector_ok)):
            raise ValueError("固件格式或协议错误 " + " ".join(fw.errors))
        if not cached:
            _save(file, data)
        if pairing_key != pairing.DEFAULT or original != pairing.DEFAULT:
            fw = pairing.personalize(fw, plan, pairing_key, source=original)
        return fw
