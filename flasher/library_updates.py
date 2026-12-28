"""Signed, data-only updates for a pinned firmware library.

The only mutable references are small, atomically replaced signed envelopes.
An interrupted transfer cannot replace the catalog used by an active flash.
"""
from __future__ import annotations

import json
import threading
import time
import weakref
from pathlib import Path

from . import app_release, local_patch
from .app_updates import _publisher, _save
from .file_lock import slot_lock
from .firmware_library import (
    ENGINE, MAX_CATALOG, MAX_PACKAGE, Catalog, Library, UpgradeRequired,
    checked, inspect_image, member, read, verified_zip,
)

DOMAIN = b"LumaFlash firmware library v1\n"
SCHEMA = "lumaflash-library-1"
PREFIX = "library-"
MANIFEST = "LumaFlash-library.json"
DOWNLOAD = "https://github.com/VailElla/LumaFlash/releases/download/"
version_key = app_release.version_key


def delta_name(version, base):
    version_key(version)
    if not app_release.DIGEST.fullmatch(base):
        raise ValueError("Invalid base manifest")
    return f"LumaFlash-Library-{version}-{base}.zip"


def edit_path(key):
    target, linked = key
    return "edits/" + target + ("-linked" if linked else "")


def verify(envelope, expected=None):
    body = app_release.verified_payload(envelope, DOMAIN)
    if (body.keys() != {"schema", "version", "manifest", "engine", "deltas"}
            or body["schema"] != SCHEMA or type(body["engine"]) is not int
            or not isinstance(body["deltas"], dict) or not 1 <= len(body["deltas"]) <= 32
            or not app_release.DIGEST.fullmatch(body["manifest"])):
        raise ValueError("Invalid firmware library release")
    version_key(body["version"])
    if expected is not None and expected != body["version"]:
        raise ValueError("Firmware library tag mismatch")
    if body["engine"] != ENGINE:
        raise UpgradeRequired("新版固件需要先升级应用。")
    for base, asset in body["deltas"].items():
        if (not app_release.DIGEST.fullmatch(base) or not isinstance(asset, dict)
                or asset.keys() != {"size", "sha256"} or type(asset["size"]) is not int
                or not 0 < asset["size"] <= MAX_PACKAGE
                or not app_release.DIGEST.fullmatch(asset["sha256"])):
            raise ValueError("Invalid firmware library delta")
    return body


def latest(index, current):
    best = version_key(current)
    result = None
    rows = json.loads(index)
    if not isinstance(rows, list):
        raise ValueError("Invalid release index")
    for row in rows:
        if (not isinstance(row, dict) or row.get("draft") is not False
                or row.get("prerelease") is not False or not isinstance(row.get("assets"), list)):
            continue
        tag = row.get("tag_name")
        if not isinstance(tag, str) or not tag.startswith(PREFIX):
            continue
        version = tag[len(PREFIX):]
        try:
            key = version_key(version)
        except ValueError:
            continue
        if key > best and any(isinstance(a, dict) and a.get("name") == MANIFEST for a in row["assets"]):
            best, result = key, version
    return result


def reconstruct(base, release, raw, save):
    """Only a signed archive bound to this base can supply edits, never file paths."""
    asset = release["deltas"][base.catalog.digest]
    checked(raw, asset["sha256"], asset["size"])
    if version_key(release["version"]) <= version_key(base.catalog.version):
        raise ValueError("Firmware library downgrade")
    with verified_zip(raw) as archive:
        catalog = Catalog.parse(member(archive, "manifest.json", MAX_CATALOG), release["version"],
                                release["manifest"], base.catalog)
        remaining = set(archive.namelist()) - {"manifest.json"}
        for key, row in catalog.images.items():
            old = base.catalog.images[key]
            digest, size = row["sha256"], row["size"]
            if old["sha256"] == digest:
                data = base.image(digest)
            else:
                stem = edit_path(key)
                if stem + ".lfp" in remaining:
                    change = member(archive, stem + ".lfp", size - 1)
                    data = local_patch.upgrade_image(change, base.image(old["sha256"]), size, digest)
                    remaining.remove(stem + ".lfp")
                else:
                    data = member(archive, stem + ".fw", size)
                    remaining.remove(stem + ".fw")
            # This also checks pairing-only changes and unchanged images in a new catalog.
            inspect_image(row, data, "2867")
            save(digest, data)
        if remaining:
            raise ValueError("Unexpected firmware library members")
        return catalog


class Snapshot(Library):
    def __init__(self, root, embedded, catalog, envelope):
        self.root, self.embedded = root, embedded
        self.catalog, self.envelope = catalog, envelope
        self.sizes = {row["sha256"]: row["size"] for row in catalog.images.values()}
        # A second desktop process may still be using an older catalog after two updates.
        lease = slot_lock(root, catalog.digest, shared=True)
        weakref.finalize(self, lease.close)

    def image(self, digest):
        size = self.sizes[digest]
        if digest in self.embedded.by_digest:
            return self.embedded.image(digest)
        return checked(read(self.root / (digest + ".fw"), size), digest, size)


