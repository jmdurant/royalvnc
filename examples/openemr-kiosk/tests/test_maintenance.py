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
from proxmox.desktop import ApplicationDesktop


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
            "architecture": "arm64",
            "kernel": "6.12.10+deb13-cloud-arm64",
            "efi_grub": "matched",
            "packages": {
                "linux-image-6.12.10+deb13-cloud-arm64": "6.12.10-1",
                "linux-image-cloud-arm64": "6.12.10-1",
                "grub-efi-arm64-signed": "1",
            },
            "kernel_source": "6.12",
            "sources": [["linux", "6.12"], ["chromium", "156"]],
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
        self.receipt = {
            "complete": True,
            "checked": self.now,
            "scanned": {asset(self.new): self.expected},
        }
        fleet.save(self.root / "refresh.json", self.receipt)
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
            idle.TOKENS.write_text('{"' + "a" * 64 + '":{"role":"controller"}}')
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
        fleet.save(
            self.root / "refresh.json",
            self.receipt | {"scanned": {asset(self.new): self.report["fingerprint"]}},
        )
        with self.assertRaisesRegex(fleet.Refusal, "release label"):
            fleet.eligible(self.new, "unlabelled", self.report["fingerprint"])
        self.remote.assert_not_called()

    def test_replacement_requires_current_scan_receipt_for_this_candidate(self):
        for receipt in (
            {"complete": True, "checked": self.now},
            self.receipt | {"scanned": {}},
            self.receipt | {"scanned": {asset(self.new): "different"}},
            self.receipt | {"checked": self.now - 1},
            self.receipt | {"checked": self.now + 3600},
        ):
            fleet.save(self.root / "refresh.json", receipt)
            with self.assertRaisesRegex(fleet.Refusal, "fresh live scan"):
                fleet.eligible(
                    self.new, self.snapshot["release"], self.report["fingerprint"]
                )
        self.remote.assert_not_called()

    def test_missing_browser_or_kernel_coverage_alerts_even_without_findings(self):
        clean = self.report | {"fixable": 0}
        self.assertFalse(fleet.needs_review(clean))
        for source in ("chromium", "linux"):
            self.assertTrue(fleet.needs_review(clean | {"unmatched_sources": [source]}))

    def test_kernel_selection_accounts_for_architecture_and_flavour(self):
        for arch in ("arm64", "amd64"):
            for flavour in (arch, "cloud-" + arch):
                abi = "6.12.10+deb13-" + flavour
                packages = {
                    "linux-image-" + abi: "6.12.10-1",
                    "linux-image-" + flavour: "6.12.10-1",
                }
                snapshot = {"architecture": arch, "kernel": abi, "packages": packages}
                with self.subTest(abi=abi):
                    self.assertTrue(fleet.boot_matches_packages(snapshot))
                    for change in (
                        {"architecture": "unknown"},
                        {"kernel": None},
                        {"kernel": "6.12-unknown-" + arch},
                        {"packages": {}},
                        {"packages": {"linux-image-" + abi: "6.12.10-1"}},
                        {"packages": {"linux-image-" + flavour: "6.12.10-1"}},
                        {"packages": packages | {"linux-image-" + abi: "6.12.9-1"}},
                    ):
                        self.assertFalse(fleet.boot_matches_packages(snapshot | change))

    def test_signed_efi_paths_must_agree_even_on_cached_or_approved_images(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def file(filename):
                return root / filename.lstrip("/")

            for path in (
                "usr/lib/grub/arm64-efi-signed/grubaa64.efi.signed",
                "boot/efi/EFI/BOOT/grubaa64.efi",
                "boot/efi/EFI/debian/grubaa64.efi",
                "usr/lib/grub/arm64-efi/normal.mod",
                "boot/grub/arm64-efi/normal.mod",
                "usr/lib/shim/shimaa64.efi.signed",
                "boot/efi/EFI/BOOT/BOOTAA64.EFI",
                "boot/efi/EFI/debian/shimaa64.efi",
                "usr/lib/shim/mmaa64.efi.signed",
                "boot/efi/EFI/BOOT/mmaa64.efi",
                "boot/efi/EFI/debian/mmaa64.efi",
            ):
                dest = file(path)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"new")
            with (
                patch.object(guest, "Path", side_effect=file),
                patch.object(
                    guest.subprocess, "check_output", return_value="vfat"
                ) as mount,
            ):
                self.assertEqual(guest.efi_grub(), "matched")
                for name in ("BOOT", "debian"):
                    target = file("boot/efi/EFI/" + name + "/grubaa64.efi")
                    target.write_bytes(b"old")
                    self.assertEqual(guest.efi_grub(), "different")
                    target.unlink()
                    self.assertEqual(guest.efi_grub(), "unavailable")
                    target.write_bytes(b"new")
                mount.return_value = "ext4"
                self.assertEqual(guest.efi_grub(), "unavailable")
                mount.side_effect = subprocess.TimeoutExpired("findmnt", 3)
                self.assertEqual(guest.efi_grub(), "unavailable")

    def test_efi_mismatch_or_missing_report_blocks_release(self):
        for state in (None, "different", "unavailable", True, "matched"):
            snap = self.snapshot.copy()
            if state is None:
                del snap["efi_grub"]
            else:
                snap["efi_grub"] = state
            if state == "matched":
                snap["packages"] = snap["packages"].copy()
                del snap["packages"]["grub-efi-arm64-signed"]
            report = self.report | {"snapshot": snap, "fixable": 0}
            self.assertTrue(fleet.needs_review(report))
            expected = fleet.fingerprint(report)
            fleet.save(self.path, report | {"fingerprint": expected})
            fleet.save(
                self.root / "refresh.json",
                self.receipt | {"scanned": {asset(self.new): expected}},
            )
            with (
                self.subTest(state=state),
                self.assertRaisesRegex(fleet.Refusal, "Arm64 EFI"),
            ):
                fleet.eligible(self.new, "test2", expected)
        self.remote.assert_not_called()
        with (
            patch.object(guest, "inventory", return_value={"architecture": "amd64"}),
            patch.object(guest, "efi_grub") as probe,
        ):
            amd64 = guest.desktop_inventory("desktop")
            self.assertNotIn("efi_grub", amd64)
            self.assertTrue(fleet.efi_matches_packages(amd64))
            probe.assert_not_called()

    def test_unflagged_fallback_denied_even_with_live_scan_and_review(self):
        packages = self.snapshot["packages"] | {
            "linux-image-6.12.9+deb13-cloud-arm64": "6.12.9-1"
        }
        old = self.snapshot | {
            "kernel": "6.12.9+deb13-cloud-arm64",
            "kernel_source": "6.12.9-1",
            "packages": packages,
            "sources": self.snapshot["sources"] + [["linux", "6.12.9-1"]],
        }
        report = self.report | {"snapshot": old, "fixable": 0}
        self.assertTrue(fleet.covers_kernel_and_browser(report))
        self.assertFalse(old["reboot"])
        self.assertTrue(fleet.needs_review(report))
        self.assertFalse(
            fleet.needs_review(
                report | {"snapshot": self.snapshot | {"packages": packages}}
            )
        )
        expected = fleet.fingerprint(report)
        fleet.save(self.path, report | {"fingerprint": expected})
        fleet.save(
            self.root / "refresh.json",
            self.receipt | {"scanned": {asset(self.new): expected}},
        )
        with self.assertRaisesRegex(fleet.Refusal, "Booted kernel"):
            fleet.eligible(self.new, "test2", expected)
        self.remote.assert_not_called()

    def test_review_cannot_override_incomplete_coverage_or_kev(self):
        for delta in (
            {"unmatched_sources": ["linux"]},
            {"unmatched_sources": ["chromium"]},
            {"snapshot": self.snapshot | {"kernel_source": "another"}},
            {"snapshot": self.snapshot | {"sources": [["linux", "6.12"]]}},
            {"findings": {}},
            {
                "findings": [
                    {"known_exploited": True, "fixed": None, "urgency": "unimportant"}
                ]
            },
            {"findings": [{"known_exploited": False, "fixed": "3", "urgency": "high"}]},
        ):
            report = self.report | delta
            expected = fleet.fingerprint(report)
            fleet.save(self.path, report | {"fingerprint": expected})
            fleet.save(
                self.root / "refresh.json",
                self.receipt | {"scanned": {asset(self.new): expected}},
            )
            with self.subTest(change=delta), self.assertRaises(fleet.Refusal):
                fleet.eligible(self.new, "test2", expected)
        self.remote.assert_not_called()

    def assert_held_after_reload(self, during_reload, reason):
        self.schedule()
        self.busy = False
        fleet.advance("tick")
        self.remote.reset_mock()
        with (
            patch.object(os, "fchown"),
            patch.object(fleet, "reload_broker", side_effect=during_reload),
            self.assertRaisesRegex(fleet.Refusal, reason),
        ):
            fleet.advance("switch")
        self.assertTrue(self.hold.is_file())
        self.assertTrue((self.hold.parent / asset(self.new)).is_file())
        self.assertEqual(fleet.load(self.job)["phase"], "switching")
        self.assertFalse(
            any(c.args[1] == "release" for c in self.remote.call_args_list)
        )

    def test_changed_replacement_after_broker_reload_stays_held(self):
        def updated(desks):
            self.snapshot["reboot"] = True

        self.assert_held_after_reload(updated, "Guest changed")
        self.snapshot["reboot"] = False
        with patch.object(fleet, "reload_broker"):
            fleet.advance("switch")
        self.assertTrue(self.hold.is_file())
        self.assertFalse((self.hold.parent / asset(self.new)).exists())

    def test_refresh_during_broker_restart_must_still_cover_the_replacement(self):
        def refreshed(desks):
            fleet.save(self.root / "refresh.json", self.receipt | {"scanned": {}})

        self.assert_held_after_reload(refreshed, "fresh live scan")

    def test_replaced_assignment_during_reload_prevents_release(self):
        def changed(desks):
            fleet.save(self.current, fleet.load(next(self.root.glob("*.previous"))))

        self.assert_held_after_reload(changed, "changed during reload")
        self.assertEqual(read(self.current), LOCAL)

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

    def interrupted(self):
        self.schedule()
        self.busy = False
        fleet.advance("tick")
        with (
            patch.object(os, "fchown"),
            patch.object(fleet, "reload_broker", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            fleet.advance("switch")
        self.assertEqual(read(self.current), self.new)
        self.assertTrue({asset(self.new), asset(LOCAL)} <= set(fleet.inventory()))
        self.original = self.snapshot | {"asset": asset(LOCAL), "release": "original"}
        report = self.report | {"snapshot": self.original}
        self.original_pin = report["fingerprint"] = fleet.fingerprint(report)
        fleet.save(self.root / (asset(LOCAL) + ".json"), report)
        self.receipt["scanned"][asset(LOCAL)] = self.original_pin
        fleet.save(self.root / "refresh.json", self.receipt)
        self.remote.reset_mock()
        self.remote.side_effect = lambda d, op, ticket=None: (
            self.original
            if d == LOCAL and op == "inventory"
            else self.answer(d, op, ticket)
        )
        self.enterContext(patch.object(os, "fchown"))
        self.reload = self.enterContext(patch.object(fleet, "reload_broker"))
        self.other = self.hold.parent / asset(self.new)

    def test_rollback_after_switch_failure_keeps_candidate_quarantined(self):
        self.interrupted()
        fleet.rollback("original", self.original_pin)
        self.reload.assert_called_once_with({LOCAL.email: LOCAL})
        self.assertEqual(read(self.current), LOCAL)
        self.assertFalse(self.hold.exists())
        self.assertEqual(read(self.candidate), self.new)
        self.assertTrue(self.other.is_file())
        self.assertFalse(self.job.exists())
        receipt = fleet.load(self.root / (self.other.read_text() + ".json"))
        self.assertEqual(receipt["phase"], "restored")
        self.assertEqual(receipt["rollback_review"], self.original_pin)
        self.assertEqual(
            [c.args[0] for c in self.remote.call_args_list if c.args[1] == "release"],
            [LOCAL],
        )
        with self.assertRaisesRegex(fleet.Refusal, "existing maintenance"):
            self.schedule()

    def test_restore_requires_matching_receipt_live_inventory_and_idle_guests(self):
        self.interrupted()
        with self.assertRaisesRegex(fleet.Refusal, "Review inventory"):
            fleet.rollback("original", self.expected)
        self.original["reboot"] = True
        with self.assertRaisesRegex(fleet.Refusal, "Guest changed"):
            fleet.rollback("original", self.original_pin)
        self.original["reboot"] = False
        self.busy = True
        with self.assertRaisesRegex(fleet.Refusal, "Original guest is busy"):
            fleet.rollback("original", self.original_pin)
        self.busy = False
        self.receipt["scanned"].pop(asset(LOCAL))
        fleet.save(self.root / "refresh.json", self.receipt)
        with self.assertRaisesRegex(fleet.Refusal, "fresh live scan"):
            fleet.rollback("original", self.original_pin)
        self.reload.assert_not_called()
        self.assertEqual(read(self.current), self.new)
        self.assertTrue(self.hold.is_file() and self.other.is_file())

    def test_rollback_retry_never_automatically_releases_guest(self):
        self.interrupted()
        self.reload.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            fleet.rollback("original", self.original_pin)
        self.assertEqual(read(self.current), LOCAL)
        self.assertEqual(fleet.load(self.job)["phase"], "rolling-back")
        self.remote.reset_mock()
        fleet.advance("tick")
        for action in ("cancel", "switch"):
            with self.assertRaisesRegex(fleet.Refusal, "Resume rollback"):
                fleet.advance(action)
        self.remote.assert_not_called()
        self.assertTrue(self.hold.is_file() and self.other.is_file())
        self.reload.side_effect = None
        fleet.rollback("original", self.original_pin)
        self.assertFalse(self.job.exists())

    def test_rollback_refuses_changed_backup_or_holds(self):
        self.interrupted()
        ticket = self.hold.read_text()
        self.other.write_text("broken")
        with self.assertRaisesRegex(fleet.Refusal, "holds"):
            fleet.rollback("original", self.original_pin)
        self.other.write_text(ticket)
        (self.root / (ticket + ".previous")).write_bytes(self.candidate.read_bytes())
        with self.assertRaisesRegex(fleet.Refusal, "previous assignment"):
            fleet.rollback("original", self.original_pin)
        self.remote.assert_not_called()
        self.reload.assert_not_called()

    def test_rollback_requires_review_of_an_unchanged_guest_after_reload(self):
        self.interrupted()
        self.reload.side_effect = lambda _: self.original.update(reboot=True)
        with self.assertRaisesRegex(fleet.Refusal, "Guest changed"):
            fleet.rollback("original", self.original_pin)
        self.assertFalse(
            any(c.args[1] == "release" for c in self.remote.call_args_list)
        )
        self.assertTrue(self.hold.is_file() and self.other.is_file())

    def test_changed_application_subject_is_not_a_replacement(self):
        original = ApplicationDesktop(
            **vars(LOCAL), application="Tools", owner="0" * 64
        )
        other = ApplicationDesktop(
            **vars(self.new), application="Tools", owner="1" * 64
        )
        with self.assertRaisesRegex(fleet.Refusal, "Assignment scope changed"):
            fleet.validate(original, other, {original.grant: original})

    def test_rollback_keeps_an_unrelated_desktop(self):
        write(self.root / "assignments" / "alt.json", CLOUD)
        self.interrupted()
        fleet.rollback("original", self.original_pin)
        self.reload.assert_called_once_with({LOCAL.email: LOCAL, CLOUD.email: CLOUD})
        self.assertFalse(any(c.args[0] == CLOUD for c in self.remote.call_args_list))
        self.assertEqual(read(self.root / "assignments" / "alt.json"), CLOUD)

    def test_rollback_refuses_roster_change_during_reload(self):
        self.interrupted()
        self.reload.side_effect = lambda _: (
            self.hold.parent / "roster.pending"
        ).touch()
        with self.assertRaisesRegex(fleet.Refusal, "Roster change"):
            fleet.rollback("original", self.original_pin)
        self.assertFalse(
            any(c.args[1] == "release" for c in self.remote.call_args_list)
        )
        self.assertTrue(self.hold.is_file() and self.other.is_file())

    def test_cancel_does_not_remove_another_maintenance_hold(self):
        self.schedule()
        fleet.advance("tick")
        self.hold.write_text("another")
        self.remote.reset_mock()
        with self.assertRaisesRegex(fleet.Refusal, "Cannot cancel"):
            fleet.advance("cancel")
        self.assertEqual(self.hold.read_text(), "another")
        self.remote.assert_not_called()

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
        self.report["findings"] = [
            {"fixed": None, "urgency": "unimportant", "known_exploited": False}
        ]
        fleet.save(self.path, self.report)
        with self.assertRaisesRegex(fleet.Refusal, "Review inventory again"):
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
