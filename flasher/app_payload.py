"""Private, side-by-side application slots. Never extract a Studio overlay to disk."""
from __future__ import annotations

import hashlib
import io
import os
import plistlib
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from .app_release import Asset, DIGEST, MIB

# Every resource must be present. No Python, native libraries, configuration,
# device images or links are accepted in a hot update.
STATIC_FILES = frozenset("""
    app.js app_updates.js bench-model.js favicon.svg fw_official.js home.css home.html home.js
    index.html lab.js lights.js lights.svg practice.css practice.js rotary.js station.js styles.css
    surface.css surface.js workshop.js library_updates.js
""".split())


def checked(data: bytes, asset: Asset) -> bytes:
    if len(data) != asset.size or hashlib.sha256(data).hexdigest() != asset.sha256:
        raise ValueError("Application payload mismatch")
    return data


def read_file(path: Path, limit: int):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Invalid cached file")
    with path.open("rb") as stream:
        return stream.read(limit + 1)


def studio_files(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if (len(z.filelist) != len(STATIC_FILES) or set(z.namelist()) != STATIC_FILES
                or sum(m.file_size for m in z.filelist) > 8 * MIB):
            raise ValueError("Unexpected Studio resources")
        result = {}
        for entry in z.filelist:
            if (stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)
                    or entry.orig_filename != entry.filename or not 0 < entry.file_size <= 4 * MIB):
                raise ValueError("Invalid Studio resource")
            result[entry.filename] = z.read(entry)
        return result


def _mac_bundle(folder: Path, asset: Asset, archive: bytes, *, install: bool) -> Path:
    """Match the whole bundle to the authenticated ZIP, even on later launches.

    PyInstaller uses relative links between Resources and Frameworks. Create
    those last, never write through one, and reject any extra executable.
    """
    app = folder / "LumaFlash.app"
    binary = app / "Contents/MacOS/LumaFlash"
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        if len(z.filelist) > 12000 or sum(i.file_size for i in z.filelist) > 768 * MIB:
            raise ValueError("Oversized application bundle")
        files = {}
        links = {}
        for info in z.filelist:
            name = info.filename.removesuffix("/")
            path = PurePosixPath(name)
            if (not path.parts or name != str(path) or "\\" in name or ".." in path.parts
                    or info.filename != info.orig_filename or len(name) > 1024
                    or path.parts[0] not in ("LumaFlash.app", "__MACOSX")):
                raise ValueError("Unsafe application bundle path")
            if path.parts[0] == "__MACOSX":  # ditto resource forks are not executable content
                continue
            dest = folder / path
            if dest in files:
                raise ValueError("Duplicate application bundle path")
            files[dest] = info
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                if info.file_size > 1024:
                    raise ValueError("Invalid link")
                link = z.read(info).decode("utf-8")
                if (not link or os.path.isabs(link) or
                        not Path(os.path.normpath(dest.parent / link)).is_relative_to(app)):
                    raise ValueError("External application link")
                links[dest] = link
            elif not (info.is_dir() or stat.S_ISREG(mode)):
                raise ValueError("Invalid bundle entry")

        if binary not in files or binary in links or any(p in links for f in files for p in f.parents):
            raise ValueError("Unexpected application layout")
        if not install and (app.is_symlink() or set(files) != {app, *app.rglob("*")}):
            raise ValueError("Application bundle changed")
        for dest, info in files.items():
            if dest in links:
                continue
            if dest.is_symlink():
                raise ValueError("Unexpected link")
            if info.is_dir():
                if install:
                    dest.mkdir(parents=True, exist_ok=True)
                elif not dest.is_dir():
                    raise ValueError("Missing directory")
                continue
            content = z.read(info)
            if install:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as out:
                    out.write(content)
                dest.chmod(0o755 if info.external_attr >> 16 & 0o111 else 0o644)
            elif read_file(dest, info.file_size) != content:
                raise ValueError("Application bundle changed")
        for dest, link in links.items():
            if install:
                dest.symlink_to(link)
            elif not dest.is_symlink() or os.readlink(dest) != link:
                raise ValueError("Application link changed")
        for dest in links:
            if not dest.resolve(strict=True).is_relative_to(app.resolve()):
                raise ValueError("External application link")

    meta = plistlib.loads(read_file(app / "Contents/Info.plist", MIB))
    if (meta.get("CFBundleIdentifier") != "io.github.vailella.lumaflash"
            or meta.get("CFBundleGetInfoString") != "LumaFlash " + asset.version):
        raise ValueError("Application bundle identity mismatch")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)],
                   check=True, timeout=30, capture_output=True)
    return binary


def _payload(folder: Path, asset: Asset, data: bytes | None = None):
    installing = data is not None
    mac = asset.target.startswith("macOS-")
    windows = asset.target == "Windows-x64"
    file = folder / ("payload.zip" if mac or asset.target == "Studio"
                     else "LumaFlash.exe" if windows else "LumaFlash")
    if installing:
        with file.open("xb") as out:
            out.write(checked(data, asset))
            out.flush()
            os.fsync(out.fileno())
    else:
        if folder.is_symlink() or set(folder.iterdir()) != ({file, folder / "LumaFlash.app"} if mac else {file}):
            raise ValueError("Application slot changed")
        data = checked(read_file(file, asset.size), asset)
    if mac:
        return _mac_bundle(folder, asset, data, install=installing)
    if asset.target == "Studio":
        return studio_files(data)
    if asset.target.startswith("Linux-"):
        # Recover an accidentally lost owner execute bit only after checking
        # the signed digest. A noexec filesystem must not produce a ready slot.
        if installing or not os.access(file, os.X_OK):
            file.chmod(0o700)
        if not os.access(file, os.X_OK):
            raise PermissionError("Application slot is not executable")
    elif not windows:
        raise ValueError("Unsupported native application")
    return file


def slot_lock(root: Path, digest: str, *, shared: bool):
    """Keep the lock outside the replaceable directory. Never wait on a running app."""
    if not DIGEST.fullmatch(digest):
        raise ValueError("Invalid slot")
    path = root / (".use-" + digest)
    if path.is_symlink():
        raise OSError("Invalid slot lock")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes as wt
        import msvcrt

        # Multiple launchers can share read access. Repair/retirement requests
        # no sharing, which fails immediately while any reader has a handle.
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE]
        create.restype = wt.HANDLE
        handle = create(str(path), 0x80000000, 1 if shared else 0, None, 4, 0x80, None)  # OPEN_ALWAYS
        if handle == wt.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except OSError:
            kernel.CloseHandle(wt.HANDLE(handle))
            raise
        return os.fdopen(fd, "rb")

    import fcntl
    lock = path.open("a+b")
    try:
        fcntl.flock(lock, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise
    return lock


def stage(root: Path, asset: Asset, data: bytes):
    """Publish only complete, validated slots on the same filesystem."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp) / "slot"
        folder.mkdir(mode=0o700)
        _payload(folder, asset, data)
        destination = root / asset.sha256
        if destination.exists() or destination.is_symlink():
            # A different core may have finished downloading the same ZIP
            # while this instance was on the network. Reuse it if still valid.
            try:
                _payload(destination, asset)
                return
            except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError):
                pass
            # Keep damaged or foreign content out of the launch path without
            # moving a running application or deleting unknown files.
            with slot_lock(root, asset.sha256, shared=False):
                destination.rename(root / ("damaged-" + Path(tmp).name))
                folder.rename(destination)
        else:
            folder.rename(destination)


def load(root: Path, asset: Asset):
    return _payload(root / asset.sha256, asset)
