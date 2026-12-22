"""Verify a private controller snapshot independently of the installed pilot."""

import base64
import io
import json
import os
import sqlite3
import tarfile
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from pilot import controller_move as move
from pilot import controller_snapshot as snapshot
from pilot import deployment, snapshot_reader


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.site = replace(
            deployment.load(move.ROOT / "pilot/deployment.example.json"),
            assignment="https",
            domain="lab.example.org",
            zone="example.org",
            desktop="desk-a",
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.enterContext(patch.object(move, "BASE", self.base))
        self.root = self.base / "data"
        self.root.mkdir()
        for name in ("store.db", "access_logs.db", "events.db", "idp.db"):
            with closing(sqlite3.connect(self.root / name)) as db, db:
                db.execute("CREATE TABLE fixture(id INTEGER PRIMARY KEY)")
                if name == "idp.db":
                    db.executescript("""
                        CREATE TABLE connector(id,type);
                        INSERT INTO connector VALUES ('local','local'),('google-test','google');
                    """)
                if name == "store.db":
                    db.executescript("""
                        CREATE TABLE proxy_access_tokens(account_id,id,name,revoked,expires_at);
                        CREATE TABLE groups(id,account_id,name);
                        CREATE TABLE services(account_id,domain,proxy_cluster,enabled,terminated,auth);
                        CREATE TABLE users(id,account_id,role,is_service_user,blocked,pending_approval,auto_groups);
                    """)
                    db.execute(
                        "INSERT INTO proxy_access_tokens VALUES(1,'registration',?,0,NULL)",
                        (self.site.peer_prefix + "-proxy",),
                    )
                    for k, (host, group) in enumerate(
                        [
                            ("workspace", "DOD users"),
                            ("desktop", self.site.tester_group),
                        ],
                        1,
                    ):
                        auth = json.dumps(
                            {
                                "bearer_auth": {
                                    "enabled": True,
                                    "distribution_groups": [k],
                                }
                            }
                        )
                        db.execute("INSERT INTO groups VALUES(?,1,?)", (k, group))
                        db.execute(
                            "INSERT INTO services VALUES(1,?,?,1,0,?)",
                            (self.site.host(host), self.site.domain, auth),
                        )
                    uid = (
                        base64.urlsafe_b64encode(
                            b"\x0a\x09111222333\x12\x0bgoogle-test"
                        )
                        .decode()
                        .rstrip("=")
                    )
                    db.execute(
                        "INSERT INTO users VALUES(?,1,'user',0,0,0,'[1,2]')", (uid,)
                    )
        (self.root / "GeoLite2-City_20260101.mmdb").write_bytes(b"map")

    def inventory(self):
        return {
            p.name: (p.stat().st_ino, p.stat().st_size, p.stat().st_mtime_ns)
            for p in self.root.iterdir()
        }

    def export(self):
        out = io.BytesIO()
        with patch.object(snapshot_reader, "inventory", return_value=self.inventory()):
            snapshot_reader.export(self.root, out)
        return out.getvalue()

    def inputs(self):
        blob = io.BytesIO()
        with tarfile.open(fileobj=blob, mode="w") as tape:
            raw = b'{"id":"registration"}'
            info = tarfile.TarInfo(
                move.CONTROL + "/private/retained-proxy/credential.json"
            )
            info.size = len(raw)
            tape.addfile(info, io.BytesIO(raw))
        return {
            "credentials.tar": blob.getvalue(),
            "database.tar": self.export(),
            "code.tar": move.code_tar(),
        }

    def test_snapshots_read_back_without_contacting_a_live_controller(self):
        with (
            patch.object(move, "validate"),
            patch.object(move, "remote") as contact,
            patch.object(snapshot.time, "strftime", return_value="20261222T090001Z"),
        ):
            inputs = self.inputs()
            saved = snapshot.save(self.base, self.site, inputs)
            self.assertTrue(
                all((p.stat().st_mode & 0o777) == 0o600 for p in saved.iterdir())
            )
            snapshot.verify(saved, self.site)
            with self.assertRaises(ValueError):
                snapshot.save(self.base, self.site, inputs)
            with self.assertRaises(ValueError):
                snapshot.verify(saved, replace(self.site, desktop="desk-b"))
            (saved / "database.tar").write_bytes(b"damaged")
            with self.assertRaises(ValueError):
                snapshot.verify(saved, self.site)
            contact.assert_not_called()

    def test_same_employee_required_for_a_published_application(self):
        after = replace(
            self.site,
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
            additional_desktops=(
                deployment.Application("files", 376, "10.26.0.4", "Documents", "Team"),
            ),
        )
        member = after.profiles()[1]
        auth = {"bearer_auth": {"enabled": True, "distribution_groups": [3]}}
        with closing(sqlite3.connect(self.root / "store.db")) as db, db:
            db.execute("INSERT INTO groups VALUES(3,1,?)", (member.tester_group,))
            db.execute(
                "INSERT INTO services VALUES(1,?,?,1,0,?)",
                (member.host("desktop"), after.domain, json.dumps(auth)),
            )
            db.execute("UPDATE users SET auto_groups='[3,1,2]'")
        snapshot.check_assignment(after, "registration", self.export())
        with self.assertRaises(ValueError):
            snapshot.check_assignment(self.site, "registration", self.export())
        second = (
            base64.urlsafe_b64encode(b"\x0a\x09333222111\x12\x0bgoogle-test")
            .decode()
            .rstrip("=")
        )
        with closing(sqlite3.connect(self.root / "store.db")) as db, db:
            db.execute("UPDATE users SET auto_groups='[1,2]'")
            db.execute("INSERT INTO users VALUES(?,1,'user',0,0,0,'[1,3]')", (second,))
        with self.assertRaises(ValueError):
            snapshot.check_assignment(after, "registration", self.export())

    def test_denied_assignment_does_not_publish_backups(self):
        with closing(sqlite3.connect(self.root / "store.db")) as db, db:
            db.execute("UPDATE users SET blocked=1")
        with patch.object(move, "validate"), self.assertRaises(ValueError):
            snapshot.save(self.base, self.site, self.inputs())
        self.assertEqual(list(self.base.iterdir()), [self.root])

    def test_untrusted_registration_or_mixed_routes_are_rejected(self):
        with self.assertRaises(ValueError):
            snapshot.check_assignment(self.site, "other", self.export())
        with closing(sqlite3.connect(self.root / "store.db")) as db, db:
            db.execute("UPDATE services SET auth='{}'")
        with self.assertRaises(ValueError):
            snapshot.check_assignment(self.site, "registration", self.export())

    def test_refuse_database_with_a_different_journal_or_changing_files(self):
        with (
            patch.object(
                snapshot_reader, "inventory", side_effect=[self.inventory(), {}]
            ),
            self.assertRaises(ValueError),
        ):
            snapshot_reader.export(self.root, io.BytesIO())
        with closing(sqlite3.connect(self.root / "events.db")) as db:
            db.execute("PRAGMA journal_mode=WAL")
        with self.assertRaises((ValueError, sqlite3.OperationalError)):
            self.export()

    def test_reject_unexpected_volume_content_and_unprotected_archive(self):
        # Only the fixture ownership differs from the root-owned Linux volume.
        original = Path.lstat

        def fake_owner(path):
            row = list(original(path))
            row[4:6] = [0, 0]
            return os.stat_result(row)

        for p in self.root.iterdir():
            p.chmod(0o644)
        with patch.object(Path, "lstat", fake_owner):
            self.assertEqual(len(snapshot_reader.inventory(self.root)), 5)
            other = self.root / "store.db-wal"
            other.write_bytes(b"other")
            other.chmod(0o644)
            with self.assertRaises(ValueError):
                snapshot_reader.inventory(self.root)
        with self.assertRaises(ValueError):
            snapshot.read(other, 1024)
        other.unlink()
        other.symlink_to(self.root / "store.db")
        with self.assertRaises(ValueError):
            snapshot.read(other, 1024)

    def test_capture_requires_local_binding_and_idle_check(self):
        target = replace(
            self.site,
            controller_transport="lima",
            controller="retained-mac",
            ssh_user="ops",
        )
        with (
            patch.object(move.workspace, "Workspace") as app,
            patch.object(move, "verify") as verify,
            patch.object(snapshot, "read_volume") as read,
            patch.object(move, "remote") as remote,
        ):
            app.return_value.local = None
            with self.assertRaises(ValueError):
                snapshot.capture(self.site, target)
            verify.assert_not_called()
            remote.assert_not_called()
            app.return_value.local = target
            with (
                patch.object(move, "snapshot"),
                patch.object(move, "idle", side_effect=ValueError),
                self.assertRaises(ValueError),
            ):
                snapshot.capture(self.site, target)
            read.assert_not_called()
