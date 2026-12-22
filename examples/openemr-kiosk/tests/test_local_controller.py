"""Mac-only pilot and first guest enrollment. No employee accounts needed."""

import hashlib
import io
import json
import runpy
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import nullcontext, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from netbird import enroll
from pilot import deployment, enroll_guest, enrollment, guest_network, peer_setup

ROOT = Path(__file__).resolve().parents[1]
LOCAL = runpy.run_path(str(ROOT / "pilot/local-controller"))
SETUP = runpy.run_path(str(ROOT / "pilot/setup-desktops"))


def stream(*rows):
    return Mock(
        stdin=io.BytesIO(),
        stdout=io.BytesIO(b"".join(json.dumps(row).encode() + b"\n" for row in rows)),
    )


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.site = replace(
            deployment.load(ROOT / "pilot/deployment.example.json"), assignment="https"
        )
        self.lab = LOCAL["profile"](self.site, "private-test")
        self.candidate = replace(
            self.lab,
            additional_desktops=(
                deployment.Desktop(
                    "clinical", 315, "10.96.91.42", "clinic-new", "New staff"
                ),
            ),
        )
        self.member = self.candidate.profiles()[-1]
        self.key = str(uuid4())
        self.name = self.member.peer_prefix + "-guests"
        self.group = "private-guests"
        self.address = "100.89.2.4"
        self.pin = hashlib.sha256(b"cert").hexdigest()

    def test_automatic_review_checks_live_controller_without_creating_a_key(self):
        request = {
            "current": self.lab.fingerprint(),
            "candidate": json.loads(json.dumps(self.candidate.settings())),
        }
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "tls.crt").write_bytes(b"cert")
            api = Mock(return_value=[])
            with (
                patch.multiple(
                    enroll.pilot,
                    PRIVATE=Path(root),
                    profile=lambda: self.lab,
                    configured_origin=lambda: "demo",
                    demo_origin=lambda: "demo",
                    inspect_pilot=lambda: ([{}], {"DOD guests": self.group}, []),
                    api=api,
                ),
                patch.multiple(
                    enroll,
                    receive=lambda: request,
                    send=Mock(),
                    inventory=list,
                    one_time=Mock(side_effect=AssertionError),
                ),
                patch.object(enroll.sys, "stdin", io.StringIO()),
                redirect_stdout(io.StringIO()),
            ):
                enroll.serve(review_only=True)
                api.assert_called_once_with(enroll.KEYS)
                enroll.send.assert_called_once_with(pin=self.pin)
                api.return_value = [{"name": self.name}]
                with self.assertRaises(ValueError):
                    enroll.serve(review_only=True)
                with self.assertRaises(ValueError):
                    enroll.serve(lab=True, review_only=True)
                enroll.send.assert_called_once()
                enroll.one_time.assert_not_called()

    def test_unauthorized_controller_stops_review_before_manager(self):
        run = SETUP["run"]
        with (
            patch.object(deployment, "load", return_value=self.candidate),
            patch.object(
                peer_setup, "controller", side_effect=ValueError
            ) as controller,
            patch.dict(run.__globals__, manager=Mock(side_effect=AssertionError)),
            self.assertRaises(ValueError),
        ):
            run(Mock(cfg=self.lab), Path("private"), None, 8192, automatic=True)
        self.assertTrue(controller.call_args.kwargs["review_only"])

    def test_local_controller_cannot_target_employee_hosts_or_copy_secrets(self):
        for name in (self.site.manager, self.site.controller, "../other", ""):
            with self.assertRaises(ValueError):
                LOCAL["profile"](self.site, name)
        raw = LOCAL["archive"](self.lab)
        with tarfile.open(fileobj=io.BytesIO(raw)) as bundle:
            self.assertEqual(
                set(bundle.getnames()),
                {
                    "deployment.json",
                    "deployment.py",
                    "compose.yaml",
                    "Caddyfile.in",
                    "pilot.py",
                },
            )
            profile = deployment.parse(json.load(bundle.extractfile("deployment.json")))
            self.assertEqual(profile, self.lab)
            self.assertEqual(profile.zone, "example.invalid")
            self.assertNotEqual(self.site.fingerprint(), profile.fingerprint())
            self.assertEqual(bundle.getmember("deployment.json").mode, 0o600)
        probes = LOCAL["archive"](self.lab, "verify")
        with tarfile.open(fileobj=io.BytesIO(probes)) as bundle:
            self.assertEqual(
                set(bundle.getnames()), {"check_peers.py", "proxy_check.py"}
            )
        self.assertTrue(all("@sha256:" in image for image in LOCAL["images"]()))

    def test_proxy_trial_contains_only_lab_code_and_removes_extracted_files(self):
        command = "rehearse-proxy-tls"
        script = LOCAL["ACTIONS"][command]
        with tarfile.open(
            fileobj=io.BytesIO(LOCAL["archive"](self.lab, command))
        ) as bundle:
            self.assertEqual(
                set(bundle.getnames()),
                {
                    "check_peers.py",
                    "proxy_check.py",
                    "retained_proxy.py",
                    "enroll.py",
                    "lab_tls.py",
                    "lab_proxy.py",
                },
            )
            for file in bundle.getnames():
                self.assertIn('"$tmp"/' + file, script)
        self.assertTrue(script.startswith(LOCAL["CHECK"]))
        self.assertNotIn("lab_proxy.py", LOCAL["ACTIONS"]["verify"])
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)

    def test_gateway_rehearsal_brings_its_own_platform_profile_reader(self):
        command = "rehearse-gateway-tls"
        script = LOCAL["ACTIONS"][command]
        with tarfile.open(
            fileobj=io.BytesIO(LOCAL["archive"](self.lab, command))
        ) as bundle:
            names = bundle.getnames()
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual(
                bundle.extractfile("deployment.py").read(),
                (ROOT / "pilot/deployment.py").read_bytes(),
            )
            self.assertNotIn("deployment.json", names)
            self.assertNotIn("pilot.py", names)
            self.assertTrue(
                {
                    "lab_gateway.py",
                    "platform_caddy.py",
                    "platform.Caddyfile",
                    "Caddyfile",
                    "render-routes",
                    "check-platform-login",
                }.issubset(names)
            )
            for file in names:
                self.assertIn('"$tmp"/' + file, script)
        self.assertTrue(script.startswith(LOCAL["CHECK"]))
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)

    def test_disk_transfer_refuses_reuse_and_preserves_data_on_failure(self):
        place = LOCAL["place_disk"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            lima = root / "lima"
            lima.mkdir()
            source = lima / "disk"
            source.write_bytes(b"retained")
            with (
                patch.dict(
                    place.__globals__,
                    instance=lambda _: lima,
                    state=lambda _: "Running",
                ),
                self.assertRaises(ValueError),
            ):
                place("moving", root)
            self.assertFalse(source.is_symlink())
            self.assertEqual(source.read_bytes(), b"retained")
            with patch.dict(
                place.__globals__, instance=lambda _: lima, state=lambda _: "Stopped"
            ):
                with self.assertRaises(FileExistsError):
                    place("moving", root)
                place("fresh", root)
                self.assertEqual(source.resolve(), root / "fresh" / "disk")
                self.assertEqual(source.read_bytes(), b"retained")
                self.assertEqual(source.stat().st_mode & 0o777, 0o600)
                with self.assertRaises(ValueError):
                    place("reused", root)

    def test_controller_rejects_changed_lima_template_and_existing_instance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            validate = LOCAL["validate_vm"]
            with patch.dict(validate.__globals__, instance=lambda _: root):
                config = root / "lima.yaml"
                config.write_bytes(LOCAL["TEMPLATE"].read_bytes())
                validate("dedicated")
                with self.assertRaises(ValueError):
                    LOCAL["create"]("dedicated", root)
                config.write_text("plain: true\nmounts: [home]\n")
                with self.assertRaises(ValueError):
                    validate("dedicated")

    def test_guest_key_is_revoked_even_if_guest_disconnects(self):
        record = {
            "name": self.name,
            "id": "one",
            "key": self.key,
            "type": "one-off",
            "usage_limit": 1,
            "used_times": 0,
            "valid": True,
            "state": "valid",
            "revoked": False,
            "auto_groups": [self.group],
            "ephemeral": False,
            "allow_extra_dns_labels": False,
        }
        for changes in (
            {},
            {"usage_limit": 2},
            {"revoked": True},
            {"auto_groups": ["all"]},
        ):
            api = Mock(side_effect=[[], [], dict(record, **changes), None, []])
            with (
                patch.object(enroll.pilot, "api", api),
                self.assertRaises(ValueError if changes else EOFError),
                enroll.one_time(self.name, self.group) as key,
            ):
                self.assertEqual(key, self.key)
                raise EOFError
            api.assert_any_call("/api/setup-keys/one", "DELETE")
            self.assertEqual(api.call_args.args, ("/api/setup-keys",))
        with (
            patch.object(
                enroll.pilot, "api", return_value=[{"name": self.name}]
            ) as api,
            self.assertRaises(ValueError),
            enroll.one_time(self.name, self.group),
        ):
            self.fail("Existing peer name accepted")
        api.assert_called_once_with("/api/peers")

    def test_reject_unrelated_peer_state_and_access(self):
        row = {
            "id": "new",
            "name": self.name,
            "connected": True,
            "approval_required": False,
            "ephemeral": False,
            "user_id": "",
            "login_expired": False,
            "ssh_enabled": False,
            "local_flags": dict(enroll.GUEST_FLAGS),
            "groups": [
                {"name": "All", "id": "common"},
                {"name": "DOD guests", "id": self.group},
            ],
            "ip": self.address,
        }
        self.assertEqual(
            enroll.validate_peer(row, self.name, self.group), ("new", self.address)
        )
        for change in (
            {"name": "other"},
            {"login_expired": True},
            {"connected": False},
            {"approval_required": True},
            {"ssh_enabled": True},
            {"local_flags": None},
            {"local_flags": {}},
            *(
                {"local_flags": {**enroll.GUEST_FLAGS, key: wrong}}
                for key, expected in enroll.GUEST_FLAGS.items()
                for wrong in (not expected, int(expected), None)
            ),
            {"user_id": "human"},
            {"ephemeral": True},
            {"ip": "127.0.0.1"},
            {"groups": row["groups"] + [{"name": "Staff", "id": "staff"}]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                enroll.validate_peer(dict(row, **change), self.name, self.group)

    def test_no_secret_in_guest_arguments_and_reject_failed_and_truncated_results(self):
        response = Mock(
            stdout=json.dumps({"exited": 1, "exitcode": 0, "out-data": self.address})
        )
        with patch.object(subprocess, "run", return_value=response) as call:
            self.assertEqual(
                enroll_guest.start(self.member, "guest-id", self.key, retain=True),
                self.address,
            )
            argv = call.call_args.args[0]
            self.assertNotIn(self.key, repr(argv))
            self.assertEqual(call.call_args.kwargs["input"], self.key.encode())
            self.assertIn("retain", argv)
            for msg in ({"exitcode": 1}, {"out-truncated": 1}, {"exited": 0}):
                response.stdout = json.dumps(
                    {"exited": 1, "exitcode": 0, "err-data": self.key, **msg}
                )
                with self.assertRaises(ValueError) as caught:
                    enroll_guest.start(self.member, "guest-id", self.key)
                self.assertNotIn(self.key, str(caught.exception))

    def test_relay_checks_controller_pin_and_exact_vm_before_key_transfer(self):
        for ready, reply in (
            ({"ready": 315, "pin": "changed"}, {"vmid": 315, "key": self.key}),
            ({"ready": 315, "pin": self.pin}, {"vmid": 316, "key": self.key}),
            (
                {"ready": 315, "pin": self.pin},
                {"vmid": 315, "key": self.key, "extra": 1},
            ),
        ):
            guest = stream(ready)
            control = stream(reply)
            with self.assertRaises(ValueError):
                peer_setup.relay(guest, control, [self.member], self.pin)
            self.assertNotIn(self.key.encode(), guest.stdin.getvalue())

    def test_automatic_setup_reaches_admin_after_controller_confirmation(self):
        name = "setup-" + "2" * 32 + ".json"
        guest = stream(
            {"ready": 315},
            {"action": "enroll"},
            {"ready": 315, "pin": self.pin},
            {"vmid": 315, "address": self.address},
            {"verify": True},
            {"inventory": name, "count": 1},
            {"stopped": True},
        )
        controller = stream(
            {"vmid": 315, "key": self.key}, {"verified": 315}, {"confirmed": 1}
        )
        path = Path("private")
        stage = Mock()
        exchange = SETUP["exchange"]
        with (
            patch.object(
                deployment, "load", side_effect=[self.lab, self.candidate] * 3
            ),
            patch.dict(exchange.__globals__, stage=stage),
            redirect_stdout(io.StringIO()) as log,
        ):
            exchange(
                guest,
                Mock(cfg=self.lab),
                path,
                self.candidate,
                "b" * 64,
                1024,
                automatic=True,
                connection=(controller, {"pin": self.pin}),
            )
        stage.assert_called_once_with(path, name)
        self.assertNotIn(self.key, log.getvalue())
        self.assertNotIn(self.key.encode(), controller.stdin.getvalue())
        self.assertEqual(guest.stdin.getvalue().count(self.key.encode()), 1)
        self.assertTrue(guest.stdin.getvalue().endswith(b"read\nstop\n"))

    def test_bound_manager_confirmation_and_rejection_before_key_use(self):
        pin = {"vmid": 315, "uuid": str(uuid4())}
        approval = {
            "guests": [pin],
            "pin": self.pin,
            "client": hashlib.sha256(b"client").hexdigest(),
        }
        networks = [guest_network.GuestNetwork(self.candidate, self.member.desktop)]
        messages = [{"vmid": 315, "key": self.key}, {"verified": 315}, {"confirmed": 1}]

        def run():
            stream = io.StringIO("".join(json.dumps(item) + "\n" for item in messages))
            return enrollment.enroll(
                self.lab, self.candidate, approval, networks, stream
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
            patch.object(Path, "read_bytes", return_value=b"cert"),
            patch.object(enroll_guest, "client", return_value=b"client"),
            patch.object(enroll_guest, "prepare") as prepare,
            patch.object(enroll_guest, "start", return_value=self.address) as start,
        ):
            with patch.dict(approval, pin="different"), self.assertRaises(ValueError):
                run()
            prepare.assert_not_called()
            with patch.dict(messages[0], vmid=345), self.assertRaises(ValueError):
                run()
            start.assert_not_called()
            self.assertEqual(run(), {"clinical": self.address})
            start.assert_called_once_with(
                self.member, pin["uuid"], self.key, retain=True
            )
            with patch.dict(messages[1], verified=321), self.assertRaises(ValueError):
                run()
