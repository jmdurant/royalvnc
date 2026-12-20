"""Exercise managed browser access with synthetic grants and a monotonic clock."""

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_workspace import LOCAL, request

from launcher import capture, idle


class LauncherTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                DOD_LAUNCH_HOST=LOCAL.host,
                DOD_ASSIGNEE=LOCAL.email,
                DOD_PROXY_IP=LOCAL.proxy,
                DOD_INTERFACE="lo",
            )
        )
        with patch.dict(sys.modules, {"idle": idle, "capture": capture}):
            self.app = importlib.import_module("launcher.launcher")
        self.enterContext(
            patch.multiple(
                self.app,
                REVOKED=root / "revoked",
                MAINTENANCE=root / "maintenance",
                TOKENS=root / "tokens",
                QUIET=root / "quiet",
                STATE=root,
            )
        )
        self.enterContext(patch.object(idle, "LOCK", root))
        self.clock = self.enterContext(
            patch.object(self.app.time, "monotonic", return_value=100)
        )
        self.session = self.enterContext(
            patch.object(self.app, "active_session", return_value=("visit", 600))
        )
        self.control = self.enterContext(patch.object(self.app, "systemctl"))
        self.token = "a" * 64
        self.app.TOKENS.write_text(json.dumps({self.token: {"role": "controller"}}))
        self.app.renew("visit")

    def status(self, session="visit", **kwargs):
        return request(
            self.app.application, LOCAL, "/status", HTTP_X_DOD_SESSION=session, **kwargs
        )

    def test_only_current_authenticated_status_extends_the_lease(self):
        self.clock.return_value = 122
        self.assertEqual(self.status("old")[0], 410)
        self.assertEqual(self.status(REMOTE_ADDR="127.0.0.1")[0], 403)
        self.assertEqual(self.status(HTTP_X_NETBIRD_USER="")[0], 403)
        self.assertEqual(self.status(HTTP_ORIGIN="")[0], 403)
        self.app.enforce()
        self.control.assert_not_called()
        self.clock.return_value = 130
        self.assertEqual(self.status()[0], 410)
        self.control.assert_called_once_with("stop")

    def test_renewal_does_not_extend_the_systemd_deadline(self):
        self.clock.return_value = 128
        status, headers, body = self.status()
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(json.loads(body), {"remaining": 600, "lastRelease": None})
        self.clock.return_value = 150
        self.app.enforce()
        self.control.assert_not_called()
        self.session.return_value = ("visit", 0)
        self.app.enforce()
        self.control.assert_called_once_with("stop")

    def test_revocation_blocks_launch_and_stops_without_browser(self):
        self.app.REVOKED.touch()
        for path in ["/ready", "/begin", "/status"]:
            self.assertEqual(request(self.app.application, LOCAL, path)[0], 403)
        self.app.enforce()
        self.control.assert_called_once_with("stop")
        self.assertEqual(
            request(self.app.application, LOCAL, "/end", HTTP_X_DOD_SESSION="visit")[0],
            204,
        )

    def test_directory_denial_stops_desktop_even_without_browser(self):
        with patch.object(self.app, "ACCESS", return_value=False):
            self.app.enforce()
            self.control.assert_called_once_with("stop")
            self.control.reset_mock()
            for path in ["/ready", "/begin"]:
                self.assertEqual(request(self.app.application, LOCAL, path)[0], 403)
            self.control.assert_not_called()
            self.assertEqual(self.status()[0], 403)
            self.control.assert_called_once_with("stop")
            self.assertEqual(
                request(
                    self.app.application, LOCAL, "/end", HTTP_X_DOD_SESSION="visit"
                )[0],
                204,
            )

    def test_revocation_during_startup_never_releases_grant(self):
        with (
            patch.object(self.app, "ACCESS", side_effect=[True, False]),
            patch.object(self.app, "interface_address", return_value="127.0.0.1"),
            patch.object(self.app.socket, "create_connection"),
        ):
            self.assertEqual(request(self.app.application, LOCAL, "/begin")[0], 403)
            self.control.assert_called_once_with("stop")

    def test_invalid_grants_and_missing_lease_stop_without_requests(self):
        for table in [
            "{",
            "{}",
            '{"short":{"role":"controller"}}',
            json.dumps({self.token: {"role": "viewer"}}),
            json.dumps({self.token: {"role": "controller"}, "b" * 64: {}}),
        ]:
            self.app.TOKENS.write_text(table)
            self.app.enforce()
            self.control.assert_called_once_with("stop")
            self.control.reset_mock()
        self.app.TOKENS.write_text(json.dumps({self.token: {"role": "controller"}}))
        (idle.LOCK / "lease").unlink()
        self.app.enforce()
        self.control.assert_called_once_with("stop")

    def test_resume_only_with_valid_session_and_grant(self):
        self.enterContext(
            patch.object(self.app, "interface_address", return_value="127.0.0.1")
        )
        self.enterContext(patch.object(self.app.socket, "create_connection"))
        self.assertTrue(json.loads(self.app.launch())["resumed"])
        self.control.assert_not_called()
        self.clock.return_value = 131
        self.session.side_effect = [("visit", 500), ("new", 600), ("new", 599)]
        grant = json.loads(self.app.launch())
        self.assertFalse(grant["resumed"])
        self.assertEqual(grant["session"], "new")
        self.assertEqual(
            [args for args, _ in self.control.call_args_list], [("stop",), ("start",)]
        )

    def test_only_regular_file_signals_release(self):
        signal = self.app.QUIET
        signal.symlink_to(self.app.TOKENS)
        self.assertIsNone(self.app.last_release())
        signal.unlink()
        signal.touch()
        first = json.loads(self.status()[2])["lastRelease"]
        self.assertIsInstance(first, str)
        os.utime(signal, (123, 123))
        self.assertNotEqual(json.loads(self.status()[2])["lastRelease"], first)


class CaptureTests(unittest.TestCase):
    def test_listening_camera_and_suspended_mic_are_idle(self):
        listener = "a: 2 0 0 1 01 55 " + capture.CAMERA
        connected = "a: 2 0 0 1 03 56 " + capture.CAMERA
        mic = {"name": "SelkiesVirtualMic", "state": "IDLE"}
        self.assertFalse(capture.using_inputs([mic], listener))
        mic["state"] = "SUSPENDED"
        self.assertTrue(capture.using_inputs([mic], listener + "\n" + connected))
        mic["state"] = "RUNNING"
        self.assertTrue(capture.using_inputs([mic], listener))
        for sources, sockets in [([], listener), ([mic], ""), ([mic, mic], listener)]:
            with self.assertRaises(ValueError):
                capture.using_inputs(sources, sockets)

    def test_no_release_before_use_or_across_missing_samples(self):
        quiet = self.enterContext(patch.object(capture, "QUIET"))
        samples = [
            False,
            True,
            False,
            ValueError(),
            False,
            False,
            False,
            True,
            False,
            False,
        ]
        with (
            patch.object(capture, "sample", side_effect=samples),
            patch.object(capture.time, "sleep"),
            patch.object(capture.time, "monotonic", side_effect=[0, 2, 3, 4, 8, 10]),
            self.assertRaises(StopIteration),
        ):
            capture.monitor()
        self.assertEqual(quiet.touch.call_count, 2)
