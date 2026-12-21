"""Tests for retained infrastructure. No live Google, DNS or Proxmox calls."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pilot import deployment, manager, workspace


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.cfg = deployment.load(
            Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
        )
        self.app = workspace.Workspace(self.cfg)

    def test_ssh_rejects_changed_or_missing_manager_key(self):
        pin = Mock()
        pin.is_file.return_value = True
        pin.is_symlink.return_value = False
        pin.stat.return_value = SimpleNamespace(
            st_uid=workspace.os.getuid(), st_mode=0o600
        )
        folder = self.enterContext(patch.object(self.app, "desk"))
        folder.__truediv__.return_value = pin
        folder.is_symlink.return_value = False
        folder.stat.return_value = SimpleNamespace(
            st_uid=workspace.os.getuid(), st_mode=0o700
        )
        args = self.app.manager_ssh()
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("NoHostAuthenticationForLocalhost=no", args)
        self.assertIn("ControlPath=none", args)
        pin.is_symlink.return_value = True
        with self.assertRaises(ValueError):
            self.app.manager_ssh()

    def test_cannot_create_manager_or_start_without_plain_mode(self):
        state = self.enterContext(
            patch.object(self.app, "machine", return_value="Running")
        )
        run = self.enterContext(patch.object(workspace, "output"))
        config = self.enterContext(patch.object(self.app, "ssh_config"))
        self.app.ensure()
        state.return_value = "Stopped"
        config.parent.__truediv__.return_value.read_text.return_value = (
            "# plain: true\n"
        )
        with self.assertRaises(RuntimeError):
            self.app.ensure()
        run.assert_not_called()
        config.parent.__truediv__.return_value.read_text.return_value = "plain: true\n"
        self.app.ensure()
        self.assertEqual(run.call_args.args[0][-1], self.cfg.manager)
        self.assertNotIn("--name", run.call_args.args[0])

    def test_probe_never_follows_public_dns_or_disables_trust(self):
        answer = self.enterContext(patch.object(workspace.socket, "gethostbyname_ex"))
        run = self.enterContext(patch.object(workspace, "output"))
        run.return_value = "100.64.0.5"
        answer.return_value = ("name", [], ["203.0.113.10"])
        self.assertFalse(self.app.probe("workspace"))
        self.assertEqual(run.call_count, 1)
        answer.return_value = ("name", [], ["100.64.0.5"])
        run.side_effect = ["100.64.0.5", "204"]
        self.assertTrue(self.app.probe("workspace"))
        args = run.call_args.args[0]
        self.assertNotIn("-k", args)
        self.assertNotIn("--insecure", args)
        self.assertIn("workspace.dod.vr2fit.com:19443:100.64.0.5", args)

    def test_offline_manager_does_not_report_ready(self):
        self.enterContext(patch.object(self.app, "manager", side_effect=OSError))
        self.enterContext(patch.object(self.app, "probe", return_value=True))
        info = self.app.health()
        self.assertFalse(info["manager"])
        self.assertTrue(info["tls_clinic"])

    def test_issuer_must_be_exactly_the_private_login_origin(self):
        answer = self.enterContext(patch.object(workspace.socket, "gethostbyname_ex"))
        answer.return_value = ("name", [], ["100.64.0.5"])
        run = self.enterContext(patch.object(workspace, "output"))
        issuer = "https://login.dod.vr2fit.com:19443/oauth2"
        doc = {
            "issuer": issuer,
            "authorization_endpoint": issuer + "/auth",
            "token_endpoint": issuer + "/token",
            "jwks_uri": issuer + "/keys",
        }
        run.side_effect = ["100.64.0.5", json.dumps(doc)]
        self.assertTrue(self.app.probe("login", discovery=True))
        for key in doc:
            run.side_effect = [
                "100.64.0.5",
                json.dumps({**doc, key: "https://localhost:18445/oauth2"}),
            ]
            self.assertFalse(self.app.probe("login", discovery=True))
        self.assertFalse(self.app.probe("desk02", discovery=True))

    def test_existing_stopped_desk_is_not_started_by_stop(self):
        pve = Mock()
        pve.api.request.return_value = {"status": "stopped"}
        run = self.enterContext(patch.object(manager.subprocess, "check_output"))
        manager.shutdown(pve, SimpleNamespace(path="/example", vmid=2102))
        run.assert_not_called()
        pve.api.request.assert_called_once_with("GET", "/example/status/current")

    def test_shutdown_respects_guest_refusal_without_forcing_poweroff(self):
        pve = Mock()
        pve.api.request.return_value = {"status": "running"}
        run = self.enterContext(
            patch.object(
                manager.subprocess,
                "check_output",
                return_value=json.dumps({"exited": 1, "exitcode": 1}),
            )
        )
        with self.assertRaises(RuntimeError):
            manager.shutdown(pve, SimpleNamespace(path="/example", vmid=2102))
        run.assert_called_once()
        self.assertIn("idle.launch_lock()", run.call_args.args[0][-1])
        pve.api.submit.assert_not_called()

    def test_vm_actions_are_not_arbitrary_commands(self):
        with self.assertRaises(ValueError):
            self.app.manager("start --vmid 9999")
