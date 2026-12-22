"""Commission the exact reviewed secondary guest without copying clinical data."""

import io
import json
import runpy
import tarfile
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from maintenance.identity import asset
from pilot import application_bundle as bundle
from pilot import application_vm as vm
from pilot import deployment, manager, roster
from pilot import secondary_network as network
from proxmox.desktop import ApplicationDesktop

ROOT = Path(__file__).resolve().parents[1]
TOOL = runpy.run_path(str(ROOT / "pilot/commission-status"))


class ApplicationGuestTests(unittest.TestCase):
    def setUp(self):
        base = deployment.load(ROOT / "pilot/deployment.example.json")
        self.site = replace(
            base,
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        row = deployment.Application(
            "info", 192, "10.26.0.4", "Review & status", "Team"
        )
        self.proposed = replace(self.site, additional_desktops=(row,))
        self.member = self.proposed.profiles()[-1]
        host = self.member.assigned("desktop")
        self.desk = roster.candidate_types(self.proposed)[1](
            email="sample@example.invalid",
            host=host,
            peer="100.77.10.2",
            proxy="100.77.10.3",
            vmid=row.vmid,
            uuid=str(uuid4()),
            node=self.site.node,
            application=row.application,
            owner=ApplicationDesktop.binding(host, "1234"),
        )
        self.manager = "100.77.10.1"
        self.row = {
            "peer": self.desk.peer,
            "proxy": self.desk.proxy,
            "uuid": self.desk.uuid,
        }
        self.records = SimpleNamespace(
            desks={self.desk.grant: self.desk},
            clinic={"bindings": {}},
            access={"bindings": {asset(self.desk): {"google_id": "1234"}}},
        )

    def test_verified_application_network_survives_assignment_without_repinning(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(network, "CLONES", root))
        self.records.site = self.proposed
        self.records.fingerprint = lambda: "c" * 64
        rev = "a" * 24
        pin = {"vmid": self.desk.vmid, "uuid": self.desk.uuid, "config": "b" * 64}
        installation = {
            "state": {
                "revision": rev,
                "roster": self.records.fingerprint(),
                "asset": asset(self.desk),
            },
            "sources": "d" * 64,
        }
        folder = root / str(self.desk.vmid)
        folder.mkdir(mode=0o700)
        roster.save(folder / "clone.json", pin)
        manager.record_application_boot(
            folder, self.member, self.desk, pin, installation
        )
        before = SimpleNamespace(site=self.site)
        args = (before, self.records, self.member.desktop, rev)
        net, staged = network.application_pin(*args)
        self.assertEqual(net.member, self.member)
        self.assertFalse(staged["lab"])
        with (
            patch("broker.assignment.directory", return_value=self.records.desks),
            patch.object(
                deployment.Deployment,
                "require_assignments",
                return_value={self.desk.grant: self.member},
            ),
        ):
            self.assertEqual(
                network.resolve(self.proposed, self.member.desktop, False)[1], staged
            )
        for label, revision in (
            (self.site.desktop, rev),
            (self.member.desktop, "0" * 24),
        ):
            with self.assertRaises(ValueError):
                network.application_pin(before, self.records, label, revision)
        with (
            patch.dict(self.records.clinic["bindings"], {asset(self.desk): {}}),
            self.assertRaises(ValueError),
        ):
            network.application_pin(*args)
        with (
            patch.object(self.records, "fingerprint", return_value="e" * 64),
            self.assertRaises(ValueError),
        ):
            network.application_pin(*args)
        (folder / "verified-boot.json").unlink()
        with self.assertRaises(FileNotFoundError):
            network.application_pin(*args)

    def test_staged_lookup_refuses_any_change_to_an_assigned_vm(self):
        member = self.member
        vmid = str(member.vmid)
        pin = {
            "lab": False,
            "member": member.fingerprint(),
            "label": member.desktop,
            "uuid": self.desk.uuid,
            "site": self.proposed.fingerprint(),
        }
        rev = "a" * 24
        with (
            patch.object(
                network.deployment, "load", return_value=self.site
            ) as installed,
            patch.object(network.socket, "gethostname", return_value=self.site.node),
            patch.object(
                network,
                "private",
                side_effect=lambda path: (
                    pin.copy()
                    if path.parent == network.PINS
                    else {"state": {"revision": rev}}
                ),
            ),
            patch.object(network, "verify_clone") as check,
            patch.object(
                network,
                "staged",
                return_value=(SimpleNamespace(member=member), pin.copy()),
            ) as staged,
        ):
            self.assertEqual(network.load(vmid).member, member)
            staged.assert_called_once_with(self.site, member.desktop, rev)
            for k, v in (
                ("site", "wrong"),
                ("uuid", str(uuid4())),
                ("member", "other"),
            ):
                with patch.dict(pin, {k: v}), self.assertRaises(ValueError):
                    network.load(vmid)
            installed.return_value = self.proposed
            staged.reset_mock()
            with patch.dict(pin, {"site": "wrong"}), self.assertRaises(ValueError):
                network.load(vmid)
            staged.assert_not_called()
            check.assert_called_once()

    def test_one_append_only(self):
        target = TOOL["target"]
        self.assertEqual(target(self.site, self.proposed, "info"), self.member)
        for original, proposed, label in [
            (self.site, self.site, self.site.desktop),
            (self.site, self.proposed, self.site.desktop),
            (self.site, self.proposed, "missing"),
            (self.site, replace(self.proposed, manager="other-manager"), "info"),
            (
                self.site,
                replace(
                    self.site,
                    additional_desktops=(
                        deployment.Desktop(
                            "info", 192, "10.26.0.4", "different", "Team"
                        ),
                    ),
                ),
                "info",
            ),
        ]:
            with self.assertRaises(ValueError):
                target(original, proposed, label)

    def test_assignment_requires_own_guest_peer_and_owner(self):
        def select():
            return vm.selected(self.records, self.member, self.row, self.manager)

        self.assertEqual(select(), self.desk)
        for value in (
            {"uuid": str(uuid4())},
            {"proxy": self.manager},
            {"peer": "100.77.10.7"},
            {"registration": "prepare"},
        ):
            with patch.dict(self.row, value), self.assertRaises(ValueError):
                select()
        for ip in (self.desk.peer, self.desk.proxy):
            with self.assertRaises(ValueError):
                vm.selected(self.records, self.member, self.row, ip)
        with (
            patch.dict(self.records.clinic["bindings"], {asset(self.desk): {}}),
            self.assertRaises(ValueError),
        ):
            select()
        with (
            patch.dict(
                self.records.access["bindings"][asset(self.desk)], google_id="4444"
            ),
            self.assertRaises(ValueError),
        ):
            select()

    def test_dedicated_application_and_no_operator_material(self):
        files = bundle.checked(bundle.sources(ROOT))
        data, checks = vm.payload(
            files, self.member, self.desk, b"public-ca", self.manager, b"public-leaf"
        )
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            self.assertTrue(all(f.isfile() and not f.mode & 0o077 for f in archive))
            rows = {k: archive.extractfile(k).read() for k in archive.getnames()}
        self.assertEqual(
            set(rows) - set(files),
            {
                "index.html",
                "config",
                "manager",
                "manager-ca.pem",
                "server.crt",
                "pilot/deployment.json",
                "assignment.json",
            },
        )
        self.assertNotIn("server.key", rows)
        self.assertEqual(
            deployment.parse(json.loads(rows["pilot/deployment.json"])), self.member
        )
        self.assertEqual(json.loads(rows["assignment.json"])["uuid"], self.desk.uuid)
        self.assertIn(b"DOD_HANDOFF=0\n", rows["config"])
        self.assertIn(b"DOD_ACCESS=directory\n", rows["config"])
        self.assertIn(b"Review &amp; status", rows["index.html"])
        for word in (
            self.desk.email,
            self.desk.peer,
            self.site.provider_client,
            self.desk.owner,
            "/* STATUS */",
        ):
            self.assertNotIn(word.encode(), rows["index.html"])
        self.assertEqual(checks[:3], [asset(self.desk), self.manager, self.desk.peer])
        self.assertEqual(
            checks[3:],
            [
                vm.sha(rows[k])
                for k in ("index.html", "server.crt", "manager-ca.pem", "config")
            ],
        )

    def test_refuse_changed_or_extra_tools(self):
        data = bundle.sources(ROOT)
        for key in ("../escape", "server.key", "clinic.json"):
            with self.assertRaises(ValueError):
                bundle.checked({**data, key: "YQ=="})
        for val in ("", "!"):
            with patch.dict(data, start=val), self.assertRaises(ValueError):
                bundle.checked(data)
        del data["start"]
        with self.assertRaises(ValueError):
            bundle.checked(data)

    def test_verify_boot_does_not_reinstall(self):
        files = bundle.checked(bundle.sources(ROOT))
        with (
            patch.object(vm.enrollment, "wait_ready"),
            patch.object(vm.enroll_guest, "execute", return_value="checked") as run,
            patch.object(vm, "install") as install,
        ):
            vm.verify(
                files,
                self.member,
                self.desk,
                b"ca",
                self.manager,
                b"cert",
                "client",
                "pin",
            )
            install.assert_not_called()
            self.assertEqual(
                run.call_args.kwargs["data"], files["pilot/check-status-guest"]
            )
            run.return_value = "installed"
            with self.assertRaises(ValueError):
                vm.verify(
                    files,
                    self.member,
                    self.desk,
                    b"ca",
                    self.manager,
                    b"cert",
                    "client",
                    "pin",
                )
