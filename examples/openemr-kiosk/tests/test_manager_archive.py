"""Use real zstd and temporary local files. No manager or mounted volume needed."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pilot import manager_archive as archive


class ManagerArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp).resolve()
        self.disk = self.root / "disk"
        self.disk.write_bytes(b"independent disk" * 300000)
        self.disk.chmod(0o600)
        self.app = SimpleNamespace(
            machine=lambda: "Stopped",
            manager_disk=lambda: self.disk,
            ssh_config=self.root / "ssh.config",
            desk=self.root,
            cfg=SimpleNamespace(fingerprint=lambda: "test-profile"),
        )

    def test_exact_length_and_hash(self):
        for size in (1, 3):
            with self.assertRaises(ValueError):
                archive.digest(io.BytesIO(b"ab"), size)
        out = io.BytesIO()
        expected = hashlib.sha256(b"ab").hexdigest()
        self.assertEqual(archive.digest(io.BytesIO(b"ab"), 2, out), expected)
        self.assertEqual(out.getvalue(), b"ab")

    def test_refuse_open_or_running_manager(self):
        self.app.machine = Mock(return_value="Running")
        with self.assertRaises(ValueError):
            archive.offline(self.app, self.disk)
        self.app.machine.return_value = "Stopped"
        missing = subprocess.CompletedProcess([], 113, b"", b"Could not find service")
        busy = subprocess.CompletedProcess([], 0, b"1", b"")
        for result in [
            [busy],
            [missing, missing, busy],
            [missing, missing, subprocess.CompletedProcess([], 1, b"", b"error")],
        ]:
            with (
                patch.object(subprocess, "run", side_effect=result),
                self.assertRaises(ValueError),
            ):
                archive.offline(self.app, self.disk)

    def test_private_file(self):
        link = self.root / "another"
        link.symlink_to(self.disk)
        with self.assertRaises(ValueError):
            archive.file(link)
        self.disk.chmod(0o644)
        with self.assertRaises(ValueError):
            archive.file(self.disk)
        self.disk.chmod(0o600)
        os.link(self.disk, self.root / "copy")
        with self.assertRaises(ValueError):
            archive.file(self.disk)

    @unittest.skipUnless(shutil.which("zstd"), "requires zstd")
    def test_create_and_verify_stream(self):
        zstd = shutil.which("zstd")
        for name in archive.FILES:
            archive.write(self.root / name, name.encode())
        state = (1, 2, self.disk.stat().st_size, 0)
        self.enterContext(patch.object(archive, "offline", return_value=state))
        self.enterContext(patch.object(archive, "ROOT", self.root))
        self.enterContext(patch.object(archive, "run"))
        self.enterContext(
            patch.object(
                shutil,
                "disk_usage",
                return_value=SimpleNamespace(free=30 * archive.GIB),
            )
        )
        modes = []

        @contextmanager
        def directory(stage, *, readonly):
            modes.append(readonly)
            yield stage / "view"

        self.enterContext(patch.object(archive, "mounted", directory))
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        stage = archive.create(self.app, zstd)
        profile = self.app.cfg.fingerprint()
        archive.verify(stage, profile, zstd)
        self.assertEqual(modes, [False, True])
        self.assertEqual((stage / "recovery.key").stat().st_size, 64)
        with self.assertRaises(ValueError):
            archive.verify(stage, "another", zstd)
        view = stage / "view"
        receipt = stage / "manifest.json"
        meta = json.loads(receipt.read_text())
        self.assertEqual(
            meta["disk_sha256"], hashlib.sha256(self.disk.read_bytes()).hexdigest()
        )
        for path in (
            receipt,
            view / "manifest.json",
            view / "vz-efi",
            view / archive.STREAM,
        ):
            raw = path.read_bytes()
            path.write_bytes(raw + b"more")
            with self.assertRaises(ValueError):
                archive.verify(stage, profile, zstd)
            path.write_bytes(raw)
        meta["disk_sha256"] = "0" * 64
        for path in (receipt, view / "manifest.json"):
            path.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "Disk verification failed"):
            archive.verify(stage, profile, zstd)
