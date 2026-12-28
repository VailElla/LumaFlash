"""No network calls. Exercise the post-publication checks for unmodified clients."""
import os
from unittest import TestCase
from unittest.mock import Mock, call, patch

import check_packaged_updates as packaged
with patch.dict(os.environ, {"ANDROID_HOME": os.environ.get("ANDROID_HOME", ".")}):
    from check_android_updates import PACKAGE, active_network, launch, rehearse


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


class PublishedReplays(TestCase):
    @patch("check_android_updates.time.sleep")
    def test_only_clear_after_home_takes_focus_and_only_on_fresh_installs(self, delay):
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
                adb = Mock(side_effect=["", "", "priority=0\n" + HOME, "", *dumps, "Success", "Starting"])
                launch(adb, fresh=fresh)
                self.assertEqual(delay.call_count, 3)
                stop = call("shell", "pm", "clear", PACKAGE) if fresh else call("shell", "am", "force-stop", PACKAGE)
                self.assertEqual(adb.call_args_list[3:], [
                    call("shell", "input", "keyevent", "HOME"),
                    *[call("shell", "dumpsys", "activity", "activities")] * 4,
                    stop, call("shell", "am", "start", "-n", MAIN)])

    @patch("check_android_updates.time.sleep")
    def test_home_alone_is_ready_before_first_launch(self, delay):
        adb = Mock(side_effect=["", "", HOME, "", activities((HOME, "RESUMED")), "Success", "Starting"])
        launch(adb, fresh=True)
        delay.assert_not_called()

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
        case = {"family": "V1mid", "label": "V1mid · N 卡口 · V1.00", "custom": digest}
        variants = {"默认 key · d798", "设置完整固件的配对 key", "完整固件 · 默认 key"}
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
                    call("shell", "input", "text", "2867"), call("shell", "input", "text", "mid")])
                self.assertEqual(tap.call_args_list, [
                    call({PACKAGE}, variants), call({PACKAGE}, set(), edit=True),
                    call({PACKAGE}, {"使用自定义"}), call({PACKAGE}, {"离线选择设备"}),
                    call({PACKAGE}, set(), edit=True), call({PACKAGE}, {"v1mid"}),
                    call({PACKAGE}, {case["label"].casefold()}),
                    call({PACKAGE}, {"sha-256  " + digest[:15] + "…" + digest[-7:]}, read_only=True),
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
