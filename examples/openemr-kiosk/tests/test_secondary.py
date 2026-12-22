"""Commissioning safeguards for additional application VMs."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pilot import deployment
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

    def test_check_does_not_clone(self):
        api = self.api()
        self.args.apply = False
        provision.provision(api, self.args)
        api.task.assert_not_called()
        self.assertEqual(
            [c.args[0] for c in api.request.call_args_list], ["GET", "GET"]
        )
