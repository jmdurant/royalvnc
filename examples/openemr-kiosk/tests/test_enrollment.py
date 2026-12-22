"""Safety checks for preparing unassigned secondary desktops."""

import io
import json
import runpy
import unittest
from contextlib import contextmanager, nullcontext, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from pilot import deployment, enrollment, guest_network


class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        example = Path(deployment.__file__).with_name("deployment.example.json")
        self.site = replace(
            deployment.load(example),
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        self.candidate = replace(
            self.site,
            additional_desktops=(
                deployment.Desktop(
                    "east", 3457, "10.26.0.4", "east-clinician", "Staff east"
                ),
            ),
        )
        self.net = guest_network.GuestNetwork(self.candidate, "east")
        self.member = self.net.member
        self.vm = str(self.member.vmid)
        self.pin = {"vmid": self.member.vmid, "uuid": str(uuid4()), "config": "saved"}
        self.review = {"guests": [self.pin]}

    def test_accept_only_full_local_clone_on_private_bridge(self):
        m = self.member
        prefix = f"local:{self.vm}/vm-{self.vm}-"
        fields = dict(
            guest_network.clone_network(m),
            name=m.guest,
            arch="aarch64",
            agent="enabled=1",
            bios="ovmf",
            boot="order=scsi0",
            ciupgrade="0",
            serial0="socket",
            vga="serial0",
            smbios1="uuid=" + self.pin["uuid"],
            net0="virtio=BC:24:11:12:34:02,bridge=" + m.bridge,
            scsi0=prefix + "disk-1.qcow2,size=9G",
            scsi2=prefix + "cloudinit.qcow2,media=cdrom,size=4M",
            efidisk0=prefix + "disk-0.qcow2,efitype=4m,pre-enrolled-keys=0,size=64M",
        )
        self.assertEqual(enrollment.verify_full_clone(m, fields), self.pin["uuid"])
        for key, value in {
            "scsi0": "local:900/base-900-disk-1.qcow2/3457/vm-3457-disk-1.qcow2,size=9G",
            "ide2": "other",
            "scsi2": "local:cloudinit",
            "smbios1": "uuid=bad",
            "name": "different",
            "template": "1",
            "pending": "",
            "onboot": "1",
            "ipconfig0": "ip=dhcp",
            "serial1": "/dev/ttyS1",
        }.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                enrollment.verify_full_clone(m, {**fields, key: value})
        config = "\n".join(f"{k}: {v}" for k, v in fields.items())
        with (
            patch.object(enrollment, "unused"),
            patch.object(
                enrollment, "output", side_effect=[config, config + "\nlock: clone"]
            ),
            self.assertRaisesRegex(ValueError, "Pending"),
        ):
            enrollment.inspect_clone(m)

    def test_tunnel_requires_one_device_and_one_ipv4(self):
        api = Mock()
        address = {"ip-address-type": "ipv4", "ip-address": "100.67.1.8"}
        link = {"name": "wt0", "ip-addresses": [address]}
        for links in (
            [],
            [link, link],
            [dict(link, **{"ip-addresses": [address, address]})],
        ):
            api.request.return_value = {"result": links}
            with self.assertRaises(ValueError):
                enrollment.peer_address(api, self.member)

    def setup_commands(self):
        net = self.net
        self.calls = []
        self.running = False

        def output(*args, **kwargs):
            self.calls.append(args)
            self.assertEqual(args[0], "qm")
            self.assertEqual(args[2], self.vm)
            if args[1] == "status":
                return "status: running" if self.running else "status: stopped"
            if args[1] == "start":
                self.running = True
                return ""
            self.assertEqual(
                args[1:], ("shutdown", self.vm, "--timeout", "95", "--forceStop", "0")
            )
            self.running = False
            return ""

        self.enterContext(patch.object(enrollment, "output", side_effect=output))
        self.enterContext(patch.object(guest_network, "create_bridge"))
        self.release = self.enterContext(patch.object(guest_network, "release_bridge"))
        self.controller = self.enterContext(patch.object(enrollment, "controller_only"))
        self.enterContext(patch.object(net, "start_relays"))
        self.enterContext(patch.object(net, "stop_relays"))

    def test_clinical_setup_has_only_controller_and_drains_on_error(self):
        self.setup_commands()
        with (
            self.assertRaisesRegex(RuntimeError, "probe"),
            enrollment.setup_network(self.net, self.pin, inspect=lambda _: self.pin),
        ):
            self.assertTrue(self.running)
            port = self.member.controller_port
            self.net.start_relays.assert_called_once_with([(port, f"127.0.0.1:{port}")])
            raise RuntimeError("probe")
        self.assertFalse(self.running)
        self.net.stop_relays.assert_called_once()
        self.release.assert_called_once_with(*self.net.args)

    def test_managed_guest_drains_after_failure_without_replacing_network(self):
        self.setup_commands()
        with (
            patch.object(enrollment, "managed_network") as verify,
            self.assertRaisesRegex(RuntimeError, "probe"),
            enrollment.setup_network(
                self.net,
                self.pin,
                inspect=lambda _: self.pin,
                managed_site=self.candidate,
            ),
        ):
            self.assertTrue(self.running)
            raise RuntimeError("probe")
        self.assertFalse(self.running)
        self.assertEqual(
            [item.kwargs["running"] for item in verify.call_args_list],
            [False, True, False],
        )
        self.net.start_relays.assert_not_called()
        self.net.stop_relays.assert_not_called()
        self.release.assert_not_called()
        guest_network.create_bridge.assert_not_called()

    def test_managed_network_rejects_clinical_and_overrides_before_boot(self):
        self.setup_commands()
        for port in (None, 24443):
            with (
                self.assertRaises(ValueError),
                enrollment.setup_network(
                    self.net,
                    self.pin,
                    inspect=lambda _: self.pin,
                    managed_site=self.candidate,
                    local_port=port,
                ),
            ):
                self.fail("Unexpected guest start")
        self.assertFalse(self.running)
        self.release.assert_not_called()
        guest_network.create_bridge.assert_not_called()

    def test_no_shutdown_or_detach_on_identity_change(self):
        self.setup_commands()
        identity = self.pin.copy()
        with (
            self.assertRaisesRegex(ValueError, "clone changed"),
            enrollment.setup_network(self.net, self.pin, inspect=lambda _: identity),
        ):
            identity["uuid"] = str(uuid4())
        self.assertTrue(self.running)
        self.net.stop_relays.assert_called_once()
        self.release.assert_not_called()

    def test_no_boot_after_relay_failure(self):
        self.setup_commands()
        self.controller.side_effect = ValueError("Unexpected listener")
        with (
            self.assertRaisesRegex(ValueError, "listener"),
            enrollment.setup_network(self.net, self.pin, inspect=lambda _: self.pin),
        ):
            self.fail("Started with unexpected listener")
        self.assertFalse(any(call[1] == "start" for call in self.calls))
        self.net.stop_relays.assert_called_once()
        self.release.assert_called_once()

    def test_disconnect_and_drift_close_network_without_publication(self):
        closed = []

        @contextmanager
        def network(net, pin):
            try:
                yield
            finally:
                closed.append(pin)

        with (
            patch.multiple(
                enrollment,
                employee_lock=nullcontext,
                checked_site=Mock(),
                setup_network=network,
                probe=Mock(),
                controller_only=Mock(),
                respond=Mock(),
            ),
            patch.object(
                enrollment.shutil, "disk_usage", return_value=Mock(free=8 * 2**20)
            ),
            patch.object(
                enrollment, "capture", side_effect=[{"a": 1}, {"a": 2}]
            ) as capture,
            patch.object(enrollment, "publish") as publish,
        ):
            for command in ("", "stop\n", "read\n"):
                condition = (
                    self.assertRaisesRegex(ValueError, "Inventory changed")
                    if command.startswith("read")
                    else nullcontext()
                )
                with condition:
                    enrollment.session(
                        self.site, self.candidate, self.review, 4, io.StringIO(command)
                    )
            self.assertEqual(closed, [self.pin] * 3)
            self.assertEqual(capture.call_count, 2)
            publish.assert_not_called()

    def test_capacity_retry_releases_employee_lock_and_revalidates(self):
        held = []

        @contextmanager
        def lock():
            self.assertFalse(held)
            held.append(True)
            try:
                yield
            finally:
                held.pop()

        issue = enrollment.CapacityDeferred("Insufficient startup capacity")
        with (
            patch.object(enrollment, "employee_lock", lock),
            patch.object(
                enrollment.time, "sleep", side_effect=lambda _: self.assertFalse(held)
            ) as delay,
            patch.object(
                enrollment, "review", side_effect=[issue, self.review]
            ) as check,
        ):
            with enrollment.reviewed_site(self.site, self.candidate) as data:
                self.assertIs(data, self.review)
                self.assertTrue(held)
            self.assertEqual(check.call_count, 2)
            delay.assert_called_once()
            check.side_effect = [issue, ValueError("configuration changed")]
            with (
                self.assertRaisesRegex(ValueError, "configuration changed"),
                enrollment.reviewed_site(self.site, self.candidate),
            ):
                self.fail()
            check.side_effect = issue
            check.reset_mock()
            with (
                self.assertRaises(enrollment.CapacityDeferred),
                enrollment.reviewed_site(self.site, self.candidate),
            ):
                self.fail()
            self.assertEqual(check.call_count, 4)
            self.assertFalse(held)

    def test_probe_requires_shutdown_and_never_reads_or_registers(self):
        command = runpy.run_path(
            str(Path(enrollment.__file__).with_name("setup-desktops"))
        )
        exchange = command["exchange"]

        def run(final, **kwargs):
            replies = [{"ready": self.member.vmid}, {"action": "enroll"}, final]
            proc = Mock(
                stdin=io.BytesIO(),
                stdout=io.BytesIO(
                    b"".join(json.dumps(r).encode() + b"\n" for r in replies)
                ),
            )
            exchange(
                proc,
                Mock(cfg=self.site),
                Path("private"),
                self.candidate,
                "a" * 64,
                8192,
                probe_only=True,
                **kwargs,
            )
            self.assertEqual(proc.stdin.getvalue().splitlines()[1:], [b"stop"])

        with (
            patch("builtins.input", side_effect=AssertionError),
            redirect_stdout(io.StringIO()),
        ):
            run({"stopped": True})
            with self.assertRaisesRegex(RuntimeError, "stopped"):
                run({"stopped": False})
            with self.assertRaises(ValueError):
                run({"stopped": True}, automatic=True)

    def test_mac_opens_review_only_for_confirmed_inventory(self):
        command = runpy.run_path(
            str(Path(enrollment.__file__).with_name("setup-desktops"))
        )
        exchange = command["exchange"]
        name = "setup-" + "a" * 32 + ".json"
        path = Path("private.json")
        replies = [
            {"ready": self.member.vmid},
            {"action": "enroll"},
            {"inventory": name, "count": 1},
            {"stopped": True},
        ]
        for choice in ("read", ""):
            proc = Mock(
                stdin=io.BytesIO(),
                stdout=io.BytesIO(
                    b"".join(
                        json.dumps(r).encode() + b"\n"
                        for r in (replies if choice else replies[:2] + replies[-1:])
                    )
                ),
            )
            stage = Mock()
            with (
                redirect_stdout(io.StringIO()),
                patch.dict(exchange.__globals__, stage=stage),
                patch("builtins.input", return_value=choice),
                patch.object(
                    deployment, "load", side_effect=[self.site, self.candidate] * 2
                ),
            ):
                exchange(
                    proc, Mock(cfg=self.site), path, self.candidate, "b" * 64, 1024
                )
            if choice:
                stage.assert_called_once_with(path, name)
            else:
                stage.assert_not_called()
            self.assertEqual(
                proc.stdin.getvalue().splitlines()[1:],
                [b"read", b"stop"] if choice else [b"stop"],
            )
