"""Check that a staged administrator can be reviewed without granting access."""

import base64
import hashlib
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pilot import credentialing_identity as identity
from pilot import deployment

SUBJECT = hashlib.sha256(b"123").hexdigest()
IDENTIFIER = (
    base64.urlsafe_b64encode(b"\x0a\x03123\x12\x0bgoogle-test").decode().rstrip("=")
)


class CredentialingIdentity(unittest.TestCase):
    def setUp(self):
        self.site = replace(
            deployment.load(
                Path(deployment.__file__).with_name("deployment.example.json")
            ),
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.executescript("""
            CREATE TABLE services(account_id,proxy_cluster,domain,enabled,terminated);
            CREATE TABLE connector(id,type);
            INSERT INTO connector VALUES ('local','local'),('google-test','google');
            CREATE TABLE users(account_id,id,role,is_service_user,blocked,pending_approval,auto_groups);
            INSERT INTO users VALUES ('pilot','another','user',0,0,0,'["staff"]');
        """)
        self.db.execute(
            "INSERT INTO services VALUES ('pilot',?,?,1,0)",
            (self.site.domain, self.site.host("workspace")),
        )

    def add(
        self, blocked=1, pending=1, groups="[]", role="user", service=0, account="pilot"
    ):
        self.db.execute(
            "INSERT INTO users VALUES (?,?,?,?,?,?,?)",
            (account, IDENTIFIER, role, service, blocked, pending, groups),
        )

    def state(self):
        return identity.identity_state(
            self.db, self.db, self.site.domain, self.site.host("workspace"), SUBJECT
        )

    def test_empty_pending_blocked_and_unassigned_are_distinct(self):
        self.assertEqual(self.state(), "absent")
        self.add()
        self.assertEqual(self.state(), "pending-approval")
        self.db.execute("UPDATE users SET pending_approval=0")
        self.assertEqual(self.state(), "blocked")
        self.db.execute("UPDATE users SET blocked=0")
        self.assertEqual(self.state(), "unassigned")

    def test_reject_duplicate_and_ambiguous_identities(self):
        for fields in (
            {"account": "different"},
            {"blocked": 0},
            {"groups": '["existing"]'},
            {"role": "admin"},
            {"service": 1},
            {"groups": "null"},
        ):
            with self.subTest(fields=fields):
                self.add(**fields)
                with self.assertRaises((KeyError, ValueError)):
                    self.state()
                self.db.execute("DELETE FROM users WHERE id=?", (IDENTIFIER,))
        self.add()
        self.add()
        with self.assertRaises(ValueError):
            self.state()

    def test_executed_reader_returns_only_a_status(self):
        self.add()
        self.db.commit()
        program = identity.reader(self.site, SUBJECT)
        out = io.StringIO()
        other = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.backup(other)
        self.db.execute("DROP TABLE connector")
        other.execute("DROP TABLE users")
        with (
            patch("sqlite3.connect", side_effect=[self.db, other]) as connect,
            redirect_stdout(out),
        ):
            exec(program, {})  # noqa: S102 - local reader against in-memory fixtures
        self.assertEqual(out.getvalue(), "pending-approval\n")
        self.assertEqual(
            [c.args[0] for c in connect.call_args_list],
            ["file:/data/store.db?mode=ro", "file:/data/idp.db?mode=ro"],
        )

    def test_enrollment_checks_approval_without_reading_encrypted_addresses(self):
        self.db.executescript("""
            CREATE TABLE accounts(settings_extra_user_approval_required,
                settings_regular_users_view_blocked,settings_peer_expose_enabled,
                settings_jwt_groups_enabled);
            INSERT INTO accounts VALUES (1,1,0,0);
        """)
        self.assertNotIn(
            b"SELECT email", identity.reader(self.site, SUBJECT, enrolling=True)
        )
        identity.enrollment_policy(self.db)
        for values in ((0, 1, 0, 0), (1, 0, 0, 0), (1, 1, 1, 0), (1, 1, 0, 1)):
            self.db.execute("DELETE FROM accounts")
            self.db.execute("INSERT INTO accounts VALUES (?,?,?,?)", values)
            with self.assertRaises(ValueError):
                identity.enrollment_policy(self.db)

    def test_reject_missing_or_ambiguous_workspace_and_connector(self):
        self.db.execute("UPDATE services SET enabled=0")
        with self.assertRaises(ValueError):
            self.state()
        self.db.execute("UPDATE services SET enabled=1")
        self.db.execute("INSERT INTO connector VALUES ('google-other','google')")
        with self.assertRaises(ValueError):
            self.state()

    def test_route_input_uses_only_digests_and_refuses_blocked_identity(self):
        record = {
            "staffEmail": "User@example.invalid",
            "secret": "private",
            "uuid": "staff-id",
        }
        args = (object(), object(), record, SUBJECT)
        with patch.object(
            identity,
            "read_employee",
            side_effect=[
                (*args, b"absent\n"),
                (*args, b"pending-approval\n"),
                (*args, b"blocked\n"),
            ],
        ) as read:
            for state in ("absent", "pending-approval"):
                _, _, review = identity.route_input("candidate", "revision")
                self.assertEqual(
                    review,
                    {
                        "subject": SUBJECT,
                        "address": hashlib.sha256(b"user@example.invalid").hexdigest(),
                        "registration": identity.registration.pin(record),
                        "state": state,
                    },
                )
            with self.assertRaises(ValueError):
                identity.route_input("candidate", "revision")
            read.assert_called_with("candidate", "revision", routes=True)

    def test_route_check_rechecks_enrollment_and_never_returns_a_release_digest(self):
        from pilot import application_route, controller_move

        app = SimpleNamespace(cfg=self.site, local=object())
        first = (app, self.site, {"state": "absent"})
        changed = (app, self.site, {"state": "pending-approval"})
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(controller_move, "BASE", Path(tmp).resolve()),
            patch.object(
                identity, "route_input", side_effect=[first, first, first, changed]
            ),
            patch.object(
                application_route, "inspect_routes", return_value="f" * 64
            ) as inspect,
        ):
            output = identity.inspect_routes("candidate", "revision")
            self.assertNotIn("f" * 64, output)
            self.assertIn("outstanding", output)
            inspect.assert_called_once_with(
                app, self.site, "revision", reviewer=first[2]
            )
            with self.assertRaises(ValueError):
                identity.inspect_routes("candidate", "revision")

    def test_exact_disabled_registration_and_current_directory_required(self):
        after = replace(
            self.site,
            additional_desktops=(
                deployment.Credentialing(
                    "review",
                    194,
                    "10.26.0.5",
                    "review-client",
                    "Review staff",
                    deployment.CREDENTIALING,
                ),
            ),
        )
        member = after.profiles()[-1]
        email = "admin@example.invalid"
        record = {"staffEmail": email, "uuid": "staff-id"}
        row = {
            "state": "Planned",
            "prepare_client": True,
            "vmid": member.vmid,
            "label": member.desktop,
            "netbird_group": member.tester_group,
            "application": member.title,
            "group": member.staff_group,
            "email": email,
            "person": identity.admin.digest([record["uuid"], email]),
            "subject": SUBJECT,
        }

        def verify(**changes):
            return identity.staged_employee(
                self.site, after, {"changes": [dict(row, **changes)]}
            )

        with (
            patch.object(
                identity.registration, "clients", return_value={member.desktop: record}
            ) as clients,
            patch.object(
                identity.admin, "inventory", return_value={"verified": {email: SUBJECT}}
            ) as directory,
        ):
            self.assertEqual(verify(), (SUBJECT, record))
            clients.assert_called_once_with(self.site, after, "check")
            directory.assert_called_once_with(self.site, "", [email])
            for fields in (
                {"group": "Clinicians"},
                {"email": "different@example.invalid"},
                {"prepare_client": False},
                {"person": "other"},
                {"netbird_group": "Staff"},
                {"vmid": self.site.vmid},
            ):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    verify(**fields)
            directory.assert_called_once()
            with self.assertRaises(ValueError):
                verify(subject="0" * 64)
