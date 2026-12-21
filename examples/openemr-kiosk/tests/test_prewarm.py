"""Protect the scheduled wake path without logging in or creating a session."""

import json
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock, call, patch

from broker.assignment import directory
from maintenance.identity import asset
from proxmox import prewarm
from proxmox.desktop import ProxmoxDesktop


class PrewarmTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        base = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        self.files = base / "assignments"
        self.files.mkdir()
        self.holds = base / "maintenance"
        self.holds.mkdir()
        self.receipt = base / "loaded"
        scope.enter_context(patch.multiple(prewarm, CONFIG=base, RECEIPT=self.receipt))
        self.first = ProxmoxDesktop(
            "first@example.invalid",
            "first.example.invalid",
            "100.71.1.3",
            "100.71.1.2",
            "node",
            2301,
            "627f1fc4-c028-43c2-a52f-a30732cf8adc",
        )
        self.second = replace(
            self.first,
            email="second@example.invalid",
            host="second.example.invalid",
            peer="100.71.1.4",
            vmid=2302,
            uuid="e4429adf-35a4-4d22-8e67-e5a604020343",
        )
        for desk in (self.first, self.second):
            (self.files / f"{desk.vmid}.json").write_text(json.dumps(asdict(desk)))
        self.desks = directory(self.files, None)
        self.invocation = "a" * 32
        self.receipt.write_text(
            "\n".join([self.invocation, *sorted(map(asset, self.desks.values()))])
        )
        self.ids = {asset(self.first): "321", asset(self.second): "123"}
        self.live = self.ids.copy()
        self.proxy = scope.enter_context(
            patch.object(prewarm.policy, "proxy_source", return_value="100.71.1.9")
        )
        scope.enter_context(
            patch.object(prewarm.policy, "subject", side_effect=self.live.get)
        )
        scope.enter_context(
            patch.object(
                prewarm.subprocess, "check_output", return_value=self.invocation
            )
        )
        scope.enter_context(patch.object(prewarm.subprocess, "run"))
        scope.enter_context(patch.object(prewarm.time, "sleep"))
        self.uuid = scope.enter_context(
            patch.object(
                prewarm,
                "clone_uuid",
                side_effect=lambda _api, _node, vmid: {
                    d.vmid: d.uuid for d in self.desks.values()
                }[vmid],
            )
        )
        self.handoff = {"bindings": {k: {"google_id": v} for k, v in self.ids.items()}}
        self.rows = prewarm.review(
            self.desks, self.desks.values(), self.handoff
        ).splitlines()
        self.provider = Mock()
        self.provider.ready.return_value = True

    def warm(self, apply=True, timeout=150):
        return prewarm.warm(
            self.provider,
            self.desks,
            self.rows,
            embedded=True,
            apply=apply,
            timeout=timeout,
        )

    def test_dry_run_rechecks_both_without_power_requests(self):
        report = self.warm(False)
        self.assertEqual(report["planned"], 2)
        self.assertEqual(self.uuid.call_count, 2)
        self.provider.ready.assert_not_called()
        for desk in self.desks.values():
            self.assertNotIn(desk.email, json.dumps(report))
            self.assertNotIn(desk.host, json.dumps(report))

    def test_two_assigned_clones_are_woken_once_then_polled(self):
        self.provider.ready.side_effect = [False, True, True]
        self.assertEqual(self.warm()["tunnel_ready"], 2)
        self.assertEqual(
            self.provider.ready.call_args_list,
            [call(self.first, True), call(self.second, True), call(self.first, False)],
        )

    def test_held_and_stale_decisions_skip_without_fallback(self):
        (self.holds / asset(self.first)).touch()
        self.live.pop(asset(self.second))
        self.assertEqual(self.warm()["blocked"], 2)
        self.provider.ready.assert_not_called()

    def test_proxy_loss_or_identity_change_blocks(self):
        self.proxy.return_value = None
        self.assertEqual(self.warm()["blocked"], 2)
        self.proxy.return_value = "100.71.1.9"
        self.live[asset(self.first)] = "999"
        self.rows = self.rows[:1]
        self.assertEqual(self.warm()["blocked"], 1)
        self.provider.ready.assert_not_called()
        with self.assertRaises(ValueError):
            prewarm.review(self.desks, [self.first], self.handoff)

    def test_invalid_or_stale_plan_refused_before_first_start(self):
        for rows in (
            [],
            [self.rows[0]] * 2,
            ["bad"],
            [self.rows[0], "0" * 64 + " " + "a" * 64],
            self.rows * 5,
        ):
            with self.assertRaises(ValueError):
                prewarm.select(self.desks, rows)
        self.uuid.side_effect = [self.first.uuid, self.first.uuid]
        with self.assertRaises(ValueError):
            self.warm()
        self.provider.ready.assert_not_called()

    def test_broker_restart_and_assignment_replacement_fail_closed(self):
        original = self.receipt.read_text()
        self.receipt.write_text(original.replace(self.invocation, "b" * 32))
        with self.assertRaises(ValueError):
            self.warm()
        self.receipt.write_text(original)
        (self.files / f"{self.second.vmid}.json").unlink()
        with self.assertRaises(ValueError):
            self.warm()
        self.provider.ready.assert_not_called()

    def test_lost_approval_during_boot_never_reports_ready_or_retries(self):
        self.rows = self.rows[:1]

        def revoke(*_):
            self.live.clear()
            return True

        self.provider.ready.side_effect = revoke
        result = self.warm()
        self.assertEqual((result["blocked"], result["tunnel_ready"]), (1, 0))
        self.provider.ready.assert_called_once_with(self.first, True)

    def test_timeout_never_substitutes_a_desktop(self):
        self.rows = self.rows[1:]
        self.provider.ready.return_value = False
        result = self.warm(timeout=0)
        self.assertEqual(result["pending"], 1)
        self.provider.ready.assert_called_once_with(self.second, True)

    def test_late_revocation_of_first_guest_while_second_starts(self):
        def observed(desk, wake):
            if desk == self.second:
                self.live.pop(asset(self.first))
            return True

        self.provider.ready.side_effect = observed
        report = self.warm()
        self.assertEqual((report["blocked"], report["tunnel_ready"]), (1, 1))
