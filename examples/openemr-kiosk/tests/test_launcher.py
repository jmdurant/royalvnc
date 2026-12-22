"""Exercise managed browser access with synthetic grants and a monotonic clock."""

import importlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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

    def test_embedded_proxy_only_checks_transport_source(self):
        with patch.object(self.app,"EMBEDDED",True), patch.object(self.app,"ACCESS") as access:
            access.check.return_value=False
            response=request(self.app.application,LOCAL,"/",REQUEST_METHOD="GET",HTTP_X_FORWARDED_FOR="100.74.1.1")
            self.assertEqual(response[0],403)
            access.check.assert_called_once_with(LOCAL.proxy)
            access.check.return_value=True
            self.assertEqual(request(self.app.application,LOCAL,"/",REQUEST_METHOD="GET")[0],200)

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

    def test_application_cannot_resume_a_live_session_or_claim_a_clinical_grant(self):
        with patch.object(self.app,"APPLICATION","Reporting"):
            with self.assertRaises(self.app.Occupied):
                self.app.launch()
            response=request(self.app.application,LOCAL,"/ready")
            self.assertEqual(response[0],423)
            self.assertIn("camera=()",response[1]["Permissions-Policy"])
            self.session.return_value=(None,0)
            response=request(self.app.application,LOCAL,"/ready")
            self.assertEqual(response[0],204)
            self.assertNotIn("X-DOD-Signin",response[1])
            self.assertEqual(self.handoff()[0],403)

    def handoff(self, **changes):
        body = b'{"server":"https://clinic.invalid","client_id":"web"}'
        env = {"REMOTE_ADDR": "127.0.0.1", "HTTP_HOST": "127.0.0.1:8766",
                   "PATH_INFO": "/staff/session", "REQUEST_METHOD": "POST",
                   "HTTP_ORIGIN": "http://127.0.0.1:8765", "CONTENT_TYPE": "application/json",
                   "CONTENT_LENGTH": str(len(body)), "HTTP_X_DOD_REQUEST": "1"}
        env["wsgi.input"] = io.BytesIO(body)
        reply = Mock()
        result, = self.app.desktop(dict(env, **changes), reply)
        return int(reply.call_args.args[0].split()[0]), result

    def enable_handoff(self):
        access = Mock(return_value=True)
        access.claim.return_value = 200, b"approved"
        self.enterContext(patch.multiple(self.app, ACCESS=access, HANDOFF=True))
        self.enterContext(patch.dict(os.environ, DOD_URL="http://127.0.0.1:8765/staff/"))
        (idle.LOCK / "handoff").write_text(json.dumps(["visit", 125]))
        return access

    def test_slow_flutter_start_requires_an_unexpired_viewer_and_grant(self):
        access = self.enable_handoff()
        marker = idle.LOCK / "handoff"
        marker.write_text(json.dumps(["visit", 145]))
        self.clock.return_value = 125
        self.assertEqual(self.status()[0], 200)
        self.clock.return_value = 140
        self.assertEqual(self.handoff(), (200, b"approved"))
        self.assertEqual(self.handoff(), (425, b""))
        access.claim.assert_called_once()
        marker.write_text(json.dumps(["visit", 145]))
        self.clock.return_value = 145
        self.assertEqual(self.handoff(), (403, b""))
        access.claim.assert_called_once()

    def test_slow_flutter_start_cannot_extend_a_disconnected_viewer(self):
        access = self.enable_handoff()
        (idle.LOCK / "handoff").write_text(json.dumps(["visit", 145]))
        self.clock.return_value = 131
        self.assertEqual(self.handoff(), (403, b""))
        access.claim.assert_not_called()
        self.assertFalse((idle.LOCK / "first-claim-ms").exists())

    def test_first_claim_measures_once_even_if_binding_is_pending(self):
        access = self.enable_handoff()
        (idle.LOCK / "handoff").write_text(json.dumps(["visit", 145]))
        self.clock.return_value = 101.125
        access.claim.return_value = 425, b""
        self.assertEqual(self.handoff(), (425, b""))
        self.clock.return_value = 106
        access.claim.return_value = 200, b"approved"
        self.assertEqual(self.handoff(), (200, b"approved"))
        self.assertEqual((idle.LOCK / "first-claim-ms").read_text(), "1125")

    def test_status_reports_pending_delivery_and_timeout_without_credentials(self):
        self.enable_handoff()
        self.assertEqual(json.loads(self.status()[2])["handoff"], "waiting")
        self.clock.return_value = 125
        self.assertEqual(json.loads(self.status()[2])["handoff"], "failed")
        self.clock.return_value = 126
        (idle.LOCK / "handoff").write_text(json.dumps(["visit", 137]))
        self.assertEqual(self.handoff(), (200, b"approved"))
        self.assertEqual(json.loads(self.status()[2])["handoff"], "delivered")
        self.assertEqual(self.app.handoff_status("other"), "failed")

    def test_authenticated_desktop_rejects_a_second_viewer(self):
        self.enable_handoff()
        for path in ("/ready", "/begin"):
            self.assertEqual(request(self.app.application, LOCAL, path)[0], 423)
        self.control.assert_not_called()
        self.assertEqual(self.status()[0], 200)
        self.session.return_value = (None, 0)
        status, headers, _ = request(self.app.application, LOCAL, "/ready")
        self.assertEqual((status, headers["X-DOD-Signin"]), (204, "1"))

    def test_only_managed_local_origin_can_claim_once(self):
        self.assertEqual(self.handoff(), (403, b""))
        access = self.enable_handoff()
        for change in ({"HTTP_ORIGIN": "null"}, {"REMOTE_ADDR": LOCAL.proxy},
                       {"PATH_INFO": "/session"}, {"REQUEST_METHOD": "GET"},
                       {"HTTP_HOST": "other:8766"}, {"HTTP_X_DOD_REQUEST": ""}):
            self.assertEqual(self.handoff(**change), (403, b""))
        access.claim.assert_not_called()
        self.assertEqual(self.handoff(), (200, b"approved"))
        self.assertEqual(self.handoff(), (425, b""))
        access.claim.assert_called_once_with("visit", "https://clinic.invalid", "web")

    def test_flutter_preflight_and_wrong_requests_preserve_single_grant(self):
        access = self.enable_handoff()
        self.assertEqual(self.handoff(REQUEST_METHOD="OPTIONS"), (204, b""))
        for change in ({"HTTP_X_NETBIRD_USER": LOCAL.email}, {"QUERY_STRING": "workspace=1"},
                       {"CONTENT_LENGTH": "2049"}, {"CONTENT_TYPE": "text/plain"},
                       {"PATH_INFO": "/staff/session/"}, {"HTTP_HOST": "localhost:8766"}):
            self.assertEqual(self.handoff(**change), (403, b""))
        access.claim.assert_not_called()
        self.assertEqual(self.handoff(), (200, b"approved"))
        self.assertEqual(self.handoff(), (425, b""))

    def test_ended_lease_and_stop_during_exchange(self):
        access = self.enable_handoff()
        self.clock.return_value = 131
        self.assertEqual(self.handoff(), (403, b""))
        access.claim.assert_not_called()
        self.clock.return_value = 101
        self.session.side_effect = [("visit", 60), ("visit", 60), (None, 0)]
        self.assertEqual(self.handoff(), (403, b""))
        access.claim.assert_called_once()

    def test_capture_only_speeds_up_an_authorized_live_controller(self):
        marker = self.app.QUIET.parent / "active"
        marker.symlink_to(self.app.TOKENS)
        self.assertNotIn("captureActive", json.loads(self.status()[2]))
        marker.unlink()
        marker.touch()
        self.assertIs(json.loads(self.status()[2])["captureActive"], True)
        self.assertEqual(self.status("old")[0], 410)
        self.assertEqual(self.status(HTTP_X_NETBIRD_USER="")[0], 403)
        marker.unlink()
        self.assertNotIn("captureActive", json.loads(self.status()[2]))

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

    def test_capture_marker_survives_brief_silence_and_missing_devices(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        quiet = root / "quiet"
        active = root / "active"

        def samples():
            yield False
            self.assertFalse(active.exists())
            yield True
            self.assertTrue(active.is_file())
            yield False
            yield ValueError()
            self.assertTrue(active.is_file())
            yield False
            self.assertFalse(quiet.exists())
            yield False
            self.assertTrue(quiet.is_file())
            self.assertFalse(active.exists())
            yield True
            self.assertTrue(active.is_file())

        with (
            patch.object(capture, "QUIET", quiet),
            patch.object(capture, "sample", side_effect=samples()),
            patch.object(capture.time, "sleep"),
            patch.object(capture.time, "monotonic", side_effect=[0, 2, 4]),
            self.assertRaises(StopIteration),
        ):
            capture.monitor()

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
