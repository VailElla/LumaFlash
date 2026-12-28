"""The original desktop app remains the launcher and an offline fallback."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import app_payload as payload
from . import app_release as release


def platform_name():
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64"):
        arch = "x86_64" if sys.platform == "darwin" else "x64"
    elif machine in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        return None
    system = {"darwin": "macOS", "win32": "Windows", "linux": "Linux"}.get(sys.platform)
    target = f"{system}-{arch}"
    return target if target in release.SUFFIXES else None


def _root(target):
    # Never search the firmware cache, Downloads, the executable's directory or
    # a user-selected data folder for application code.
    if sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    else:
        base = Path.home() / ".local/share"
    return base / "LumaFlash" / "app-updates-v1" / target


def _save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


@contextmanager
def _publisher(root):
    """Serialize pointer changes across app instances, never the network request."""
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (root / ".publish.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield  # Closing the descriptor releases the lock even on failure.


def _retire(root, retired):
    asset, contents, _ = retired
    try:
        if asset.target == "Studio":
            # Different native builds can reference the same resource ZIP.
            for pointer in root.glob("Studio-*.json"):
                data = payload.read_file(pointer, release.MANIFEST_LIMIT)
                if release.verify(data)["Studio"].sha256 == asset.sha256:
                    return
        if os.name == "posix" and asset.target != "Studio":
            # Unlike Windows, POSIX permits removing a running executable.
            # An older window may still need its libraries during a USB job.
            import fcntl
            with contents.open("rb") as executable:
                fcntl.flock(executable, fcntl.LOCK_EX | fcntl.LOCK_NB)
                shutil.rmtree(root / asset.sha256)
        else:
            shutil.rmtree(root / asset.sha256)
    except (OSError, ValueError, KeyError):
        pass  # Leave occupied, read-only or ambiguous slots in place.


def _launch(executable, args, expected, root):
    # One-file bundles must not reuse a parent's temporary Python runtime.
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1", LUMAFLASH_START_VERSION=expected)
    if sys.platform.startswith("linux"):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
    # Liveness alone is not readiness. The child must have served its first
    # desktop heartbeat (or bound the headless server). Only fall back after
    # that child has exited. Never time out into a competing USB process.
    with tempfile.TemporaryDirectory(dir=root, prefix="launch-", ignore_cleanup_errors=True) as directory:
        receipt = Path(directory) / "ready"
        env["LUMAFLASH_START_TICKET"] = receipt.parent.name
        child = subprocess.Popen([str(executable), *args], env=env, cwd=executable.parent)
        while not receipt.is_file():
            try:
                child.wait(timeout=0.2)
                return receipt.is_file()
            except subprocess.TimeoutExpired:
                continue
        return True


def startup_receipt(root, ticket):
    if not re.fullmatch(r"launch-[a-z0-9_]{6,32}", ticket):
        raise ValueError("Invalid launch ticket")
    directory = root / ticket
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError("Unknown launch ticket")

    def acknowledge():
        try:
            (directory / "ready").open("xb").close()
        except (FileExistsError, FileNotFoundError):
            pass

    return acknowledge


class Updates:
    def __init__(self, root: Path, target: str, version: str, core: str):
        release.version_key(version)
        if not release.DIGEST.fullmatch(core):
            raise ValueError("Missing desktop core identity")
        self.root, self.target = root, target
        self.current, self.core = version, core
        self.files = None
        self._ready = None
        self._state = "idle"
        self._retry_at = 0
        self._lock = threading.Lock()

    def _pointer(self, kind, previous=False):
        name = "Studio-" + self.core if kind == "Studio" else kind
        return self.root / (name + ("-previous.json" if previous else ".json"))

    def _cached(self, kind, *, newer=True, only_previous=False):
        names = (self._pointer(kind), self._pointer(kind, previous=True))
        for name in names[1:] if only_previous else names:
            try:
                data = payload.read_file(name, release.MANIFEST_LIMIT)
                asset = release.verify(data)[kind]
                if ((newer and release.version_key(asset.version) <= release.version_key(self.current))
                        or (kind == "Studio" and asset.core != self.core)):
                    continue
                yield asset, payload.load(self.root, asset), data
            except Exception:
                # Interrupted downloads, stale signatures and damaged slots must
                # not prevent the bundled application from opening offline.
                continue

    def boot(self, args, *, handoff=False):
        """Only a *new invocation* can enter a different native executable."""
        ui = next(self._cached("Studio"), None)
        if ui:
            asset, self.files, _ = ui
            self.current = asset.version
        if handoff:
            return False
        for asset, executable, _ in self._cached(self.target):
            try:
                if _launch(executable, args, asset.version, self.root):
                    return True
            except OSError:
                continue
        return False

    def status(self):
        with self._lock:
            return {
                "enabled": True, "current": self.current, "state": self._state,
                "retrySeconds": max(0, self._retry_at - int(time.time())),
                "version": self._ready.version if self._ready else "",
                "hot": bool(self._ready and self._ready.target == "Studio"),
            }

    def check(self):
        with self._lock:
            if self._state in ("checking", "downloading") or self._retry_at > time.time():
                return
            self._state = "checking"
        threading.Thread(target=self._run, name="app-update", daemon=True).start()

    def _run(self):
        try:
            ready = self._download()
            with self._lock:
                self._ready = ready or self._ready
                self._state = "ready" if self._ready else "current"
        except Exception as exc:
            # No external URL, local path or server error text reaches the UI.
            with self._lock:
                self._ready = None
                self._retry_at = release.retry_at(exc, int(time.time()))
                self._state = "limited" if self._retry_at else "failed"

    def _download(self):
        index = release.get(release.INDEX, 2 * release.MIB)
        for version in release.candidates(index, self.current, self.target):
            envelope = release.get(f"{release.DOWNLOAD}{version}/{release.MANIFEST}", release.MANIFEST_LIMIT)
            assets = release.verify(envelope, version)
            studio = assets.get("Studio")
            asset = studio if studio and studio.core == self.core else assets.get(self.target)
            if asset:
                return self._prepare(asset, envelope)
        return None

    def _prepare(self, asset, envelope):
        version = asset.version
        with self._lock:
            if self._ready and release.version_key(self._ready.version) > release.version_key(version):
                return self._ready
            self._state = "downloading"
        # A previously downloaded slot can survive an interrupted pointer write.
        try:
            payload.load(self.root, asset)
            data = None
        except Exception:
            data = payload.checked(release.get(asset.url, asset.size), asset)
        with _publisher(self.root):
            return self._publish(asset, envelope, data)

    def _publish(self, asset, envelope, data):
        # Another instance may have published a newer release while we downloaded.
        prior = next(self._cached(asset.target, newer=False), None)
        if prior and release.version_key(prior[0].version) >= release.version_key(asset.version):
            return prior[0]
        if data is not None:
            payload.stage(self.root, asset, data)
        else:
            payload.load(self.root, asset)
        retired = next(self._cached(asset.target, newer=False, only_previous=True), None)
        if prior:
            _save(self._pointer(asset.target, previous=True), prior[2])
        _save(self._pointer(asset.target), envelope)
        # Bound storage to the current and previous slots. Only retire a
        # complete, still-authenticated release older than the running app.
        if (prior and retired and retired[0].sha256 not in (prior[0].sha256, asset.sha256)
                and release.version_key(retired[0].version) < release.version_key(self.current)):
            _retire(self.root, retired)
        return asset

    def refresh(self, manager):
        """Revalidate outside the device lock. Publish a complete snapshot in one step."""
        with self._lock:
            ready = self._ready
        if not ready or ready.target != "Studio":
            raise ValueError("No Studio update")
        cached = next(self._cached("Studio"), None)
        if not cached or cached[0] != ready:
            with self._lock:
                if self._ready == ready:
                    self._ready = None
                    self._state = "failed"
            raise ValueError("Studio update changed")

        def swap():
            with self._lock:
                if self._state != "ready" or self._ready != ready:
                    raise ValueError("Update in progress")
                self.files = cached[1]
                self.current = ready.version
                self._ready = None
                self._state = "current"

        manager.run_when_idle(swap)


def from_bundle():
    target = platform_name()
    if not getattr(sys, "frozen", False) or not target:
        return None
    try:
        stamp = Path(sys._MEIPASS) / "studio/app_build.json"
        metadata = json.loads(stamp.read_bytes())
        app = Updates(_root(target), target, metadata["version"], metadata["core"])
        if os.name == "posix" and Path(sys.executable).resolve().is_relative_to(app.root.resolve()):
            import fcntl
            app._running = open(sys.executable, "rb")
            fcntl.flock(app._running, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return app
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return None  # A missing stamp or user profile must not disable offline use.
