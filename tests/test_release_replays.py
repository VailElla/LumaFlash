"""No network calls. Exercise the post-publication checks for unmodified clients."""
import json
import os
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, call, patch

import check_packaged_updates as packaged
with patch.dict(os.environ, {"ANDROID_HOME": os.environ.get("ANDROID_HOME", ".")}):
    from check_android_updates import (PACKAGE, active_network, app_labels, app_windows_gone, control_label,
                                       copy_build_inputs, failure_summary, foreground_frame, launch,
                                       offline_cases, rehearse, wait_for_disposed_task)


HOME = "com.android.launcher3/.uioverrides.QuickstepLauncher"
MAIN = PACKAGE + "/.MainActivity"


def activities(*records, focus="com.android.launcher3/com.android.launcher3.uioverrides.QuickstepLauncher"):
    # Reduced from API 34 dumpsys activity activities. Summary lines also
    # mention ActivityRecord but only Hist entries own lifecycle states.
    lines = [f"  topResumedActivity=ActivityRecord{{abc u0 {HOME} t7}}"]
    for i, (owner, state) in enumerate(records):
        lines.append(f"    * Hist  #{i}: ActivityRecord{{abc{i} u0 {owner} t7}}")
        if state:
            lines.append(f"      state={state} delayedResume=false finishing=false")
    lines.append(f"  mCurrentFocus=Window{{123 u0 {focus}}}")
    return "\n".join(lines)


def app_window(draw="HAS_DRAWN", token="123", title=MAIN, kind="BASE_APPLICATION"):
    return (f"  Window #0 Window{{{token} u0 {title}}}:\n"
            f"    mAttrs={{ty={kind}}}\n"
            "    mHasSurface=true isReadyForDisplay()=true\n"
            f"    mDrawState={draw}\n")


