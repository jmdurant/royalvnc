"""Check the disposable manager's online-only grant boundary."""

import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

from test_workspace import CLOUD, LOCAL

from access import pilot, pilot_bind, pilot_login, refresh
from broker import assignment
from broker.assignment import hostname
from broker.handoff import Handoff, challenge
from maintenance.identity import asset
from pilot import deployment


class PilotTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(pilot.time, "time", return_value=100))
        self.reader = self.enterContext(patch.object(refresh, "directory_reader"))
        self.reader.return_value = Mock(
            return_value={
                "id": "123",
                "primaryEmail": LOCAL.email,
                "suspended": False,
                "archived": False,
                "isEnrolledIn2Sv": True,
                "isEnforcedIn2Sv": True,
            }
        )
        self.grant = {
            "asset": asset(LOCAL),
            "email": LOCAL.email,
            "google_id": "123",
            "scope": refresh.USER_SCOPE,
            "expires": 3000,
            "access_token": "temporary",
        }
        self.desks = {LOCAL.email: LOCAL}

    def test_reads_pinned_account_and_rechecks_policy(self):
        self.assertEqual(
            pilot.check(self.desks, self.grant),
            (
                {asset(LOCAL): {"mode": "google", "google_id": "123"}},
                1,
            ),
        )
        self.reader.return_value.assert_called_once_with("123")
        original = self.reader.return_value.return_value
        for changes in (
            {"id": "456"},
            {"isEnforcedIn2Sv": False},
            {"primaryEmail": CLOUD.email},
        ):
            self.reader.return_value.return_value = dict(original, **changes)
            self.assertEqual(pilot.check(self.desks, self.grant), ({}, 1))

    def test_no_request_with_invalid_or_expiring_grant(self):
        for change in (
            {"asset": asset(CLOUD)},
            {"expires": 145},
            {"expires": 3701},
            {"expires": 1},
            {"email": CLOUD.email},
            {"access_token": ""},
            {"google_id": "123?"},
            {"refresh_token": "offline"},
            {"scope": refresh.USER_SCOPE + " email"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                pilot.check(self.desks, dict(self.grant, **change))
        with self.assertRaises(ValueError):
            pilot.check({**self.desks, CLOUD.email: CLOUD}, self.grant)
        self.reader.assert_not_called()

    def test_reader_client_is_separate_and_only_accepts_loopback(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "directory.json"
            web = {
                "client_id": "123-abc.apps.googleusercontent.com",
                "client_secret": "test",
                "redirect_uris": [pilot_login.redirect(18452)],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
            path.write_text(json.dumps({"web": web}))
            path.chmod(0o600)
            self.assertEqual(
                pilot_login.client(path, 18452)["client_id"], web["client_id"]
            )
            for other in (
                {
                    "redirect_uris": [
                        pilot_login.redirect(18452),
                        "https://other.invalid",
                    ]
                },
                {"javascript_origins": ["https://other.invalid"]},
                {"token_uri": "https://other.invalid"},
            ):
                path.write_text(json.dumps({"web": web | other}))
                with self.assertRaises(ValueError):
                    pilot_login.client(path, 18452)

    def test_online_scope_and_bound_callback(self):
        url = pilot_login.authorization("client", "state", "verifier", port=18452)
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["scope"], [refresh.USER_SCOPE])
        self.assertEqual(query["access_type"], ["online"])
        self.assertEqual(query["include_granted_scopes"], ["false"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["code_challenge"], [challenge("verifier")])
        returned = urlencode(
            {"state": "state", "code": "value", "scope": refresh.USER_SCOPE}
        )
        self.assertEqual(pilot_login.callback(returned, "state"), "value")
        for suffix in ("&state=state", "&code=another", "&scope=openid", "%20email"):
            with self.assertRaises(ValueError):
                pilot_login.callback(returned + suffix, "state")
        with self.assertRaises(ValueError):
            pilot_login.callback(returned, "other")
        with self.assertRaises(PermissionError):
            pilot_login.callback(returned + "&error=access_denied", "state")

    def test_online_grant_pins_primary_email_and_rejects_scope_drift(self):
        token = {
            "access_token": "temporary",
            "scope": refresh.USER_SCOPE,
            "token_type": "Bearer",
            "expires_in": 2900,
        }
        for change in (
            {"refresh_token": "persistent"},
            {"scope": refresh.USER_SCOPE + " email"},
            {"expires_in": 3601},
            {"expires_in": 45},
            {"token_type": "unexpected"},
        ):
            with self.assertRaises(ValueError):
                pilot_login.select(token | change, 100, LOCAL.email, asset(LOCAL))
        self.reader.assert_not_called()
        grant = pilot_login.select(token, 100, LOCAL.email, asset(LOCAL))
        self.assertEqual(grant, self.grant)
        self.reader.return_value.assert_called_once_with(LOCAL.email)
        for field in ("isEnrolledIn2Sv", "isEnforcedIn2Sv"):
            self.reader.return_value.return_value[field] = False
            with self.assertRaises(ValueError):
                pilot_login.select(token, 100, LOCAL.email, asset(LOCAL))
            self.reader.return_value.return_value[field] = True
        with self.assertRaises(ValueError):
            pilot_login.select(token, 100, CLOUD.email, asset(LOCAL))

    def test_exact_assignment_and_separate_reader_credential(self):
        cfg = self.profile()
        desk = replace(
            LOCAL, host=cfg.assigned("desktop"), vmid=cfg.vmid, node=cfg.node
        )
        desks = {desk.email: desk}
        key = asset(desk)
        data = {
            "callback": Handoff.callback(desk),
            "email": desk.email,
            "certificate": hashlib.sha256(b"clinic").hexdigest(),
        }
        self.assertEqual(pilot_bind.assignment(desks, data, key, b"clinic"), key)
        for changed, k, cert in [
            (
                {"callback": "https://desk.dod.localhost:18443/workspace/callback"},
                key,
                b"clinic",
            ),
            ({"email": CLOUD.email}, key, b"clinic"),
            ({}, key, b"other"),
            ({}, asset(LOCAL), b"clinic"),
        ]:
            with self.assertRaises(ValueError):
                pilot_bind.assignment(desks, data | changed, k, cert)
        with self.assertRaises(ValueError):
            pilot_bind.assignment(self.desks, data, asset(LOCAL), b"clinic")
        profile = {
            "provider": {
                "role": "user",
                "scopes": ["openid", "api:oemr", "user/Patient.read"],
            }
        }
        data.update(
            uuid="01234567-89ab-cdef-0123-456789abcdef",
            secret="clinic-only",
            grant=dict(self.grant, asset=key),
        )
        config = pilot_bind.binding(desks, key, data, profile, cfg)
        self.assertEqual(set(config["bindings"]), {key})
        self.assertEqual(
            set(config["bindings"][key]), {"secret", "google_id", "uuid", "client_id"}
        )
        self.assertNotIn(self.grant["access_token"], json.dumps(config))
        self.reader.return_value.assert_called_once_with("123")
        self.reader.return_value.return_value["id"] = "999"
        with self.assertRaises(ValueError):
            pilot_bind.binding(desks, key, data, profile, cfg)

    def profile(self):
        file = Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
        cfg = deployment.load(file)
        self.enterContext(patch.object(assignment, "PROFILE", file))
        self.enterContext(patch.object(deployment, "load", return_value=cfg))
        return cfg

    def test_loopback_origin_preserves_exact_port(self):
        self.profile()
        for label in ("workspace", "desk02"):
            origin = label + ".dod.localhost:18443"
            self.assertEqual(hostname(origin), origin)
        for invalid in (
            "desk.dod.localhost:18443",
            "desk.dod.localhost:18444",
            "desk02.dod.localhost:18444",
            "desk02.dod.localhost:18443.evil.com",
            "desk03.dod.localhost:18443",
            "desk.example.com:18443",
            "desk.dod.localhost:18443.evil.com",
            "desk.dod.localhost:18443@localhost",
        ):
            with self.assertRaises(ValueError):
                hostname(invalid)
