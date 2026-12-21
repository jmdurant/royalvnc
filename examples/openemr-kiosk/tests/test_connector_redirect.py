"""Verify the single-connector NetBird migration on an isolated SQLite database."""

import json
import sqlite3
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

from netbird import connector_redirect as migration
from netbird import pilot
from pilot import deployment


class ConnectorMigrationTests(unittest.TestCase):
    def setUp(self):
        cfg = deployment.load(
            Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
        )
        self.enterContext(patch.object(pilot, "profile", return_value=cfg))
        self.update = partial(
            migration.update,
            demo=pilot.demo_callback(),
            local=pilot.local_issuer() + "/callback",
        )
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute(
            "create table connector (id text,type text,config blob, name text)"
        )
        self.client = {
            "clientID": "fixture",
            "clientSecret": "mock",
            "redirectURI": pilot.local_issuer() + "/callback",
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
            self.update(self.db, "google-abc", "fixture", pilot.demo_callback())
        )
        self.assertFalse(
            self.update(self.db, "google-abc", "fixture", pilot.demo_callback())
        )
        self.assertEqual(
            json.loads(self.rows()[0][2]),
            dict(self.client, redirectURI=pilot.demo_callback()),
        )
        self.assertEqual(self.rows()[1], original[1])
        self.assertTrue(
            self.update(
                self.db, "google-abc", "fixture", pilot.local_issuer() + "/callback"
            )
        )
        self.assertEqual(self.rows(), original)

    def test_reject_wrong_connector_client_target_and_ambiguity(self):
        original = self.rows()
        for values in (
            ("google-other", "fixture", pilot.demo_callback()),
            ("google-abc", "other", pilot.demo_callback()),
            ("google-abc", "fixture", "https://example.invalid/oauth2/callback"),
        ):
            with self.assertRaises(ValueError):
                self.update(self.db, *values)
            self.assertEqual(original, self.rows())
        self.db.execute(
            "insert into connector select * from connector where type='google'"
        )
        self.db.commit()
        with self.assertRaises(ValueError):
            self.update(self.db, "google-abc", "fixture", pilot.demo_callback())

    def test_private_signal_address_cannot_follow_browser_issuer(self):
        server = {
            "auth": {"issuer": pilot.demo_origin() + "/oauth2"},
            "exposedAddress": pilot.local_origin(),
        }
        with patch.object(pilot, "check_private", return_value={"server": server}):
            self.assertEqual(pilot.configured_origin(), pilot.demo_origin())
            server["exposedAddress"] = pilot.demo_origin()
            with self.assertRaises(ValueError):
                pilot.configured_origin()
