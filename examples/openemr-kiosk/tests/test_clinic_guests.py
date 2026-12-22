"""Guard the disposable clinic bridge against accidental employee VM selection."""

import json
import os
import runpy
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import clinic_guests as pair

from pilot import guest_network
from proxmox.desktop import ProxmoxDesktop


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
            patch.object(guest_network, "devices", return_value=self.root),
            patch.object(guest_network, "output") as run,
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

    def test_pressure_uses_fresh_dry_run_and_distinguishes_denials(self):
        receipt = dict.fromkeys(("blocked", "pending", "planned", "tunnel_ready"), 0)
        receipt.update(selected=1, deferred=1, available_mib=2010)
        with (
            patch.object(pair, "output") as read,
            patch.object(pair.subprocess, "run") as run,
            patch("builtins.print"),
        ):
            run.return_value.returncode = 1
            read.side_effect = ["-- cursor: new", "", json.dumps(receipt)]
            self.assertEqual(pair.warm_plan(), 1)
            self.assertIn("new", read.call_args.args)
            self.assertEqual(
                run.call_args.args[0],
                ["systemctl", "start", "dod-prewarm@plan.service"],
            )
            for data in ({"blocked": 1}, {"planned": 1}, {"selected": 2}):
                read.side_effect = [
                    "-- cursor: next",
                    "",
                    json.dumps({**receipt, **data}),
                ]
                with self.assertRaises(ValueError):
                    pair.warm_plan()
            read.side_effect = ["-- cursor: next", "", ""]
            with self.assertRaises(ValueError):
                pair.warm_plan()

    def test_capacity_retry_is_bounded_and_never_retries_a_denial(self):
        with patch.object(pair, "warm_plan") as plan, patch.object(pair.time, "sleep"):
            plan.side_effect = [1, 0]
            pair.wait_for_capacity()
            plan.side_effect = [1] * 4
            with self.assertRaises(RuntimeError):
                pair.wait_for_capacity()
            plan.side_effect = [ValueError("denied"), 0]
            with self.assertRaises(ValueError):
                pair.wait_for_capacity()

    def test_pressure_drill_stops_both_guests_even_if_loaded_check_fails(self):
        stopped = "VMID NAME STATUS\n731 a stopped\n732 b stopped"
        vms = ["731", "732"]
        with (
            patch.object(pair, "output") as read,
            patch.object(pair, "warm_plan", side_effect=[0, ValueError("denied")]),
            patch.object(pair, "start") as boot,
            patch.object(pair, "shutdown") as stop,
        ):
            read.side_effect = [stopped, "active"]
            with self.assertRaises(ValueError):
                pair.pressure(vms, self.net)
            boot.assert_not_called()
            read.side_effect = [
                stopped,
                "inactive",
                "inactive",
                "failed",
                stopped,
                stopped.replace("stopped", "running"),
            ]
            with self.assertRaisesRegex(ValueError, "denied"):
                pair.pressure(vms, self.net)
            self.assertEqual(
                stop.call_args_list, [call("732", self.net), call("731", self.net)]
            )

    def test_pool_denies_wrong_target_and_cleans_up_changed_guest(self):
        from dataclasses import replace

        first = ProxmoxDesktop(
            "one@example.invalid",
            "one.example.invalid",
            "100.64.0.1",
            "100.64.0.10",
            "node",
            731,
            "25d5ae74-16d4-46af-b071-031dc3669c31",
        )
        second = replace(first, vmid=732)
        with (
            patch.object(pair, "clinic_uuid", return_value=first.uuid),
            patch.object(pair, "running", return_value=set()),
            patch.object(pair, "start") as boot,
            patch.object(pair, "shutdown") as stop,
            patch.object(pair, "isolated"),
            patch.object(pair, "output") as read,
            ExitStack() as cleanup,
        ):
            provider = pair.ClinicPool({first.email: first}, first, self.net, cleanup)
            with self.assertRaisesRegex(ValueError, "Wrong assignment"):
                provider.ready(second, True)
            with self.assertRaises(ValueError):
                provider.request("GET", second.path + "/status/current")
            with self.assertRaises(ValueError):
                provider.request("POST", first.path + "/status/current")
            boot.assert_not_called()
            read.assert_not_called()
            status = {"status": "running", "vmid": 731, "pid": 512}
            read.side_effect = [
                json.dumps(status),
                json.dumps(
                    {"exitcode": 0, "out-data": f"dod-clinic-731\n{first.uuid}\n"}
                ),
                json.dumps({**status, "pid": 519}),
            ]
            self.assertTrue(provider.ready(first, True))
            with self.assertRaisesRegex(ValueError, "second start"):
                provider.ready(first, True)
            with self.assertRaisesRegex(ValueError, "restarted"):
                provider.ready(first, False)
            boot.assert_called_once_with(["731"], self.net)
        stop.assert_called_once_with("731", self.net)

    def test_report_only_valid_success_times_on_the_matching_guest(self):
        module = runpy.run_path(
            str(Path(__file__).resolve().parents[1] / "sso/module-tests/pair_vms.py")
        )
        guests = module["Guests"](
            [
                SimpleNamespace(
                    address=address,
                    desk=SimpleNamespace(vmid=vm, uuid="test"),
                    adapter=Mock(cfg=Mock(fingerprint=Mock(return_value=address))),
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
            for expected, invocation in zip(
                ("first", "second"), run.call_args_list, strict=True
            ):
                self.assertEqual(
                    json.loads(invocation.kwargs["input"])["profile"], expected
                )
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

    def test_live_lease_requires_unambiguous_local_clone_config(self):
        raw = "\n".join(f"{k}: {v}" for k, v in self.profile.items())
        with (
            patch.object(Path, "read_text", return_value=raw),
            patch.object(pair, "output", side_effect=AssertionError),
        ):
            self.assertEqual(pair.verify(self.vm, self.net, live=True), self.profile)
        for extra in (
            "[PENDING]",
            "net0: " + self.profile["net0"],
            "args: extra",
            "net1: foreign",
        ):
            with (
                self.subTest(extra=extra),
                patch.object(Path, "read_text", return_value=raw + "\n" + extra),
                self.assertRaises(ValueError),
            ):
                pair.verify(self.vm, self.net, live=True)

    def test_pair_browser_helpers_and_live_lease_require_an_exact_match(self):
        import sys

        folder = Path(__file__).resolve().parents[1] / "sso/module-tests"
        with patch.object(sys, "path", [str(folder), *sys.path]):
            helpers = runpy.run_path(str(folder / "pair_flutter.py"))
        for name in ("EXECUTE", "LEASE", "CACHE"):
            compile(helpers[name], name, "exec")
        verify = helpers["verify_lease"]
        employee = SimpleNamespace(key="key", adapter=SimpleNamespace(cfg="current"))
        employee.desk = SimpleNamespace(vmid=731, uuid="sample")
        invoke = Mock(return_value="active")
        with patch.dict(verify.__globals__, invoke=invoke):
            for cfg, key, digest in (
                ("stale", "key", "a" * 64),
                ("current", "wrong", "a" * 64),
                ("current", "key", "bad"),
            ):
                with self.assertRaises(ValueError):
                    verify((employee,), cfg, employee.desk, key, digest)
            invoke.assert_not_called()
            verify((employee,), "current", employee.desk, "key", "a" * 64)
            payload = json.loads(invoke.call_args.kwargs["data"])
            self.assertEqual(
                payload,
                {
                    "guest": "dod-clinic-731",
                    "uuid": "sample",
                    "asset": "key",
                    "digest": "a" * 64,
                },
            )
            for reply in ("inactive", "active unexpected", ""):
                invoke.return_value = reply
                with self.assertRaises(ValueError):
                    verify((employee,), "current", employee.desk, "key", "a" * 64)

    def test_claim_binds_one_delivery_to_client_lease_and_asset(self):
        import sys

        folder = Path(__file__).resolve().parents[1] / "sso/module-tests"
        settings = {
            "mount": "/synthetic/",
            "asset": "first",
            "server": "https://clinic.invalid/openemr",
            "client": "workspace-test",
        }
        with (
            patch.object(sys, "path", list(sys.path)),
            patch.dict(sys.modules, access_check=Mock()),
            patch.object(
                Path, "read_bytes", return_value=json.dumps(settings).encode()
            ),
        ):
            helpers = runpy.run_path(str(folder / "clinic_desktop.py"))
        broker = helpers["LocalBroker"]()
        offer = self.root / "offer"
        grant = {
            "server": settings["server"],
            "client_id": settings["client"],
            "access_token": "test",
        }
        body = {"session": "expected", "asset": "first", "grant": grant}

        def claim(**updates):
            return broker.claim(
                **(
                    {
                        "session": "expected",
                        "server": settings["server"],
                        "client": settings["client"],
                    }
                    | updates
                )
            )

        with patch.dict(broker.claim.__globals__, OFFER=offer):
            self.assertEqual(claim(), (425, b""))
            offer.write_text(json.dumps(body))
            self.assertEqual(claim(server="https://other.invalid"), (403, b""))
            self.assertEqual(claim(client="workspace-secondary"), (403, b""))
            self.assertEqual(claim(session="wrong"), (403, b""))
            self.assertFalse(offer.exists())
            for invalid in (
                {"asset": "second"},
                {"grant": grant | {"client_id": "other"}},
                {"grant": grant | {"refresh_token": "test"}},
            ):
                offer.write_text(json.dumps(body | invalid))
                self.assertEqual(claim(), (403, b""))
                self.assertFalse(offer.exists())
            offer.write_text(json.dumps(body))
            self.assertEqual(claim(), (200, json.dumps(grant).encode()))
            self.assertEqual(claim(), (425, b""))
