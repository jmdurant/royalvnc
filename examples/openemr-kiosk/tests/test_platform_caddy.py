"""The public authority stays stable when adding a private platform listener."""

import hashlib
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from netbird import pilot
from pilot import deployment, platform_caddy, workspace

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = "100.85.33.4"
LISTENER = "10.48.16.9"


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.direct = replace(
            deployment.load(ROOT / "pilot/deployment.example.json"),
            assignment="https",
            domain="staff.example.org",
            zone="example.org",
            desktop="chart",
        )
        self.site = replace(self.direct, platform_ip=LISTENER)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "Caddyfile.in").write_text("localhost:@CONTROLLER_PORT@")
        self.override = self.folder / "compose.platform.yaml"

    def test_previous_profiles_keep_fingerprint_and_callbacks(self):
        path = ROOT / "pilot/deployment.example.json"
        data = json.loads(path.read_bytes())
        self.assertEqual(
            deployment.load(path).fingerprint(),
            hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(),
        )
        self.assertEqual(deployment.parse(self.site.settings()), self.site)
        self.assertNotEqual(self.site.fingerprint(), self.direct.fingerprint())
        for name in ("bookmark", "google", "openemr", "dns"):
            self.assertEqual(self.site.plan()[name], self.direct.plan()[name])
        self.assertEqual(self.site.plan()["platform_ip"], LISTENER)

    def test_exact_listener_and_trusted_upstream(self):
        for port, suffix in ((443, ""), (19876, ":19876")):
            site = replace(self.site, https_port=port)
            blocks = platform_caddy.render(site, GATEWAY)
            for name in site.plan()["dns"]:
                self.assertIn(
                    f"https://{name}{suffix} {{\n    bind {LISTENER}\n", blocks
                )
                self.assertIn(f"header_up Host {name}{suffix}\n", blocks)
                self.assertIn(f"tls_server_name {name}\n", blocks)
            self.assertIn(f"reverse_proxy https://{GATEWAY}:{port} ", blocks)
            self.assertNotIn("tls_insecure_skip_verify", blocks)
            self.assertNotIn("*.example", blocks)
            self.assertNotIn("vr2fit", blocks)
            self.assertNotIn("desk02", blocks)

    def test_private_addresses_and_assignment_required(self):
        for ip in (
            "0.0.0.0",
            "127.0.0.1",
            "169.254.17.1",
            "192.0.2.1",
            "::1",
            "10.0.0.1\nimport foo",
            "100.64.0.0",
        ):
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                replace(self.site, platform_ip=ip)
        with self.assertRaises(ValueError):
            replace(self.site, assignment="loopback")
        with self.assertRaises(ValueError):
            platform_caddy.render(self.direct, GATEWAY)
        collision = replace(self.site, platform_ip=GATEWAY)
        for gateway in (GATEWAY, "192.168.0.1", "100.127.255.255", "127.0.0.1"):
            for render in (platform_caddy.render, pilot.platform_override):
                with self.subTest(gateway=gateway), self.assertRaises(ValueError):
                    render(collision, gateway)

    def test_private_login_mapping_checked_on_reuse(self):
        with (
            patch.object(pilot, "ROOT", self.folder),
            patch.object(pilot, "profile", return_value=self.site),
            patch.object(pilot.subprocess, "check_output", return_value=GATEWAY),
            patch.object(pilot.subprocess, "run") as run,
        ):
            pilot.configure()
            pilot.configure(retain=True)
            pilot.compose("ps")
            self.assertIn("compose.platform.yaml", run.call_args.args[0])
            self.assertIn(
                "COMPOSE_FILE=compose.yaml:compose.platform.yaml\n",
                (self.folder / ".env").read_text(),
            )
            self.assertEqual(
                json.loads(self.override.read_text()),
                {
                    "services": {
                        "edge": {"extra_hosts": {self.site.host("login"): GATEWAY}}
                    }
                },
            )
            self.override.write_text("unexpected")
            with self.assertRaises(ValueError):
                pilot.configure()
            with self.assertRaises(ValueError):
                pilot.compose("up")
            run.assert_called_once()
            self.assertEqual(self.override.read_text(), "unexpected")

    def test_direct_controller_never_inherits_platform_override(self):
        with (
            patch.object(pilot, "ROOT", self.folder),
            patch.object(pilot, "profile", return_value=self.direct),
            patch.object(pilot.subprocess, "check_output") as read,
        ):
            pilot.configure(retain=True)
            read.assert_not_called()
            self.assertFalse(self.override.exists())
            self.assertNotIn("COMPOSE_FILE", (self.folder / ".env").read_text())
            self.override.write_text("unexpected")
            with self.assertRaises(ValueError):
                pilot.configure()

    def test_dns_registration_uses_browser_ip_and_never_repoints_conflicts(self):
        import urllib.parse

        def exercise(site, conflict=False):
            table = {}
            secret = self.folder / "dns"
            secret.write_text("test")
            secret.chmod(0o600)
            if conflict:
                table[site.host("workspace")] = {"content": GATEWAY}

            def send(request, timeout):
                payload = request.data
                name = urllib.parse.parse_qs(
                    urllib.parse.urlsplit(request.full_url).query
                ).get("name", [None])[0]
                if name == site.zone:
                    result = [{"name": name, "id": "test", "status": "active"}]
                elif payload:
                    record = json.loads(payload)
                    self.assertNotIn(record["name"], table)
                    table[record["name"]] = record
                    result = record
                else:
                    result = [table[name]] if name in table else []
                return io.BytesIO(
                    json.dumps({"success": True, "result": result}).encode()
                )

            with (
                patch.dict(os.environ, DOD_DNS_FILE=str(secret), DOD_CREATE_DNS="yes"),
                patch.dict(sys.modules, deployment=deployment),
                patch.object(deployment, "load", return_value=site),
                patch("subprocess.check_output", return_value=GATEWAY),
                patch("urllib.request.urlopen", side_effect=send),
                redirect_stdout(io.StringIO()),
            ):
                runpy.run_path(str(ROOT / "pilot/dns.py"))
            return table

        for site, ip in ((self.site, LISTENER), (self.direct, GATEWAY)):
            rows = exercise(site)
            self.assertEqual(set(rows), set(site.plan()["dns"]))
            self.assertTrue(
                all(r["content"] == ip and not r["proxied"] for r in rows.values())
            )
        with self.assertRaisesRegex(SystemExit, "Refusing"):
            exercise(self.site, conflict=True)

    def test_health_requires_platform_resolution_and_pins_https(self):
        app = workspace.Workspace(self.site)
        with (
            patch.object(
                workspace.socket, "gethostbyname_ex", return_value=("", [], [LISTENER])
            ) as dns,
            patch.object(workspace, "output", return_value="204") as call,
        ):
            self.assertTrue(app.probe("login"))
            args = call.call_args.args[0]
            self.assertIn(self.site.authority("login") + ":" + LISTENER, args)
            self.assertNotIn("-k", args)
            dns.return_value = ("", [], [GATEWAY])
            self.assertFalse(app.probe("login"))
            call.assert_called_once()


