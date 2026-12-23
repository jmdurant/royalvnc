"""Retained Proxmox advisory adapter. No guest write or power operations."""

import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from test_workspace import LOCAL

from access import policy
from maintenance import fleet
from maintenance.identity import asset
from pilot import browser_update, deployment, manager, status_view, targets, workspace
from pilot import package_check as audit
from proxmox.desktop import ApplicationDesktop


class PackageCheckTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(fleet, "STATE", self.directory))
        self.enterContext(patch.object(workspace, "BASE", self.directory))
        base = deployment.load(
            Path(deployment.__file__).with_name("deployment.example.json")
        )
        self.site = replace(
            base,
            assignment="https",
            https_port=443,
            zone="example.invalid",
            domain="example.invalid",
            desktop="local",
            manager="audit",
            vmid=LOCAL.vmid,
        )
        self.desk = replace(LOCAL, node=self.site.node)
        self.profile = self.site.fingerprint()
        self.config = self.enterContext(
            patch.object(audit.deployment, "load", return_value=self.site)
        )
        self.rows = {self.desk.grant: self.desk}
        self.enterContext(patch.object(manager, "directory", return_value=self.rows))
        self.provider = Mock()
        self.provider.api.request.return_value = {"status": "running"}
        self.target = self.enterContext(
            patch.object(
                manager, "checked_provider", side_effect=lambda _, d: (self.provider, d)
            )
        )
        self.command = self.enterContext(patch.object(subprocess, "check_output"))
        self.snapshot = {
            "asset": asset(self.desk),
            "release": "unlabelled",
            "architecture": "arm64",
            "kernel": "6.12.10+deb13-cloud-arm64",
            "efi_grub": "matched",
            "kernel_source": "6.12",
            "reboot": False,
            "packages": {
                "chromium": "159",
                "linux-image-6.12.10+deb13-cloud-arm64": "6.12.10-1",
                "linux-image-cloud-arm64": "6.12.10-1",
                "grub-efi-arm64-signed": "1",
            },
            "sources": [["chromium", "159"], ["linux", "6.12"]],
        }
        self.envelope = {
            "exited": 1,
            "exitcode": 0,
            "out-truncated": 0,
            "out-data": json.dumps(self.snapshot),
        }

    def test_assignment_checked_before_agent_read(self):
        self.command.return_value = json.dumps(self.envelope)
        self.assertEqual(audit.collect(self.desk, "inventory"), self.snapshot)
        args = self.command.call_args.args[0]
        self.assertEqual(args[:4], ["qm", "guest", "exec", str(self.desk.vmid)])
        self.assertIn(self.desk.uuid, args[-1])
        self.assertIn(self.profile, args[-1])
        self.assertNotIn(self.desk.email, args[-1])
        compile(args[-1], "inventory", "exec")
        self.provider.api.request.assert_called_once_with(
            "GET", self.desk.path + "/status/current"
        )

    def pair(self):
        extra = deployment.Application(
            "reports", 3417, "10.26.0.4", "Reports", "Report staff"
        )
        self.site = replace(
            self.site,
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
            additional_desktops=(extra,),
        )
        self.profile = self.site.fingerprint()
        self.config.return_value = self.site
        _, member = self.site.profiles()
        host = member.assigned("desktop")
        app = ApplicationDesktop(
            self.desk.email,
            host,
            "100.71.1.11",
            self.desk.proxy,
            member.node,
            member.vmid,
            "b65bc250-f2d2-4015-bda4-cd0ab40749e1",
            member.application,
            ApplicationDesktop.binding(host, "123"),
        )
        self.rows.clear()
        self.rows.update({app.grant: app, self.desk.grant: self.desk})
        return member, app

    def test_application_uses_its_own_guest_pins_and_only_its_agent(self):
        member, app = self.pair()
        snap = {**self.snapshot, "asset": asset(app)}
        self.command.return_value = json.dumps(
            {**self.envelope, "out-data": json.dumps(snap)}
        )
        self.assertEqual(audit.collect(app, "inventory", profile=self.profile), snap)
        self.target.assert_called_once_with(member, app)
        self.provider.api.request.assert_called_once_with(
            "GET", app.path + "/status/current"
        )
        self.command.assert_called_once()
        args = self.command.call_args.args[0]
        self.assertEqual(args[:4], ["qm", "guest", "exec", str(member.vmid)])
        for pin in (member.fingerprint(), asset(app), app.uuid):
            self.assertIn(pin, args[-1])
        for excluded in (self.profile, self.desk.uuid, asset(self.desk), app.email):
            self.assertNotIn(excluded, args[-1])

    def test_never_guess_an_assignment_or_use_stale_selection(self):
        member, app = self.pair()
        for invalid in (None, "", "other", str(app.vmid), app.email, app.host):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                targets.resolve(self.site, invalid)
        with self.assertRaises(ValueError):
            audit.collect(replace(app, peer="100.71.1.12"), "inventory")
        with self.assertRaises(ValueError):
            audit.collect(app, "inventory", profile=member.fingerprint())
        self.rows.pop(self.desk.grant)
        with self.assertRaises(ValueError):
            targets.resolve(self.site, member.desktop)
        self.target.assert_not_called()
        self.command.assert_not_called()

    def test_browser_maintenance_pins_both_site_and_selected_desktop(self):
        member, app = self.pair()
        request = {
            "site": self.profile,
            "profile": member.fingerprint(),
            "desktop": member.desktop,
        }
        with (
            patch.object(policy, "subject", return_value="123") as subject,
            patch.object(policy, "proxy_source", return_value=app.proxy) as source,
        ):
            self.assertEqual(
                browser_update.assigned_guest(request), (member, app, asset(app))
            )
            self.target.assert_called_once_with(member, app)
            self.provider.api.request.assert_called_once_with(
                "GET", app.path + "/status/current"
            )
            self.provider.api.request.return_value = {"status": "stopped"}
            for change in (
                {"desktop": None},
                {"profile": self.profile},
                {"site": member.fingerprint()},
                {"desktop": self.site.desktop},
                {},
            ):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    browser_update.assigned_guest({**request, **change})
            subject.assert_called_once_with(asset(app))
            source.assert_called_once_with(asset(app))

    def test_mac_report_validates_label_before_ssh(self):
        member, _ = self.pair()
        console = workspace.Workspace(self.site)
        with (
            patch.object(console, "manager_ssh", return_value=["ssh"]),
            patch.object(workspace, "output", return_value="{}") as output,
        ):
            with self.assertRaises(ValueError):
                console.advisories("reports --other")
            output.assert_not_called()
            console.advisories(member.desktop)
            self.assertTrue(
                output.call_args.args[0][-1].endswith(
                    self.profile + " --desktop " + member.desktop
                )
            )

    def test_only_secondary_stream_can_confirm_its_own_hold(self):
        member, app = self.pair()
        folder = self.directory
        (folder / "maintenance").mkdir()
        runtime = folder / "broker"
        runtime.mkdir()
        os.utime(runtime, (1, 1))
        hold = folder / "maintenance" / asset(app)
        data = {"ticket": "test", "guest_fingerprint": "expected"}
        (folder / "archive").write_bytes(b"package")
        stream = Mock()
        stream.buffer = io.BytesIO()

        def confirm(*args):
            self.assertEqual(hold.read_text(), "test")
            self.assertEqual(stream.buffer.getvalue(), b"package")
            return ([True], [], [])

        with (
            patch.object(manager, "CONFIG", folder),
            patch.object(manager, "RUNTIME", runtime),
            patch.object(
                browser_update, "assigned_guest", return_value=(member, app, asset(app))
            ),
            patch.object(
                browser_update, "secondary_pin", return_value="checked"
            ) as pin,
            patch.object(browser_update.sys, "stdout", stream),
            patch.object(browser_update.sys, "stdin") as reply,
            patch.object(browser_update.select, "select", side_effect=confirm),
            patch.object(subprocess, "Popen") as start,
        ):
            args = data, member, app, asset(app), "guest", folder, {"archive": "digest"}
            reply.buffer.readline.return_value = b"done\n"
            browser_update.transfer(*args)
            self.assertFalse(hold.exists())
            pin.assert_called_once_with(member, app, asset(app), "expected")
            stream.buffer = io.BytesIO()
            reply.buffer.readline.return_value = b""
            with self.assertRaisesRegex(ValueError, "not confirmed"):
                browser_update.transfer(*args)
            self.assertFalse(hold.exists())
            start.assert_not_called()

    def test_one_hold_and_transfer_only_to_the_selected_guest(self):
        member, app = self.site, self.desk
        folder = self.directory
        (folder / "maintenance").mkdir()
        runtime = folder / "broker"
        runtime.mkdir()
        os.utime(runtime, (1, 1))
        data = {"ticket": "test"}
        hold = folder / "maintenance" / asset(app)

        def recheck(_):
            self.assertEqual(list(hold.parent.iterdir()), [hold])
            self.assertEqual(hold.read_text(), "test")
            return member, app, asset(app)

        with (
            patch.object(manager, "CONFIG", folder),
            patch.object(manager, "RUNTIME", runtime),
            patch.object(
                browser_update, "assigned_guest", side_effect=recheck
            ) as verify,
            patch.object(subprocess, "Popen") as start,
        ):
            proc = start.return_value.__enter__.return_value
            proc.stdin = io.BytesIO()
            proc.wait.return_value = 0
            browser_update.transfer(data, member, app, asset(app), "guest", folder, {})
            self.assertEqual(start.call_args.args[0][-2], member.desktop)
            self.assertFalse(hold.exists())
            start.reset_mock()
            verify.side_effect = None
            verify.return_value = (member, replace(app, peer="100.71.1.20"), asset(app))
            with self.assertRaisesRegex(ValueError, "changed"):
                browser_update.transfer(
                    data, member, app, asset(app), "guest", folder, {}
                )
            start.assert_not_called()
            self.assertFalse(hold.exists())
            hold.write_text("another operation")
            with self.assertRaises(FileExistsError):
                browser_update.transfer(
                    data, member, app, asset(app), "guest", folder, {}
                )
            self.assertEqual(hold.read_text(), "another operation")
            start.assert_not_called()

    def test_stopped_desk_never_wakes(self):
        self.provider.api.request.return_value = {"status": "stopped"}
        with self.assertRaisesRegex(fleet.Refusal, "asleep"):
            audit.collect(self.desk, "inventory")
        with self.assertRaises(fleet.Refusal):
            audit.collect(self.desk, "drain")
        self.command.assert_not_called()
        self.provider.api.request.assert_called_once_with(
            "GET", self.desk.path + "/status/current"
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
                audit.collect(self.desk, "inventory")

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
        fleet.save(self.directory / (asset(self.desk) + ".json"), report)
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

    def test_booted_revisions_exclude_fallbacks_and_unmatched_sources(self):
        fallback = ["linux", "6.10"]
        current = self.snapshot["kernel_source"]
        report = {
            "snapshot": {
                **self.snapshot,
                "sources": [*self.snapshot["sources"], fallback],
            },
            "unmatched_sources": [],
            "findings": [
                {"source": s, "installed": v, "known_exploited": True, "fixed": "9"}
                for s, v in (("linux", current), fallback, ("other", current))
            ],
        }
        counts = audit.kernel_counts(
            [
                report,
                report | {"unmatched_sources": ["linux"]},
                report | {"snapshot": self.snapshot | {"kernel_source": None}},
            ]
        )
        self.assertEqual(
            counts,
            {
                "kernels_tracked": 1,
                "running_kernel_kev": 1,
                "running_kernel_fixable": 1,
            },
        )

    def test_advisory_status_identifies_a_fallback_even_with_no_alerts_or_pending_reboot(
        self,
    ):
        self.snapshot["packages"]["linux-image-cloud-arm64"] = "6.12.11-1"
        self.save()
        receipt = self.directory / "refresh.json"
        fleet.save(receipt, fleet.load(receipt) | {"alerts": 0})
        view = audit.status(self.profile)
        self.assertTrue(view["live"])
        self.assertFalse(view["reboot_pending"])
        self.assertEqual(view["kernels_tracked"], 1)
        self.assertEqual(view["kernel_selections_matched"], 0)
        self.assertTrue(view["review"])

    def test_cached_inventory_distinct_from_scan_and_timer_failure(self):
        self.save(inventory_age=28 * 3600)
        view = audit.status(self.profile)
        self.assertFalse(view["live"] or view["overdue"] or view["release_labelled"])
        self.assertTrue(
            view["inventory_overdue"]
            and view["review"]
            and all(view["timers"].values())
        )
        for excluded in (
            self.desk.email,
            self.desk.uuid,
            asset(self.desk),
            "private",
            "chromium",
        ):
            self.assertNotIn(excluded, json.dumps(view))
        self.command.side_effect = None
        self.command.return_value = "inactive"
        self.assertFalse(any(audit.status(self.profile)["timers"].values()))
        self.save(watch_age=8 * 3600)
        self.assertTrue(audit.status(self.profile)["overdue"])
        self.save(inventory_age=27 * 3600, scan_age=27 * 3600)
        self.assertTrue(audit.status(self.profile)["overdue"])

    def test_no_false_success_on_partial_wrong_site_or_future(self):
        self.save()
        with self.assertRaises(fleet.Refusal):
            audit.status("b" * 64)
        for values in (
            {"complete": False},
            {"inventory_age": -100},
            {"watch_age": -100},
        ):
            self.save(**values)
            with self.assertRaises(fleet.Refusal):
                audit.status(self.profile)
        self.snapshot["asset"] = "other"
        self.save()
        with self.assertRaises(fleet.Refusal):
            audit.status(self.profile)

    def test_mixed_refresh_aggregate_and_targeted_status(self):
        member, app = self.pair()
        self.save(inventory_age=27 * 3600)
        old_path = self.directory / (asset(self.desk) + ".json")
        old = fleet.load(old_path)
        new = {**self.snapshot, "asset": asset(app), "release": "reviewed"}

        def read(desk, op):
            if desk == self.desk:
                raise fleet.Refusal("asleep")
            return new

        def scan(snapshot, *args):
            count = int(snapshot["asset"] == asset(self.desk))
            return {
                "known_exploited": count,
                "fixable": count * 2,
                "findings": [],
                "unmatched_sources": [],
            }

        with (
            patch.object(fleet.advisories, "feeds", return_value=({}, set(), {})),
            patch.object(fleet.advisories, "scan", side_effect=scan),
            patch.object(fleet, "remote") as remote,
        ):
            self.assertEqual(fleet.refresh(read, assets=audit.assigned(self.site)), 10)
            remote.assert_not_called()
            view = audit.status(self.profile)
            self.assertEqual((view["desktops"], view["live_inventories"]), (2, 1))
            self.assertEqual((view["kev_matches"], view["fixable_matches"]), (1, 2))
            self.assertTrue(view["inventory_overdue"] and view["review"])
            self.assertFalse(view["live"] or view["release_labelled"])
            self.assertEqual(view["inventory_collected"], old["collected"])
            current = audit.status(self.profile, member.desktop)
            self.assertEqual(current["desktops"], 1)
            self.assertTrue(current["live"] and current["release_labelled"])
            self.assertFalse(current["review"] or current["inventory_overdue"])
            self.assertEqual(current["kev_matches"], 0)
            payload = {**view, "checked": int(time.time()), "private": app.email}
            safe = status_view.advisories(payload)
            self.assertEqual(safe["kernel_selections_matched"], 2)
            self.assertEqual((safe["efi_grub_matched"], safe["arm64_desktops"]), (2, 2))
            previous = payload.copy()
            del previous["kernel_selections_matched"]
            self.assertIsNone(
                status_view.advisories(previous)["kernel_selections_matched"]
            )

            for private in (app.email, member.desktop, asset(app), app.uuid):
                self.assertNotIn(private, json.dumps(safe))
            for change in (
                {"desktops": 0},
                {"desktops": True},
                {"live_inventories": 3},
                {"kernel_selections_matched": True},
                {"efi_grub_matched": True},
                {"arm64_desktops": 1},
                {"arm64_desktops": 3},
                {"kernel_selections_matched": 3},
                {"live": True},
            ):
                with self.assertRaises(ValueError):
                    status_view.advisories({**payload, **change})
            old_path.unlink()
            self.assertEqual(fleet.refresh(read, assets=audit.assigned(self.site)), 10)
            self.assertFalse(fleet.load(self.directory / "refresh.json")["complete"])
            with self.assertRaises(fleet.Refusal):
                audit.status(self.profile)

    def test_mismatched_or_pre_expansion_scan_is_not_full_coverage(self):
        self.save()
        self.pair()
        with self.assertRaises(fleet.Refusal):
            audit.status(self.profile)
        with self.assertRaises(fleet.Refusal):
            audit.status(self.profile, self.site.desktop)
        path = self.directory / "refresh.json"
        receipt = fleet.load(path)
        receipt["scanned"] = dict.fromkeys(audit.assigned(self.site), "mismatch")
        fleet.save(path, receipt)
        with self.assertRaises(fleet.Refusal):
            audit.status(self.profile, self.site.desktop)
