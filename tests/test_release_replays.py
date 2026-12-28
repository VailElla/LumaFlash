"""No network calls. Exercise the post-publication checks for unmodified clients."""
import os
from unittest import TestCase
from unittest.mock import Mock, call, patch

import check_packaged_updates as packaged
with patch.dict(os.environ, {"ANDROID_HOME": os.environ.get("ANDROID_HOME", ".")}):
    from check_android_updates import PACKAGE, active_network, launch


class PublishedReplays(TestCase):
    @patch("check_android_updates.time.sleep")
    def test_only_clear_after_home_takes_focus_and_only_on_fresh_installs(self, delay):
        home = "mCurrentFocus=Window{123 u0 com.android.launcher3/.Launcher}"
        for fresh in (True, False):
            with self.subTest(fresh=fresh):
                delay.reset_mock()
                adb = Mock(side_effect=["", "", "priority=0\ncom.android.launcher3/.Launcher", "",
                                        f"mCurrentFocus=Window{{123 u0 {PACKAGE}/.MainActivity}}\n"
                                        "mFocusedApp=com.android.launcher3/.Launcher",
                                        home, "Success", "Starting"])
                launch(adb, fresh=fresh)
                delay.assert_called_once()
                stop = call("shell", "pm", "clear", PACKAGE) if fresh else call("shell", "am", "force-stop", PACKAGE)
                self.assertEqual(adb.call_args_list[3:], [
                    call("shell", "input", "keyevent", "HOME"),
                    call("shell", "dumpsys", "window"), call("shell", "dumpsys", "window"),
                    stop, call("shell", "am", "start", "-n", PACKAGE + "/.MainActivity")])

    @patch("check_android_updates.time.sleep")
    def test_stuck_transition_never_clears_or_restarts(self, delay):
        adb = Mock(return_value="com.android.launcher3/.Launcher")
        with self.assertRaisesRegex(TimeoutError, "Home did not take focus"):
            launch(adb, fresh=True)
        self.assertNotIn(call("shell", "pm", "clear", PACKAGE), adb.call_args_list)
        self.assertNotIn(call("shell", "am", "start", "-n", PACKAGE + "/.MainActivity"), adb.call_args_list)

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
