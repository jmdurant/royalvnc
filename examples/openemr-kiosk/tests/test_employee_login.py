"""Exercise the private enrollment handoff with synthetic identities only."""

import base64
import hashlib
import http.client
import json
import socket
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from netbird import employee_login as employee
from pilot import employee_login as mac

try:
    import jwt
except ImportError:
    jwt = None

ISSUER = "https://login.example.invalid/oauth2"
CODE = "test-code-for-private-login"
STATE = "example-state"
SUBJECT = hashlib.sha256(b"123").hexdigest()
IDENTIFIER = (
    base64.urlsafe_b64encode(b"\x0a\x03123\x12\x0bgoogle-test").decode().rstrip("=")
)
EMAIL = "employee@example.invalid"
EXPECTED = {
    "subject": SUBJECT,
    "connector": "google-test",
    "issuer": ISSUER,
    "email": hashlib.sha256(EMAIL.encode()).hexdigest(),
    "redirect": "http://localhost:34154/",
}


class EmployeeLogin(unittest.TestCase):
    def test_require_unambiguous_readable_controller_addresses(self):
        owner = {"email": employee.pilot.OWNER}
        employee.check_available(
            [owner, {"email": "another@example.invalid"}], EXPECTED["email"]
        )
        for users in (
            [],
            [owner, owner],
            [{"email": EMAIL}],
            [owner, {"email": EMAIL.upper()}],
            [owner, {"email": "ciphertext"}],
            [owner, {"email": None}],
        ):
            with self.subTest(users=users), self.assertRaises(ValueError):
                employee.check_available(users, EXPECTED["email"])

    def test_pkce_and_no_offline_or_group_access(self):
        verifier, params = mac.parameters(EXPECTED)
        self.assertEqual(params["scope"], "openid profile email")
        self.assertEqual(params["client_id"], "netbird-cli")
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertEqual(
            params["code_challenge"],
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("="),
        )
        self.assertNotEqual(params["state"], params["nonce"])
        self.assertNotIn(verifier, params.values())
        self.assertNotEqual(mac.parameters(EXPECTED)[1]["state"], params["state"])

    def test_redirect_is_exact_and_callback_must_be_bound(self):
        for uri in (
            "http://localhost:1/",
            "https://localhost:34000/",
            "http://localhost:34000/login",
            "http://other.invalid:34000/",
            "http://localhost:34000/?a",
            "http://user@localhost:34000/",
            "http://localhost:34000/#fragment",
        ):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                employee.callback(uri)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            uri = f"http://localhost:{listener.getsockname()[1]}/"
            with self.assertRaises(OSError), mac.callback(uri, STATE):
                self.fail("Must not take over an existing listener")

    def test_callback_rejects_other_host_and_state_then_closes(self):
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        uri = f"http://localhost:{port}/"
        host = f"localhost:{port}"
        path = f"/?code={CODE}&state={STATE}"
        with mac.callback(uri, STATE) as wait, ThreadPoolExecutor(1) as pool:
            response = pool.submit(wait)
            for domain, target, expected in (
                ("wrong.invalid", path, 403),
                (host, path + "wrong", 403),
                (host, path + "&state=second", 403),
                (host, path + "&code=second", 403),
                (host, path, 200),
            ):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    conn.request("GET", target, headers={"Host": domain})
                    with conn.getresponse() as result:
                        self.assertEqual(result.status, expected)
                        self.assertNotIn(CODE.encode(), result.read())
                        if expected == 200:
                            self.assertEqual(
                                result.getheader("Cache-Control"), "no-store"
                            )
                finally:
                    conn.close()
            self.assertEqual(response.result(timeout=3), CODE)
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1).close()

    def flow(self):
        self.app = SimpleNamespace(cfg="site")
        self.record = self.app, "proposed", EXPECTED
        self.review = self.enterContext(
            patch.object(mac, "review", return_value=self.record)
        )
        self.control = self.enterContext(
            patch.object(mac, "controller", side_effect=[EXPECTED, {"attempted": True}])
        )
        self.enterContext(
            patch.object(mac, "probe", return_value="https://login.example.invalid")
        )
        self.enterContext(
            patch.object(mac, "callback", return_value=nullcontext(lambda: CODE))
        )
        self.open = self.enterContext(patch.object(mac.subprocess, "run"))
        self.audit = self.enterContext(patch.object(mac.admin, "audit"))
        self.confirm = self.enterContext(
            patch.object(
                mac.credentialing_identity,
                "reviewed",
                return_value=(
                    self.app,
                    "proposed",
                    EMAIL,
                    SUBJECT,
                    b"pending-approval\n",
                ),
            )
        )

    def test_default_never_opens_browser_or_exchanges(self):
        self.flow()
        self.assertIn("No employee", mac.run("candidate", "revision", False))
        self.open.assert_not_called()
        self.control.assert_called_once_with(self.app, EXPECTED)
        self.audit.assert_not_called()

    def test_install_keeps_the_controller_template_and_separate_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            candidate = root / "future.json"
            candidate.touch()
            review = mac.admin.Review(candidate=candidate, folder=root / "operator")
            revision = "a" * 24
            with (
                patch.object(mac.admin.deployment, "BASE", root),
                patch.object(
                    mac.workspace, "agent_python", return_value=sys.executable
                ),
                patch.object(review, "proposal") as validate,
                patch.object(mac.admin.subprocess, "run") as verify,
            ):
                mac.admin.install(review, employee_revision=revision)
            validate.assert_called_once_with(revision)
            self.assertEqual(verify.call_args.args[0][1:], ["--check"])
            (folder,) = review.folder.glob("console-*")
            self.assertTrue((folder / "pilot/controller.yaml").is_file())
            self.assertTrue((folder / "netbird/employee_login.py").is_file())
            (cmd,) = root.glob("*.command")
            self.assertEqual(cmd.name, "Workspace Enrollment.command")
            self.assertEqual(cmd.stat().st_mode & 0o777, 0o700)
            self.assertIn(revision + " --sign-in", cmd.read_text())
            self.assertNotIn(EMAIL, cmd.read_text())

    def test_installed_launcher_check_suppresses_browser_and_enrollment(self):
        self.flow()
        with patch.object(
            sys,
            "argv",
            ["launcher", "--candidate", "proposed", "revision", "--sign-in", "--check"],
        ):
            mac.main()
        self.open.assert_not_called()
        self.control.assert_called_once_with(self.app, EXPECTED)
        self.audit.assert_not_called()

    def test_changed_assignment_during_login_blocks_exchange(self):
        self.flow()
        self.review.side_effect = [self.record, (self.app, "changed", EXPECTED)]
        with self.assertRaises(ValueError):
            mac.run("candidate", "revision", True)
        self.control.assert_called_once_with(self.app, EXPECTED)
        self.confirm.assert_not_called()

    def test_pending_requires_independent_confirmation(self):
        self.flow()
        self.assertIn("pending", mac.run("candidate", "revision", True))
        self.assertEqual(self.review.call_count, 2)
        self.assertEqual(self.audit.call_count, 2)
        self.assertNotIn(EMAIL, str(self.audit.call_args_list))
        self.assertNotIn(CODE, str(self.audit.call_args_list))
        self.assertEqual(self.control.call_args.args[1]["exchange"]["code"], CODE)
        self.control.side_effect = [EXPECTED, {"attempted": True}]
        self.confirm.return_value = (
            self.app,
            "proposed",
            EMAIL,
            SUBJECT,
            b"unassigned\n",
        )
        with self.assertRaises(ValueError):
            mac.run("candidate", "revision", True)
        self.assertEqual(self.audit.call_count, 3)


