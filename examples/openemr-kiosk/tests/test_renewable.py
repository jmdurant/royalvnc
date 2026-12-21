"""Retained pilot only. No live accounts, credentials or network requests."""

import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from test_workspace import LOCAL

from access import pilot_login, policy, refresh, renewable
from maintenance.identity import asset


class RenewableTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "credentials"
        self.config.mkdir(mode=0o700)
        self.cache = self.root / "cache"
        self.desk = replace(LOCAL, vmid=2102)
        self.web = {
            "client_id": "1-pilot.apps.googleusercontent.com",
            "client_secret": "example",
            "refresh_token": "renewable",
        }
        self.response = {
            "token_type": "Bearer",
            "access_token": "short",
            "expires_in": 3600,
            "scope": refresh.USER_SCOPE,
        }
        self.user = {
            "id": "123",
            "primaryEmail": self.desk.email,
            "archived": False,
            "suspended": False,
            "isEnforcedIn2Sv": True,
            "isEnrolledIn2Sv": True,
        }
        self.enterContext(
            patch.dict(os.environ, CREDENTIALS_DIRECTORY=str(self.config))
        )
        self.enterContext(patch.object(renewable, "CONFIG", self.config))
        self.enterContext(patch.object(renewable, "CACHE", self.cache))
        self.enterContext(
            patch.object(
                renewable, "directory", return_value={self.desk.email: self.desk}
            )
        )
        self.clock = self.enterContext(
            patch.object(renewable.time, "time", return_value=100)
        )
        self.reader = Mock(return_value=self.user)
        self.enterContext(
            patch.object(refresh, "directory_reader", return_value=self.reader)
        )
        self.exchange = self.enterContext(
            patch.object(
                pilot_login, "token_request", return_value=(self.response, 100)
            )
        )

    def enroll(self, **changes):
        payload = {
            "web": self.web,
            "google_id": "123",
            "asset": asset(self.desk),
            "email": self.desk.email,
        }
        payload.update(changes)
        with (
            patch.object(renewable, "preflight", return_value=self.desk),
            patch.object(renewable.sys, "stdin", io.StringIO(json.dumps(payload))),
            patch("builtins.print"),
        ):
            renewable.enroll()

    def test_offline_is_opt_in_and_keeps_single_scope(self):
        for options, mode in (({}, "online"), ({"renewable": True}, "offline")):
            uri = pilot_login.authorization(
                self.web["client_id"], "state", "verifier", port=18452, **options
            )
            q = parse_qs(urlsplit(uri).query)
            self.assertEqual(q["access_type"], [mode])
            self.assertEqual(q["scope"], [refresh.USER_SCOPE])
            self.assertEqual(q["include_granted_scopes"], ["false"])
            self.assertEqual(q["code_challenge_method"], ["S256"])
            self.assertEqual(q["redirect_uri"], [pilot_login.redirect(18452)])

    def test_no_credentials_installed_for_another_identity_or_asset(self):
        for change in (
            {"email": "other@example.invalid"},
            {"asset": asset(LOCAL)},
            {"google_id": "234"},
        ):
            with self.assertRaises(ValueError):
                self.enroll(**change)
            self.assertFalse(list(self.config.iterdir()))

    def test_wrong_scope_token_or_expiry_rejected(self):
        for change in (
            {"scope": refresh.USER_SCOPE + " email"},
            {"expires_in": 90},
            {"refresh_token": "other"},
            {"token_type": "Basic"},
            {"access_token": "a\nb"},
        ):
            self.exchange.return_value = (dict(self.response, **change), 100)
            with self.assertRaises(ValueError):
                self.enroll()
            self.assertFalse(list(self.config.iterdir()))
        self.reader.assert_not_called()

    def test_cache_does_not_cache_directory_approval(self):
        self.enroll()
        self.exchange.reset_mock()
        self.assertIn(asset(self.desk), renewable.check()[0])
        for path in [*self.config.iterdir(), self.cache]:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("renewable", self.cache.read_text())
        self.assertNotIn("short", (self.config / "google.json").read_text())
        self.user["suspended"] = True
        self.assertEqual(renewable.check(), ({}, 1))
        self.exchange.assert_called_once_with(
            dict(self.web, grant_type="refresh_token")
        )
        self.clock.return_value = 3610
        self.assertEqual(renewable.check(), ({}, 1))
        self.assertEqual(self.exchange.call_count, 2)

    def test_cold_boot_and_rotated_credentials_force_renewal(self):
        self.enroll()
        renewable.check()
        self.cache.unlink()
        self.exchange.reset_mock()
        renewable.check()
        renewable.private_save(
            self.config / "google.json", dict(self.web, refresh_token="replacement")
        )
        renewable.check()
        self.assertEqual(self.exchange.call_count, 2)
        self.assertEqual(
            self.exchange.call_args.args[0]["refresh_token"], "replacement"
        )

    def test_reader_failure_clears_cache_and_approval(self):
        self.enroll()
        snapshot = self.root / "allowed"
        with patch.object(policy, "now", return_value=101), patch("builtins.print"):
            refresh.run(renewable.check, snapshot)
            self.assertTrue(snapshot.is_file())
            self.reader.side_effect = refresh.DirectoryError(403)
            with self.assertRaises(SystemExit):
                refresh.run(renewable.check, snapshot)
            self.assertFalse(self.cache.exists())
            self.assertFalse(snapshot.exists())