class PublishedReplays(TestCase):
    def test_disposable_build_includes_shared_sources_and_localized_controls(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            copy_build_inputs(root)
            self.assertTrue((root / "android_shared/src/main/kotlin/io/github/vailella/lumaflash/V100Image.kt").is_file())
            self.assertFalse((root / "changes").exists())
            catalog = json.loads((root / "studio/static/messages.json").read_text())
        messages = {key.casefold(): value.casefold() for key, value in catalog.items()}
        controls = {"打开设置", "系统安装", "默认 key · d789", "v1mid · n 卡口 · v1.00", "离线选择设备"}
        mapped = app_labels(controls, messages)
        self.assertEqual(mapped["open settings"], "打开设置")
        self.assertEqual(mapped["install"], "系统安装")
        self.assertEqual(mapped["default key · d789"], "默认 key · d789")
        self.assertEqual(mapped["v1mid · n mount · v1.00"], "v1mid · n 卡口 · v1.00")
        self.assertNotIn("v1mid · f mount · v1.00", mapped)
        self.assertEqual(mapped["离线选择设备"], mapped["select offline"])
        node = {"text": "Default…", "content-desc": "Set full firmware pairing key"}
        controls = app_labels({"设置完整固件的配对 key"}, messages)
        self.assertEqual(controls[control_label(node, controls, allow_description=True)], "设置完整固件的配对 key")
        self.assertNotIn(control_label(node, controls, allow_description=False), controls)

    def test_android_public_failure_summary_omits_device_and_exception_text(self):
        try:
            offline_cases([{"id": "private-device"}])
        except KeyError as error:
            self.assertRegex(failure_summary(error), r"^ANDROID_FAILURE KeyError [0-9]+$")
        else:
            self.fail("Missing rehearsal targets must fail")

    def test_android_rehearsal_filter_preserves_individual_mounts(self):
        ids = ["ad100", "v1midn", "v1midf", "v1mids", "v1midc", "v1mido"]
        rows = [{"id": name, "family": "AD100 Pro" if i == 0 else "V1mid",
                 "mount": name[-1].upper() if i else "", "model": name, "input_version": "V1.00",
                 "pairing_plan": {"test_sha256": f"{i:064x}"}} for i, name in enumerate(ids)]
        for name, case in zip(ids, offline_cases(rows), strict=True):
            adb, tap = Mock(), Mock()
            rehearse(adb, tap, case)
            adb.assert_called_with("shell", "input", "text", name)
            tap.assert_any_call({PACKAGE}, {case["label"].casefold()})

    @patch("check_android_updates.time.sleep")
    @patch("check_android_updates.wait_for_disposed_task")
    def test_only_clear_after_home_takes_focus_and_only_on_fresh_installs(self, disposed, delay):
        home = (HOME, "RESUMED")
        dumps = [
            activities(home, focus=MAIN),
            activities(home, (MAIN, "PAUSED")),
            activities(home, (MAIN, "STOPPING")),
            activities(home, (MAIN, "STOPPED"), ("other/.Activity", "INITIALIZING")),
        ]
        for fresh in (True, False):
            with self.subTest(fresh=fresh):
                delay.reset_mock()
                disposed.reset_mock()
                following = [activities((MAIN, "RESUMED"), focus=MAIN), app_window()] if fresh else []
                adb = Mock(side_effect=["", "", "priority=0\n" + HOME, "", *dumps, "Success", "Starting", *following])
                deadline = launch(adb, fresh=fresh)
                if fresh:
                    disposed.assert_called_once_with(adb, HOME)
                    self.assertGreater(deadline, 0)
                else:
                    disposed.assert_not_called()
                    self.assertIsNone(deadline)
                self.assertEqual(delay.call_count, 3)
                stop = call("shell", "pm", "clear", PACKAGE) if fresh else call("shell", "am", "force-stop", PACKAGE)
                self.assertEqual(adb.call_args_list[3:], [
                    call("shell", "input", "keyevent", "HOME"),
                    *[call("shell", "dumpsys", "activity", "activities")] * 4,
                    stop, call("shell", "am", "start", "-n", MAIN),
                    *([call("shell", "dumpsys", "activity", "activities"),
                       call("shell", "dumpsys", "window", "windows")] if fresh else [])])

    def test_window_cleanup_requires_real_windows_and_rejects_lingering_owners(self):
        home = app_window(title=HOME)
        self.assertTrue(app_windows_gone(home))
        self.assertTrue(app_windows_gone(home + app_window(title=PACKAGE + ".other/.MainActivity")))
        for dump in ("", "Can't find service: window", home + app_window(),
                     home + app_window(title="Splash Screen " + PACKAGE),
                     home + f"  Destroy #0 Window{{afe u0 {MAIN} EXITING}}\n",
                     home + "  Window #1 Window{abc u0 Dialog}:\n"
                            f"    mOwnerUid=10124 showForAllUsers=false package={PACKAGE} appop=NONE\n"):
            with self.subTest(dump=dump):
                self.assertFalse(app_windows_gone(dump))

    def test_cached_task_after_pm_clear_allows_one_cold_start_after_quiet_interval(self):
        now = [0.0]
        home = activities((HOME, "RESUMED"))
        windows = (app_window(title=HOME) + "  SnapshotCache Task\n    Entry token=7\n"
                   f"      topApp=ActivityRecord{{abc u0 {MAIN} t7}}\n")
        adb = Mock(side_effect=["", "", HOME, "", home, "Success", *([home, windows, ""] * 6),
                                "Starting", activities((MAIN, "RESUMED"), focus=MAIN), app_window()])
        with patch("check_android_updates.time.monotonic", lambda: now[0]), \
                patch("check_android_updates.time.sleep", lambda seconds: now.__setitem__(0, now[0]+seconds)):
            self.assertEqual(launch(adb, fresh=True), 61.25)
        self.assertEqual(now[0], 1.25)
        self.assertEqual(adb.call_args_list.count(call("shell", "am", "start", "-n", MAIN)), 1)

    def test_wait_for_old_task_window_process_and_cleanup_quiet(self):
        now = [0.0]
        done = activities((HOME, "RESUMED"))
        old = activities((HOME, "RESUMED"), (MAIN, "STOPPED"))
        # One calm sample is not enough; each lingering Android component resets the quiet period.
        home = app_window(title=HOME)
        observations = [(old, home, ""), (done, home, ""), (done, app_window(), ""),
                        (done, home, ""), (done, home, "123"),
                        *((done, home, ""),) * 6]
        adb = Mock(side_effect=[value for row in observations for value in row])
        with patch("check_android_updates.time.monotonic", lambda: now[0]), \
                patch("check_android_updates.time.sleep", lambda seconds: now.__setitem__(0, now[0]+seconds)):
            wait_for_disposed_task(adb, HOME)
        self.assertEqual(now[0], 2.5)
        self.assertEqual(adb.call_count, 33)

    def test_cleanup_timeout_never_starts_new_process(self):
        done = activities((HOME, "RESUMED"))
        old = activities((HOME, "RESUMED"), (MAIN, "STOPPED"))
        home = app_window(title=HOME)
        for reason, sample in [
            ("Old Android task", [old, home, ""]),
            ("window cleanup", [done, app_window(), ""]),
            ("window cleanup", [done, "", ""]),
            ("process did not exit", [done, home, "123"]),
        ]:
            now = [0.0]
            adb = Mock(side_effect=["", "", HOME, "", done, "Success", *(sample * 40), "123", "", ""])
            with self.subTest(reason=reason), patch("check_android_updates.time.monotonic", lambda: now[0]), \
                    patch("check_android_updates.time.sleep", lambda seconds: now.__setitem__(0, now[0]+seconds)):
                with self.assertRaisesRegex(TimeoutError, reason):
                    launch(adb, fresh=True)
                self.assertEqual(now[0], 10)
                self.assertNotIn(call("shell", "am", "start", "-n", MAIN), adb.call_args_list)

    @patch("check_android_updates.startup_diagnostics")
    @patch("check_android_updates.wait_for_disposed_task")
    def test_no_second_start_and_no_frame_success_on_retained_splash(self, disposed, diagnose):
        now = [0.0]
        home = activities((HOME, "RESUMED"))
        stale = activities((MAIN, "RESUMED"), focus="Splash Screen " + PACKAGE)
        adb = Mock(side_effect=["", "", HOME, "", home, "Success", "Starting",
                                *([stale, app_window(title="Splash Screen " + PACKAGE)] * 240)])
        with patch("check_android_updates.time.monotonic", lambda: now[0]), \
                patch("check_android_updates.time.sleep", lambda seconds: now.__setitem__(0, now[0]+seconds)):
            with self.assertRaisesRegex(TimeoutError, "did not draw"):
                launch(adb, fresh=True)
        disposed.assert_called_once_with(adb, HOME)
        self.assertEqual(adb.call_args_list.count(call("shell", "am", "start", "-n", MAIN)), 1)
        self.assertEqual(now[0], 60)
        diagnose.assert_called_once_with(adb)

    def test_first_frame_needs_own_focused_rendered_surface(self):
        main = activities((MAIN, "RESUMED"), focus=MAIN)
        self.assertTrue(foreground_frame(main, app_window()))
        self.assertFalse(foreground_frame(main, app_window(draw="DRAW_PENDING")))
        self.assertFalse(foreground_frame(main, app_window(token="456")))
        self.assertFalse(foreground_frame(main, app_window(kind="APPLICATION_STARTING")))
        self.assertFalse(foreground_frame(activities((MAIN, "RESUMED")), app_window()))
        self.assertFalse(foreground_frame(activities((MAIN, "STOPPED"), focus=MAIN), app_window()))

    @patch("check_android_updates.time.sleep")
    def test_stuck_transition_never_clears_or_restarts(self, delay):
        home = (HOME, "RESUMED")
        for records in [
            [(HOME, "STOPPED")],
            [(HOME, "STOPPED"), (MAIN, "RESUMED")],
            [("com.android.launcher3/.Other", "RESUMED")],
            [home, ("other/.Activity", "RESUMED")],
            [home, home],
            [home, (MAIN, "PAUSED")],
            [home, (MAIN, "STOPPED"), (PACKAGE + "/.Other", "STOPPING")],
            [home, (MAIN, None)],
        ]:
            with self.subTest(records=records):
                adb = Mock(side_effect=["", "", HOME, ""] + [activities(*records)] * 40)
                with self.assertRaisesRegex(TimeoutError, "Home did not settle"):
                    launch(adb, fresh=True)
                self.assertEqual(adb.call_args_list[4:], [call("shell", "dumpsys", "activity", "activities")] * 40)

    def test_android_rehearsal_accepts_current_and_published_pairing_controls(self):
        digest = "0123456789abcdef" * 4
        case = {"id": "v1midn", "family": "V1mid", "label": "V1mid · N 卡口 · V1.00", "custom": digest}
        variants = {"默认 key", "默认 key · d789", "设置完整固件的配对 key", "完整固件 · 默认 key"}
        for visible in variants:
            with self.subTest(visible=visible):
                adb = Mock()

                def tap_current_screen(packages, labels, **kwargs):
                    if tap.call_count == 1:
                        self.assertIn(visible, labels)
                        return visible

                tap = Mock(side_effect=tap_current_screen)
                rehearse(adb, tap, case)
                self.assertEqual(adb.call_args_list, [
                    call("shell", "input", "text", "2867"), call("shell", "input", "text", "v1midn")])
                self.assertEqual(tap.call_args_list, [
                    call({PACKAGE}, variants), call({PACKAGE}, set(), edit=True),
                    call({PACKAGE}, {"使用自定义"}), call({PACKAGE}, {"离线选择设备"}),
                    call({PACKAGE}, set(), edit=True), call({PACKAGE}, {"v1mid"}),
                    call({PACKAGE}, {case["label"].casefold()}),
                    call({PACKAGE}, {"sha-256  " + digest[:15] + "…" + digest[-7:]}, read_only=True, scroll=True),
                    call({PACKAGE}, {"模拟演练"}, scroll=True),
                    call({PACKAGE}, {"演练结束，未向硬件写入数据。"}, read_only=True),
                ])

    def test_only_real_default_network_can_be_validated(self):
        listener = " NetworkRequest [ LISTEN id=13, [ Capabilities: INTERNET&VALIDATED ] ]"
        mobile = " NetworkAgentInfo{network{100} ni{MOBILE CONNECTED extra: } INTERNET&VALIDATED"
        wifi = " NetworkAgentInfo{network{103} ni{WIFI CONNECTED extra: } INTERNET&TRUSTED"
        self.assertEqual("offline", active_network("Active default network: none\n" + listener))
        dump = "\n".join(("Active default network: 103", mobile, listener, wifi))
        self.assertEqual("unvalidated", active_network(dump))
        self.assertEqual("validated", active_network(dump + "&VALIDATED"))

    def test_wait_once_only_for_a_short_explicit_limit(self):
        for state in ("limited", "failed"):
            with self.subTest(state=state), patch.object(packaged.time, "sleep") as delay:
                api = Mock(side_effect=[{"state": state, "retrySeconds": 588}, {"state": "checking"},
                                        {"state": "ready", "retrySeconds": 0}])
                info = packaged.check_online(api, "/api/library", 90)
                self.assertEqual("ready", info["state"])
                self.assertEqual([call(589), call(.25)], delay.call_args_list)
                self.assertEqual([call("/api/library/check", {})] * 2 + [call("/api/library")], api.call_args_list)

    def test_never_hide_a_failure_or_loop_after_the_advertised_retry(self):
        for retry in (0, 601, 60):
            with self.subTest(retry=retry), patch.object(packaged.time, "sleep") as delay:
                api = Mock(return_value={"state": "failed", "retrySeconds": retry})
                info = packaged.check_online(api, "/api/app/update", 30)
                self.assertEqual("failed", info["state"])
                self.assertEqual(2 if retry == 60 else 1, api.call_count)
                self.assertEqual([call(61)] if retry == 60 else [], delay.call_args_list)