class Updates:
    """Network and verification are off the UI/device lock. Activation is explicit."""

    def __init__(self, root: Path, embedded, fetch=app_release.get):
        self.root, self.embedded, self.fetch = root, embedded, fetch
        self._lock = threading.Lock()
        self.active = self._load("active") or self._load("previous") or embedded
        self._ready = self._load("ready")
        if self._ready and not self._newer(self._ready):
            self._ready = None
        self._state = "ready" if self._ready else "idle"
        self._retry_at = 0
        self._size = 0

    def _newer(self, snapshot):
        return version_key(snapshot.catalog.version) > version_key(self.active.catalog.version)

    def _load(self, slot):
        try:
            envelope = read(self.root / (slot + ".json"), app_release.MANIFEST_LIMIT)
            meta = verify(envelope)
            if version_key(meta["version"]) <= version_key(self.embedded.catalog.version):
                return None
            raw = read(self.root / (meta["manifest"] + ".json"), MAX_CATALOG)
            catalog = Catalog.parse(raw, meta["version"], meta["manifest"], self.embedded.catalog)
            result = Snapshot(self.root, self.embedded, catalog, envelope)
            result.verify_all()
            return result
        except (ValueError, OSError, KeyError, TypeError, RecursionError):
            return None

    def _prune(self, active, previous):
        """Under the publisher lock, retain two releases and every live reader."""
        catalogs = [s.catalog for s in (active, previous) if s]
        retained = {catalog.digest for catalog in catalogs}
        try:
            for file in self.root.glob("*.json"):
                if not app_release.DIGEST.fullmatch(file.stem) or file.stem in retained:
                    continue
                try:
                    with slot_lock(self.root, file.stem, shared=False):
                        file.unlink()
                    (self.root / (".use-" + file.stem)).unlink(missing_ok=True)
                except OSError:
                    # Defer collecting shared image blobs until no older readers remain.
                    return
            images = {row["sha256"] for catalog in catalogs for row in catalog.images.values()}
            for file in self.root.glob("*.fw"):
                if app_release.DIGEST.fullmatch(file.stem) and file.stem not in images:
                    file.unlink()
        except OSError:
            pass  # Cleanup is best effort and never changes activation success.

    def status(self):
        with self._lock:
            return {"enabled": True, "current": self.active.catalog.version, "state": self._state,
                    "version": self._ready.catalog.version if self._ready else "",
                    "images": len(self.active.catalog.images), "size": self._size,
                    "retrySeconds": max(0, self._retry_at - int(time.time()))}

    def check(self, startup=None):
        with self._lock:
            if (self._ready or self._state in ("checking", "downloading", "verifying")
                    or time.time() < self._retry_at):
                return
            self._state, self._size = "checking", 0
        threading.Thread(target=self._run, args=(startup,), name="firmware-library", daemon=True).start()

    def _run(self, startup=None):
        try:
            result = self._download(startup)
            with self._lock:
                self._ready = result
                self._state = "ready" if result else "current"
        except UpgradeRequired:
            with self._lock:
                self._state = "upgrade"
        except Exception as error:
            # An unreachable service, invalid data or a full disk leaves the old set intact.
            with self._lock:
                self._retry_at = app_release.retry_at(error, int(time.time()))
                self._state = "failed"

    def _download(self, startup=None):
        index = (startup or app_release.StartupIndex()).read(self.fetch)
        version = latest(index, self.active.catalog.version)
        if not version:
            return None
        url = DOWNLOAD + PREFIX + version + "/"
        envelope = self.fetch(url + MANIFEST, app_release.MANIFEST_LIMIT)
        meta = verify(envelope, version)
        base = next((s for s in (self.active, self.embedded) if s.catalog.digest in meta["deltas"]), None)
        if not base:
            raise UpgradeRequired("没有对应当前固件库的增量，请升级应用。")
        with self._lock:
            self._state = "downloading"
            self._size = meta["deltas"][base.catalog.digest]["size"]
        raw = self.fetch(url + delta_name(version, base.catalog.digest), self._size)
        with self._lock:
            self._state = "verifying"

        def save(digest, data):
            if digest not in self.embedded.by_digest:
                file = self.root / (digest + ".fw")
                if not file.is_file() or file.stat().st_size != len(data) or read(file, len(data)) != data:
                    _save(file, data)

        with _publisher(self.root):
            # Never let an older, slower network request replace a newer verified download.
            existing = max((s for s in (self._load("active"), self._load("ready")) if s),
                           key=lambda s: version_key(s.catalog.version), default=None)
            if existing and version_key(existing.catalog.version) >= version_key(version):
                if (version_key(existing.catalog.version) == version_key(version)
                        and existing.catalog.digest != meta["manifest"]):
                    raise ValueError("同一版本的固件库内容不一致。")
                if self._newer(existing):
                    _save(self.root / "ready.json", existing.envelope)
                    return existing
                return None
            catalog = reconstruct(base, meta, raw, save)
            _save(self.root / (catalog.digest + ".json"), catalog.raw)
            snapshot = Snapshot(self.root, self.embedded, catalog, envelope)
            snapshot.verify_all()
            _save(self.root / "ready.json", envelope)
            return snapshot

    def activate(self, manager):
        with _publisher(self.root):
            ready = self._load("ready")
            with self._lock:
                if (not ready or not self._ready or ready.envelope != self._ready.envelope
                        or not self._newer(ready)):
                    self._ready, self._state = None, "failed"
                    raise ValueError("固件库已变化，请重新检查。")
            prior = self._load("active") or self._load("previous")
            same = prior and prior.envelope == ready.envelope
            if prior and not same and version_key(prior.catalog.version) >= version_key(ready.catalog.version):
                raise ValueError("另一个窗口已更新固件库，请重新启动应用。")

            def publish():
                with self._lock:
                    if prior and not same:
                        _save(self.root / "previous.json", prior.envelope)
                    _save(self.root / "active.json", ready.envelope)
                    self.active, self._ready, self._state = ready, None, "current"

            manager.run_when_idle(publish)
            self._prune(ready, self._load("previous") if same else prior)