@unittest.skipUnless(jwt, "Install PyJWT with cryptography for signed enrollment tests")
class Exchange(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cryptography.hazmat.primitives.asymmetric import rsa

        cls.signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.signer.public_key()))
        cls.key = dict(pub, kid="test-key", alg="RS256", use="sig")

    def setUp(self):
        self.data = {"code": CODE, "nonce": "n" * 43, "verifier": "v" * 86}
        self.calls = []

    def request(self, path, method="GET", body=None, *, session=None):
        self.calls.append(path)
        if path == employee.login.TOKEN:
            self.assertEqual(method, "POST")
            self.assertEqual(body["code_verifier"], self.data["verifier"])
            self.assertEqual(body["redirect_uri"], EXPECTED["redirect"])
            self.assertIsNone(session)
            return 200, "", json.dumps(self.response).encode()
        if path == employee.KEYS:
            self.assertIsNone(session)
            return 200, "", json.dumps({"keys": [self.key]}).encode()
        self.assertEqual(path, "/api/users/current")
        self.assertEqual(method, "GET")
        self.assertEqual(session, self.response["access_token"])
        return 401, "", b"pending"

    def issue(self, access=None, identity=None):
        now = int(time.time())
        claims = {
            "email": EMAIL,
            "email_verified": True,
            "iss": ISSUER,
            "sub": IDENTIFIER,
            "iat": now,
            "exp": now + 1800,
            "aud": employee.CLIENT,
            "nonce": self.data["nonce"],
        }

        def sign(changes):
            return jwt.encode(
                {**claims, **changes},
                self.signer,
                algorithm="RS256",
                headers={"kid": self.key["kid"]},
            )

        token = sign(access or {})
        identity = sign(
            {
                "at_hash": employee.digest(token),
                "c_hash": employee.digest(CODE),
                **(identity or {}),
            }
        )
        self.response = {
            "access_token": token,
            "id_token": identity,
            "token_type": "Bearer",
            "expires_in": 1800,
        }
        self.calls.clear()

    def test_only_verified_employee_reaches_private_management(self):
        self.issue()
        employee.exchange(self.request, EXPECTED, self.data)
        self.assertEqual(
            self.calls, ["/oauth2/token", "/oauth2/keys", "/api/users/current"]
        )

    def test_reject_wrong_account_context_or_token_pair_before_management(self):
        for changes in (
            {"email": "other@example.invalid"},
            {"email_verified": False},
            {
                "sub": base64.urlsafe_b64encode(b"\x0a\x03999\x12\x0bgoogle-test")
                .decode()
                .rstrip("=")
            },
            {
                "sub": base64.urlsafe_b64encode(b"\x0a\x03123\x12\x0bgoogle-else")
                .decode()
                .rstrip("=")
            },
            {"iss": "https://other.invalid"},
            {"nonce": "different"},
            {"aud": [employee.CLIENT, "other"]},
            {"exp": 12},
        ):
            for part in ("access", "identity"):
                with self.subTest(part=part, claims=changes):
                    self.issue(**{part: changes})
                    with self.assertRaises((ValueError, jwt.InvalidTokenError)):
                        employee.exchange(self.request, EXPECTED, self.data)
                    self.assertNotIn(employee.login.SELF, self.calls)
        for key in ("at_hash", "c_hash"):
            self.issue(identity={key: "wrong"})
            with self.assertRaises(ValueError):
                employee.exchange(self.request, EXPECTED, self.data)
            self.assertNotIn(employee.login.SELF, self.calls)
        self.issue()
        self.response["refresh_token"] = "unexpected"
        with self.assertRaises(ValueError):
            employee.exchange(self.request, EXPECTED, self.data)
        self.assertNotIn(employee.login.SELF, self.calls)
