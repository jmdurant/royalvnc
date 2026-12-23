"""Exercise the package review boundary without changing an installed package."""

import base64
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from pilot import browser_update as update


def digest(data):
    return hashlib.sha256(data).hexdigest()


class BrowserReviewTests(unittest.TestCase):
    def test_package_manifest_accepts_only_complete_reviewed_sets(self):
        lines = [
            digest(name.encode()) + "  " + stage + "/" + name + ".deb\n"
            for stage in ("before", "after")
            for name in ("chromium", "chromium-common", "chromium-sandbox")
        ]
        good = "".join(lines).encode()
        self.assertEqual(len(update.inventory(good, digest(good))), 6)
        for data in (
            good.replace(b"before/", b"../"),
            good.replace(b"chromium.deb", b"unknown.deb"),
            good.replace(b"chromium-common", b"chromium"),
            good + lines[0].encode(),
            "".join(lines[1:]).encode(),
            good[1:],
        ):
            with self.assertRaises(ValueError):
                update.inventory(data, digest(data))
        with self.assertRaises(ValueError):
            update.inventory(good, digest(b"stale"))

    def test_only_reviewed_package_operations(self):
        rows = ["Inst " + name + " [old] (new)" for name in update.PACKAGES]
        update.plan("\n".join(rows))
        reviewed = [*rows, "Inst libbrotli1 [old] (new)"]
        update.plan("\n".join(reviewed), [*update.PACKAGES, "libbrotli1"])
        with self.assertRaises(ValueError):
            update.plan("\n".join(reviewed))
        with self.assertRaises(ValueError):
            update.plan("\n".join(rows), [*update.PACKAGES, "libbrotli1"])
        for changed in (
            rows[1:],
            rows + ["Remv app"],
            rows + ["Purg app"],
            rows + ["Inst dependency"],
            rows + rows,
        ):
            with self.assertRaises(ValueError):
                update.plan("\n".join(changed))

    def test_reject_partial_install_or_wrong_executable(self):
        version = "1.2.3-1"
        states = ["", *(["installed " + version] * 3), "Chromium 1.2.3 test"]
        with patch.object(update, "output", side_effect=states):
            update.confirm(version)
        for index, bad in enumerate(
            (
                "unfinished",
                "unpacked " + version,
                "installed 1",
                "installed 2",
                "Chromium 1.2.30 test",
            )
        ):
            with (
                self.subTest(index=index),
                patch.object(update, "output", side_effect=states[:index] + [bad]),
                self.assertRaises(ValueError),
            ):
                update.confirm(version)


class ApplicationReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.key = self.root / "separate operator key"
        self.key.touch(mode=0o600)
        self.app = Mock()
        self.app.cfg.node = "manager"
        self.app.manager_ssh.return_value = ["ssh", "-F", "trusted config"]
        self.member = SimpleNamespace(
            application="Reports", desktop="reports", guest_ip="10.26.0.4", vmid=3417
        )
        self.app.cfg.profiles.return_value = (Mock(), self.member)
        raw = b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + bytes(range(32))
        self.public = "ssh-ed25519 " + base64.b64encode(raw).decode()
        self.pin = "SHA256:" + base64.b64encode(
            hashlib.sha256(raw).digest()
        ).decode().rstrip("=")

    def test_only_pinned_single_ed25519_key(self):
        self.assertEqual(
            update.checked_key(self.public + " guest", self.pin), self.public
        )
        for public, pin in [
            (self.public, "SHA256:" + "a" * 43),
            (self.public.replace("ed25519", "rsa"), self.pin),
            (self.public + "\n" + self.public, self.pin),
            ("ssh-ed25519 AA==", self.pin),
        ]:
            with self.assertRaises(ValueError):
                update.checked_key(public, pin)

    def test_private_key_stays_on_operator_machine(self):
        def command(user="operator"):
            return update.application_command(
                self.app, self.member, self.key, user, self.root / "known", "guest code"
            )

        cmd = command()
        (proxy,) = [arg for arg in cmd if arg.startswith("ProxyCommand=")]
        self.assertIn("dodvm3417", proxy)
        self.assertIn("TCP4:10.26.0.4:22,", proxy)
        self.assertNotIn(str(self.key), proxy)
        self.assertIn("IdentityAgent=none", cmd)
        self.assertIn("StrictHostKeyChecking=yes", cmd)
        self.assertIn("HostKeyAlias=reports", cmd)
        self.assertEqual(cmd[-2], "operator@10.26.0.4")
        with self.assertRaises(ValueError):
            command("-F")
        self.key.chmod(0o644)
        with self.assertRaises(ValueError):
            command()
        self.key.chmod(0o600)
        self.app.cfg.profiles.return_value = (self.member,)
        with self.assertRaises(ValueError):
            command()

    def test_manager_rejects_unpinned_application_and_misdirected_pin(self):
        for app, pin in (("Reports", None), ("", self.pin)):
            with (
                patch.object(
                    update,
                    "assigned_guest",
                    return_value=(SimpleNamespace(application=app), None, None),
                ),
                self.assertRaisesRegex(ValueError, "verification method"),
            ):
                update.manager_run({"guest_fingerprint": pin}, "")

    def test_transfer_acknowledged_only_after_guest_completes(self):
        files = [
            stage + "/" + pkg + ".deb"
            for stage in update.STAGES
            for pkg in update.PACKAGES
        ]
        manifest = "".join(digest(b"a") + "  " + name + "\n" for name in files)
        request = dict(
            guest_fingerprint=self.pin,
            site="right",
            fingerprint=digest(manifest.encode()),
        )
        data = dict(request, manifest=manifest, sizes=dict.fromkeys(files, 1))
        for case in ("site", "pin", "truncated", "guest", "success"):
            manager, guest = MagicMock(), MagicMock()
            parent = manager.__enter__.return_value
            child = guest.__enter__.return_value
            parent.wait.return_value = 0
            child.wait.return_value = int(case == "guest")
            changed = {**data, "site": "wrong"} if case == "site" else data
            public = self.public if case != "pin" else "ssh-ed25519 AA=="
            header = json.dumps([public, "guest code", changed]).encode() + b"\n"
            parent.stdout = io.BytesIO(
                header + b"a" * (5 if case == "truncated" else 6)
            )
            with (
                self.subTest(case=case),
                patch.object(
                    update.subprocess, "Popen", side_effect=[manager, guest]
                ) as popen,
            ):
                args = (
                    self.app,
                    self.member,
                    self.key,
                    "operator",
                    ["manager"],
                    request,
                    "common",
                )
                if case == "success":
                    update.relay(*args)
                    parent.stdin.write.assert_called_with(b"done\n")
                else:
                    with self.assertRaises(ValueError):
                        update.relay(*args)
                    self.assertEqual(parent.stdin.write.call_count, 1)
                self.assertEqual(popen.call_count, 1 if case in ("site", "pin") else 2)
                self.assertNotIn(
                    str(self.key).encode(), parent.stdin.write.call_args_list[0].args[0]
                )
