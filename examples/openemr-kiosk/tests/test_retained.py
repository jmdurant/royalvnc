"""Tests for retained infrastructure. No live Google, DNS or Proxmox calls."""

import json
import os
import plistlib
import runpy
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pilot import clinic, deployment, manager, observe, workspace


class LoginAgentTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.job = self.base / "supervisor.plist"
        self.clinic = self.base / "clinic.plist"
        self.enterContext(
            patch.multiple(
                workspace,
                BASE=self.base,
                SCRIPT=self.base / "workspace.py",
                PLIST=self.job,
                CLINIC_PLIST=self.clinic,
            )
        )
        self.enterContext(patch.dict(os.environ, DOD_AGENT_PYTHON=sys.executable))

    def updater(self):
        modules = {
            "clinic": clinic,
            "deployment": deployment,
            "observe": observe,
            "workspace": workspace,
        }
        with patch.dict(sys.modules, modules):
            script = Path(__file__).resolve().parents[1] / "pilot" / "update-agents"
            return runpy.run_path(str(script))["main"].__globals__

    def test_refresh_stops_before_agent_changes_on_maintenance_or_unknown_state(self):
        agent = self.updater()
        app = Mock()
        app.cfg.fingerprint.return_value = "a" * 64
        app.cfg.node = "manager"
        app.manager_ssh.return_value = ["ssh"]
        for rc, response in [(0, b""), (1, b"clear\n"), (0, b"busy\n")]:
            with (
                patch.object(
                    subprocess,
                    "run",
                    return_value=SimpleNamespace(returncode=rc, stdout=response),
                ),
                self.assertRaisesRegex(SystemExit, "finish desktop maintenance"),
            ):
                agent["check_maintenance"](app)
        with patch.object(
            subprocess,
            "run",
            return_value=SimpleNamespace(returncode=0, stdout=b"clear\n"),
        ):
            agent["check_maintenance"](app)

    def test_agent_upgrade_restores_code_on_failed_verification(self):
        agent = self.updater()
        root = self.base.resolve()
        incoming = root / "incoming"
        incoming.mkdir()
        old = dict.fromkeys(agent["FILES"], b"# prior\n")
        new = dict.fromkeys(agent["FILES"], b"# updated\n")
        agent["write"](root, old)
        agent["write"](incoming, new)
        profile = root / "deployment.json"
        profile.write_text("{}")
        versions = []
        app = Mock(local=None)
        verify = Mock(side_effect=[None, ValueError("health failed")])
        with (
            patch.dict(
                agent,
                ROOT=root,
                HERE=incoming,
                validate=verify,
                check_maintenance=Mock(),
                idle=Mock(),
                stop_clinic=Mock(),
                start=lambda: versions.append(agent["bundle"](root)),
            ),
            patch.object(workspace, "Workspace", return_value=app),
            patch.object(deployment, "load", return_value=app.cfg),
            patch.object(subprocess, "run", return_value=SimpleNamespace(returncode=0)),
            patch.object(sys, "argv", ["update-agents", "--apply"]),
            patch.object(os, "umask"),
            patch("builtins.print"),
            self.assertRaisesRegex(SystemExit, "Restored"),
        ):
            agent["main"]()
        self.assertEqual(versions, [new, old])
        self.assertEqual(agent["bundle"](root), old)
        (backup,) = root.glob("before-agents-*")
        self.assertEqual(agent["bundle"](backup), old)
        self.assertEqual(set(backup.iterdir()), {backup / name for name in old})
        self.assertEqual(profile.read_text(), "{}")

    def test_upgrade_and_rollback_before_local_controllers_preserve_exact_files(self):
        agent = self.updater()
        root = self.base.resolve()
        incoming = root / "incoming"
        incoming.mkdir()
        template = agent["TEMPLATE"]
        cfg = SimpleNamespace(controller_transport="tailscale")
        current = dict.fromkeys(agent["FILES"], b"# current\n")
        earlier = {k: v for k, v in current.items() if k != template}
        agent["write"](root, earlier)
        agent["write"](incoming, current)
        with patch.dict(agent, ROOT=root, HERE=incoming):
            before = agent["bundle"](root)
            self.assertEqual(agent["changes"](cfg, before, current), [template])
            agent["install"](current, before)
            self.assertEqual(agent["bundle"](root), current)
            self.assertEqual((root / template).stat().st_mode & 0o777, 0o600)
            agent["install"](before, current)
            self.assertEqual(agent["bundle"](root), earlier)
            self.assertFalse((root / template).exists())
            (root / template).symlink_to("gone")
            with self.assertRaises(ValueError):
                agent["bundle"](root)
            (incoming / template).unlink()
            with self.assertRaises(ValueError):
                agent["bundle"](incoming)

    def test_lima_refresh_requires_the_same_template_as_the_running_instance(self):
        agent = self.updater()
        cfg = SimpleNamespace(
            controller_transport="lima", controller="control-lab", ssh_user="operator"
        )
        vm = self.base / ".lima" / cfg.controller / "lima.yaml"
        vm.parent.mkdir(parents=True)
        vm.write_bytes(b"selected")
        with patch.object(workspace, "HOME", self.base):
            for candidate in ({}, {"controller.yaml": b"other"}):
                with self.assertRaises(ValueError):
                    agent["changes"](cfg, {}, candidate)
            self.assertEqual(
                agent["changes"](cfg, {}, {"controller.yaml": b"selected"}),
                ["controller.yaml"],
            )

    def test_operator_refresh_rejects_incompatible_backup_and_different_user(self):
        agent = self.updater()
        cfg = SimpleNamespace(
            controller_transport="lima", controller="next", ssh_user="staffops"
        )
        vm = self.base / ".lima" / cfg.controller / "lima.yaml"
        vm.parent.mkdir(parents=True)
        template = b"plain: true\n"
        vm.write_bytes(workspace.operator_template(template, cfg.ssh_user))
        current = {
            "controller.yaml": template,
            "workspace.py": Path(workspace.__file__).read_bytes(),
        }
        with patch.object(workspace, "HOME", self.base):
            self.assertEqual(agent["changes"](cfg, current, current), [])
            with self.assertRaises(ValueError):
                agent["changes"](
                    cfg,
                    current,
                    dict(current, **{"workspace.py": b"# def operator_template("}),
                )
            cfg.ssh_user = "changed"
            with self.assertRaises(ValueError):
                agent["changes"](cfg, current, current)

    def test_agent_upgrade_requires_health_from_current_deployment(self):
        agent = self.updater()
        status = self.base / "health.json"

        def sample(profile):
            status.write_text(
                json.dumps({"checked": 101, "profile": profile, "checks": {}})
            )

        sample("other")
        cfg = Mock()
        cfg.fingerprint.return_value = "current"
        with (
            patch.dict(agent, ROOT=self.base),
            patch.object(deployment, "load", return_value=cfg),
            patch.object(subprocess, "run"),
            patch.object(agent["time"], "sleep"),
            patch.object(agent["time"], "time", return_value=100),
            patch.object(workspace.status_view, "healthy", return_value=True),
        ):
            with self.assertRaises(TimeoutError):
                agent["start"]()
            sample("current")
            agent["start"]()

    def test_reject_selector_relative_and_redirected_runtime(self):
        for path in ("/usr/bin/python3", "python3", "./python3"):
            with (
                patch.dict(os.environ, DOD_AGENT_PYTHON=path),
                self.assertRaises(ValueError),
            ):
                workspace.agent_python()
        shim = self.base / "shim"
        shim.write_text("#!/bin/sh\nexit 1\n")
        shim.chmod(0o700)
        with (
            patch.dict(os.environ, DOD_AGENT_PYTHON=str(shim)),
            patch.object(
                workspace,
                "output",
                return_value=json.dumps([True, sys.executable, sys.base_prefix]),
            ),
            self.assertRaises(ValueError),
        ):
            workspace.agent_python()

    def test_installed_agents_and_manual_launcher_use_same_python(self):
        cfg = Mock(
            desktop="assigned", manager="host", application="", additional_desktops=()
        )
        cfg.plan.return_value = {"bookmark": "https://example.invalid/"}
        desk = self.base / cfg.desktop
        desk.mkdir(mode=0o700)
        (desk / "manager_hosts").touch(mode=0o600)
        (self.base / "clinic").mkdir()
        (self.base / "clinic/retained-clinic").touch()
        app = workspace.Workspace(cfg)
        binary = str(self.base / "Python With Spaces")
        with (
            patch.object(workspace, "agent_python", return_value=binary),
            patch.object(workspace.shutil, "which", return_value=str(self.base)),
        ):
            app.install()
            app.install_clinic()
        for path, op in ((self.job, "supervise"), (self.clinic, "serve-clinic")):
            job = plistlib.loads(path.read_bytes())
            self.assertEqual(
                job["ProgramArguments"], [binary, "-B", str(workspace.SCRIPT), op]
            )
        self.assertIn(
            f"exec '{binary}' -B", (self.base / "OpenEMR Pilot.command").read_text()
        )
        for name in ("status.html", "status_view.py", "deployment.py", "clinic.py"):
            self.assertTrue((self.base / name).is_file())

    def test_supervisor_relaunch_does_not_count_as_new_boot(self):
        first = workspace.boot_record(None, "profile", "a" * 64, 120)
        self.assertFalse(first["new_boot"])
        self.assertEqual(first["attempts"], 1)
        second = workspace.boot_record(
            dict(first, healthy=131), "profile", "a" * 64, 180
        )
        self.assertEqual(
            (second["started"], second["healthy"], second["attempts"]), (120, 131, 2)
        )
        self.assertFalse(second["new_boot"])
        boot = workspace.boot_record(second, "profile", "b" * 64, 400)
        self.assertTrue(boot["new_boot"])
        self.assertNotIn("healthy", boot)
        self.assertEqual(boot["attempts"], 1)
        self.assertTrue(
            workspace.boot_record(boot, "profile", "b" * 64, 410)["new_boot"]
        )
        self.assertFalse(
            workspace.boot_record(boot, "other", "c" * 64, 410)["new_boot"]
        )

    def test_requires_both_jobs_bookmark_and_all_checks(self):
        cfg = Mock()
        cfg.plan.return_value = {"bookmark": "https://test.example.invalid/"}
        cfg.fingerprint.return_value = "f" * 64
        self.enterContext(patch.object(workspace, "boot_marker", return_value="a" * 64))
        status = workspace.Startup(cfg)
        for path, label, action in [
            (self.job, workspace.LABEL, "supervise"),
            (self.clinic, workspace.LABEL + ".clinic", "serve-clinic"),
        ]:
            path.write_bytes(
                plistlib.dumps(
                    {
                        "Label": label,
                        "RunAtLoad": True,
                        "KeepAlive": True,
                        "WorkingDirectory": str(self.base),
                        "ProgramArguments": [
                            sys.executable,
                            "-B",
                            str(workspace.SCRIPT),
                            action,
                        ],
                    }
                )
            )
        state = self.enterContext(
            patch.object(workspace, "output", return_value="\tstate = running")
        )
        ok = {**dict.fromkeys(workspace.status_view.CHECKS, True), "vm": "stopped"}
        bookmark = self.base / "OpenEMR Workspace.webloc"
        bookmark.write_bytes(plistlib.dumps({"URL": "https://old.example.invalid/"}))
        status.check(ok)
        self.assertNotIn("healthy", status.record)
        bookmark.write_bytes(plistlib.dumps({"URL": cfg.plan()["bookmark"]}))
        status.check({**ok, "directory": False})
        state.assert_not_called()
        state.side_effect = ["\tstate = running", "\tstate = waiting"]
        status.check(ok)
        self.assertNotIn("healthy", status.record)
        state.side_effect = None
        status.check(ok)
        saved = json.loads(status.file.read_bytes())
        self.assertIn("healthy", saved)
        display = workspace.status_view.startup_summary(saved)
        self.assertNotIn("profile", display)
        self.assertNotIn("marker", display)


