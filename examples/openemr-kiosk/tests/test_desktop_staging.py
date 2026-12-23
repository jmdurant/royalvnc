"""Enrollment continuity, unassigned desktop checks and DNS-only certificate staging."""

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import nullcontext, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from netbird import enroll
from pilot import (
    deployment,
    desktop_certificate,
    enroll_guest,
    enrollment,
    issue_desktop,
    peer_setup,
    roster,
)


class DesktopStaging(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.site = replace(
            deployment.load(
                Path(deployment.__file__).with_name("deployment.example.json")
            ),
            assignment="https",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        self.row = deployment.Application(
            "documents", 193, "10.26.0.4", "Documents", "Office group"
        )
        self.candidate = replace(self.site, additional_desktops=(self.row,))
        self.member = self.candidate.profiles()[-1]
        self.vm = self.row.vmid
        self.name = self.member.host("desktop")

    def test_read_only_current_and_pending_config(self):
        path = self.folder / self.member.node / "qemu-server" / f"{self.vm}.conf"
        path.parent.mkdir(parents=True)
        path.write_text("cores: 2\nname: test\n")
        api = Mock()
        api.request.return_value = {"name": "test", "cores": 2, "digest": "pve"}
        self.assertEqual(
            enrollment.approved_config(self.member, api, self.folder),
            {"name": "test", "cores": "2"},
        )
        self.assertTrue(api.request.call_args.args[1].endswith("/config?current=1"))
        for extra in ("[PENDING]\n", "name: test\n", "usb0: added\n"):
            path.write_text("cores: 2\nname: test\n" + extra)
            with self.assertRaises(ValueError):
                enrollment.approved_config(self.member, api, self.folder)
        path.write_text("cores: 2\nname: test\n")
        api.request.side_effect = [
            api.request.return_value,
            dict(api.request.return_value, cores=3),
        ]
        with self.assertRaisesRegex(ValueError, "Pending"):
            enrollment.approved_config(self.member, api, self.folder)

    def test_original_inventory_only(self):
        uid = str(uuid4())
        machine = {"uuid": uid, "peer": "100.100.20.2", "proxy": "100.100.20.3"}
        data = {
            "profile": self.candidate.fingerprint(),
            "desktops": {self.row.desktop: machine},
        }
        approved = {"guests": [{"uuid": uid}], "frontend": machine["proxy"]}

        def previous(name):
            return enrollment.retained(
                self.candidate, [self.member], approved, name, "d" * 64
            )

        with patch.object(enrollment, "INPUTS", self.folder):
            name = enrollment.publish(data)
            self.assertEqual(previous(name), data)
            with self.assertRaises(ValueError):
                previous("../" + name)
            for change in (
                {"uuid": str(uuid4())},
                {"peer": "10.0.0.5"},
                {"registration": "prepare"},
                {"proxy": "100.100.20.5"},
            ):
                with patch.dict(machine, change), self.assertRaises(ValueError):
                    previous(enrollment.publish(data))
            path = self.folder / name
            path.unlink()
            roster.save(path, dict(data, profile="bad"))
            with self.assertRaises(ValueError):
                previous(name)

    def test_application_check_requires_positive_guest_confirmation(self):
        member, addr = self.member, "100.100.20.2"
        with patch.object(enroll_guest, "guest", return_value="isolated") as guest:
            enrollment.verify_application(member, "uuid", addr)
            guest.assert_called_once_with(
                member,
                "uuid",
                enrollment.APPLICATION_ONLINE,
                member.guest_ip,
                member.gateway,
                str(member.controller_port),
                str(member.clinic_port),
                str(member.subnet),
                addr,
                reconnect=True,
            )
            guest.return_value = ""
            with self.assertRaisesRegex(ValueError, "online application"):
                enrollment.verify_application(member, "uuid", addr)
            guest.reset_mock()
            for target, ip in [(self.site, addr), (member, "10.0.0.3")]:
                with self.assertRaises(ValueError):
                    enrollment.verify_application(target, "uuid", ip)
            guest.assert_not_called()

    def test_application_inventory_waits_for_online_checks(self):
        network = Mock(member=self.member)
        pin = {"vmid": self.vm, "uuid": str(uuid4())}
        address = "100.100.20.2"
        reviewed = {
            "guests": [pin],
            "pin": hashlib.sha256(b"ca").hexdigest(),
            "client": hashlib.sha256(b"client").hexdigest(),
            "retained": {"desktops": {self.member.desktop: {"peer": address}}},
        }

        def run(count):
            rows = [{"resume": self.vm}, {"verified": self.vm}, {"confirmed": count}]
            return enrollment.enroll(
                self.site,
                self.candidate,
                reviewed,
                [network],
                io.StringIO("".join(json.dumps(row) + "\n" for row in rows)),
            )

        with (
            patch.multiple(
                enrollment,
                controller_only=Mock(),
                inspect_clone=lambda m: pin,
                checked_site=Mock(),
                employee_lock=nullcontext,
                respond=Mock(),
            ),
            patch.object(Path, "read_bytes", return_value=b"ca"),
            patch.object(enroll_guest, "client", return_value=b"client"),
            patch.object(enroll_guest, "reconnect", return_value=address),
            patch.object(enrollment, "verify_application") as verify,
        ):
            with self.assertRaisesRegex(ValueError, "Unexpected inventory"):
                run(0)
            verify.assert_not_called()
            self.assertEqual(run(1), {self.member.desktop: address})
            verify.assert_called_once_with(self.member, pin["uuid"], address)
            verify.side_effect = ValueError("clinic relay found")
            with self.assertRaisesRegex(ValueError, "clinic relay found"):
                run(1)

    def test_no_key_for_reconnect_and_recheck_initial_peer(self):
        name = self.member.peer_prefix + "-guests"
        addr = "100.100.20.2"
        row = {
            "id": "old",
            "name": name,
            "connected": False,
            "ip": addr,
            "user_id": None,
            "approval_required": False,
            "login_expired": False,
            "ephemeral": False,
            "ssh_enabled": False,
            "local_flags": dict(enroll.GUEST_FLAGS),
            "groups": [{"name": "DOD guests", "id": "guests"}],
        }
        with (
            patch.multiple(
                enroll.pilot,
                inspect_pilot=lambda: ([{}], {"DOD guests": "guests"}, []),
                api=Mock(return_value=[]),
            ),
            patch.multiple(
                enroll,
                inventory=lambda: [row],
                send=Mock(),
                receive=Mock(),
                one_time=Mock(side_effect=AssertionError),
                connected=Mock(),
            ),
        ):
            enroll.resume_members([self.member], "pin", True)
            enroll.receive.assert_not_called()
            for state in [("old", addr), ("different", addr)]:
                enroll.connected.return_value = state
                enroll.receive.side_effect = [
                    {"ready": self.vm, "pin": "pin"},
                    {"vmid": self.vm, "address": addr},
                    {"verify": True},
                ]
                if state[0] == "old":
                    enroll.resume_members([self.member], "pin", False)
                    enroll.send.assert_called_with(confirmed=1)
                else:
                    with self.assertRaises(ValueError):
                        enroll.resume_members([self.member], "pin", False)
            for key in (True, False):
                enroll.pilot.api.return_value = [{"name": name}] if key else []
                row["connected"] = not key
                with self.assertRaises(ValueError):
                    enroll.resume_members([self.member], "pin", True)
            enroll.one_time.assert_not_called()

    def test_reconnect_rejects_key_and_unchanged_disk_uses_no_secret_input(self):
        with (
            patch.object(
                peer_setup,
                "receive",
                side_effect=[
                    {"ready": self.vm, "pin": "test"},
                    {"vmid": self.vm, "key": "x" * 30},
                ],
            ),
            patch.object(peer_setup, "send") as send,
            self.assertRaises(ValueError),
        ):
            peer_setup.relay(Mock(), Mock(), [self.member], "test", reconnect=True)
        send.assert_called_once()
        with patch.object(
            enroll_guest, "guest", side_effect=["", "100.100.20.2"]
        ) as guest:
            self.assertEqual(
                enroll_guest.reconnect(self.member, "vm", b"cert", "a" * 64),
                "100.100.20.2",
            )
            first, second = guest.call_args_list
            self.assertEqual(first.kwargs, {"data": b"cert", "reconnect": True})
            self.assertEqual(second.kwargs, {"reconnect": True})
            self.assertEqual(second.args[-1], "reconnect")

    def test_third_desktop_uses_original_issuer_and_current_mac_profile(self):
        after = replace(
            self.candidate,
            additional_desktops=(
                self.row,
                deployment.Credentialing(
                    "review",
                    194,
                    "10.26.0.5",
                    "review-client",
                    "Review staff",
                    deployment.CREDENTIALING,
                ),
            ),
        )
        name = desktop_certificate.next_name(self.candidate, after)
        app = Mock(cfg=self.candidate)
        app.controller_ssh.side_effect = ["original", "current", "current"]
        pin = desktop_certificate.record(self.candidate, after, name)
        with (
            patch.object(
                desktop_certificate.mac_roster,
                "review",
                side_effect=[[name], [name], []],
            ),
            patch.object(
                desktop_certificate.move,
                "remote",
                side_effect=[
                    b"ready",
                    b'{"crt":"test","key":"test","json":"test"}',
                    b"verified\n",
                ],
            ) as remote,
            redirect_stdout(io.StringIO()),
        ):
            desktop_certificate.run(app, after, pin)
        check, issue, install = remote.call_args_list
        for call in (check, issue):
            self.assertEqual(call.args[0], "original")
            self.assertIn(self.site.fingerprint(), call.args[1])
            self.assertNotIn(self.candidate.fingerprint(), call.args[1])
            self.assertIn(name, call.args[1])
        self.assertEqual(install.args[0], "current")
        self.assertIn(self.candidate.fingerprint(), install.args[1])
        self.assertIn(name, install.args[1])

    def test_only_one_new_hostname_and_review_is_bound(self):
        self.assertEqual(
            desktop_certificate.next_name(self.site, self.candidate), self.name
        )
        pin = desktop_certificate.record(self.site, self.candidate, self.name)
        app = Mock(cfg=self.site)
        with (
            patch.object(desktop_certificate.mac_roster, "review", return_value=[]),
            redirect_stdout(io.StringIO()),
        ):
            desktop_certificate.run(app, self.candidate, pin)
            app.controller_ssh.assert_not_called()
            changed = replace(
                self.candidate, additional_desktops=(replace(self.row, vmid=192),)
            )
            with self.assertRaises(ValueError):
                desktop_certificate.run(app, changed, pin)
        with self.assertRaises(ValueError):
            desktop_certificate.next_name(self.site, self.site)

    def test_issuer_never_publishes_a_listener_or_allows_an_existing_record(self):
        self.assertIn("bind 127.0.0.1", issue_desktop.CADDY)
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        with patch.object(issue_desktop.urllib.request, "build_opener") as build:
            build.return_value.open.return_value = response
            zone = {"name": self.site.zone, "id": "a" * 32, "status": "active"}
            for rows in ([[], []], [[{}]], [[], [{}]]):
                response.read.side_effect = [
                    json.dumps({"success": True, "result": v}) for v in [[zone], *rows]
                ]
                if any(rows):
                    with self.assertRaises(ValueError):
                        issue_desktop.check_dns(self.site.zone, self.name, "sample")
                else:
                    issue_desktop.check_dns(self.site.zone, self.name, "sample")
            for call in build.return_value.open.call_args_list:
                self.assertEqual(call.args[0].get_method(), "GET")

    def test_incomplete_or_unrelated_certificate_cannot_be_installed(self):
        for ext in issue_desktop.EXTENSIONS:
            p = self.folder / (self.name + "." + ext)
            p.write_text(json.dumps({"sans": ["other"], "issuer_data": {}}))
            p.chmod(0o600)
        with self.assertRaises(ValueError):
            issue_desktop.verify(self.folder, self.name)
        p = self.folder / (self.name + ".key")
        p.chmod(0o644)
        with self.assertRaises(ValueError):
            issue_desktop.private(p)
        p.chmod(0o600)
        link = self.folder / "link"
        link.symlink_to(p)
        with self.assertRaises(ValueError):
            issue_desktop.private(link)
