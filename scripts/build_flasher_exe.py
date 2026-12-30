# -*- coding: utf-8 -*-
"""一键打包独立可双击运行的桌面程序（支持 Windows `.exe` 与 macOS `.app` / `.dmg`）。

用法::

    # Windows:
    "C:\\Program Files\\Python312\\python.exe" scripts\\build_flasher_exe.py

    # macOS:
    python3 scripts/build_flasher_exe.py

    # macOS 本机验证，仅生成 .app，不打包安装镜像或压缩文件
    python3 scripts/build_flasher_exe.py --app-only
"""
from __future__ import annotations

import os
import hashlib
import json
import platform
import plistlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DIST_DIR = REPO / "dist"
BUILD_TMP = REPO / "build_exe_tmp"
EXE_NAME = "LumaFlash"
DESKTOP_VERSION = json.loads((REPO / "scripts/firmware/release.json").read_bytes())["version"]


def _find_macos_usb_dylibs() -> list[Path]:
    """查找 macOS 上已安装的 libusb / libhidapi 动态库，一并打入 .app 供终端用户免配运行。"""
    found: list[Path] = []
    search_dirs = [
        Path("/opt/homebrew/lib"),
        Path("/usr/local/lib"),
        Path("/opt/local/lib"),
    ]
    names = ("libusb-1.0.dylib", "libusb-1.0.0.dylib", "libhidapi.dylib", "libhidapi.0.dylib")
    seen_real: set[str] = set()
    for d in search_dirs:
        if not d.is_dir():
            continue
        for name in names:
            cand = d / name
            if cand.is_file():
                real = str(cand.resolve())
                if real not in seen_real:
                    seen_real.add(real)
                    found.append(cand)
    return found


def _portable_sysconfig(build_dir: Path) -> Path | None:
    """Keep the developer's Python installation path out of the frozen runtime."""
    import importlib
    import sysconfig

    module_name = sysconfig._get_sysconfigdata_name()
    config = importlib.import_module(module_name).build_time_vars
    prefix = sys.base_prefix
    if not prefix or prefix == os.sep or prefix not in repr(config):
        return None
    portable = {k: v.replace(prefix, "/usr/local") if isinstance(v, str) else v
                for k, v in config.items()}
    root = build_dir / "portable-hooks"
    hooks = root / "pre_find_module_path"
    hooks.mkdir(parents=True, exist_ok=True)
    (root / (module_name + ".py")).write_text("build_time_vars = " + repr(portable) + "\n", encoding="utf-8")
    # Redirect only the frozen module. PyInstaller itself still needs the real
    # build paths to locate the interpreter and its dynamic libraries.
    (hooks / ("hook-" + module_name + ".py")).write_text(
        "from pathlib import Path\n\ndef pre_find_module_path(api):\n"
        "    api.search_dirs = [str(Path(__file__).resolve().parents[1])]\n",
        encoding="utf-8",
    )
    return root


def check_resources(paths):
    from scripts.check_compliance import check_registry
    for root in paths:
        for file in root.rglob("*"):
            if file.is_symlink():
                raise ValueError("Unexpected link in application resources")
            if file.is_file():
                check_registry(file.relative_to(root).as_posix(), file.read_bytes())


def check_source_archive(source):
    from scripts.check_compliance import check_registry
    with zipfile.ZipFile(source) as package:
        for name in package.namelist():
            check_registry(name, package.read(name))


