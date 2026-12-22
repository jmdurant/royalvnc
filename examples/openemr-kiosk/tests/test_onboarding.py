"""Exercise additions through the review UI's transport and the installed-profile checks."""

import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import quote
from uuid import uuid4

from access import policy, renewable
from broker import assignment
from maintenance.identity import asset
from pilot import admin, admin_inventory, deployment, employees, roster
from proxmox import prewarm


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.inputs = self.root / "inputs"
        self.inputs.mkdir(mode=0o700)
        self.enrollment = self.inputs / "additions.json"
        self.output = self.root / "inactive"
        self.proposed = self.root / "site.json"
        self.installed = self.root / "active.json"
        self.site = replace(
            deployment.load(
                Path(deployment.__file__).with_name("deployment.example.json")
            ),
            zone="example.invalid",
            domain="care.example.invalid",
            gateway="10.99.12.1",
            guest_ip="10.99.12.2",
            frontend_ip="10.99.12.3",
            assignment="https",
            vmid=340,
            https_port=20443,
            desktop="first",
        )
        self.candidate = replace(
            self.site,
            additional_desktops=(
                deployment.Desktop(
                    "next", 341, "10.99.12.4", "staff-next", "Second provider"
                ),
                deployment.Application(
                    "records", 342, "10.99.12.5", "Reporting", "Office users"
                ),
            ),
        )
        roster.save(self.proposed, self.candidate.settings())
        roster.save(self.installed, self.site.settings())
        loader = deployment.load

        def load(path=None, **kwargs):
            if path is None:
                path = self.installed
            return loader(path)

        self.enterContext(patch.object(deployment, "load", side_effect=load))
        self.enterContext(patch.object(deployment, "MANAGER", self.installed))
        self.enterContext(patch.object(assignment, "PROFILE", self.installed))
        self.people = []
        self.users = {}
        self.hardware = {}
        self.registrations = []
        for i, m in enumerate(self.candidate.profiles()):
            self.hardware[m.vmid] = {
                "uuid": str(uuid4()),
                "peer": f"100.79.3.{10 + i}",
                "proxy": "100.79.4.5",
            }
            if m.application:
                continue
            email = f"clinical{i}@example.invalid"
            uid = str(210 + i)
            uuid = str(uuid4())
            self.people.append(
                {
                    "uuid": uuid,
                    "groups": ["Clinicians"],
                    "email": email,
                    "authorized": True,
                }
            )
            self.users[uid] = self.users[quote(email, safe="")] = {
                "id": uid,
                "primaryEmail": email,
                "suspended": False,
                "archived": False,
                "isEnrolledIn2Sv": True,
                "isEnforcedIn2Sv": True,
            }
            self.registrations.append(
                {
                    "client": m.provider_client,
                    "staffEmail": email,
                    "uuid": uuid,
                    "callback": m.callback(),
                    "secret": f"test-private-{i}",
                }
            )
        self.enrolled = {
            "profile": self.candidate.fingerprint(),
            "desktops": {
                "next": {**self.hardware[341], "registration": self.registrations[1]},
                "records": self.hardware[342].copy(),
            },
        }
        roster.save(self.enrollment, self.enrolled)
        site = self.site
        self.entry = site.assigned("workspace")
        self.proxy = "100.79.2.2"
        self.scopes = {"provider": {"role": "user", "scopes": roster.SCOPES}}
        self.first = roster.stage(
            self.root,
            entry=self.entry,
            proxy=self.proxy,
            server=site.origin("clinic"),
            machines=[
                {
                    **self.hardware[340],
                    "host": site.assigned("desktop"),
                    "node": site.node,
                    "vmid": site.vmid,
                }
            ],
            employees=[
                {
                    "email": self.people[0]["email"],
                    "google_id": "210",
                    "registration": self.registrations[0],
                    "warm": True,
                }
            ],
            profile=self.scopes,
            lookup=self.users.get,
        )
        self.base = assignment.directory(self.first / "assignments", self.entry)
        self.enterContext(patch.object(renewable, "CONFIG", self.first))
        self.enterContext(
            patch.multiple(
                policy,
                SUSPENSIONS=self.root,
                OWNER=os.getuid(),
                subject=lambda key: "210",
                proxy_source=lambda key: self.proxy,
            )
        )
        self.enterContext(
            patch.object(admin_inventory.socket, "gethostname", return_value=site.node)
        )
        self.enterContext(
            patch.object(admin_inventory.peer_tls, "read", side_effect=Path.read_bytes)
        )
        self.log = Mock()
        self.enterContext(
            patch.multiple(admin_inventory, INPUTS=self.inputs, syslog=self.log)
        )
        self.requests = []

        def pve(method, path):
            self.assertEqual(method, "GET")
            self.requests.append(path)
            vmid = int(path.split("/")[4])
            row = self.hardware[vmid]
            if path.endswith("/config"):
                return {"name": f"dod-{vmid}", "smbios1": "uuid=" + row["uuid"]}
            self.assertTrue(path.endswith("/agent/network-get-interfaces"))
            return {
                "result": [
                    {
                        "name": "wt0",
                        "ip-addresses": [
                            {"ip-address-type": "ipv4", "ip-address": row["peer"]}
                        ],
                    }
                ]
            }

        provider = Mock()
        provider.api.request.side_effect = pve
        self.enterContext(
            patch.multiple(
                employees,
                CONFIG=self.first,
                STAGING=self.output,
                provider=lambda: provider,
                reader=lambda: self.users.get,
                settings=lambda: (self.entry, self.proxy),
                audit=lambda _: {"selected": 1},
                read_loaded=lambda file, _: (
                    self.scopes
                    if file == "oauth-client-profiles.json"
                    else roster.private(self.first / file)
                ),
            )
        )
        self.sent = []

        def transport(cfg, label, addresses=(), comparison=None, command=None):
            request = json.dumps([addresses, comparison, command])
            self.sent.append(request)
            result = admin_inventory.report(
                cfg.fingerprint(), label, *json.loads(request)
            )
            self.sent.append(json.dumps(result))
            return json.loads(self.sent[-1])

        self.enterContext(patch.object(admin, "inventory", side_effect=transport))
        self.enterContext(patch.object(admin, "staff", return_value=self.people))
        self.review = admin.Review(
            candidate=self.proposed,
            folder=self.root / "admin",
            enrollment=self.enrollment.name,
        )

    def save(self, limit=2):
        model = self.review.show()
        self.assertTrue(model["onboarding"])
        changes = [
            {
                "person": model["people"][1]["key"],
                "machine": row["key"],
                "warm": True,
                "group": "Clinicians",
            }
            for row in model["machines"][1:]
        ]
        data = self.review.save(
            {"version": model["version"], "changes": changes[:limit]}
        )
        self.assertEqual(data.get("can_stage", False), limit == 2)
        return {"revision": data["revision"]}

    def test_private_additions_for_clinic_and_application(self):
        request = self.save()
        result = self.review.stage(request)
        self.assertEqual(
            result, {"count": 2, "roster": "roster-" + request["revision"]}
        )
        with self.assertRaises(ValueError):
            self.review.stage(request)
        path = self.output / result["roster"]
        for folder in (path, path / "assignments"):
            for file in folder.iterdir():
                self.assertFalse(file.stat().st_mode & 0o077)
        self.assertEqual(
            assignment.directory(self.first / "assignments", self.entry), self.base
        )
        with self.assertRaises(ValueError):
            assignment.directory(path / "assignments", self.entry)
        self.assertEqual(
            roster.private(path / "review.json")["base"], self.site.fingerprint()
        )
        self.assertTrue(all("/qemu/340/" not in uri for uri in self.requests))
        with patch.object(assignment, "PROFILE", self.proposed):
            desks = assignment.directory(path / "assignments", self.entry)
            self.candidate.require_assignments(desks)
            self.assertEqual(
                [
                    d.vmid
                    for d in prewarm.select(
                        desks, (path / "prewarm.list").read_text().splitlines()
                    )
                ],
                [340, 341, 342],
            )
            self.assertEqual(len(desks), 3)
            self.assertEqual(len(roster.private(path / "clinic.json")["bindings"]), 2)
            for e, d in self.base.items():
                self.assertEqual(asset(desks[e]), asset(d))
            for d in desks.values():
                self.assertEqual(
                    roster.private(path / "access.json")["bindings"][asset(d)][
                        "google_id"
                    ],
                    "210" if d.vmid == 340 else "211",
                )
        logs = (self.review.folder / "audit.jsonl").read_text() + str(
            self.log.mock_calls
        )
        self.assertNotIn("@", logs)
        self.assertNotIn("test-private", logs + "".join(self.sent))
        self.assertNotIn("google_id", "".join(self.sent))

    def test_lost_approval_cancels_entire_operation(self):
        for user, field in (
            ("211", "isEnrolledIn2Sv"),
            ("211", "isEnforcedIn2Sv"),
            ("210", "isEnrolledIn2Sv"),
        ):
            request = self.save()
            with (
                patch.dict(self.users[user], {field: False}),
                self.assertRaises(ValueError),
            ):
                self.review.stage(request)
            self.assertFalse(list(self.output.glob("*")))
        for field, reason in (
            ("isEnrolledIn2Sv", "enrollment"),
            ("isEnforcedIn2Sv", "enforcement"),
        ):
            with (
                patch.dict(self.users["211"], {field: False}),
                self.assertRaises(admin.TwoStepRequired) as caught,
            ):
                self.save()
            self.assertEqual(caught.exception.reason, reason)
            self.assertEqual(caught.exception.email, self.people[1]["email"])
            self.assertEqual(
                json.loads(self.sent[-1]), {"two_step": reason, "position": 0}
            )
        request = self.save()
        policy.suspension("211").touch()
        with self.assertRaises(ValueError):
            self.review.stage(request)
        self.assertFalse(list(self.output.glob("*")))

    def test_suspension_during_staging_discards_private_revision(self):
        request = self.save()
        stage = roster.stage

        def concurrent_suspension(*args, **kwargs):
            result = stage(*args, **kwargs)
            policy.suspension("210").touch(mode=0o600)
            return result

        with (
            patch.object(roster, "stage", side_effect=concurrent_suspension),
            self.assertRaises(ValueError),
        ):
            self.review.stage(request)
        self.assertFalse(list(self.output.iterdir()))
        self.assertEqual(
            assignment.directory(self.first / "assignments", self.entry), self.base
        )
        self.assertIn(
            "stage-additions-unconfirmed",
            (self.review.folder / "audit.jsonl").read_text(),
        )

    def test_manager_refuses_completed_revision(self):
        request = self.save()
        result = self.review.stage(request)
        path = self.output / result["roster"]
        before = (path / "clinic.json").read_bytes()
        (command,) = [
            msg[2]
            for msg in map(json.loads, self.sent)
            if isinstance(msg, list) and msg[2]
        ]
        with self.assertRaises(ValueError):
            admin_inventory.report(self.site.fingerprint(), "", command=command)
        self.assertEqual((path / "clinic.json").read_bytes(), before)
        self.assertEqual(list(self.output.iterdir()), [path])
        self.assertNotIn("registration", json.dumps(command))

    def test_partial_changed_and_replayed_plans_refused(self):
        with self.assertRaises(ValueError):
            self.review.stage(self.save(1))
        request = self.save()
        self.review.show()
        with self.assertRaises(ValueError):
            self.review.stage(request)
        request = self.save()
        with self.assertRaises(ValueError):
            self.review.stage(request | {"vmid": 341})
        for row, change in (
            (self.hardware[341], {"uuid": str(uuid4())}),
            (self.hardware[342], {"peer": "100.79.3.99"}),
            (self.people[1], {"groups": ["Administrators"]}),
        ):
            request = self.save()
            with patch.dict(row, change), self.assertRaises(ValueError):
                self.review.stage(request)
        request = self.save()
        self.registrations[1]["secret"] = "changed"
        self.enrollment.write_text(json.dumps(self.enrolled))
        with self.assertRaises(ValueError):
            self.review.stage(request)
        self.assertFalse(list(self.output.glob("*")))

    def test_refuse_crossed_registration_and_extra_record(self):
        for field, value in (
            ("callback", self.site.callback()),
            ("client", self.site.provider_client),
            ("uuid", self.people[0]["uuid"]),
            ("staffEmail", self.people[0]["email"]),
        ):
            with patch.dict(self.registrations[1], {field: value}):
                self.enrollment.write_text(json.dumps(self.enrolled))
                with self.assertRaises(ValueError):
                    self.review.stage(self.save())
        self.enrolled["desktops"]["records"]["registration"] = self.registrations[1]
        self.enrollment.write_text(json.dumps(self.enrolled))
        with self.assertRaises(ValueError):
            self.review.show()
        self.assertFalse(list(self.output.glob("*")))

    def test_cannot_stage_from_lab_access_or_untrusted_file(self):
        for kwargs in (
            {},
            {"manage": True},
            {"label": "demo"},
            {"candidate": self.proposed, "label": "demo"},
        ):
            with self.assertRaises(ValueError):
                admin.Review(
                    folder=self.root, enrollment=self.enrollment.name, **kwargs
                )
        with self.assertRaises(ValueError):
            admin.Review(
                folder=self.root, candidate=self.proposed, enrollment="../other.json"
            )
        self.enrollment.chmod(0o644)
        with self.assertRaises(ValueError):
            self.review.show()
        self.assertFalse(list(self.output.glob("*")))
