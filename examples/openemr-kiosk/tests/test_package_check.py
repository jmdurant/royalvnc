"""Retained Proxmox advisory adapter. No guest write or power operations."""

import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_workspace import LOCAL

from maintenance import fleet
from maintenance.identity import asset
from pilot import package_check as audit


class PackageCheckTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(fleet, "STATE", self.directory))
        config = Mock(assignment="https", vmid=LOCAL.vmid)
        config.fingerprint.return_value = "a" * 64
        self.profile = config.fingerprint()
        self.enterContext(patch.object(audit.deployment, "load", return_value=config))
        self.provider = Mock()
        self.provider.api.request.return_value = {"status": "running"}
        self.enterContext(
            patch.object(audit.manager, "target", return_value=(self.provider, LOCAL))
        )
        self.command = self.enterContext(patch.object(subprocess, "check_output"))
        self.snapshot = {
            "asset": asset(LOCAL),
            "release": "unlabelled",
            "architecture": "arm64",
            "kernel": "linux",
            "kernel_source": "6.12",
            "reboot": False,
            "packages": {"chromium": "159"},
            "sources": [["chromium", "159"]],
        }
        self.envelope = {
            "exited": 1,
            "exitcode": 0,
            "out-truncated": 0,
            "out-data": json.dumps(self.snapshot),
        }

    def test_assignment_checked_before_agent_read(self):
        self.command.return_value = json.dumps(self.envelope)
        self.assertEqual(audit.collect(LOCAL, "inventory"), self.snapshot)
        args = self.command.call_args.args[0]
        self.assertEqual(args[:4], ["qm", "guest", "exec", str(LOCAL.vmid)])
        self.assertIn(LOCAL.uuid, args[-1])
        self.assertIn(self.profile, args[-1])
        self.assertNotIn(LOCAL.email, args[-1])
        compile(args[-1], "inventory", "exec")
        self.provider.api.request.assert_called_once_with(
            "GET", LOCAL.path + "/status/current"
        )

    def test_stopped_desk_never_wakes(self):
        self.provider.api.request.return_value = {"status": "stopped"}
        with self.assertRaisesRegex(fleet.Refusal, "asleep"):
            audit.collect(LOCAL, "inventory")
        with self.assertRaises(fleet.Refusal):
            audit.collect(LOCAL, "drain")
        self.command.assert_not_called()
        self.provider.api.request.assert_called_once_with(
            "GET", LOCAL.path + "/status/current"
        )

    def test_failed_truncated_or_foreign_agent_response(self):
        for change in (
            {"out-truncated": 1},
            {"exited": 0},
            {"exitcode": 1},
            {"err-data": "warning"},
            {"out-data": json.dumps({**self.snapshot, "asset": "other"})},
        ):
            self.command.return_value = json.dumps({**self.envelope, **change})
            with self.assertRaises(fleet.Refusal):
                audit.collect(LOCAL, "inventory")

    def save(self, inventory_age=0, scan_age=0, watch_age=0, complete=True):
        now = int(time.time())
        report = {
            "checked": now - scan_age,
            "collected": now - inventory_age,
            "live": inventory_age == scan_age,
            "snapshot": self.snapshot,
            "findings": [],
            "unmatched_sources": [],
            "known_exploited": 0,
            "fixable": 0,
        }
        report["fingerprint"] = fleet.fingerprint(report)
        fleet.save(self.directory / (asset(LOCAL) + ".json"), report)
        fleet.save(
            self.directory / "refresh.json",
            {"complete": complete, "checked": now, "alerts": 1},
        )
        fleet.save(
            self.directory / "upstream.json",
            {"checked": now - watch_age, "notices": {"private": {}}, "changed": 0},
        )
        self.command.side_effect = lambda args, **_: {
            "ActiveState": "active",
            "UnitFileState": "enabled",
            "Result": "success",
        }[args[4]]

    def test_cached_inventory_distinct_from_scan_and_timer_failure(self):
        self.save(inventory_age=28 * 3600)
        view = audit.status(LOCAL, self.profile)
        self.assertFalse(view["live"] or view["overdue"] or view["release_labelled"])
        self.assertTrue(
            view["inventory_overdue"]
            and view["review"]
            and all(view["timers"].values())
        )
        for excluded in (LOCAL.email, LOCAL.uuid, asset(LOCAL), "private", "chromium"):
            self.assertNotIn(excluded, json.dumps(view))
        self.command.side_effect = None
        self.command.return_value = "inactive"
        self.assertFalse(any(audit.status(LOCAL, self.profile)["timers"].values()))
        self.save(watch_age=8 * 3600)
        self.assertTrue(audit.status(LOCAL, self.profile)["overdue"])
        self.save(inventory_age=27 * 3600, scan_age=27 * 3600)
        self.assertTrue(audit.status(LOCAL, self.profile)["overdue"])

    def test_no_false_success_on_partial_wrong_site_or_future(self):
        self.save()
        with self.assertRaises(fleet.Refusal):
            audit.status(LOCAL, "b" * 64)
        for values in (
            {"complete": False},
            {"inventory_age": -100},
            {"watch_age": -100},
        ):
            self.save(**values)
            with self.assertRaises(fleet.Refusal):
                audit.status(LOCAL, self.profile)
        self.snapshot["asset"] = "other"
        self.save()
        with self.assertRaises(fleet.Refusal):
            audit.status(LOCAL, self.profile)
