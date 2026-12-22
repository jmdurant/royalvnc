"""Read-only application plan against the original Google desktop and guest."""

import base64
import hashlib
import json
import runpy
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from maintenance.identity import asset
from netbird import application_route as controller
from netbird import enroll, proxy_check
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

    def plan(self, nonce="a" * 32):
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
        )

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
