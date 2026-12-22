"""Check the Debian media review without needing APT or an installed hypervisor."""

import hashlib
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
