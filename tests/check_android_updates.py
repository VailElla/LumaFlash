"""Exercise the system installer on a fresh, isolated GitHub-hosted Android emulator."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "android_flasher"
PACKAGE = "io.github.vailella.lumaflash.flasher"
TOOLS = Path(os.environ["ANDROID_HOME"]) / "build-tools/34.0.0"
MANIFEST = "LumaFlash-updates.json"


def command(*args, **kwargs):
    return subprocess.check_output(list(map(str, args)), text=True, **kwargs).strip()


def prepare(work):
    """Sign the actual release APK. Construct a previous build with a fixture transport only."""
    work.mkdir(parents=True, exist_ok=False)
    store = work / "fixture.p12"
    secret = secrets.token_hex(24)
    env = dict(os.environ, LUMAFLASH_STORE_PASSWORD=secret, LUMAFLASH_KEY_PASSWORD=secret)
    command("keytool", "-genkeypair", "-alias", "test", "-keyalg", "RSA", "-keysize", "2048",
            "-validity", "1", "-dname", "CN=OfflineAndroidUpdate", "-storetype", "PKCS12",
            "-keystore", store, "-storepass:env", "LUMAFLASH_STORE_PASSWORD", env=env)

    def sign(source, target):
        command(TOOLS / "apksigner", "sign", "--ks", store, "--ks-key-alias", "test",
                "--ks-pass", "env:LUMAFLASH_STORE_PASSWORD", "--out", target, source, env=env)
        command(TOOLS / "apksigner", "verify", target)

    unsigned = "app/build/outputs/apk/release/app-release-unsigned.apk"
    package = command(TOOLS / "aapt", "dump", "badging", APP / unsigned).splitlines()[0]
    assert f"name='{PACKAGE}'" in package
    version = re.search(r"versionName='([0-9.]+)'", package)[1]
    code = int(re.search(r"versionCode='([0-9]+)'", package)[1])
    assert code > 1
    project = work / "previous"
    project.mkdir()
    (work / "studio").mkdir()
    shutil.copyfile(ROOT / "studio/firmware_library.json", work / "studio/firmware_library.json")
    for name in ("build.gradle.kts", "settings.gradle.kts", "gradle.properties"):
        shutil.copyfile(APP / name, project / name)
    shutil.copytree(APP / "app/src/main", project / "app/src/main")
    build = (APP / "app/build.gradle.kts").read_text()
    build = build.replace(f"versionCode = {code}", "versionCode = 1")
    build = build.replace(f'versionName = "{version}"', 'versionName = "2000.01.01"')
    assert "versionCode = 1" in build and 'versionName = "2000.01.01"' in build
    (project / "app/build.gradle.kts").write_text(build)

    fixtures = project / "app/src/main/assets/update-fixture"
    fixtures.mkdir(parents=True)
    apk = fixtures / f"LumaFlash-{version}-Android.apk"
    sign(APP / unsigned, apk)
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    body = {"schema": "lumaflash-apps-1", "version": version,
            "assets": {"Android": {"size": apk.stat().st_size, "sha256": digest}}}
    command("java", ROOT / "scripts/SignAppUpdate.java", store, "test",
            json.dumps(body), fixtures / MANIFEST, env=env)
    index = [{"tag_name": "apps-" + version, "draft": False, "prerelease": False,
              "assets": [{"name": f} for f in (MANIFEST, apk.name)]}]
    (fixtures / "index.json").write_text(json.dumps(index))
    # No test feed switch or test certificate in the application under test.
    # Only the disposable previous app reads the same signed bytes from assets.
    controller = project / "app/src/main/java" / PACKAGE.replace(".", "/") / "AppUpdateControl.kt"
    original = controller.read_text()
    constructor = 'AppUpdates(File(activity.cacheDir, "app-updates"), BuildConfig.VERSION_NAME, signer)'
    assert original.count(constructor) == 1
    controller.write_text(original.replace(constructor, constructor + """ { uri, consume ->
            val name = if (uri.host == "api.github.com") "index.json" else uri.path.substringAfterLast('/')
            activity.assets.open("update-fixture/" + name).use(consume)
        }"""))
    subprocess.run(["gradle", "--offline", "--no-daemon", ":app:assembleRelease"], cwd=project, check=True)
    sign(project / unsigned, work / "previous.apk")
    spec = json.loads((work / "studio/firmware_library.json").read_bytes())
    with zipfile.ZipFile(apk) as package:
        for kind, expected in [("Firmware", "sha256"), ("Sources", "sourceSha256")]:
            name = f"assets/LumaFlash-{kind}-{spec['version']}.zip"
            assert hashlib.sha256(package.read(name)).hexdigest() == spec[expected]
    with zipfile.ZipFile(ROOT / "changes" / f"LumaFlash-Firmware-{spec['version']}.zip") as library:
        rows = json.loads(library.read("manifest.json"))["targets"]
        target = next(row for row in rows if row["id"] == "ad100")
    (work / "expected.json").write_text(json.dumps({"version": version, "digest": digest,
        "custom": target["pairing_plan"]["test_sha256"], "label": target["model"] + " · " + target["input_version"]}))
    print("Prepared offline upgrade to", version, digest)


def install(work):
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("This test runs only on a GitHub-hosted disposable emulator")

    def adb(*args):
        return command("adb", "-s", "emulator-5554", *args, timeout=45)

    if (adb("shell", "getprop", "ro.boot.qemu") != "1"
            or adb("emu", "avd", "name").splitlines()[0] != "lumaflash-test"
            or PACKAGE in adb("shell", "pm", "list", "packages", PACKAGE)):
        raise RuntimeError("Expected an empty lumaflash-test emulator")
    expected = json.loads((work / "expected.json").read_text())
    adb("shell", "wm", "dismiss-keyguard")
    print(adb("install", work / "previous.apk"))
    adb("shell", "am", "start", "-W", "-n", PACKAGE + "/.MainActivity")

    def tap(packages, labels, *, switch=False, read_only=False, scroll=False, edit=False):
        until = time.monotonic() + 60
        visible = []
        while time.monotonic() < until:
            ui = "/data/local/tmp/lumaflash-window.xml"
            output = adb("shell", "uiautomator", "dump", ui)
            if ui not in output:
                time.sleep(.5)
                continue
            xml = adb("exec-out", "cat", ui)
            if "<hierarchy" not in xml or "</hierarchy>" not in xml:
                time.sleep(.5)
                continue
            tree = ET.fromstring(xml[xml.index("<hierarchy"):xml.index("</hierarchy>") + len("</hierarchy>")])
            visible = []
            for node in tree.iter("node"):
                label = (node.get("text") or node.get("content-desc", "")).casefold()
                package = node.get("package")
                visible.append((package, label, node.get("resource-id")))
                if package not in packages or node.get("enabled") != "true":
                    continue
                if switch:
                    if node.get("checkable") != "true":
                        continue
                    if node.get("checked") == "true":
                        return label
                elif edit:
                    if node.get("class") != "android.widget.EditText":
                        continue
                elif label not in labels:
                    continue
                if read_only:
                    return label
                x1, y1, x2, y2 = map(int, re.findall(r"\d+", node.get("bounds")))
                adb("shell", "input", "tap", (x1 + x2) // 2, (y1 + y2) // 2)
                print("Confirmed", package, label or node.get("resource-id"))
                return label
            if scroll and any(row[0] == PACKAGE for row in visible):
                adb("shell", "input", "swipe", "500", "1550", "500", "1000", "350")
            time.sleep(.5)
        raise TimeoutError(f"Missing {labels} in {visible[:30]}")

    tap({PACKAGE}, {"新版已就绪"})
    if tap({PACKAGE}, {"打开设置", "系统安装"}) == "打开设置":
        tap({"com.android.settings"}, set(), switch=True)
        adb("shell", "input", "keyevent", "BACK")
        tap({PACKAGE}, {"新版已就绪"})
        tap({PACKAGE}, {"系统安装"})
    tap({"com.android.packageinstaller", "com.google.android.packageinstaller"}, {"update", "更新"})
    for _ in range(45):
        if f"versionName={expected['version']}\n" in adb("shell", "dumpsys", "package", PACKAGE):
            installed = adb("shell", "pm", "path", PACKAGE).removeprefix("package:")
            assert re.fullmatch(r"/data/app/[\w=./~-]+/base\.apk", installed)
            assert adb("shell", "sha256sum", installed).split()[0] == expected["digest"]
            print("Verified system-installed version and SHA-256", expected)
            # Only the disposable, empty AVD checked above. No access to a host USB device.
            adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
            adb("shell", "svc", "wifi", "disable")
            adb("shell", "svc", "data", "disable")
            assert adb("shell", "settings", "get", "global", "airplane_mode_on") == "1"
            assert adb("shell", "pm", "clear", PACKAGE) == "Success"
            # After replacement the installer can still own the foreground task.
            # Wait for a real control in the newly installed activity instead of
            # waiting on am's activity transition, which may never report fully drawn.
            adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
            adb("shell", "wm", "dismiss-keyguard")
            adb("shell", "input", "keyevent", "HOME")
            print(adb("shell", "am", "start", "-S", "-n", PACKAGE + "/.MainActivity"))
            tap({PACKAGE}, {"默认 key · d798", "设置完整固件的配对 key"})
            tap({PACKAGE}, set(), edit=True)
            adb("shell", "input", "text", "2867")
            tap({PACKAGE}, {"使用自定义"})
            tap({PACKAGE}, {"离线选择设备"})
            tap({PACKAGE}, {"ad100 pro"})
            tap({PACKAGE}, {expected["label"].casefold()})
            digest = expected["custom"]
            tap({PACKAGE}, {"sha-256  " + digest[:15] + "…" + digest[-7:]}, read_only=True)
            tap({PACKAGE}, {"模拟演练"}, scroll=True)
            tap({PACKAGE}, {"演练结束，未向硬件写入数据。"}, read_only=True)
            print("Fresh, offline Android selection, custom KEY digest and rehearsal passed")
            return
        time.sleep(1)
    raise RuntimeError("System installer did not complete the upgrade")


if __name__ == "__main__":
    {"prepare": prepare, "install": install}[sys.argv[1]](Path(sys.argv[2]).resolve())
