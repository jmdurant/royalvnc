"""Commissioning safeguards for additional application VMs."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from pilot import deployment, secondary_network
from pilot import guest_network as network
from proxmox import provision


class SecondaryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        primary = deployment.load(
            Path(deployment.__file__).with_name("deployment.example.json")
        )
        app = deployment.Application(
            "reports", 3456, "10.26.0.4", "Reporting", "Report users"
        )
        self.site = replace(
            primary,
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
            additional_desktops=(app,),
        )
        self.member = network.secondary(self.site, app.desktop)
        self.net = network.clone_network(self.member)
        self.net["net0"] = "virtio=BC:24:11:12:34:02,bridge=" + self.member.bridge
        self.path = self.root / "site.json"
        self.path.write_text(json.dumps(self.site.settings()))
        self.path.chmod(0o600)
        self.args = SimpleNamespace(
            site=self.path,
            desktop=app.desktop,
            node=self.site.node,
            template=self.site.template,
            vmid=app.vmid,
            pool="lab",
            apply=True,
            ssh_public_key=None,
        )
        self.enterContext(
            patch.object(provision, "admin_key", return_value="ssh-ed25519 fixture")
        )

    def test_only_configured_secondary(self):
        for label in (self.site.desktop, "other"):
            with self.subTest(label=label), self.assertRaises(ValueError):
                network.secondary(self.site, label)
        self.args.vmid += 1
        api = Mock()
        with self.assertRaises(ValueError):
            provision.provision(api, self.args)
        api.request.assert_not_called()

    def test_no_extra_routes_or_devices(self):
        network.verify_network(self.member, self.net)
        for key, value in {
            "net1": self.net["net0"],
            "ipconfig1": "ip=dhcp",
            "ipconfig0": self.net["ipconfig0"] + ",gw=" + self.site.gateway,
            "nameserver": self.site.gateway,
            "net0": self.net["net0"].replace(self.member.bridge, self.site.bridge),
            "onboot": 1,
            "args": "-device",
            "cicustom": "user=local:example",
            "hostpci0": "0000:01:00.0",
            "usb1": "host=1-2",
            "virtiofs1": "shared",
        }.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                network.verify_network(self.member, {**self.net, key: value})

    def test_reject_unowned_bridge_and_stopped_neighbours(self):
        with self.assertRaises(ValueError):
            network.verify_exclusive(self.member, self.root)
        node = self.root / self.member.node
        (node / "qemu-server").mkdir(parents=True)
        (node / "lxc").mkdir()
        (node / "qemu-server" / f"{self.member.vmid}.conf").write_text(
            "net0: " + self.net["net0"]
        )
        network.verify_exclusive(self.member, self.root)
        for kind in ("lxc", "qemu-server"):
            other = node / kind / "234.conf"
            other.write_text(f"net1: name=eth0,bridge={self.member.bridge}0,type=veth")
            network.verify_exclusive(self.member, self.root)
            other.write_text(f"net1: name=eth0,bridge={self.member.bridge},type=veth")
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                network.verify_exclusive(self.member, self.root)
            other.unlink()

    def test_application_has_no_clinic_route(self):
        port = self.member.controller_port
        self.assertEqual(network.listeners(self.member), [(port, f"127.0.0.1:{port}")])
        with self.assertRaises(ValueError):
            network.listeners(self.member, self.root)

    def test_persistent_pin_requires_same_site_label_and_clone(self):
        site = self.site.profiles()[0]
        row = self.site.settings()["additional_desktops"][0]
        record = {"row": row, "site": site.fingerprint(), "uuid": str(uuid4())}
        with patch.object(secondary_network, "private", return_value=record):
            net, pin = secondary_network.resolve(site, self.member.desktop, True)
            self.assertEqual(net.member, self.member)
            self.assertEqual(pin["uuid"], record["uuid"])
            self.assertEqual(pin["member"], self.member.fingerprint())
            with self.assertRaises(ValueError):
                secondary_network.resolve(self.site, self.member.desktop, True)
            for label in (site.desktop, "invalid", "../reports"):
                with self.assertRaises(ValueError):
                    secondary_network.resolve(site, label, True)
            for update in ({"site": "x"}, {"uuid": "bad"}):
                with patch.dict(record, update), self.assertRaises(ValueError):
                    secondary_network.resolve(site, self.member.desktop, True)

        m = self.member
        vm = str(m.vmid)
        fields = {
            **self.net,
            "agent": "enabled=1",
            "name": m.guest,
            "smbios1": "uuid=" + pin["uuid"],
            "scsi0": f"local:{m.template}/base-{m.template}-disk-1.qcow2/{vm}/vm-{vm}-disk-1.qcow2,size=9G",
        }

        def output(*_):
            return "\n".join(f"{key}: {value}" for key, value in fields.items())

        with (
            patch.object(secondary_network, "output", side_effect=output),
            patch.object(network, "verify_exclusive") as exclusive,
        ):
            secondary_network.verify_clone(net, pin)
            for edit in (
                {"lock": "clone"},
                {"smbios1": "uuid=" + str(uuid4())},
                {"name": "another"},
                {"net1": "virtio,bridge=vmbr0"},
                {"sshkeys": "extra"},
                {"ipconfig0": "ip=dhcp"},
                {"scsi0": "other"},
                {"onboot": "1"},
            ):
                with patch.dict(fields, edit), self.assertRaises(ValueError):
                    secondary_network.verify_clone(net, pin)
            exclusive.assert_called_once_with(m)

    def test_boot_requires_enabled_relay_and_both_active_units(self):
        net = network.GuestNetwork(self.site, self.member.desktop)
        with patch.object(
            secondary_network, "output", side_effect=["enabled", "active", "active"]
        ):
            secondary_network.check_services(net)
        for states in (
            ["disabled"],
            ["enabled-runtime"],
            ["enabled", "failed"],
            ["enabled", "active", "inactive"],
        ):
            with (
                self.subTest(states=states),
                patch.object(secondary_network, "output", side_effect=states),
                self.assertRaises(ValueError),
            ):
                secondary_network.check_services(net)

    def test_manager_service_only_accepts_the_expected_listeners(self):
        net = network.GuestNetwork(self.site, self.member.desktop)

        def listener(port):
            return f"LISTEN 0 32 {net.member.gateway}:{port} 0.0.0.0:*"

        expected = listener(self.member.controller_port)
        with patch.object(secondary_network, "output", return_value=expected) as read:
            secondary_network.check_listeners(net)
            for bad in (
                "",
                expected + "\n" + listener(self.member.clinic_port),
                expected.replace(net.member.gateway, "0.0.0.0"),
            ):
                read.return_value = bad
                with self.assertRaises(ValueError):
                    secondary_network.check_listeners(net)
        east = deployment.Desktop(
            "east", 3457, "10.26.0.5", "east-clinician", "Staff east"
        )
        cfg = replace(self.site, additional_desktops=(east,))
        clinical = network.GuestNetwork(cfg, east.desktop)
        self.assertEqual(
            secondary_network.services(clinical)[-1],
            (cfg.clinic_port, str(secondary_network.CLINIC / f"{east.vmid}.sock")),
        )
        with (
            patch.object(secondary_network, "output", return_value=expected),
            self.assertRaises(ValueError),
        ):
            secondary_network.check_listeners(clinical)

    def test_manager_will_not_release_a_connected_bridge(self):
        net = network.GuestNetwork(self.site, self.member.desktop)
        with (
            patch.object(network, "devices", return_value=self.root),
            patch.object(network, "check_bridge") as bridge,
            patch.object(
                secondary_network, "output", return_value="status: stopped"
            ) as status,
        ):
            secondary_network.check_link(net, stopped=True)
            bridge.assert_called_once_with(*net.args, None)
            status.return_value = "status: running"
            with self.assertRaises(ValueError):
                secondary_network.check_link(net, stopped=True)
            status.return_value = "status: stopped"
            (self.root / f"tap{self.member.vmid}i0").touch()
            with self.assertRaises(ValueError):
                secondary_network.check_link(net, stopped=True)
            secondary_network.check_link(net)
            bridge.assert_called_with(*net.args, str(self.member.vmid))

    def test_clinical_relay_failure_releases_first_socket_and_bridge(self):
        clinic = deployment.Desktop(
            "east", 3457, "10.26.0.5", "east-clinician", "Staff east"
        )
        site = replace(self.site, additional_desktops=(clinic,))
        net = network.GuestNetwork(site, clinic.desktop)
        proc = Mock()
        proc.poll.return_value = None
        with (
            patch.object(network, "verify_exclusive"),
            patch.object(network, "create_bridge"),
            patch.object(network, "release_bridge") as release,
            patch.object(
                network, "relay", side_effect=[proc, OSError("unavailable")]
            ) as relay,
        ):
            with self.assertRaises(OSError):
                net.open(self.root)
            self.assertEqual(
                relay.call_args.args[-1], str(self.root / f"{clinic.vmid}.sock")
            )
            proc.terminate.assert_called_once()
            release.assert_called_once_with(*net.args)
            self.assertFalse(net.proxies)

    def api(self, **changes):
        template = {
            "template": 1,
            "agent": "enabled=1",
            "onboot": 0,
            "ipconfig0": "ip=dhcp",
            "scsi2": "local:cloudinit",
            "net0": "virtio=BC:24:11:12:34:01,bridge=vmbr1",
        }
        clone = {
            "name": self.member.guest,
            "digest": "revision",
            "smbios1": "uuid=" + str(uuid4()),
            "net0": "virtio=BC:24:11:12:34:02,bridge=vmbr1",
        }
        api = Mock()
        api.request.side_effect = [
            template,
            self.member.vmid,
            clone,
            None,
            {**clone, **self.net, **changes},
            {"status": "stopped"},
        ]
        return api

    def test_staged_full_clone_keeps_new_mac_and_never_starts(self):
        api = self.api()
        provision.provision(api, self.args)
        api.task.assert_called_once()
        self.assertTrue(api.task.call_args.args[1].endswith("/clone"))
        written = api.request.call_args_list[3]
        self.assertEqual(written.args[0], "PUT")
        self.assertEqual(written.kwargs["digest"], "revision")
        for k, v in self.net.items():
            self.assertEqual(written.kwargs[k], v)
        self.assertTrue(api.request.call_args.args[1].endswith("/status/current"))

    def test_staged_clone_requires_matching_readback(self):
        api = self.api(ipconfig0="ip=dhcp")
        with self.assertRaises(ValueError):
            provision.provision(api, self.args)
        api.task.assert_called_once()

    def test_refuse_replaced_clone_when_recording_identity(self):
        api = self.api(smbios1="uuid=" + str(uuid4()))
        with self.assertRaisesRegex(RuntimeError, "UUID"):
            provision.provision(api, self.args)
        api.task.assert_called_once()

    def test_check_does_not_clone(self):
        api = self.api()
        self.args.apply = False
        provision.provision(api, self.args)
        api.task.assert_not_called()
        self.assertEqual(
            [c.args[0] for c in api.request.call_args_list], ["GET", "GET"]
        )
