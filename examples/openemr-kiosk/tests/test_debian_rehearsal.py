"""Check the Debian media review without needing APT or an installed hypervisor."""

import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import debian_rehearsal as deb


class DebianRehearsalTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.old = "6.12.9+deb13-cloud-arm64"
        self.new = "6.12.10+deb13-cloud-arm64"
        self.installed = {
            deb.kernel.META: "1",
            "linux-image-" + self.old: "1",
            "libdemo:arm64": "1",
            "example": "2",
        }
        self.release = {
            "version": "2",
            "abi": self.new,
            "hashes": {deb.kernel.META: "a" * 64, "linux-image-" + self.new: "b" * 64},
        }
        self.row = {
            "Package": "libdemo",
            "Architecture": "arm64",
            "Version": "2",
            "SHA256": "a" * 64,
            "Size": "1800",
        }

    def pick(self, rows):
        return deb.selection(
            self.installed, rows, self.release, lambda a, b: int(a) - int(b)
        )

    def test_only_existing_binaries_and_new_kernel(self):
        rows = [
            self.row | change
            for change in (
                {"Version": "1"},
                {"Package": "unused"},
                {"Package": "example", "Version": "1"},
                {"Architecture": "amd64"},
                {},
                {"Version": "3"},
                {"Package": "example", "Architecture": "all", "Version": "3"},
                {"Package": deb.kernel.META, "Version": "9"},
            )
        ]
        selected = self.pick(rows)
        self.assertEqual(selected, self.pick(reversed(rows)))
        self.assertEqual(
            set(selected), set(self.release["hashes"]) | {"example", "libdemo"}
        )
        self.assertEqual(selected["libdemo"]["binary"], "libdemo:arm64")
        self.assertEqual(selected["example"]["arch"], "all")
        self.assertEqual(selected["libdemo"]["to"], "3")
        self.assertEqual(selected[deb.kernel.META]["to"], "2")
        self.assertEqual(
            [k for k, v in selected.items() if v["from"] is None],
            ["linux-image-" + self.new],
        )

    def test_conflicting_archive_unsafe_filename_or_wrong_arch_stops(self):
        for change in (
            {"Architecture": "all"},
            {"Version": "../../3"},
            {"SHA256": "c" * 64},
            {"Size": "0"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.pick([self.row, self.row | change])
        self.installed["libdemo"] = "1"
        with self.assertRaises(ValueError):
            self.pick([self.row])

    def test_require_pinned_debian_stable_and_expiring_security(self):
        now = datetime(2026, 2, 6, tzinfo=UTC)
        data = b"package list"
        stable = (
            "Origin: Debian\nLabel: Debian\nSuite: stable\nCodename: trixie\n"
            "Date: Sun, 01 Feb 2026 00:00:00 UTC\nSHA256:\n "
            + hashlib.sha256(data).hexdigest()
            + " "
            + str(len(data))
            + " "
            + deb.kernel.INDEX
            + "\n"
        )
        deb.kernel.verify_index(stable, data, now, stable=True)
        for invalid in (
            stable.replace("Origin: Debian", "Origin: Proxmox"),
            stable.replace("stable", "testing"),
            stable.replace("trixie", "trixie-updates"),
            stable + "Valid-Until: Thu, 05 Feb 2026 00:00:00 UTC\n",
        ):
            with self.assertRaises(ValueError):
                deb.kernel.verify_index(invalid, data, now, stable=True)
        with self.assertRaises(ValueError):
            deb.kernel.verify_index(
                stable.replace("trixie", "trixie-security"), data, now
            )
        with self.assertRaises(ValueError):
            deb.kernel.verify_index(stable, data + b"!", now, stable=True)

    def test_archive_epoch_hash_and_no_extra_media(self):
        record = {
            "arch": "arm64",
            "to": "1:3+deb13u1",
            "sha256": hashlib.sha256(b"demo").hexdigest(),
        }
        row = {"libdemo": record}
        path = self.base / "libdemo_1%3a3+deb13u1_arm64.deb"
        path.write_bytes(b"demo")
        self.assertEqual(
            deb.verify_archives(self.base, row), {path.name: record["sha256"]}
        )
        other = self.base / "extra.deb"
        other.write_bytes(b"demo")
        self.assertTrue(deb.verify_archives(self.base, row, cache=True))
        with self.assertRaises(ValueError):
            deb.verify_archives(self.base, row)
        path.write_bytes(b"other")
        with self.assertRaises(ValueError):
            deb.verify_archives(self.base, row, cache=True)
        path.unlink()
        path.symlink_to(other)
        with self.assertRaises(ValueError):
            deb.verify_archives(self.base, row, cache=True)

    def test_fallback_requires_the_separate_clone_and_complete_signed_plan(self):
        updates = self.pick([self.row])
        review = {
            "vm": "301",
            "source": "300",
            "baseline": "1" * 64,
            "media": "local:iso/kernel-" + "1" * 16 + ".iso",
            "review": self.release,
        }
        guest = dict(review, vm="302", media="local:iso/kernel-" + "2" * 16 + ".iso")
        before = {"packages": self.installed, "kernel": self.old}
        after = {
            "packages": self.installed
            | {row["binary"]: row["to"] for row in updates.values()},
            "kernel": self.new,
            "kernel_source": "2",
            "reboot": False,
        }
        document = deb.manifest("1" * 64, "2" * 64, updates, "3" * 64)
        plan = json.loads(document)

        def check(target=guest, start=before, end=after, recorded=plan, override=None):
            entries = []
            for name, record in zip(
                deb.FALLBACK_FILES, (target, start, end, recorded), strict=True
            ):
                data = json.dumps(record).encode()
                path = self.base / name
                path.write_bytes(data)
                path.chmod(0o600)
                entries.append(hashlib.sha256(data).hexdigest() + "  " + name + "\n")
            digest = hashlib.sha256("".join(entries).encode()).hexdigest()
            return deb.fallback_inputs(
                self.base, override or digest, review, before, updates, document
            )

        with patch.object(deb, "verify_archives") as verify:
            self.assertEqual(check(), (guest, after))
            verify.assert_called_once_with(self.base / "archives", updates)
            verify.reset_mock()
            for change in (
                {"override": "0" * 64},
                {"target": guest | {"vm": review["vm"]}},
                {"target": guest | {"media": review["media"]}},
                {"target": guest | {"baseline": "f" * 64}},
                {"target": guest | {"vm": "other"}},
                {"start": before | {"packages": {}}},
                {"end": after | {"packages": self.installed}},
                {"recorded": plan | {"provider": "a" * 64}},
                {"recorded": plan | {"packages": {}}},
            ):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    check(**change)
            verify.assert_not_called()
        with self.assertRaisesRegex(ValueError, "archive"):
            check()

    def test_three_boot_scans_use_one_feed_and_attribute_the_running_kernel(self):
        current = {
            "kernel": self.new,
            "kernel_source": "2",
            "packages": {
                "linux-image-" + self.old: "1",
                "linux-image-" + self.new: "2",
            },
            "sources": [["linux", "1"], ["linux", "2"], ["demo", "1"]],
        }
        old = {"kernel": self.old, "kernel_source": "1"}
        snapshots = {"patched": current, "fallback": current | old, "restored": current}
        metadata = {"kev_version": "demo"}
        advisories = deb.kernel.advisories
        tracker = {
            source: {
                source + "-test": {
                    "releases": {
                        "trixie": {
                            "status": "resolved",
                            "fixed_version": "2",
                            "urgency": "medium",
                        }
                    }
                }
            }
            for source in ("linux", "demo")
        }
        scan = advisories.scan

        def compare(a, b):
            return int(a) - int(b)

        with (
            patch.object(
                advisories, "feeds", return_value=(tracker, {"linux-test"}, metadata)
            ) as feeds,
            patch.object(
                advisories, "scan", side_effect=lambda *a: scan(*a, compare=compare)
            ),
            patch("builtins.print"),
        ):
            deb.kernel.scan_snapshots(snapshots, old, self.base)
        feeds.assert_called_once_with()
        for label, snapshot in snapshots.items():
            report = json.loads((self.base / (label + "-scan.json")).read_text())
            running = int(label == "fallback")
            self.assertEqual(report["inputs"], metadata)
            self.assertEqual(report["snapshot"], snapshot)
            self.assertEqual(
                report["fixable_by_role"],
                {"running": running, "fallback": 1 - running, "other": 1},
            )
            self.assertEqual(report["running_kernel"]["known_exploited"], running)
            self.assertEqual(report["scan"]["known_exploited"], 1)

    def test_entire_guest_inventory_must_match(self):
        updates = self.pick([self.row])
        before = {"packages": self.installed, "kernel": self.old}
        packages = self.installed | {
            deb.kernel.META: "2",
            "linux-image-" + self.new: "2",
            "libdemo:arm64": "2",
        }
        after = {
            "packages": packages,
            "kernel": self.new,
            "kernel_source": "2",
            "reboot": False,
        }
        deb.check_delta(before, after, updates, self.release)
        for change in (
            {"kernel": self.old},
            {"reboot": True},
            {"kernel_source": "1"},
            {"packages": packages | {"extra": "1"}},
            {"packages": packages | {"libdemo:arm64": "1"}},
        ):
            with self.assertRaises(ValueError):
                deb.check_delta(before, after | change, updates, self.release)

    def test_simulation_stops_before_write_if_apt_adds_another_package(self):
        kernel = deb.kernel
        before = {"packages": self.installed, "kernel_source": "1", "kernel": self.old}
        updates = self.pick([self.row])
        rows = ["Inst " + p for p in updates]
        with (
            patch.object(kernel.offline, "wait_for_pair"),
            patch.object(kernel, "isolated"),
            patch.object(kernel.image_inventory, "collect", return_value=before),
            patch.object(kernel.images, "command"),
            patch.object(
                kernel.offline, "run", return_value=[*rows, "Inst extraneous"]
            ) as run,
        ):
            with self.assertRaisesRegex(ValueError, "APT transaction"):
                kernel.stage(
                    "390",
                    "355",
                    "iso",
                    dict.fromkeys(updates, "a" * 64),
                    self.release,
                    self.base,
                    expected=before,
                    updates=["libdemo"],
                )
            run.assert_called_once()
            self.assertIn("action=simulate", run.call_args.args[1])
            self.assertIn("count=3", run.call_args.args[1])
