"""Exercise the operator report and opt-in cleanup without a controller or clinic."""

import contextlib
import hashlib
import io
import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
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

    def test_delayed_login_has_a_separate_bounded_search_window(self):
        # Login first seen at +10. One second of the original watch remains.
        for search_watch, expected in ((None, 21), (4, 14)):
            now = [0]

            def tick(seconds, now=now):
                now[0] += seconds

            args = SimpleNamespace(
                trial="warm",
                watch=11,
                search_watch=search_watch,
                cleanup_after=None,
                revoke_after_search=False,
            )
            login = {"assigned_login": observe.stamp(109)}
            row = self.baseline()
            row.pop("assigned_login")
            with (
                self.subTest(search_watch=search_watch),
                patch.object(observe.workspace, "Workspace") as app,
                patch.object(
                    observe.workspace.status_view, "healthy", return_value=True
                ),
                patch.object(
                    observe,
                    "logins",
                    side_effect=[{"assigned_login": None}, login, login],
                ),
                patch.object(observe, "counts", return_value=row),
                patch.object(observe, "search_timing", return_value=self.initial),
                patch.object(
                    observe.time, "monotonic", side_effect=lambda now=now: now[0]
                ),
                patch.object(
                    observe.time, "time", side_effect=lambda now=now: now[0] + 100
                ),
                patch.object(observe.time, "sleep", side_effect=tick),
                patch.object(observe, "arm_cleanup") as guard,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                app.return_value.health.return_value = {"vm": "running"}
                with self.assertRaisesRegex(
                    SystemExit, "Login observed but no complete"
                ):
                    observe.observe(args, Mock())
                self.assertEqual(now[0], expected)
                guard.assert_not_called()

    def test_guard_needs_one_new_approved_grant(self):
        base = self.baseline()
        trial = observe.LoginTrial(base, self.initial, 95)
        cfg = Mock()
        cfg.fingerprint.return_value = "deployment"
        row = {**base, "assigned_login": observe.stamp(101)}
        with patch.object(observe.subprocess, "run") as cmd:
            trial.sample(row, self.initial, 102)
            self.assertFalse(observe.arm_cleanup(cfg, trial, row, 90))
            row.update(mfa_accepted=1, issued=1, consent_posts=1, unrevoked=1)
            trial.sample(row, self.initial, 104)
            for changes in ({"unrevoked": 0}, {"issued": 2}, {"consent_posts": 2}):
                with self.assertRaises(ValueError):
                    observe.arm_cleanup(cfg, trial, {**row, **changes}, 90)
            cmd.assert_not_called()
            self.assertTrue(observe.arm_cleanup(cfg, trial, row, 90))
            self.assertEqual(cmd.call_args.args[0][-2:], ["--guard", "90"])
            self.assertEqual(
                json.loads(cmd.call_args.kwargs["input"]), ["deployment", 1]
            )

    def test_passive_search_receipts_require_one_uninterrupted_clinic(self):
        args = SimpleNamespace(trial=None, watch=1, search_receipts=True)
        now = [0]

        def tick(seconds):
            now[0] += seconds

        with (
            patch.object(observe.workspace, "Workspace"),
            patch.object(observe, "logins", return_value={}),
            patch.object(observe, "counts", return_value=self.baseline()),
            patch.object(observe, "search_timing") as timing,
            patch.object(observe.time, "monotonic", side_effect=lambda: now[0]),
            patch.object(observe.time, "sleep", side_effect=tick),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            timing.side_effect = [self.initial, self.completed]
            observe.observe(args, Mock())
            rows = [json.loads(data) for data in output.getvalue().splitlines()]
            self.assertEqual([row["completed_searches"] for row in rows], [4, 5])
            self.assertNotIn(self.initial["run"], output.getvalue())
            for change in ({"run": "b" * 32}, {"total": 3}, {"completed_ns": 1}):
                now[0] = 0
                timing.side_effect = [self.initial, dict(self.completed, **change)]
                with self.assertRaises(ValueError):
                    observe.observe(args, Mock())

    def test_last_controller_read_catches_login_and_arms_once(self):
        # The assigned login happens just before the window closes at +19.
        # The controller may not be sampled again until +20.
        now = [0]

        def tick(seconds):
            now[0] += seconds

        args = SimpleNamespace(
            trial="warm",
            watch=19,
            search_watch=10,
            cleanup_after=120,
            revoke_after_search=False,
        )
        cfg = Mock()
        cfg.fingerprint.return_value = "current"

        def snapshot(_cfg):
            row = self.baseline()
            row.pop("assigned_login")
            if now[0] >= 21:
                row.update(mfa_accepted=1, issued=1, consent_posts=1, unrevoked=1)
            if now[0] >= 23:
                row.update(search_requests=1)
            return row

        def timing():
            if now[0] < 23:
                return self.initial
            return {**self.completed, "completed_ns": 122_880_000_000}

        with (
            patch.object(observe.workspace, "Workspace") as app,
            patch.object(observe.workspace.status_view, "healthy", return_value=True),
            patch.object(
                observe,
                "logins",
                side_effect=[
                    {"assigned_login": None},
                    {"assigned_login": None},
                    {"assigned_login": observe.stamp(118)},
                ],
            ),
            patch.object(observe, "counts", side_effect=snapshot),
            patch.object(observe, "search_timing", side_effect=timing),
            patch.object(observe.time, "monotonic", side_effect=lambda: now[0]),
            patch.object(observe.time, "time", side_effect=lambda: now[0] + 100),
            patch.object(observe.time, "sleep", side_effect=tick),
            patch.object(observe.subprocess, "run") as guard,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            app.return_value.health.return_value = {"vm": "running"}
            result = observe.observe(args, cfg)
            self.assertEqual(result["login_to_search_response_s"], 4.88)
            guard.assert_called_once()
            self.assertEqual(now[0], 23)

    def test_trial_revocation_needs_complete_response_and_an_exclusive_grant(self):
        cfg = Mock()
        cfg.fingerprint.return_value = "current"
        row = self.baseline()
        trial = observe.LoginTrial(row, self.initial, 95)
        row.update(
            assigned_login=observe.stamp(100),
            mfa_accepted=1,
            issued=1,
            unrevoked=1,
            consent_posts=1,
            refresh_rows=1,
            refresh_unrevoked=1,
        )
        trial.sample(row, self.initial, 105)
        row.update(search_requests=1)
        with patch.object(observe.subprocess, "run") as run:
            self.assertIsNone(trial.sample(row, self.initial, 110))
            with self.assertRaises(ValueError):
                observe.revoke_after_search(cfg, trial, row)
            self.assertTrue(trial.sample(row, self.completed, 120))
            for key in (
                "search_requests",
                "issued",
                "consent_posts",
                "refresh_rows",
                "refresh_unrevoked",
                "unrevoked",
                "capability_requests",
            ):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    observe.revoke_after_search(cfg, trial, {**row, key: row[key] + 1})
            run.assert_not_called()
            observe.revoke_after_search(cfg, trial, row)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], "--revoke-trial")
            self.assertEqual(
                json.loads(run.call_args.kwargs["input"]), ["current", 1, 1]
            )

    def test_paired_application_requires_distinct_sessions_and_stable_clinical_grant(
        self,
    ):
        script = Path(observe.__file__).with_name("check-session")
        clinician = Mock(desktop="clinic", application="")
        clinician.fingerprint.return_value = "primary"
        other = Mock(desktop="reports", application="Reports")
        other.fingerprint.return_value = "secondary"
        cfg = Mock(assignment="https", additional_desktops=True)
        cfg.fingerprint.return_value = "site"
        cfg.clinicians.return_value = (clinician,)
        cfg.profiles.return_value = (clinician, other)
        row = dict(self.baseline(), issued=1, unrevoked=1, refresh_unrevoked=1)
        calls = []

        def guest(*_, input, **kwargs):
            req = json.loads(input)
            action = req["action"]
            calls.append(action)
            self.assertEqual(req["profile"], "site")
            self.assertEqual(req["desktop_profile"], "primary")
            if action == "delivered":
                self.assertNotIn("application_profile", req)
                return b"a" * 64
            self.assertEqual(req["application_profile"], "secondary")
            self.assertEqual(req["desktop"], "reports")
            if action in ("revoke", "idle"):
                self.assertEqual(req["digest"], "b" * 64)
            return {"application": b"b" * 64, "revoke": b"500", "idle": b"cleared"}[
                action
            ]

        with (
            patch.dict(
                sys.modules,
                clinic=observe.clinic,
                workspace=observe.workspace,
                deployment=observe.deployment,
                observe=observe,
            ),
            patch.object(observe.deployment, "load", return_value=cfg),
            patch.object(observe.workspace, "Workspace") as app,
            patch.object(observe.clinic, "retained_fixture", return_value={}),
            patch.object(observe.clinic, "subject", return_value="tester") as subject,
            patch.object(observe, "counts", return_value=row) as counts,
            patch.object(
                observe.subprocess, "check_output", side_effect=guest
            ) as invoke,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            app.return_value.manager_ssh.return_value = []
            run = runpy.run_path(str(script))["run"]

            def check(label="reports", option="--check-application"):
                calls.clear()
                with patch.object(sys, "argv", [str(script), option, label]):
                    run()

            for label in ("missing", "clinic", ""):
                with self.assertRaises(ValueError):
                    check(label)
            invoke.assert_not_called()
            check()
            self.assertEqual(calls, ["delivered", "application", "delivered"])
            check(option="--revoke-application")
            self.assertEqual(
                calls, ["delivered", "application", "revoke", "idle", "delivered"]
            )
            for change in (
                {"issued": 2},
                {"unrevoked": 0},
                {"persistent_approvals": 1},
            ):
                counts.side_effect = [row, dict(row, **change)]
                with self.assertRaises(ValueError):
                    check()
            counts.side_effect = None
            subject.side_effect = ["tester", "other"]
            with self.assertRaises(ValueError):
                check(option="--revoke-application")
            self.assertNotIn("revoke", calls)
            subject.side_effect = None
            for result in ([b"a" * 64, b"a" * 64], [b"a" * 64, b"b" * 64, b"12000"]):
                invoke.side_effect = result
                with self.assertRaises(ValueError):
                    check(option="--revoke-application")

    def test_revoke_trial_binds_guest_call_and_rejects_a_changed_search(self):
        script = Path(observe.__file__).with_name("check-session")
        cfg = Mock(assignment="https", additional_desktops=True)
        cfg.fingerprint.return_value = "current"
        member = Mock()
        member.fingerprint.return_value = "clinical"
        cfg.clinicians.return_value = (member,)
        cfg.profiles.return_value = (member, Mock())
        calls = []

        def guest(*_, input, **kwargs):
            req = json.loads(input)
            self.assertEqual(req["profile"], "current")
            self.assertEqual(req["desktop_profile"], "clinical")
            calls.append(req["action"])
            if req["action"] != "delivered":
                self.assertEqual(req["digest"], "a" * 64)
            return {
                "delivered": b"a" * 64,
                "verify": b"ready",
                "revoke": b"800",
                "idle": b"cleared",
            }[req["action"]]

        row = dict(
            self.baseline(),
            issued=1,
            unrevoked=1,
            refresh_rows=1,
            refresh_unrevoked=1,
            search_requests=2,
        )
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict(
                sys.modules,
                clinic=observe.clinic,
                workspace=observe.workspace,
                deployment=observe.deployment,
                observe=observe,
            ),
            patch.object(sys, "argv", [str(script), "--revoke-trial"]),
            patch.object(observe.clinic, "LAB", Path(temp)),
            patch.object(observe.deployment, "load", return_value=cfg),
            patch.object(observe.workspace, "Workspace") as app,
            patch.object(observe, "counts", return_value=row),
            patch.object(observe, "wait_for_revocation") as cleared,
            patch.object(
                observe.clinic, "retained_fixture", return_value={}
            ) as fixture,
            patch.object(observe.clinic, "subject", return_value="tester") as subject,
            patch.object(observe.subprocess, "check_output", side_effect=guest),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            app.return_value.manager_ssh.return_value = []
            (Path(temp) / "fixture.json").write_text("{}")
            run = runpy.run_path(str(script))["run"]
            for payload in (b'["current",1,1]', b'["current",2,2]', b'["other",1,2]'):
                with (
                    patch.object(
                        sys, "stdin", SimpleNamespace(buffer=io.BytesIO(payload))
                    ),
                    self.assertRaises(ValueError),
                ):
                    run()
            self.assertNotIn("revoke", calls)
            cleared.assert_not_called()
            calls.clear()
            subject.side_effect = [
                "tester",
                "tester",
                observe.subprocess.CalledProcessError(1, "active"),
                "tester",
            ]
            data = io.BytesIO(b'["current",1,2]')
            with patch.object(sys, "stdin", SimpleNamespace(buffer=data)):
                run()
            self.assertEqual(calls, ["delivered", "verify", "revoke", "idle"])
            cleared.assert_called_once_with(cfg, row)
            self.assertEqual(subject.call_args_list[-2].args[2:], ("active", "a" * 64))
            self.assertEqual(subject.call_args_list[-1].args[2:], ("check",))
            fixture.assert_called_with(member, site=cfg)
            subject.assert_called_with(member, {}, "check", site=cfg)

    def test_trial_revocation_verifies_both_token_counts_without_other_changes(self):
        row = dict(
            self.baseline(),
            issued=1,
            unrevoked=1,
            refresh_rows=1,
            refresh_unrevoked=1,
            search_requests=1,
        )
        partial = dict(row, unrevoked=0)
        done = dict(partial, refresh_unrevoked=0)
        with (
            patch.object(observe, "counts", side_effect=[row, partial, done]) as counts,
            patch.object(observe.time, "sleep"),
        ):
            observe.wait_for_revocation(None, row)
            self.assertEqual(counts.call_count, 3)
        for key in (
            "issued",
            "search_requests",
            "logged_bodies",
            "persistent_approvals",
        ):
            with (
                patch.object(
                    observe, "counts", return_value={**done, key: done[key] + 1}
                ),
                self.assertRaises(ValueError),
            ):
                observe.wait_for_revocation(None, row)
        with (
            patch.object(observe, "counts", return_value=partial),
            patch.object(observe.time, "sleep"),
            patch.object(observe.time, "monotonic", side_effect=[0, 5, 16]),
            self.assertRaises(ValueError),
        ):
            observe.wait_for_revocation(None, row)

    def test_revoke_after_search_is_explicit_and_excludes_the_timer(self):
        trial = ["--trial", "cold", "--watch", "120"]
        for args in (
            ["--revoke-after-search"],
            [*trial, "--revoke"],
            [*trial, "--cleanup-after", "90", "--revoke-after-search"],
        ):
            with (
                patch.object(sys, "argv", ["observe.py", *args]),
                patch.object(observe.deployment, "load") as load,
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                observe.main()
            load.assert_not_called()

    def test_guard_refuses_stale_or_disappearing_logins_before_search(self):
        base = self.baseline()
        trial = observe.LoginTrial(base, self.initial, 95)
        with self.assertRaisesRegex(ValueError, "Stale login"):
            trial.sample(
                {**base, "assigned_login": observe.stamp(92)}, self.initial, 100
            )
        trial = observe.LoginTrial(base, self.initial, 95)
        trial.sample({**base, "assigned_login": observe.stamp(98)}, self.initial, 100)
        with self.assertRaisesRegex(ValueError, "disappeared"):
            trial.sample(base, self.initial, 101)

    def test_guard_only_stops_the_original_active_invocation_under_lock(self):
        fake = Mock()
        lock = Mock()

        @contextlib.contextmanager
        def locked():
            lock.enter()
            try:
                yield
            finally:
                lock.leave()

        fake.launch_lock = locked

        def stop(*args, **kwargs):
            self.assertEqual(lock.method_calls[-1][0], "enter")

        script = Path(observe.__file__).with_name("check-session")
        with (
            patch.dict(
                sys.modules,
                idle=fake,
                clinic=observe.clinic,
                workspace=observe.workspace,
                deployment=observe.deployment,
            ),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(observe.subprocess, "run", side_effect=stop) as run,
        ):
            guard = runpy.run_path(str(script))["stop_matching"]
            expected = hashlib.sha256(b"a" * 32).hexdigest()
            for state, session in (
                ("inactive", "a"),
                ("active", "b"),
                ("activating", "a"),
                ("active", "a"),
            ):
                fake.output.return_value = (
                    f"ActiveState={state}\nInvocationID={session * 32}"
                )
                guard(expected)
                self.assertEqual(lock.method_calls[-1][0], "leave")
            run.assert_called_once_with(
                ["systemctl", "stop", "dod-kiosk.service"], check=True, timeout=16
            )

    def test_counts_cover_access_and_refresh_cleanup(self):
        sample = observe.parse_counts(b"0 1 7 2 8 2 0 1 0 1 0 1 0 1 0 0 4 2 1")
        self.assertEqual(sample["mfa_other"], 8)
        self.assertEqual(sample["mfa_stale"], 4)
        self.assertEqual(sample["mfa_unconfirmed"], 2)
        self.assertEqual(sample["mfa_expired_during_consent"], 1)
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
                    [("warm", 18.5), ("warm", 47), ("warm", None), ("cold", 56)]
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
                        "median_search_response_s": 32.75,
                        "slowest_search_response_s": 47,
                    },
                )
                self.assertEqual(report["cold"]["median_search_response_s"], 56)
                self.assertEqual(set(report["warm"]), set(report["cold"]))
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

    def test_observer_selects_only_the_sole_clinician_on_a_mixed_roster(self):
        site, member, app = Mock(), Mock(), Mock()
        site.clinicians.return_value = (member,)
        site.profiles.return_value = (member, app)
        with (
            patch.object(observe.clinic, "owned"),
            patch.object(
                observe.clinic,
                "retained_fixture",
                side_effect=RuntimeError("stop before query"),
            ) as read,
        ):
            with self.assertRaises(RuntimeError):
                observe.counts(site)
            read.assert_called_once_with(member, site=site)
            for invalid in ((), (app,), (member, app)):
                site.clinicians.return_value = invalid
                with self.assertRaises(ValueError):
                    observe.counts(site)
            read.assert_called_once()

    def test_shared_directory_approval_reset_stops_before_clinic_contact(self):
        cfg = Mock(assignment="https", additional_desktops=True)
        member = Mock()
        cfg.clinicians.return_value = (member,)
        cfg.profiles.return_value = (member, Mock())
        script = Path(observe.__file__).with_name("check-session")
        with (
            patch.dict(
                sys.modules,
                clinic=observe.clinic,
                workspace=observe.workspace,
                deployment=observe.deployment,
            ),
            patch.object(sys, "argv", [str(script), "--lose-approval"]),
            patch.object(observe.deployment, "load", return_value=cfg),
            patch.object(observe.workspace, "Workspace"),
            patch.object(observe.clinic, "retained_fixture") as fixture,
            patch.object(observe.subprocess, "check_output") as guest,
            self.assertRaises(ValueError),
        ):
            runpy.run_path(str(script))["run"]()
        fixture.assert_not_called()
        guest.assert_not_called()

    def test_wrong_database_or_client_and_inconsistent_rows_stop_reporting(self):
        for bad in (
            b"1 1",
            b"0 0",
            b"0 1 1",
            b"0 1 7 2 1 2 0 1 2 1 0 1 0 1 0 0 0 0 0",
            b"0 1 7 2 1 2 0 1 0 1 2 1 0 1 0 0 0 0 0",
            b"0 1 7 2 1 2 0 1 0 1 0 -1 0 1 0 0 0 0 0",
            b"0 1 7 2 1 2 0 1 0 1 0 1 0 1 0 0 1 1 0",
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
