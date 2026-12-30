# -*- coding: utf-8 -*-
"""LumaFlash.exe — Godox G1/G2/G3 免导出全系一键刷固件独立桌面入口。

双击直接运行（无黑框、零 Python/驱动配置依赖）：
1. 自动探测可写数据目录（优先 .exe 所在目录；若位于只读位置则退至 %LOCALAPPDATA%\\OpenFlashStudio）；
2. 在本机 127.0.0.1 动态监听空闲端口启动 LumaFlash Studio + G1/G2/G3 刷机引擎；
3. macOS 使用独立的 LumaFlash 窗口，支持从 Finder 或程序坞再次打开；Windows 优先以 系统自带 Edge / Chrome 独立 App 窗口（无地址栏）直达「G1-G3 一键直刷」页面，
   无 Chromium 浏览器时自动退回系统默认浏览器；
4. 自动监听页面心跳：关闭桌面窗口后自动优雅退出（若正在刷写芯片则严格保护，绝不中途终止）；
5. 也支持直接命令行用法：`LumaFlash.exe --cli scan|inspect|flash|pack-v2 ...`
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from urllib.parse import urlencode


def _ensure_std_streams() -> None:
    """PyInstaller --noconsole (GUI 子系统) 下 sys.stdout/stderr 为 None，重定向防崩溃。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _choose_data_dir() -> str:
    """确定可写数据根目录（存放 devices/ 原版固件缓存与 builds/）。"""
    env_dir = os.environ.get("GODOX_DATA_DIR")
    if env_dir:
        os.makedirs(env_dir, exist_ok=True)
        return env_dir

    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        # macOS .app 包内路径为 Foo.app/Contents/MacOS/Foo，切忌把用户数据写进 .app 内部
        if sys.platform == "darwin":
            app_parent = os.path.dirname(os.path.dirname(os.path.dirname(exe_dir)))
            for cand in (app_parent, os.path.dirname(app_parent)):
                if os.path.isdir(os.path.join(cand, "devices")) and os.access(cand, os.W_OK):
                    return cand
            mac_dir = os.path.expanduser("~/Library/Application Support/OpenFlashStudio")
            os.makedirs(mac_dir, exist_ok=True)
            return mac_dir

        # Windows / Linux：如果 exe 放在仓库根目录或 dist/ 下，优先复用旁边的 devices/
        for cand in (exe_dir, os.path.dirname(exe_dir)):
            if os.path.isdir(os.path.join(cand, "devices")) and os.access(cand, os.W_OK):
                return cand
        # 否则测试 exe 所在目录是否可写
        try:
            probe = os.path.join(exe_dir, ".godox_write_test")
            with open(probe, "wb") as fh:
                fh.write(b"1")
            os.remove(probe)
            return exe_dir
        except OSError:
            pass
        fallback = os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share") or tempfile.gettempdir(),
            "OpenFlashStudio",
        )
        os.makedirs(fallback, exist_ok=True)
        return fallback

    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _find_chromium_app_browser() -> str | None:
    """查找系统自带 Edge 或 Chrome，用于以独立桌面应用窗口打开（无地址栏/标签栏）。"""
    if sys.platform == "darwin":
        return None
    if sys.platform != "win32":
        return shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("microsoft-edge")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return shutil.which("msedge") or shutil.which("chrome")