def main() -> int:
    sys.path.insert(0, str(REPO))
    from scripts.package_app_updates import core_id
    from studio import artwork
    from flasher.app_release import version_key
    version_key(DESKTOP_VERSION)
    is_mac = sys.platform == "darwin"
    if BUILD_TMP.exists():
        shutil.rmtree(BUILD_TMP, ignore_errors=True)
    BUILD_TMP.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    icon_path = artwork.app_icon(BUILD_TMP, sys.platform)

    # 过滤 keypatch 里纯源码（排除 dev/out/__pycache__/tests 大型非运行文件，仅保留运行所需模块）
    kp_stage = BUILD_TMP / "stage" / "keypatch"
    kp_stage.mkdir(parents=True, exist_ok=True)
    for sub in ("devices", "families"):
        src_sub = REPO / "keypatch" / sub
        dst_sub = kp_stage / sub
        shutil.copytree(
            src_sub,
            dst_sub,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.bak"),
        )
    for pyf in (REPO / "keypatch").glob("*.py"):
        if pyf.name.startswith("verify_"):
            continue
        shutil.copy2(pyf, kp_stage / pyf.name)

    # 收集 studio 运行所需静态与后端资源
    st_stage = BUILD_TMP / "stage" / "studio"
    st_stage.mkdir(parents=True, exist_ok=True)
    artwork.export_web(st_stage / "web-icons")
    shutil.copytree(
        REPO / "studio" / "static",
        st_stage / "static",
        ignore=shutil.ignore_patterns("__pycache__", "*.map"),
    )
    shutil.copyfile(REPO / "scripts/firmware/release.json", st_stage / "firmware_release.json")
    (st_stage / "app_build.json").write_text(
        json.dumps({"version": DESKTOP_VERSION, "core": core_id()}), encoding="ascii")
    for extra_name in ("firmware_library.json",
                       "server.py", "guide.py", "guide_session.py", "fw_official_feed.py",
                       "fw_fetcher.py", "ble_usbc_bridge.py"):
        src = REPO / "studio" / extra_name
        if src.is_file():
            shutil.copy2(src, st_stage / extra_name)

    if sys.platform == "win32":
        # Firmware-backed practice runs out of process. Use this build's
        # CPython host, with only the libraries shipped in this application.
        host = Path(sys.base_prefix) / "python.exe"
        runtime = BUILD_TMP / "stage" / "practice"
        runtime.mkdir()
        shutil.copyfile(host, runtime / "LumaFlashSim.exe")
        (runtime / "LumaFlashSim._pth").write_text(
            "base_library.zip\nstudio\nkeypatch\n.\n", encoding="ascii")
        shutil.copyfile(REPO / "studio" / "practice_worker.py", st_stage / "practice_worker.py")
        # Preserve the source layout used to locate the display adapters.
        for module in (REPO / "studio" / "sim").rglob("*.py"):
            target = st_stage / module.relative_to(REPO / "studio")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(module, target)

    # 收集 ble_bridge 五品牌协议栈（Godox / 智云 / 斯丹德 / 爱图仕 Amaran / 影器 INKEE）
    bb_stage = BUILD_TMP / "stage" / "ble_bridge"
    bb_stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        REPO / "ble_bridge" / "protocols",
        bb_stage / "protocols",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    if (REPO / "ble_bridge" / "gateway.py").is_file():
        shutil.copy2(REPO / "ble_bridge" / "gateway.py", bb_stage / "gateway.py")

    check_resources((kp_stage, st_stage, bb_stage))

    # 严格排除本机环境中体积庞大的无关第三方库，保持产物轻巧
    excludes = [
        "torch", "torchvision", "torchaudio", "ultralytics", "numpy", "scipy",
        "matplotlib", "cv2", "pandas", "sympy", "sklearn", "tensorflow",
        "PyQt5", "PyQt6", "PySide2", "PySide6", "tkinter", "wx", "lxml",
        "keystone", "pefile", "frida", "resvg_py",
        "selenium", "aiohttp", "fastapi", "starlette", "uvicorn", "sqlalchemy",
        "win32com", "pythoncom", "pywintypes",
        "requests", "urllib3", "httpx", "certifi", "beautifulsoup4", "bs4",
        "yaml", "jinja2", "pydantic", "pytest", "unittest", "pydoc", "doctest",
    ]

    data_sep = os.pathsep  # Windows=';', macOS/Linux=':'
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir" if is_mac else "--onefile",
        "--windowed" if is_mac else "--noconsole",
        "--name", EXE_NAME,
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_TMP / "work"),
        "--specpath", str(BUILD_TMP),
        "--paths", str(REPO),
        "--paths", str(REPO / "studio"),
        "--paths", str(REPO / "keypatch"),
        "--paths", str(REPO / "ble_bridge"),
        "--add-data", f"{kp_stage}{data_sep}keypatch",
        "--add-data", f"{st_stage}{data_sep}studio",
        "--add-data", f"{bb_stage}{data_sep}ble_bridge",
        "--hidden-import", "flasher",
        "--hidden-import", "flasher.auto_match",
        "--hidden-import", "flasher.engine",
        "--hidden-import", "flasher.firmware_probe",
        "--hidden-import", "flasher.proto_g1",
        "--hidden-import", "flasher.proto_g2",
        "--hidden-import", "flasher.proto_g3",
        "--hidden-import", "flasher.usb_transport",
        "--hidden-import", "flasher.godox_flash",
        "--hidden-import", "server",
        "--hidden-import", "artwork",
        "--hidden-import", "guide",
        "--hidden-import", "guide_session",
        "--hidden-import", "fw_official_feed",
        "--hidden-import", "flasher.pairing",
        "--hidden-import", "flasher.online",
        "--hidden-import", "flasher.app_updates",
        "--hidden-import", "flasher.firmware_library",
        "--hidden-import", "flasher.library_updates",
        "--hidden-import", "flasher.local_patch",
        "--collect-submodules", "sim",
        "--collect-all", "unicorn",
        "--collect-all", "capstone",
        "--hidden-import", "PIL.Image",
        "--hidden-import", "PIL.ImageDraw",
        "--hidden-import", "PIL.ImageFont",
        "--hidden-import", "fw_fetcher",
        "--hidden-import", "ble_usbc_bridge",
        "--hidden-import", "protocols",
        "--hidden-import", "protocols.crc_utils",
        "--hidden-import", "protocols.x3pro_uart",
        "--hidden-import", "protocols.godox_mesh",
        "--hidden-import", "protocols.amaran_mesh",
        "--hidden-import", "protocols.inkee_gc",
        "--hidden-import", "protocols.zhiyun_zybl",
        "--hidden-import", "protocols.sidande_sis",
        "--hidden-import", "sqlite3",
    ]
    # Only the source files used by isolated display adapters.
    for folder, modules in {
        "ad100pro/emu": "cc2500 core render_screen",
        "ad200pro/sim": "firmware device tracer cc2500 peripherals machine",
        "x3c/emu": "xmc machine demo_x3",
        "x3pros/group_controls": "board",
        "it30pros/gr_scroll": "targets",
        "v100s/gr_controls": "targets",
    }.items():
        for module in modules.split():
            path = REPO / "devices" / folder / (module + ".py")
            cmd += ["--add-data", f"{path}{data_sep}devices/{folder}"]
    # Do not copy any parent directory containing user firmware into the app.
    sys.path[:0] = [str(REPO), str(REPO / "studio"), str(REPO / "keypatch")]
    from guide import PACK, PACK_SHA
    from flasher import firmware_library as library
    complete = library.embedded_path()
    if complete.is_file() or "--offline-library" in sys.argv:
        # Pin the complete published package separately from the legacy change pack.
        library.Embedded().verify_all(personalize=True)
        spec, source = library.pin(), library.source_path()
        library.checked(library.read(source, library.MAX_PACKAGE), spec["sourceSha256"], spec["sourceSize"])
        check_source_archive(source)
        cmd += ["--add-data", f"{complete}{data_sep}changes", "--add-data", f"{source}{data_sep}changes"]
    pack = REPO / "changes" / PACK
    if pack.is_file():
        if pack.stat().st_size > 32 * 1024 * 1024 or hashlib.sha256(pack.read_bytes()).hexdigest() != PACK_SHA:
            raise ValueError("Unrecognized change package")
        cmd += ["--add-data", f"{pack}{data_sep}changes"]
    if is_mac:
        shell = BUILD_TMP / "studio_window.dylib"
        subprocess.run([
            "clang", "-fobjc-arc", "-dynamiclib", "-mmacosx-version-min=11.3",
            "-framework", "Cocoa", "-framework", "WebKit", "-install_name",
            "@rpath/studio_window.dylib", str(REPO / "flasher" / "mac_window.m"),
            "-o", str(shell),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cmd += ["--add-binary", f"{shell}{data_sep}."]
        hooks = _portable_sysconfig(BUILD_TMP)
        if hooks:
            cmd += ["--additional-hooks-dir", str(hooks)]
        cmd += ["--osx-bundle-identifier", "io.github.vailella.lumaflash"]
        cmd += ["--collect-all", "libusb_package"]
        for opt_mod in ("hid", "usb", "usb.core", "usb.util", "usb.backend.libusb1"):
            try:
                __import__(opt_mod)
                cmd += ["--hidden-import", opt_mod]
            except ImportError:
                pass
        for dylib in _find_macos_usb_dylibs():
            cmd += ["--add-binary", f"{dylib}{data_sep}."]

    if sys.platform.startswith("linux"):
        cmd += ["--collect-all", "libusb_package", "--hidden-import", "hid",
                "--hidden-import", "usb.backend.libusb1"]
    if sys.platform == "win32":
        # Keep the one-file distribution but extract importable bytecode
        # alongside its native libraries for the isolated CPython host.
        cmd += ["--debug=noarchive", "--noupx", "--add-data", f"{runtime}{data_sep}."]

    if sys.platform in ("win32", "darwin"):
        cmd += ["--icon", str(icon_path)]
    for mod in excludes:
        cmd += ["--exclude-module", mod]
    cmd.append(str(REPO / "flasher" / "desktop_launcher.py"))

    print("Building desktop client with PyInstaller", flush=True)
    rc = subprocess.call(cmd, cwd=str(REPO), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if rc != 0:
        print(f"[ERROR] PyInstaller failed with exit code {rc}")
        return rc

    if is_mac:
        app_path = DIST_DIR / f"{EXE_NAME}.app"
        arch = platform.machine().lower()
        if app_path.is_dir():
            # Desktop and firmware package releases can advance independently.
            version = DESKTOP_VERSION
            parts = [str(int(n)) for n in version.split(".")]
            plist = app_path / "Contents" / "Info.plist"
            metadata = plistlib.loads(plist.read_bytes())
            metadata["CFBundleShortVersionString"] = ".".join(parts[:3])
            metadata["LSMinimumSystemVersion"] = "11.3"
            icon_name = artwork.install_mac_catalog(
                icon_path, plist.parent / "Resources", metadata["LSMinimumSystemVersion"])
            if icon_name:
                metadata["CFBundleIconName"] = icon_name
            # Keep the day when adding a same-day revision, e.g. 28 becomes 28.1.
            metadata["CFBundleVersion"] = ".".join(parts[2:])
            metadata["CFBundleGetInfoString"] = EXE_NAME + " " + version
            plist.write_bytes(plistlib.dumps(metadata))
            if shutil.which("codesign"):
                subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app_path)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print(f"\n[OK] 已生成 macOS 应用包: {Path(app_path).name}")
            if "--app-only" in sys.argv:
                shutil.rmtree(BUILD_TMP)
                return 0
            # 顺手封装可分发的 .dmg 与 .zip（使用 ditto 保留符号链接与代码签名）
            dmg_path = DIST_DIR / f"{EXE_NAME}-macOS-{arch}.dmg"
            if dmg_path.exists():
                dmg_path.unlink()
            if shutil.which("hdiutil"):
                dmg_stage = BUILD_TMP / "dmg_root"
                dmg_stage.mkdir(parents=True, exist_ok=True)
                shutil.copytree(app_path, dmg_stage / app_path.name, symlinks=True)
                os.symlink("/Applications", dmg_stage / "Applications")
                drc = subprocess.call([
                    "hdiutil", "create", "-volname", EXE_NAME,
                    "-srcfolder", str(dmg_stage),
                    "-ov", "-format", "UDZO", str(dmg_path),
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if drc == 0 and dmg_path.is_file():
                    mb = dmg_path.stat().st_size / (1024 * 1024)
                    print(f"[OK] 已生成 macOS 镜像: {Path(dmg_path).name} ({mb:.2f} MB)")
            zip_path = DIST_DIR / f"{EXE_NAME}-macOS-{arch}.zip"
            if zip_path.exists():
                zip_path.unlink()
            if shutil.which("ditto"):
                zrc = subprocess.call([
                    "ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                    str(app_path), str(zip_path),
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if zrc == 0 and zip_path.is_file():
                    mb_z = zip_path.stat().st_size / (1024 * 1024)
                    print(f"[OK] 已生成 macOS 压缩包: {Path(zip_path).name} ({mb_z:.2f} MB)")
            else:
                zip_base = DIST_DIR / f"{EXE_NAME}-macOS-{arch}"
                zip_out = shutil.make_archive(str(zip_base), "zip", root_dir=str(DIST_DIR), base_dir=app_path.name)
                mb_z = Path(zip_out).stat().st_size / (1024 * 1024)
                print(f"[OK] 已生成 macOS 压缩包: {Path(zip_out).name} ({mb_z:.2f} MB)")
    else:
        exe_path = DIST_DIR / (f"{EXE_NAME}.exe" if sys.platform == "win32" else EXE_NAME)
        if exe_path.is_file():
            mb = exe_path.stat().st_size / (1024 * 1024)
            print(f"\n[OK] 已生成独立可执行文件: {Path(exe_path).name} ({mb:.2f} MB)")

    shutil.rmtree(BUILD_TMP, ignore_errors=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Desktop build failed ({type(exc).__name__})", file=sys.stderr)
        raise SystemExit(getattr(exc, "returncode", 1)) from None
