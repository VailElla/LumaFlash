"""OS-owned leases shared by independent desktop processes. No stale PID files."""
from __future__ import annotations

import hashlib
from functools import wraps
import os
from pathlib import Path
import re

DIGEST = re.compile("[0-9a-f]{64}")
_DEVICE = hashlib.sha256(b"LumaFlash device operations v1").hexdigest()


def device_operation(function):
    """Protect direct CLI/guide calls as well as manager jobs admitted before dispatch."""
    @wraps(function)
    def guarded(*args, **kwargs):
        with operation_lock(shared=True):
            return function(*args, **kwargs)
    return guarded


def operation_lock(*, shared):
    # The same account can launch more than one copy or install in another directory.
    # Keep the barrier separate from user-configurable firmware and application caches.
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / ".lumaflash" / "sessions"
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        return slot_lock(root, _DEVICE, shared=shared)
    except OSError as exc:
        raise RuntimeError("无法锁定设备操作，请等待其他窗口结束操作并检查存储权限。") from exc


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
