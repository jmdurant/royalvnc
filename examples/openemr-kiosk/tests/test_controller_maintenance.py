"""Controller maintenance must preserve real assignments or stop before publication."""

import base64
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from netbird import rotate_store
from pilot import controller_maintenance as ops
from pilot import controller_restore as restore


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.site = replace(
            ops.move.deployment.load(ops.move.ROOT / "pilot/deployment.example.json"),
            assignment="https",
        )
        self.local = replace(
            self.site, controller="local-control", controller_transport="lima"
        )
        self.candidate = replace(
            self.local,
            zone="example.invalid",
            domain="testing.example.invalid",
            controller="spare",
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def database(self):
        db = self.enterContext(closing(sqlite3.connect(":memory:")))
        key = os.urandom(32)

        def encrypt(value):
            iv = os.urandom(12)
            return base64.b64encode(iv + AESGCM(key).encrypt(iv, value, None)).decode()

        db.execute("CREATE TABLE users(name,email)")
        db.execute("CREATE TABLE services(session_private_key)")
        db.execute(
            "INSERT INTO users VALUES(?,?)",
            (encrypt(b"staff"), encrypt(b"demo@example.invalid")),
        )
        db.execute("INSERT INTO users VALUES(NULL,'')")
        for _ in range(2):
            db.execute("INSERT INTO services VALUES(?)", (encrypt(b"fixture"),))
        db.commit()
        return db, key

    def test_uses_standard_authenticated_storage_and_preserves_empty_fields(self):
        db, key = self.database()
        new = os.urandom(32)
        with db:
            self.assertEqual(rotate_store.fields(db, key, new), 4)
        (name, email), empty = db.execute("SELECT name,email FROM users").fetchall()
        self.assertEqual(empty, (None, ""))
        for encoded, expected in ((name, b"staff"), (email, b"demo@example.invalid")):
            data = base64.b64decode(encoded)
            self.assertEqual(AESGCM(new).decrypt(data[:12], data[12:], None), expected)

    def test_only_published_application_allows_a_third_service(self):
        db, key = self.database()
        new = os.urandom(32)
        with self.assertRaises(ValueError), db:
            rotate_store.fields(db, key, new, published=True)
        with db:
            db.execute(
                "INSERT INTO services SELECT session_private_key FROM services LIMIT 1"
            )
        with self.assertRaises(ValueError), db:
            rotate_store.fields(db, key, new)
        with db:
            self.assertEqual(rotate_store.fields(db, key, new, published=True), 5)
        for (value,) in db.execute("SELECT session_private_key FROM services"):
            raw = base64.b64decode(value)
            self.assertEqual(AESGCM(new).decrypt(raw[:12], raw[12:], None), b"fixture")

    def test_invalid_field_aborts_entire_transaction(self):
        db, key = self.database()
        db.execute(
            "UPDATE services SET session_private_key=? WHERE rowid=2",
            (base64.b64encode(os.urandom(45)).decode(),),
        )
        db.commit()
        before = list(db.iterdump())
        with self.assertRaises(InvalidTag), db:
            rotate_store.fields(db, key, os.urandom(32))
        self.assertEqual(list(db.iterdump()), before)

    def test_unknown_schema_refused_before_creating_candidates(self):
        path = self.folder / "store.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE unknown(id)")
        with self.assertRaises(ValueError):
            rotate_store.rotate(self.folder, {})
        self.assertEqual(list(self.folder.iterdir()), [path])

    def test_offline_drill_requires_a_separate_synthetic_controller(self):
        with patch.object(restore.snapshot, "verify") as verify:
            for target in (
                self.local,
                self.site,
                replace(self.candidate, controller=self.local.controller),
                replace(self.candidate, manager="other"),
            ):
                with self.assertRaises(ValueError):
                    restore.run(self.site, self.local, target, self.folder)
            verify.assert_not_called()
        compile(restore.script(), "drill", "exec")
        self.assertIn("--network=none", restore.script())
        self.assertIn("--log-driver=none", restore.script())

    def test_check_does_not_hold_or_change_controller(self):
        with (
            patch.object(ops.move.workspace, "Workspace") as app,
            patch.object(ops, "hold") as hold,
            patch.object(ops, "server", return_value="preflight") as server,
            patch.object(ops.move, "verify"),
            patch.object(ops.move, "idle"),
        ):
            app.return_value.local = self.local
            ops.keys(self.site, self.local, False)
            hold.assert_not_called()
            self.assertEqual(server.call_args.args[-1], "key_change(params,False)")

    def test_must_rehearse_before_writing(self):
        with (
            patch.object(ops.move.workspace, "Workspace") as app,
            patch.object(ops, "hold") as hold,
            patch.object(ops, "server") as server,
            patch.object(restore, "run", side_effect=ValueError),
            self.assertRaises(ValueError),
        ):
            app.return_value.local = self.local
            try:
                ops.keys(self.site, self.local, True, self.candidate, self.folder)
            finally:
                server.assert_not_called()
                hold.assert_not_called()

    def test_offline_drill_uses_stdin_and_exact_image(self):
        self.assertIn("netbird-server:0.85.2@sha256:", restore.image())
        args = ops.settings(self.site)
        with patch.object(ops.move, "remote", return_value=b"checked") as remote:
            ops.server(None, self.site, "key_change(params,False)")
            self.assertIn(args["image"], remote.call_args.args[1])
            self.assertNotIn("BEGIN PRIVATE KEY", remote.call_args.args[1])
        with patch.object(ops.move, "remote") as remote:
            ops.hold(
                type(
                    "App", (), {"cfg": self.site, "manager_ssh": lambda self: ["ssh"]}
                )(),
                "test-ticket",
            )
            self.assertNotIn("test-ticket", remote.call_args.args[1])
            self.assertEqual(
                json.load(io.BytesIO(remote.call_args.kwargs["data"]))["ticket"],
                "test-ticket",
            )

    def test_pin_switch_never_skips_overlap_in_either_direction(self):
        from pilot import controller_pins as pins

        path = self.folder / "ca.crt"

        def cert(label):
            return f"-----BEGIN CERTIFICATE-----\n{label}\n-----END CERTIFICATE-----\n"

        data = {"old": cert("first"), "new": cert("second")}
        path.write_text(data["old"])
        path.chmod(0o600)
        original = Path.stat

        def stat(obj, **kwargs):
            row = list(original(obj, **kwargs))
            row[4] = 0
            return os.stat_result(row)

        with (
            patch.object(pins, "PIN", path),
            patch.object(Path, "stat", stat),
            patch.object(pins.subprocess, "run") as op,
        ):
            for step in ("new", "old"):
                with self.assertRaises(ValueError):
                    pins.update(dict(data, action=step), ["guests"])
                pins.update(dict(data, action="overlap"), ["guests"])
                self.assertEqual(path.read_text(), data["old"] + "\n" + data["new"])
                pins.update(dict(data, action=step), ["guests"])
                self.assertEqual(path.read_text(), data[step])
            self.assertEqual(op.call_count, 8)
            op.side_effect = [RuntimeError("failed"), None, None]
            with self.assertRaises(RuntimeError):
                pins.update(dict(data, action="overlap"), ["guests"])
            self.assertEqual(path.read_text(), data["old"])

    def test_recovery_checks_new_certificate_before_removing_overlap(self):
        from unittest.mock import MagicMock

        app = MagicMock(cfg=self.site)
        record = {"ticket": "0" * 32, "old": "old", "new": "new"}
        with (
            patch.object(ops, "peer_action") as action,
            patch.object(ops, "server"),
            patch.object(ops, "served", side_effect=ValueError),
            self.assertRaises(ValueError),
        ):
            try:
                ops.switch_trust(app, record, True)
            finally:
                action.assert_called_once_with(app, record, "overlap")
