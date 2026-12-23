"""One account, two VMs. Exercise the actual broker with private temporary files."""

import hashlib
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import uuid4

from test_workspace import ENTRY, LOCAL, PROXY, request

from access import policy, refresh, suspension
from broker import assignment
from broker.assign import check_application, write
from broker.handoff import Handoff
from broker.workspace import Workspace
from launcher.access_check import AccessCheck
from maintenance.identity import asset
from pilot import deployment, manager, roster
from proxmox import prewarm
from proxmox.desktop import ApplicationDesktop


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assignments = self.root / "assignments"
        self.assignments.mkdir()
        self.holds = self.root / "maintenance"
        self.holds.mkdir()
        self.enterContext(
            patch.multiple(
                policy,
                OWNER=os.getuid(),
                SUSPENSIONS=self.root,
                SNAPSHOT=self.root / "approved",
            )
        )
        self.enterContext(patch.object(policy, "now", return_value=100))
        self.uid = "123456"
        host = "office.example.invalid"
        self.office = ApplicationDesktop(
            **{
                **asdict(LOCAL),
                "host": host,
                "vmid": 2112,
                "uuid": str(uuid4()),
                "peer": "100.71.1.5",
            },
            application="Billing & Reports",
            owner=ApplicationDesktop.binding(host, self.uid),
        )
        self.third = replace(
            LOCAL,
            email="other@example.invalid",
            host="another.example.invalid",
            peer="100.71.1.6",
            vmid=2113,
            uuid=str(uuid4()),
        )
        self.office_file = self.assignments / "office.json"
        write(self.office_file, self.office)
        write(self.assignments / "clinic.json", LOCAL)
        write(self.assignments / "other.json", self.third)
        self.desks = assignment.directory(self.assignments, ENTRY)
        self.routes = {asset(d): PROXY for d in self.desks.values()}
        self.enterContext(
            patch.object(policy, "proxy_source", side_effect=self.routes.get)
        )
        self.rows = {
            asset(d): {
                "google_id": self.uid if d.email == LOCAL.email else "55",
                "policy": "google",
            }
            for d in self.desks.values()
        }
        self.owner = {
            "primaryEmail": LOCAL.email,
            "id": self.uid,
            "archived": False,
            "suspended": False,
            "isEnrolledIn2Sv": True,
            "isEnforcedIn2Sv": True,
        }
        self.reader = Mock(
            side_effect={
                self.uid: self.owner,
                "55": {**self.owner, "id": "55", "primaryEmail": self.third.email},
            }.get
        )
        self.approve()
        self.provider = Mock()
        self.provider.ready.return_value = True
        self.handoff = Handoff(
            {
                "server": "https://clinic.example.invalid",
                "bindings": {
                    asset(d): {
                        "google_id": self.rows[asset(d)]["google_id"],
                        "client_id": "test-" + str(d.vmid),
                        "uuid": str(uuid4()),
                        "secret": "private",
                    }
                    for d in (LOCAL, self.third)
                },
            },
            {"provider": {"role": "user", "scopes": roster.SCOPES}},
        )
        self.app = Workspace(
            ENTRY,
            PROXY,
            self.desks,
            {"proxmox": self.provider},
            self.holds,
            self.assignments,
            protected=True,
            embedded=True,
            handoff=self.handoff,
        )

    def approve(self):
        refresh.publish(
            policy.SNAPSHOT, 100, refresh.decisions(self.desks, self.rows, self.reader)
        )

    def entry(self, desk=LOCAL, **env):
        return request(
            self.app,
            desk,
            "/",
            HTTP_HOST=ENTRY,
            REMOTE_ADDR=PROXY,
            REQUEST_METHOD="GET",
            **env,
        )

    def guest(self, desk, **env):
        call = Mock()
        self.app(
            {
                "REQUEST_METHOD": "POST",
                "REMOTE_ADDR": desk.peer,
                "HTTP_X_DOD_ASSET": asset(desk),
                "PATH_INFO": "/guest-access",
                **env,
            },
            call,
        )
        status, headers = call.call_args.args
        return int(status.split()[0]), dict(headers)

    def test_interrupted_roster_change_denies_all_grants(self):
        flag = self.holds / "roster.pending"
        flag.symlink_to(self.root / "missing")
        self.assertEqual(self.entry()[0], 403)
        self.assertEqual(self.guest(self.office, HTTP_X_DOD_APPLICATION="1")[0], 503)
        self.assertEqual(self.app.refusal(LOCAL), "503 Service Unavailable")
        flag.unlink()
        self.assertEqual(self.entry()[0], 200)

    def test_choices_match_account_and_never_start_on_get(self):
        self.assertEqual(self.reader.call_count, 2)
        status, headers, body = self.entry(QUERY_STRING="vmid=999&host=untrusted")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(body.count(b"<a href="), 2)
        self.assertEqual(body.count(b'target="_blank" rel="noopener noreferrer"'), 2)
        self.assertEqual(body.count(b'aria-describedby="launch-note"'), 2)
        self.assertIn(b"opens in a new tab", body)
        for d in (LOCAL, self.office):
            self.assertIn(f"https://{d.host}/workspace".encode(), body)
        self.assertIn(b"Billing &amp; Reports", body)
        for private in (
            self.third.host,
            LOCAL.email,
            self.uid,
            LOCAL.uuid,
            self.office.peer,
            "untrusted",
            "<script",
        ):
            self.assertNotIn(private.encode(), body)
        self.assertEqual(
            self.entry(self.third)[1]["Location"],
            f"https://{self.third.host}/workspace",
        )
        self.assertEqual(
            self.entry(HTTP_X_NETBIRD_USER="other-user@example.invalid")[0], 403
        )
        self.provider.ready.assert_not_called()
        resp = request(
            self.app, self.office, "/", REMOTE_ADDR=PROXY, REQUEST_METHOD="GET"
        )
        self.assertIn(b'data-application="Billing &amp; Reports"', resp[2])
        self.assertIn(b"<title>Billing &amp; Reports</title>", resp[2])
        self.assertIn("camera=()", resp[1]["Permissions-Policy"])

    def test_local_capacity_denial_is_private_and_ready_never_wakes(self):
        self.provider.api.host = "localhost"
        self.provider.starts = {}
        self.provider.api.request.return_value = {"status": "stopped"}
        self.provider.ready.return_value = False
        with (
            patch.object(prewarm, "RECEIPT", self.root / "loaded"),
            prewarm.start_lock(),
        ):
            status, headers, body = request(self.app, self.office, REMOTE_ADDR=PROXY)
            self.assertEqual((status, headers["Retry-After"], body), (429, "15", b""))
            self.provider.ready.assert_not_called()
            self.assertEqual(
                request(self.app, self.office, "/ready", REMOTE_ADDR=PROXY)[0], 202
            )
            self.provider.ready.assert_called_once_with(self.office, False)
            self.routes.pop(asset(self.office))
            self.assertEqual(request(self.app, self.office, REMOTE_ADDR=PROXY)[0], 403)

    def test_direct_links_isolated_and_independent_wakes(self):
        for changes in (
            {"HTTP_X_NETBIRD_USER": self.third.email},
            {"HTTP_HOST": self.third.host},
            {"HTTP_ORIGIN": "https://" + LOCAL.host},
            {"REMOTE_ADDR": LOCAL.peer},
        ):
            self.assertEqual(
                request(self.app, self.office, **{"REMOTE_ADDR": PROXY, **changes})[0],
                403,
            )
        self.provider.ready.assert_not_called()
        barrier = Barrier(2, timeout=2)

        def wake(desk, start):
            self.assertTrue(start)
            barrier.wait()
            return True

        self.provider.ready.side_effect = wake
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [
                pool.submit(
                    request, self.app, d, REMOTE_ADDR=PROXY, QUERY_STRING="vmid=2113"
                )
                for d in (LOCAL, self.office)
            ]
            self.assertEqual([f.result()[0] for f in tasks], [204, 204])
        self.assertEqual(
            {c.args[0] for c in self.provider.ready.call_args_list},
            {LOCAL, self.office},
        )

    def test_overlapping_or_renamed_grants_fail_closed(self):
        for change in (
            {"email": LOCAL.email.upper()},
            {"vmid": LOCAL.vmid},
            {"uuid": LOCAL.uuid},
            {"peer": LOCAL.peer},
            {"host": LOCAL.host},
        ):
            self.office_file.unlink()
            write(self.office_file, replace(self.office, **change))
            with self.assertRaises(ValueError):
                assignment.directory(self.assignments, ENTRY)
        self.office_file.unlink()
        write(self.office_file, replace(self.office, application="Another function"))
        self.assertEqual(request(self.app, self.office, REMOTE_ADDR=PROXY)[0], 403)
        self.assertEqual(self.entry()[1]["Location"], f"https://{LOCAL.host}/workspace")

    def test_group_loss_mid_wake_and_account_suspension(self):
        def withdraw(*_):
            self.routes.pop(asset(self.office))
            return True

        self.provider.ready.side_effect = withdraw
        self.assertEqual(request(self.app, self.office, REMOTE_ADDR=PROXY)[0], 403)
        self.assertEqual(self.entry()[1]["Location"], f"https://{LOCAL.host}/workspace")
        self.assertEqual(self.guest(self.office, HTTP_X_DOD_APPLICATION="1")[0], 403)
        self.routes[asset(self.office)] = PROXY
        self.routes.pop(asset(LOCAL))
        self.assertEqual(
            self.entry()[1]["Location"], f"https://{self.office.host}/workspace"
        )
        self.routes[asset(LOCAL)] = PROXY
        bindings = self.root / "bindings"
        roster.save(bindings, {"bindings": self.rows})
        with patch.multiple(
            suspension, ASSIGNMENTS=self.assignments, BINDINGS=bindings
        ):
            _, uid, marker = suspension.find(LOCAL.email)
            self.assertEqual(uid, self.uid)
            marker.touch()
        self.assertEqual(self.entry()[0], 403)
        for desk in (LOCAL, self.office):
            self.assertEqual(
                request(self.app, desk, "/access", REMOTE_ADDR=PROXY)[0], 403
            )
        self.assertEqual(self.entry(self.third)[0], 302)
        marker.unlink()
        self.owner["suspended"] = True
        self.approve()
        self.assertEqual(self.entry()[0], 403)

    def test_secondary_application_has_no_clinical_grant(self):
        headers = {"HTTP_X_DOD_APPLICATION": "1", "HTTP_X_DOD_PROXY_CHECK": PROXY}
        status, reply = self.guest(self.office, **headers)
        self.assertEqual(status, 204)
        self.assertEqual(reply["X-DOD-Application"], "1")
        self.assertNotIn("X-DOD-Signin", reply)
        self.assertEqual(self.guest(LOCAL, **headers)[0], 403)
        self.assertEqual(self.guest(self.office)[0], 403)
        for denied in (
            {"HTTP_X_DOD_ASSET": asset(LOCAL)},
            {"HTTP_X_DOD_CLIENT": "test"},
            {"HTTP_X_DOD_PROXY_CHECK": self.third.peer},
            {"PATH_INFO": "/guest-handoff"},
        ):
            self.assertEqual(self.guest(self.office, **(headers | denied))[0], 403)
        for path in ("/signin", "/callback", "/complete", "/approved", "/bind"):
            self.assertEqual(
                request(self.app, self.office, path, REMOTE_ADDR=PROXY)[0], 403
            )
        with (
            patch("launcher.access_check.ssl.create_default_context"),
            patch("http.client.HTTPSConnection") as connection,
        ):
            check = AccessCheck(PROXY, asset(self.office), "ca.pem", application=True)
            self.assertEqual(check.claim("session", "server", "client"), (403, b""))
            connection.assert_not_called()
            response = connection.return_value.getresponse.return_value
            response.status = 204
            response.getheader.side_effect = reply.get
            self.assertTrue(check.check(PROXY))
            del reply["X-DOD-Application"]
            self.assertFalse(check.check(PROXY))
        self.rows[asset(self.office)]["google_id"] = "99"
        self.reader.side_effect = lambda uid: {**self.owner, "id": uid}
        self.approve()
        self.assertEqual(request(self.app, self.office, REMOTE_ADDR=PROXY)[0], 403)

    def test_new_application_requires_an_isolated_pinned_guest(self):
        settings = [
            f"DOD_APPLICATION={self.office.application}",
            f"DOD_HOST={self.office.peer}",
            "DOD_MEDIA=browser",
            "DOD_INTERFACE=wt0",
            "DOD_ACCESS=directory",
            "DOD_EMBEDDED_PROXY=1",
            "DOD_HANDOFF=0",
            "DOD_URL=https://reports.example.invalid/",
        ]
        guest = self.enterContext(patch.object(deployment, "load")).return_value

        def check(lines):
            check_application(self.office, lines, self.root, root=self.root)

        for name in ("manager", "manager-ca.pem"):
            file = self.root / name
            file.write_text("fixture")
            file.chmod(0o600)
        check(settings)
        guest.require_desk.assert_called_once_with(self.office)
        guest.require_desk.side_effect = ValueError("wrong VM")
        with self.assertRaises(ValueError):
            check(settings)
        guest.require_desk.side_effect = None
        for invalid in (
            settings[1:],
            settings + ["DOD_HANDOFF=1"],
            settings[:-1] + ["DOD_URL=https://reports.example.invalid/?secret=test"],
            settings[:-2] + ["DOD_HANDOFF=1", settings[-1]],
        ):
            with self.assertRaises(ValueError):
                check(invalid)
        clinical = self.root / "srv/dod-web/staff/.dod-handoff"
        clinical.parent.mkdir(parents=True)
        clinical.touch()
        with self.assertRaises(ValueError):
            check(settings)
        clinical.unlink()
        file.chmod(0o644)
        with self.assertRaises(ValueError):
            check(settings)

    def test_profile_and_manager_bind_both_desktops_without_second_client(self):
        cfg = deployment.load(
            Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
        )
        ip = next(
            str(i)
            for i in cfg.subnet.hosts()
            if str(i) not in (cfg.gateway, cfg.guest_ip, cfg.frontend_ip)
        )
        app = deployment.Application(
            "office", self.office.vmid, ip, self.office.application, "Office employees"
        )
        cfg = replace(
            cfg,
            zone="example.invalid",
            domain="unit.example.invalid",
            desktop="clinic-room",
            assignment="https",
            vmid=LOCAL.vmid,
            additional_desktops=(app,),
        )
        file = self.root / "deployment"
        roster.save(file, cfg.settings())
        self.assertEqual(deployment.load(file), cfg)
        self.enterContext(patch.object(assignment, "PROFILE", file))
        self.enterContext(patch.object(deployment, "load", return_value=cfg))
        self.assertIsNone(cfg.plan()["desktops"][1]["callback"])
        with self.assertRaises(ValueError):
            cfg.profiles()[1].callback()
        report = {
            "profile": cfg.fingerprint(),
            "nonce": "a" * 32,
            "peers": {},
            "owners": {},
        }
        grants = {}
        for desk, member in zip((LOCAL, self.office), cfg.profiles(), strict=True):
            host = member.assigned("desktop")
            owner = (
                {"owner": ApplicationDesktop.binding(host, self.uid)}
                if member.application
                else {}
            )
            current = replace(desk, node=cfg.node, host=host, **owner)
            grants[current.grant] = current
            peer = member.peer_prefix + "-guests"
            report["peers"][peer] = current.peer
            report["owners"][peer] = hashlib.sha256(
                f"{report['nonce']}:{peer}:{self.uid}".encode()
            ).hexdigest()
        access = {
            "bindings": {asset(d): self.rows[asset(LOCAL)] for d in grants.values()}
        }
        clinical = {
            "server": cfg.origin("clinic"),
            "bindings": {
                asset(grants[LOCAL.email]): {
                    "client_id": cfg.provider_client,
                    "google_id": self.uid,
                }
            },
        }
        with (
            patch.object(manager, "identity_records", return_value=(access, clinical)),
            patch.object(policy, "subject", return_value=self.uid),
        ):
            self.assertEqual(
                manager.matched_assets(cfg, grants, report, audit=True),
                set(access["bindings"]),
            )
            clinical["bindings"][asset(current)] = {
                "client_id": "wrong",
                "google_id": self.uid,
            }
            with self.assertRaises(ValueError):
                manager.matched_assets(cfg, grants, report, audit=True)
