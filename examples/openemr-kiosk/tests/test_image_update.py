"""Reject unsafe source images, changed packages and uncertain update states."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import image_inventory

from proxmox import image_guest as guest
from proxmox import image_update as manager


class ImageSafety(unittest.TestCase):
    def test_inventory_drift_must_match_the_review(self):
        base = {
            name: "old"
            for name in (*image_inventory.PACKAGES, "other", "libbrotli1:arm64")
        }
        first = {"packages": base, "kernel": "same", "kernel_source": "same"}
        updates = dict.fromkeys(image_inventory.PACKAGES, "new")
        second = first | {"packages": base | updates}
        self.assertEqual(image_inventory.compare(second, first, None), sorted(updates))
        with self.assertRaises(RuntimeError):
            image_inventory.compare(second, first, "2")
        second["packages"]["libbrotli1:arm64"] = "2"
        self.assertEqual(len(image_inventory.compare(second, first, "2")), 4)
        for extra in (
            {"kernel": "different"},
            {"packages": second["packages"] | {"other": "new"}},
            {"packages": second["packages"] | {"extra": "new"}},
        ):
            with self.subTest(extra=extra), self.assertRaises(RuntimeError):
                image_inventory.compare(second | extra, first, "2")

    def test_source_requires_unassigned_lab_layout(self):
        source = {
            "template": 1,
            "agent": "enabled=1",
            "arch": "aarch64",
            "bios": "ovmf",
            "boot": "order=scsi0",
            "scsi0": "local:9500/base-9500-disk-1.qcow2,size=9G",
            "scsi2": "local:9500/vm-9500-cloudinit.qcow2,media=cdrom",
            "scsihw": "virtio-scsi-pci",
            "serial0": "socket",
            "net0": "virtio=lab",
            "ciupgrade": 0,
            "onboot": 0,
            "ipconfig0": "ip=dhcp",
        }
        manager.layout(source, "9500", "template", "9500")
        for change in (
            {"sshkeys": "k"},
            {"hostpci0": "x"},
            {"net1": "lab"},
            {"template": 0},
            {"scsi1": "extra"},
            {"ciupgrade": 1},
            {"lock": "backup"},
            {"scsi0": "local:9501/base-9501-disk-1.qcow2,size=9G"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                manager.layout(source | change, "9500", "template", "9500")

    def test_helper_requires_distinct_write_target_and_no_network(self):
        helper = {
            "agent": "enabled=1",
            "arch": "aarch64",
            "bios": "ovmf",
            "name": "dod-image-builder-501",
            "boot": "order=scsi0",
            "scsi0": "local:9500/base-9500-disk-1.qcow2/501/vm-501-disk-1.qcow2,size=9G",
            "scsi1": "local:501/vm-501-disk-2.qcow2,size=9G",
            "scsi2": "local:501/vm-501-cloudinit.qcow2,media=cdrom,size=4M",
            "scsi3": "local:iso/update.iso,media=cdrom,size=4096K",
            "scsihw": "virtio-scsi-pci",
            "serial0": "socket",
            "ciupgrade": 0,
            "onboot": 0,
        }
        manager.layout(helper, "501", "builder", "9500", attached=True)
        for change in (
            {"net0": "lab"},
            {"scsi1": helper["scsi0"]},
            {"boot": "order=scsi1"},
            {"scsi3": "local:501/other.qcow2"},
            {"name": "dod-501"},
            {"virtiofs0": "share"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                manager.layout(helper | change, "501", "builder", "9500", attached=True)

    def test_offline_checks_are_against_separate_approved_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            web = root / "chromium_3_arm64.deb"
            web.write_bytes(b"browser")
            data = {
                "after": "3",
                "hashes": {"chromium": guest.digest(web)},
                "arch": "arm64",
            }
            self.assertEqual(guest.archives(root, data), ["/run/media/" + web.name])
            other = root / "libbrotli1_2_arm64.deb"
            other.write_bytes(b"library")
            with self.assertRaises(ValueError):
                guest.archives(root, data)
            with patch.object(manager, "command") as cmd:
                manager.add_brotli(data, "1", "2", guest.digest(other))
                cmd.assert_called_once_with(
                    "dpkg", "--compare-versions", "1", "lt", "2"
                )
            self.assertEqual(len(guest.archives(root, data)), 2)
            other.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                guest.archives(root, data)
            web.unlink()
            web.symlink_to(other)
            with self.assertRaises(ValueError):
                guest.archives(root, data)

    def test_template_cannot_inherit_user_or_enrollment_state(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hook = root / "var/lib/cloud/scripts/per-instance/10-dod-kiosk"
            hook.parent.mkdir(parents=True)
            hook.write_bytes(b"hook")
            hook.chmod(0o755)
            digest = hashlib.sha256(b"hook").hexdigest()
            (root / "etc").mkdir()
            (root / "etc/machine-id").write_text("uninitialized\n")
            (root / "var/lib/dbus").mkdir()
            (root / "var/lib/dbus/machine-id").symlink_to("/etc/machine-id")
            guest.clean(root, digest)
            for inherited in (
                "etc/dod-kiosk/asset",
                "etc/ssh/ssh_host_rsa_key",
                "var/lib/netbird/key",
                "home/operator/.ssh/authorized_keys",
                "var/lib/cloud/instance/data",
            ):
                file = root / inherited
                file.parent.mkdir(exist_ok=True, parents=True)
                file.touch()
                with self.subTest(inherited=inherited), self.assertRaises(ValueError):
                    guest.clean(root, digest)
                file.unlink()
                file.parent.rmdir()
                guest.clean(root, digest)
            with self.assertRaises(ValueError):
                guest.clean(root, "0" * 64)
            (root / "etc/machine-id").write_text("a" * 32)
            with self.assertRaises(ValueError):
                guest.clean(root, digest)

    def test_read_only_failure_never_applies_or_converts(self):
        with (
            patch.object(manager, "fresh_clone", side_effect=["501", "502"]),
            patch.object(manager, "command") as command,
            patch.object(manager, "layout"),
            patch.object(manager, "config", return_value={"digest": "abc"}),
            patch.object(manager, "disk_check"),
            patch.object(manager, "move"),
            patch.object(manager, "ready", return_value=True),
            patch.object(manager, "attached"),
            patch.object(manager, "guest", side_effect=RuntimeError) as check,
            patch.object(manager, "finish") as finish,
            self.assertRaises(RuntimeError),
        ):
            manager.build("9500", "local:iso/update.iso", {}, "0" * 64)
        check.assert_called_once_with("501", {}, False)
        self.assertEqual(
            command.call_args_list[1].args,
            ("qm", "set", "501", "--boot", "order=scsi0"),
        )
        self.assertEqual(command.call_args_list[2].args, ("qm", "start", "501"))
        finish.assert_not_called()
