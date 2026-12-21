"""Read-only controller trust inventory and fail-closed readiness criteria."""

import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pilot import controller_check as check


class ControllerCheck(unittest.TestCase):
    def setUp(self):
        self.app = Mock()
        self.app.cfg.assignment = "https"
        self.app.cfg.node = "test-manager"
        self.app.cfg.fingerprint.return_value = "b" * 64
        self.app.controller_ssh.return_value = (["ssh"], "controller")
        self.app.manager_ssh.return_value = ["ssh"]
        self.report = {
            "controller": int(time.time()) + 1200,
            "proxy": int(time.time()) + 86400,
            "pin": "a" * 64,
        }

    def probe(self, guest, pin="a" * 64):
        with patch.object(
            check.workspace,
            "output",
            side_effect=[
                json.dumps(self.report),
                json.dumps({"pin": pin, "guest": guest}),
            ],
        ) as run:
            report, rc = check.check(self.app)
        for call in run.call_args_list:
            self.assertNotIn("qm start", call.args[0][-1])
        return report, rc

    def test_guest_asleep_is_incomplete(self):
        report, rc = self.probe("stopped")
        self.assertEqual(
            (rc, report["assigned_guest"], report["peer_process_paths_verified"]),
            (3, "asleep_unchecked", 2),
        )

    def test_running_retains_expiry_warning_and_hides_pin(self):
        report, rc = self.probe("running")
        self.assertEqual((rc, report["peer_process_paths_verified"]), (0, 3))
        self.assertTrue(report["controller"]["renew_within_30_days"])
        self.assertNotIn(self.report["pin"], json.dumps(report))

    def test_wrong_peer_or_partial_response_fails(self):
        for status, pin in [("running", "f" * 64), ("paused", self.report["pin"])]:
            with self.assertRaises(ValueError):
                self.probe(status, pin)

    def test_mount_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            sources = [Path(tmp) / name for name in ("control", "copy", "roots")]
            for file in sources:
                file.write_bytes(file.name.encode())
            files = {
                "edge": sources[0],
                "management": sources[0],
                "tls": sources[1],
                "proxy": sources[2],
            }

            def fake(*args):
                if args[1:3] == ("inspect", "-f"):
                    if args[-1] == "instance":
                        return "proxy profile"
                    return "bind false " + str(files[args[-1]])
                if args[1:3] == ("ps", "--no-trunc"):
                    return args[-1].split("=")[-1]
                if args[1] == "ps":
                    rows = [
                        k for k, v in files.items() if str(v) == args[-1].split("=")[-1]
                    ]
                    if case == "extra":
                        rows.append("old")
                    return "\n".join(rows)
                self.assertEqual(args[1], "exec")
                self.assertEqual(args[3], "sha256sum")
                file = files[args[2]]
                data = (
                    b"old"
                    if case == "stale" and args[2] == "management"
                    else file.read_bytes()
                )
                return hashlib.sha256(data).hexdigest() + "  " + args[4]

            with patch.object(check, "command", side_effect=fake):
                case = "ok"
                check.mounts(*sources, "instance", "profile")
                for case in ["extra", "stale"]:
                    with self.assertRaises(ValueError):
                        check.mounts(*sources, "instance", "profile")
                case = "ok"
                with self.assertRaises(ValueError):
                    check.mounts(*sources, "instance", "other")

    def test_peer_agent_response_must_succeed_and_match(self):
        from pilot import deployment, manager

        profile = "b" * 64
        cfg = Mock(assignment="https")
        cfg.fingerprint.return_value = profile
        provider, desk = Mock(), Mock(path="/assigned", uuid="test", vmid=123)
        provider.api.request.return_value = {"status": "running"}
        result = {
            "exited": 1,
            "exitcode": 0,
            "out-truncated": 0,
            "out-data": "a" * 64 + "\n",
        }
        with (
            patch.object(deployment, "load", return_value=cfg),
            patch.object(manager, "target", return_value=(provider, desk)),
            patch.object(check, "peer_pin", return_value="a" * 64),
            patch("maintenance.identity.asset", return_value="example"),
            patch.object(check, "command") as run,
            patch("builtins.print"),
        ):
            run.return_value = json.dumps(result)
            check.manager_pins(profile, "code")
            self.assertEqual(run.call_args.args[:4], ("qm", "guest", "exec", "123"))
            for field, value in [
                ("exitcode", 1),
                ("out-truncated", 1),
                ("err-data", "failed"),
                ("out-data", "b" * 64),
            ]:
                run.return_value = json.dumps({**result, field: value})
                with self.assertRaises(ValueError):
                    check.manager_pins(profile, "code")
