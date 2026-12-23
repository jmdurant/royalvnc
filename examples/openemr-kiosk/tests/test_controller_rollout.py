"""Test controller file rollback and manager controls for the application switch."""

import itertools
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from netbird import controller_rollout as remote
from netbird import rollout_files as files
from pilot import controller_rollout as change


class RolloutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.old = {"cfg": b"old", "tls/key": b"original", "site/new": None}
        self.new = {"cfg": b"next", "tls/key": b"candidate", "site/new": b"certificate"}

    def test_partial_file_replacement_recovers_in_either_direction(self):
        for i, bits in enumerate(itertools.product((False, True), repeat=3)):
            partial = {
                key: (self.new if bit else self.old)[key]
                for key, bit in zip(self.old, bits, strict=True)
            }
            for j, (start, end) in enumerate(
                ((self.old, self.new), (self.new, self.old))
            ):
                dest = self.root / f"case-{i}-{j}"
                files.backup(dest, partial, b"review")
                files.install(dest, start, end)
                self.assertEqual(files.files(dest, end), end)
                files.install(dest, end, start)
                self.assertEqual(files.files(dest, start), start)
                self.assertTrue(
                    all(p.stat().st_mode & 0o077 == 0 for p in dest.rglob("*"))
                )
                with self.assertRaises(ValueError):
                    files.backup(dest, end, b"review")

    def test_drill_checks_installed_files_and_removal_of_new_listener(self):
        original = {**self.old, "clinical/clinic.caddy": None}
        proposed = {**self.new, "clinical/clinic.caddy": b"two private routes"}
        observed = []

        def check(copy, candidate):
            observed.append(candidate)
            self.assertEqual(
                files.files(copy, original), proposed if candidate else original
            )
            self.assertEqual((copy / "clinical/clinic.caddy").exists(), candidate)

        temp = tempfile.TemporaryDirectory
        with (
            patch.object(
                files.tempfile,
                "TemporaryDirectory",
                side_effect=lambda dir: temp(
                    dir=self.root if dir == "/dev/shm" else dir
                ),
            ),
            patch.object(files.subprocess, "check_output", return_value=b"tmpfs\n"),
            patch.object(Path, "read_text", return_value="header\n"),
        ):
            files.drill(original, proposed, inspect_copy=check)
            self.assertEqual(observed, [False, True, False])

            def change_input(copy, candidate):
                if candidate:
                    (copy / "clinical/clinic.caddy").write_bytes(b"unreviewed")

            with self.assertRaises(ValueError):
                files.drill(original, proposed, inspect_copy=change_input)
            self.assertFalse(list(self.root.iterdir()))
            with (
                patch.object(Path, "read_text", return_value="header\nactive\n"),
                self.assertRaises(ValueError),
            ):
                files.drill(original, proposed, inspect_copy=check)

    def test_no_writes_on_stale_or_linked_file(self):
        dest = self.root / "rollback"
        files.backup(dest, self.old, b"review")
        path = dest / "tls/key"
        path.write_bytes(b"unexpected")
        with self.assertRaises(ValueError):
            files.install(dest, self.old, self.new)
        self.assertEqual((dest / "cfg").read_bytes(), b"old")
        path.unlink()
        path.symlink_to(dest / "cfg")
        with self.assertRaises(ValueError):
            files.install(dest, self.old, self.new)

    def test_manifest_binds_every_byte_to_specific_plan_and_review(self):
        request = {k: k for k in ("revision", "review", "plan", "proxy")}
        original = files.manifest(request, self.old, self.new)
        for k in request:
            self.assertNotEqual(
                original, files.manifest({**request, k: "wrong"}, self.old, self.new)
            )
        for k in self.new:
            self.assertNotEqual(
                original, files.manifest(request, self.old, {**self.new, k: b"edit"})
            )

    def test_compose_environment_does_not_inherit_live_reader_settings(self):
        site = SimpleNamespace(controller_port=31234)
        with patch.dict(os.environ, {"PATH": "/bin"}, clear=True):
            clean = remote.compose_environment(site)
            os.environ["DOD_CONTROLLER_PORT"] = str(site.controller_port)
            self.assertEqual(remote.compose_environment(site), clean)
            self.assertEqual(os.environ["DOD_CONTROLLER_PORT"], "31234")
            for name in ("DOD_CONTROLLER_PORT", "DOD_CONTROLLER_IP", "COMPOSE_FILE"):
                with (
                    patch.dict(os.environ, {name: "override"}),
                    self.assertRaises(ValueError),
                ):
                    remote.compose_environment(site)

    def test_manager_must_confirm_review_before_switch(self):
        site = SimpleNamespace(settings=dict)
        pins = {"review": "a" * 64, "plan": "b" * 64, "proxy": "c" * 64, "count": 11}
        for outcome in ("candidate", "original"):
            with (
                patch.object(
                    change.mac, "profiles", return_value=(site, site, {}, {}, {})
                ),
                patch.object(change.mac, "local_app"),
                patch.object(change.mac, "verify_hold", side_effect=ValueError) as hold,
                patch.object(change, "controller", return_value=pins) as controller,
                patch.object(change.move, "recovery") as recovery,
                self.assertRaises(ValueError),
            ):
                change.run(site, "a" * 24, pins["review"], outcome)
            hold.assert_called_once()
            controller.assert_called_once()
            self.assertEqual(controller.call_args.args[1]["action"], "read")
            recovery.assert_not_called()

    def test_stale_approval_does_not_save_rollback(self):
        site = SimpleNamespace(settings=dict)
        with (
            patch.object(change.mac, "profiles", return_value=(site, site, {}, {}, {})),
            patch.object(change.mac, "local_app"),
            patch.object(change.application_route, "review", return_value="b" * 64),
            patch.object(change, "controller") as controller,
            self.assertRaises(ValueError),
        ):
            change.run(site, "a" * 24, "a" * 64, "prepare")
        controller.assert_not_called()
