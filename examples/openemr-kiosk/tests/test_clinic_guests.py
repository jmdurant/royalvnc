"""Guard the disposable clinic bridge against accidental employee VM selection."""

import json
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

import clinic_guests as pair


class ClinicGuestTests(unittest.TestCase):
    def setUp(self):
        self.vm = "731"
        self.net = "192.0.2.8/30"
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = {
            "agent": "enabled=1",
            "onboot": "0",
            "ciupgrade": "0",
            "boot": "order=scsi0",
            "serial0": "socket",
            "scsi0": "local:721/base-721-disk-0.qcow2/731/vm-731-disk-0.qcow2,size=9G",
            "scsi2": "local:731/vm-731-cloudinit.qcow2,media=cdrom",
            "name": "dod-clinic-731",
            "net0": "virtio=BC:24:11:12:34:56,bridge=vmbr731",
            "ipconfig0": "ip=192.0.2.10/30",
            "nameserver": "127.0.0.1",
            "searchdomain": "example.invalid",
        }

    def test_only_a_dedicated_guest_can_be_selected(self):
        def verify(**changes):
            fields = {**self.profile, **changes}
            raw = "\n".join(f"{k}: {v}" for k, v in fields.items())
            with patch.object(pair, "output", return_value=raw):
                return pair.verify(self.vm, self.net)

        self.assertEqual(verify(), self.profile)
        verify(scsi2=self.profile["scsi2"] + ",size=4M")
        for change in (
            {"name": "dod-pair-731"},
            {"name": "dod-731"},
            {"onboot": "1"},
            {"ipconfig0": "ip=192.0.2.10/30,gw=192.0.2.9"},
            {"net0": self.profile["net0"].replace("731", "732")},
            {"net1": "virtio=other"},
            {"hostpci0": "host"},
            {"args": "test"},
            {"hookscript": "foreign"},
            {"lock": "backup"},
            {"sshkeys": "key"},
            {"nameserver": "10.0.0.1"},
            {"serial0": "/dev/ttyS0"},
            {"scsi0": "local:731/vm-731-disk-0.qcow2,size=9G"},
            {"scsi2": self.profile["scsi2"].replace("731", "732")},
            {"searchdomain": "other.invalid"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(**change)
        for invalid in ("192.0.2.0/24", "192.0.2.2/30", "10.0.0.0/30"):
            with self.assertRaises(ValueError):
                pair.subnet(invalid)

    def test_duplicate_ports_route_forwarding_or_extra_uplink_fail(self):
        bridge = self.root / "vmbr731/brif"
        bridge.mkdir(parents=True)
        for port in ("tap731i0", "clink731"):
            (bridge / port).touch()
        interfaces = [
            {"ifname": "lo"},
            {
                "ifname": "uplink",
                "addr_info": [{"local": "192.0.2.9", "prefixlen": 30}],
            },
        ]
        with (
            patch.object(pair, "devices", return_value=self.root),
            patch.object(pair, "output") as run,
        ):
            good = ["", "", "", json.dumps(interfaces), "0"]
            run.side_effect = good
            pair.isolated(self.vm, self.net)
            for field, value in [
                (0, "ip"),
                (1, "ip"),
                (2, "route"),
                (3, json.dumps(interfaces + [{"ifname": "extra"}])),
                (4, "1"),
            ]:
                override = good.copy()
                override[field] = value
                run.side_effect = override
                with self.assertRaises(ValueError):
                    pair.isolated(self.vm, self.net)
            (bridge / "tap732i0").touch()
            with self.assertRaises(ValueError):
                pair.isolated(self.vm, self.net)

    def test_start_releases_only_new_networks_on_partial_failure(self):
        with (
            patch.object(pair, "network") as network,
            patch.object(pair, "output"),
            patch.object(pair, "isolated"),
            patch.object(pair, "await_boot", side_effect=TimeoutError),
            patch.object(pair, "shutdown") as close,
        ):
            network.side_effect = [None, ValueError("Name in use")]
            with self.assertRaises(ValueError):
                pair.start(["731", "732"], self.net)
            close.assert_called_once_with("731", self.net)
            close.reset_mock()
            network.side_effect = None
            with self.assertRaises(TimeoutError):
                pair.start(["731", "732"], self.net)
            self.assertEqual(
                close.call_args_list, [call("732", self.net), call("731", self.net)]
            )

    def test_report_only_valid_success_times_on_the_matching_guest(self):
        module = runpy.run_path(
            str(Path(__file__).resolve().parents[1] / "sso/module-tests/pair_vms.py")
        )
        guests = module["Guests"](
            [
                SimpleNamespace(
                    address=address, desk=SimpleNamespace(vmid=vm, uuid="test")
                )
                for address, vm in (("first", 731), ("second", 732))
            ],
            "test certificate",
        )
        with (
            patch.dict(guests.query.__globals__, command=lambda _: ["probe"]),
            patch.object(module["subprocess"], "run") as run,
        ):
            run.return_value.returncode = 0
            run.return_value.stdout = b"403 1000000\n"
            self.assertEqual(guests.query("first", "fixture"), 403)
            run.return_value.stdout = b"200 293145000\n"
            self.assertEqual(guests.query("second", "fixture"), 200)
            for invalid in (b"200\n", b"200 0\n", b"200 -1\n", b"200 42\nother\n"):
                run.return_value.stdout = invalid
                with self.assertRaises(AssertionError):
                    guests.query("second", "fixture")
        self.assertEqual(guests.search_ms, {"first": [], "second": [293.1]})

    def test_selection_and_remote_programs(self):
        module = runpy.run_path(
            str(Path(__file__).resolve().parents[1] / "sso/module-tests/pair_vms.py")
        )
        for raw in (
            "731",
            "731,731",
            "731,732,",
            "731,732 --force",
            "01,2",
            "../731,732",
        ):
            with (
                patch.dict(os.environ, DOD_PAIR_VMS=raw),
                self.assertRaises(ValueError),
            ):
                module["selected"]()
        with patch.dict(os.environ, DOD_PAIR_VMS="731,732"):
            self.assertEqual(module["selected"](), ["731", "732"])
        for name in ("RELAY", "INVENTORY", "PROBE", "GUEST"):
            compile(module[name], name, "exec")
