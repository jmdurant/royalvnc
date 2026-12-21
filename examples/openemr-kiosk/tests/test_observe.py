"""Exercise the read-only operator report without a controller or clinic."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pilot import observe


class ObservationTests(unittest.TestCase):
    def baseline(self):
        return {**dict.fromkeys(observe.FIELDS, 0), "assigned_login": None}

    def test_trial_retains_original_event_times_when_controller_poll_is_later(self):
        row = self.baseline()
        trial = observe.LoginTrial(row)
        row.update(mfa_accepted=1, issued=1, unrevoked=1)
        self.assertIsNone(trial.sample(row, 115.4))
        row.update(search_requests=1)
        self.assertIsNone(trial.sample(row, 119.7))
        row["assigned_login"] = observe.stamp(100)
        self.assertEqual(
            trial.sample(row, 125),
            {
                "login_to_observed_grant_s": 15.4,
                "login_to_observed_search_s": 19.7,
            },
        )

    def test_trial_excludes_live_tokens_retries_and_stale_or_overlapping_logins(self):
        for field in ("unrevoked", "refresh_unrevoked", "persistent_approvals"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                observe.LoginTrial({**self.baseline(), field: 1})
        baseline = {**self.baseline(), "assigned_login": observe.stamp(50)}
        for values in ({"issued": 2}, {"mfa_other": 1}, {"search_requests": 2}):
            with self.subTest(row=values), self.assertRaises(ValueError):
                observe.LoginTrial(baseline).sample({**baseline, **values}, 120)
        trial = observe.LoginTrial(baseline)
        row = {**baseline, "issued": 1, "mfa_accepted": 1, "search_requests": 1}
        self.assertIsNone(trial.sample(row, 120))
        with self.assertRaises(ValueError):
            trial.sample({**row, "assigned_login": observe.stamp(140)}, 150)

    def test_counts_cover_access_and_refresh_cleanup(self):
        sample = observe.parse_counts(b"0 1 7 2 1 2 0 1 0 1 0 1 0")
        self.assertEqual(sample["mfa_accepted"], 2)
        self.assertEqual(sample["unrevoked"], 0)
        self.assertEqual(sample["refresh_rows"], 1)
        self.assertEqual(sample["refresh_unrevoked"], 0)
        self.assertEqual(sample["search_requests"], 1)
        self.assertTrue(observe.SQL.strip().startswith("START TRANSACTION READ ONLY;"))
        self.assertTrue(observe.SQL.strip().endswith("ROLLBACK;"))

    def test_wrong_database_or_client_and_inconsistent_rows_stop_reporting(self):
        for bad in (
            b"1 1",
            b"0 0",
            b"0 1 1",
            b"0 1 7 2 1 2 0 1 2 1 0 1 0",
            b"0 1 7 2 1 2 0 1 0 1 2 1 0",
            b"0 1 7 2 1 2 0 1 0 1 0 -1 0",
        ):
            with self.subTest(row=bad), self.assertRaises(ValueError):
                observe.parse_counts(bad)

    def test_account_is_not_in_arguments_or_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            email = "staff@example.invalid"
            fixture = root / "fixture.json"
            fixture.write_text(json.dumps({"staffEmail": email, "secret": "private"}))
            fixture.chmod(0o600)
            app = Mock()
            app.controller_ssh.return_value = (["ssh"], "pilot")
            app.cfg.fingerprint.return_value = "profile"
            with (
                patch.object(observe.clinic, "LAB", root),
                patch.object(
                    observe.subprocess, "check_output", return_value=b"[1700000000,0]"
                ) as command,
            ):
                result = observe.logins(app)
                self.assertEqual(
                    result,
                    {"assigned_login": "2023-11-14T22:13:20Z", "other_login": None},
                )
                self.assertNotIn(email, str(command.call_args.args))
                self.assertEqual(json.loads(command.call_args.kwargs["input"]), {"profile": "profile"})
                self.assertNotIn("pilot.api(", observe.CONTROLLER)
                self.assertNotIn("private", str(command.call_args.kwargs["input"]))
                for bad in (
                    b'{"assigned":"staff","other":"private"}',
                    b"[true,2]",
                    b"[-1,5]",
                    b"[1,2,3]",
                ):
                    command.return_value = bad
                    with self.assertRaises(ValueError):
                        observe.logins(app)
