"""Verify the offline template transaction without invoking host package or boot tools."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import debian_image as builder

from proxmox import image_guest as guest


class BuildChecks(unittest.TestCase):
    def test_three_boot_evidence_cannot_hide_wrong_fallback_or_scan(self):
        inputs = dict.fromkeys(
            ("debian_report", "kernel_report", "plan", "provider"), "a" * 64
        )
        before = {"kernel": "6.12.9-cloud-arm64", "kernel_source": "1"}
        after = {
            "kernel": "6.12.10-cloud-arm64",
            "kernel_source": "2",
            "architecture": "arm64",
            "sources": [["linux", "1"], ["linux", "2"]],
            "packages": {
                "linux-image-cloud-arm64": "2",
                "linux-image-6.12.9-cloud-arm64": "1",
                "linux-image-6.12.10-cloud-arm64": "2",
            },
        }
        boots = []
        scans = []
        for label in builder.BOOTS:
            fallback = label == "fallback"
            snap = builder.rollback.expected_boot(before, after, fallback)
            boots.append(
                {
                    "kernel": snap["kernel"],
                    "kernel_source": snap["kernel_source"],
                    "packages": 3,
                    "provider": inputs["provider"],
                    "boot_files": ["f" * 64] * 5,
                    "stopped": True,
                }
            )
            scan = {
                "unmatched_sources": [],
                "findings": [{"fixed": "2", "source": "linux", "installed": "1"}],
                "fixable": 1,
            }
            scans.append(
                {
                    "snapshot": snap,
                    "scan": scan,
                    "inputs": {"date": "same"},
                    "fixable_by_role": {
                        "running": int(fallback),
                        "fallback": int(not fallback),
                        "other": 0,
                    },
                    "running_kernel": {"fixable": int(fallback)},
                }
            )
        records = [inputs, *boots, *scans]
        builder.verify_boots(records, before, after)
        for i, change in (
            (0, {"plan": "unknown"}),
            (1, {"stopped": False}),
            (2, {"kernel": after["kernel"]}),
            (3, {"boot_files": ["d" * 64] * 5}),
            (5, {"running_kernel": {"fixable": 0}}),
            (6, {"inputs": {"date": "later"}}),
        ):
            altered = records.copy()
            altered[i] = altered[i] | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                builder.verify_boots(altered, before, after)

    def test_media_rejects_extra_or_substituted_packages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "demo.deb"
            path.write_bytes(b"reviewed")
            data = {"debian": {"archives": {"demo.deb": builder.kernel.digest(path)}}}
            self.assertEqual(guest.archives(root, data), ["/run/media/demo.deb"])
            (root / "unlisted").touch()
            with self.assertRaisesRegex(ValueError, "media"):
                guest.archives(root, data)
            (root / "unlisted").unlink()
            path.write_bytes(b"different")
            with self.assertRaisesRegex(ValueError, "archive"):
                guest.archives(root, data)

    def test_receipt_is_private_pinned_and_not_linked(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "receipt"
            path.write_bytes(b'{"image":"200"}')
            path.chmod(0o600)
            pin = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(builder.read_receipt(path, pin), {"image": "200"})
            with self.assertRaisesRegex(ValueError, "changed"):
                builder.read_receipt(path, "0" * 64)
            path.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                builder.read_receipt(path, pin)
            path.chmod(0o600)
            (path.parent / "alias").hardlink_to(path)
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                builder.read_receipt(path, pin)

    def test_reserve_is_in_addition_to_build_space(self):
        with (
            patch.object(
                builder.shutil,
                "disk_usage",
                return_value=SimpleNamespace(free=100 * builder.MIB - 1),
            ),
            self.assertRaisesRegex(ValueError, "reserve"),
        ):
            builder.space(80, 20)

    def test_refuse_retargeting_or_concurrent_use(self):
        state = {"source": "110", "baseline": "h", "media": "local:iso/test.iso"}
        source = state | {"vm": "117"}
        receipt = state | {
            "image": "118",
            "helper": "119",
            "media_pin": "a",
            "boot_pin": "b",
            "builder_config": "c",
            "image_config": "d",
        }
        args = SimpleNamespace(media_pin="a", boot_pin="b", reserve_mib=100)
        with (
            patch.object(builder, "running", return_value={"119", "200"}) as running,
            patch.object(builder.images, "attached") as attached,
            patch.object(
                builder.images,
                "config",
                return_value={"digest": "c", "scsi3": state["media"]},
            ),
        ):
            for changed in (
                {"image": "110"},
                {"helper": "117"},
                {"media_pin": "changed"},
                {"boot_pin": "changed"},
            ):
                with (
                    self.subTest(changed=changed),
                    self.assertRaisesRegex(ValueError, "volumes"),
                ):
                    builder.check_attached(receipt | changed, source, args)
            with self.assertRaisesRegex(ValueError, "alone"):
                builder.check_attached(receipt, source, args)
            attached.assert_not_called()
            running.return_value = {"119"}
            with self.assertRaisesRegex(ValueError, "candidate"):
                builder.check_attached(receipt, source, args)

    def test_reject_one_stale_efi_copy_at_runtime(self):
        pin = "e" * 64
        with patch.object(
            builder.rollback.offline, "run", return_value=[pin] * 3
        ) as run:
            builder.rollback.verify_efi("120", pin)
            run.return_value = [pin, "a" * 64, pin]
            with self.assertRaisesRegex(ValueError, "EFI program"):
                builder.rollback.verify_efi("120", pin)


class OfflineInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("run", "usr/sbin"):
            (self.root / folder).mkdir(parents=True)
        self.policy = self.root / "usr/sbin/policy-rc.d"
        self.signed = self.file(
            "usr/lib/grub/arm64-efi-signed/grubaa64.efi.signed", b"old"
        )
        self.targets = [
            self.file("boot/efi/EFI/" + path + "/grubaa64.efi", b"old")
            for path in ("BOOT", "debian")
        ]
        for path in (
            "BOOT/BOOTAA64.EFI",
            "debian/shimaa64.efi",
            "BOOT/mmaa64.efi",
            "debian/mmaa64.efi",
        ):
            self.file("boot/efi/EFI/" + path)
        for path in (
            "usr/lib/shim/shimaa64.efi.signed",
            "usr/lib/shim/mmaa64.efi.signed",
            "usr/lib/grub/arm64-efi/normal.mod",
            "boot/grub/arm64-efi/normal.mod",
        ):
            self.file(path)
        self.file("boot/efi/EFI/debian/grub.cfg", b"search.fs_uuid fs")
        for abi in ("old", "new"):
            for prefix in ("boot/vmlinuz-", "boot/initrd.img-"):
                self.file(prefix + abi)
        old = (
            "linux /boot/vmlinuz-old root=PARTUUID=part\ninitrd /boot/initrd.img-old\n"
        )
        self.proposed = old.replace("old", "new") + old
        self.menu = self.file("boot/grub/grub.cfg", old.encode())
        self.data = {
            "apply": True,
            "hashes": {"demo": "pin"},
            "files": ["demo.deb"],
            "debian": {
                "kernels": ["old", "new"],
                "before": {"demo": "old"},
                "after": {"demo": "new"},
                "browser": "same",
                "uuid": "fs",
                "partuuid": "part",
                "efi": hashlib.sha256(b"new").hexdigest(),
            },
        }
        self.writes = []
        self.plan = Mock()
        self.source = "/dev/sdb15"
        self.extra = ""
        self.install_targets = self.targets

    def file(self, path, data=b"payload"):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest

    def output(self, cmd, *args):
        if cmd == "dpkg-query":
            return "installed\tdemo\t" + self.signed.read_text() + self.extra
        if cmd == "grub-probe":
            return "/dev/sdb1" if args[0] == "--target=device" else "fs"
        if cmd == "findmnt":
            return self.source if args[1] == "SOURCE" else "vfat"
        if cmd == "grub-script-check":
            return ""
        if cmd == "apt-get":
            self.assertIn("-s", args)
            return "Inst demo"
        if cmd == "grub-mkconfig":
            return self.proposed
        if cmd == "update-grub":
            self.writes.append(cmd)
            self.menu.write_text(self.proposed)
            return ""
        self.fail(cmd)

    def execute(self, cmd, **options):
        self.assertTrue(options["check"])
        self.assertIn("exit 101", self.policy.read_text())
        self.writes.append(cmd[0])
        if cmd[0] == "apt-get":
            self.plan.assert_called_once_with("Inst demo", self.data["hashes"])
            self.assertIn("--no-remove", cmd)
            self.signed.write_bytes(b"new")
        elif cmd[0] == "grub-install":
            for flag in (
                "--no-nvram",
                "--force-extra-removable",
                "--uefi-secure-boot",
                "--efi-directory=/boot/efi",
            ):
                self.assertIn(flag, cmd)
            for target in self.install_targets:
                target.write_bytes(self.signed.read_bytes())
        else:
            self.fail(cmd)

    def transaction(self):
        with (
            patch.object(guest.subprocess, "run", side_effect=self.execute),
            patch.object(
                guest, "Path", side_effect=lambda p: self.root / p.lstrip("/")
            ),
        ):
            guest.transaction(
                self.data,
                lambda browser: self.assertEqual(browser, "same"),
                self.plan,
                self.output,
            )

    def test_preflight_cannot_install(self):
        self.data["apply"] = False
        self.transaction()
        self.assertEqual(self.writes, [])
        self.plan.assert_called_once()

    def test_install_refreshes_both_loaders_and_menu_even_if_hooks_skip(self):
        self.transaction()
        self.assertEqual(self.writes, ["apt-get", "grub-install", "update-grub"])
        self.assertFalse(self.policy.exists())
        self.assertEqual(self.menu.read_text(), self.proposed)

    def test_stale_fallback_fails_and_restores_service_policy(self):
        self.install_targets = self.targets[1:]
        with self.assertRaisesRegex(ValueError, "differs.*BOOT"):
            self.transaction()
        self.assertFalse(self.policy.exists())

    def test_helper_partition_or_extra_package_blocks_all_writes(self):
        self.source = "/dev/sda15"
        with self.assertRaisesRegex(ValueError, "EFI partition"):
            self.transaction()
        self.source = "/dev/sdb15"
        self.extra = "\ninstalled\tunexpected\t1"
        with self.assertRaisesRegex(ValueError, "inventory"):
            self.transaction()
        self.assertEqual(self.writes, [])

    def test_menu_recovery_checks_payload_and_proposed_menu_without_reinstall(self):
        self.data["finish_menu"] = True
        self.signed.write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "GRUB differs"):
            self.transaction()
        for dest in self.targets:
            dest.write_bytes(b"new")
        proposed = self.proposed
        for bad in (
            "linux\ninitrd\n",
            proposed.replace("PARTUUID=part", "/dev/sda1"),
            self.menu.read_text(),
        ):
            self.proposed = bad
            with self.subTest(menu=bad), self.assertRaisesRegex(ValueError, "GRUB"):
                self.transaction()
        self.assertEqual(self.writes, [])
        self.proposed = proposed
        self.transaction()
        self.assertEqual(self.writes, ["update-grub"])
        with self.assertRaisesRegex(ValueError, "GRUB"):
            self.transaction()
        self.assertEqual(self.writes, ["update-grub"])
