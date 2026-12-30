"""Desktop link handoff, exercised without launching a browser."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flasher import desktop_launcher
from studio import server


PROJECT = "https://github.com/VailElla/LumaFlash"


class DesktopLinkTest(unittest.TestCase):
    def test_no_open_announces_a_regular_browser_url(self):
        httpd = Mock(server_address=("127.0.0.1", 18780), open_external=None)
        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(os.environ, GODOX_DATA_DIR=root),
            patch.object(sys, "path", sys.path.copy()),
            patch.dict(sys.modules, server=server),
            patch.object(server, "make_server", return_value=httpd),
            patch("builtins.print") as output,
        ):
            self.assertEqual(desktop_launcher.main(["--no-open", "--view", "practice"]), 0)
        self.assertIsNone(httpd.open_external)
        output.assert_called_once_with("READY http://127.0.0.1:18780/?view=practice", flush=True)

    def test_only_desktop_same_origin_project_links_leave_studio(self):
        with tempfile.TemporaryDirectory() as root, server.make_server("127.0.0.1", 0, builds_dir=root) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            origin = f"http://127.0.0.1:{httpd.server_port}"
            headers = {"Origin": origin, "X-LumaFlash-App": "open-external", "Content-Type": "application/json"}

            def post(url=PROJECT, request_headers=headers):
                req = Request(origin + "/api/app/open-external", json.dumps({"url": url}).encode(), request_headers)
                try:
                    with urlopen(req, timeout=3) as response:
                        self.assertTrue(json.load(response)["ok"])
                        return response.status
                except HTTPError as error:
                    with error:
                        self.assertFalse(json.load(error)["ok"])
                        return error.code

            try:
                self.assertEqual(post(), 403)  # Studio server without a desktop window
                opener = httpd.open_external = Mock(return_value=True)
                for bad in ({}, {"Origin": origin}, {**headers, "Origin": "http://127.0.0.1:1"},
                            {**headers, "X-LumaFlash-App": "update"}, {**headers, "Host": "localhost"}):
                    self.assertEqual(post(request_headers=bad), 403)
                for bad in (None, [], "file:///tmp/test", "https://example.org", PROJECT + "/releases",
                            PROJECT + "?redirect=1", PROJECT.replace("https:", "http:")):
                    self.assertEqual(post(bad), 403)
                opener.assert_not_called()
                self.assertEqual(post(), 200)
                self.assertEqual(post(PROJECT + "/issues"), 200)
                self.assertEqual(opener.call_args_list, [call(PROJECT), call(PROJECT + "/issues")])
                opener.side_effect = [False, OSError("no browser")]
                self.assertEqual(post(), 503)
                self.assertEqual(post(), 503)
            finally:
                httpd.shutdown()
                thread.join()

    def test_windows_uses_system_association(self):
        with patch.object(desktop_launcher.sys, "platform", "win32"), \
                patch.object(desktop_launcher.os, "startfile", create=True) as start:
            self.assertTrue(desktop_launcher._open_external(PROJECT))
            start.assert_called_once_with(PROJECT)

    def test_mac_uses_launch_services(self):
        with patch.object(desktop_launcher.sys, "platform", "darwin"), \
                patch.object(desktop_launcher.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertTrue(desktop_launcher._open_external(PROJECT))
            run.assert_called_once_with(["/usr/bin/open", PROJECT], timeout=10)
            run.return_value.returncode = 1
            self.assertFalse(desktop_launcher._open_external(PROJECT))
            run.side_effect = subprocess.TimeoutExpired("open", 10)
            self.assertFalse(desktop_launcher._open_external(PROJECT))
