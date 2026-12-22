"""No real identities, dashboard sessions or network calls."""

import base64
import hashlib
import html
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

from netbird import enrollment_login as login

ORIGIN = "https://localhost:32101"
ISSUER = "https://login.example.invalid/oauth2"


class EnrollmentLogin(unittest.TestCase):
    def setUp(self):
        self.steps = []
        self.change = ""
        self.session = "A" * 60
        self.private = self.enterContext(
            patch.object(
                login.pilot,
                "check_private",
                return_value={"email": login.pilot.OWNER, "password": "example"},
            )
        )

    def request(self, path, method="GET", body=None):
        step = urlsplit(path).path
        self.steps.append((method, step))
        if step == login.DISCOVERY:
            info = {
                "issuer": ISSUER,
                "authorization_endpoint": ISSUER + "/auth",
                "token_endpoint": ISSUER + "/token",
                "code_challenge_methods_supported": ["S256"],
            }
            if self.change == "issuer":
                info["issuer"] = ORIGIN
            return 200, "", json.dumps(info).encode()
        if step == login.AUTH:
            self.query = urlsplit(path).query
            self.values = parse_qs(self.query)
            self.assertEqual(self.values["code_challenge_method"], ["S256"])
            self.assertEqual(self.values["redirect_uri"], [ORIGIN + "/nb-auth"])
            return (
                200,
                "",
                f'<a href="{login.LOCAL}?{html.escape(self.query)}">'.encode(),
            )
        if step == login.LOCAL:
            self.form = (
                login.FORM
                + "?"
                + urlencode(
                    {
                        "state": "cookie",
                        "back": {"cold": "", "unexpected": "https://bad.invalid"}.get(
                            self.change,
                            login.AUTH + "?" + self.query + "&prompt=select_account",
                        ),
                    }
                )
            )
            return (
                302,
                ("https://bad.invalid" if self.change == "redirect" else "")
                + self.form,
                b"",
            )
        if step == login.FORM:
            self.assertEqual(path, self.form)
            if method == "GET":
                action = (
                    self.form
                    if self.change != "action"
                    else "https://bad.invalid/login"
                )
                return (
                    200,
                    "",
                    f'<form action="{html.escape(action)}" method="POST"><input name="login"><input name="password"></form>'.encode(),
                )
            if self.change == "challenge":
                return 200, "", b"operator action required"
            back = ORIGIN + "/nb-auth"
            if self.change == "callback":
                back = "https://bad.invalid/nb-auth"
            state = self.values["state"][0] if self.change != "state" else "wrong"
            return 303, back + "?" + urlencode({"code": "example", "state": state}), b""
        self.assertEqual((step, method), (login.TOKEN, "POST"))
        digest = hashlib.sha256(body["code_verifier"].encode()).digest()
        self.assertEqual(
            self.values["code_challenge"],
            [base64.urlsafe_b64encode(digest).decode().rstrip("=")],
        )
        reply = {
            "token_type": "bearer",
            "access_token": self.session,
            "expires_in": 1800,
        }
        if self.change == "refresh":
            reply["refresh_token"] = "unused"
        return 200, "", json.dumps(reply).encode()

    def test_bound_code_and_verifier(self):
        self.assertEqual(login.authorize(self.request, ORIGIN, ISSUER), self.session)
        self.assertEqual(self.steps[-2:], [("POST", login.FORM), ("POST", login.TOKEN)])
        self.private.assert_called_once()

    def test_reject_issuer_redirect_and_form_before_reading_owner(self):
        for self.change in ("issuer", "redirect", "action"):
            with self.subTest(change=self.change), self.assertRaises(ValueError):
                login.authorize(self.request, ORIGIN, ISSUER)
        self.private.assert_not_called()

    def test_only_offline_copy_accepts_a_missing_switch_provider_link(self):
        self.change = "cold"
        with self.assertRaises(ValueError):
            login.authorize(self.request, ORIGIN, ISSUER)
        self.private.assert_not_called()
        self.assertEqual(
            login.authorize(self.request, ORIGIN, ISSUER, offline_restore=True),
            self.session,
        )
        for self.change in (
            "unexpected",
            "redirect",
            "state",
            "callback",
            "challenge",
            "action",
        ):
            with self.subTest(change=self.change), self.assertRaises(ValueError):
                login.authorize(self.request, ORIGIN, ISSUER, offline_restore=True)

    def test_stop_at_challenge_or_changed_callback(self):
        for self.change in ("challenge", "callback", "state"):
            with self.subTest(change=self.change), self.assertRaises(ValueError):
                login.authorize(self.request, ORIGIN, ISSUER)
            self.assertNotIn(("POST", login.TOKEN), self.steps)
        self.change = "refresh"
        with self.assertRaises(ValueError):
            login.authorize(self.request, ORIGIN, ISSUER)

    def controller(self):
        self.owner = {
            "role": "owner",
            "email": login.pilot.OWNER,
            "is_current": True,
            "is_blocked": False,
            "pending_approval": False,
            "is_service_user": False,
        }
        self.site = Mock(assignment="https", zone="test.invalid")
        self.enterContext(
            patch.multiple(
                login.pilot,
                profile=lambda: self.site,
                demo_origin=lambda: ORIGIN,
                configured_origin=lambda: ORIGIN,
                local_origin=lambda: ORIGIN,
            )
        )

        def request(path, method, body, session):
            self.assertEqual(session, self.session)
            if path == login.SELF:
                return 200, "", json.dumps(self.owner).encode()
            if path == login.KEYS and method == "POST":
                return 201, "", b'{"id":"new"}'
            return 204, "", b""

        self.enterContext(patch.object(login, "secure_channel", return_value=request))
        self.enterContext(patch.object(login, "authorize", return_value=self.session))
        self.original = login.pilot.api

    def test_only_current_active_recovery_owner(self):
        self.controller()
        for key, value in (
            ("role", "admin"),
            ("is_blocked", True),
            ("is_current", False),
            ("email", "someone@example.invalid"),
            ("pending_approval", True),
            ("is_service_user", True),
        ):
            with (
                patch.dict(self.owner, {key: value}),
                self.assertRaises(ValueError),
                login.session(self.site, "test", review_only=False),
            ):
                self.fail()
            self.assertIs(self.original, login.pilot.api)

    def test_review_readonly_and_only_delete_own_key(self):
        self.controller()
        key = {"type": "one-off", "usage_limit": 1}
        for readonly in (True, False):
            with login.session(self.site, "test", review_only=readonly):
                api = login.pilot.api
                with self.assertRaises(ValueError):
                    api("/api/users", "POST", {})
                with self.assertRaises(ValueError):
                    api("/api/setup-keys/old", "DELETE")
                if readonly:
                    with self.assertRaises(ValueError):
                        api(login.KEYS, "POST", key)
                else:
                    with self.assertRaises(ValueError):
                        api(login.KEYS, "POST", dict(key, usage_limit=2))
                    api(login.KEYS, "POST", key)
                    api(login.KEYS + "/new", "DELETE")
            self.assertIs(login.pilot.api, self.original)

    def test_private_controller_only(self):
        with self.assertRaises(ValueError):
            login.secure_channel(Path("/tmp"), "0" * 64)
