"""Operator checks with a private mock clinic and no real Directory calls."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import call, patch
from uuid import uuid4

from pilot import admin, clinic, deployment, observe, pilot_admin


class PilotAdministratorTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        folder = root / "clinic"
        folder.mkdir(mode=0o700)
        for name in (
            "isolated-lab",
            "retained-clinic",
            "clinic-ready",
            "assigned-desktop",
            "fixture.json",
        ):
            (folder / name).touch(mode=0o600)
        self.site = replace(
            deployment.load(
                Path(deployment.__file__).with_name("deployment.example.json")
            ),
            assignment="https",
            gateway="10.0.0.1",
            guest_ip="10.0.0.2",
            frontend_ip="10.0.0.3",
            zone="example.invalid",
            domain="test.example.invalid",
            https_port=443,
            additional_desktops=(
                deployment.Application(
                    "reports", 3122, "10.0.0.5", "Reporting", "Reports staff"
                ),
            ),
        )
        self.name = "pilot_test"
        self.email = "reviewer@example.invalid"
        self.first = {
            "uuid": str(uuid4()),
            "email": "provider@example.invalid",
            "authorized": True,
            "groups": ["Clinicians"],
        }
        self.person = {
            "uuid": str(uuid4()),
            "email": self.email,
            "authorized": False,
            "groups": ["Administrators"],
        }
        self.report = {
            "site": json.loads(json.dumps(self.site.settings())),
            "verified": {self.email: "a" * 64},
            "rows": [
                {
                    "vmid": m.vmid,
                    "uuid": str(uuid4()),
                    "staff": None if m.application else self.first["uuid"],
                    "email": self.first["email"],
                    "state": "Assigned",
                    "warm": False,
                }
                for m in self.site.profiles()
            ],
        }
        self.enterContext(patch.object(clinic, "LAB", folder))
        self.enterContext(patch.object(admin, "BASE", root / "administration"))
        self.enterContext(patch.object(deployment, "load", return_value=self.site))
        self.enterContext(patch.object(admin, "inventory", return_value=self.report))
        self.drained = self.enterContext(patch.object(observe, "drained"))
        self.staff = self.enterContext(
            patch.object(admin, "staff", return_value=[self.first])
        )
        self.account = self.enterContext(patch.object(pilot_admin, "account"))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def preview(self):
        pilot_admin.run(self.name, self.email)
        self.account.assert_called_with(self.site, self.name, self.email, "check")
        return self.output.getvalue().split()[-1]

    def test_approval_does_not_grant_desktop_or_rewrite_prior_staff(self):
        version = self.preview()
        self.staff.side_effect = [[self.first], [self.first, self.person]]
        pilot_admin.run(self.name, self.email, apply=version)
        self.assertEqual(
            self.account.call_args_list,
            [
                call(self.site, self.name, self.email, action)
                for action in ("check", "check", "create", "verify")
            ],
        )
        log = (admin.BASE / "audit.jsonl").read_text()
        self.assertEqual(
            [json.loads(line)["action"] for line in log.splitlines()],
            ["pilot-admin-requested", "pilot-admin-verified"],
        )
        for value in (self.name, self.first["email"], self.email, self.person["uuid"]):
            self.assertNotIn(value, log + self.output.getvalue())

    def test_review_pins_directory_account_and_deployed_vms(self):
        version = self.preview()
        for target, key, replacement in (
            (self.report["verified"], self.email, "b" * 64),
            (self.report["rows"][1], "uuid", str(uuid4())),
            (self.report["rows"][0], "state", "Suspended"),
            (self.report["rows"][0], "staff", str(uuid4())),
            (self.report["site"], "https_port", 444),
        ):
            with (
                self.subTest(key=key),
                patch.dict(target, {key: replacement}),
                self.assertRaises(ValueError),
            ):
                pilot_admin.run(self.name, self.email, apply=version)
        self.assertTrue(all(c.args[-1] == "check" for c in self.account.call_args_list))

    def test_no_conversion_of_existing_accounts(self):
        self.staff.return_value = [
            self.first,
            dict(self.person, email=self.email.upper()),
        ]
        with self.assertRaises(ValueError):
            self.preview()
        self.staff.return_value = [self.first, self.person]
        self.report["rows"][1]["email"] = self.email
        with self.assertRaises(ValueError):
            pilot_admin.run(self.name, self.email, verify=True)
        self.account.assert_not_called()

    def test_refuse_live_token_missing_fixture_or_insecure_audit(self):
        self.drained.side_effect = ValueError
        with self.assertRaises(ValueError):
            self.preview()
        self.drained.side_effect = None
        admin.BASE.chmod(0o755)
        with self.assertRaises(ValueError):
            self.preview()
        admin.BASE.chmod(0o700)
        (clinic.LAB / "fixture.json").unlink()
        with self.assertRaises(OSError):
            self.preview()
        self.account.assert_not_called()

    def test_verify_never_creates_an_account(self):
        self.staff.return_value = [self.first, self.person]
        pilot_admin.run(self.name, self.email, verify=True, capabilities=True)
        self.account.assert_called_once_with(
            self.site, self.name, self.email, "capabilities"
        )
        for person in (
            dict(self.person, authorized=True),
            dict(self.person, groups=["Administrators", "Clinicians"]),
            dict(self.person, groups=["Clinicians"]),
        ):
            with self.subTest(person=person), self.assertRaises(ValueError):
                self.staff.return_value = [self.first, person]
                pilot_admin.run(self.name, self.email, verify=True)
        self.assertTrue(
            all(c.args[-1] != "create" for c in self.account.call_args_list)
        )

    def test_refuse_changed_staff_after_creation(self):
        version = self.preview()
        self.staff.side_effect = [
            [self.first],
            [dict(self.first, groups=[]), self.person],
        ]
        with self.assertRaises(ValueError):
            pilot_admin.run(self.name, self.email, apply=version)
        self.assertNotIn(
            "pilot-admin-verified", (admin.BASE / "audit.jsonl").read_text()
        )
