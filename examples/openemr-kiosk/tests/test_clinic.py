"""Check the private clinic adapter without using credentials or accepting a login."""

import http.client
import json
import secrets
import socket
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlencode

from broker.handoff import challenge
from pilot import clinic, deployment


class ClinicTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = replace(
            deployment.load(
                Path(deployment.__file__).with_name("deployment.example.json")
            ),
            domain="practice.example.invalid",
            zone="example.invalid",
            clinic="record",
            desktop="chosen",
            https_port=443,
            assignment="https",
            provider_client="client-b",
        )
        self.app = Mock(
            cfg=self.cfg, session=None, scope="openid api:oemr user/Patient.read"
        )
        self.socket = self.directory / "c"
        self.server = self.enterContext(clinic.Server(str(self.socket), clinic.Handler))
        self.server.clinic = self.app
        self.args = {
            "client_id": self.cfg.provider_client,
            "redirect_uri": self.cfg.callback(),
            "scope": self.app.scope,
            "state": secrets.token_urlsafe(32),
            "code_challenge": secrets.token_urlsafe(32),
            "response_type": "code",
            "response_mode": "fragment",
            "code_challenge_method": "S256",
        }

    def request(
        self, path, *, route="browser", method="GET", domain=None, body=None, **headers
    ):
        thread = threading.Thread(target=self.server.handle_request, daemon=True)
        thread.start()
        conn = http.client.HTTPConnection("localhost")
        conn.sock = socket.socket(socket.AF_UNIX)
        conn.sock.settimeout(4)
        conn.sock.connect(str(self.socket))
        conn.request(
            method,
            path,
            body=body,
            headers={
                "Host": domain or self.cfg.authority("clinic"),
                "X-DOD-Authority": self.cfg.authority("clinic"),
                "X-DOD-Clinic": route,
                **headers,
            },
        )
        response = conn.getresponse()
        self.headers = response.headers
        self.body = response.read()
        conn.close()
        thread.join(timeout=4)
        return response.status

    def test_mfa_refusal_explains_retry_and_consumes_session(self):
        self.app.advance.side_effect = lambda *args: clinic.Clinic.advance(
            self.app, *args
        )
        path = clinic.RETURN + "?code=must-not-leak&state=must-not-leak"
        headers = {"Cookie": clinic.COOKIE + "=session"}
        for content in (clinic.MODULE_MFA_DENIAL, b"must-not-leak error"):
            self.app.session = {
                "cookie": "session",
                "cookies": {},
                "step": clinic.RETURN,
                "expires": time.monotonic() + 30,
            }
            self.app.cgi.return_value = (403, "", content)
            self.assertEqual(self.request(path, **headers), 403)
            self.assertNotIn(b"must-not-leak", self.body)
            if content == clinic.MODULE_MFA_DENIAL:
                self.assertEqual(self.body, clinic.MFA_RETRY)
                self.assertIsNone(self.app.session)
                self.assertIn("Max-Age=0", self.headers["Set-Cookie"])
            else:
                self.assertNotIn(b"two-step", self.body)
            self.assertEqual(self.request(path, **headers), 403)
            self.assertNotIn(b"two-step", self.body)

    def test_form_can_send_its_origin_but_rejects_null_origin(self):
        self.app.session = {"cookie": "session"}
        self.app.advance.return_value = (200, "", b"form")
        headers = {"Cookie": clinic.COOKIE + "=session"}
        self.assertEqual(self.request(clinic.CONSENT, **headers), 200)
        self.assertEqual(self.headers["Referrer-Policy"], "same-origin")
        self.app.advance.return_value = (303, clinic.GOOGLE + "auth", b"")
        headers.update({"Content-Type": clinic.FORM, "Sec-Fetch-Site": "same-origin"})
        for origin, expected in (("null", 403), (self.cfg.origin("clinic"), 303)):
            self.assertEqual(
                self.request(
                    clinic.CONFIRM,
                    method="POST",
                    Origin=origin,
                    body=b"csrf_token_form=test",
                    **headers,
                ),
                expected,
            )
        self.assertEqual(self.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(self.app.advance.call_count, 2)

    def test_wrong_host_route_and_parameter_confusion(self):
        url = clinic.START + "?" + urlencode(self.args)
        for bad in ("&state=second", "&_REWRITE_COMMAND=other", "&site=other"):
            self.assertEqual(self.request(url + bad), 403)
        for key, value in (
            ("client_id", "other"),
            ("scope", "openid offline_access"),
            ("redirect_uri", "https://other.invalid/"),
            ("code_challenge_method", "plain"),
        ):
            self.assertEqual(
                self.request(clinic.START + "?" + urlencode({**self.args, key: value})),
                403,
            )
        self.assertEqual(self.request(url, domain=self.cfg.authority("workspace")), 403)
        self.assertEqual(self.request(clinic.TOKEN), 403)
        self.assertEqual(self.request(clinic.RETURN + "?code=bad&state=bad"), 403)
        self.assertEqual(self.request(clinic.SEARCH + "?name=labtest&_count=50"), 403)
        self.app.verify.assert_not_called()
        self.app.authorize.assert_not_called()

    def test_broker_request_and_exact_cors(self):
        self.app.authorize.return_value = clinic.GOOGLE + "auth"
        self.app.session = {"cookie": "private"}
        self.assertEqual(self.request(clinic.START + "?" + urlencode(self.args)), 303)
        self.app.verify.assert_called_once_with(urlencode(self.args))
        self.app.authorize.assert_called_once_with(self.args)
        headers = {"Access-Control-Request-Method": "GET", "Origin": clinic.GUEST}
        path = clinic.SEARCH + "?name=labtest&_count=50"
        self.assertEqual(
            self.request(path, route="api", method="OPTIONS", **headers), 204
        )
        for bad in (
            {"Origin": "https://elsewhere.invalid"},
            {"Access-Control-Request-Method": "POST"},
        ):
            self.assertEqual(
                self.request(path, route="api", method="OPTIONS", **{**headers, **bad}),
                403,
            )
        self.assertEqual(
            self.request(path + "&extra=1", route="api", method="OPTIONS", **headers),
            403,
        )
        self.app.read.assert_not_called()

    def test_broker_verifier_matches_original_challenge_once(self):
        app = self.app
        app.fixture = {"secret": "fixture"}
        verifier = secrets.token_urlsafe(48)
        self.assertEqual(len(verifier), 64)
        self.args["code_challenge"] = challenge(verifier)
        app.cgi.return_value = (303, "google", b"")
        clinic.Clinic.authorize(app, self.args)
        app.session["step"] = clinic.SUBMIT
        app.cgi.return_value = (
            303,
            self.cfg.callback() + "#code=single&state=" + self.args["state"],
            b"",
        )
        clinic.Clinic.advance(app, clinic.SUBMIT, "", b"csrf_token_form=test&proceed=1")

        def request(value):
            return urlencode(
                {
                    "client_id": self.cfg.provider_client,
                    "client_secret": "fixture",
                    "redirect_uri": self.cfg.callback(),
                    "grant_type": "authorization_code",
                    "code": "single",
                    "code_verifier": value,
                }
            ).encode()

        app.cgi.reset_mock()
        for bad in (verifier[:-1], "a" * 64, "x" * 129, "a+" * 32):
            with self.assertRaises(ValueError):
                clinic.Clinic.redeem(app, request(bad))
        app.cgi.assert_not_called()
        response = b'{"token_type":"Bearer","access_token":"example","expires_in":3600}'
        app.cgi.return_value = (200, "", response)
        self.assertEqual(clinic.Clinic.redeem(app, request(verifier)), response)
        with self.assertRaises(ValueError):
            clinic.Clinic.redeem(app, request(verifier))
        app.cgi.assert_called_once_with(clinic.TOKEN, body=request(verifier))

    def test_only_the_clinic_google_client(self):
        path = self.directory / "web"
        data = {
            "client_id": "123-client.apps.googleusercontent.com",
            "client_secret": "demo",
            "auth_uri": clinic.GOOGLE + "auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [self.cfg.plan()["google"]["clinic"]],
        }
        path.write_text(json.dumps({"web": data}))
        path.chmod(0o600)
        self.assertEqual(clinic.credentials(self.cfg, path), data)
        for bad in (
            {"redirect_uris": [self.cfg.plan()["google"]["netbird"]]},
            {"javascript_origins": ["https://elsewhere.invalid"]},
            {"token_uri": "https://elsewhere.invalid/token"},
        ):
            path.write_text(json.dumps({"web": data | bad}))
            with self.assertRaises(ValueError):
                clinic.credentials(self.cfg, path)
