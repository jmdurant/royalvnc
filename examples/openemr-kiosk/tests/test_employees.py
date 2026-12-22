"""Check assignment lifecycle with isolated files and no real identity provider."""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from access import policy, refresh, suspension
from broker.assignment import directory
from maintenance.identity import asset
from pilot import admin_inventory, employees, roster
from proxmox import prewarm


class RosterTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        markers = self.root / "suspended"
        markers.mkdir(mode=0o700)
        self.enterContext(
            patch.multiple(
                policy,
                OWNER=os.getuid(),
                SUSPENSIONS=markers,
                SNAPSHOT=self.root / "unused",
            )
        )
        self.employee = []
        self.machines = []
        self.google = {}
        for n in (1, 2):
            uid = str(n)
            email = f"account{n}@example.invalid"
            host = f"clinic-station-{n}.example.invalid"
            self.google[uid] = {
                "id": uid,
                "primaryEmail": email,
                "suspended": False,
                "archived": False,
                "isEnrolledIn2Sv": True,
                "isEnforcedIn2Sv": True,
            }
            self.employee.append(
                {
                    "email": email,
                    "google_id": uid,
                    "warm": True,
                    "registration": {
                        "client": f"staff-{n}",
                        "staffEmail": email,
                        "uuid": str(uuid4()),
                        "secret": f"unique-synthetic-{n}",
                        "callback": f"https://{host}/workspace/callback",
                    },
                }
            )
            self.machines.insert(
                0,
                {
                    "host": host,
                    "peer": f"100.81.0.{10 + n}",
                    "proxy": "100.81.0.3",
                    "node": "mgt",
                    "vmid": n + 1300,
                    "uuid": str(uuid4()),
                },
            )
        self.kw = {
            "entry": "workspace.example.invalid",
            "proxy": "100.81.0.1",
            "profile": {
                "provider": {
                    "role": "user",
                    "scopes": [*roster.SCOPES, "offline_access"],
                }
            },
            "lookup": self.google.get,
        }

    def build(self):
        return roster.stage(
            self.root,
            server="https://clinic.example.invalid",
            machines=self.machines,
            employees=self.employee,
            **self.kw,
        )

    def test_reverse_order_and_reproducible_version(self):
        first = self.build()
        self.employee.reverse()
        other = self.build()
        self.assertNotEqual(first, other)
        desks = directory(first / "assignments", self.kw["entry"])
        for d in desks.values():
            self.assertEqual(
                d.host, "clinic-station-" + str(d.vmid - 1300) + ".example.invalid"
            )
        for f in (
            "clinic.json",
            "access.json",
            "assignments/1301.json",
            "assignments/1302.json",
        ):
            self.assertEqual((first / f).stat().st_mode & 0o777, 0o600)
            self.assertEqual((first / f).read_bytes(), (other / f).read_bytes())
        self.assertEqual(
            len(
                prewarm.select(desks, (first / "prewarm.list").read_text().splitlines())
            ),
            2,
        )
        self.assertNotIn("synthetic", (first / "access.json").read_text())
        self.assertNotIn("account", (first / "prewarm.list").read_text())

    def test_no_partial_assignment_when_one_approval_fails(self):
        row = self.google["2"]
        for name, value in (
            ("archived", True),
            ("suspended", True),
            ("primaryEmail", self.employee[0]["email"]),
            ("isEnrolledIn2Sv", False),
            ("isEnforcedIn2Sv", False),
            ("id", "1"),
        ):
            with (
                self.subTest(field=name),
                patch.dict(row, {name: value}),
                self.assertRaises(ValueError),
            ):
                self.build()
        with (
            patch.dict(self.kw, lookup=Mock(side_effect=TimeoutError)),
            self.assertRaises(TimeoutError),
        ):
            self.build()
        self.assertEqual([p.name for p in self.root.iterdir()], ["suspended"])

    def test_application_roster_has_one_clinical_registration_per_account(self):
        first = self.employee[0]
        app = {
            **self.machines[0],
            "vmid": 1401,
            "host": "reports.example.invalid",
            "peer": "100.80.9.77",
            "uuid": str(uuid4()),
        }
        self.machines.append(app)
        person = {
            "email": first["email"],
            "google_id": first["google_id"],
            "application": "Reporting",
            "host": app["host"],
            "warm": True,
        }
        self.employee.append(person)
        for bad in (
            {"registration": first["registration"]},
            {"google_id": "2"},
            {"application": "openemr"},
            {"application": "<script>"},
            {"host": "other.example.invalid"},
        ):
            with patch.dict(person, bad), self.assertRaises(ValueError):
                self.build()
        current = self.build()
        desks = directory(current / "assignments", self.kw["entry"])
        self.assertEqual(len(desks), 3)
        target = desks[first["email"], app["host"]]
        clinic = roster.private(current / "clinic.json")
        access = roster.private(current / "access.json")
        self.assertNotIn(asset(target), clinic["bindings"])
        self.assertEqual(len(clinic["bindings"]), 2)
        employees.preserve(desks, self.machines, self.employee, access, clinic)
        with (
            patch.dict(person, {"application": "Different"}),
            self.assertRaises(ValueError),
        ):
            employees.preserve(desks, self.machines, self.employee, access, clinic)
        warm = prewarm.select(
            desks, (current / "prewarm.list").read_text().splitlines()
        )
        self.assertIn(target, warm)
        self.check_account_controls(current, desks, access, clinic, warm)
        moved = roster.retire(current, key=asset(target), **self.kw)
        remaining = directory(moved / "assignments", None)
        self.assertEqual(list(remaining), [self.employee[1]["email"]])
        self.assertEqual(len(roster.private(moved / "access.json")["bindings"]), 1)

    def check_account_controls(self, current, desks, access, clinic, warm):
        boot = self.root / "boot"
        boot.write_text(str(uuid4()))
        self.enterContext(
            patch.multiple(
                suspension,
                BOOT=boot,
                ASSIGNMENTS=current / "assignments",
                BINDINGS=current / "access.json",
            )
        )
        self.enterContext(patch.object(policy, "now", return_value=100))
        log = self.enterContext(patch.object(admin_inventory, "syslog"))
        self.enterContext(
            patch.multiple(
                employees,
                STAGING=self.root,
                settings=lambda: (self.kw["entry"], self.kw["proxy"]),
                read_loaded=lambda *_: self.kw["profile"],
                reader=lambda: self.google.get,
            )
        )
        email = self.employee[0]["email"]
        initial = json.dumps([access, clinic], sort_keys=True)
        bindings = access["bindings"]
        refresh.publish(
            policy.SNAPSHOT, 100, refresh.decisions(desks, bindings, self.google.get)
        )
        ref = admin_inventory.account_ref(desks, bindings, email)
        self.assertTrue(all(policy.allowed(asset(d)) for d in desks.values()))

        def execute(action, account=ref):
            return admin_inventory.apply_access(
                {"action": action, "account": account, "operation": "c" * 24},
                desks,
                bindings,
                clinic,
                warm,
            )

        with self.assertRaises(ValueError):
            execute("stage-removal")
        with self.assertRaises(ValueError):
            execute("restore")
        with self.assertRaises(ValueError):
            execute("suspend", "a" * 64)
        self.assertEqual(execute("suspend"), {"count": 2})
        for desk in desks.values():
            self.assertEqual(policy.allowed(asset(desk)), desk.email != email)
        for action in ("suspend", "stage-removal"):
            with self.assertRaises(ValueError):
                execute(action)
        updated = admin_inventory.account_ref(desks, bindings, email)
        self.assertNotEqual(ref, updated)
        with (
            patch.dict(self.google["2"], isEnforcedIn2Sv=False),
            self.assertRaises(ValueError),
        ):
            execute("stage-removal", updated)
        self.assertEqual(list(self.root.glob("roster-*")), [current])
        result = execute("stage-removal", updated)
        self.assertEqual(result["count"], 2)
        successor = self.root / result["roster"]
        self.assertEqual(
            list(directory(successor / "assignments", None)),
            [self.employee[1]["email"]],
        )
        self.assertEqual(len((successor / "prewarm.list").read_text().splitlines()), 1)
        self.assertEqual(json.dumps([access, clinic], sort_keys=True), initial)
        self.assertEqual(directory(current / "assignments", None), desks)
        self.assertNotIn("@", str(log.syslog.call_args_list))
        self.assertIn("result=" + result["roster"], str(log.syslog.call_args_list))

    def test_reject_collisions_and_wrong_destinations(self):
        first, second = self.employee
        a, b = first["registration"], second["registration"]
        m, n = self.machines
        for row, changes in (
            (a, {"staffEmail": second["email"]}),
            (a, {"callback": b["callback"]}),
            (a, {"callback": a["callback"] + "?next"}),
            (a, {"client": b["client"]}),
            (a, {"secret": b["secret"]}),
            (a, {"uuid": b["uuid"]}),
            (first, {"google_id": second["google_id"]}),
            (first, {"warm": 1}),
            (m, {"uuid": n["uuid"]}),
            (m, {"proxy": n["peer"]}),
            (m, {"peer": self.kw["proxy"]}),
            (m, {"host": n["host"]}),
            (m, {"peer": n["peer"]}),
            (
                self.kw["profile"]["provider"],
                {"scopes": roster.SCOPES + ["user/Patient.write"]},
            ),
        ):
            with (
                self.subTest(fields=changes.keys()),
                patch.dict(row, changes),
                self.assertRaises(ValueError),
            ):
                self.build()
        self.assertFalse(list(self.root.glob("roster-*")))

    def test_removal_requires_suspension_and_preserves_neighbor_and_source(self):
        current = self.build()
        desks = directory(current / "assignments", None)
        first = desks[self.employee[0]["email"]]
        second = desks[self.employee[1]["email"]]
        key = asset(first)
        with self.assertRaises(FileNotFoundError):
            roster.retire(current, key=key, **self.kw)
        marker = policy.suspension("1")
        roster.save(marker, {"asset": asset(second)})
        with self.assertRaises(ValueError):
            roster.retire(current, key=key, **self.kw)
        marker.write_text(json.dumps({"asset": key}))
        successor = roster.retire(current, key=key, **self.kw)
        self.assertEqual(
            directory(successor / "assignments", None), {second.email: second}
        )
        for name in ("clinic.json", "access.json"):
            original = roster.private(current / name)["bindings"]
            self.assertEqual(len(original), 2)
            self.assertEqual(
                roster.private(successor / name)["bindings"],
                {asset(second): original[asset(second)]},
            )
        self.assertTrue(marker.is_file())
        with self.assertRaises(ValueError):
            roster.retire(successor, key=asset(second), **self.kw)

    def test_private_inputs_and_absent_warmup(self):
        for person in self.employee:
            person["warm"] = False
        version = self.build()
        self.assertFalse((version / "prewarm.list").exists())
        source = version / "access.json"
        link = self.root / "link"
        link.symlink_to(source)
        with self.assertRaises(ValueError):
            roster.private(link)
        source.chmod(0o640)
        with self.assertRaises(ValueError):
            roster.private(source)
        source.chmod(0o600)
        source.write_text('{"bindings":1,"bindings":2}')
        with self.assertRaises(ValueError):
            roster.private(source)

    def test_existing_employee_and_vm_cannot_be_replaced_during_onboarding(self):
        current = self.build()
        desks = directory(current / "assignments", None)
        access = roster.private(current / "access.json")
        clinic = roster.private(current / "clinic.json")
        employees.preserve(desks, self.machines, self.employee, access, clinic)
        for row, change in (
            (self.machines[0], {"uuid": str(uuid4())}),
            (self.employee[0], {"google_id": "999"}),
            (self.employee[1], {"email": "new@example.invalid"}),
            (
                self.employee[1]["registration"],
                {"callback": self.employee[0]["registration"]["callback"]},
            ),
            (self.employee[1]["registration"], {"secret": "replacement"}),
        ):
            with (
                self.subTest(fields=change.keys()),
                patch.dict(row, change),
                self.assertRaises(ValueError),
            ):
                employees.preserve(desks, self.machines, self.employee, access, clinic)
        with self.assertRaises(ValueError):
            employees.preserve(desks, self.machines, self.employee[:1], access, clinic)

    def test_manager_checks_real_inventory_and_removes_only_a_suspended_mapping(self):
        stage = self.root / "versions"
        source = self.root / "request.json"
        for row in self.machines:
            row["node"] = os.uname().nodename
        roster.save(
            source,
            {
                "server": "https://clinic.example.invalid",
                "employees": self.employee,
                "machines": self.machines,
            },
        )
        self.enterContext(patch.multiple(employees, STAGING=stage, CONFIG=self.root))
        self.enterContext(
            patch.object(employees.deployment, "MANAGER", self.root / "no-profile")
        )
        self.enterContext(
            patch.object(
                employees, "settings", return_value=(self.kw["entry"], self.kw["proxy"])
            )
        )
        self.enterContext(
            patch.object(
                employees.peer_tls,
                "read",
                return_value=json.dumps(self.kw["profile"]).encode(),
            )
        )
        self.enterContext(
            patch.object(employees, "reader", return_value=self.google.get)
        )
        self.enterContext(patch.object(employees, "provider"))
        inventory = {m["vmid"]: m for m in self.machines}
        self.enterContext(
            patch.object(
                employees,
                "clone_uuid",
                side_effect=lambda _, node, vmid: inventory[vmid]["uuid"],
            )
        )
        tunnel = self.enterContext(
            patch.object(employees, "tunnel_ip", return_value="100.81.0.99")
        )
        with self.assertRaises(ValueError):
            employees.stage(str(source), False)
        self.assertFalse(stage.exists())
        tunnel.side_effect = lambda _, path: inventory[int(path.split("/")[-1])]["peer"]
        active = employees.stage(str(source), False)
        members = directory(active / "assignments", None)
        key = asset(members[self.employee[0]["email"]])
        roster.save(policy.suspension("1"), {"asset": key})
        with self.assertRaises(ValueError):
            employees.stage(str(source), False)
        with patch.object(employees.sys, "stdin", io.StringIO(key + "\n")):
            successor = employees.stage(active.name, True)
        self.assertEqual(
            set(directory(successor / "assignments", None)), {self.employee[1]["email"]}
        )
        self.assertEqual(len(list(stage.iterdir())), 2)
        with self.assertRaises(ValueError):
            employees.stage("../" + active.name, True)

    def test_audit_uses_only_read_calls_and_masks_identities(self):
        current = self.build()
        desks = directory(current / "assignments", None)
        access = roster.private(current / "access.json")
        clinic = roster.private(current / "clinic.json")
        rows = (current / "prewarm.list").read_text().splitlines()
        pve = Mock()
        pve.api.host = "localhost"
        pve.api.request.return_value = {
            "status": "running",
            "mem": 128 * prewarm.MIB,
            "maxmem": 1024 * prewarm.MIB,
            "cpus": 2,
        }
        self.enterContext(patch.object(os, "uname", return_value=Mock(nodename="mgt")))
        self.enterContext(patch.object(prewarm, "resources", return_value=(3000, 4)))
        pve.ready.return_value = True
        roster.save(
            policy.suspension("1"), {"asset": asset(desks[self.employee[0]["email"]])}
        )
        self.enterContext(
            patch.object(
                employees,
                "clone_uuid",
                side_effect=lambda api, node, vmid: next(
                    d.uuid for d in desks.values() if d.vmid == vmid
                ),
            )
        )
        self.enterContext(patch.object(policy, "subject", return_value="2"))
        self.enterContext(patch.object(prewarm, "eligible", return_value=True))

        def audit():
            return employees.inventory(
                desks,
                access,
                clinic,
                self.kw["profile"],
                self.kw["entry"],
                self.kw["proxy"],
                rows,
                pve,
            )

        self.assertEqual(
            audit(),
            {
                "assigned": 2,
                "approved": 1,
                "suspended": 1,
                "unavailable": 0,
                "running": 2,
                "selected": 2,
                "eligible": 1,
                "warm": 1,
                "capacity": {
                    "available_mib": 3000,
                    "reserve_mib": 1024,
                    "max_running": 8,
                    "startable": 0,
                    "deferred": 0,
                },
            },
        )
        pve.ready.assert_called_once_with(desks[self.employee[1]["email"]], False)
        with patch.object(employees, "CONFIG", self.root):
            holds = self.root / "maintenance"
            holds.mkdir()
            for other in ("roster.pending", "0" * 64):
                (holds / other).touch()
            self.assertEqual(employees.active_holds(desks), 0)
            (holds / asset(next(iter(desks.values())))).symlink_to("missing")
            self.assertEqual(employees.active_holds(desks), 1)
        self.assertTrue(
            all(call.args[0] == "GET" for call in pve.api.request.call_args_list)
        )
        rows[0] = rows[0].split()[0] + " " + "0" * 64
        with self.assertRaises(ValueError):
            audit()
        del access["bindings"][asset(next(iter(desks.values())))]
        with self.assertRaises(ValueError):
            audit()
