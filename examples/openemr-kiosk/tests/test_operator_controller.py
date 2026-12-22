"""The operator template and the disposable NetBird run must stay isolated."""

import io
import json
import runpy
import subprocess
import tarfile
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from pilot import deployment, workspace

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
