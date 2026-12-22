"""No cloud accounts or real directory data required."""

import json
import os
import socket
import ssl
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_workspace import CLOUD, ENTRY, LOCAL, PROXY, request

from access import defguard, policy, refresh, suspension
from broker.assign import write
from broker.workspace import Workspace
from launcher.access_check import AccessCheck
from maintenance.identity import asset


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.root = (
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "assignments"
        )
        self.root.mkdir()
        self.enterContext(patch.object(policy, "SNAPSHOT", self.root / "allowed"))
        self.enterContext(
            patch.object(policy, "SUSPENSIONS", self.root / "suspensions")
        )
        self.enterContext(patch.object(policy, "OWNER", os.getuid()))
        policy.SUSPENSIONS.mkdir(mode=0o750)
        self.enterContext(patch.object(policy, "DEFGUARD", self.root / "role"))
        self.clock = self.enterContext(patch.object(policy, "now", return_value=100))
        self.desks = {d.email: d for d in (LOCAL, CLOUD)}
        for d in self.desks.values():
            write(self.root / (d.provider + ".json"), d)
        self.provider = Mock()
        self.app = Workspace(
            ENTRY,
            PROXY,
            self.desks,
            {"proxmox": self.provider},
            assignments=self.root,
            protected=True,
        )
        self.key = asset(LOCAL)
        self.binding = {"google_id": "51234", "policy": "google"}
        self.role = {"username": "pilot", "defguard_id": 5}
        self.google = {
            "id": "51234",
            "primaryEmail": LOCAL.email,
            "archived": False,
            "suspended": False,
            "isEnrolledIn2Sv": True,
            "isEnforcedIn2Sv": True,
        }
        self.user = {
            "username": "pilot",
            "id": 5,
            "email": LOCAL.email,
            "is_active": True,
            "enrolled": True,
            "has_non_mfa_location_access": False,
            "groups": ["vpn-clinical"],
        }
        self.result = {
            "google_provider_configured": True,
            "role_access": {
                "passed": True,
                "members": {
                    "vpn-clinical": ["pilot"],
                    "vpn-ops": [],
                    "vpn-website": ["pilot"],
                },
            },
        }
        self.pilot = SimpleNamespace(
            review=lambda *_: self.result,
            roles=SimpleNamespace(groups_for=lambda _: ["vpn-clinical", "vpn-ops"]),
        )
        self.ehr = defguard.ehr_reader(self.pilot, lambda _: {"user": self.user}, {})

    def evaluate(self):
        return refresh.decisions(
            self.desks, {self.key: self.binding}, lambda _: self.google
        )

    def roles(self):
        return defguard.decisions(self.desks, {self.key: self.role}, self.ehr)

    def guest(self, **changes):
        env = {
            "REMOTE_ADDR": LOCAL.peer,
            "PATH_INFO": "/guest-access",
            "REQUEST_METHOD": "POST",
            "HTTP_X_DOD_ASSET": self.key,
        }
        start = Mock()
        self.assertEqual(self.app(dict(env, **changes), start), [b""])
        return int(start.call_args.args[0].split()[0])

    def test_suspension_survives_refresh_and_follows_only_the_same_user(self):
        other = asset(CLOUD)
        decisions = {**self.evaluate(), other: {"mode": "google", "google_id": "617"}}
        refresh.publish(policy.SNAPSHOT, 100, decisions)
        self.assertEqual(self.guest(), 204)
        marker = policy.suspension(self.binding["google_id"])
        marker.touch()
        refresh.publish(policy.SNAPSHOT, 100, decisions)
        self.assertEqual(self.guest(), 403)
        self.assertEqual(request(self.app, CLOUD, "/access")[0], 204)
        for path in ("/wake", "/ready", "/access"):
            self.assertEqual(request(self.app, LOCAL, path)[0], 403)
        self.provider.ready.assert_not_called()
        refresh.publish(policy.SNAPSHOT, 100, {other: decisions[self.key]})
        self.assertEqual(request(self.app, CLOUD, "/access")[0], 403)

    def test_missing_or_untrusted_suspension_state_fails_closed(self):
        refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
        marker = policy.suspension(self.binding["google_id"])
        marker.symlink_to(self.root / "missing")
        self.assertEqual(self.guest(), 403)
        marker.unlink()
        policy.SUSPENSIONS.chmod(0o770)
        self.assertEqual(self.guest(), 403)
        policy.SUSPENSIONS.rmdir()
        self.assertEqual(self.guest(), 403)
        policy.SUSPENSIONS.symlink_to(self.root)
        self.assertEqual(self.guest(), 403)
        policy.SUSPENSIONS.unlink()
        policy.SUSPENSIONS.mkdir(mode=0o750)
        refresh.publish(policy.SNAPSHOT, 100, {self.key: "google"})
        self.assertEqual(self.guest(), 403)

    def test_suspend_while_offline_and_restore_only_after_verified_refresh(self):
        boot = self.root / "boot"
        boot.write_text("00000000-0000-0000-0000-000000000000")
        config = self.root / "config"
        config.write_text(json.dumps({"bindings": {self.key: self.binding}}))
        config.chmod(0o600)
        self.enterContext(
            patch.multiple(
                suspension, ASSIGNMENTS=self.root, BINDINGS=config, BOOT=boot
            )
        )
        fd = os.open(policy.SUSPENSIONS, os.O_RDONLY)
        self.addCleanup(os.close, fd)

        def change(action):
            return suspension.apply(action, LOCAL.email, fd)

        with patch.object(suspension.subprocess, "run") as run:
            self.assertEqual(change("suspend"), "suspended")
            marker = policy.suspension(self.binding["google_id"])
            self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
            self.assertEqual(change("suspend"), "already suspended")
            self.assertEqual(change("status"), "suspended")
            refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
            with self.assertRaises(RuntimeError):
                change("restore")
            run.assert_not_called()
            self.clock.return_value = 411
            with self.assertRaises(ValueError):
                change("restore")
            refresh.publish(policy.SNAPSHOT, 411, {})
            with self.assertRaises(ValueError):
                change("restore")
            self.assertTrue(marker.exists())
            run.side_effect = lambda *a, **kw: refresh.publish(
                policy.SNAPSHOT, 411, self.evaluate()
            )
            original = marker.read_bytes()
            marker.write_text(
                json.dumps({**json.loads(original), "asset": asset(CLOUD)})
            )
            with self.assertRaises(ValueError):
                change("restore")
            marker.write_bytes(original)
            hold = suspension.ASSIGNMENTS.parent / "maintenance" / "roster.pending"
            hold.parent.mkdir(exist_ok=True)
            hold.touch()
            with self.assertRaises(ValueError):
                change("restore")
            self.assertTrue(marker.exists())
            hold.unlink()
            self.assertEqual(change("restore"), "local suspension lifted")
            self.assertEqual(change("status"), "approved")
            self.assertEqual(self.guest(), 204)

    def test_restoration_requires_a_full_window_after_another_boot(self):
        before = "00000000-0000-0000-0000-000000000000"
        after = "00000000-0000-0000-0000-000000000001"
        record = {"boot": before, "since": 12121}
        self.assertFalse(suspension.restore_ready(record, after, 309))
        self.assertTrue(suspension.restore_ready(record, after, 310))
        self.assertFalse(suspension.restore_ready(record, before, 12000))
        with self.assertRaises(ValueError):
            suspension.restore_ready({"boot": "", "since": 0}, after, 310)

    def test_revocation_blocks_wake_renewal_and_guest_directly(self):
        self.assertEqual(self.guest(), 403)
        self.binding["policy"] = "google+defguard"
        refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
        self.assertEqual(self.guest(), 403)
        refresh.publish(policy.DEFGUARD, 100, self.roles())
        self.assertEqual(self.guest(), 204)
        self.assertEqual(request(self.app, LOCAL, "/access")[0], 204)
        self.assertEqual(request(self.app, CLOUD, "/access")[0], 403)
        self.assertNotIn(LOCAL.email, policy.SNAPSHOT.read_text())
        self.assertNotIn("pilot", policy.SNAPSHOT.read_text())
        self.assertEqual(policy.SNAPSHOT.stat().st_mode & 0o777, 0o640)
        self.result["role_access"]["members"]["vpn-clinical"] = []
        refresh.publish(policy.DEFGUARD, 101, self.roles())
        self.clock.return_value = 102
        self.assertEqual(self.guest(), 403)
        for route in ("/wake", "/ready", "/access"):
            self.assertEqual(request(self.app, LOCAL, route)[0], 403)
        self.provider.ready.assert_not_called()

    def test_enforcement_change_requires_a_fresh_read_before_wake_or_renewal(self):
        # A recent Google sign-in can succeed while this separate rule fails.
        self.google["isEnforcedIn2Sv"] = False
        self.assertTrue(self.google["isEnrolledIn2Sv"])
        refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
        self.assertEqual(self.guest(), 403)
        for path in ("/wake", "/ready", "/access"):
            self.assertEqual(request(self.app, LOCAL, path)[0], 403)
        self.google["isEnforcedIn2Sv"] = True
        self.assertEqual(request(self.app, LOCAL, "/wake")[0], 403)
        self.provider.ready.assert_not_called()
        refresh.publish(policy.SNAPSHOT, self.clock(), self.evaluate())
        self.provider.ready.return_value = False
        self.assertEqual(request(self.app, LOCAL, "/wake")[0], 202)
        self.provider.ready.assert_called_once_with(LOCAL, True)
        self.assertEqual(self.guest(), 204)
        self.google["isEnforcedIn2Sv"] = False
        refresh.publish(policy.SNAPSHOT, self.clock(), self.evaluate())
        self.assertEqual(self.guest(), 403)
        self.assertEqual(request(self.app, LOCAL, "/access")[0], 403)
        self.assertEqual(request(self.app, LOCAL, "/wake")[0], 403)
        self.provider.ready.assert_called_once_with(LOCAL, True)

    def test_google_identity_and_mfa_must_be_explicit(self):
        for key, bad in [
            ("suspended", True),
            ("archived", True),
            ("id", "another"),
            ("primaryEmail", CLOUD.email),
            ("isEnforcedIn2Sv", False),
            ("isEnrolledIn2Sv", False),
            ("isEnforcedIn2Sv", 1),
        ]:
            with patch.dict(self.google, {key: bad}):
                self.assertEqual(self.evaluate(), {}, key)
        for key in tuple(self.google):
            with patch.dict(self.google):
                del self.google[key]
                self.assertEqual(self.evaluate(), {}, key)

    def test_defguard_identity_and_role_are_required(self):
        for key, bad in [
            ("is_active", False),
            ("enrolled", False),
            ("id", 7),
            ("username", "another"),
            ("email", CLOUD.email),
            ("groups", ["vpn-website"]),
            ("has_non_mfa_location_access", True),
        ]:
            with patch.dict(self.user, {key: bad}):
                self.assertEqual(self.roles(), {}, key)
        with (
            patch.dict(self.result, google_provider_configured=False),
            self.assertRaises(ValueError),
        ):
            defguard.ehr_reader(self.pilot, Mock(), {})
        self.result["role_access"]["passed"] = False
        with self.assertRaises(ValueError):
            defguard.ehr_reader(self.pilot, Mock(), {})

    def test_missing_invalid_or_stale_snapshot_denies_access(self):
        refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
        self.clock.return_value = 144.99
        self.assertEqual(self.guest(), 204)
        for now in (145, 99, 190):
            self.clock.return_value = now
            self.assertEqual(self.guest(), 403)
        self.clock.return_value = 102
        for bad in ("{}", "[]", "{", json.dumps({"checked": 100, "assets": self.key})):
            policy.SNAPSHOT.write_text(bad)
            self.assertEqual(self.guest(), 403)

    def test_guest_request_requires_matching_assignment_and_socket(self):
        refresh.publish(
            policy.SNAPSHOT,
            100,
            {
                self.key: self.evaluate()[self.key],
                asset(CLOUD): {"mode": "google", "google_id": "617"},
            },
        )
        for change in (
            {"REMOTE_ADDR": LOCAL.proxy},
            {"REMOTE_ADDR": CLOUD.peer},
            {"HTTP_X_DOD_ASSET": asset(CLOUD)},
            {"HTTP_X_NETBIRD_USER": LOCAL.email},
            {"HTTP_ORIGIN": "https://" + LOCAL.host},
            {"REQUEST_METHOD": "GET"},
        ):
            self.assertEqual(self.guest(**change), 403)
        (self.root / "proxmox.json").unlink()
        self.assertEqual(self.guest(), 403)

    def test_bad_bindings_never_select_remote_accounts(self):
        remote = Mock()
        for row in (
            {"google_id": "51234"},
            {"google_id": "51234", "policy": "optional"},
            {"google_id": "51234", "policy": "google", "defguard": True},
            {"google_id": "0?bad", "policy": "google"},
        ):
            self.assertEqual(refresh.decisions(self.desks, {self.key: row}, remote), {})
        for field, bad in [("username", "../other"), ("defguard_id", True)]:
            with patch.dict(self.role, {field: bad}):
                self.assertEqual(
                    defguard.decisions(self.desks, {self.key: self.role}, remote), {}
                )
        remote.assert_not_called()

    def test_optional_role_check_is_isolated_by_assignment(self):
        cloud = asset(CLOUD)
        modes = {
            self.key: self.evaluate()[self.key],
            cloud: {"mode": "google+defguard", "google_id": "617"},
        }
        refresh.publish(policy.SNAPSHOT, 100, modes)
        self.assertEqual(self.guest(), 204)
        self.assertEqual(request(self.app, CLOUD, "/access")[0], 403)
        refresh.publish(policy.DEFGUARD, 100, {cloud: True})
        self.assertEqual(request(self.app, CLOUD, "/access")[0], 204)
        with (
            patch.object(defguard, "refresh", side_effect=TimeoutError("sensitive")),
            self.assertRaises(SystemExit),
        ):
            defguard.main()
        self.assertFalse(policy.DEFGUARD.exists())
        self.assertEqual(request(self.app, CLOUD, "/access")[0], 403)
        self.assertEqual(self.guest(), 204)
        for checked, value in [(55, True), (100, 1), (100, False)]:
            refresh.publish(policy.DEFGUARD, checked, {cloud: value})
            self.assertEqual(request(self.app, CLOUD, "/access")[0], 403)
            self.assertEqual(self.guest(), 204)
        refresh.publish(policy.DEFGUARD, 100, {cloud: True})
        policy.SNAPSHOT.unlink()
        self.assertEqual(request(self.app, CLOUD, "/access")[0], 403)
        self.assertEqual(self.guest(), 403)

    def test_optional_service_has_no_google_credentials(self):
        credentials = self.root / "roles"
        credentials.mkdir()
        (credentials / "defguard.json").write_text(
            json.dumps({"bindings": {self.key: self.role}})
        )
        self.binding["policy"] = "google+defguard"
        refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
        with (
            patch.dict(
                os.environ,
                CREDENTIALS_DIRECTORY=str(credentials),
                DOD_PRACTICE_ROOT=str(self.root),
            ),
            patch.object(defguard, "directory", return_value=self.desks),
            patch.object(defguard, "defguard_reader", return_value=self.ehr),
            patch.object(refresh, "google_reader") as google,
            patch("builtins.print"),
        ):
            defguard.main()
            self.assertEqual(self.guest(), 204)
            self.user["is_active"] = False
            defguard.main()
            self.assertEqual(self.guest(), 403)
            google.assert_not_called()

    def test_guest_checks_only_trusted_manager_and_accepts_only_204(self):
        with patch("launcher.access_check.ssl.create_default_context") as ctx:
            check = AccessCheck(PROXY, self.key, "ca.pem")
            ctx.assert_called_once_with(cafile="ca.pem")
            with self.assertRaises(ValueError):
                AccessCheck("127.0.0.1", self.key, "ca.pem")
        with patch("http.client.HTTPSConnection") as connection:
            client = connection.return_value
            for status in (200, 302, 403, 503, 204):
                client.getresponse.return_value.status = status
                self.assertEqual(check(), status == 204)
            connection.assert_called_with(
                PROXY, 8445, context=ctx.return_value, timeout=2
            )
            client.request.assert_called_with(
                "POST", "/guest-access", body=b"", headers={"X-DOD-Asset": self.key}
            )
            client.request.side_effect = ssl.SSLError()
            self.assertFalse(check())

    def test_sso_guest_needs_confirmation_from_an_sso_broker(self):
        server, client = "https://clinic.invalid", "provider"
        refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
        self.assertEqual(
            self.guest(HTTP_X_DOD_SERVER=server, HTTP_X_DOD_CLIENT=client), 403
        )
        with (
            patch("launcher.access_check.ssl.create_default_context"),
            patch("http.client.HTTPSConnection") as connection,
        ):
            check = AccessCheck(PROXY, self.key, "ca.pem", (server, client))
            self.assertEqual(check.claim("visit", server, "another"), (403, b""))
            connection.assert_not_called()
            reply = connection.return_value.getresponse.return_value
            reply.status = 204
            reply.getheader.return_value = None
            self.assertFalse(check())
            reply.getheader.return_value = "1"
            self.assertTrue(check())
            reply.getheader.assert_called_with("X-DOD-Signin")
            connection.return_value.request.assert_called_with(
                "POST",
                "/guest-access",
                body=b"",
                headers={
                    "X-DOD-Asset": self.key,
                    "X-DOD-Server": server,
                    "X-DOD-Client": client,
                },
            )

    def test_failed_refresh_removes_previous_approval_and_redacts_error(self):
        refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
        with (
            patch.object(refresh, "refresh", side_effect=RuntimeError("sensitive")),
            self.assertRaises(SystemExit) as exited,
        ):
            refresh.main()
        self.assertNotIn("sensitive", str(exited.exception))
        self.assertIn("stage=check reason=unknown", str(exited.exception))
        self.assertFalse(policy.SNAPSHOT.exists())
        self.assertEqual(self.guest(), 403)

    def test_refresh_failure_reasons_are_fixed_labels_and_clear_approval(self):
        for failure, label in (
            (TimeoutError("private"), "timeout"),
            (socket.gaierror("private"), "dns"),
            (ssl.SSLError("private"), "tls"),
            (ConnectionResetError("private"), "connection"),
            (PermissionError("private"), "io"),
            (ValueError("private"), "invalid-data"),
            (refresh.DirectoryError(403), "http-denied"),
            (refresh.DirectoryError(429), "http-rate-limit"),
            (refresh.DirectoryError(503), "http-server"),
            (refresh.DirectoryError(200), "unexpected-response"),
        ):
            with self.subTest(label=label):
                refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
                with self.assertRaises(SystemExit) as exited:
                    refresh.run(Mock(side_effect=failure), policy.SNAPSHOT)
                self.assertEqual(
                    str(exited.exception),
                    "Policy unavailable. Dependent desktops denied. stage=check reason="
                    + label,
                )
                self.assertFalse(policy.SNAPSHOT.exists())

    def test_stale_and_unwritable_decisions_are_distinct_from_lookup_errors(self):
        for stage, elapsed in (("freshness", policy.LIFETIME), ("publish", 0)):
            with self.subTest(stage=stage):
                refresh.publish(policy.SNAPSHOT, 100, self.evaluate())
                with (
                    patch.object(policy, "now", side_effect=[100, 100 + elapsed]),
                    patch.object(refresh, "publish", side_effect=OSError("private")),
                    self.assertRaises(SystemExit) as exited,
                ):
                    refresh.run(lambda: ({}, 1), policy.SNAPSHOT)
                self.assertIn("stage=" + stage, str(exited.exception))
                self.assertNotIn("private", str(exited.exception))
                self.assertFalse(policy.SNAPSHOT.exists())

    def test_refresh_withdraws_access_when_google_account_is_suspended(self):
        credentials = self.root / "credentials"
        credentials.mkdir()
        config = {
            "subject": "reader@example.invalid",
            "bindings": {self.key: self.binding},
        }
        (credentials / "access.json").write_text(json.dumps(config))
        with (
            patch.dict(os.environ, CREDENTIALS_DIRECTORY=str(credentials), clear=True),
            patch.object(refresh, "directory", return_value=self.desks),
            patch.object(defguard, "defguard_reader") as role_check,
            patch.object(refresh, "google_reader", return_value=lambda _: self.google),
            patch("builtins.print") as log,
        ):
            refresh.main()
            self.assertEqual(self.guest(), 204)
            self.assertEqual(request(self.app, LOCAL, "/access")[0], 204)
            self.google["suspended"] = True
            refresh.main()
            self.assertEqual(self.guest(), 403)
            self.assertEqual(request(self.app, LOCAL, "/access")[0], 403)
            log.assert_called_with("Policy check passed for 0 of 2 assignments")
            role_check.assert_not_called()

    def test_unavailable_user_or_redirect_cannot_authorize(self):
        with patch("http.client.HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 404
            self.assertIsNone(
                refresh.get_json("localhost", 443, None, "/user/pilot", "fixture")
            )
            for status in (302, 403, 429, 503):
                response.status = status
                with self.assertRaises(ValueError):
                    refresh.get_json("localhost", 443, None, "/user/pilot", "fixture")
            self.assertEqual(connection.return_value.close.call_count, 5)

    def test_google_reader_uses_only_the_user_read_scope(self):
        try:
            from google.oauth2 import service_account
        except ImportError:
            self.skipTest("Optional Google auth library unavailable")
        path = self.root / "cred"
        path.write_text('{"token_uri":"https://oauth2.googleapis.com/token"}')
        with (
            patch.object(
                service_account.Credentials, "from_service_account_info"
            ) as credentials,
            patch.object(refresh, "get_json") as get,
        ):
            read = refresh.google_reader(path, "test@example.invalid")
            self.assertEqual(
                credentials.call_args.kwargs,
                {
                    "subject": "test@example.invalid",
                    "scopes": [
                        "https://www.googleapis.com/auth/admin.directory.user.readonly"
                    ],
                },
            )
            read("12345")
            self.assertEqual(get.call_args.args[0], "admin.googleapis.com")
            self.assertIn("/users/12345?", get.call_args.args[3])
            self.assertIn("isEnforcedIn2Sv", get.call_args.args[3])
