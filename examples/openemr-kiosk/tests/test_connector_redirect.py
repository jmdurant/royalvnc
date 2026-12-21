"""Verify the single-connector NetBird migration on an isolated SQLite database."""

import json
import sqlite3
import unittest
from unittest.mock import patch

from netbird import connector_redirect as migration
from netbird import pilot


class ConnectorMigrationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute(
            "create table connector (id text,type text,config blob, name text)"
        )
        self.client = {
            "clientID": "fixture",
            "clientSecret": "mock",
            "redirectURI": migration.LOCAL,
        }
        self.db.execute(
            "insert into connector values('google-abc','google',?,'Workspace')",
            (json.dumps(self.client).encode(),),
        )
        self.db.execute("insert into connector values('local','local',X'42','Local')")
        self.db.commit()

    def rows(self):
        return self.db.execute("select * from connector order by id").fetchall()

    def test_reversible_and_idempotent(self):
        original = self.rows()
        self.assertTrue(
            migration.update(self.db, "google-abc", "fixture", migration.DEMO)
        )
        self.assertFalse(
            migration.update(self.db, "google-abc", "fixture", migration.DEMO)
        )
        self.assertEqual(
            json.loads(self.rows()[0][2]),
            dict(self.client, redirectURI=pilot.DEMO_CALLBACK),
        )
        self.assertEqual(self.rows()[1], original[1])
        self.assertTrue(
            migration.update(self.db, "google-abc", "fixture", migration.LOCAL)
        )
        self.assertEqual(self.rows(), original)

    def test_reject_wrong_connector_client_target_and_ambiguity(self):
        original = self.rows()
        for values in (
            ("google-other", "fixture", migration.DEMO),
            ("google-abc", "other", migration.DEMO),
            ("google-abc", "fixture", "https://example.invalid/oauth2/callback"),
        ):
            with self.assertRaises(ValueError):
                migration.update(self.db, *values)
            self.assertEqual(original, self.rows())
        self.db.execute(
            "insert into connector select * from connector where type='google'"
        )
        self.db.commit()
        with self.assertRaises(ValueError):
            migration.update(self.db, "google-abc", "fixture", migration.DEMO)

    def test_private_signal_address_cannot_follow_browser_issuer(self):
        server = {
            "auth": {"issuer": pilot.DEMO_ORIGIN + "/oauth2"},
            "exposedAddress": pilot.ORIGIN,
        }
        with patch.object(pilot, "check_private", return_value={"server": server}):
            self.assertEqual(pilot.configured_origin(), pilot.DEMO_ORIGIN)
            server["exposedAddress"] = pilot.DEMO_ORIGIN
            with self.assertRaises(ValueError):
                pilot.configured_origin()
