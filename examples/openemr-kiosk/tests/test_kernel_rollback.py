"""Exercise the fail-closed one-boot fallback workflow without touching GRUB."""

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import kernel_rollback as rollback


class KernelRollbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(self.temp).resolve()
        self.old = "6.12.9+deb13-cloud-arm64"
        self.new = "6.12.10+deb13-cloud-arm64"
        self.uuid = "01234567-0123-0123-0123-0123456789ab"
        self.group = "gnulinux-advanced-" + self.uuid
        self.child = f"gnulinux-{self.old}-advanced-{self.uuid}"
        self.lines = [
            'set default="${next_entry}"',
            "set next_entry=",
            "save_env next_entry",
            'set default="0"',
            f"menuentry 'gnulinux-simple-{self.uuid}'",
            f"linux /boot/vmlinuz-{self.new}",
            f"initrd /boot/initrd.img-{self.new}",
            f"submenu '{self.group}'",
            f"menuentry '{self.child}'",
            f"linux /boot/vmlinuz-{self.old}",
            f"initrd /boot/initrd.img-{self.old}",
        ]
        self.review = {
            "vm": "311",
            "source": "306",
            "baseline": "2" * 64,
            "media": "local:iso/kernel-" + "a" * 16 + ".iso",
            "review": {"abi": self.new, "version": "6.12.10-1"},
        }
        pkgs = {
            "linux-image-" + self.old: "6.12.9-1",
            rollback.kernel.META: "6.12.9-1",
            "chromium": "100",
        }
        self.before = {
            "kernel": self.old,
            "kernel_source": "6.12.9-1",
            "packages": pkgs,
        }
        self.after = {
            "kernel": self.new,
            "kernel_source": "6.12.10-1",
            "packages": pkgs
            | {
                "linux-image-" + self.new: "6.12.10-1",
                rollback.kernel.META: "6.12.10-1",
            },
        }

    def test_private_review_bound_to_three_exact_records(self):
        rows = (self.review, self.before, self.after)
        manifest = []
        for name, record in zip(rollback.FILES, rows, strict=True):
            path = self.folder / name
            path.write_text(json.dumps(record))
            path.chmod(0o600)
            manifest.append(
                hashlib.sha256(path.read_bytes()).hexdigest() + "  " + name + "\n"
            )
        digest = hashlib.sha256("".join(manifest).encode()).hexdigest()
        self.assertEqual(rollback.read_review(self.folder, digest), rows)
        changed = self.folder / "before.json"
        changed.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "Untrusted"):
            rollback.read_review(self.folder, digest)
        changed.chmod(0o600)
        changed.write_text(json.dumps(self.after))
        with self.assertRaisesRegex(ValueError, "digest"):
            rollback.read_review(self.folder, digest)
        changed.unlink()
        changed.symlink_to(self.folder / "after.json")
        with self.assertRaisesRegex(ValueError, "Untrusted"):
            rollback.read_review(self.folder, digest)

    def test_grub_normal_entry_not_rescue_or_numeric_position(self):
        expected = self.group + ">" + self.child
        self.assertEqual(rollback.menu_entry(self.lines, self.new, self.old), expected)
        for index, value in [
            (0, "set default=0"),
            (2, "save_env saved_entry"),
            (3, 'set default="1"'),
            (5, "linux /boot/vmlinuz-" + self.old),
            (7, "submenu 'other'"),
            (8, self.lines[8].replace("advanced", "recovery")),
            (9, self.lines[5]),
            (10, self.lines[6]),
        ]:
            data = self.lines.copy()
            data[index] = value
            with self.subTest(change=index), self.assertRaises(ValueError):
                rollback.menu_entry(data, self.new, self.old)
        for data in (
            [],
            self.lines[:-1],
            self.lines + self.lines[8:],
            self.lines + ["set default=1"],
        ):
            with self.assertRaises(ValueError):
                rollback.menu_entry(data, self.new, self.old)
        with patch.object(rollback.offline, "run") as run:
            for value in ("0>2", expected + ";true", self.child):
                with self.assertRaises(ValueError):
                    rollback.select_once("311", "a" * 64, value)
            run.assert_not_called()
            rollback.select_once("311", "a" * 64, expected)
            script = run.call_args.args[1]
            self.assertIn('grub-reboot "$entry"', script)
            self.assertNotIn("grub-set-default", script)
            for fragment in (script, rollback.MENU):
                subprocess.run(
                    ["bash", "-n"],
                    input=rollback.offline.CHECK + fragment,
                    text=True,
                    check=True,
                )

    def test_browser_probe_failure_still_revokes(self):
        with (
            patch.object(rollback.kernel, "digest", return_value="a" * 64),
            patch.object(rollback.offline, "run", return_value=["b" * 64] * 3) as run,
            patch.object(rollback.offline, "stage_provider"),
            patch.object(
                rollback.offline, "measure", side_effect=RuntimeError("failed")
            ),
        ):
            with self.assertRaises(RuntimeError):
                rollback.desktop("311", "patched", "a" * 64)
            run.assert_called_with("311", rollback.offline.CLEANUP)

    def exercise(self, *, drift=None):
        after = self.after
        previous = after | {
            "kernel": self.old,
            "kernel_source": self.before["kernel_source"],
        }
        self.assertEqual(rollback.expected_boot(self.before, after, True), previous)
        inventory = [after, after, previous, previous, after, after]
        boots = [(str(i), ("a" * 64,) * 5, "entry") for i in (1, 1, 2, 2, 3, 3)]
        desktops = [
            ("machine", ("token" + str(i), "session" + str(i))) for i in range(3)
        ]
        if drift == "persistent":
            inventory[4] = previous
        if drift == "wrong-package":
            inventory[2] = self.before
        if drift == "same-boot":
            boots[2] = boots[0]
        if drift == "config":
            boots[2] = ("2", ("b" * 64,) * 5, "entry")
        if drift == "reused":
            desktops[1] = desktops[0]
        if drift == "machine":
            desktops[2] = ("different", desktops[2][1])
        for obj, name in [
            (rollback.kernel, "idle_manager"),
            (rollback.kernel, "isolated"),
            (rollback.images, "command"),
            (rollback.offline, "wait_for_pair"),
        ]:
            self.enterContext(patch.object(obj, name))
        self.enterContext(
            patch.object(rollback.shutil, "disk_usage")
        ).return_value.free = 11 * 2**30
        self.enterContext(
            patch.object(Path, "read_text", return_value="MemAvailable: 4000000 kB")
        )
        self.enterContext(
            patch.object(
                rollback.kernel.image_inventory, "collect", side_effect=inventory
            )
        )
        self.enterContext(patch.object(rollback, "boot_state", side_effect=boots))
        self.enterContext(
            patch.object(rollback.offline, "check_browser", return_value="key")
        )
        self.enterContext(patch.object(rollback, "desktop", side_effect=desktops))
        select = self.enterContext(patch.object(rollback, "select_once"))
        stop = self.enterContext(patch.object(rollback.kernel, "stop_clone"))
        source = self.enterContext(patch.object(rollback, "check_source"))
        run = Path(self.enterContext(tempfile.TemporaryDirectory()))
        observed = rollback.rehearse(
            self.review, self.before, self.after, "b" * 64, run
        )
        self.assertEqual(
            observed, {"patched": after, "fallback": previous, "restored": after}
        )
        select.assert_called_once_with("311", "a" * 64, "entry")
        self.assertEqual(stop.call_count, 3)
        source.assert_called_once_with(self.review)
        self.assertEqual(
            {p.name for p in run.iterdir()},
            {"patched.json", "fallback.json", "restored.json"},
        )

    def test_three_distinct_boots_one_override_and_retained_evidence(self):
        self.exercise()

    def test_refuses_stale_boot_state_or_changed_guest(self):
        for problem in (
            "persistent",
            "wrong-package",
            "same-boot",
            "config",
            "reused",
            "machine",
        ):
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                self.exercise(drift=problem)
