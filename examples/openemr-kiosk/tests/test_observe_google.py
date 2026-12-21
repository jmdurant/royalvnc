"""Loopback checks with public inputs and a stand-in for the CLI process."""

import contextlib
import http.client
import io
import json
import runpy
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

helper = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "sso" / "observe-google")
)


class ObservationReceiver(unittest.TestCase):
    def setUp(self):
        self.server = helper["LocalServer"](("127.0.0.1", 0), helper["Receiver"])
        self.addCleanup(self.server.server_close)
        self.server.start = "/start/test"
        self.server.done = self.server.success = False
        self.server.params = {"state": "test-state", "response_type": "id_token"}
        self.server.proc = SimpleNamespace(
            stdin=io.StringIO(), stdout=io.StringIO(), wait=lambda timeout: 1
        )
        self.args = {"state": "test-state", "id_token": "fixture.data.signature"}

    def call(
        self,
        method,
        path,
        fields=None,
        host=helper["HOST"],
        origin=helper["GOOGLE"],
        extra=None,
    ):
        thread = threading.Thread(target=self.server.handle_request)
        thread.start()
        with contextlib.closing(
            http.client.HTTPConnection(*self.server.server_address, timeout=3)
        ) as conn:
            conn.request(
                method,
                path,
                urlencode(fields or {}),
                {
                    "Host": host,
                    "Origin": origin,
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Cookie": getattr(self, "cookie", ""),
                    **(extra or {}),
                },
            )
            resp = conn.getresponse()
            if resp.status == 303 and resp.getheader("Set-Cookie"):
                self.cookie = resp.getheader("Set-Cookie").split(";", 1)[0]
            body = resp.read()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")
        self.assertNotIn(self.args["id_token"].encode(), body)
        return resp.status, resp.getheader("Location")

    def test_ready_page_defers_sign_in_until_click(self):
        self.server.ready = "/ready/one"
        self.server.begin = "/begin/two"
        self.assertEqual(self.call("GET", "/ready/one"), (200, None))
        self.assertEqual(self.call("GET", "/start/test")[0], 404)
        self.assertEqual(self.call("GET", "/begin/two")[0], 404)
        self.assertEqual(
            self.call("GET", "/begin/two", extra={"Sec-Fetch-User": "?1"}),
            (303, "/start/test"),
        )
        self.assertIsNone(self.server.browser)
        self.assertEqual(self.call("GET", "/ready/one")[0], 404)
        self.assertEqual(self.call("GET", "/start/test")[0], 303)

    def test_single_start_and_callback_validation(self):
        cb = helper["CALLBACK"]
        self.assertEqual(self.call("POST", cb, self.args)[0], 403)
        self.assertEqual(self.call("GET", "/start/test", host="not.local")[0], 404)
        status, url = self.call("GET", "/start/test")
        self.assertEqual(status, 303)
        self.assertEqual(urlsplit(url).hostname, "accounts.google.com")
        self.assertEqual(parse_qs(urlsplit(url).query)["state"], ["test-state"])
        self.assertEqual(self.call("GET", "/start/test")[0], 404)
        for fields, options in [
            (self.args, {"origin": "https://other.invalid"}),
            (self.args, {"origin": "null"}),
            (self.args, {"extra": {"Cookie": ""}}),
            (self.args, {"extra": {"Cookie": "__Host-dod-observe=wrong"}}),
            (self.args, {"host": "example.invalid"}),
            ({**self.args, "state": "wrong"}, {}),
            ({**self.args, "state": ["test-state", "other"]}, {}),
        ]:
            self.assertEqual(self.call("POST", cb, fields, **options)[0], 403)
        self.assertEqual(self.server.proc.stdin.getvalue(), "")
        self.assertFalse(self.server.done)

    def test_only_verified_decision_is_reported(self):
        cb = helper["CALLBACK"]
        self.call("GET", "/start/test")
        self.server.proc.wait = lambda timeout: 0
        self.server.proc.stdout = io.StringIO(
            json.dumps(
                {
                    "verified": True,
                    "amr_present": True,
                    "auth_time_present": True,
                    "observation": "observed recent MFA",
                    "private": "hidden",
                }
            )
        )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(
                self.call(
                    "POST",
                    cb,
                    self.args,
                    origin="null",
                    extra={
                        "Sec-Fetch-Mode": "navigate",
                        "Sec-Fetch-Dest": "document",
                        "Sec-Fetch-Site": "cross-site",
                    },
                )[0],
                200,
            )
        self.assertTrue(self.server.success and self.server.done)
        self.assertIn("observed recent MFA", output.getvalue())
        self.assertNotIn("hidden", output.getvalue())
        self.assertNotIn(self.args["id_token"], output.getvalue())

    def test_rejected_token_cannot_report_success(self):
        self.call("GET", "/start/test")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.call("POST", helper["CALLBACK"], self.args)
        self.assertTrue(self.server.done)
        self.assertFalse(self.server.success)
        self.assertNotIn(self.args["id_token"], output.getvalue())

    def test_google_errors_are_distinct_and_redacted(self):
        self.server.next_start = "/start/repeat"
        self.call("GET", "/start/test")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            status, location = self.call(
                "POST",
                helper["CALLBACK"],
                {
                    **self.args,
                    "error": "consent_required",
                    "error_description": "private",
                },
            )
        self.assertEqual((status, location), (200, None))
        self.assertTrue(self.server.done)
        self.assertFalse(self.server.success)
        self.assertIn("requires consent", output.getvalue())
        self.assertNotIn("private", output.getvalue())
        self.assertEqual(self.server.proc.stdin.getvalue(), "")

    def test_repeat_requires_same_browser_and_rotates_cookie_and_state(self):
        def verifier():
            return SimpleNamespace(
                stdin=io.StringIO(),
                wait=lambda timeout: 0,
                stdout=io.StringIO(
                    json.dumps(
                        {
                            "verified": True,
                            "amr_present": True,
                            "auth_time_present": True,
                            "observation": "observed recent MFA",
                        }
                    )
                ),
            )

        cb = helper["CALLBACK"]
        self.server.next_start = "/start/repeat"
        self.server.proc = verifier()
        self.call("GET", "/start/test")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.call("POST", cb, self.args), (303, "/start/repeat"))
            original = self.cookie
            self.server.start, self.server.next_start = self.server.next_start, None
            self.server.done = self.server.success = False
            self.server.proc = verifier()
            self.server.params = {"state": "second-state", "prompt": "none"}
            self.assertEqual(
                self.call("GET", "/start/repeat", extra={"Cookie": ""})[0], 403
            )
            status, url = self.call("GET", "/start/repeat")
            self.assertEqual(status, 303)
            self.assertEqual(parse_qs(urlsplit(url).query)["prompt"], ["none"])
            self.assertNotEqual(self.cookie, original)
            self.assertEqual(self.call("POST", cb, self.args)[0], 403)
            second = {**self.args, "state": "second-state"}
            self.assertEqual(
                self.call("POST", cb, second, extra={"Cookie": original})[0], 403
            )
            self.assertEqual(self.call("POST", cb, second), (200, None))
        self.assertEqual(output.getvalue().count("observed recent MFA"), 2)
        self.assertIn("Silent repeat", output.getvalue())
        self.assertNotIn(self.args["id_token"], output.getvalue())