def _open_desktop_window(url: str, data_dir: str) -> bool:
    """尝试以独立桌面 App 窗口打开；失败时退回默认浏览器。"""
    browser = _find_chromium_app_browser()
    if browser:
        profile_dir = os.path.join(tempfile.gettempdir(), "OpenFlashStudio_EdgeProfile")
        cmd = [
            browser,
            f"--app={url}",
            "--window-size=1280,860",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        try:
            creationflags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
            subprocess.Popen(cmd, creationflags=creationflags)
            return True
        except OSError:
            pass
    webbrowser.open(url)
    return False


def _open_external(url: str) -> bool:
    """Ask the OS to open a Studio-approved project link outside the app window."""
    if sys.platform == "win32":
        os.startfile(url)
        return True
    if sys.platform == "darwin":
        try:
            return subprocess.run(["/usr/bin/open", url], timeout=10).returncode == 0
        except subprocess.TimeoutExpired:
            return False
    return webbrowser.open(url)


def _writing(httpd) -> bool:
    manager = getattr(httpd, "_flasher_manager", None)
    active = getattr(manager, "_active_job_id", None)
    job = manager.get_job(active) if active else None
    return bool(job and job.status in ("queued", "running"))


def _run_mac(httpd, url: str) -> None:
    """Run the bundled Cocoa window on the main thread, independent of tab timers."""
    import ctypes
    from pathlib import Path

    library = Path(sys._MEIPASS) / "studio_window.dylib"
    shell = ctypes.CDLL(str(library))
    check = ctypes.CFUNCTYPE(ctypes.c_int)
    from flasher.language import catalog_path
    shell.systemLanguage.restype = ctypes.c_char_p
    language = httpd.desktop_language
    language.system = (shell.systemLanguage() or b"").decode()
    shell.changeLanguage.argtypes = [ctypes.c_int]
    shell.changeLanguage.restype = None
    language.changed = shell.changeLanguage
    shell.runStudio.argtypes = [ctypes.c_char_p, check, ctypes.c_char_p, ctypes.c_int]
    shell.runStudio.restype = None
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        shell.runStudio(url.encode(), check(lambda: int(_writing(httpd))),
                        os.fsencode(catalog_path()), language.current == "en")
    finally:
        httpd.shutdown()


def main(argv: list[str] | None = None) -> int:
    _ensure_std_streams()
    args = list(sys.argv[1:] if argv is None else argv)

    # 配置环境与路径（必须在导入 studio / keypatch 之前执行）
    data_dir = _choose_data_dir()
    os.environ["GODOX_DATA_DIR"] = data_dir
    os.environ.setdefault("LUMAFLASH_CACHE_DIR", os.path.join(data_dir, ".local", "firmware"))

    bundle_root = getattr(sys, "_MEIPASS", None) or os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))
    )
    for p in (bundle_root, os.path.join(bundle_root, "keypatch"), os.path.join(bundle_root, "studio")):
        if p not in sys.path:
            sys.path.insert(0, p)

    # 支持命令行直调模式（LumaFlash.exe --cli scan / flash ...）
    if args and args[0] == "--cli":
        from flasher.godox_flash import main as cli_main
        return cli_main(args[1:])

    updates = None
    acknowledge = None
    if getattr(sys, "frozen", False) and "--no-update" not in args:
        from flasher.app_updates import from_bundle, startup_receipt
        updates = from_bundle()
        expected = os.environ.pop("LUMAFLASH_START_VERSION", "")
        ticket = os.environ.pop("LUMAFLASH_START_TICKET", "")
        if expected and (not updates or expected != updates.current):
            return 1
        if expected:
            acknowledge = startup_receipt(updates.root, ticket)
        if updates and updates.boot(args, handoff=bool(expected)):
            return 0

    # 支持无头测试模式（--port 0 --no-open）用于自动化验收
    port = 0
    open_ui = True
    default_view = "home"
    i = 0
    while i < len(args):
        if args[i] == "--port" and i + 1 < len(args):
            port = int(args[i + 1])
            i += 2
        elif args[i] == "--no-open":
            open_ui = False
            i += 1
        elif args[i] == "--view" and i + 1 < len(args):
            default_view = args[i + 1]
            i += 2
        else:
            i += 1

    import server as studio_server  # noqa: E402

    builds_dir = os.path.join(data_dir, "builds")
    httpd = studio_server.make_server("127.0.0.1", port, builds_dir=builds_dir)
    httpd.app_updates = updates
    query = {"view": default_view}
    if open_ui:
        httpd.open_external = _open_external
        query["desktop"] = "1"
    if open_ui and (sys.platform == "win32" or (sys.platform == "darwin" and getattr(sys, "frozen", False))):
        from flasher.language import DesktopLanguage, windows_language
        httpd.desktop_language = DesktopLanguage(data_dir, windows_language() if sys.platform == "win32" else "")
    if acknowledge:
        if open_ui:
            httpd.app_started = acknowledge
        else:
            acknowledge()
    if updates and open_ui:
        from flasher.app_release import StartupIndex
        startup = StartupIndex()
        updates.check(startup)
        import fw_official_feed
        try:
            library = fw_official_feed.library()
            if library:
                library.check(startup)
        except (OSError, ValueError, KeyError, TypeError):
            # An invalid local package must not block file import or silently use the network.
            pass
    actual_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/?{urlencode(query)}"

    # 仅在打开了桌面窗口时启用空闲自动退出看门狗（窗口关闭后 ~5 秒优雅退出；刷写中绝不退出）
    stop_event = threading.Event()

    def _watchdog() -> None:
        while not stop_event.wait(1.0):
            # 如果有正在执行的刷写任务，绝对禁止退出
            if _writing(httpd):
                continue

            now = time.monotonic()
            last_ping = getattr(httpd, "_last_client_ping", 0.0)
            bye_at = getattr(httpd, "_client_bye_at", 0.0)
            started = getattr(httpd, "_desktop_started_at", now)

            if bye_at > 0 and (now - bye_at) >= 3.5 and last_ping < bye_at:
                httpd.shutdown()
                return
            # 兼容 Chromium/Edge 最小化或后台标签 60s 定时器节流：空闲心跳超时设为 180 秒，避免误杀仍在打开的窗口
            if last_ping > 0 and (now - last_ping) >= 180.0:
                httpd.shutdown()
                return
            # 兜底：若窗口一直未能连上，3 分钟后自动退出防滞留
            if last_ping == 0 and (now - started) >= 180.0:
                httpd.shutdown()
                return

    if open_ui and sys.platform == "darwin" and getattr(sys, "frozen", False):
        try:
            _run_mac(httpd, url)
        finally:
            httpd.server_close()
        return 0
    if open_ui:
        threading.Thread(target=_watchdog, daemon=True).start()
        threading.Timer(0.25, lambda: _open_desktop_window(url, data_dir)).start()
    else:
        print(f"READY {url}", flush=True)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        err_log = os.path.join(tempfile.gettempdir(), "OpenFlashStudio_error.log")
        try:
            with open(err_log, "w", encoding="utf-8") as fh:
                fh.write(f"Startup failed ({type(exc).__name__})\n")
        except OSError:
            pass
        if sys.platform == "win32":
            try:
                import ctypes
                from flasher.language import startup_error
                title, message = startup_error(os.environ.get("GODOX_DATA_DIR") or tempfile.gettempdir(), err_log)
                ctypes.windll.user32.MessageBoxW(
                    0,
                    message, title,
                    0x10,
                )
            except Exception:
                pass
        raise SystemExit(1)
