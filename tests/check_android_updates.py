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
import traceback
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


def offline_cases(rows):
    """Exercise distinct mounts with matching base versions, even when search groups them."""
    targets = {row["id"]: row for row in rows}
    names = ["ad100", "v1midn", "v1midf", "v1mids"]
    # Older signed libraries predate C/O. Rehearse both when the pair is present.
    if {"v1midc", "v1mido"} & targets.keys():
        names.extend(("v1midc", "v1mido"))
    cases = []
    for name in names:
        target = targets[name]
        labels = [target["model"]]
        if target["mount"]:
            labels.append(target["mount"] + " 卡口")
        labels.append(target["input_version"])
        cases.append({"id": name, "family": target["family"], "label": " · ".join(labels),
                      "custom": target["pairing_plan"]["test_sha256"]})
    assert len({row["custom"] for row in cases}) == len(cases)
    return cases


def prepare_public(work, previous):
    """Fetch only the signed, public APKs and require a genuine same-signer upgrade."""
    from check_packaged_updates import DESKTOP_VERSION, published_asset
    from flasher import app_payload, app_release, release_contract

    previous = release_contract.published_version(previous)
    assert app_release.version_key(previous) < app_release.version_key(DESKTOP_VERSION)
    certificates = []
    codes = []
    for version, filename in ((previous, "previous.apk"), (DESKTOP_VERSION, "published.apk")):
        asset, _, url = published_asset(version, "Android")
        apk = work / filename
        apk.write_bytes(app_payload.checked(app_release.get(url, asset.size), asset))
        verified = command(TOOLS / "apksigner", "verify", "--print-certs", apk)
        certificate, = re.findall(r"Signer #\d+ certificate SHA-256 digest: ([a-f0-9]{64})", verified)
        certificates.append(certificate)
        package = command(TOOLS / "aapt", "dump", "badging", apk).splitlines()[0]
        assert f"name='{PACKAGE}'" in package and f"versionName='{version}'" in package
        codes.append(int(re.search(r"versionCode='([0-9]+)'", package)[1]))
        print("Verified public APK", asset.name, asset.sha256, certificate)
    assert certificates[0] == certificates[1] and codes[0] < codes[1]
    write_expected(work, work / "published.apk", DESKTOP_VERSION, published=True)


def copy_build_inputs(work):
    """Mirror the relative paths used by the disposable app's Gradle project."""
    for name in ("scripts/firmware/release.json", "studio/firmware_library.json",
                 "studio/static/messages.json"):
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    shared = Path("android_shared/src/main/kotlin")
    shutil.copytree(ROOT / shared, work / shared)


def prepare(work):
    """Use public APKs on request. The default tests an application update with disposable signing."""
    work.mkdir(parents=True, exist_ok=False)
    if previous := os.getenv("LUMAFLASH_TEST_PUBLISHED_FROM"):
        return prepare_public(work, previous)
    if os.getenv("LUMAFLASH_TEST_PUBLISHED_LIBRARY"):
        raise ValueError("A public data replay requires the published_from app version")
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
    copy_build_inputs(work)
    for name in ("build.gradle.kts", "settings.gradle.kts", "gradle.properties"):
        shutil.copyfile(APP / name, project / name)
    shutil.copytree(APP / "app/src/main", project / "app/src/main")
    build = (APP / "app/build.gradle.kts").read_text()
    build = build.replace("versionCode = releaseCode", "versionCode = 1")
    build = build.replace("versionName = calendarVersion", 'versionName = "2000.01.01"')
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
    write_expected(work, apk, version, published=False)


def write_expected(work, apk, version, *, published):
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    spec = json.loads((ROOT / "studio/firmware_library.json").read_bytes())
    with zipfile.ZipFile(apk) as package:
        assert json.loads(package.read("assets/firmware_library.json")) == spec
        for kind, expected in [("Firmware", "sha256"), ("Sources", "sourceSha256")]:
            name = f"assets/LumaFlash-{kind}-{spec['version']}.zip"
            assert hashlib.sha256(package.read(name)).hexdigest() == spec[expected]
    with zipfile.ZipFile(ROOT / "changes" / f"LumaFlash-Firmware-{spec['version']}.zip") as library:
        rows = json.loads(library.read("manifest.json"))["targets"]
    expected = {"version": version, "digest": digest, "cases": offline_cases(rows), "published": published}
    if published and (data_version := os.getenv("LUMAFLASH_TEST_PUBLISHED_LIBRARY")):
        from check_packaged_updates import published_catalog
        catalog = published_catalog(data_version)
        updated = offline_cases(catalog.targets.values())
        changed = [case for case in updated if case not in expected["cases"]]
        expected["data"] = {"version": data_version, "seed": spec["version"], "case": (changed or updated)[0]}
    (work / "expected.json").write_text(json.dumps(expected))
    print("Prepared offline upgrade to", version, digest)


