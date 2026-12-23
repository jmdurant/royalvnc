"""Synthetic staff only. The HTTPS token endpoint is the one test double here."""

import base64
import hashlib
import io
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

from test_workspace import ENTRY, LOCAL, PROXY, request

from access import policy, refresh
from broker.handoff import Handoff, challenge
from broker.workspace import Workspace
from maintenance.identity import asset
from pilot import deployment, manager

KEY = asset(LOCAL)
SESSION = "f" * 32
STAFF = "cfa4905d-2b71-4143-b8a7-35eda27e30ce"
SERVER = "https://clinic.invalid/openemr"
SCOPES = ["openid", "api:oemr", "user/Patient.read"]


class HandoffTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        assignments = root / "desks"
        assignments.mkdir()
        self.assignment = assignments / "local.json"
        self.assignment.write_text(json.dumps(asdict(LOCAL)))
        self.clock = self.enterContext(patch.object(policy, "now", return_value=11))
        self.enterContext(patch.object(policy, "SNAPSHOT", root / "access.json"))
        self.enterContext(patch.object(policy, "SUSPENSIONS", root))
        self.enterContext(patch.object(policy, "OWNER", os.getuid()))
        self.approve()
        self.config = {
            "server": SERVER,
            "bindings": {
                KEY: {
                    "uuid": STAFF,
                    "client_id": "web",
                    "secret": "server-only",
                    "google_id": "1234",
                }
            },
        }
        self.policy = Handoff(
            self.config,
            {"provider": {"role": "user", "scopes": [*SCOPES, "offline_access"]}},
            self.clock,
        )
        self.app = Workspace(
            ENTRY,
            PROXY,
            {LOCAL.email: LOCAL},
            {},
            root / "holds",
            assignments,
            protected=True,
            handoff=self.policy,
        )
        self.conn = self.enterContext(patch("http.client.HTTPSConnection")).return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.getheader.return_value = "application/json; charset=UTF-8"
        self.issue()

    def approve(self, subject="1234"):
        refresh.publish(
            policy.SNAPSHOT, self.clock(), {KEY: {"mode": "google", "google_id": subject}}
        )

    def issue(self, **claims):
        payload = {"sub": STAFF, "aud": ["web"], "scopes": SCOPES}
        payload.update(claims)
        token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        self.response.read.return_value = json.dumps(
            {
                "access_token": "header." + token + ".fixture",
                "expires_in": 3599,
                "token_type": "Bearer",
                "id_token": "private",
                "scope": "openid user/Patient.read",
            }
        ).encode()

    def begin(self):
        status, headers, url = request(self.app, LOCAL, "/signin")
        self.assertEqual(status, 200)
        self.assertNotIn(b"server-only", url)
        self.assertIn("HttpOnly; SameSite=Lax", headers["Set-Cookie"])
        self.assertIn("Secure", headers["Set-Cookie"])
        self.cookie = headers["Set-Cookie"].split(";")[0]
        self.params = parse_qs(urlsplit(url.decode()).query, strict_parsing=True)
        self.assertEqual(self.params["scope"], [" ".join(SCOPES)])
        self.assertEqual(self.params["code_challenge_method"], ["S256"])

    def callback(self, **changes):
        fragment = changes.pop(
            "fragment", urlencode({"state": self.params["state"][0], "code": "issued"})
        )
        args = {
            "HTTP_COOKIE": self.cookie,
            "CONTENT_LENGTH": str(len(fragment)),
            "CONTENT_TYPE": "application/x-www-form-urlencoded",
        }
        args["wsgi.input"] = io.BytesIO(fragment.encode())
        args.update(changes)
        return request(self.app, LOCAL, "/complete", **args)

    def bind(self):
        return request(
            self.app, LOCAL, "/bind", HTTP_COOKIE=self.cookie, HTTP_X_DOD_SESSION=SESSION
        )[0]

    def grant(self):
        self.begin()
        status, headers, body = request(
            self.app, LOCAL, "/callback", HTTP_COOKIE=self.cookie, REQUEST_METHOD="GET"
        )
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        self.assertIn(b"history.replaceState", body)
        self.assertEqual(self.callback()[0], 204)
        self.assertEqual(self.bind(), 204)

    def guest(self, **changes):
        env = {
            "REMOTE_ADDR": LOCAL.peer,
            "PATH_INFO": "/guest-handoff",
            "REQUEST_METHOD": "POST",
            "HTTP_X_DOD_ASSET": KEY,
            "HTTP_X_DOD_SESSION": SESSION,
            "HTTP_X_DOD_SERVER": SERVER,
            "HTTP_X_DOD_CLIENT": "web",
        }
        reply = Mock()
        (body,) = self.app(dict(env, **changes), reply)
        return int(reply.call_args.args[0].split()[0]), body

    def test_suspension_stops_already_bound_handoff_before_exchange(self):
        self.grant()
        policy.suspension("1234").touch()
        self.approve()
        self.assertEqual(self.guest(), (403, b""))
        self.assertEqual(self.guest(PATH_INFO="/guest-access"), (403, b""))
        for path in ("/signin", "/access", "/wake", "/ready"):
            self.assertEqual(request(self.app, LOCAL, path)[0], 403)
        self.conn.request.assert_not_called()

    def test_lost_desktop_membership_stops_guest_renewal_and_claim(self):
        self.grant()
        self.app.embedded = True
        with patch.object(policy, "proxy_source", return_value=None):
            self.assertEqual(self.guest(PATH_INFO="/guest-access"), (403, b""))
            self.assertEqual(self.guest(), (403, b""))
            self.conn.request.assert_not_called()
        with patch.object(policy, "proxy_source", side_effect=["100.75.1.8", None]):
            self.assertEqual(self.guest(), (403, b""))
            self.conn.request.assert_called_once()

    def test_embedded_source_rotation_is_separate_from_desktop_identity(self):
        self.app.embedded = True
        live = "100.75.1.8"
        with patch.object(policy, "proxy_source", return_value=live) as source:
            def check(addr):
                return self.guest(PATH_INFO="/guest-access",HTTP_X_DOD_PROXY_CHECK=addr)[0]

            self.assertEqual(request(self.app, LOCAL, "/access", REMOTE_ADDR=live)[0], 204)
            self.assertEqual(check(live), 204)
            self.assertEqual(check(LOCAL.proxy), 403)
            self.assertEqual(request(self.app, LOCAL, "/access", HTTP_X_FORWARDED_FOR=live)[0], 403)
            for replacement in (None, LOCAL.peer, "100.75.1.9"):
                source.return_value = replacement
                self.assertEqual(check(live), 403)
                self.assertEqual(request(self.app, LOCAL, "/access", REMOTE_ADDR=live)[0], 403)
                self.assertEqual(request(self.app, LOCAL, "/access", REMOTE_ADDR=LOCAL.peer)[0], 403)

    def test_exact_signin_is_consumed_once_and_expires(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.policy.receipts = folder
        with (
            patch.object(manager, "RUNTIME", folder),
            patch("broker.handoff.time.CLOCK_BOOTTIME", 0, create=True),
            patch("broker.handoff.time.clock_gettime", return_value=55),
        ):
            self.begin()
            receipt = folder / (KEY + ".signin")
            self.assertNotIn(self.params["state"][0], receipt.read_text())
            digest = hashlib.sha256(urlencode(self.params, doseq=True).encode()).hexdigest()
            for value, now in (("0"*64, 56), (digest, 54), (digest, 235)):
                with self.assertRaises(ValueError):
                    manager.claim(KEY, value, now)
            manager.claim(KEY, digest, 56)
            with self.assertRaises(FileNotFoundError):
                manager.claim(KEY, digest, 57)
            self.begin()
            with self.assertRaises(ValueError):
                manager.claim(KEY, digest, 58)

    def test_only_one_direct_claim_can_exchange_the_code(self):
        self.grant()
        self.assertEqual(self.bind(), 403)
        self.assertEqual(self.callback()[0], 403)
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda _: self.guest(), range(6)))
        self.assertEqual(sorted(x[0] for x in outcomes), [200] + [425] * 5)
        (token,) = [json.loads(data) for status, data in outcomes if status == 200]
        self.assertEqual(
            set(token),
            {"server", "client_id", "scope", "access_token", "token_type", "expires_in"},
        )
        self.conn.request.assert_called_once()
        method, path, body, _ = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/openemr/oauth2/default/token"))
        args = parse_qs(body)
        self.assertEqual(challenge(args["code_verifier"][0]), self.params["code_challenge"][0])
        self.assertEqual(args["client_secret"], ["server-only"])
        self.assertEqual(args["redirect_uri"], [f"https://{LOCAL.host}/workspace/callback"])

    def test_large_provider_code_goes_in_post_body_only(self):
        self.begin()
        data = urlencode({"state": self.params["state"][0], "code": "a" * 8500})
        self.assertEqual(self.params["response_mode"], ["fragment"])
        self.assertEqual(
            request(
                self.app,
                LOCAL,
                "/callback",
                HTTP_COOKIE=self.cookie,
                REQUEST_METHOD="GET",
                QUERY_STRING=data,
            )[0],
            403,
        )
        self.assertEqual(self.callback(fragment=data + "x" * 25000)[0], 403)
        self.assertEqual(self.callback(fragment=data)[0], 204)
        self.assertEqual(self.bind(), 204)
        self.assertEqual(self.guest()[0], 200)

    def test_wrong_browser_employee_or_state(self):
        for change in (
            {"REMOTE_ADDR": LOCAL.peer},
            {"HTTP_HOST": ENTRY},
            {"HTTP_ORIGIN": "null"},
            {"HTTP_X_NETBIRD_USER": "other@example.invalid"},
        ):
            self.assertEqual(request(self.app, LOCAL, "/signin", **change)[0], 403)
        self.begin()
        self.assertEqual(self.bind(), 403)
        for change in (
            {"HTTP_COOKIE": ""},
            {"REQUEST_METHOD": "GET"},
            {"fragment": "state=unrelated&code=fake"},
            {"fragment": "state=x&state=y&code=a"},
            {"HTTP_X_NETBIRD_USER": ""},
        ):
            self.assertEqual(self.callback(**change)[0], 403)
        self.approve("5678")
        self.assertEqual(self.callback()[0], 403)
        self.conn.request.assert_not_called()

    def test_expired_or_replaced(self):
        self.begin()
        self.clock.return_value += 301
        self.approve()
        self.assertEqual(self.callback()[0], 403)
        self.grant()
        self.clock.return_value += 51
        self.approve()
        self.assertNotEqual(self.guest()[0], 200)
        self.grant()
        self.assignment.unlink()
        self.assertEqual(self.guest(), (503, b""))
        self.conn.request.assert_not_called()

    def test_guest_cannot_select_another_desktop_or_endpoint(self):
        self.grant()
        for change in (
            {"REMOTE_ADDR": PROXY},
            {"HTTP_X_NETBIRD_USER": LOCAL.email},
            {"HTTP_ORIGIN": "null"},
            {"HTTP_X_DOD_ASSET": "a" * 64},
            {"HTTP_X_DOD_CLIENT": "other"},
            {"HTTP_X_DOD_SERVER": "https://other.invalid"},
            {"HTTP_X_DOD_SESSION": "e" * 32},
        ):
            self.assertEqual(self.guest(**change), (403, b""))
        self.conn.request.assert_not_called()

    def test_guest_checks_provider_before_session_and_without_spending_a_code(self):
        self.grant()
        for change in (
            {"HTTP_X_DOD_SERVER": None},
            {"HTTP_X_DOD_CLIENT": None},
            {"HTTP_X_DOD_SERVER": "https://other.invalid"},
            {"HTTP_X_DOD_CLIENT": "another"},
        ):
            self.assertEqual(self.guest(PATH_INFO="/guest-access", **change), (403, b""))
        self.assertEqual(self.guest(PATH_INFO="/guest-access"), (204, b""))
        self.conn.request.assert_not_called()
        self.assertEqual(self.guest()[0], 200)

    def test_no_token_when_revoked_during_exchange(self):
        self.grant()

        def revoke(_):
            policy.SNAPSHOT.unlink()
            return self.response.read.return_value

        self.response.read.side_effect = revoke
        self.assertEqual(self.guest(), (403, b""))

    def test_administrator_still_uses_handoff_and_refuses_a_patient_token(self):
        binding = self.config["bindings"][KEY]
        with (
            patch.dict(binding, clinic_access="invalid"),
            self.assertRaises(ValueError),
        ):
            Handoff(
                self.config,
                {"provider": {"role": "user", "scopes": SCOPES}},
                self.clock,
            )
        with patch.dict(binding, clinic_access=deployment.CREDENTIALING):
            status, _, page = request(self.app, LOCAL, "/", REQUEST_METHOD="GET")
            self.assertEqual(status, 200)
            self.assertIn(b"Credentialing", page)
            self.assertIn(b'data-clinic-access="credentialing"', page)
            self.assertNotIn(b"data-application=", page)
            status, headers, url = request(self.app, LOCAL, "/signin")
            self.assertEqual(status, 200)
            self.params = parse_qs(urlsplit(url.decode()).query)
            self.assertEqual(
                self.params["scope"], [" ".join(deployment.CREDENTIAL_SCOPES)]
            )
            self.cookie = headers["Set-Cookie"].split(";")[0]
            self.assertEqual(self.callback()[0], 204)
            self.assertEqual(self.bind(), 204)
            self.issue()
            self.assertEqual(self.guest(), (403, b""))

    def test_bad_claims_or_redirect_spend_the_authorization(self):
        for claims in [
            {"sub": "other"},
            {"aud": "other"},
            {"scopes": SCOPES[:2]},
            {"scopes": [*SCOPES, "offline_access"]},
        ]:
            self.grant()
            self.issue(**claims)
            self.assertEqual(self.guest(), (403, b""))
            self.assertEqual(self.guest(), (425, b""))
        self.grant()
        self.response.status = 302
        self.assertEqual(self.guest(), (403, b""))
        self.assertEqual(self.guest(), (425, b""))

    def test_lab_and_legacy_decisions_cannot_enable_sso(self):
        with self.assertRaises(ValueError):
            Workspace(ENTRY, PROXY, {}, {}, handoff=self.policy)
        refresh.publish(policy.SNAPSHOT, 10, {KEY: "google"})
        self.assertEqual(request(self.app, LOCAL, "/signin")[0], 403)
        self.config["server"] = "http://clinic.invalid"
        with self.assertRaises(ValueError):
            Handoff(self.config, {})

    def test_desktop_requires_the_same_subject_as_openemr(self):
        provider = self.app.providers[LOCAL.provider] = Mock()
        entry = {"HTTP_HOST": ENTRY, "REMOTE_ADDR": PROXY, "REQUEST_METHOD": "GET"}
        for record in ("google", {"mode": "google"}, {"mode": "google", "google_id": "9876"}):
            refresh.publish(policy.SNAPSHOT, self.clock(), {KEY: record})
            self.assertEqual(request(self.app, LOCAL, "/", **entry)[0], 403)
            for path in ("/access", "/ready", "/wake", "/signin"):
                self.assertEqual(request(self.app, LOCAL, path)[0], 403)
            self.assertEqual(self.guest(PATH_INFO="/guest-access"), (403, b""))
        self.approve()
        with patch.dict(self.policy.bindings, clear=True):
            self.assertEqual(request(self.app, LOCAL)[0], 403)
        provider.ready.assert_not_called()
        provider.ready.side_effect = [False, True]
        self.assertEqual(request(self.app, LOCAL, "/", **entry)[0], 302)
        self.assertEqual(request(self.app, LOCAL)[0], 202)
        provider.ready.assert_called_once_with(LOCAL, True)
        self.assertEqual(request(self.app, LOCAL, "/ready")[0], 204)
        provider.ready.assert_called_with(LOCAL, False)
        self.assertEqual(self.guest(PATH_INFO="/guest-access"), (204, b""))
        self.grant()
        self.assertEqual(self.guest()[0], 200)

    def test_recheck_after_waiting_for_the_desk_and_after_provider_io(self):
        provider = self.app.providers[LOCAL.provider] = Mock()
        waiting = MagicMock()
        waiting.__enter__.side_effect = policy.SNAPSHOT.unlink
        with patch.dict(self.app.locks, {LOCAL.email: waiting}):
            self.assertEqual(request(self.app, LOCAL)[0], 403)
        provider.ready.assert_not_called()
        self.approve()
        provider.ready.side_effect = lambda *_: self.approve("5678") or True
        self.assertEqual(request(self.app, LOCAL, "/ready")[0], 403)
        provider.ready.assert_called_once_with(LOCAL, False)