class CertificateTests(unittest.TestCase):
    def test_warn_at_thirty_days_without_rounding_into_the_window(self):
        now = 1_700_000_000
        expiry = now + 30 * 86400
        pin = "a" * 64
        values = {"pin": pin, "controller": expiry, "proxy": expiry + 1}
        result = workspace.certificate_report(values, pin, now)
        self.assertTrue(result["controller"]["renew_within_30_days"])
        self.assertFalse(result["proxy"]["renew_within_30_days"])
        self.assertEqual(result["controller"]["days_left"], 30)
        self.assertEqual(result["controller"]["expires_utc"], "2023-12-14T22:13:20Z")

    def test_browser_uses_four_verified_loopback_handshakes_and_earliest_expiry(self):
        from unittest.mock import MagicMock

        cfg = replace(
            deployment.load(
                Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
            ),
            assignment="https",
            https_port=23001,
        )
        context = MagicMock()
        conn = context.wrap_socket.return_value.__enter__.return_value
        conn.getpeercert.side_effect = [
            {"notAfter": f"Jan  {d} 08:06:00 2027 GMT"} for d in (3, 4, 1, 5)
        ]
        with (
            patch.object(workspace.ssl, "create_default_context", return_value=context),
            patch.object(
                workspace.socket,
                "gethostbyname_ex",
                return_value=("", [], ["127.0.0.1"]),
            ) as lookup,
            patch.object(workspace.socket, "create_connection") as connect,
        ):
            self.assertEqual(
                workspace.browser_expiry(cfg),
                workspace.ssl.cert_time_to_seconds("Jan  1 08:06:00 2027 GMT"),
            )
            self.assertEqual(
                [
                    c.kwargs["server_hostname"]
                    for c in context.wrap_socket.call_args_list
                ],
                cfg.plan()["dns"],
            )
            self.assertEqual(
                [c.args[0] for c in connect.call_args_list], [("127.0.0.1", 23001)] * 4
            )
            lookup.return_value = ("", [], ["127.0.0.1", "100.65.2.4"])
            with self.assertRaises(ValueError):
                workspace.browser_expiry(cfg)
            self.assertEqual(connect.call_count, 4)

    def test_local_expiry_is_validated_separately_from_private_ssh_report(self):
        values = {"pin": "a" * 64, "controller": 9999999, "proxy": 9999999}
        result = workspace.certificate_report(values, values["pin"], 100, browser=102)
        self.assertTrue(result["browser"]["renew_within_30_days"])
        self.assertNotIn("browser", values)
        for bad in (True, 100, "102", 253402300800):
            with self.assertRaises(ValueError):
                workspace.certificate_report(values, values["pin"], 100, browser=bad)

    def test_wrong_pin_or_invalid_certificate_data_fails_closed(self):
        values = {"pin": "a" * 64, "controller": 200, "proxy": 201}
        for change in (
            {"pin": "b" * 64},
            {"controller": 100},
            {"proxy": 99},
            {"proxy": True},
            {"extra": 200},
            {"controller": "200"},
            {"controller": 253402300800},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                workspace.certificate_report({**values, **change}, "a" * 64, 100)

    def test_employee_probe_preserves_observation_time_and_runs_once_per_cycle(self):
        pool, probe = Mock(), Mock()
        future = pool.submit.return_value
        monitor = workspace.BackgroundMonitor("Assignment check failed", 0)
        future.done.return_value = False
        monitor.start(pool, probe)
        self.assertEqual(monitor.poll(pool, probe), {"pending": True})
        future.done.return_value = True
        future.result.return_value = {"checked": 125, "warm": 1}
        self.assertEqual(monitor.poll(pool, probe), {"checked": 125, "warm": 1})
        pool.submit.assert_called_once_with(probe)
        monitor.start(pool, probe)
        self.assertEqual(pool.submit.call_count, 2)

    def test_probe_does_not_block_or_duplicate_and_redacts_failure(self):
        pool, probe = Mock(), Mock()
        future = pool.submit.return_value
        monitor = workspace.BackgroundMonitor("Unable to verify private TLS", 3600)
        with patch.object(workspace.time, "monotonic", return_value=10) as clock:
            future.done.return_value = False
            for _ in range(2):
                self.assertEqual(monitor.poll(pool, probe), {"pending": True})
            future.result.assert_not_called()
            future.done.return_value = True
            future.result.side_effect = [ValueError("sensitive"), {"controller": {}}]
            error = monitor.poll(pool, probe)
            self.assertEqual(error["error"], "Unable to verify private TLS")
            clock.return_value = 129
            self.assertEqual(monitor.poll(pool, probe), error)
            pool.submit.assert_called_once_with(probe)
            clock.return_value = 130
            ok = monitor.poll(pool, probe)
            self.assertIn("controller", ok)
            clock.return_value = 3729
            self.assertEqual(monitor.poll(pool, probe), ok)
            self.assertEqual(pool.submit.call_count, 2)


class OperatorTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(workspace, "BASE", folder))
        self.cfg = deployment.load(
            Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
        )
        self.app = workspace.Workspace(self.cfg)

    def test_capacity_uses_sparse_disk_volume_and_separate_manager_probe(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home)
            self.app.desk = path
            self.app.ssh_config = path / "ssh.config"
            with self.assertRaises(FileNotFoundError):
                self.app.storage()
            volume = path / "external"
            volume.mkdir()
            (volume / "disk").write_bytes(b"retained")
            (path / "disk").symlink_to(volume / "disk")
            with (
                patch.object(self.app, "manager_ssh", return_value=["pinned"]),
                patch.object(
                    workspace.shutil,
                    "disk_usage",
                    return_value=SimpleNamespace(free=2**30),
                ) as usage,
                patch.object(workspace, "output", return_value="2048") as remote,
            ):
                self.assertEqual(
                    self.app.storage(),
                    {"mac_mib": 1024, "manager_mib": 2048, "reserve_mib": 8192},
                )
                usage.assert_called_with((volume / "disk").resolve())
                self.assertEqual(
                    remote.call_args.args[0][:2], ["pinned", self.app.cfg.node]
                )
                config = path / "storage-reserve-mib"
                config.write_text("512\n")
                self.assertEqual(self.app.storage()["reserve_mib"], 512)
                remote.return_value = "not a number"
                with self.assertRaises(ValueError):
                    self.app.storage()
                config.write_text("0")
                with self.assertRaises(ValueError):
                    self.app.storage()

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
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app.ssh_config = home / "ssh.config"
        self.app.ensure()
        state.return_value = "Stopped"
        (home / "disk").write_bytes(b"retained")
        (home / "lima.yaml").write_text("# plain: true\n")
        with self.assertRaises(RuntimeError):
            self.app.ensure()
        run.assert_not_called()
        (home / "lima.yaml").write_text("plain: true\n")
        self.app.ensure()
        self.assertEqual(run.call_args.args[0][-1], self.cfg.manager)
        self.assertNotIn("--name", run.call_args.args[0])

    def test_wait_for_existing_external_disk_before_starting_manager(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app.ssh_config = home / "ssh.config"
        (home / "lima.yaml").write_text("plain: true\n")
        disk = home / "external" / "disk"
        (home / "disk").symlink_to(disk)
        self.enterContext(patch.object(self.app, "machine", return_value="Stopped"))
        run = self.enterContext(patch.object(workspace, "output"))
        with self.assertRaises(FileNotFoundError):
            self.app.ensure()
        self.assertFalse(disk.parent.exists())
        disk.parent.mkdir()
        disk.touch()
        with self.assertRaises(ValueError):
            self.app.ensure()
        disk.write_bytes(b"retained")
        with (
            patch.object(workspace.os, "access", return_value=False),
            self.assertRaises(ValueError),
        ):
            self.app.ensure()
        run.assert_not_called()
        self.app.ensure()
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][:2], [workspace.LIMA, "start"])
        self.assertEqual(disk.read_bytes(), b"retained")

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

    def test_five_signed_out_routes_check_callback_and_pkce_without_following(self):
        with self.assertRaises(ValueError):
            self.app.routes()
        cfg = replace(self.cfg, assignment="https")
        app = workspace.Workspace(cfg)
        ip = "100.64.0.7"
        target = (
            f"302 {cfg.origin('login')}/oauth2/auth?client_id=netbird-dashboard"
            f"&redirect_uri={cfg.origin('login')}/api/reverse-proxy/callback"
            "&code_challenge_method=S256&state=fake&code_challenge=" + "a" * 43
        )
        with (
            patch.object(
                workspace.socket, "gethostbyname_ex", return_value=("host", [], [ip])
            ),
            patch.object(workspace, "output") as run,
        ):
            run.side_effect = [ip, target] * 5
            self.assertEqual(
                app.routes(), dict.fromkeys(workspace.EMPLOYEE_ROUTES, True)
            )
            commands = [c.args[0] for c in run.call_args_list[1::2]]
            self.assertEqual(
                [x[-1] for x in commands],
                [
                    cfg.origin("workspace") + "/",
                    cfg.origin("desktop") + "/workspace",
                    cfg.origin("desktop") + "/open",
                    cfg.origin("desktop") + "/",
                    cfg.origin("desktop") + "/workspace/wake",
                ],
            )
            for index, cmd in enumerate(commands):
                self.assertEqual("POST" in cmd, index == 4)
                self.assertIn("--resolve", cmd)
                for flag in ("--location", "-L", "-k", "--insecure", "--cookie"):
                    self.assertNotIn(flag, cmd)
            run.side_effect = [
                ip,
                target + "#unexpected",
                ip,
                target.replace("/callback", "/wrong"),
                ip,
                target.replace("S256", "plain"),
                ip,
                "200 ",
                ip,
                TimeoutError(),
            ]
            self.assertEqual(
                app.routes(), dict.fromkeys(workspace.EMPLOYEE_ROUTES, False)
            )
            self.assertEqual(run.call_count, 20)
            self.assertFalse(app.probe("workspace", bookmark=True, route="wake"))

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
