"""Exercise proposed changes with synthetic staff. Never open the live pilot."""

import hashlib
import http.client
import json
import os
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from access import policy
from pilot import admin, admin_inventory, deployment


def linked(email, *groups, authorized=True):
    return {
        "email": email + "@example.invalid",
        "uuid": str(uuid4()),
        "authorized": authorized,
        "groups": list(groups),
    }


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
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
        )
        self.people = [
            linked("first", "Clinicians"),
            linked("second", "Clinicians"),
            linked("reviewer", "Administrators", authorized=False),
            linked("both", "Administrators", "Clinicians"),
            linked("unapproved", "Clinicians", authorized=False),
        ]
        self.clinic = deployment.Desktop(
            "provider", 3121, "10.0.0.4", "provider-new", "New provider"
        )
        self.app = deployment.Application(
            "reports", 3122, "10.0.0.5", "Reporting", "Reports staff"
        )
        self.cfg = replace(self.site, additional_desktops=(self.clinic, self.app))
        self.existing = {
            "vmid": self.site.vmid,
            "uuid": str(uuid4()),
            "staff": self.people[0]["uuid"],
            "email": self.people[0]["email"],
            "warm": True,
            "state": "Assigned",
        }
        self.report = {"site": self.site.settings(), "rows": [self.existing]}
        self.review = admin.Review(folder=self.folder)
        self.review.read = Mock(side_effect=self.read)
        self.subject = "123456789"
        self.authorized = {p["email"]: str(i + 1) for i, p in enumerate(self.people)}
        self.enterContext(
            patch.multiple(policy, SUSPENSIONS=self.folder, OWNER=os.getuid())
        )

    def read(self, addresses=(), comparison=None):
        return self.model(), {
            e: hashlib.sha256(self.authorized[e].encode()).hexdigest()
            for e in addresses
        }

    def model(self):
        return admin.snapshot(self.site, self.report, self.people, self.cfg)

    def request(self, model, person=1, vm=1, group="Clinicians"):
        key = admin.person(self.people[person])["key"]
        return {
            "version": model["version"],
            "changes": [
                {
                    "machine": model["machines"][vm]["key"],
                    "person": key,
                    "group": group,
                    "warm": False,
                }
            ],
        }

    def test_review_clinical_roles_and_multiple_apps(self):
        model = self.model()
        req = self.request(model)
        self.assertEqual(admin.selection(model, req)[0]["vmid"], self.clinic.vmid)
        for i, group in (
            (0, "Clinicians"),
            (2, "Administrators"),
            (3, "Clinicians"),
            (4, "Clinicians"),
            (1, "Administrators"),
        ):
            with self.subTest(i=i), self.assertRaises(ValueError):
                admin.selection(model, self.request(model, i, 1, group))
        self.assertEqual(
            admin.selection(model, self.request(model, 2, 2, "Administrators"))[0][
                "application"
            ],
            "Reporting",
        )
        req["changes"].extend(self.request(model, 1, 2)["changes"])
        self.assertEqual(len(admin.selection(model, req)), 2)
        req["changes"][1]["machine"] = req["changes"][0]["machine"]
        with self.assertRaises(ValueError):
            admin.selection(model, req)

    def test_credentialing_requires_an_exclusive_nonprovider_assignment(self):
        reviewer = deployment.Credentialing(
            **vars(self.clinic), clinic_access=deployment.CREDENTIALING
        )
        self.cfg = replace(self.site, additional_desktops=(reviewer, self.app))
        model = self.model()
        self.assertTrue(model["machines"][1]["credentialing"])
        request = self.request(model, 2, 1, "Administrators")
        self.assertEqual(
            admin.selection(model, request)[0]["application"], "Credentialing"
        )
        for index, group in [
            (1, "Clinicians"),
            (3, "Administrators"),
            (4, "Clinicians"),
        ]:
            with self.subTest(index=index), self.assertRaises(ValueError):
                admin.selection(model, self.request(model, index, 1, group))
        for edit in (
            {"authorized": True},
            {"groups": ["Administrators", "Clinicians"]},
        ):
            with patch.dict(self.people[2], edit), self.assertRaises(ValueError):
                changed = self.model()
                admin.selection(changed, self.request(changed, 2, 1, "Administrators"))
        report = dict(
            self.report,
            site=json.loads(json.dumps(self.cfg.settings())),
            rows=[
                self.existing,
                dict(
                    self.existing,
                    vmid=reviewer.vmid,
                    email=self.people[2]["email"],
                    staff=self.people[2]["uuid"],
                    uuid=str(uuid4()),
                ),
                dict(
                    self.existing,
                    vmid=self.app.vmid,
                    email=self.people[0]["email"],
                    staff=None,
                    uuid=str(uuid4()),
                ),
            ],
        )

        def state():
            return admin.snapshot(self.cfg, report, self.people)["machines"][1]["state"]

        self.assertEqual(state(), "Assigned")
        with patch.dict(self.people[2], authorized=True):
            self.assertEqual(state(), "Check staff link")

    def test_credentialing_is_an_explicit_profile_and_cannot_be_named_into_existence(
        self,
    ):
        profile = json.loads(json.dumps(self.cfg.settings()))
        for value in ("", "Clinical", "admin", True):
            with self.assertRaises(ValueError):
                deployment.parse(
                    {
                        **profile,
                        "additional_desktops": [
                            dict(vars(self.clinic), clinic_access=value)
                        ],
                    }
                )
        with self.assertRaises(ValueError):
            replace(
                self.site,
                additional_desktops=(replace(self.app, application="CrEdEnTiAlInG"),),
            )
        profile["additional_desktops"][0]["clinic_access"] = "credentialing"
        site = deployment.parse(profile)
        self.assertEqual(site.profiles()[0], self.site)
        self.assertNotEqual(site.fingerprint(), self.cfg.fingerprint())
        self.assertNotIn("clinic_access", self.site.clinic_settings())
        self.assertEqual(
            site.clinicians()[1].clinic_settings()["clinic_access"], "credentialing"
        )
        self.assertEqual(site.clinicians()[1].staff_group, "Administrators")

    def test_disallow_duplicate_links_and_mismatched_uuid(self):
        with self.assertRaises(ValueError):
            admin.snapshot(
                self.site, self.report, [*self.people, linked("SECOND", "Clinicians")]
            )
        with patch.dict(self.existing, staff=str(uuid4())):
            model = self.model()
            self.assertEqual(model["machines"][0]["state"], "Check staff link")
            with self.assertRaises(ValueError):
                admin.selection(model, self.request(model, 0, 2))
        with (
            patch.dict(self.existing, state="Suspended"),
            self.assertRaises(ValueError),
        ):
            admin.selection(self.model(), self.request(self.model(), 0, 2))

    def test_stale_selection_and_injected_fields_refused(self):
        for record, bad in (
            (self.people[1], {"groups": ["Administrators"]}),
            (self.people[1], {"authorized": False}),
            (self.existing, {"uuid": str(uuid4())}),
            (self.existing, {"state": "Suspended"}),
        ):
            req = self.request(self.review.show())
            with patch.dict(record, bad), self.assertRaises(ValueError):
                self.review.save(req)
        for bad in (
            {"warm": 1},
            {"google_id": "99"},
            {"machine": "extra"},
            {"person": "unknown"},
        ):
            req = self.request(self.review.show())
            req["changes"][0].update(bad)
            with self.assertRaises(ValueError):
                self.review.save(req)
        with self.assertRaises(ValueError):
            self.review.save(self.request(self.review.show(), 1, 0))
        self.assertFalse(list(self.folder.glob("proposal-*")))

    def test_saved_plan_pins_clinic_google_and_application(self):
        model = self.review.show()
        req = self.request(model)
        result = self.review.save(req)
        with self.assertRaises(ValueError):
            self.review.save(req)
        revision = result["revision"]
        self.assertEqual(self.review.verify(revision), 1)
        with (
            patch.dict(self.authorized, {self.people[1]["email"]: "52"}),
            self.assertRaises(ValueError),
        ):
            self.review.verify(revision)
        with (
            patch.dict(self.people[1], uuid=str(uuid4())),
            self.assertRaises(ValueError),
        ):
            self.review.verify(revision)
        path = self.folder / f"proposal-{revision}.json"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        data = json.loads(path.read_bytes())
        data["changes"][0]["label"] = "changed"
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.review.verify(revision)
        events = (self.folder / "audit.jsonl").read_text()
        self.assertNotIn("@", events)
        self.assertNotIn(self.people[1]["uuid"], json.dumps(model))
        self.assertNotIn("Clinicians", events)

    def test_google_both_two_step_fields_required(self):
        email = "employee+qa@example.invalid"
        user = {
            "id": self.subject,
            "primaryEmail": email,
            "isEnrolledIn2Sv": True,
            "isEnforcedIn2Sv": True,
            "archived": False,
            "suspended": False,
        }
        lookup = Mock(return_value=user)

        def verify():
            return admin_inventory.verify_staff([email], {}, {}, lookup)

        self.assertIn(email, verify())
        lookup.assert_called_once_with("employee%2Bqa%40example.invalid")
        # An account rename requires a separate migration, even with both 2SV flags.
        with patch.object(admin_inventory, "asset", return_value="existing"):
            desk = Mock(email="old@example.invalid")
            bindings = {"existing": {"google_id": self.subject}}
            with self.assertRaises(ValueError):
                admin_inventory.verify_staff([email], {1: desk}, bindings, lookup)
            desk.email = email
            self.assertIn(
                email,
                admin_inventory.verify_staff([email], {1: desk}, bindings, lookup),
            )
        for change in (
            {"suspended": True},
            {"archived": True},
            {"primaryEmail": "another@example.invalid"},
            {"isEnrolledIn2Sv": False},
            {"isEnforcedIn2Sv": False},
            {"isEnforcedIn2Sv": None},
        ):
            with patch.dict(user, change), self.assertRaises(ValueError):
                verify()
        policy.suspension(self.subject).touch()
        with self.assertRaises(ValueError):
            verify()

    def test_local_admin_origin_and_session(self):
        with admin.Console(self.review) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:

                def request(path="/review", **changes):
                    conn = http.client.HTTPConnection(server.authority, timeout=3)
                    try:
                        headers = {
                            "Origin": "http://" + server.authority,
                            "X-Operator": server.key,
                            "Content-Type": "application/json",
                        }
                        headers.update(changes)
                        conn.request("POST", path, b"{}", headers)
                        response = conn.getresponse()
                        self.assertEqual(
                            response.getheader("Cache-Control"), "no-store"
                        )
                        return response.status, response.read()
                    finally:
                        conn.close()

                for change in (
                    {"Origin": "https://other.invalid"},
                    {"Host": "other.invalid"},
                    {"X-Operator": "wrong"},
                    {"Content-Type": "text/plain"},
                ):
                    self.assertEqual(request(**change), (403, b"{}"))
                self.assertEqual(request("/stage"), (403, b"{}"))
                for path in ("/prepare", "/confirm"):
                    self.assertEqual(request(path), (403, b"{}"))
                self.review.read.assert_not_called()
                self.assertEqual(request()[0], 200)
                self.assertEqual(request("/save"), (409, b"{}"))
            finally:
                server.shutdown()
                thread.join(3)

    def access_setup(self):
        second = self.people[1]
        primary = {**self.existing, "account": "a" * 64}
        app = {**primary, "uuid": str(uuid4()), "vmid": self.app.vmid, "staff": None}
        provider = {
            **primary,
            "uuid": str(uuid4()),
            "staff": second["uuid"],
            "account": "b" * 64,
            "email": second["email"],
            "vmid": self.clinic.vmid,
        }
        report = {
            "rows": [primary, provider, app],
            "site": json.loads(json.dumps(self.cfg.settings())),
            "verified": {},
        }
        review = admin.Review(folder=self.folder, manage=True)
        self.enterContext(patch.object(deployment, "load", return_value=self.cfg))
        self.enterContext(patch.object(admin, "staff", return_value=self.people))

        def transport(cfg, label, addresses=(), comparison=None, command=None):
            self.assertEqual(cfg, self.cfg)
            self.assertEqual(label, "")
            if command:
                return self.actions(command)
            return report

        self.actions = Mock(return_value={"count": 2})
        self.enterContext(patch.object(admin, "inventory", side_effect=transport))
        self.access_rows = report["rows"]
        return review

    def confirm(self, review, action="suspend"):
        model = review.show()
        result = review.prepare(
            {
                "account": model["machines"][0]["account"],
                "version": model["version"],
                "action": action,
            }
        )
        self.assertEqual(
            [d["vmid"] for d in result["desktops"]], [self.site.vmid, self.app.vmid]
        )
        return {"operation": result["operation"], "email": result["email"]}

    def test_account_confirmation_is_exact_one_use_and_audited(self):
        review = self.access_setup()
        for change in (
            {"email": self.people[1]["email"]},
            {"operation": "1" * 24},
            {"vmid": 1},
        ):
            data = self.confirm(review)
            with self.assertRaises(ValueError):
                review.commit_access({**data, **change})
            with self.assertRaises(ValueError):
                review.commit_access(data)
        self.actions.assert_not_called()
        data = self.confirm(review)
        self.assertEqual(review.commit_access(data), {"count": 2})
        self.actions.assert_called_once_with(
            {"action": "suspend", "account": "a" * 64, "operation": data["operation"]}
        )
        with self.assertRaises(ValueError):
            review.commit_access(data)
        audit = (self.folder / "audit.jsonl").read_text()
        self.assertNotIn("@", audit)
        self.assertNotIn("a" * 64, audit)
        self.assertEqual(
            [json.loads(row)["action"] for row in audit.splitlines()][-2:],
            ["suspend-requested", "suspend"],
        )

    def test_access_invalidated_by_expiry_refresh_or_changed_bindings(self):
        review = self.access_setup()
        with patch.object(admin.time, "monotonic", return_value=10):
            data = self.confirm(review)
        with (
            patch.object(admin.time, "monotonic", return_value=130),
            self.assertRaises(ValueError),
        ):
            review.commit_access(data)
        data = self.confirm(review)
        review.show()
        with self.assertRaises(ValueError):
            review.commit_access(data)
        for change in (
            {"uuid": str(uuid4())},
            {"account": "c" * 64},
            {"state": "Suspended"},
        ):
            data = self.confirm(review)
            with patch.dict(self.access_rows[2], change), self.assertRaises(ValueError):
                review.commit_access(data)
        for action in ("restore", "stage-removal", "activate"):
            with self.assertRaises(ValueError):
                self.confirm(review, action)
        self.actions.assert_not_called()

    def test_suspended_staff_can_be_removed_after_clinic_disablement(self):
        review = self.access_setup()
        self.people.pop(0)
        for row in self.access_rows[::2]:
            row["state"] = "Suspended"
        with self.assertRaises(ValueError):
            self.confirm(review)
        data = self.confirm(review, "stage-removal")
        self.actions.return_value = {"count": 2, "roster": "roster-" + "9" * 24}
        self.assertEqual(review.commit_access(data), self.actions.return_value)
        with self.assertRaises(ValueError):
            admin.Review(folder=self.folder, manage=True, label="test")
        with self.assertRaises(ValueError):
            admin.Review(folder=self.folder, manage=True, candidate=Path("site.json"))
        with self.assertRaises(ValueError):
            review.save({})
