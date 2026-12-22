"""Exercise additions through the review UI's transport and the installed-profile checks."""

import hashlib
import io
import json
import os
import runpy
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
from pilot import (
    activation,
    admin,
    admin_inventory,
    deployment,
    employees,
    registration,
    roster,
)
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

    def automatic(self):
        self.enrolled["desktops"]["next"]["registration"] = "prepare"
        self.enrollment.write_text(json.dumps(self.enrolled))
        return self.enterContext(
            patch.object(
                registration, "prepare", return_value={"next": self.registrations[1]}
            )
        )

    def test_private_registration_follows_review_and_only_reaches_manager(self):
        prepare = self.automatic()
        request = self.save()
        prepare.assert_not_called()
        secret = self.registrations[1]["secret"]
        self.assertNotIn(secret, "".join(self.sent))
        self.assertNotIn(secret, json.dumps(self.review.proposal(request["revision"])))
        result = self.review.stage(request)
        prepare.assert_called_once()
        self.assertNotIn(secret, json.dumps(result))
        self.assertNotIn(secret, (self.review.folder / "audit.jsonl").read_text())
        self.assertNotIn(secret, str(self.log.mock_calls))
        self.assertEqual(sum(secret in s for s in self.sent), 1)
        stored = roster.private(self.output / result["roster"] / "clinic.json")
        self.assertEqual(
            {r["secret"] for r in stored["bindings"].values()},
            {x["secret"] for x in self.registrations},
        )
        self.assertEqual(self.enrolled, roster.private(self.enrollment))

    def test_disabled_client_not_prepared_if_staff_or_mfa_changed(self):
        prepare = self.automatic()
        for row, change in (
            (self.users["211"], {"isEnforcedIn2Sv": False}),
            (self.users["211"], {"isEnrolledIn2Sv": False}),
            (self.people[1], {"authorized": False}),
        ):
            request = self.save()
            with patch.dict(row, change), self.assertRaises(ValueError):
                self.review.stage(request)
        prepare.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_automatic_registration_cannot_cross_users_or_applications(self):
        prepare = self.automatic()
        for wrong in (
            {"next": self.registrations[0]},
            {"records": self.registrations[1]},
            {},
            {"next": dict(self.registrations[1], uuid=self.registrations[0]["uuid"])},
        ):
            prepare.return_value = wrong
            with self.assertRaises(ValueError):
                self.review.stage(self.save())
            self.assertFalse(list(self.output.glob("*")))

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

    def transition(self, revision=None):
        if revision is None:
            revision = self.save()
        self.review.stage(revision)
        config = self.root / "manager"
        reader = self.root / "directory"
        for folder in (config, config / "assignments", config / "maintenance", reader):
            folder.mkdir()
            folder.chmod(0o700 if folder == reader else 0o750)
        layout = activation.Layout(config, reader, os.getegid())
        files = {
            key: (self.first / key).read_bytes()
            for key in layout.paths(self.site)
            if key != "deployment.json"
        }
        files["deployment.json"] = self.installed.read_bytes()
        layout.replace(self.site, files)
        self.enterContext(
            patch.object(assignment, "PROFILE", config / "deployment.json")
        )
        change = activation.Transition(
            layout, self.output, revision["revision"], self.proxy, self.scopes
        )
        return change, change.prepare(self.site)

    def test_named_application_operator_plan_load_and_release(self):
        self.candidate = replace(
            self.site, additional_desktops=self.candidate.additional_desktops[1:]
        )
        self.proposed.write_text(json.dumps(self.candidate.settings()))
        self.enrolled["profile"] = self.candidate.fingerprint()
        del self.enrolled["desktops"]["next"]
        self.enrollment.write_text(json.dumps(self.enrolled))
        model = self.review.show()
        proposal = self.review.save(
            {
                "version": model["version"],
                "changes": [
                    {
                        "machine": model["machines"][1]["key"],
                        "person": model["people"][0]["key"],
                        "warm": False,
                        "group": "Clinicians",
                    }
                ],
            }
        )
        self.verify_activation(proposal["revision"], 0)

    def test_clinical_and_named_application_operator_plan_load_and_release(self):
        self.verify_activation(self.save()["revision"], 1)

    def verify_activation(self, revision, index):
        command = runpy.run_path(
            str(Path(activation.__file__).with_name("activate-roster"))
        )
        change, _ = self.transition({"revision": revision})
        layout = change.layout
        roster.save(layout.config / "oauth-client-profiles.json", self.scopes)
        self.enterContext(
            patch.object(deployment, "MANAGER", layout.config / "deployment.json")
        )
        self.enterContext(patch.object(activation.manager, "CONFIG", layout.config))
        self.enterContext(patch.object(renewable, "CONFIG", layout.access))
        self.enterContext(
            patch.object(
                activation.grp, "getgrnam", return_value=Mock(gr_gid=layout.group)
            )
        )
        self.enterContext(
            patch.object(
                activation.os, "uname", return_value=Mock(nodename=self.site.node)
            )
        )
        services = self.enterContext(patch.object(activation, "Services")).return_value
        rows = command["changes"](self.review, revision, self.site)
        with (
            patch.dict(self.people[index], {"groups": ["Administrators"]}),
            self.assertRaises(ValueError),
        ):
            command["changes"](self.review, revision, self.candidate)

        def request(action, cfg, **body):
            return activation.dispatch(
                action,
                cfg.fingerprint(),
                revision,
                io.BytesIO(json.dumps(body).encode()),
            )

        plan = {"candidate": self.candidate.fingerprint(), "changes": rows}
        if index:
            with self.assertRaises(ValueError):
                request("load", self.site, **plan)
            plan["registrations"] = {"next": registration.pin(self.registrations[1])}
            with (
                patch.dict(plan["registrations"], {"next": "a" * 64}),
                self.assertRaises(ValueError),
            ):
                request("load", self.site, **plan)
            self.assertFalse(layout.hold.exists())
        self.assertEqual(request("plan", self.site, **plan).site, self.candidate)
        services.stop.assert_not_called()
        with (
            patch.dict(rows[0], {"warm": not rows[0]["warm"]}),
            self.assertRaises(ValueError),
        ):
            request("load", self.site, **plan)
        self.assertFalse(layout.hold.exists())
        self.assertEqual(request("load", self.site, **plan).site, self.candidate)
        self.assertTrue(layout.hold.exists())
        if index:
            clients = {
                "outcome": "candidate",
                "original": self.site.fingerprint(),
                "candidate": self.candidate.fingerprint(),
                "registrations": plan["registrations"],
            }
            self.assertEqual(
                request("clients", self.candidate, **clients).site, self.candidate
            )
            for alt in (
                {"registrations": {"next": "f" * 64}},
                {"outcome": "original"},
                {"candidate": "a" * 64},
            ):
                with patch.dict(clients, alt), self.assertRaises(ValueError):
                    request("clients", self.candidate, **clients)
            with (
                patch.dict(self.users["211"], {"isEnrolledIn2Sv": False}),
                self.assertRaises(ValueError),
            ):
                request("clients", self.candidate, **clients)
            self.assertTrue(layout.hold.exists())
        report = {
            "ip": "100.64.7.1",
            "profile": self.candidate.fingerprint(),
            "nonce": "a" * 32,
            "owners": {},
            "peers": {},
        }
        with self.assertRaises(ValueError):
            request("release", self.candidate, outcome="original", report=report)
        services.confirm.side_effect = ValueError("Network not ready")
        with self.assertRaises(ValueError):
            request("release", self.candidate, outcome="candidate", report=report)
        self.assertTrue(layout.hold.exists())
        services.confirm.side_effect = None
        result = request("release", self.candidate, outcome="candidate", report=report)
        self.assertEqual(len(result.desks), len(self.candidate.profiles()))
        self.assertEqual(
            len(result.clinic["bindings"]), len(self.candidate.clinicians())
        )
        self.assertFalse(layout.hold.exists())
        if index:
            with self.assertRaises((FileNotFoundError, ValueError)):
                request("clients", self.candidate, **clients)

    def test_release_requires_approval_again_and_never_replays(self):
        change, prepared = self.transition()
        before, _, after, files = prepared
        services = Mock()
        current = change.load(prepared, services)
        self.assertEqual(current.fingerprint(), after.fingerprint())
        self.assertEqual(change.layout.read(self.candidate), files)
        self.assertTrue(change.layout.hold.exists())
        self.assertEqual([d.vmid for d in current.selected], [340, 341, 342])
        self.assertEqual(before.desks, self.base)
        self.assertEqual(len(current.clinic["bindings"]), 2)
        self.assertEqual(len(current.access["bindings"]), 3)

        def verify(records):
            records.eligible(self.users.get)

        with (
            patch.dict(self.users["211"], {"isEnforcedIn2Sv": False}),
            self.assertRaises(ValueError),
        ):
            change.release(self.candidate, verify)
        self.assertTrue(change.layout.hold.exists())
        marker = policy.suspension("211")
        marker.touch()
        with self.assertRaises(ValueError):
            change.release(self.candidate, verify)
        self.assertTrue(change.layout.hold.exists())
        marker.unlink()
        change.release(self.candidate, verify)
        self.assertFalse(change.layout.hold.exists())
        with self.assertRaises(FileNotFoundError):
            change.rollback(services)
        self.assertEqual(services.stop.call_count, 1)

    def test_failure_reloads_exact_original_and_keeps_hold(self):
        change, prepared = self.transition()
        services = Mock()
        services.start.side_effect = [RuntimeError("load refused"), None]
        with self.assertRaises(RuntimeError):
            change.load(prepared, services)
        self.assertEqual(change.layout.read(self.site), prepared[1])
        self.assertEqual(
            [c.args[0].site for c in services.start.call_args_list],
            [self.candidate, self.site],
        )
        self.assertTrue(change.layout.hold.is_file())
        with self.assertRaises(ValueError):
            change.release(self.candidate, Mock())
        change.release(self.site, lambda records: records.eligible(self.users.get))
        with self.assertRaises(ValueError):
            change.prepare(self.site)
        self.assertEqual(
            (change.backup / "rollback.json").stat().st_mode & 0o777, 0o600
        )

    def test_restore_interrupted_write_after_manager_restart(self):
        change, prepared = self.transition()
        old, files, new, proposed = prepared
        change.hold(old, files, new)
        for key in ("deployment.json", "assignments/341.json", "access.json"):
            target = change.layout.paths(new.site)[key]
            target.write_bytes(proposed[key])
        again = activation.Transition(
            change.layout, change.root, change.revision, self.proxy, self.scopes
        )
        with self.assertRaises(ValueError):
            again.release(new.site, Mock())
        again.rollback(Mock())
        self.assertEqual(change.layout.read(self.site), files)
        policy.suspension("210").touch()
        with self.assertRaises(ValueError):
            again.release(self.site, lambda records: records.eligible(self.users.get))
        self.assertTrue(change.layout.hold.is_file())

    def test_activation_rejects_changed_private_files(self):
        change, prepared = self.transition()
        folder = self.output / ("roster-" + change.revision)
        for path in (
            folder / "clinic.json",
            folder / "prewarm.list",
            folder / "assignments/342.json",
            change.layout.config / "clinic.json",
        ):
            original = path.read_bytes()
            if path.name == "prewarm.list":
                path.write_bytes(b"".join(reversed(original.splitlines(keepends=True))))
            elif path.name == "clinic.json":
                data = activation.decode(original)
                next(iter(data["bindings"].values()))["secret"] = "edited"
                path.write_text(json.dumps(data))
            else:
                path.write_bytes(original.replace(b"Reporting", b"Different"))
            with self.subTest(file=path.name), self.assertRaises(ValueError):
                change.prepare(self.site)
            path.write_bytes(original)
        (folder / "assignments/extra.json").symlink_to(folder / "clinic.json")
        with self.assertRaises(ValueError):
            change.prepare(self.site)
        self.assertFalse(change.layout.hold.exists())
        self.assertEqual(change.layout.read(self.site), prepared[1])

    def test_candidate_network_owners_must_match_all_three_routes(self):
        _, (_, _, new, _) = self.transition()
        nonce = "e" * 32
        peers = {}
        owners = {}
        for d in new.desks.values():
            peer = new.site.for_desk(d).peer_prefix + "-guests"
            peers[peer] = d.peer
            uid = new.access["bindings"][asset(d)]["google_id"]
            owners[peer] = hashlib.sha256(f"{nonce}:{peer}:{uid}".encode()).hexdigest()
        report = {
            "profile": new.site.fingerprint(),
            "ip": "100.100.1.1",
            "nonce": nonce,
            "peers": peers,
            "owners": owners,
        }
        new.routes(report)
        first, second, third = peers
        for update in (
            {"ip": peers[third]},
            {"profile": self.site.fingerprint()},
            {"owners": {**owners, second: owners[first]}},
            {"peers": {**peers, third: peers[second]}},
        ):
            with self.assertRaises(ValueError):
                new.routes(report | update)

    def test_candidate_power_permission_clone_and_drain(self):
        _, (_, _, new, _) = self.transition()
        state = {"status": "stopped"}
        permissions = {"VM.Audit": 1, "VM.GuestAgent.Audit": 1, "VM.PowerMgmt": 1}
        api = Mock()

        def read(method, path):
            self.assertEqual(method, "GET")
            if path.startswith("/access/permissions?path="):
                return {path.split("=")[1]: permissions}
            if path.endswith("/config"):
                return employees.provider().api.request(method, path)
            return state

        api.request.side_effect = read
        new.stopped(api)
        for data, edit in (
            (permissions, {"VM.PowerMgmt": 0}),
            (state, {"status": "running"}),
            (self.hardware[342], {"uuid": str(uuid4())}),
        ):
            with patch.dict(data, edit), self.assertRaises(ValueError):
                new.stopped(api)
