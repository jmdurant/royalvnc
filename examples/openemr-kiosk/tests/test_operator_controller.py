"""The operator template and the disposable NetBird run must stay isolated."""

import io
import json
import runpy
import socket
import ssl
import subprocess
import tarfile
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from netbird import lab_gateway
from pilot import deployment, operator_listener, workspace

ROOT = Path(__file__).resolve().parents[1]
LOCAL = runpy.run_path(str(ROOT / "pilot/local-controller"))


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.site = deployment.load(ROOT / "pilot/deployment.example.json")
        self.cfg = replace(
            self.site,
            assignment="https",
            controller="spare-test",
            controller_transport="lima",
            ssh_user="siteops",
            zone="example.invalid",
            domain="new.example.invalid",
        )
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.vm = self.root / ".lima" / self.cfg.controller
        self.vm.mkdir(parents=True)
        self.template = LOCAL["TEMPLATE"].read_bytes()
        self.user = {"name": "siteops", "uid": 1000, "home": "/home/siteops"}
        self.row = {
            "name": self.cfg.controller,
            "hostname": "lima-" + self.cfg.controller,
            "status": "Stopped",
            "config": {
                "plain": True,
                "arch": "aarch64",
                "vmType": "vz",
                "ssh": {},
                "user": self.user,
            },
        }
        self.enterContext(patch.object(workspace, "HOME", self.root))
        self.yaml = self.vm / "lima.yaml"
        self.yaml.write_bytes(
            workspace.operator_template(self.template, self.cfg.ssh_user)
        )

    def test_candidate_keeps_each_site_configuration_separate(self):
        path = self.root / "next.json"
        path.write_text(json.dumps(self.cfg.settings()))
        path.chmod(0o600)
        read = LOCAL["candidate_profile"]
        self.assertEqual(read(self.site, self.cfg.controller, path), self.cfg)
        for name in (self.site.manager, self.site.controller, "other"):
            with self.assertRaises(ValueError):
                read(self.site, name, path)
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            read(self.site, self.cfg.controller, path)
        path.chmod(0o600)
        path.write_text(
            json.dumps(replace(self.cfg, controller_transport="tailscale").settings())
        )
        with self.assertRaises(ValueError):
            read(self.site, self.cfg.controller, path)

    def test_invalid_users_and_modified_yaml_never_reach_lima(self):
        for name in (
            "root",
            "docker",
            "dodcontrol",
            "a\nb",
            "/tmp",
            "other: ",
            "a" * 32,
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                workspace.operator_template(self.template, name)
        self.yaml.write_bytes(self.yaml.read_bytes() + b"mounts: [home]\n")
        with patch.object(workspace, "output") as call, self.assertRaises(ValueError):
            workspace.lima_controller(self.cfg.controller, self.cfg.manager)
        call.assert_not_called()

    def test_controller_checks_realized_login_and_preserves_lab(self):
        def check():
            with patch.object(workspace, "output", return_value=json.dumps(self.row)):
                return workspace.lima_controller(self.cfg.controller, self.cfg.manager)

        self.assertEqual(check(), self.row)
        for field, value in (("uid", 501), ("name", "other"), ("home", "/root")):
            with patch.dict(self.user, {field: value}), self.assertRaises(ValueError):
                check()
        self.yaml.write_bytes(self.template)
        with patch.dict(self.user, uid=501, home="/home/other.guest"):
            self.assertEqual(check(), self.row)

    def test_disposable_exercise_excludes_real_profiles_and_existing_services(self):
        run = LOCAL["operator"]
        for cfg in (
            replace(self.cfg, zone="example.org", domain="site.example.org"),
            replace(self.cfg, platform_ip="10.1.1.2"),
        ):
            with (
                patch.object(workspace, "Workspace") as app,
                self.assertRaises(ValueError),
            ):
                run(cfg, "verify-operator", None)
            app.assert_not_called()
        with tarfile.open(
            fileobj=io.BytesIO(LOCAL["archive"](self.cfg, "verify-operator"))
        ) as bundle:
            self.assertEqual(
                set(bundle.getnames()),
                {
                    "Caddyfile.in",
                    "pilot.py",
                    "compose.yaml",
                    "deployment.py",
                    "deployment.json",
                    "check_peers.py",
                    "proxy_check.py",
                },
            )
            self.assertEqual(
                deployment.parse(json.load(bundle.extractfile("deployment.json"))),
                self.cfg,
            )
        for command in (
            LOCAL["OPERATOR_CHECK"],
            LOCAL["EMPTY_OPERATOR"],
            LOCAL["EDGE_CODE"],
            LOCAL["pull_code"](),
            LOCAL["OPERATOR_PROBE"],
        ):
            subprocess.run(["bash", "-n"], text=True, input=command, check=True)
        subprocess.run(
            ["bash", "-n", str(ROOT / "pilot/bootstrap-controller")], check=True
        )

    def test_gateway_checks_refuse_live_listener_and_reuse_closed_connections(self):
        with patch.object(lab_gateway, "INNER", "127.0.0.1"):
            with socket.socket() as listener:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind((lab_gateway.INNER, 0))
                address = listener.getsockname()
                listener.listen(1)
                with self.assertRaises(OSError):
                    lab_gateway.check_listener(*address)
                with socket.create_connection(address, timeout=3) as client:
                    connection, _ = listener.accept()
                    connection.close()
                    self.assertEqual(client.recv(1), b"")
            lab_gateway.check_listener(*address)
            with self.assertRaises(ValueError):
                lab_gateway.check_listener("0.0.0.0", address[1])

    def test_browser_archive_separates_gateway_and_controller_files(self):
        payload = LOCAL["archive"](self.cfg, "browser-operator")
        with tarfile.open(fileobj=io.BytesIO(payload)) as bundle:
            names = bundle.getnames()
            self.assertEqual(len(names), len(set(names)))
            self.assertNotIn("Caddyfile", names)
            for source, name in (
                ("pilot/Caddyfile", "workspace.Caddyfile"),
                ("netbird/Caddyfile.in", "Caddyfile.in"),
                ("pilot/platform.Caddyfile", "platform.Caddyfile"),
            ):
                self.assertEqual(
                    bundle.extractfile(name).read(), (ROOT / source).read_bytes()
                )
            self.assertFalse(
                any(name.endswith((".key", ".crt", ".env")) for name in names)
            )
        for action in (
            "browser-operator",
            "verify-operator",
            "edge-operator",
            "vpn-operator",
            "loopback-operator",
        ):
            with (
                self.subTest(action=action),
                patch.object(workspace, "Workspace") as app,
            ):
                with self.assertRaises(ValueError):
                    LOCAL["operator"](
                        replace(
                            self.cfg, zone="example.org", domain="site.example.org"
                        ),
                        action,
                        None,
                    )
                app.assert_not_called()

    def test_browser_requires_distinct_certificates_and_real_socket_paths(self):
        check = LOCAL["browser_entry"]
        paths = [self.root / name for name in ("direct", "platform")]
        cert = "-----BEGIN CERTIFICATE-----\nQUJD\n-----END CERTIFICATE-----\n"
        other = cert.replace("QUJD", "REVG")

        def hello(data):
            return b"READY " + json.dumps(data).encode() + b"\n"

        with socket.socket(socket.AF_UNIX) as one, socket.socket(socket.AF_UNIX) as two:
            one.bind(str(paths[0]))
            two.bind(str(paths[1]))
            for line in (
                b"",
                b"READY []",
                hello([cert]),
                hello([cert, cert]),
                hello([cert, cert + other]),
                hello([cert, other + "PRIVATE KEY"]),
                hello(["x" * 13000, other]),
                hello([cert, []]),
            ):
                with self.assertRaises(ValueError):
                    check(self.cfg, paths, line)
            alias = self.root / "alias"
            alias.symlink_to(paths[0])
            with self.assertRaises(ValueError):
                check(self.cfg, [alias, paths[1]], hello([cert, other]))

    def test_browser_refuses_clinic_leak_and_wrong_trust_acceptance(self):
        check = LOCAL["browser_entry"]
        paths = [self.root / name for name in ("direct", "platform")]
        certs = [
            "-----BEGIN CERTIFICATE-----\n" + s + "\n-----END CERTIFICATE-----\n"
            for s in ("QUJD", "REVG")
        ]
        message = b"READY " + json.dumps(certs).encode() + b"\n"

        def request(path, host, cfg, uri, *, method="GET", lab_cert):
            if lab_cert != certs[paths.index(path)]:
                if wrong_trust:
                    return (204, "", b"")
                raise ssl.SSLCertVerificationError()
            if uri == "/workspace/wake":
                self.assertEqual(method, "POST")
                return (302, "location", b"")
            return (200 if uri == leak else 403, "", b"")

        probes = {"request": request, "entry": Mock(), "authorization": Mock()}
        with (
            socket.socket(socket.AF_UNIX) as one,
            socket.socket(socket.AF_UNIX) as two,
            patch.object(runpy, "run_path", return_value=probes),
            patch("builtins.print"),
        ):
            one.bind(str(paths[0]))
            two.bind(str(paths[1]))
            for leak, wrong_trust in (
                ("/_pilot/site", False),
                (deployment.CLINIC_READ_PATHS[0], False),
                (None, True),
            ):
                with self.assertRaises(ValueError):
                    check(self.cfg, paths, message)
            wrong_trust = False
            leak = None
            probes["entry"].reset_mock()
            check(self.cfg, paths, message)
            self.assertEqual(
                [call.kwargs["direct"] for call in probes["entry"].call_args_list],
                [True, False],
            )

    def test_mac_only_listener_needs_no_vpn_and_refuses_busy_ports(self):
        with patch.object(workspace, "output") as command, socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            reserved.listen(1)
            port = reserved.getsockname()[1]
            cfg = replace(self.cfg, https_port=port)
            with self.assertRaises(OSError):
                operator_listener.preflight(cfg, local=True)
            reserved.close()
            self.assertEqual(operator_listener.preflight(cfg, local=True), "127.0.0.1")
            command.assert_not_called()
        for target in (lab_gateway.INNER, lab_gateway.OUTER):
            self.assertEqual(
                operator_listener.forwarding(cfg, "127.0.0.1", target, local=True),
                f"127.0.0.1:{port}:{target}:{port}",
            )
        for ip, target in (
            ("0.0.0.0", lab_gateway.INNER),
            ("100.72.8.9", lab_gateway.OUTER),
            ("127.0.0.1", "127.0.0.1"),
        ):
            with self.assertRaises(ValueError):
                operator_listener.forwarding(cfg, ip, target, local=True)

    def test_vpn_endpoint_requires_online_mac_and_an_unreserved_port(self):
        cfg = replace(self.cfg, https_port=28444)
        ip = "100.73.22.4"
        status = {
            "BackendState": "Running",
            "Self": {"Online": True, "TailscaleIPs": [ip, "fd7a::1"]},
        }
        check = operator_listener.address
        other = {"TCP": {"443": {}}, "AllowFunnel": {"example.com:443": True}}
        self.assertEqual(check(cfg, status, other), ip)
        for key in ("TCP", "Web", "AllowFunnel"):
            conflict = {"28444" if key == "TCP" else "other:28444": True}
            with self.assertRaises(ValueError):
                check(cfg, status, {key: conflict})
        for changes in (
            {"https_port": 443},
            {"zone": "example.org", "domain": "auth.example.org"},
            {"platform_ip": "10.0.0.2"},
            {"controller_transport": "tailscale"},
        ):
            with self.assertRaises(ValueError):
                check(replace(cfg, **changes), status, {})
        for changes in (
            {"Online": False},
            {"TailscaleIPs": []},
            {"TailscaleIPs": [ip, ip]},
            {"TailscaleIPs": ["127.0.0.1"]},
            {"TailscaleIPs": ["192.168.0.3"]},
        ):
            with self.assertRaises(ValueError):
                check(cfg, dict(status, Self={**status["Self"], **changes}), {})

    def test_vpn_only_connects_to_synthetic_browser_addresses(self):
        cfg = replace(self.cfg, https_port=18450)
        ip = "100.80.4.2"
        for target in (lab_gateway.INNER, lab_gateway.OUTER):
            self.assertEqual(
                operator_listener.forwarding(cfg, ip, target),
                f"{ip}:18450:{target}:18450",
            )
        for target in ("127.0.0.1", "0.0.0.0", "::1", "example.org"):
            with self.assertRaises(ValueError):
                operator_listener.forwarding(cfg, ip, target)
        for other in ("0.0.0.0", "localhost", "127.0.0.1", "10.0.1.1"):
            with self.assertRaises(ValueError):
                operator_listener.forwarding(cfg, other, lab_gateway.INNER)
        lines = ["p123", "f3", f"n{ip}:18450"]
        verify = operator_listener.verify_listener
        verify(lines, 123, ip, 18450)
        for malformed in (
            [],
            ["p123"],
            ["p123", "n*:18450"],
            ["p123", "n127.0.0.1:18450"],
            lines + ["n*:18450"],
            ["p1", *lines[1:]],
        ):
            with self.assertRaises(ValueError):
                verify(malformed, 123, ip, 18450)

    def test_vpn_closes_failed_forward_before_reusing_port(self):
        cfg = replace(self.cfg, https_port=18450)
        ip = "100.80.4.2"
        with (
            patch.object(operator_listener, "preflight", return_value=ip),
            patch.object(subprocess, "Popen") as launch,
            patch.object(
                operator_listener.select, "select", return_value=([1], [], [])
            ),
            patch.object(workspace, "output", return_value=f"p123\nf3\nn{ip}:18450"),
        ):
            child = launch.return_value.__enter__.return_value
            child.pid = 123
            child.stdout.readline.return_value = b"ready\n"
            with (
                self.assertRaises(TimeoutError),
                operator_listener.forward(cfg, ["ssh"], "vm", lab_gateway.OUTER),
            ):
                raise TimeoutError
            child.terminate.assert_called_once()
            child.wait.assert_called_once()
            self.assertIn(
                f"{ip}:18450:{lab_gateway.OUTER}:18450", launch.call_args.args[0]
            )
            self.assertNotIn("-g", launch.call_args.args[0])

    def test_inventory_failure_never_starts_or_removes_a_project(self):
        probe = LOCAL["EMPTY_OPERATOR"]
        for reply in (
            ":",
            "return 1",
            "echo existing",
            "if [[ $1 == volume ]]; then echo existing; fi",
        ):
            script = (
                "set -eu\nfunction flock { :; }\nfunction docker { "
                + reply
                + "; }\n"
                + probe
            )
            # Run only the guard, with a sentinel in place of staging and cleanup.
            script += "exit 0\n"
            status = subprocess.run(
                ["bash", "-c", script],
                env={"HOME": str(self.root), "PATH": "/usr/bin:/bin"},
                check=False,
                capture_output=True,
            )
            self.assertEqual(status.returncode == 0, reply == ":", status.stderr)
