"""Exercise the read-only operator report without a controller or clinic."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pilot import observe


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.initial = {"run": "a" * 32, "total": 4, "completed_ns": 76_000_000_000}
        self.completed = {"run": "a" * 32, "total": 5, "completed_ns": 119_210_000_000}

    def baseline(self):
        return {
            **dict.fromkeys(observe.FIELDS, 0),
            "assigned_login": None,
            "metadata_policy": 1,
        }

    def test_trial_retains_original_event_times_when_controller_poll_is_later(self):
        row = self.baseline()
        trial = observe.LoginTrial(row, self.initial, 95)
        row.update(mfa_accepted=1, issued=1, unrevoked=1)
        self.assertIsNone(trial.sample(row, self.initial, 115.4))
        row.update(search_requests=1)
        self.assertIsNone(trial.sample(row, self.completed, 119.7))
        row["assigned_login"] = observe.stamp(100)
        self.assertEqual(
            trial.sample(row, self.completed, 125),
            {
                "login_to_observed_grant_s": 15.4,
                "login_to_observed_search_s": 19.7,
                "login_to_search_response_s": 19.21,
            },
        )

    def test_trial_excludes_live_tokens_retries_and_stale_or_overlapping_logins(self):
        for field in ("unrevoked", "refresh_unrevoked", "persistent_approvals"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                observe.LoginTrial({**self.baseline(), field: 1}, self.initial, 95)
        baseline = {**self.baseline(), "assigned_login": observe.stamp(50)}
        for values in ({"issued": 2}, {"mfa_other": 1}, {"search_requests": 2}):
            with self.subTest(row=values), self.assertRaises(ValueError):
                observe.LoginTrial(baseline, self.initial, 95).sample(
                    {**baseline, **values}, self.initial, 120
                )
        trial = observe.LoginTrial(baseline, self.initial, 95)
        row = {**baseline, "issued": 1, "mfa_accepted": 1, "search_requests": 1}
        self.assertIsNone(trial.sample(row, self.completed, 120))
        with self.assertRaises(ValueError):
            trial.sample(
                {**row, "assigned_login": observe.stamp(140)}, self.completed, 150
            )

    def test_request_without_response_never_completes_a_trial(self):
        baseline = self.baseline()
        trial = observe.LoginTrial(baseline, self.initial, 95)
        row = {
            **baseline,
            "mfa_accepted": 1,
            "issued": 1,
            "search_requests": 1,
            "assigned_login": observe.stamp(100),
        }
        self.assertIsNone(trial.sample(row, self.initial, 118))
        self.assertIsNone(trial.sample(row, self.initial, 120))
        result = trial.sample(row, self.completed, 122)
        self.assertEqual(result["login_to_search_response_s"], 19.21)
        for update in (
            {"run": "b" * 32},
            {"total": 6},
            {"total": 2},
            {"completed_ns": 1},
            {"completed_ns": 200_000_000_000},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                observe.LoginTrial(baseline, self.initial, 95).sample(
                    row, {**self.completed, **update}, 120
                )
        with self.assertRaises(ValueError):
            observe.LoginTrial(baseline, self.initial, 102).sample(
                row, self.completed, 121
            )

    def test_clock_reversal_or_a_second_fresh_login_invalidates_run(self):
        baseline = self.baseline()
        trial = observe.LoginTrial(baseline, self.initial, 95)
        row = {**baseline, "assigned_login": observe.stamp(100)}
        self.assertIsNone(trial.sample(row, self.initial, 105))
        with self.assertRaises(ValueError):
            trial.sample(row, self.initial, 104)
        with self.assertRaises(ValueError):
            trial.sample(
                {**row, "assigned_login": observe.stamp(106)}, self.initial, 110
            )

    def test_counts_cover_access_and_refresh_cleanup(self):
        sample = observe.parse_counts(b"0 1 7 2 1 2 0 1 0 1 0 1 0 1 0 0")
        self.assertEqual(sample["mfa_accepted"], 2)
        self.assertEqual(sample["unrevoked"], 0)
        self.assertEqual(sample["refresh_rows"], 1)
        self.assertEqual(sample["refresh_unrevoked"], 0)
        self.assertEqual(sample["search_requests"], 1)
        self.assertTrue(observe.SQL.strip().startswith("START TRANSACTION READ ONLY;"))
        self.assertTrue(observe.SQL.strip().endswith("ROLLBACK;"))

    def test_series_keeps_incomplete_trials_and_separates_cold_from_warm(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cfg = Mock()
            cfg.fingerprint.return_value = "a" * 64
            with patch.object(observe.deployment, "BASE", root):
                with self.assertRaises(ValueError):
                    observe.series_dir(cfg, "../other")
                folder = observe.series_dir(cfg, "browser-build-a")
                for i, (mode, duration) in enumerate(
                    [("warm", 29.999), ("warm", 30), ("warm", None), ("cold", 56)]
                ):
                    path = folder / f"{i}.json"
                    observe.save_trial(path, mode, None)
                    if duration is not None:
                        observe.save_trial(
                            path,
                            mode,
                            {
                                "login_to_search_response_s": duration,
                                "private": "discard",
                            },
                        )
                    self.assertNotIn("private", path.read_text())
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                report = observe.summary(folder)
                self.assertEqual(
                    report["warm"],
                    {
                        "attempts": 3,
                        "completed": 2,
                        "incomplete": 1,
                        "median_search_response_s": 29.9995,
                        "slowest_search_response_s": 30,
                        "search_responses_under_30s": 1,
                    },
                )
                self.assertEqual(report["cold"]["median_search_response_s"], 56)
                self.assertNotIn("search_responses_under_30s", report["cold"])
                self.assertEqual(
                    observe.summary(observe.series_dir(cfg, "another"))["warm"][
                        "attempts"
                    ],
                    0,
                )
                path.write_text('{"trial":"warm","seconds":NaN}')
                with self.assertRaises(ValueError):
                    observe.summary(folder)

    def test_logging_changes_disqualify_the_trial(self):
        for key, value in (
            ("metadata_policy", 0),
            ("logged_bodies", 1),
            ("sensitive_parameter_matches", 1),
        ):
            baseline = self.baseline()
            row = {**baseline, key: value}
            with self.subTest(key=key), self.assertRaises(ValueError):
                observe.LoginTrial(row, self.initial, 95)
            with self.assertRaises(ValueError):
                observe.LoginTrial(baseline, self.initial, 95).sample(
                    row, self.initial, 120
                )

    def test_private_timing_file_is_bounded_and_typed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(observe.clinic, "LAB", root):
                path = root / "search-timing.json"
                path.write_text(json.dumps(self.initial))
                path.chmod(0o600)
                self.assertEqual(observe.search_timing(), self.initial)
                for change in (
                    {"total": True},
                    {"total": -1},
                    {"run": "x"},
                    {"completed_ns": 0},
                    {"unexpected": "field"},
                ):
                    path.write_text(json.dumps({**self.initial, **change}))
                    with self.assertRaises(ValueError):
                        observe.search_timing()
                path.write_text(json.dumps(self.initial))
                path.chmod(0o644)
                with self.assertRaises(ValueError):
                    observe.search_timing()

    def test_wrong_database_or_client_and_inconsistent_rows_stop_reporting(self):
        for bad in (
            b"1 1",
            b"0 0",
            b"0 1 1",
            b"0 1 7 2 1 2 0 1 2 1 0 1 0 1 0 0",
            b"0 1 7 2 1 2 0 1 0 1 2 1 0 1 0 0",
            b"0 1 7 2 1 2 0 1 0 1 0 -1 0 1 0 0",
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
                self.assertEqual(
                    json.loads(command.call_args.kwargs["input"]),
                    {"profile": "profile"},
                )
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
