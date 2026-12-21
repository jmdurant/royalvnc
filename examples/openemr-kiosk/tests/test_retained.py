"""Tests for retained infrastructure. No live Google, DNS or Proxmox calls."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pilot import manager, workspace


class OperatorTests(unittest.TestCase):
    def test_ssh_rejects_changed_or_missing_manager_key(self):
        pin = Mock()
        pin.is_file.return_value = True
        pin.is_symlink.return_value = False
        pin.stat.return_value = SimpleNamespace(
            st_uid=workspace.os.getuid(), st_mode=0o600
        )
        folder = self.enterContext(patch.object(workspace, "DESK"))
        folder.__truediv__.return_value = pin
        args = workspace.manager_ssh()
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("NoHostAuthenticationForLocalhost=no", args)
        self.assertIn("ControlPath=none", args)
        pin.is_symlink.return_value = True
        with self.assertRaises(ValueError):
            workspace.manager_ssh()

    def test_cannot_create_manager_or_start_without_plain_mode(self):
        state = self.enterContext(
            patch.object(workspace, "machine", return_value="Running")
        )
        run = self.enterContext(patch.object(workspace, "output"))
        config = self.enterContext(patch.object(workspace, "SSH_CONFIG"))
        workspace.ensure()
        state.return_value = "Stopped"
        config.parent.__truediv__.return_value.read_text.return_value = (
            "# plain: true\n"
        )
        with self.assertRaises(RuntimeError):
            workspace.ensure()
        run.assert_not_called()
        config.parent.__truediv__.return_value.read_text.return_value = "plain: true\n"
        workspace.ensure()
        self.assertEqual(run.call_args.args[0][-1], workspace.MACHINE)
        self.assertNotIn("--name", run.call_args.args[0])

    def test_probe_never_follows_public_dns_or_disables_trust(self):
        answer = self.enterContext(patch.object(workspace.socket, "gethostbyname_ex"))
        run = self.enterContext(patch.object(workspace, "output"))
        run.return_value = "100.64.0.5"
        answer.return_value = ("name", [], ["203.0.113.10"])
        self.assertFalse(workspace.probe("workspace"))
        self.assertEqual(run.call_count, 1)
        answer.return_value = ("name", [], ["100.64.0.5"])
        run.side_effect = ["100.64.0.5", "204"]
        self.assertTrue(workspace.probe("workspace"))
        args = run.call_args.args[0]
        self.assertNotIn("-k", args)
        self.assertNotIn("--insecure", args)
        self.assertIn("workspace.dod.vr2fit.com:19443:100.64.0.5", args)

    def test_offline_manager_does_not_report_ready(self):
        self.enterContext(patch.object(workspace, "manager", side_effect=OSError))
        self.enterContext(patch.object(workspace, "probe", return_value=True))
        info = workspace.health()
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
        self.assertTrue(workspace.probe("login", discovery=True))
        for key in doc:
            run.side_effect = [
                "100.64.0.5",
                json.dumps({**doc, key: "https://localhost:18445/oauth2"}),
            ]
            self.assertFalse(workspace.probe("login", discovery=True))
        self.assertFalse(workspace.probe("desk02", discovery=True))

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
            workspace.manager("start --vmid 9999")
