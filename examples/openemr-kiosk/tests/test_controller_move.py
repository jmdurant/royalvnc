"""Verify the offline controller copy, existing identity and Mac-only browser path."""

import io
import json
import runpy
import tarfile
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from netbird import mac_gateway
from pilot import controller_move as move
from pilot import deployment, mac_application, mac_roster, workspace


class ControllerMoveTests(unittest.TestCase):
    def setUp(self):
        self.site = replace(
            deployment.load(move.ROOT / "pilot/deployment.example.json"),
            assignment="https",
            domain="employee.example.org",
            zone="example.org",
            desktop="chart",
            https_port=22443,
        )
        self.target = replace(
            self.site,
            controller="retained-mac",
            controller_transport="lima",
            ssh_user="ops",
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def test_binding_changes_only_the_controller_location(self):
        file = self.base / "controller-local.json"
        self.assertIsNone(workspace.local_binding(self.site, file))
        file.write_text(json.dumps(move.binding(self.site, self.target)))
        file.chmod(0o600)
        self.assertEqual(workspace.local_binding(self.site, file), self.target)
        with self.assertRaises(ValueError):
            workspace.local_binding(replace(self.site, desktop="changed"), file)
        with (
            patch.object(workspace, "BASE", self.base),
            patch.object(deployment, "MAC", file),
            patch.object(deployment, "load", return_value=self.site),
        ):
            app = workspace.Workspace(self.site)
            self.assertEqual(app.cfg.fingerprint(), self.site.fingerprint())
            with (
                patch.object(
                    workspace, "local_ssh", return_value=(["ssh"], "vm")
                ) as ssh,
                patch.object(app, "manager_ssh", return_value=["ssh"]),
            ):
                first, _ = app.supervisor_links()
                ssh.assert_called_once_with(
                    self.target.controller, self.site.manager, "ops"
                )
                self.assertIn("127.0.0.1:22443:127.0.0.3:22443", first)
                self.assertNotIn("127.0.0.1:22443:127.0.0.1:22443", first)
            with (
                patch.object(
                    workspace.socket,
                    "gethostbyname_ex",
                    return_value=("test", [], ["127.0.0.1"]),
                ),
                patch.object(workspace, "output", return_value="204") as command,
            ):
                self.assertTrue(app.probe("workspace"))
                self.assertEqual(command.call_count, 1)
                self.assertEqual(command.call_args.args[0][0], "/usr/bin/curl")
            with patch.object(
                workspace.socket,
                "gethostbyname_ex",
                return_value=("test", [], ["100.75.10.1"]),
            ):
                self.assertFalse(app.probe("workspace"))
        file.chmod(0o644)
        with self.assertRaises(ValueError):
            workspace.local_binding(self.site, file)

    def test_idle_uses_json_desktop_list_for_agent_module(self):
        site = replace(
            self.site, additional_desktops=self.roster().additional_desktops[:1]
        )
        with (
            patch.object(
                move,
                "agent_tools",
                return_value={
                    "deployment": deployment,
                    "workspace": workspace,
                    "idle": lambda app: self.assertEqual(app.cfg, site),
                },
            ),
            patch.object(workspace, "local_binding", return_value=None),
        ):
            move.idle(site)

    def test_local_names_round_trip_without_changing_unrelated_names(self):
        original = "127.0.0.1 localhost\n10.1.2.3 other.example.org\n"
        local = move.edit_hosts(original, self.site, True)
        self.assertEqual(move.edit_hosts(local, self.site, True), local)
        self.assertEqual(move.edit_hosts(local, self.site, False), original)
        for name in self.site.plan()["dns"]:
            self.assertEqual(local.count(name), 1)
        with self.assertRaises(ValueError):
            move.edit_hosts(
                original + "127.0.0.1 CHART.EMPLOYEE.EXAMPLE.ORG.\n", self.site, True
            )
        with self.assertRaises(ValueError):
            move.edit_hosts(local + local, self.site, False)

    def roster(self):
        return replace(
            self.site,
            additional_desktops=(
                deployment.Application(
                    "reports", 2211, "10.96.91.41", "Reports", "Reports team"
                ),
                deployment.Desktop(
                    "west", 2210, "10.96.91.46", "west-care", "West clinical"
                ),
            ),
        )

    def names_fixture(self):
        application = replace(
            self.site, additional_desktops=self.roster().additional_desktops[:1]
        )
        base = self.base / "controller-local"
        base.mkdir(mode=0o700)
        self.enterContext(
            patch.multiple(move, BASE=base, BINDING=self.base / "controller-local.json")
        )
        self.enterContext(
            patch.object(deployment, "MAC", self.base / "deployment.json")
        )
        blank = "127.0.0.1 localhost\n192.0.2.1 unrelated.example.org\n"
        mac_roster.snapshot.write(base / "hosts.before", blank.encode())
        before = move.edit_hosts(blank, self.site, True).encode()
        preview = move.edit_hosts(blank, application, True).encode()
        for path, data in (
            (deployment.MAC, self.site.settings()),
            (base / "destination.json", self.target.settings()),
            (move.BINDING, move.binding(self.site, self.target)),
        ):
            mac_roster.snapshot.write(path, json.dumps(data).encode())
        return application, before, preview

    def test_only_the_exact_reviewed_extra_name_may_be_reserved(self):
        app, before, preview = self.names_fixture()
        for text in (before, preview):
            files = mac_roster.planned_files(self.site, self.target, app, text)
            self.assertEqual(files["hosts.preview"], preview)
        for change in (
            preview + b"# edit",
            before + preview,
            preview.replace(b"127.0.0.1", b"127.0.0.2"),
            before.replace(b"unrelated", b"modified"),
        ):
            with self.assertRaises(ValueError):
                mac_roster.planned_files(self.site, self.target, app, change)
        with self.assertRaises(ValueError):
            mac_roster.planned_files(self.site, self.target, self.roster(), preview)

    def test_credentialing_preview_and_rehearsal_do_not_replace_a_live_binding(self):
        before, _, original = self.names_fixture()
        target = replace(self.target, additional_desktops=before.additional_desktops)
        addition = deployment.Credentialing(
            "review",
            2212,
            "10.96.91.46",
            "review-client",
            "Review team",
            deployment.CREDENTIALING,
        )
        after = replace(
            before, additional_desktops=(*before.additional_desktops, addition)
        )
        paths = mac_roster.local_files()
        for name, content in (
            ("deployment.json", before.settings()),
            ("destination.json", target.settings()),
            ("controller-local.json", move.binding(before, target)),
        ):
            paths[name].write_bytes(json.dumps(content).encode())
        saved = {name: path.read_bytes() for name, path in paths.items()}
        hosts = self.base / "hosts"
        hosts.write_bytes(original)
        preview = mac_roster.planned_files(before, target, after, original)[
            "hosts.preview"
        ]
        self.assertEqual(
            mac_roster.planned_files(before, target, after, preview)["hosts.preview"],
            preview,
        )
        with self.assertRaises(ValueError):
            mac_roster.planned_files(
                before, target, after, original + b"# unrelated edits\n"
            )
        with self.assertRaises(ValueError):
            mac_roster.application_names(before, target, after)
        with (
            patch.object(mac_roster, "HOSTS", hosts),
            patch.object(
                mac_roster, "reviewed_names", return_value=(original, preview)
            ),
            patch.object(
                move,
                "agent_tools",
                return_value={"bundle": lambda _: True, "ROOT": "a", "HERE": "b"},
            ),
        ):
            self.assertEqual(mac_application.rehearse_files(before, target, after), 16)
            self.assertEqual(saved, {name: p.read_bytes() for name, p in paths.items()})
            self.assertEqual(hosts.read_bytes(), original)
            hosts.write_bytes(preview)
            with self.assertRaises(ValueError):
                mac_application.rehearse_files(before, target, after)

    def test_stale_last_file_detected_before_first_rename(self):
        args = self.prepared()
        _, _, old, new, _ = mac_application.profiles(*args)
        paths = mac_roster.local_files()
        paths["deployment.json"].write_bytes(b"unexpected")
        with self.assertRaises(ValueError):
            mac_application.install(old, new)
        for key in ("destination.json", "controller-local.json"):
            self.assertEqual(paths[key].read_bytes(), old[key])

    def test_roster_backup_binds_digest_before_and_after_without_overwrite(self):
        app, before, _ = self.names_fixture()
        target = move.BASE / "checkpoint"
        args = target, self.site, self.target, app, "a" * 64, before
        mac_roster.save_original(*args)
        mac_roster.save_original(*args)
        for other in (
            (*args[:4], "b" * 64, before),
            (*args[:3], self.roster(), *args[4:]),
            (*args[:-1], b"changed"),
        ):
            with self.assertRaises(ValueError):
                mac_roster.save_original(*other)
        move.BINDING.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            mac_roster.save_original(*args)
        self.assertEqual(
            workspace.local_binding(self.site, target / "controller-local.json"),
            self.target,
        )

    def prepared(self):
        candidate, original, preview = self.names_fixture()
        rev = "a" * 24
        digest = "b" * 64
        folder = move.BASE / ("before-roster-" + rev)
        mac_roster.save_original(
            folder, self.site, self.target, candidate, digest, original
        )
        files = mac_roster.artifacts(
            self.site, self.target, candidate, original.decode()
        )
        mac_roster.export(move.BASE, self.site, self.target, candidate, files)
        hosts = self.base / "hosts"
        hosts.write_bytes(preview)
        self.enterContext(patch.object(mac_roster, "HOSTS", hosts))
        self.enterContext(
            patch.object(
                mac_roster, "application_names", return_value=(original, preview)
            )
        )
        self.enterContext(patch.object(mac_roster, "check_names"))
        return rev, digest, candidate

    def test_partial_local_roster_changes_can_complete_and_restore(self):
        args = self.prepared()
        before, target, saved, new, initial = mac_application.profiles(*args)
        self.assertEqual(initial, saved)
        paths = mac_roster.local_files()
        for desired in (new, saved):
            for mask in range(8):
                for i, (name, p) in enumerate(paths.items()):
                    p.write_bytes((new if mask & (1 << i) else saved)[name])
                *_, current = mac_application.profiles(*args)
                mac_application.install(current, desired)
                self.assertEqual(mac_application.profiles(*args)[-1], desired)
                site = deployment.load(paths["deployment.json"])
                self.assertEqual(site, args[-1] if desired == new else before)
                self.assertEqual(
                    workspace.local_binding(site, move.BINDING),
                    replace(target, additional_desktops=site.additional_desktops),
                )

    def test_concurrent_edit_survives_partial_switch(self):
        args = self.prepared()
        before, _, saved, new, initial = mac_application.profiles(*args)
        move.BINDING.write_bytes(b'{"unrelated":true}')
        with self.assertRaises(ValueError):
            mac_application.install(initial, new)
        self.assertEqual(deployment.MAC.read_bytes(), saved["deployment.json"])
        self.assertEqual(move.BINDING.read_bytes(), b'{"unrelated":true}')
        with self.assertRaises(ValueError):
            mac_application.profiles(*args)
        move.BINDING.write_bytes(saved["controller-local.json"])
        review = mac_roster.review_folder(move.BASE, before, args[-1])
        (review / "Caddyfile.local").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            mac_application.profiles(*args)

    def test_mismatched_hold_never_changes_files_or_restarts_agents(self):
        rev, digest, after = self.prepared()
        compile(mac_application.HELD, "held", "exec")
        with (
            patch.object(mac_application, "local_app"),
            patch.object(mac_application, "routes"),
            patch.object(mac_application, "held", side_effect=ValueError),
            patch.object(mac_application, "install") as install,
            patch.object(move, "restart_agents") as restart,
            patch.object(
                move,
                "agent_tools",
                return_value={"bundle": lambda _: {}, "HERE": "a", "ROOT": "b"},
            ),
            self.assertRaises(ValueError),
        ):
            mac_application.run(after, rev, digest, "candidate", apply=True)
        install.assert_not_called()
        restart.assert_not_called()

    def test_local_browser_requires_no_public_ipv4_or_ipv6_destination(self):
        app, _, _ = self.names_fixture()
        local = (None, None, None, None, ("127.0.0.1", 443))
        with patch.object(
            mac_roster.socket, "getaddrinfo", return_value=[local]
        ) as get:
            mac_roster.check_names(app)
            self.assertEqual(get.call_count, 5)
            for stray in ("192.0.2.1", "::1", "2001:db8::1"):
                get.return_value = [local, (*local[:-1], (stray, 443))]
                with self.assertRaises(ValueError):
                    mac_roster.check_names(app)

    def test_review_keeps_local_controller_and_independent_app_and_clinic(self):
        after = self.roster()
        text = move.edit_hosts("127.0.0.1 localhost\n", self.site, True)
        files = mac_roster.artifacts(self.site, self.target, after, text)
        self.assertEqual(files["Caddyfile.local"].count(b"tls /run/site/"), 6)
        self.assertEqual(len(after.clinicians()), 2)
        for _ in range(2):
            dest = mac_roster.export(self.base, self.site, self.target, after, files)
            self.assertTrue(all(p.stat().st_mode & 0o077 == 0 for p in dest.iterdir()))
        local = deployment.load(dest / "destination.json")
        hosts = (dest / "hosts.preview").read_text()
        self.assertEqual(local.controller, self.target.controller)
        self.assertEqual(local.ssh_user, self.target.ssh_user)
        self.assertEqual(
            workspace.local_binding(after, dest / "controller-local.json"), local
        )
        self.assertEqual(
            mac_roster.prepare(after, local, self.site, hosts), (self.target, text)
        )
        (dest / "hosts.preview").write_text("changed")
        with self.assertRaises(ValueError):
            mac_roster.export(self.base, self.site, self.target, after, files)

    def test_roster_preview_refuses_host_conflicts_and_primary_or_transport_changes(
        self,
    ):
        after = self.roster()
        raw = "127.0.0.1 localhost\n"
        text = move.edit_hosts(raw, self.site, True)
        conflict = "10.10.1.2 " + after.plan()["dns"][-1].upper() + ".\n"
        for invalid in (raw, text + text, conflict + text, text + "# unknown change\n"):
            with self.assertRaises(ValueError):
                mac_roster.prepare(self.site, self.target, after, invalid)
        for invalid in (
            self.site,
            replace(after, domain="other.example.org"),
            replace(after, controller_transport="lima"),
            replace(after, desktop="new-primary"),
            replace(after, https_port=22244),
            replace(after, controller="other-controller"),
        ):
            with self.assertRaises(ValueError):
                mac_roster.prepare(self.site, self.target, invalid, text)

    def test_roster_preflight_does_not_accept_missing_or_malformed_tls_checks(self):
        cmd = runpy.run_path(str(move.ROOT / "pilot/activate-roster"))
        app = Mock(cfg=self.site, local=self.target)
        candidate = self.roster()
        with patch.object(move, "remote") as remote:
            for report in (
                ["verified"] * 5,
                ["unknown"] * 6,
                ["missing"] * 6,
                {"message": "private"},
            ):
                remote.return_value = json.dumps(report).encode()
                with self.assertRaises(ValueError):
                    mac_roster.inspect(app, candidate)
            remote.return_value = json.dumps(["verified"] * 5 + ["missing"]).encode()
            self.assertEqual(
                mac_roster.inspect(app, candidate), candidate.plan()["dns"][-1:]
            )
        with patch.object(mac_roster, "review", return_value=["missing"]) as review:
            with self.assertRaises(cmd["PreflightFailure"]):
                cmd["gateway_review"](app, candidate)
            review.side_effect = ValueError("private details")
            with self.assertRaises(cmd["PreflightFailure"]) as failure:
                cmd["gateway_review"](app, candidate)
            self.assertNotIn("private details", str(failure.exception))
            app.local = None
            cmd["gateway_review"](app, candidate)
            self.assertEqual(review.call_count, 2)

    def test_disallow_foreign_or_incomplete_volume(self):
        def volume(names):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode="w") as archive:
                for name in names:
                    info = tarfile.TarInfo(name)
                    info.size = 16
                    archive.addfile(info, io.BytesIO(b"SQLite format 3\x00"))
            return data.getvalue()

        files = ["./store.db", "./idp.db", "./access_logs.db", "./events.db"]
        self.assertEqual(len(move.check_backup(volume(files))), 4)
        for invalid in (
            files[:-1],
            files + ["./store.db"],
            files + ["../store.db"],
            files + ["./store.db-wal"],
            files + ["./other"],
        ):
            with self.assertRaises(ValueError):
                move.check_backup(volume(invalid))

    def test_two_desktops_use_one_local_binding_and_no_remote_transport(self):
        from unittest.mock import MagicMock

        second = deployment.Desktop(
            "west", 2210, "10.96.91.46", "west-care", "West clinical"
        )
        site = replace(self.site, additional_desktops=(second,))
        target = replace(self.target, additional_desktops=(second,))
        file = self.base / "controller-local.json"
        file.write_text(json.dumps(move.binding(site, target)))
        file.chmod(0o600)
        with (
            patch.object(workspace, "BASE", self.base),
            patch.object(deployment, "MAC", file),
            patch.object(deployment, "load", return_value=site),
            patch.object(
                workspace.socket,
                "gethostbyname_ex",
                return_value=("x", [], ["127.0.0.1"]),
            ) as dns,
            patch.object(workspace, "output") as cmd,
        ):
            app = workspace.Workspace(site)
            self.assertEqual(app.local, target)
            with self.assertRaises(ValueError):
                workspace.local_binding(self.site, file)
            dest = site.origin("login")
            cmd.return_value = (
                f"302 {dest}/oauth2/auth?client_id=netbird-dashboard"
                f"&redirect_uri={dest}/api/reverse-proxy/callback"
                "&code_challenge_method=S256&state=test&code_challenge=" + "a" * 43
            )
            results = app.routes()
            self.assertEqual(len(results), 9)
            self.assertTrue(all(results.values()))
            self.assertEqual(cmd.call_count, 9)
            hosts = [a.args[0] for a in dns.call_args_list]
            for m in site.profiles():
                self.assertEqual(hosts.count(m.host("desktop")), 4)
                wake = [
                    c.args[0]
                    for c in cmd.call_args_list
                    if c.args[0][-1] == m.origin("desktop") + "/workspace/wake"
                ]
                self.assertEqual(len(wake), 1)
                self.assertIn("Origin: " + m.origin("desktop"), wake[0])
            for call in cmd.call_args_list:
                args = call.args[0]
                self.assertEqual(args[0], "/usr/bin/curl")
                self.assertTrue(
                    args[args.index("--resolve") + 1].endswith(":22443:127.0.0.1")
                )
            self.assertFalse(
                app.probe("desktop", member=replace(self.site, desktop="unassigned"))
            )
            self.assertFalse(app.probe("login", member=self.site))
            self.assertEqual(cmd.call_count, 9)
            dns.return_value = ("x", [], ["100.66.1.2"])
            self.assertFalse(any(app.routes().values()))
            self.assertEqual(cmd.call_count, 9)
            dns.return_value = ("x", [], ["127.0.0.1"])
            ctx = MagicMock()
            conn = ctx.wrap_socket.return_value.__enter__.return_value
            conn.getpeercert.side_effect = [
                {"notAfter": f"Jan  {n} 08:06:00 2027 GMT"} for n in (3, 4, 2, 5, 1)
            ]
            with (
                patch.object(workspace.ssl, "create_default_context", return_value=ctx),
                patch.object(workspace.socket, "create_connection"),
            ):
                self.assertEqual(
                    workspace.browser_expiry(site),
                    workspace.ssl.cert_time_to_seconds("Jan  1 08:06:00 2027 GMT"),
                )
                self.assertEqual(
                    [
                        c.kwargs["server_hostname"]
                        for c in ctx.wrap_socket.call_args_list
                    ],
                    site.plan()["dns"],
                )

    def test_gateway_preserves_private_clinic_and_certificate_boundaries(self):
        path = move.ROOT / "pilot"
        config = mac_gateway.caddy((path / "Caddyfile").read_text(), self.site)
        for host in self.site.plan()["dns"]:
            self.assertIn(f"https://{host}:22443", config)
        self.assertEqual(config.count("tls /run/site/"), 4)
        self.assertEqual(config.count("127.0.0.1 {$DOD_CONTROLLER_IP}"), 1)
        self.assertNotIn("CLOUDFLARE", config)
        self.assertIn(
            "expression " + chr(96) + '{http.request.local.host} == "127.0.0.1"', config
        )
        self.assertIn("respond @clinic 403", config)
        compose = mac_gateway.edge_compose((path / "edge-compose.yaml").read_text())
        self.assertNotIn("DNS_FILE", compose)
        self.assertIn("./private/site:/run/site:ro", compose)

    def test_verify_new_original_never_starts_while_destination_uncertain(self):
        with (
            patch.object(move, "BINDING", self.base / "controller-local.json"),
            patch.object(move, "BASE", self.base),
            patch.object(move, "preflight"),
            patch.object(move, "verify_files"),
            patch.object(move, "idle"),
            patch.object(move, "hosts"),
            patch("pilot.observe.drained"),
            patch.object(workspace.Workspace, "employees", return_value={"running": 0}),
            patch.object(move, "remote", return_value=b"created"),
            patch.object(
                move, "status", return_value=[["running", "unless-stopped"]] * 6
            ),
            patch.object(move, "stop_original"),
            patch.object(move, "volume", side_effect=RuntimeError()),
            patch.object(move, "stop_new", side_effect=ValueError("unknown")),
            patch.object(move, "restore_original") as restart,
        ):
            (self.base / "credentials.tar").write_bytes(b"test")
            with self.assertRaisesRegex(ValueError, "unknown"):
                move.private_move(self.site, self.target, None, None)
            restart.assert_not_called()

    def test_rehearsal_cannot_touch_staged_or_installed_employee_vm(self):
        with patch.object(workspace, "BASE", self.base):
            folder = self.base / "controller-local"
            folder.mkdir()
            (folder / "destination.json").write_text(json.dumps(self.target.settings()))
            (folder / "credentials.tar").touch()
            with self.assertRaises(ValueError):
                workspace.require_lab_machine(self.site, self.target.controller)
            workspace.require_lab_machine(self.site, "separate-vm")
            (folder / "credentials.tar").unlink()
            file = self.base / "controller-local.json"
            file.write_text(json.dumps(move.binding(self.site, self.target)))
            file.chmod(0o600)
            with self.assertRaises(ValueError):
                workspace.local_operator(self.site, self.target.controller)

    def test_staged_browser_only_forwards_browser_traffic(self):
        from pilot import operator_listener

        with patch.object(operator_listener, "_connection") as listener:
            with operator_listener.staged_browser(self.target, ["ssh"], "host") as ip:
                self.assertEqual(str(ip), "127.0.0.1")
            listener.assert_called_once_with(
                ["ssh"], "host", "127.0.0.1", 22443, "127.0.0.1:22443:127.0.0.3:22443"
            )
            with (
                self.assertRaises(ValueError),
                operator_listener.staged_browser(self.site, ["ssh"], "host"),
            ):
                pass

    def test_new_desktop_during_approval_restores_names_without_stopping_services(self):
        with (
            patch.object(move, "BASE", self.base),
            patch.object(move, "BINDING", self.base / "binding"),
            patch.object(move, "preflight"),
            patch.object(move, "hosts") as hosts,
            patch.object(move, "verify_files"),
            patch.object(
                move, "status", return_value=[["running", "unless-stopped"]] * 6
            ),
            patch.object(move, "idle", side_effect=ValueError("busy")),
            patch("pilot.observe.drained"),
            patch.object(move, "stop_original") as stop,
            patch.object(move, "stop_new") as rollback,
        ):
            (self.base / "credentials.tar").write_bytes(b"x")
            with self.assertRaises(ValueError):
                move.private_move(self.site, self.target, None, None)
            self.assertEqual([c.args[1] for c in hosts.call_args_list], [True, False])
            stop.assert_not_called()
            rollback.assert_not_called()

    def test_failed_destination_health_restores_dns_before_rechecking_original(self):
        binding = self.base / "controller-local.json"
        operations = []

        def hosts(site, enabled):
            operations.append("local names" if enabled else "original names")

        def agents():
            if binding.exists():
                operations.append("test destination")
                raise TimeoutError("unhealthy")
            operations.append("test original")

        with (
            patch.object(move, "BINDING", binding),
            patch.object(move, "preflight"),
            patch.object(move, "verify_files"),
            patch.object(move, "idle"),
            patch.object(move, "hosts", side_effect=hosts),
            patch("pilot.observe.drained"),
            patch.object(
                move, "status", return_value=[["running", "unless-stopped"]] * 6
            ),
            patch.object(
                move,
                "stop_original",
                side_effect=lambda *_: operations.append("stop original"),
            ),
            patch.object(
                move, "volume", side_effect=lambda *_: operations.append("copy")
            ),
            patch.object(
                move,
                "remote",
                side_effect=lambda *a, **k: operations.append("activate"),
            ),
            patch.object(move, "restart_agents", side_effect=agents),
            patch.object(
                move,
                "stop_new",
                side_effect=lambda *_: operations.append("stop destination"),
            ),
            patch.object(
                move,
                "restore_original",
                side_effect=lambda *_: operations.append("start original"),
            ),
            patch.object(workspace, "local_binding", return_value=self.target),
            self.assertRaisesRegex(TimeoutError, "unhealthy"),
        ):
            move.private_move(self.site, self.target, None, None)
        self.assertFalse(binding.exists())
        self.assertEqual(
            operations,
            [
                "local names",
                "stop original",
                "copy",
                "activate",
                "test destination",
                "stop destination",
                "start original",
                "original names",
                "test original",
            ],
        )

    def test_volume_operations_require_pinned_image_and_no_automatic_population(self):
        with patch.object(move, "remote") as op:
            move.export_database(None, move.DATA)
            move.restore_database(None, move.DATA, {"store.db": "f" * 64})
            commands = [row.args[1] for row in op.call_args_list]
            self.assertEqual(len(commands), 2)
            for script in commands:
                self.assertIn(move.copy_image(), script)
                self.assertEqual(
                    script.count("docker run"), script.count("volume-nocopy")
                )
                self.assertEqual(
                    script.count("docker run"), script.count("--network=none")
                )
            self.assertIn('test -z "$(ls -A)"', commands[-1])
            op.reset_mock()
            for name in (
                "",
                "other",
                "../foo",
                "dod-copy-123-dest",
                move.DATA + "-test",
            ):
                with self.assertRaises(ValueError):
                    move.export_database(None, name)
            with self.assertRaises(ValueError):
                move.restore_database(None, move.DATA, {"../store.db": "e" * 64})
            op.assert_not_called()

    def test_recovery_sample_must_be_local_fresh_and_idle(self):
        checks = dict.fromkeys(workspace.status_view.CHECKS, True)
        checks["vm"] = "stopped"
        sample = {
            "profile": self.site.fingerprint(),
            "local_controller": True,
            "checked": 92,
            "checks": checks,
        }
        with (
            patch.object(deployment, "BASE", self.base),
            patch.object(move.time, "time", return_value=95),
        ):
            file = self.base / "health.json"
            self.assertFalse(move.fresh_health(self.site, 90))
            for change in (
                {"profile": "old"},
                {"local_controller": False},
                {"checked": 90},
                {"checked": 96},
                {"checks": dict(checks, vm="running")},
                {"checks": dict(checks, control=False)},
                {},
            ):
                file.write_text(json.dumps({**sample, **change}))
                self.assertEqual(move.fresh_health(self.site, 90), not change)

    def restart_fixture(self):
        import plistlib

        file = self.base / "agent.plist"
        file.write_bytes(plistlib.dumps({"Label": workspace.LABEL, "KeepAlive": True}))

        def mock(module, name, **kw):
            return self.enterContext(patch.object(module, name, **kw))

        mock(workspace, "PLIST", new=file)
        self.state = mock(workspace, "output", return_value="\tstate = running\n")
        self.app = mock(workspace, "Workspace").return_value
        self.app.local = self.target
        self.app.controller_ssh.side_effect = ["old port", "new port"]
        self.verify = mock(move, "verify")
        self.boot = mock(move, "controller_boot", side_effect=["old boot", "new boot"])
        self.health = mock(move, "fresh_health", side_effect=[True, False, True])
        self.binding = mock(workspace, "local_binding", return_value=self.target)
        self.pending = mock(move, "idle")
        self.stop = mock(move.subprocess, "run")
        self.wait = mock(move.time, "sleep")

    def test_restart_preflight_cannot_stop_the_controller(self):
        self.restart_fixture()
        move.restart_check(self.site, self.target, stop=False)
        self.pending.assert_called_once_with(self.site)
        self.verify.assert_called_once_with(
            self.site, self.target, "old port", google=True
        )
        self.stop.assert_not_called()

    def test_restart_aborts_on_new_signin(self):
        self.restart_fixture()
        self.pending.side_effect = ValueError("pending")
        with self.assertRaisesRegex(ValueError, "pending"):
            move.restart_check(self.site, self.target, stop=True)
        self.stop.assert_not_called()

    def test_restart_rejects_binding_change_and_wrong_host(self):
        self.restart_fixture()
        self.app.local = None
        with self.assertRaises(ValueError):
            move.restart_check(self.site, self.target, stop=True)
        self.app.local = self.target
        self.binding.return_value = None
        with self.assertRaises(ValueError):
            move.restart_check(self.site, self.target, stop=True)
        self.stop.assert_not_called()

    def test_restart_rejects_stale_health_or_same_boot(self):
        self.restart_fixture()
        self.boot.side_effect = ["same", "same"]
        with self.assertRaises(ValueError):
            move.restart_check(self.site, self.target, stop=True)
        self.wait.assert_called_once_with(2)
        self.verify.assert_called_once()

    def test_restart_observes_a_new_boot_and_fresh_local_connection(self):
        self.restart_fixture()
        move.restart_check(self.site, self.target, stop=True)
        self.stop.assert_called_once_with(
            [workspace.LIMA, "stop", self.target.controller],
            check=True,
            timeout=135,
            capture_output=True,
        )
        self.app.ensure_controller.assert_not_called()
        self.wait.assert_called_once_with(2)
        self.verify.assert_called_with(self.site, self.target, "new port", google=True)

    def test_restart_timeout_never_starts_a_second_controller(self):
        self.restart_fixture()
        with (
            patch.object(move.time, "monotonic", side_effect=[0, 11, 12, 224]),
            self.assertRaises(TimeoutError),
        ):
            move.restart_check(self.site, self.target, stop=True)
        self.stop.assert_called_once()
        self.app.ensure_controller.assert_not_called()
        self.verify.assert_called_once()

    def database_fixture(self, *, broken=False):
        import sqlite3
        from contextlib import closing

        path = self.base / "source.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE fixture(id INTEGER PRIMARY KEY)")
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            for role in ("store", "idp", "events", "access_logs"):
                if broken and role == "events":
                    # The transfer magic bytes still match, but the pages are truncated.
                    path.write_bytes(path.read_bytes()[:256])
                archive.add(path, "./" + role + ".db")
        path.unlink()
        return data.getvalue()

    def test_archived_pages_must_be_readable_before_restoring(self):
        with patch.object(move, "BASE", self.base):
            valid = self.database_fixture()
            self.assertEqual(len(move.check_databases(valid)), 4)
            self.assertFalse(list(self.base.iterdir()))
            bad = self.database_fixture(broken=True)
            self.assertEqual(len(move.check_backup(bad)), 4)
            with (
                patch.object(move, "status", return_value=[["exited", "no"]] * 6),
                patch.object(move, "export_database", return_value=bad),
                patch.object(move, "transfer") as transfer,
                patch.object(move, "restore_database") as restore,
                self.assertRaises(ValueError),
            ):
                move.volume(None, None, self.site)
            transfer.assert_not_called()
            restore.assert_not_called()
            self.assertFalse(list(self.base.iterdir()))

    def test_baseline_never_restarts_a_vm_or_opens_the_live_volume(self):
        import hashlib

        files = {
            "credentials.tar": move.code_tar(),
            "code.tar": move.code_tar(),
            "database.tar": self.database_fixture(),
        }
        for name, raw in files.items():
            path = self.base / name
            path.write_bytes(raw)
            path.chmod(0o600)
        with (
            patch.object(move, "BASE", self.base),
            patch.object(workspace, "Workspace") as app,
            patch.object(move, "remote") as ssh,
            patch.object(move, "validate") as validate,
        ):
            app.return_value.local = self.target
            move.run("baseline-check", self.site, self.target)
            validate.assert_called_once()
            app.return_value.ensure_controller.assert_not_called()
            self.assertEqual(ssh.call_count, 3)
            for call, (name, raw) in zip(ssh.call_args_list, files.items()):
                self.assertNotIn("docker", call.args[1])
                self.assertIn("sha256sum --check --status", call.args[1])
                self.assertEqual(
                    call.kwargs["data"],
                    f"{hashlib.sha256(raw).hexdigest()}  {name}\n".encode(),
                )
            ssh.reset_mock()
            (self.base / "credentials.tar").chmod(0o644)
            with self.assertRaises(ValueError):
                move.run("baseline-check", self.site, self.target)
            ssh.assert_not_called()
            (self.base / "credentials.tar").chmod(0o600)
            app.return_value.local = None
            with self.assertRaises(ValueError):
                move.run("baseline-check", self.site, self.target)
            ssh.assert_not_called()
