"""Offline checks for the isolated NetBird pilot. No credentials or Docker needed."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from netbird import pilot


def google_client():
    return {
        "web": {
            "client_id": "123-test.apps.googleusercontent.com",
            "client_secret": "fake-secret",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["https://localhost:18445/oauth2/callback"],
        }
    }


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.groups = {name: "id-" + name for name in pilot.GROUPS | {"All"}}
        self.settings = {
            "embedded_idp_enabled": True,
            "extra": {"user_approval_required": True},
            "peer_expose_enabled": False,
            "regular_users_view_blocked": True,
            "peer_login_expiration_enabled": True,
        }
        self.data = {
            "/api/accounts": [{"settings": self.settings}],
            "/api/users": [{"email": pilot.OWNER}],
            "/api/groups": [
                {"name": name, "id": ident} for name, ident in self.groups.items()
            ],
            "/api/policies": [],
            pilot.PROVIDERS: [],
        }
        for name in pilot.RULES:
            policy = pilot.rule_spec(name, self.groups)
            rule = policy["rules"][0]
            for field in ("sources", "destinations"):
                rule[field] = [{"id": i} for i in rule[field]]
            self.data["/api/policies"].append(policy)
        self.writes = []

        def call(path, method="GET", body=None, *, public=False):
            if method == "GET":
                return self.data.get(path, [])
            self.writes.append((path, method))
            if path == pilot.PROVIDERS and method == "POST":
                self.data[path].append(
                    {"type": body["type"], "client_id": body["client_id"]}
                )
                return self.data[path][0]
            self.fail("Unexpected write")

        self.enterContext(patch.object(pilot, "api", side_effect=call))
        self.enterContext(patch.object(pilot, "ready"))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def device_responses(self, status=400, **token):
        self.data["/oauth2/.well-known/openid-configuration"] = {
            "device_authorization_endpoint": pilot.ISSUER + "/device/code",
            "token_endpoint": pilot.ISSUER + "/token",
        }
        return [
            (
                200,
                json.dumps(
                    {
                        "verification_uri": pilot.ISSUER + "/device",
                        "user_code": "user-fixture",
                        "device_code": "device-fixture",
                        "expires_in": 300,
                    }
                ).encode(),
            ),
            (200, b"<form><input name='user_code'></form>"),
            (status, json.dumps(token).encode()),
        ]

    def test_device_pending_without_admin_token_or_code_output(self):
        responses = self.device_responses(error="authorization_pending")
        with patch.object(pilot, "request_local", side_effect=responses) as request:
            pilot.check_device()
        self.assertEqual(request.call_count, 3)
        self.assertTrue(all(call.kwargs["public"] for call in request.call_args_list))
        self.assertNotIn("fixture", self.output.getvalue())

    def test_device_rejects_surprising_token_response(self):
        for response in (
            self.device_responses(200, access_token="fixture"),
            self.device_responses(error="invalid_request"),
            self.device_responses(error="authorization_pending", id_token="fixture"),
        ):
            with (
                patch.object(pilot, "request_local", side_effect=response),
                self.assertRaises(RuntimeError),
            ):
                pilot.check_device()
        self.assertNotIn("fixture", self.output.getvalue())

    def test_baseline_is_idempotent(self):
        pilot.baseline()
        self.assertFalse(self.writes)

    def test_baseline_refuses_existing_network_or_active_proxy_token(self):
        for path in (
            "peers",
            "networks",
            "routes",
            "setup-keys",
            "reverse-proxies/clusters",
            "reverse-proxies/proxy-tokens",
        ):
            with self.subTest(path=path):
                self.data["/api/" + path] = [{"revoked": False}]
                with self.assertRaises(ValueError):
                    pilot.baseline()
                del self.data["/api/" + path]
        self.assertFalse(self.writes)

    def test_refuse_drift_before_deleting_default(self):
        policies = self.data["/api/policies"]
        policies[0]["rules"][0]["ports"].append("8444")
        group = [{"id": self.groups["All"]}]
        policies.insert(
            0,
            {
                "name": "Default",
                "id": "default",
                "rules": [
                    {
                        "protocol": "all",
                        "action": "accept",
                        "bidirectional": True,
                        "sources": group,
                        "destinations": group,
                    }
                ],
            },
        )
        with self.assertRaises(ValueError):
            pilot.baseline()
        self.assertFalse(self.writes)

    def test_reject_excess_access(self):
        rule = self.data["/api/policies"][0]["rules"][0]
        for change in (
            {"bidirectional": True},
            {"destinations": rule["sources"]},
            {"sources": [{"id": self.groups["All"]}]},
            {"ports": ["443", "8444"]},
            {"port_ranges": [{"start": 1, "end": 65535}]},
        ):
            with (
                self.subTest(change=change),
                patch.dict(rule, change),
                self.assertRaises(ValueError),
            ):
                pilot.verify()

    def test_reject_unsafe_account(self):
        for change in (
            {"extra": {}},
            {"peer_expose_enabled": True},
            {"peer_login_expiration_enabled": False},
        ):
            with (
                self.subTest(change=change),
                patch.dict(self.settings, change),
                self.assertRaises(ValueError),
            ):
                pilot.verify()

    def test_reject_wrong_google_client(self):
        for change in (
            {"client_secret": ""},
            {"client_id": "123-x.apps.googleusercontent.com.invalid"},
            {"token_uri": "https://other.invalid"},
            {"javascript_origins": ["https://other.invalid"]},
            {
                "redirect_uris": [
                    "https://localhost:18445/oauth2/callback",
                    "https://other.invalid",
                ]
            },
            {"redirect_uris": ["https://localhost:18445/callback"]},
        ):
            doc = google_client()
            doc["web"].update(change)
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                pilot.google_request(doc)
        with self.assertRaises(ValueError):
            pilot.google_request({"installed": google_client()["web"]})

    def test_google_registration_never_overwrites_or_logs_credentials(self):
        doc = google_client()
        with patch.object(pilot, "check_private", return_value=doc):
            pilot.google()
            pilot.google()
            self.data[pilot.PROVIDERS][0]["client_id"] = "different"
            with self.assertRaises(ValueError):
                pilot.google()
        self.assertEqual(self.writes, [(pilot.PROVIDERS, "POST")])
        for key in ("client_id", "client_secret"):
            self.assertNotIn(doc["web"][key], self.output.getvalue())

    def test_private_google_file(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "client.json"
            file.write_text(json.dumps(google_client()))
            file.chmod(0o640)
            with self.assertRaises(ValueError):
                pilot.check_private(file)
            file.chmod(0o600)
            link = file.with_suffix(".link")
            link.symlink_to(file)
            with self.assertRaises(ValueError):
                pilot.check_private(link)
            self.assertEqual(pilot.check_private(file), google_client())
