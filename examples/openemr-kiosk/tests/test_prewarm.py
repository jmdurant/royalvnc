"""Protect the scheduled wake path without logging in or creating a session."""

import json
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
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
        self.provider.api.host = "localhost"
        self.provider.starts = {}
        self.state = {
            "status": "stopped",
            "mem": 0,
            "maxmem": 2048 * prewarm.MIB,
            "cpus": 2,
        }
        self.provider.api.request.return_value = self.state
        scope.enter_context(
            patch.object(
                prewarm.os, "uname", return_value=SimpleNamespace(nodename="node")
            )
        )
        self.resources = scope.enter_context(
            patch.object(prewarm, "resources", return_value=(8192, 4))
        )
        self.provider.ready.return_value = True

    def employee(self, desk, refusal=lambda: None):
        return prewarm.employee_start(self.provider, self.desks, desk, refusal)

    def test_local_start_paths_share_the_lock_and_running_guests_can_reconnect(self):
        with prewarm.start_lock() as acquired:
            self.assertTrue(acquired)
            self.assertEqual(
                self.employee(self.first), ("429 Too Many Requests", False)
            )
            with self.assertRaises(ValueError):
                self.warm()
            self.assertEqual(self.warm(apply=False)["planned"], 2)
            self.provider.ready.assert_not_called()
            self.provider.api.request.return_value = {**self.state, "status": "running"}
            self.assertEqual(self.employee(self.second), (None, True))
            self.provider.ready.assert_called_once_with(self.second, False)

    def test_employee_checks_capacity_and_authorization_before_submitting(self):
        for resources in [(3199, 4), (8192, 1)]:
            self.resources.return_value = resources
            self.assertEqual(
                self.employee(self.first), ("429 Too Many Requests", False)
            )
        self.resources.return_value = (3200, 2)
        self.assertEqual(
            self.employee(self.first, lambda: "403 Forbidden"), ("403 Forbidden", False)
        )
        self.provider.ready.assert_not_called()
        self.assertEqual(self.employee(self.first), (None, True))
        self.provider.ready.assert_called_once_with(self.first, True)

    def test_start_lock_covers_submission_until_running_sample(self):
        running = {**self.state, "status": "running"}

        def launch(desk, wake):
            self.assertTrue(wake)
            self.provider.starts[desk.vmid] = "task"
            return False

        def status(node, task):
            with prewarm.start_lock() as acquired:
                self.assertFalse(acquired)
            self.provider.api.request.return_value = running
            return True

        self.provider.ready.side_effect = launch
        self.provider.completed.side_effect = status
        self.assertEqual(self.employee(self.first), (None, False))
        self.provider.completed.assert_called_once_with(self.first, "task")
        self.assertEqual(self.provider.starts, {})
        with prewarm.start_lock() as acquired:
            self.assertTrue(acquired)

    def test_scheduled_start_releases_lock_before_network_poll(self):
        self.rows = self.rows[:1]

        def poll(desk, wake):
            with prewarm.start_lock() as acquired:
                self.assertEqual(acquired, not wake)
            if wake:
                self.provider.starts[desk.vmid] = "start"
                return False
            return True

        def check(node, task):
            with prewarm.start_lock() as acquired:
                self.assertFalse(acquired)
            self.state["status"] = "running"
            return True

        self.provider.ready.side_effect = poll
        self.provider.completed.side_effect = check
        self.assertEqual(self.warm()["tunnel_ready"], 1)
        self.assertEqual(self.provider.starts, {})
        self.assertEqual(
            self.provider.ready.call_args_list,
            [call(self.first, True), call(self.first, False)],
        )

    def test_timed_out_submission_keeps_reservation_for_ready(self):
        def launch(desk, wake):
            if wake:
                self.provider.starts[desk.vmid] = "slow"
            return False

        self.provider.ready.side_effect = launch
        self.provider.completed.return_value = False
        with patch.object(prewarm.time, "monotonic", side_effect=[0, 21]):
            self.assertEqual(self.employee(self.first), (None, False))
        self.assertEqual(self.provider.starts, {self.first.vmid: "slow"})
        self.assertEqual(self.employee(self.first), (None, False))
        self.provider.ready.assert_called_with(self.first, False)
        self.resources.return_value = (3270, 4)
        self.assertEqual(self.employee(self.second), ("429 Too Many Requests", False))

    def test_employee_reserves_unreported_boot_and_respects_running_guest(self):
        self.resources.return_value = (5000, 4)
        self.provider.starts[self.first.vmid] = "pending"
        self.provider.completed.side_effect = AssertionError("other grant polled")
        self.assertEqual(self.employee(self.second), ("429 Too Many Requests", False))
        self.provider.ready.assert_not_called()
        self.provider.starts.clear()
        self.provider.api.request.side_effect = [
            self.state,
            {**self.state, "status": "running"},
            self.state,
        ]
        self.assertEqual(self.employee(self.second), ("429 Too Many Requests", False))
        self.provider.ready.assert_not_called()

    def test_employee_not_constrained_by_scheduled_pool_count(self):
        self.provider.api.request.side_effect = [
            self.state,
            {**self.state, "status": "running"},
            self.state,
        ]
        rule = {**prewarm.limits(), "max_running": 1}
        with patch.object(prewarm, "limits", return_value=rule):
            self.assertEqual(self.employee(self.second), (None, True))
        self.provider.ready.assert_called_once_with(self.second, True)

    def test_pending_roster_stops_the_entire_batch(self):
        (self.holds / "roster.pending").touch()
        self.assertEqual(self.warm()["blocked"], 2)
        self.provider.ready.assert_not_called()

    def warm(self, apply=True, timeout=150):
        (self.files.parent / "prewarm.list").write_text("\n".join(self.rows) + "\n")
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
        self.provider.ready.side_effect = [False, True, True, True, True]
        self.assertEqual(self.warm()["tunnel_ready"], 2)
        self.assertEqual(
            self.provider.ready.call_args_list[:3],
            [call(self.first, True), call(self.second, True), call(self.first, False)],
        )
        self.assertCountEqual(
            self.provider.ready.call_args_list[3:],
            [call(self.first, False), call(self.second, False)],
        )

    def test_removed_selection_stops_batch_before_next_start(self):
        def withdraw(*_):
            (self.files.parent / "prewarm.list").write_text(self.rows[0] + "\n")
            return True

        self.provider.ready.side_effect = withdraw
        with self.assertRaises(ValueError):
            self.warm()
        self.provider.ready.assert_called_once_with(self.first, True)

    def test_first_guest_drops_while_second_boots_without_restart(self):
        self.provider.ready.side_effect = lambda desk, wake: wake or desk == self.second
        result = self.warm()
        self.assertEqual((result["tunnel_ready"], result["pending"]), (1, 1))
        self.assertEqual(
            [c for c in self.provider.ready.call_args_list if c.args[1]],
            [call(self.first, True), call(self.second, True)],
        )

    def test_priority_memory_reserve_and_cpu_limit(self):
        self.rows.reverse()
        for ram, cpus, slots in (
            (3199, 4, 0),
            (3200, 4, 1),
            (5375, 4, 1),
            (5376, 4, 2),
            (8192, 3, 1),
            (8192, 1, 0),
        ):
            with self.subTest(ram=ram, cpus=cpus):
                self.resources.return_value = (ram, cpus)
                result = self.warm(False)
                self.assertEqual(
                    (result["planned"], result["deferred"]), (slots, 2 - slots)
                )
                self.provider.ready.assert_not_called()
        self.resources.return_value = (3400, 4)
        result = self.warm()
        self.assertEqual((result["tunnel_ready"], result["deferred"]), (1, 1))
        self.provider.ready.assert_called_once_with(self.second, True)

    def test_reserve_unallocated_memory_of_unselected_running_desktop(self):
        self.rows = self.rows[1:]
        self.resources.return_value = (4200, 4)
        partial = {**self.state, "status": "running", "mem": 512 * prewarm.MIB}
        self.provider.api.request.side_effect = [partial, self.state]
        result = self.warm()
        self.assertEqual(result["deferred"], 1)
        self.provider.ready.assert_not_called()

    def test_running_eligible_guest_is_observed_without_waking_under_pressure(self):
        self.resources.return_value = (256, 2)
        running = {**self.state, "status": "running"}
        self.provider.api.request.side_effect = [running, self.state]
        result = self.warm()
        self.assertEqual((result["deferred"], result["tunnel_ready"]), (1, 1))
        self.provider.ready.assert_called_once_with(self.first, False)

    def test_running_limit_includes_unselected_and_unapproved_guests(self):
        self.live.pop(asset(self.first))
        self.provider.api.request.side_effect = [
            {**self.state, "status": "running"},
            self.state,
        ]
        rule = {**prewarm.limits(), "max_running": 1}
        with patch.object(prewarm, "limits", return_value=rule):
            result = self.warm()
        self.assertEqual((result["blocked"], result["deferred"]), (1, 1))
        self.provider.ready.assert_not_called()

    def test_pressure_during_boot_accounts_for_pending_start(self):
        self.resources.side_effect = [(6500, 4), (6500, 4), (4400, 4)]
        self.provider.ready.side_effect = [False, True]
        result = self.warm()
        self.assertEqual((result["deferred"], result["tunnel_ready"]), (1, 1))
        self.assertEqual(
            self.provider.ready.call_args_list,
            [call(self.first, True), call(self.first, False)],
        )

    def test_remote_broker_does_not_assume_its_own_ram_is_the_proxmox_nodes(self):
        self.provider.api.host = "pve.example.invalid"
        self.assertEqual(self.warm(False)["planned"], 2)
        self.resources.assert_not_called()
        (prewarm.CONFIG / "prewarm-limits.json").touch()
        with self.assertRaises(ValueError):
            self.warm()
        self.provider.ready.assert_not_called()

    def test_invalid_node_or_guest_resource_data_rejected_before_wake(self):
        for data in ({"maxmem": True}, {"cpus": 0}, {"mem": -1}, {"status": "paused"}):
            self.provider.api.request.side_effect = [self.state, {**self.state, **data}]
            with self.assertRaises(ValueError):
                self.warm()
        with (
            patch.object(
                prewarm.os, "uname", return_value=SimpleNamespace(nodename="different")
            ),
            self.assertRaises(ValueError),
        ):
            self.warm()
        self.provider.ready.assert_not_called()

    def test_limit_file_cannot_disable_reserve_or_mask_a_duplicate(self):
        path = prewarm.CONFIG / "prewarm-limits.json"
        defaults = prewarm.limits()
        info = SimpleNamespace(st_uid=0, st_nlink=1, st_mode=0o100640, st_size=128)
        with patch.object(Path, "lstat", return_value=info):
            path.write_text(json.dumps({**defaults, "max_running": 2}))
            self.assertEqual(prewarm.limits()["max_running"], 2)
            for key, value in (
                ("max_running", 9),
                ("reserve_mib", 0),
                ("overhead_mib", True),
                ("extra", 1),
            ):
                path.write_text(json.dumps({**defaults, key: value}))
                with self.assertRaises(ValueError):
                    prewarm.limits()
            path.write_text('{"reserve_mib":3,' + json.dumps(defaults)[1:])
            with self.assertRaises(ValueError):
                prewarm.limits()
            path.write_text(json.dumps(defaults))
            info.st_mode = 0o100666
            with self.assertRaises(ValueError):
                prewarm.limits()
        path.unlink()
        path.symlink_to(self.receipt)
        with self.assertRaises(ValueError):
            self.warm()
        self.provider.ready.assert_not_called()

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
            if desk == self.second and wake:
                self.live.pop(asset(self.first))
            return True

        self.provider.ready.side_effect = observed
        report = self.warm()
        self.assertEqual((report["blocked"], report["tunnel_ready"]), (1, 1))