def app_labels(labels, messages):
    """Return the original control for either language. Preserve model and digest text."""
    accepted = {label: label for label in labels}
    for label in labels:
        if label in messages:
            accepted[messages[label]] = label
        for key in ("默认 key ·", "离线固件库 ·", "卡口"):
            if key in label:
                accepted[label.replace(key, messages[key])] = label
    return accepted


def control_label(node, accepted, *, allow_description):
    """A button can expose both a short caption and a separate accessible name."""
    text = node.get("text", "").casefold()
    description = node.get("content-desc", "").casefold()
    if text in accepted or not allow_description:
        return text
    return description if description in accepted else text


def failure_summary(error):
    """Only expose the exception class and script line numbers in public CI."""
    lines = [str(frame.lineno) for frame in traceback.extract_tb(error.__traceback__)
             if frame.filename == __file__]
    return " ".join(["ANDROID_FAILURE", type(error).__name__, *lines])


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
    messages = {key.casefold(): value.casefold() for key, value in
                json.loads((ROOT / "studio/static/messages.json").read_text()).items()}
    adb("shell", "wm", "dismiss-keyguard")
    print(adb("install", work / "previous.apk"))

    def tap(packages, labels, *, switch=False, read_only=False, scroll=False, edit=False, timeout=60, report=False):
        accepted = app_labels(labels, messages) if packages == {PACKAGE} else {key: key for key in labels}
        until = time.monotonic() + timeout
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
            if time.monotonic() >= until:
                break
            visible = []
            if report:
                print("Library status", [node.get("text") for node in tree.iter("node")
                                         if node.get("package") == PACKAGE and node.get("text")][:20])
                report = False
            for node in tree.iter("node"):
                label = control_label(node, accepted, allow_description=not read_only)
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
                elif label not in accepted:
                    continue
                if read_only:
                    return accepted[label]
                x1, y1, x2, y2 = map(int, re.findall(r"\d+", node.get("bounds")))
                adb("shell", "input", "tap", (x1 + x2) // 2, (y1 + y2) // 2)
                print("Confirmed", package, label or node.get("resource-id"))
                return accepted.get(label, label)
            if scroll and any(row[0] == PACKAGE for row in visible):
                adb("shell", "input", "swipe", "500", "1550", "500", "1000", "350")
            time.sleep(.5)
        texts = [text for package, text, _ in visible if text and package in packages]
        raise TimeoutError(f"Missing {labels} in {texts[:35]}")

    if expected["published"]:
        # The release APKs have no test transport. Test the actual Android package
        # manager's upgrade decision independently of GitHub's anonymous quota.
        print(adb("install", "-r", work / "published.apk"))
    else:
        adb("shell", "am", "start", "-W", "-n", PACKAGE + "/.MainActivity")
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
            if "data" in expected:
                stage_public_data(adb, tap, expected["data"]["seed"])
                print("Public APK staged the signed data update before restart")
            # Only the disposable, empty AVD checked above. No access to a host USB device.
            adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
            adb("shell", "svc", "wifi", "disable")
            adb("shell", "svc", "data", "disable")
            assert adb("shell", "settings", "get", "global", "airplane_mode_on") == "1"
            break
        time.sleep(1)
    else:
        raise RuntimeError("System installer did not complete the upgrade")

    if update := expected.get("data"):
        launch(adb)
        tap({PACKAGE}, {"固件更新已就绪"})
        tap({PACKAGE}, {"启用新固件库"})
        version_label = {"离线固件库 · " + update["version"]}
        tap({PACKAGE}, version_label, read_only=True)
        launch(adb)
        tap({PACKAGE}, version_label, read_only=True)
        rehearse(adb, tap, update["case"])
        print("Retained the activated public library after offline restart", update["version"])
    for case in expected["cases"]:
        assert adb("shell", "settings", "get", "global", "airplane_mode_on") == "1"
        first_control_deadline = launch(adb, fresh=True)
        rehearse(adb, tap, case, first_control_deadline=first_control_deadline)
        print("Fresh, offline Android selection, custom KEY digest and rehearsal passed", case["label"])


def active_network(dump):
    # A LISTEN request contains VALIDATED even in airplane mode. Read only
    # the capabilities of the active default network, never subscriptions.
    match = re.search(r"Active default network:\s*(\d+)", dump)
    if not match:
        return "offline"
    name = "NetworkAgentInfo{network{" + match[1] + "}"
    for line in dump.splitlines():
        if line.strip().startswith(name):
            return "validated" if "VALIDATED" in line and " CONNECTED " in line else "unvalidated"
    return "unknown"


def stage_public_data(adb, tap, installed):
    # A freshly booted emulator may not have obtained its network when the app
    # makes the automatic check. Retry from the actual control, once.
    adb("shell", "cmd", "connectivity", "airplane-mode", "disable")
    adb("shell", "svc", "wifi", "enable")
    adb("shell", "svc", "data", "enable")
    for _ in range(30):
        network = active_network(adb("shell", "dumpsys", "connectivity"))
        if network == "validated":
            break
        time.sleep(1)
    print("AVD default network:", network)
    launch(adb)
    ready = "固件更新已就绪"
    try:
        tap({PACKAGE}, {ready}, read_only=True, timeout=35)
    except TimeoutError as error:
        print("Automatic check did not finish", error)
        current = "离线固件库 · " + installed
        if tap({PACKAGE}, {ready, current}, read_only=True) == ready:
            return
        tap({PACKAGE}, {current})
        tap({PACKAGE}, {"检查更新"}, report=True)
        tap({PACKAGE}, {ready}, read_only=True)


def activity_states(dump):
    """Pair each API 34 history record with its own lifecycle state."""
    records = re.split(r"(?m)^\s*\* Hist\s+#\d+: ", dump)[1:]
    states = []
    for record in records:
        owner = re.match(r"ActivityRecord\{\S+ u\d+ (\S+/\S+) ", record)
        state = re.findall(r"(?m)^\s*state=([A-Z_]+)\b", record)
        if not owner or len(state) != 1:
            return []  # An incomplete dump cannot establish that Home is ready.
        states.append((owner[1], state[0]))
    return states


def home_in_focus(dump, component, *, cleared=False):
    launcher, _, _ = component.partition("/")
    focus = next((line for line in dump.splitlines() if "mCurrentFocus=" in line), "")
    states = activity_states(dump)
    resumed = [owner for owner, state in states if state == "RESUMED"]
    old = [state for owner, state in states if owner.startswith(PACKAGE + "/")]
    return (f" {launcher}/" in focus and resumed == [component]
            and (not old if cleared else all(state in {"STOPPED", "DESTROYED"} for state in old)))


def app_windows_gone(dump):
    # API 34 also dumps SnapshotCache.topApp and other historical references.
    # Look only at live/queued WindowState records and their actual owner.
    # A visible Home always has a window. An empty/failed dump proves nothing.
    if not re.search(r"(?m)^[ \t]*Window #\d+ Window\{[0-9a-f]+ u\d+ .+\}:$", dump):
        return False
    for line in dump.splitlines():
        if PACKAGE not in line:
            continue
        if (re.match(r"\s*(?:(?:Window|Removing|Destroy|Resizing|Waiting) )?#\d+ Window\{", line)
                and re.search(rf"(?<![\w.]){re.escape(PACKAGE)}(?![\w.])", line)):
            return False
        if re.match(r"\s*mOwnerUid=", line) and f"package={PACKAGE}" in line.split():
            return False
    return True


def wait_for_disposed_task(adb, component):
    # API 34 may run a 1 s deferred remove-task process kill after the old
    # ActivityRecord disappears. Keep Home focused with no remaining app
    # activity, window or process for a full interval past that deadline.
    deadline = time.monotonic() + 10
    quiet_since = None
    home_ready = windows_clear = False
    process = None
    while time.monotonic() < deadline:
        activities = adb("shell", "dumpsys", "activity", "activities")
        windows = adb("shell", "dumpsys", "window", "windows")
        process = adb("shell", f"pidof {PACKAGE} || true")
        now = time.monotonic()
        home_ready = home_in_focus(activities, component, cleared=True)
        windows_clear = app_windows_gone(windows)
        if home_ready and windows_clear and not process:
            if quiet_since is None:
                quiet_since = now
            elif now - quiet_since >= 1.25 and now < deadline:
                return
        else:
            quiet_since = None
        time.sleep(.25)
    # Distinct lines keep the public, line-number-only failure summary useful.
    if not home_ready:
        raise TimeoutError("Old Android task did not clear and settle at Home")
    if not windows_clear:
        raise TimeoutError("Android window cleanup was not confirmed")
    if process:
        raise TimeoutError("Old Android process did not exit")
    raise TimeoutError("Android cleanup did not stay quiet for the full interval")


def foreground_frame(activities, windows):
    component = re.escape(PACKAGE) + "/" + rf"(?:{re.escape(PACKAGE)})?\.MainActivity"
    focus = re.search(rf"(?m)^[ \t]*mCurrentFocus=Window\{{([0-9a-f]+) u0 {component}\}}[ \t]*$",
                      activities)
    if not focus or (PACKAGE + "/.MainActivity", "RESUMED") not in activity_states(activities):
        return False
    for window in re.split(r"(?m)^[ \t]*Window #\d+ Window\{", windows)[1:]:
        if window.startswith(focus[1] + " "):
            return ("ty=BASE_APPLICATION" in window and "mDrawState=HAS_DRAWN" in window
                    and "mHasSurface=true isReadyForDisplay()=true" in window)
    return False


def startup_diagnostics(adb):
    # Capture narrow lifecycle/draw evidence, not UI text, device state or full logs.
    lifecycle = re.compile(r"\b(?:am_proc_start|am_kill|am_anr|am_crash|am_process_start_timeout|"
                           r"wm_on_create_called|wm_on_resume_called|wm_activity_launch_time)\s*:")
    for args in (("shell", f"pidof {PACKAGE} || true"),
                 ("logcat", "-b", "events", "-d", "-t", "500"),
                 ("logcat", "-b", "system", "-d", "-t", "500")):
        try:
            for line in adb(*args).splitlines():
                if line.isdecimal() or (PACKAGE in line and (lifecycle.search(line)
                        or "Destroy timeout of remove-task" in line or "Displayed " in line)):
                    print(line[:400])
        except (OSError, subprocess.SubprocessError):
            pass  # Diagnostics cannot replace or obscure the original failure.


def launch(adb, *, fresh=False):
    # Clearing a foreground activity while its dialog is exiting can strand
    # the next launch on the Android 14 splash screen. Hand focus to Home first.
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    adb("shell", "wm", "dismiss-keyguard")
    home = adb("shell", "cmd", "package", "resolve-activity", "--brief",
               "-a", "android.intent.action.MAIN", "-c", "android.intent.category.HOME")
    component = home.strip().split("\n")[-1]
    launcher, sep, _ = component.partition("/")
    if not sep or not launcher or launcher == PACKAGE:
        raise RuntimeError(f"Unable to resolve Home: {home}")
    adb("shell", "input", "keyevent", "HOME")
    for _ in range(40):
        # Focus moves to Home before the old activity has finished stopping.
        # Wait for the transition to finish before clearing the previous task.
        dump = adb("shell", "dumpsys", "activity", "activities")
        if home_in_focus(dump, component):
            break
        time.sleep(.25)
    else:
        raise TimeoutError("Home did not settle before the Android app reset")
    if fresh:
        if adb("shell", "pm", "clear", PACKAGE) != "Success":
            raise RuntimeError("Could not clear the disposable emulator's app data")
    else:
        adb("shell", "am", "force-stop", PACKAGE)
    if not fresh:
        print(adb("shell", "am", "start", "-n", PACKAGE + "/.MainActivity"))
        return None
    try:
        wait_for_disposed_task(adb, component)
        # First draw and first visible control share the existing 60 s budget.
        deadline = time.monotonic() + 60
        print(adb("shell", "am", "start", "-n", PACKAGE + "/.MainActivity"))
        while time.monotonic() < deadline:
            activities = adb("shell", "dumpsys", "activity", "activities")
            windows = adb("shell", "dumpsys", "window", "windows")
            if foreground_frame(activities, windows) and time.monotonic() < deadline:
                return deadline
            time.sleep(.25)
        raise TimeoutError("Android app did not draw its foreground window after one cold start")
    except (OSError, subprocess.SubprocessError):
        startup_diagnostics(adb)
        raise


def rehearse(adb, tap, case, *, first_control_deadline=None):
    # Published replays can install older clients; current clients label the source.
    labels = {"默认 key", "默认 key · d789", "设置完整固件的配对 key", "完整固件 · 默认 key"}
    if first_control_deadline is None:
        tap({PACKAGE}, labels)
    else:
        try:
            tap({PACKAGE}, labels, timeout=max(0, first_control_deadline - time.monotonic()))
        except TimeoutError:
            startup_diagnostics(adb)
            raise
    tap({PACKAGE}, set(), edit=True)
    adb("shell", "input", "text", "2867")
    tap({PACKAGE}, {"使用自定义"})
    tap({PACKAGE}, {"离线选择设备"})
    # Limit the list to the intended target, including mounts below the fold.
    # Still require separate family and board selections and the exact digest.
    tap({PACKAGE}, set(), edit=True)
    adb("shell", "input", "text", case["id"])
    tap({PACKAGE}, {case["family"].casefold()})
    tap({PACKAGE}, {case["label"].casefold()})
    digest = case["custom"]
    tap({PACKAGE}, {"sha-256  " + digest[:15] + "…" + digest[-7:]}, read_only=True, scroll=True)
    tap({PACKAGE}, {"模拟演练"}, scroll=True)
    tap({PACKAGE}, {"演练结束，未向硬件写入数据。"}, read_only=True)
    print("Rehearsed", case["label"], digest)


if __name__ == "__main__":
    try:
        {"prepare": prepare, "install": install}[sys.argv[1]](Path(sys.argv[2]).resolve())
    except Exception as error:
        print(failure_summary(error), flush=True)
        raise