class ControllerTransportTests(unittest.TestCase):
    def setUp(self):
        self.direct = deployment.load(ROOT / "pilot/deployment.example.json")
        self.site = replace(
            self.direct, controller_transport="lima", controller="staff-test"
        )
        self.app = workspace.Workspace(self.site)
        self.row = {
            "status": "Running",
            "hostname": "lima-staff-test",
            "sshAddress": "127.0.0.1",
            "sshLocalPort": 56543,
            "config": {"user": {"name": self.site.ssh_user}},
        }

    def test_separate_controller_and_supported_transport_required(self):
        for option in (
            {"controller_transport": "lan"},
            {"controller": self.site.manager},
        ):
            with self.assertRaises(ValueError):
                replace(self.site, **option)
        with patch.object(workspace, "lima_controller") as lima:
            workspace.Workspace(self.direct).ensure_controller()
            lima.assert_not_called()
        self.assertEqual(self.site.plan()["controller_lima"], "staff-test")

    def test_local_transport_pins_host_key_and_never_uses_remote_fallback(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(workspace, "BASE", Path(root)),
            patch.object(workspace, "lima_controller", return_value=self.row),
            patch.object(workspace, "output") as call,
        ):
            pin = Path(root) / "known-staff-test"
            pin.write_text("lima-staff-test ssh-ed25519 " + "a" * 68 + "\n")
            pin.chmod(0o600)
            args, dest = self.app.controller_ssh()
            self.assertEqual(dest, self.site.ssh_user + "@lima-staff-test")
            for flag in (
                "StrictHostKeyChecking=yes",
                "HostName=127.0.0.1",
                "IdentityAgent=none",
                "HostKeyAlias=lima-staff-test",
                'UserKnownHostsFile="' + str(pin) + '"',
                "56543",
            ):
                self.assertIn(flag, args)
            pin.chmod(0o644)
            with self.assertRaises(ValueError):
                self.app.controller_ssh()
            pin.chmod(0o600)
            self.row["sshAddress"] = "10.1.2.3"
            with self.assertRaises(ValueError):
                self.app.controller_ssh()
            call.assert_not_called()

    def test_supervisor_checks_disk_before_start_and_hostname_after(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(workspace, "HOME", Path(root)),
            patch.object(
                workspace,
                "lima_controller",
                return_value=dict(self.row, status="Stopped"),
            ),
            patch.object(workspace, "controller_key"),
            patch.object(
                self.app, "controller_ssh", return_value=(["ssh"], "operator@lab")
            ),
            patch.object(workspace, "output", side_effect=["", "other-host"]) as call,
        ):
            disk = Path(root) / ".lima" / self.site.controller / "disk"
            disk.parent.mkdir(parents=True)
            disk.write_bytes(b"")
            disk.chmod(0o600)
            with self.assertRaisesRegex(ValueError, "disk"):
                self.app.ensure_controller()
            call.assert_not_called()
            disk.write_bytes(b"disk")
            with self.assertRaisesRegex(ValueError, "Different controller"):
                self.app.ensure_controller()
            self.assertEqual(
                call.call_args_list[0].args[0],
                [
                    workspace.LIMA,
                    "start",
                    "--tty=false",
                    "--timeout=180s",
                    self.site.controller,
                ],
            )
            self.assertEqual(
                call.call_args_list[1].args[0], ["ssh", "operator@lab", "hostname"]
            )
