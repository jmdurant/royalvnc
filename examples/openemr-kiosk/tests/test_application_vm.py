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
from unittest.mock import Mock, patch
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


class CredentialingGuestTests(unittest.TestCase):
    def setUp(self):
        self.site = replace(
            deployment.load(ROOT / "pilot/deployment.example.json"),
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        row = deployment.Credentialing(
            "review",
            197,
            "10.26.0.9",
            "new-review-client",
            "Reviewers",
            deployment.CREDENTIALING,
        )
        self.proposed = replace(self.site, additional_desktops=(row,))
        self.member = self.proposed.profiles()[-1]
        self.desk = roster.candidate_types(self.proposed)[0](
            email="reviewer@example.invalid",
            host=self.member.assigned("desktop"),
            peer="100.77.10.9",
            proxy="100.77.10.3",
            vmid=row.vmid,
            uuid=str(uuid4()),
            node=self.site.node,
        )
        self.manager = "100.77.10.1"
        self.row = {
            "peer": self.desk.peer,
            "proxy": self.desk.proxy,
            "uuid": self.desk.uuid,
            "registration": "prepare",
        }
        self.binding = {
            "client_id": row.provider_client,
            "clinic_access": row.clinic_access,
            "google_id": "910",
        }
        self.records = SimpleNamespace(
            desks={self.desk.grant: self.desk},
            clinic={"bindings": {asset(self.desk): self.binding}},
            access={
                "bindings": {
                    asset(self.desk): {"google_id": "910"},
                    "other": {"google_id": "800"},
                }
            },
        )

    def test_requires_separate_directory_identity_and_assigned_role(self):
        target = TOOL["target"]
        with self.assertRaises(ValueError):
            target(self.site, self.proposed, "review")
        self.assertEqual(
            target(self.site, self.proposed, "review", clinical=True), self.member
        )

        def selected():
            return vm.selected(self.records, self.member, self.row, self.manager)

        self.assertEqual(selected(), self.desk)
        for wrong in (
            {"clinic_access": ""},
            {"client_id": self.site.provider_client},
            {"google_id": "800"},
        ):
            with patch.dict(self.binding, wrong), self.assertRaises(ValueError):
                selected()
        others = self.records.access["bindings"]["other"]
        with patch.dict(others, google_id="910"), self.assertRaises(ValueError):
            selected()
        del self.row["registration"]
        with self.assertRaises(ValueError):
            selected()

    def test_guest_receives_no_broker_credential_or_status_page(self):
        files = bundle.checked(bundle.sources(ROOT, clinical=True), clinical=True)
        release = {
            "mount": "/another/path/",
            "service": "relay",
            "archive": "f" * 64,
            "tree": "c" * 64,
            "size": 150,
        }
        data, checks = vm.payload(
            files,
            self.member,
            self.desk,
            b"public-ca",
            self.manager,
            b"public-leaf",
            release,
        )
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            rows = {k: archive.extractfile(k).read() for k in archive.getnames()}
        self.assertEqual(
            set(rows) - set(files),
            {
                "https.service",
                "config",
                "manager",
                "manager-ca.pem",
                "server.crt",
                "pilot/deployment.json",
                "assignment.json",
            },
        )
        self.assertNotIn("pilot/application_status.html", rows)
        self.assertNotIn(b"DOD_APPLICATION=", rows["config"])
        self.assertIn(b"DOD_HANDOFF=1\n", rows["config"])
        self.assertIn(b"DOD_URL=http://127.0.0.1:8765/another/path/\n", rows["config"])
        self.assertEqual(checks[3], release["tree"])
        self.assertEqual(checks[7], release["archive"])
        self.assertEqual(len(checks), 10)
        self.assertTrue(
            manager.installed_kind(self.member, {"state": {"release": release}})
        )
        self.assertFalse(manager.installed_kind(self.member, {"state": {}}))
        with self.assertRaises(ValueError):
            bundle.checked(bundle.sources(ROOT), clinical=True)

    def test_chunked_delivery_verifies_all_bytes_before_transfer(self):
        data = b"a" * (2**20 + 1)
        release = {"size": len(data), "archive": vm.sha(data)}
        with patch.object(vm.enroll_guest, "guest") as send:
            with self.assertRaises(ValueError):
                vm.transfer(self.member, self.desk, release, b"X" + data[1:])
            send.assert_not_called()
            vm.transfer(self.member, self.desk, release, data)
            self.assertEqual([c.args[3] for c in send.call_args_list], ["0", "1048576"])
            self.assertEqual(
                b"".join(c.kwargs["data"] for c in send.call_args_list), data
            )

    def test_mounted_archive_rejects_escape_duplicate_link_and_wrong_path(self):
        paths = [
            "index.html",
            "main.dart.js",
            "main.dart.wasm",
            ".dod-handoff",
            "assets/assets/config.json",
        ]

        def archive(extra=None):
            output = io.BytesIO()
            with tarfile.open(fileobj=output, mode="w:gz") as tar:
                for name in paths:
                    entry = tarfile.TarInfo("clinical/" + name)
                    entry.size = 1
                    tar.addfile(entry, io.BytesIO(b"X"))
                if extra:
                    tar.addfile(extra)
            return output.getvalue()

        good = archive()
        release = bundle.web_release(good, "/clinical/")
        self.assertEqual(
            release["tree"],
            bundle.digest({"clinical/" + p: vm.sha(b"X") for p in paths}),
        )
        with self.assertRaises(ValueError):
            bundle.web_release(good, "/other/")
        link = tarfile.TarInfo("clinical/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "index.html"
        for item in (
            link,
            tarfile.TarInfo("clinical/index.html"),
            tarfile.TarInfo("clinical/../root"),
            tarfile.TarInfo("outside"),
            tarfile.TarInfo("/clinical/a"),
        ):
            with self.subTest(item.name), self.assertRaises(ValueError):
                bundle.web_release(archive(item), "/clinical/")

    def test_assigned_credentialing_relay_stops_when_roster_is_restored(self):
        proxy = Mock()
        proxy.poll.return_value = None
        net = Mock(member=self.member, staged=False, proxies=[proxy])
        with (
            patch.object(network, "check_link"),
            patch.object(network, "check_listeners"),
            patch.object(network, "notify"),
            patch.object(network.signal, "signal"),
            patch.object(network.threading, "Event") as event,
            patch.object(
                network.deployment, "load", side_effect=[self.proposed, self.site]
            ) as read,
        ):
            event.return_value.wait.return_value = False
            with self.assertRaisesRegex(ValueError, "Credentialing route withdrawn"):
                network.serve(net)
            self.assertEqual(read.call_count, 2)
            net.start_relays.assert_called_once_with(network.services(net))
            net.stop_relays.assert_called_once_with()

    def test_staged_credentialing_network_cannot_reach_clinic(self):
        from pilot import guest_network

        self.records.site = self.proposed
        self.records.fingerprint = lambda: "a" * 64
        before = SimpleNamespace(site=self.site)
        revision = "7" * 24
        receipt = {
            "state": {"roster": self.records.fingerprint(), "revision": revision}
        }
        args = (before, self.records, self.member.desktop, revision)
        with (
            patch.object(manager, "application_boot", return_value=(receipt, {})),
            patch.object(network, "private", return_value=receipt) as saved,
        ):
            net, pin = network.application_pin(*args)
            self.assertEqual(pin["uuid"], self.desk.uuid)
            self.assertEqual(pin["member"], self.member.fingerprint())
            self.assertTrue(net.staged)
            port = self.member.controller_port
            self.assertEqual(network.services(net), [(port, f"127.0.0.1:{port}")])
            assigned = guest_network.GuestNetwork(self.proposed, self.member.desktop)
            self.assertEqual(
                network.services(assigned)[1],
                (
                    self.member.clinic_port,
                    str(network.CLINIC / f"{self.desk.vmid}.sock"),
                ),
            )
            listen = f"LISTEN 0 32 {self.member.gateway}:{port} 0.0.0.0:*"
            with patch.object(network, "output", return_value=listen) as read:
                network.check_listeners(net)
                with self.assertRaises(ValueError):
                    network.check_listeners(assigned)
                read.return_value += "\n" + listen.replace(
                    f":{port} ", f":{self.member.clinic_port} "
                )
                with self.assertRaises(ValueError):
                    network.check_listeners(net)
                network.check_listeners(assigned)
            for field, value in (
                ("clinic_access", ""),
                ("client_id", "wrong"),
                ("google_id", "wrong"),
            ):
                with (
                    patch.dict(self.binding, {field: value}),
                    self.assertRaises(ValueError),
                ):
                    network.application_pin(*args)
            saved.return_value = {}
            with self.assertRaises(ValueError):
                network.application_pin(*args)
