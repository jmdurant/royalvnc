"""Read-only application plan against the original Google desktop and guest."""

import base64
import hashlib
import json
import runpy
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from maintenance.identity import asset
from netbird import access_trial, application_access, enroll, proxy_check
from netbird import application_route as controller
from pilot import application_route as operator
from pilot import deployment, roster
from proxmox.desktop import ApplicationDesktop


class RouteTests(unittest.TestCase):
    def setUp(self):
        base = deployment.load(
            Path(deployment.__file__).with_name("deployment.example.json")
        )
        self.before = replace(
            base,
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        self.after = replace(
            self.before,
            additional_desktops=(
                deployment.Application("files", 376, "10.26.0.4", "Documents", "Team"),
            ),
        )
        self.app = self.after.profiles()[-1]
        self.group = {
            "DOD frontend": "front",
            "DOD guests": "guests",
            "DOD broker": "broker",
            "DOD users": "general",
            self.before.tester_group: "one",
        }
        self.connector = "google-test"
        self.uid = "123456789012345678901"
        payload = (
            bytes([10, len(self.uid)])
            + self.uid.encode()
            + bytes([18, len(self.connector)])
            + self.connector.encode()
        )
        self.user = {
            "id": base64.urlsafe_b64encode(payload).rstrip(b"=").decode(),
            "auto_groups": ["general", "one"],
            "status": "active",
            "role": "user",
            "idp_id": self.connector,
            "is_service_user": False,
            "is_blocked": False,
            "pending_approval": False,
        }
        self.users = [self.user]
        self.peers = []
        ids = {}
        for i, (m, role) in enumerate(
            (
                (self.before, "frontend"),
                (self.before, "broker"),
                (self.before, "guests"),
                (self.app, "guests"),
            ),
            1,
        ):
            name = m.peer_prefix + "-" + role
            group = "DOD " + role
            peer = {
                "name": name,
                "id": "peer" + str(i),
                "connected": role != "guests",
                "ip": f"100.70.20.{i}",
                "groups": [{"id": self.group[group], "name": group}],
                "approval_required": False,
                "user_id": "",
                "login_expired": False,
                "ephemeral": False,
                "ssh_enabled": False,
                "local_flags": dict(enroll.GUEST_FLAGS),
            }
            self.peers.append(peer)
            ids[role if role != "guests" else name] = peer["id"]
        self.services = proxy_check.service_specs(
            ids, self.group, deployment=self.before
        )
        for i, s in enumerate(self.services):
            s.update(
                id=str(i),
                proxy_cluster=self.before.domain,
                terminated=False,
                private=False,
                listen_port=0,
                port_auto_assigned=False,
            )
            for target in s["targets"]:
                target["options"] = {}
        self.nonce = "d" * 32
        peer = self.peers[2]
        name = peer["name"]
        self.source = {
            "nonce": self.nonce,
            "peers": {name: peer["ip"]},
            "owners": {
                name: hashlib.sha256(
                    f"{self.nonce}:{name}:{self.uid}".encode()
                ).hexdigest()
            },
            "profile": self.before.fingerprint(),
            "ip": "100.70.20.90",
        }

    def plan(self, nonce="a" * 32, reviewer=None):
        return controller.plan(
            self.before,
            self.after,
            self.group,
            self.users,
            self.connector,
            self.peers,
            self.services,
            self.source,
            nonce,
            reviewer=reviewer,
        )

    def test_offline_inventory_still_requires_both_guests_stopped(self):
        args = self.before, self.after, self.group, self.peers, self.services
        with patch.dict(self.peers[0], connected=False):
            with self.assertRaises(ValueError):
                controller.inventory(*args)
            controller.inventory(*args, offline_restore=True)
        for peer in self.peers[2:]:
            with patch.dict(peer, connected=True), self.assertRaises(ValueError):
                controller.inventory(*args, offline_restore=True)

    def test_access_drill_rejects_a_routed_container_before_login(self):
        cid = "a" * 64
        info = {
            "Id": cid,
            "Name": "/dod-offline-" + "b" * 24,
            "HostConfig": {
                "NetworkMode": "none",
                "PortBindings": {},
                "LogConfig": {"Type": "none"},
            },
            "State": {"Running": True},
        }
        with patch.object(access_trial.subprocess, "check_output") as run:
            for field, value in (
                ("NetworkMode", "bridge"),
                ("PortBindings", {"80/tcp": []}),
                ("LogConfig", {"Type": "local"}),
            ):
                with (
                    patch.dict(info["HostConfig"], {field: value}),
                    self.subTest(field=field),
                    self.assertRaises(ValueError),
                ):
                    run.return_value = json.dumps([info]).encode()
                    access_trial.channel(cid)
            self.assertEqual(run.call_count, 3)
            run.return_value = json.dumps([info]).encode()
            request = access_trial.channel(cid)
            for path in (
                "/api/users",
                "/oauth2/authorize\r\nHeader",
                "//elsewhere.invalid",
            ):
                with self.assertRaises(ValueError):
                    request(path)
            self.assertEqual(run.call_count, 4)

    def prepare_review(self):
        self.group[self.app.tester_group] = "two"
        self.user["auto_groups"].append("two")
        ids = {"broker": "peer2", **{p["name"]: p["id"] for p in self.peers[2:]}}
        spec = proxy_check.service_specs(ids, self.group, deployment=self.after)[-1]
        service = {**self.services[-1], **spec, "id": "retained"}
        for target in service["targets"]:
            target["options"] = {}
        self.services.append(service)
        self.before = self.after
        review = deployment.Credentialing(
            "review",
            377,
            "10.26.0.5",
            "review-client",
            "Reviewers",
            deployment.CREDENTIALING,
        )
        self.after = replace(
            self.before, additional_desktops=(*self.before.additional_desktops, review)
        )
        self.app = self.after.profiles()[-1]
        self.peers.append(
            dict(
                self.peers[3],
                name=self.app.peer_prefix + "-guests",
                id="peer5",
                ip="100.70.20.5",
            )
        )
        identifier = (
            base64.urlsafe_b64encode(b"\x0a\x03999\x12\x0bgoogle-test")
            .decode()
            .rstrip("=")
        )
        self.users.append(dict(self.user, id=identifier, auto_groups=[]))
        return hashlib.sha256(b"999").hexdigest()

    def prepare_review_plan(self):
        subject = self.prepare_review()
        self.users[0]["email"] = "clinician@example.invalid"
        self.users[1]["email"] = "reviewer@example.invalid"
        peer = self.peers[3]
        self.source["profile"] = self.before.fingerprint()
        self.source["peers"][peer["name"]] = peer["ip"]
        self.source["owners"][peer["name"]] = hashlib.sha256(
            f"{self.nonce}:{peer['name']}:{self.uid}".encode()
        ).hexdigest()
        return {
            "subject": subject,
            "address": hashlib.sha256(self.users[1]["email"].encode()).hexdigest(),
            "state": "unassigned",
            "registration": "f" * 64,
        }

    def test_independent_route_review_checks_identity_before_and_after_sign_in(self):
        reviewer = self.prepare_review_plan()
        person = self.users.pop()
        with self.assertRaises(ValueError):
            self.plan()
        with self.assertRaises(ValueError):
            self.plan(reviewer=reviewer)
        missing = dict(reviewer, state="absent")
        result = self.plan(reviewer=missing)
        self.assertEqual(result["application_peer"], self.peers[4]["ip"])
        self.assertNotIn(reviewer["subject"], json.dumps(result))
        self.assertNotIn(person["email"], json.dumps(result))
        self.users.append(person)
        with self.assertRaises(ValueError):
            self.plan(reviewer=missing)
        self.assertEqual(result, self.plan(reviewer=reviewer))
        pending = dict(reviewer, state="pending-approval")
        with self.assertRaises(ValueError):
            self.plan(reviewer=pending)
        with patch.dict(
            person, is_blocked=True, status="blocked", pending_approval=True
        ):
            self.assertEqual(result, self.plan(reviewer=pending))
            with self.assertRaises(ValueError):
                self.plan(reviewer=reviewer)
        with (
            patch.dict(person, is_blocked=True, status="blocked"),
            self.assertRaises(ValueError),
        ):
            self.plan(reviewer=pending)
        with self.assertRaises(ValueError):
            operator.review(
                SimpleNamespace(cfg=self.before, local=True), self.after, "a" * 24
            )

    def test_independent_route_review_rejects_mixed_accounts_and_duplicate_email(self):
        reviewer = self.prepare_review_plan()
        person = self.users[1]
        for row, change in (
            (self.user, {"email": person["email"].upper()}),
            (person, {"email": "unrelated@example.invalid"}),
            (person, {"idp_id": "other"}),
            (person, {"role": "admin"}),
            (person, {"is_service_user": True}),
            (person, {"auto_groups": ["general"]}),
            (self.source["owners"], {self.peers[3]["name"]: "0" * 64}),
            (self.source["peers"], {self.peers[3]["name"]: self.peers[4]["ip"]}),
            (reviewer, {"state": "blocked"}),
            (reviewer, {"subject": hashlib.sha256(self.uid.encode()).hexdigest()}),
            (self.peers[4], {"connected": True}),
        ):
            with (
                self.subTest(change=list(change)),
                patch.dict(row, change),
                self.assertRaises(ValueError),
            ):
                self.plan(reviewer=reviewer)
        self.users.append(person.copy())
        with self.assertRaises(ValueError):
            self.plan(reviewer=reviewer)

    def test_manager_compares_review_with_clinic_client_and_existing_user(self):
        reviewer = self.prepare_review_plan()
        claim = self.plan(reviewer=reviewer)
        clinical, application = roster.candidate_types(self.after)
        desks = {}
        bindings = {}
        for i, m in enumerate(self.after.profiles()):
            host = m.assigned("desktop")
            kind = application if m.application else clinical
            fields = (
                {
                    "application": m.application,
                    "owner": ApplicationDesktop.binding(host, self.uid),
                }
                if m.application
                else {}
            )
            d = kind(
                email=self.users[1 if m.clinic_access else 0]["email"],
                host=host,
                node=m.node,
                vmid=m.vmid,
                uuid=str(uuid4()),
                peer=self.peers[i + 2]["ip"],
                proxy=self.peers[0]["ip"],
                **fields,
            )
            desks[i] = d
            bindings[asset(d)] = {"google_id": "999" if i == 2 else self.uid}
        before = SimpleNamespace(
            site=self.before,
            desks={k: desks[k] for k in (0, 1)},
            access={"bindings": bindings},
        )
        after = SimpleNamespace(
            site=self.after,
            desks=desks,
            access={"bindings": bindings},
            client_pins=lambda site: {self.app.desktop: "f" * 64},
        )

        def match():
            return operator.reviewer_match(before, after, claim, "a" * 32, reviewer)

        self.assertIs(match(), desks[2])
        for row, change in (
            (reviewer, {"registration": "0" * 64}),
            (reviewer, {"address": "0" * 64}),
            (claim, {"tester": "0" * 64}),
            (claim, {"application_peer": desks[0].peer}),
            (bindings[asset(desks[1])], {"google_id": "999"}),
            (bindings[asset(desks[2])], {"google_id": self.uid}),
        ):
            with patch.dict(row, change), self.assertRaises(ValueError):
                match()

    def cycle(self, change=None, *, scenario=None, reviewer=False):
        import copy
        from contextlib import redirect_stderr
        from io import StringIO

        groups, services, users = copy.deepcopy((self.group, self.services, self.users))
        selected = users[-1] if reviewer else users[0]
        calls = []
        states = []

        def api(path, method="GET", body=None):
            if method == "GET":
                if path == enroll.PEERS:
                    return self.peers
                if path == access_trial.GROUPS:
                    return [{"name": name, "id": gid} for name, gid in groups.items()]
                if path == access_trial.SERVICES:
                    return services
                self.assertEqual(path, access_trial.USERS)
                return users
            calls.append((method, path))
            if method == "POST" and path == access_trial.GROUPS:
                self.assertEqual(body, {"name": self.app.tester_group, "peers": []})
                groups[self.app.tester_group] = "extra"
                return {**body, "id": "extra"}
            if method == "POST" and path == access_trial.SERVICES:
                new = {**services[-1], **body, "id": "created"}
                for target in new["targets"]:
                    target["options"] = {}
                if change == "route":
                    new["targets"][-1]["target_id"] = self.peers[2]["id"]
                services.append(new)
                return new
            if method == "PUT":
                self.assertEqual(path, access_trial.USERS + "/" + selected["id"])
                self.assertEqual(
                    body,
                    {
                        "role": "user",
                        "is_blocked": False,
                        "auto_groups": body["auto_groups"],
                    },
                )
                selected.update(body)
                if change == "blocked":
                    users[0]["is_blocked"] = True
                if change == "withdrawal":
                    users[0]["auto_groups"] = ["general", "one", "extra"]
            elif path == access_trial.SERVICES + "/created":
                services.pop()
            elif path == access_trial.GROUPS + "/extra":
                del groups[self.app.tester_group]
            else:
                self.fail("Unexpected operation")

        stream = StringIO()

        def owners(groups, subject, granted):
            self.assertEqual(subject, "999" if reviewer else self.uid)
            states.append(granted)

        def check():
            args = (api, self.before, self.after, self.connector)
            folder = Path(tmp).resolve()
            if scenario:
                scenario(args, folder, owners, calls, groups, services, users)
            else:
                for withdraw in (False, True):
                    access_trial.change(*args, folder, owners, withdraw=withdraw)

        with redirect_stderr(stream), tempfile.TemporaryDirectory() as tmp:
            if change:
                with self.assertRaises(ValueError):
                    check()
            else:
                check()
        self.assertNotIn(self.user["id"], stream.getvalue())
        self.assertNotIn(self.app.tester_group, stream.getvalue())
        return calls, states

    def test_separate_reviewer_grant_and_withdrawal_only_change_that_user(self):
        subject = self.prepare_review()

        def run(args, folder, owners, calls, groups, services, users):
            for withdraw in (False, True):
                access_trial.change(
                    *args, folder, owners, withdraw=withdraw, subject=subject
                )
                self.assertEqual(users[0], self.user)
                self.assertEqual(
                    users[1]["auto_groups"], [] if withdraw else ["extra", "general"]
                )
                receipt = (folder / "access.json").read_text()
                for value in (self.uid, subject, users[1]["id"]):
                    self.assertNotIn(value, receipt)
                if not withdraw:
                    for row, values in (
                        (users[0], ["general", "one", "two", "extra"]),
                        (users[0], ["general", "one"]),
                        (users[1], ["extra"]),
                        (users[1], ["general", "extra", "one"]),
                    ):
                        with (
                            patch.dict(row, auto_groups=values),
                            self.assertRaises(ValueError),
                        ):
                            access_trial.change(
                                *args, folder, owners, withdraw=True, subject=subject
                            )
                    self.assertEqual(len(calls), 3)
            self.assertEqual(groups, self.group)
            self.assertEqual(services, self.services)

        calls, _ = self.cycle(scenario=run, reviewer=True)
        self.assertEqual(
            [m for m, p in calls], ["POST", "POST", "PUT", "PUT", "DELETE", "DELETE"]
        )

    def test_refuse_unverified_reviewer_before_creating_a_group(self):
        subject = self.prepare_review()

        def run(args, folder, owners, calls, groups, services, users):
            def refuse(value):
                with self.assertRaises(ValueError):
                    access_trial.change(
                        *args, folder, owners, withdraw=False, subject=value
                    )

            for value in (
                None,
                "0" * 64,
                hashlib.sha256(self.uid.encode()).hexdigest(),
            ):
                refuse(value)
            for attrs in (
                {"role": "admin"},
                {"pending_approval": True},
                {"is_blocked": True},
                {"is_service_user": True},
                {"idp_id": "other"},
                {"auto_groups": ["one"]},
            ):
                with patch.dict(users[1], attrs):
                    refuse(subject)
            users.append(dict(users[1]))
            refuse(subject)
            self.assertFalse(calls)
            self.assertFalse((folder / "access.json").exists())

        self.cycle(scenario=run, reviewer=True)

    def test_withdraw_before_delete_and_only_touch_the_added_records(self):
        calls, states = self.cycle()
        self.assertEqual(
            [c[0] for c in calls], ["POST", "POST", "PUT", "PUT", "DELETE", "DELETE"]
        )
        self.assertEqual(
            [c[1] for c in calls[-2:]],
            [access_trial.SERVICES + "/created", access_trial.GROUPS + "/extra"],
        )
        self.assertEqual(states, [False, False, False, True, True, False, False, False])

    def test_rehearsal_stops_on_wrong_route_or_unexpected_grant(self):
        for change, count in (("route", 2), ("blocked", 3), ("withdrawal", 4)):
            with self.subTest(change=change):
                calls, _ = self.cycle(change)
                self.assertEqual(len(calls), count)

    def transition(self, args, folder, owners, *, withdraw=False, review="a" * 64):
        return application_access.advance(
            *args, review, folder, owners, lambda label: None, withdraw=withdraw
        )

    def test_resume_and_undo_after_each_write_without_replaying_it(self):
        for limit in range(1, 7):

            def run(args, folder, owners, calls, groups, services, users, limit=limit):
                for index in range(limit):
                    self.assertFalse(
                        self.transition(args, folder, owners, withdraw=index >= 3)
                    )
                receipt = folder / "access.json"
                self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
                self.assertNotIn(self.user["id"], receipt.read_text())
                self.assertNotIn(self.uid, receipt.read_text())
                with self.assertRaises(ValueError):
                    self.transition(
                        args, folder, owners, withdraw=True, review="b" * 64
                    )
                self.assertEqual(len(calls), limit)
                for _ in range(4):
                    if self.transition(args, folder, owners, withdraw=True):
                        break
                self.assertEqual(groups, self.group)
                self.assertEqual(services, self.services)
                self.assertEqual(users, self.users)
                self.assertTrue(self.transition(args, folder, owners, withdraw=True))
                with self.assertRaises(ValueError):
                    self.transition(args, folder, owners)
                self.assertEqual(len(calls), 2 * min(limit, 3))

            with self.subTest(interrupted_after=limit):
                self.cycle(scenario=run)

    def test_unknown_create_response_cannot_authorize_adoption_by_name(self):
        for lost in (1, 2):

            def run(args, folder, owners, calls, groups, services, users, lost=lost):
                def interrupted(path, method="GET", body=None):
                    result = args[0](path, method, body)
                    if method == "POST" and len(calls) == lost:
                        raise TimeoutError()
                    return result

                with self.assertRaises(TimeoutError):
                    for _ in range(lost):
                        self.transition((interrupted, *args[1:]), folder, owners)
                for withdraw in (True, False):
                    with self.assertRaises(ValueError):
                        self.transition(args, folder, owners, withdraw=withdraw)
                self.assertEqual(len(calls), lost)

            with self.subTest(lost=lost):
                self.cycle(scenario=run)

    def test_resume_refuses_changed_identity_peer_or_route_and_never_regrants(self):
        def run(args, folder, owners, calls, groups, services, users):
            for _ in range(3):
                self.assertFalse(self.transition(args, folder, owners))
            self.assertTrue(self.transition(args, folder, owners))
            for row, changed in (
                (self.peers[0], {"ip": "100.70.20.28"}),
                (self.peers[-1], {"connected": True}),
                (users[0], {"is_blocked": True}),
                (users[0], {"auto_groups": ["general", "one"]}),
                (groups, {self.app.tester_group: "other"}),
                (services[-1], {"id": "replacement"}),
                (services[0], {"id": "new"}),
            ):
                with patch.dict(row, changed), self.assertRaises(ValueError):
                    self.transition(args, folder, owners)
            users.append({**users[0], "id": "other-user", "auto_groups": ["extra"]})
            with self.assertRaises(ValueError):
                self.transition(args, folder, owners, withdraw=True)
            self.assertEqual(len(calls), 3)

        self.cycle(scenario=run)

    def test_refuse_untrusted_or_locked_receipt_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            with (
                application_access.journal(folder),
                self.assertRaises(BlockingIOError),
                application_access.journal(folder),
            ):
                self.fail("concurrent operator")
            folder.chmod(0o755)
            with self.assertRaises(ValueError), application_access.journal(folder):
                self.fail("readable directory")
            folder.chmod(0o700)
            (folder / "access.json").symlink_to(folder / "missing")
            with self.assertRaises(ValueError), application_access.journal(folder):
                self.fail("linked journal")

    def test_route_plan_is_bound_to_current_services_and_uses_fresh_comparisons(self):
        first = self.plan()
        second = self.plan("f" * 32)
        self.assertNotEqual(first["tester"], second["tester"])
        self.assertEqual(first["service_plan"], second["service_plan"])
        self.assertEqual(first["active"], self.source)
        self.assertNotIn(self.uid, json.dumps(first))
        self.assertNotIn(self.user["id"], json.dumps(first))
        with patch.dict(self.services[0], id="replaced"):
            self.assertNotEqual(first["service_plan"], self.plan()["service_plan"])
        with patch.dict(self.peers[3], ip="100.70.20.24"):
            self.assertNotEqual(first["service_plan"], self.plan()["service_plan"])

    def test_blocked_or_ambiguous_tester_and_changed_peers_stop_the_review(self):
        for row, changes in (
            (self.group, {self.app.tester_group.upper(): "conflict"}),
            (self.user, {"is_blocked": True}),
            (self.user, {"pending_approval": True}),
            (self.user, {"auto_groups": ["one", "extra", "general"]}),
            (self.user, {"idp_id": "another"}),
            (self.user, {"id": "missing"}),
            (self.peers[3], {"connected": True}),
            (self.peers[3], {"ip": self.peers[2]["ip"]}),
            (self.peers[3]["local_flags"], {"disable_firewall": True}),
            (self.services[1]["targets"][1], {"target_id": self.peers[3]["id"]}),
            (self.services[1]["targets"][1], {"options": {"skip_tls_verify": True}}),
            (self.services[0], {"listen_port": 443}),
            (self.source, {"owners": {}}),
        ):
            with (
                self.subTest(change=list(changes)),
                patch.dict(row, changes),
                self.assertRaises(ValueError),
            ):
                self.plan()
        self.users.append(self.user.copy())
        with self.assertRaises(ValueError):
            self.plan()

    def test_clinic_owner_must_match_offline_application_and_google_account(self):
        clinical, application = roster.candidate_types(self.after)

        def desk(m, kind, ip, **kwargs):
            return kind(
                email="tester@example.invalid",
                host=m.assigned("desktop"),
                node=m.node,
                vmid=m.vmid,
                uuid=str(uuid4()),
                peer=ip,
                proxy=self.peers[0]["ip"],
                **kwargs,
            )

        first = desk(self.before, clinical, self.peers[2]["ip"])
        second = desk(
            self.app,
            application,
            self.peers[3]["ip"],
            application=self.app.application,
            owner=ApplicationDesktop.binding(self.app.assigned("desktop"), self.uid),
        )

        def records(site, desks):
            return SimpleNamespace(
                site=site,
                desks={d.grant: d for d in desks},
                access={"bindings": {asset(d): {"google_id": self.uid} for d in desks}},
                clinic={"bindings": {asset(first): {}}},
            )

        before = records(self.before, [first])
        after = records(self.after, [first, second])
        claim = self.plan()

        def match():
            return operator.peer_match(before, after, claim, "a" * 32)

        self.assertIs(match(), second)
        for row, changes in (
            (claim, {"application_peer": first.peer}),
            (claim, {"frontend": "100.70.20.99"}),
            (claim, {"tester": self.plan("d" * 32)["tester"]}),
            (after.clinic["bindings"], {asset(second): {}}),
            (after.access["bindings"][asset(second)], {"google_id": "123"}),
        ):
            with patch.dict(row, changes), self.assertRaises(ValueError):
                match()

    def test_roster_change_rechecks_review_and_suppresses_private_failures(self):
        cli = runpy.run_path(
            str(Path(deployment.__file__).with_name("activate-roster"))
        )
        digest = "a" * 64
        with patch.object(operator, "review", return_value=digest) as review:

            def check(value):
                cli["verify_route_plan"](None, self.after, "a" * 24, value)

            check(digest)
            with self.assertRaises(cli["PreflightFailure"]):
                check("b" * 64)
            review.side_effect = ValueError("private operator error")
            with self.assertRaises(cli["PreflightFailure"]) as failed:
                check(digest)
            self.assertNotIn("private operator error", str(failed.exception))
