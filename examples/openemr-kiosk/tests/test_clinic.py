"""Check the private clinic adapter without using credentials or accepting a login."""

import http.client
import json
import secrets
import socket
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlencode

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

    def request(self, path, *, route="browser", method="GET", domain=None, **headers):
        thread = threading.Thread(target=self.server.handle_request, daemon=True)
        thread.start()
        conn = http.client.HTTPConnection("localhost")
        conn.sock = socket.socket(socket.AF_UNIX)
        conn.sock.settimeout(4)
        conn.sock.connect(str(self.socket))
        conn.request(
            method,
            path,
            headers={
                "Host": domain or self.cfg.authority("clinic"),
                "X-DOD-Authority": self.cfg.authority("clinic"),
                "X-DOD-Clinic": route,
                **headers,
            },
        )
        response = conn.getresponse()
        response.read()
        conn.close()
        thread.join(timeout=4)
        return response.status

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
