"""Test the exact Docker startup failure allowed in the retained lab."""

import io
import json
import runpy
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from netbird import resume
from pilot import deployment

ROOT = Path(__file__).resolve().parents[1]
LOCAL = runpy.run_path(str(ROOT / "pilot/local-controller"))


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.site = deployment.load(ROOT / "pilot/deployment.example.json")
        self.cfg = LOCAL["profile"](self.site, "local-restart-test")
        self.port = self.cfg.controller_port
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.spec = {"name": resume.PROJECT, "services": {}}
        self.rows = []
        for index, role in enumerate(("dashboard", "edge", "management")):
            image = role + "@sha256:" + "a" * 64
            self.spec["services"][role] = {"image": image}
            self.rows.append(
                {
                    "Id": str(index) * 64,
                    "State": {
                        "Status": "running",
                        "Error": "",
                        "ExitCode": 0,
                        "OOMKilled": False,
                    },
                    "Config": {
                        "Image": image,
                        "Env": [],
                        "Labels": {
                            "com.docker.compose.service": role,
                            "com.docker.compose.project": resume.PROJECT,
                            "com.docker.compose.project.working_dir": str(self.root),
                            "com.docker.compose.project.config_files": str(
                                self.root / "compose.yaml"
                            ),
                        },
                    },
                    "HostConfig": {
                        "NetworkMode": "default",
                        "RestartPolicy": {"Name": "unless-stopped"},
                        "PortBindings": {},
                    },
                }
            )
        _, edge, management = self.rows
        edge["HostConfig"]["PortBindings"] = {
            f"{self.port}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(self.port)}]
        }
        management["HostConfig"]["NetworkMode"] = "container:" + edge["Id"]
        management["Config"]["Env"] = ["NB_SETUP_PAT_ENABLED=false"]
        management["State"].update(
            Status="exited", Error=resume.ERROR + edge["Id"], ExitCode=128
        )
        self.pilot = Mock(ROOT=self.root, PRIVATE=self.private)
        self.pilot.profile.return_value = self.cfg
        self.pilot.configured_origin.return_value = (
            self.pilot.local_origin.return_value
        ) = self.cfg.controller_origin

    def run_check(self, command):
        command.side_effect = [
            json.dumps(self.spec),
            "\n".join(row["Id"] for row in self.rows),
            json.dumps(self.rows),
            self.rows[2]["Id"],
        ]
        with (
            patch.object(Path, "cwd", return_value=self.root),
            redirect_stdout(io.StringIO()),
        ):
            resume.resume(self.pilot, self.cfg.fingerprint())

    def test_moved_controller_requires_its_own_compose_file(self):
        def identify(moved):
            return resume.select(
                self.rows, self.spec, self.root, self.port, moved=moved
            )

        with self.assertRaises(ValueError):
            identify(True)
        for row in self.rows:
            row["Config"]["Labels"]["com.docker.compose.project.config_files"] = str(
                self.root / "compose.local.yaml"
            )
        self.assertEqual(identify(True), self.rows[2]["Id"])
        with self.assertRaises(ValueError):
            identify(False)

    @patch.object(resume, "command")
    def test_retry_only_existing_management_and_check_issuer(self, command):
        self.run_check(command)
        self.assertEqual(command.call_count, 4)
        self.assertEqual(
            command.call_args.args, ("docker", "start", self.rows[2]["Id"])
        )
        self.pilot.ready.assert_called_once_with()
        self.pilot.api.assert_not_called()

    @patch.object(resume, "command")
    def test_respect_running_or_deliberately_stopped_services(self, command):
        for status in ("running", "exited"):
            for row in self.rows:
                row["State"].update(Status=status, Error="", ExitCode=0)
            command.reset_mock()
            self.run_check(command)
            self.assertEqual(command.call_count, 3)
            self.assertEqual(command.call_args.args[:2], ("docker", "inspect"))
        self.pilot.ready.assert_not_called()

    def test_fail_closed_on_other_error_or_changed_stack(self):
        cases = [
            (2, "State", {"Error": resume.ERROR + "f" * 64}),
            (2, "State", {"Error": "unrelated error"}),
            (2, "State", {"Status": "running"}),
            (2, "State", {"ExitCode": 1}),
            (2, "State", {"OOMKilled": True}),
            (1, "State", {"Status": "exited"}),
            (0, "State", {"Status": "exited"}),
            (2, "HostConfig", {"NetworkMode": "container:" + "f" * 64}),
            (0, "HostConfig", {"NetworkMode": "host"}),
            (1, "HostConfig", {"RestartPolicy": {"Name": "always"}}),
            (2, "Config", {"Env": ["NB_SETUP_PAT_ENABLED=true"]}),
            (1, "Config", {"Image": "another@sha256:" + "4" * 64}),
            (0, "Config.Labels", {"com.docker.compose.project": "other"}),
            (1, "Config.Labels", {"com.docker.compose.project.working_dir": "/tmp"}),
            (
                2,
                "Config.Labels",
                {
                    "com.docker.compose.project.config_files": str(
                        self.root / "compose.yaml"
                    )
                    + ",extra"
                },
            ),
        ]
        for index, path, changes in cases:
            with (
                self.subTest(index=index, changes=changes),
                self.assertRaises(ValueError),
            ):
                rows = deepcopy(self.rows)
                part = rows[index]
                for key in path.split("."):
                    part = part[key]
                part.update(changes)
                resume.select(rows, self.spec, self.root, self.port)
        for index in (0, 1, 2):
            rows = deepcopy(self.rows)
            rows[index]["HostConfig"]["PortBindings"] = {
                "443/tcp": [{"HostIp": "0.0.0.0", "HostPort": "443"}]
            }
            with self.assertRaises(ValueError):
                resume.select(rows, self.spec, self.root, self.port)

    @patch.object(resume, "command")
    def test_refuse_rehearsal_or_wrong_profile_before_docker(self, command):
        for name in ("tls-rehearsal", "proxy-test-fake"):
            path = self.private / name
            path.mkdir()
            with self.assertRaises(ValueError):
                self.run_check(command)
            path.rmdir()
        self.pilot.profile.return_value = self.site
        with self.assertRaises(ValueError):
            self.run_check(command)
        self.pilot.profile.return_value = self.cfg
        self.pilot.configured_origin.return_value = self.cfg.origin("login")
        with self.assertRaises(ValueError):
            self.run_check(command)
        command.assert_not_called()

    def test_installation_requires_an_idle_lab_and_pinned_identity(self):
        subprocess.run(
            ["bash", "-n"], input=LOCAL["INSTALL_RECOVERY"], text=True, check=True
        )
        with (
            patch.object(LOCAL["workspace"], "local_operator") as operator,
            patch.object(subprocess, "run") as run,
            redirect_stdout(io.StringIO()),
        ):
            LOCAL["install_recovery"](self.site, self.cfg)
            operator.return_value.ensure_controller.assert_called_once_with()
            self.assertIn(b"with locked_lab():", run.call_args_list[0].kwargs["input"])
            unit = run.call_args.args[0][-1]
            self.assertIn("User=dodcontrol", unit)
            self.assertIn("After=docker.service", unit)
            self.assertIn("WantedBy=docker.service", unit)
            self.assertIn(self.cfg.fingerprint(), unit)
            self.assertNotIn("@", unit)
            self.assertEqual(
                run.call_args.kwargs["input"], (ROOT / "netbird/resume.py").read_bytes()
            )
            run.reset_mock()
            run.side_effect = subprocess.CalledProcessError(1, ["verify"])
            with self.assertRaises(subprocess.CalledProcessError):
                LOCAL["install_recovery"](self.site, self.cfg)
            self.assertEqual(run.call_count, 1)
