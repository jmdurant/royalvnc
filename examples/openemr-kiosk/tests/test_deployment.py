"""A second site must work without editing any Python, shell, or PHP source."""

import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from broker import assignment
from netbird import pilot
from pilot import deployment, manager, workspace

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "pilot/deployment.example.json"


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "deployment.json"
        self.cfg = replace(
            deployment.load(EXAMPLE),
            domain="team.example.invalid",
            zone="example.invalid",
            workspace="portal",
            login="auth",
            clinic="chart",
            desktop="west-wing",
            assignment="https",
            https_port=443,
            controller_port=24112,
            directory_port=24113,
            clinic_port=24114,
            provider_client="west-clinician",
            manager="mgt-west",
            controller="vpn-west",
            ssh_user="operator",
            vmid=3421,
            template=7300,
            peer_prefix="west-test",
            tester_group="Staff West",
            provider_group="Staff East",
            bridge="vmbr83",
            gateway="10.26.0.1",
            guest_ip="10.26.0.2",
            frontend_ip="10.26.0.3",
        )
        self.path.write_text(json.dumps(vars(self.cfg)))
        self.path.chmod(0o600)

    def cli(self, command):
        return subprocess.check_output(
            [sys.executable, "-B", ROOT / "pilot/deployment.py", command, self.path],
            text=True,
        )

    def test_second_site_and_authorized_redirects(self):
        plan = json.loads(self.cli("plan"))
        self.assertTrue(plan["callback_matches_assignment"])
        self.assertEqual(plan["bookmark"], "https://portal.team.example.invalid/")
        self.assertEqual(
            plan["openemr"], "https://west-wing.team.example.invalid/workspace/callback"
        )
        self.assertEqual(
            plan["google"]["netbird"],
            "https://auth.team.example.invalid/oauth2/callback",
        )
        self.assertEqual(
            plan["google"]["directory"], "http://127.0.0.1:24113/directory-return"
        )
        self.assertEqual(
            plan["google"]["clinic"],
            "https://chart.team.example.invalid/oauth2/default/workspace-return",
        )
        self.assertEqual(plan["provider_client"], "west-clinician")
        provision = plan["provisioning"]
        self.assertEqual(provision["wake_acl"], "/vms/3421")
        self.assertEqual(provision["lima"], "mgt-west")
        self.assertEqual(provision["node"], "lima-mgt-west")
        self.assertEqual(provision["guest_hostname"], "dod-3421")
        self.assertEqual(provision["manager_hosts"], "west-wing/manager_hosts")
        self.assertEqual(provision["template"], 7300)
        self.assertEqual(provision["subnet"], "10.26.0.0/24")
        self.assertEqual(
            provision["peer_names"],
            ["west-test-broker", "west-test-frontend", "west-test-guests"],
        )
        self.assertEqual(plan["provider_url"], "https://chart.team.example.invalid")
        self.assertEqual(
            json.loads(self.cli("loopback"))["clinic"], "https://localhost:24114"
        )
        self.assertEqual(plan["guest"], "dod-3421")
        self.assertEqual(plan["manager"], "lima-mgt-west")
        self.assertEqual(json.loads(self.cli("clinic"))["callback"], plan["openemr"])
        self.assertEqual(
            json.loads(self.cli("loopback"))["callback"],
            "https://west-wing.dod.localhost:18443/workspace/callback",
        )
        self.assertIn("DOD_LOGIN_HOST=auth.team.example.invalid", self.cli("edge"))
        self.assertIn("DOD_CLINIC_HOST=chart.team.example.invalid", self.cli("edge"))
        self.assertIn(
            "DOD_CLINIC_AUTHORITY=chart.team.example.invalid\n", self.cli("edge")
        )
        self.assertIn("DOD_CONTROLLER_PORT=24112", self.cli("edge"))
        bridge = self.cli("bridge")
        self.assertIn("vmbr83", bridge)
        self.assertIn("--dhcp-range=10.26.0.2,10.26.0.2,", bridge)
        self.assertNotIn("10.96.", bridge)
        self.assertNotIn("vr2fit", self.cli("edge"))
        with patch.object(pilot, "ROOT", self.folder):
            self.assertEqual(pilot.demo_callback(), plan["google"]["netbird"])
            self.assertIn("Staff East", pilot.required_groups())
            self.assertEqual(pilot.local_origin(), "https://localhost:24112")

    def test_live_profile_pins_each_role_even_on_standard_port(self):
        cfg = self.cfg
        with (
            patch.object(assignment, "PROFILE", self.path),
            patch.object(deployment, "load", return_value=cfg),
        ):
            host = cfg.assigned("desktop")
            self.assertEqual(assignment.hostname(host, "desktop"), host)
            for invalid in (
                cfg.assigned("workspace"),
                host + ":443",
                host + ".other.invalid",
                cfg.authority("desktop", True),
            ):
                with self.assertRaises(ValueError):
                    assignment.hostname(invalid, "desktop")
        desk = {
            "host": host,
            "provider": "proxmox",
            "vmid": 3421,
            "node": "lima-mgt-west",
        }
        cfg.require_desk(SimpleNamespace(**desk))
        for change in (
            {"host": "elsewhere.invalid"},
            {"node": "other"},
            {"vmid": 3422},
            {"provider": "ec2"},
        ):
            with self.assertRaises(ValueError):
                cfg.require_desk(SimpleNamespace(**(desk | change)))

    def test_no_implicit_fallback_or_untrusted_settings(self):
        for change in (
            {"vmid": True},
            {"provider_client": "not a client"},
            {"template": 3421},
            {"controller_port": 24114},
            {"https_port": 65536},
            {"domain": "notexample.invalid"},
            {"login": "https://bad"},
            {"ssh_user": "-oProxyCommand"},
            {"manager": "../other"},
            {"desktop": "portal"},
            {"peer_prefix": "bad%I"},
            {"bridge": "eth0"},
            {"gateway": "203.0.113.1"},
            {"guest_ip": "10.26.0.1"},
            {"frontend_ip": "10.26.1.1"},
            {"assignment": "automatic"},
            {"loopback_domain": "example.org"},
            {"tester_group": "Staff East"},
            {"loopback_port": "1234"},
            {"workspace": "login\nX"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(self.cfg, **change)
        self.path.chmod(0o666)
        with self.assertRaises(ValueError):
            deployment.load(self.path)
        self.path.chmod(0o600)
        link = self.folder / "other"
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            deployment.load(link)
        for content in (
            "{}",
            '{"vmid":1,"vmid":2}',
            json.dumps(dict(vars(self.cfg), password="invalid")),
        ):
            self.path.write_text(content)
            with self.assertRaises(ValueError):
                deployment.load(self.path)
        self.path.unlink()
        with self.assertRaises(FileNotFoundError):
            deployment.load(self.path)

    def test_generated_controller_preserves_retention_and_refuses_drift(self):
        (self.folder / "Caddyfile.in").write_bytes(
            (ROOT / "netbird/Caddyfile.in").read_bytes()
        )
        env = self.folder / ".env"
        with patch.object(pilot, "ROOT", self.folder):
            pilot.configure(retain=True)
            pilot.configure()
            self.assertEqual(
                env.read_text(),
                "DOD_CONTROLLER_PORT=24112\nDOD_RESTART=unless-stopped\n",
            )
            self.assertIn(
                "https://localhost:24112", (self.folder / "Caddyfile").read_text()
            )
            env.write_text("DOD_CONTROLLER_PORT=34112\n")
            with self.assertRaises(ValueError):
                pilot.configure()
            self.assertEqual(env.read_text(), "DOD_CONTROLLER_PORT=34112\n")

    def test_mac_and_manager_must_agree_before_power_actions(self):
        app = workspace.Workspace(self.cfg)
        with (
            patch.object(app, "manager_ssh", return_value=["ssh"]),
            patch.object(workspace, "output") as run,
        ):
            app.manager("start")
            self.assertIn(
                "--profile-id " + self.cfg.fingerprint(), run.call_args.args[0][-1]
            )
        with (
            patch.object(manager, "target") as target,
            patch.object(deployment, "load", return_value=self.cfg),
            patch.object(
                sys,
                "argv",
                [
                    "manager",
                    "stop",
                    "--profile-id",
                    replace(self.cfg, vmid=9231).fingerprint(),
                ],
            ),
            self.assertRaises(ValueError),
        ):
            manager.main()
        target.assert_not_called()

    def test_profile_has_no_employee_credentials_or_callback_overrides(self):
        for extra in (
            "google_id",
            "client_secret",
            "callback",
            "staffEmail",
            "access_token",
        ):
            self.path.write_text(json.dumps({**vars(self.cfg), extra: "forbidden"}))
            with self.assertRaises(ValueError):
                deployment.load(self.path)

    def test_supervisor_uses_only_profile_targets(self):
        app = workspace.Workspace(self.cfg)
        host = "vpn-west.lab.ts.net."
        peers = {
            "Peer": {"1": {"HostName": "vpn-west", "Online": True, "DNSName": host}}
        }
        with (
            patch.object(
                workspace, "output", side_effect=[json.dumps(peers), "pinned"]
            ),
            patch.object(app, "manager_ssh", return_value=["ssh"]),
        ):
            edge, manager = app.supervisor_links()
        self.assertEqual(edge[-1], "operator@vpn-west.lab.ts.net")
        self.assertEqual(manager[-1], "lima-mgt-west")
        self.assertIn("127.0.0.1:24112:127.0.0.1:24112", edge)
        self.assertIn("127.0.0.1:24114:127.0.0.1:24114", manager)
