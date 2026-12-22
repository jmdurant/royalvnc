"""The isolated NetBird lab may replace only its own verified credential."""

import datetime as dt
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from netbird import lab_token as token


class LabCredentialTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.file = self.folder / "pat.json"
        self.now = dt.datetime.now(dt.UTC)
        self.owner = "lab-owner"
        self.before = "before" + "a" * 36
        self.after = "after" + "b" * 36
        token.write_private(self.file, {"token": self.before})
        self.enterContext(patch.object(token.pilot, "PRIVATE", self.folder))
        self.lab = self.enterContext(
            patch.object(token, "check_lab", return_value=self.owner)
        )
        self.enterContext(
            patch.object(token, "authenticated", side_effect=self.authenticate)
        )
        self.enterContext(patch.object(token.pilot, "api", side_effect=self.api))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.old = self.record("old", "setup-token", 1)
        self.records = [self.old]
        self.writes = []
        self.usable = True
        self.timeout = False

    def installed(self):
        return json.loads(self.file.read_bytes())["token"]

    def record(self, identifier, name, days):
        return {
            "id": identifier,
            "name": name,
            "created_by": self.owner,
            "created_at": self.now.isoformat(),
            "expiration_date": (self.now + dt.timedelta(days=days)).isoformat(),
        }

    def authenticate(self, value):
        if value == self.before and self.old in self.records:
            return self.owner
        if (
            value == self.after
            and self.usable
            and any(r["id"] == "new" for r in self.records)
        ):
            return self.owner
        return None

    def api(self, path, method="GET", body=None):
        root = "/api/users/" + self.owner + "/tokens"
        if method == "GET":
            self.assertEqual(path, root)
            return list(self.records)
        self.writes.append((method, path))
        if method == "POST":
            self.assertEqual(path, root)
            self.assertEqual(body["expires_in"], 7)
            self.assertEqual(self.installed(), self.before)
            new = self.record("new", body["name"], 7)
            self.records.append(new)
            return {"plain_token": self.after, "personal_access_token": new}
        self.assertEqual(method, "DELETE")
        self.assertIn(path, (root + "/old", root + "/new"))
        identifier = path.split("/")[-1]
        self.assertEqual(
            self.installed(), self.after if identifier == "old" else self.before
        )
        self.records = [r for r in self.records if r["id"] != identifier]
        if self.timeout:
            raise TimeoutError("ambiguous reply")
        return {}

    def test_only_one_replacement_is_created_after_due_check(self):
        self.assertTrue(token.credentials()["renew_due"])
        self.assertFalse(self.writes)
        self.assertTrue(token.credentials(True)["old_rejected"])
        self.assertFalse(token.credentials(True)["changed"])
        self.assertEqual(self.installed(), self.after)
        self.assertEqual([r["id"] for r in self.records], ["new"])
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(self.writes), 2)
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    def test_mismatched_owner_multiple_records_or_unknown_token_refused(self):
        for rows in (
            [],
            [self.old, self.old],
            [dict(self.old, name="personal")],
            [dict(self.old, created_by="other")],
            [dict(self.old, id="../other")],
        ):
            self.records = rows
            with self.assertRaises(ValueError):
                token.credentials(True)
        self.assertFalse(self.writes)
        self.assertEqual(self.installed(), self.before)

    def test_explicit_rotation_checks_the_previous_credential_even_when_fresh(self):
        self.old = self.record("old", "dod-controller-lab-" + "f" * 16, 6)
        self.records = [self.old]
        self.assertFalse(token.credentials(True)["changed"])
        self.assertTrue(token.credentials(rotate=True)["old_rejected"])
        self.assertEqual(self.installed(), self.after)

    def test_interrupted_stage_refused(self):
        (self.folder / "pat.next").write_text("unknown")
        with self.assertRaises(ValueError):
            token.credentials(True)
        self.assertFalse(self.writes)

    def test_unusable_candidate_is_retired_and_old_file_stays(self):
        self.usable = False
        with self.assertRaises(ValueError):
            token.credentials(True)
        self.assertEqual(self.records, [self.old])
        self.assertEqual(self.installed(), self.before)

    def test_check_failure_before_retirement_restores_the_original(self):
        self.lab.side_effect = [self.owner, RuntimeError("check")]
        with self.assertRaisesRegex(RuntimeError, "check"):
            token.credentials(True)
        self.assertEqual(self.records, [self.old])
        self.assertEqual(self.installed(), self.before)
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    def test_timeout_after_retirement_never_reverts_to_invalid_credential(self):
        self.timeout = True
        with self.assertRaises(TimeoutError):
            token.credentials(True)
        self.assertEqual(self.installed(), self.after)
        self.assertFalse(token.credentials(True)["renew_due"])
        self.assertEqual(len(self.writes), 2)


class LabGuardTests(unittest.TestCase):
    def test_only_recognized_token_refusals_count_as_rejection(self):
        denied = json.dumps(
            {"code": 404, "message": "invalid token: PAT: fixture not found"}
        )
        self.assertIsNone(token.owner_reply(404, denied))
        self.assertIsNone(token.owner_reply(401, ""))
        for status, body in (
            (500, denied),
            (404, ""),
            (404, "not found"),
            (404, json.dumps({"code": 404, "message": "Route not found"})),
            (404, json.dumps({"code": 404, "message": "user not found"})),
            (404, denied.replace("404", "401")),
        ):
            with self.assertRaises(ValueError):
                token.owner_reply(status, body)

    def test_employee_or_nonempty_controller_refused(self):
        cfg = SimpleNamespace(
            zone="example.org",
            domain="local.example.invalid",
            ssh_user="dodcontrol",
            peer_prefix="local-test",
            additional_desktops=(),
        )
        with (
            patch.object(token.pilot, "profile", return_value=cfg),
            patch.object(token.pilot, "configured_origin", return_value="local"),
            patch.object(token.pilot, "local_origin", return_value="local"),
            patch.object(
                token.pilot, "require_empty", side_effect=ValueError("occupied")
            ) as empty,
            patch.object(token.pilot, "api") as api,
        ):
            with self.assertRaises(ValueError):
                token.check_lab()
            empty.assert_not_called()
            cfg.zone = "example.invalid"
            with self.assertRaisesRegex(ValueError, "occupied"):
                token.check_lab()
            api.assert_not_called()
