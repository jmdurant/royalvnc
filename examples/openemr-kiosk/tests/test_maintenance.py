"""Exercise private lifecycle controls without touching any real assignments."""

import importlib
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import Mock, patch

from test_workspace import CLOUD, ENTRY, LOCAL, PROXY, request

from broker.assign import write
from broker.assignment import read
from broker.workspace import Workspace
from launcher import capture, idle
from maintenance import advisories, fleet, guest
from maintenance.identity import asset


def record(status, fixed=None):
    return {
        "releases": {
            "trixie": {"fixed_version": fixed, "status": status, "urgency": "high"}
        }
    }


class AdvisoryTests(unittest.TestCase):
    def test_compare_installed_source_revisions(self):
        data = {"sources": [["linux", "1"], ["chromium", "3"], ["external", "1"]]}
        tracker = {
            "linux": {
                "CVE-2026-1000": record("resolved", "2"),
                "CVE-2026-1001": record("resolved", "0"),
                "CVE-2026-1002": record("open"),
            },
            "chromium": {"CVE-2026-1003": record("resolved", "3")},
        }
        report = advisories.scan(
            data, tracker, {"CVE-2026-1002"}, lambda a, b: int(a) - int(b)
        )
        self.assertEqual((report["known_exploited"], report["fixable"]), (1, 1))
        self.assertEqual(len(report["findings"]), 2)
        self.assertEqual(report["unmatched_sources"], ["external"])
        self.assertEqual(report["findings"][0]["id"], "CVE-2026-1002")

    def test_stale_or_incomplete_feeds(self):
        now = datetime.now(UTC)
        catalog = {
            "dateReleased": now.isoformat(),
            "count": 2,
            "catalogVersion": "1",
            "vulnerabilities": [{"cveID": "CVE-2026-1234"}],
        }
        for delta in [4, 0, -1]:
            with (
                patch.object(
                    advisories,
                    "download",
                    side_effect=[
                        (
                            dict.fromkeys(["linux", "chromium", "openssl"], True),
                            format_datetime(now - timedelta(days=delta)),
                        ),
                        (catalog, None),
                    ],
                ),
                self.assertRaises(ValueError),
            ):
                advisories.feeds()


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(
            patch.multiple(fleet, CONFIG=self.root, BROKER=self.root, STATE=self.root)
        )
        for folder in ("assignments", "maintenance", "candidates", "runtime", "state"):
            (self.root / folder).mkdir()
        self.name = "lab.json"
        self.current = self.root / "assignments" / self.name
        self.candidate = self.root / "candidates" / self.name
        self.new = replace(
            LOCAL,
            vmid=2201,
            uuid="627f1fc4-c028-43c2-a52f-a30732cf8ada",
            peer="100.71.1.9",
        )
        write(self.current, LOCAL)
        write(self.candidate, self.new)
        self.snapshot = {
            "asset": asset(self.new),
            "release": "test2",
            "reboot": False,
            "kernel_source": "6.12",
        }
        self.now = int(time.time())
        self.report = {
            "snapshot": self.snapshot,
            "known_exploited": 0,
            "findings": [],
            "unmatched_sources": [],
            "checked": self.now,
            "collected": self.now,
            "live": True,
        }
        self.expected = fleet.fingerprint(self.report)
        self.report["fingerprint"] = self.expected
        self.path = self.root / (asset(self.new) + ".json")
        fleet.save(self.path, self.report)
        fleet.save(self.root / "refresh.json", {"complete": True})
        self.remote = stack.enter_context(
            patch.object(fleet, "remote", side_effect=self.answer)
        )
        self.system = stack.enter_context(patch.object(subprocess, "run"))
        self.job = self.root / "job.json"
        self.hold = self.root / "maintenance" / asset(LOCAL)
        self.busy = True
        stack.enter_context(
            patch.multiple(
                idle,
                LOCK=self.root / "runtime",
                STATE=self.root / "state",
                MAINTENANCE=self.root / "marker",
                HOLD=self.root / "hold",
                TOKENS=self.root / "tokens",
                RUNTIME=self.root / "profile",
            )
        )
        stack.enter_context(patch.object(guest, "ROOT", self.root))
        (self.root / "asset").write_text(asset(LOCAL))

    def answer(self, desk, op, ticket=None):
        if op == "inventory":
            return self.snapshot
        if op == "release":
            return "available"
        return "busy" if self.busy and desk == LOCAL else "idle"

    def schedule(self, start=None):
        fleet.schedule(self.name, "test2", self.expected, start or self.now)

    def test_guest_drain_survives_until_matching_release(self):
        key, ticket = asset(LOCAL), "a" * 32
        with (
            patch.object(idle, "output", return_value="8"),
            patch.object(idle, "idle", side_effect=[False, True]) as check,
        ):
            self.assertEqual(guest.request("drain", key, ticket)["state"], "busy")
            self.assertTrue(idle.MAINTENANCE.exists())
            self.assertEqual(guest.request("drain", key, ticket)["state"], "idle")
            check.assert_called_with(exclude="8")
            with self.assertRaises(RuntimeError):
                guest.request("release", key, "b" * 32)
            with self.assertRaises(ValueError):
                guest.request("release", asset(self.new), ticket)
            guest.request("release", key, ticket)
            self.assertFalse(idle.MAINTENANCE.exists())

    def test_authenticated_launcher_can_end_but_cannot_begin(self):
        with (
            patch.dict(
                os.environ,
                DOD_LAUNCH_HOST=LOCAL.host,
                DOD_ASSIGNEE=LOCAL.email,
                DOD_PROXY_IP=LOCAL.proxy,
            ),
            patch.dict(sys.modules, {"idle": idle, "capture": capture}),
        ):
            app = importlib.import_module("launcher.launcher")
            idle.MAINTENANCE.touch()
            idle.TOKENS.write_text('{"' + 'a' * 64 + '":{"role":"controller"}}')
            app.renew("visit")
            with (
                patch.object(app, "TOKENS", idle.TOKENS),
                patch.object(app, "systemctl") as control,
                patch.object(app, "active_session", return_value=("visit", 11)),
            ):
                for path in ["/ready", "/begin"]:
                    self.assertEqual(request(app.application, LOCAL, path)[0], 409)
                self.assertEqual(
                    request(
                        app.application, LOCAL, "/status", HTTP_X_DOD_SESSION="visit"
                    )[0],
                    200,
                )
                self.assertEqual(
                    request(app.application, LOCAL, "/end", HTTP_X_DOD_SESSION="wrong")[
                        0
                    ],
                    410,
                )
                control.assert_not_called()
                self.assertEqual(
                    request(app.application, LOCAL, "/end", HTTP_X_DOD_SESSION="visit")[
                        0
                    ],
                    204,
                )
                control.assert_called_once_with("stop")

    def test_isolation_and_rollback_before_switch(self):
        app = Workspace(
            ENTRY,
            PROXY,
            {d.email: d for d in [LOCAL, CLOUD]},
            {"proxmox": Mock(), "ec2": Mock()},
            self.hold.parent,
        )
        self.schedule()
        fleet.advance("tick")
        self.assertEqual(fleet.load(self.job)["phase"], "draining")
        self.assertEqual(request(app, LOCAL)[0], 409)
        self.assertEqual(request(app, LOCAL, HTTP_X_NETBIRD_USER=CLOUD.email)[0], 403)
        self.assertEqual(request(app, CLOUD)[0], 204)
        app.providers["proxmox"].ready.assert_not_called()
        with self.assertRaises(ValueError):
            fleet.advance("switch")
        fleet.advance("cancel")
        self.assertEqual(read(self.current), LOCAL)
        self.assertEqual(request(app, LOCAL)[0], 204)
        self.assertFalse(self.job.exists())
        self.system.assert_not_called()

    def test_delayed_and_missed_window(self):
        self.schedule(self.now + 1000)
        fleet.advance("tick")
        self.assertFalse(self.hold.exists())
        with (
            patch.object(time, "time", return_value=self.now + 5000),
            self.assertRaises(ValueError),
        ):
            fleet.advance("tick")
        self.assertEqual(fleet.load(self.job)["phase"], "scheduled")

    def test_stale_offline_and_blocked_images_never_start(self):
        for fields in [
            {"checked": 0},
            {"live": False},
            {"known_exploited": 1},
            {"findings": [{"fixed": "3", "urgency": "high"}]},
        ]:
            fleet.save(self.path, {**self.report, **fields})
            with self.assertRaises(ValueError):
                self.schedule()
        fleet.save(self.path, self.report)
        fleet.save(self.root / "refresh.json", {"complete": False})
        with self.assertRaises(ValueError):
            self.schedule()
        self.remote.assert_not_called()

    def test_unlabelled_release_cannot_be_promoted_even_with_matching_review(self):
        self.snapshot["release"] = "unlabelled"
        self.report["fingerprint"] = fleet.fingerprint(self.report)
        fleet.save(self.path, self.report)
        with self.assertRaisesRegex(fleet.Refusal, "release label"):
            fleet.eligible(self.new, "unlabelled", self.report["fingerprint"])
        self.remote.assert_not_called()

    def test_replacement_requires_current_scan_receipt_for_this_candidate(self):
        for scanned in ({}, {asset(self.new): "different"}):
            fleet.save(
                self.root / "refresh.json", {"complete": True, "scanned": scanned}
            )
            with self.assertRaisesRegex(fleet.Refusal, "fresh live scan"):
                fleet.eligible(
                    self.new, self.snapshot["release"], self.report["fingerprint"]
                )
        self.remote.assert_not_called()

    def test_failed_collection_rescans_cached_snapshot(self):
        self.remote.side_effect = OSError()
        with (
            patch.object(advisories, "feeds", return_value=({}, set(), {})),
            patch.object(
                advisories,
                "scan",
                return_value={
                    "known_exploited": 0,
                    "fixable": 0,
                    "findings": [],
                    "unmatched_sources": [],
                },
            ) as scan,
        ):
            self.assertEqual(fleet.refresh(), 10)
            scan.assert_called_once()
            self.assertFalse(fleet.load(self.path)["live"])
            self.assertEqual(fleet.load(self.path)["collected"], self.now)
            self.snapshot["asset"] = asset(LOCAL)
            fleet.save(self.path, self.report)
            with self.assertRaisesRegex(fleet.Refusal, "different assignment"):
                fleet.refresh()
            self.assertFalse(fleet.load(self.root / "refresh.json")["complete"])

    def test_duplicate_target_or_assignee_change_rejected(self):
        for desk in [
            replace(self.new, email=CLOUD.email),
            replace(self.new, peer=CLOUD.peer),
            LOCAL,
        ]:
            with self.assertRaises(ValueError):
                fleet.validate(LOCAL, desk, {d.email: d for d in [LOCAL, CLOUD]})
        with self.assertRaises(ValueError):
            fleet.validate(
                CLOUD, replace(CLOUD, region="us-west-2"), {CLOUD.email: CLOUD}
            )

    def test_restore_after_interrupted_broker_restart(self):
        self.schedule()
        self.busy = False
        fleet.advance("tick")
        self.assertEqual(fleet.load(self.job)["phase"], "awaiting-route")
        self.assertEqual(read(self.current), LOCAL)
        self.busy = True
        with self.assertRaises(ValueError):
            fleet.advance("switch")
        self.busy = False
        self.system.side_effect = subprocess.CalledProcessError(1, "systemctl")
        with (
            patch.object(os, "fchown"),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            fleet.advance("switch")
        self.assertTrue(self.hold.exists())
        self.assertTrue((self.hold.parent / asset(self.new)).exists())
        self.assertEqual(read(self.current), self.new)
        self.system.side_effect = None
        with patch.object(fleet, "reload_broker") as reload:
            fleet.advance("switch")
            reload.assert_called_once_with({LOCAL.email: self.new})
        self.assertFalse(self.job.exists())
        self.assertTrue(self.hold.exists())
        self.assertFalse((self.hold.parent / asset(self.new)).exists())
        self.assertEqual(read(next(self.root.glob("*.previous"))), LOCAL)
        self.assertEqual(read(self.current), self.new)
        self.assertFalse(self.candidate.exists())

    def test_changes_after_approval_stop_release(self):
        self.schedule()
        self.snapshot["release"] = "newer"
        with self.assertRaises(ValueError):
            fleet.advance("tick")
        self.assertFalse(self.hold.exists())

    def test_upstream_alerts_once_per_change(self):
        notices = {"GHSA-aaaa-bbbb-cccc": {"project": "test", "updated": "1"}}
        with patch.object(advisories, "upstream", return_value=notices):
            self.assertEqual(fleet.watch(), 10)
            self.assertEqual(fleet.watch(), 0)
            notices["GHSA-aaaa-bbbb-cccc"]["updated"] = "2"
            self.assertEqual(fleet.watch(), 10)

    def test_cancellation_retry_cannot_restart_drain(self):
        self.schedule()
        fleet.advance("tick")
        self.remote.side_effect = ["available", OSError()]
        with self.assertRaises(OSError):
            fleet.advance("cancel")
        self.assertFalse(self.hold.exists())
        self.remote.reset_mock()
        fleet.advance("tick")
        self.remote.assert_not_called()
        self.remote.side_effect = self.answer
        fleet.advance("cancel")
        self.assertFalse(self.job.exists())

    def test_candidate_inventory_changes_require_new_review(self):
        self.schedule()
        self.report["findings"] = [{"fixed": None, "urgency": "unimportant"}]
        fleet.save(self.path, self.report)
        with self.assertRaises(fleet.Refusal):
            fleet.advance("tick")
        self.assertFalse(self.hold.exists())

    def test_stale_broker_acknowledgement_is_rejected(self):
        with (
            patch.object(subprocess, "check_output", return_value="f" * 32),
            patch.object(
                Path, "read_text", return_value="e" * 32 + "\n" + asset(self.new)
            ),
            patch.object(time, "sleep"),
            self.assertRaises(fleet.Refusal),
        ):
            fleet.reload_broker({LOCAL.email: self.new})
