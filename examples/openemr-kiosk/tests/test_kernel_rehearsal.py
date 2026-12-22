"""Kernel rehearsals must be isolated, reproducible and leave a bootable fallback."""

import hashlib
import subprocess
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

import kernel_rehearsal as kernel


class KernelRehearsalTests(unittest.TestCase):
    def setUp(self):
        self.version = "6.12.10-1"
        self.abi = "6.12.10+deb13-cloud-arm64"
        self.name = "linux-image-" + self.abi
        common = {
            "Architecture": "arm64",
            "Version": self.version,
            "Source": "linux-signed-arm64 (6.12.10+1)",
            "Size": "4000",
        }
        self.meta = {
            **common,
            "Package": kernel.META,
            "Depends": self.name + " (= " + self.version + ")",
            "SHA256": "1" * 64,
        }
        self.image = {
            **common,
            "Package": self.name,
            "Built-Using": "linux (= " + self.version + ")",
            "SHA256": "2" * 64,
        }
        self.review = kernel.package_set([self.meta, self.image], self.version)

    def test_stale_wrong_or_changed_security_index(self):
        raw = b"Package: example\n"
        reference = hashlib.sha256(raw).hexdigest()
        release = (
            "Origin: Debian\nCodename: trixie-security\n"
            "Date: Sun, 01 Feb 2026 00:00:00 UTC\n"
            "Valid-Until: Sun, 08 Feb 2026 00:00:00 UTC\n"
            f"SHA256:\n {reference} {len(raw)} main/binary-arm64/Packages\n"
        )
        now = datetime(2026, 2, 2, tzinfo=UTC)
        kernel.verify_index(release, raw, now)
        for header, data, when in (
            (release, raw + b"!", now),
            (release, raw, datetime(2026, 2, 8, tzinfo=UTC)),
            (release, raw, datetime(2026, 1, 31, tzinfo=UTC)),
            (release.replace("trixie-security", "testing"), raw, now),
            (release.replace("arm64", "amd64"), raw, now),
            (release.replace("Origin: Debian", "Origin: Testing"), raw, now),
        ):
            with self.assertRaises(ValueError):
                kernel.verify_index(header, data, when)

    def test_exact_architecture_dependency_and_build(self):
        self.assertEqual(self.review["abi"], self.abi)
        self.assertEqual(set(self.review["hashes"]), {kernel.META, self.name})
        for change in (
            {"Architecture": "amd64"},
            {"Source": "linux (6.12.10-1)"},
            {"Built-Using": "linux (= 6.12.9-1)"},
            {"Version": "6.12.10-2"},
            {"Package": self.name + "-dbg"},
            {"SHA256": "123"},
            {"Size": "0"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                kernel.package_set([self.meta, self.image | change], self.version)
        for rows in (
            [self.meta],
            [self.meta, self.image, self.image],
            [self.meta | {"Depends": self.meta["Depends"] + " | other"}, self.image],
        ):
            with self.assertRaises(ValueError):
                kernel.package_set(rows, self.version)

    def test_reboot_and_unchanged_fallback_are_both_required(self):
        previous = "6.12.9+deb13-cloud-arm64"
        packages = {
            "linux-image-" + previous: "6.12.9-1",
            kernel.META: "6.12.9-1",
            "chromium": "9",
        }
        before = {"packages": packages, "kernel": previous, "kernel_source": "6.12.9-1"}
        new = packages | {kernel.META: self.version, self.name: self.version}
        after = {"packages": new, "kernel": self.abi, "kernel_source": self.version}
        kernel.expected_delta(before, after, self.review)
        for change in (
            {
                "packages": {
                    k: v for k, v in new.items() if k != "linux-image-" + previous
                }
            },
            {"packages": new | {"chromium": "10"}},
            {"kernel": previous},
            {"kernel_source": "6.12.9-1"},
            {"packages": new | {"unexpected": "1"}},
        ):
            with self.assertRaises(ValueError):
                kernel.expected_delta(before, after | change, self.review)

    def test_installed_fallback_never_masks_other_fixes(self):
        old = {"kernel_source": "1", "kernel": "old"}
        current = {
            "kernel_source": "2",
            "packages": {"linux-image-old": "1"},
            "sources": [["linux", "1"], ["linux", "2"], ["other", "1"]],
        }
        scan = {
            "findings": [
                {"source": source, "installed": version, "fixed": "3"}
                for source, version in current["sources"]
            ]
            + [{"source": "linux", "installed": "1", "fixed": None}],
            "fixable": 3,
            "unmatched_sources": [],
        }
        self.assertEqual(
            kernel.fixable_counts(current, scan, old),
            {"running": 1, "fallback": 1, "other": 1},
        )
        for prior, packages in [
            (old, {}),
            (old | {"kernel_source": "2"}, current["packages"]),
        ]:
            self.assertEqual(
                kernel.fixable_counts(current | {"packages": packages}, scan, prior),
                {"running": 1, "fallback": 0, "other": 2},
            )
        for change in ({"fixable": 2}, {"unmatched_sources": ["linux"]}):
            with self.assertRaises(ValueError):
                kernel.fixable_counts(current, scan | change, old)

    def test_disk_and_network_isolation_for_pending_and_current_config(self):
        media = "local:iso/kernel-test.iso"
        cfg = {
            "scsi0": "local:500/base-500-disk-1.qcow2/540/vm-540-disk-1.qcow2,size=9G",
            "scsi2": "local:540/vm-540-cloudinit.qcow2,media=cdrom,size=4M",
            "scsi3": media + ",media=cdrom,size=3434K",
            "efidisk0": "local:500/base-500-disk-0.qcow2/540/vm-540-disk-0.qcow2,efitype=4m,pre-enrolled-keys=0,size=64M",
            "boot": "order=scsi0",
            "ciupgrade": 0,
            "agent": "enabled=1",
            "onboot": 0,
            "arch": "aarch64",
            "bios": "ovmf",
            "memory": "1280",
            "cores": 1,
            "serial0": "socket",
            "name": "dod-pair-540",
        }

        def verify():
            kernel.isolated("540", "500", media, "stopped")

        with (
            patch.object(kernel.offline, "verify"),
            patch.object(kernel.images, "config") as config,
        ):
            config.side_effect = [cfg, cfg | {"memory": 1280}]
            verify()
            for changed in (
                {"scsi1": "unexpected"},
                {"net0": "test"},
                {"ipconfig1": "dhcp"},
                {"memory": "4096"},
                {"scsi3": "local:iso/other.iso,media=cdrom"},
                {"scsi0": cfg["scsi0"].replace("500", "501")},
                {"sshkeys": "k"},
                {"hostpci0": "host"},
                {"onboot": 1},
                {"serial0": "/dev/tty0"},
                {"name": "different"},
                {"boot": "order=scsi3"},
            ):
                for pending in (True, False):
                    config.side_effect = (
                        [cfg | changed, cfg] if pending else [cfg, cfg | changed]
                    )
                    with (
                        self.subTest(changed=changed, pending=pending),
                        self.assertRaises(ValueError),
                    ):
                        verify()

    def test_offline_script_syntax(self):
        subprocess.run(
            ["bash", "-n"],
            input=kernel.offline.CHECK + kernel.GUEST,
            text=True,
            check=True,
        )
