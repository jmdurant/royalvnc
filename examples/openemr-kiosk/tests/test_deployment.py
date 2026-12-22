"""A second site must work without editing any Python, shell, or PHP source."""

import hashlib
import io
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from access import policy
from broker import assignment
from maintenance.identity import asset
from netbird import pilot
from pilot import clinic, deployment, manager, secondary_network, workspace
from proxmox.desktop import ApplicationDesktop, ProxmoxDesktop

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "pilot/deployment.example.json"


class DeploymentTests(unittest.TestCase):
    def test_retained_edge_image_requires_exact_layers_settings_and_binary(self):
        with (
            patch.object(sys, "path", [str(ROOT / "pilot"), *sys.path]),
            patch.dict(sys.modules),
        ):
            verify = runpy.run_path(str(ROOT / "tests/check_employee_edge.py"))[
                "retained"
            ]
        image = "sha256:" + "b" * 64
        base = "sha256:" + "c" * 64
        parent = {
            "Id": base,
            "RootFS": {"Layers": ["one"]},
            "Config": {"Cmd": ["caddy"]},
        }
        record = {
            "Id": image,
            "RepoTags": ["dod-workspace-caddy:arm64-" + "b" * 20],
            "RootFS": {"Layers": ["one", "two"]},
            "Config": parent["Config"],
        }
        digest = hashlib.sha256(b"fixture").hexdigest()
        calls = []

        def docker(*args):
            calls.append(args)
            if args[1:3] == ("image", "inspect"):
                return json.dumps([item, parent])
            if args[1] == "create":
                self.assertIn("--pull=never", args)
                self.assertIn("--network=none", args)
                return "a" * 64
            if args[1] == "cp":
                Path(args[-1]).write_bytes(b"fixture")
                return ""
            self.assertEqual(args[1:], ("rm", "a" * 64))
            return ""

        with patch.dict(verify.__globals__, output=docker):
            with self.assertRaises(ValueError):
                verify("current", base, digest)
            self.assertFalse(calls)
            for changes in (
                {"RepoTags": []},
                {"RootFS": {"Layers": ["wrong", "two"]}},
                {"Config": {"Cmd": ["other"]}},
                {"Id": base},
            ):
                item = record | changes
                with self.assertRaises(ValueError):
                    verify(image, base, digest)
            self.assertTrue(all(args[1] == "image" for args in calls))
            item = record
            verify(image, base, digest)
            with self.assertRaises(ValueError):
                verify(image, base, "0" * 64)
            self.assertEqual(sum(args[1] == "rm" for args in calls), 2)

    def test_delayed_validator_cleanup_requires_a_missing_private_stage(self):
        with (
            patch.object(sys, "path", [str(ROOT / "pilot"), *sys.path]),
            patch.dict(sys.modules),
        ):
            edge = runpy.run_path(str(ROOT / "tests/check_employee_edge.py"))
        home = self.folder
        folder = home / ".dod-route-check.AbCd1234"
        paths = {
            "/run/routes": "pair",
            "/run/clinical": "pair/clinical",
            "/run/controller.crt": "pair/proxy.crt",
            "/etc/caddy/Caddyfile": "Caddyfile",
        }
        image = "sha256:" + "b" * 64
        entry = {
            "Id": "c" * 64,
            "State": {"Status": "created"},
            "Image": image,
            "Config": {
                "Labels": {"dod.route-check": "e" * 32},
                "User": f"{edge['os'].getuid()}:{edge['os'].getgid()}",
            },
            "HostConfig": {
                "AutoRemove": True,
                "NetworkMode": "none",
                "ReadonlyRootfs": True,
            },
            "Path": "/usr/bin/timeout",
            "Args": edge["COMMAND"],
            "Mounts": [
                {
                    "Type": "bind",
                    "Destination": name,
                    "Source": str(folder / src),
                    "RW": False,
                }
                for name, src in paths.items()
            ],
        }
        allowed = edge["abandoned"]
        self.assertTrue(allowed(entry, image, home))
        self.assertFalse(allowed(entry, image + "x", home))
        self.assertFalse(allowed(entry, image, home.parent))
        mac = dict(
            entry,
            Args=edge["MAC_CHECK"],
            Mounts=[
                dict(m, Source=str(folder / "Caddyfile.local"))
                if m["Destination"] == "/etc/caddy/Caddyfile"
                else m
                for m in entry["Mounts"]
            ]
            + [
                {
                    "Type": "bind",
                    "Destination": "/run/site",
                    "Source": str(folder / "site"),
                    "RW": False,
                }
            ],
        )
        self.assertTrue(allowed(mac, image, home))
        self.assertFalse(allowed(dict(mac, Args=edge["COMMAND"]), image, home))
        with patch.dict(mac["Mounts"][-1], Source=str(home / "real-certs")):
            self.assertFalse(allowed(mac, image, home))
        with patch.dict(mac["Mounts"][-1], RW=True):
            self.assertFalse(allowed(mac, image, home))
        for record, field, value in (
            (entry["State"], "Status", "running"),
            (entry["Config"], "Labels", {}),
            (entry["HostConfig"], "NetworkMode", "host"),
            (entry["Mounts"][1], "RW", True),
            (entry["Mounts"][0], "Source", str(home / "another" / "pair")),
            (entry, "Args", ["other"]),
        ):
            with patch.dict(record, {field: value}):
                self.assertFalse(allowed(entry, image, home))
        folder.mkdir()
        self.assertFalse(allowed(entry, image, home))
        folder.rmdir()
        with (
            patch.object(Path, "home", return_value=home),
            patch.object(
                subprocess,
                "check_output",
                side_effect=[entry["Id"], json.dumps([entry]), entry["Id"]],
            ) as calls,
        ):
            edge["cleanup_previous"](image)
        self.assertEqual(
            calls.call_args.args[0], ("docker", "container", "rm", entry["Id"])
        )

    def test_timed_out_validation_only_removes_its_unstarted_container(self):
        with (
            patch.object(sys, "path", [str(ROOT / "pilot"), *sys.path]),
            patch.dict(sys.modules),
        ):
            validate = runpy.run_path(str(ROOT / "tests/check_employee_edge.py"))[
                "validate"
            ]
        full_id = "3" * 64
        for reply in (full_id, "", "bad-value", full_id + "\n" + "1" * 64):
            failure = subprocess.TimeoutExpired(["docker", "run"], 60)
            with (
                patch.object(subprocess, "run", side_effect=failure) as launch,
                patch.object(
                    subprocess, "check_output", side_effect=[reply, full_id]
                ) as calls,
                self.assertRaises(subprocess.TimeoutExpired) as raised,
            ):
                validate(["--rm", "--network=none", "image"])
            self.assertIs(raised.exception, failure)
            argv = launch.call_args.args[0]
            self.assertEqual(argv[:3], ["docker", "run", "--label"])
            self.assertRegex(argv[3], r"^dod\.route-check=[0-9a-f]{32}$")
            self.assertEqual(
                calls.call_args_list[0].args[0],
                (
                    "docker",
                    "container",
                    "ls",
                    "-aq",
                    "--no-trunc",
                    "--filter",
                    "label=" + argv[3],
                    "--filter",
                    "status=created",
                ),
            )
            if reply == full_id:
                self.assertEqual(
                    calls.call_args_list[1].args[0],
                    ("docker", "container", "rm", full_id),
                )
            else:
                self.assertEqual(calls.call_count, 1)

    def test_roster_preflight_shows_only_the_fixed_route_failure(self):
        with (
            patch.object(sys, "path", [str(ROOT / "pilot"), *sys.path]),
            patch.dict(sys.modules),
        ):
            cmd = runpy.run_path(str(ROOT / "pilot/activate-roster"))
            app = Mock(cfg=self.cfg)
            app.health.return_value = dict.fromkeys(
                workspace.status_view.CHECKS, True
            ) | {"vm": "stopped"}
            app.routes.return_value = dict.fromkeys(range(5), True)
            app.controller_ssh.return_value = (["ssh"], "example.invalid")
            stderr = b"private details\nedge-failed=docker-timeout\ncheck-failed=isolated-caddy\n"
            with (
                patch.object(
                    subprocess, "run", return_value=Mock(returncode=1, stderr=stderr)
                ),
                self.assertRaises(cmd["PreflightFailure"]) as failure,
            ):
                cmd["acceptance"](app)
            self.assertIn("Docker", str(failure.exception))
            self.assertNotIn("private", str(failure.exception))

    def test_employee_acceptance_requires_discovery_even_with_all_redirects(self):
        with (
            patch.object(sys, "path", [str(ROOT / "pilot"), *sys.path]),
            patch.dict(sys.modules),
        ):
            verify = runpy.run_path(str(ROOT / "pilot/check-employee-routes"))[
                "verify_entry"
            ]
        app = Mock()
        app.cfg = self.pair()
        app.routes.return_value = dict.fromkeys(range(9), True)
        app.probe.side_effect = [
            False,
            TimeoutError("sensitive"),
            ValueError("invalid"),
            True,
            True,
        ]
        for _ in range(3):
            with self.assertRaisesRegex(SystemExit, "Login discovery failed"):
                verify(app)
            app.probe.assert_called_with("login", discovery=True)
            app.routes.assert_not_called()
        self.assertEqual(verify(app), 9)
        app.routes.return_value[8] = False
        with self.assertRaisesRegex(SystemExit, "Signed-out route"):
            verify(app)

    def test_edge_verification_diagnostics_keep_commands_private(self):
        with (
            patch.object(sys, "path", [str(ROOT / "pilot"), *sys.path]),
            patch.dict(sys.modules),
        ):
            check = runpy.run_path(str(ROOT / "pilot/check-employee-routes"))[
                "controller_report"
            ]
            kind = runpy.run_path(str(ROOT / "tests/check_employee_edge.py"))[
                "failure_kind"
            ]
        cmd = ["docker", "run", "sensitive"]
        app = Mock()
        app.controller_ssh.return_value = (["ssh"], "example.invalid")
        for error, status in (
            (subprocess.TimeoutExpired(cmd, 60), "docker-timeout"),
            (
                subprocess.TimeoutExpired(["docker", "inspect", "sensitive"], 15),
                "prerequisite-timeout",
            ),
            (subprocess.CalledProcessError(125, cmd), "docker-launch"),
            (subprocess.CalledProcessError(124, cmd), "validator-timeout"),
            (subprocess.CalledProcessError(1, cmd), "validation"),
            (ValueError("sensitive"), "setup"),
        ):
            self.assertEqual(kind(error), status)
            stderr = f"sensitive\nedge-failed={status}\ncheck-failed=isolated-caddy\n".encode()
            with (
                patch.object(
                    subprocess, "run", return_value=Mock(returncode=1, stderr=stderr)
                ),
                self.assertRaises(SystemExit) as failure,
            ):
                check(self.cfg, app)
            self.assertNotIn("sensitive", str(failure.exception))
            self.assertTrue(
                str(failure.exception).startswith("Employee route check failed.")
            )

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

    def pair(self):
        additional = deployment.Desktop(
            desktop="east-wing",
            vmid=3422,
            guest_ip="10.26.0.4",
            provider_client="east-clinician",
            tester_group="Another assigned group",
        )
        return replace(self.cfg, https_port=19444, additional_desktops=(additional,))

    def test_per_desktop_controller_ownership_and_active_approval(self):
        site = replace(self.pair(), https_port=443)
        desks, peers, users, grants, owners, decisions = {}, {}, {}, {}, {}, {}
        nonce = "b" * 32
        for n, member in enumerate(site.profiles(), 1):
            email = f"user{n}@example.invalid"
            uid = str(n)
            peer = member.peer_prefix + "-guests"
            peers[peer] = f"100.81.1.{n}"
            desks[email] = ProxmoxDesktop(
                email,
                member.assigned("desktop"),
                peers[peer],
                "100.81.1.30",
                member.node,
                member.vmid,
                str(uuid4()),
            )
            key = asset(desks[email])
            decisions[key] = uid
            grants[key] = {"google_id": uid, "client_id": member.provider_client}
            users[key] = {"policy": "google", "google_id": uid}
            owners[peer] = hashlib.sha256(f"{nonce}:{peer}:{uid}".encode()).hexdigest()
        self.enterContext(patch.object(policy, "subject", side_effect=decisions.get))
        self.enterContext(
            patch.object(
                manager,
                "identity_records",
                return_value=(
                    {"bindings": users},
                    {"server": site.origin("clinic"), "bindings": grants},
                ),
            )
        )
        report = {
            "profile": site.fingerprint(),
            "peers": peers,
            "owners": owners,
            "nonce": nonce,
        }
        a, b = decisions
        first, second = owners
        self.assertEqual(
            manager.matched_assets(site, desks, report, audit=True), {a, b}
        )
        for value in (
            None,
            owners[first],
            hashlib.sha256(f"{nonce}:{second}:1".encode()).hexdigest(),
        ):
            with patch.dict(owners, {second: value}):
                self.assertEqual(manager.matched_assets(site, desks, report), {a})
                with self.assertRaises(ValueError):
                    manager.matched_assets(site, desks, report, audit=True)
        for bad in (
            {"nonce": None},
            {"nonce": "A" * 32},
            {"owners": {}},
            {"owners": {**owners, "extra": None}},
            {"peers": None},
        ):
            with self.assertRaises(ValueError):
                manager.matched_assets(site, desks, report | bad)
        with patch.dict(decisions, {b: None}), self.assertRaises(ValueError):
            manager.matched_assets(site, desks, report, audit=True)
        for changes in ({"google_id": "1"}, {"client_id": site.provider_client}):
            with patch.dict(grants[b], changes), self.assertRaises(ValueError):
                manager.matched_assets(site, desks, report)

    def test_ambiguous_and_oversized_proxy_messages_are_refused(self):
        for message in (b'{"owners":{"a":"x","a":"y"}}', b"[]", b"{}" + b" " * 8191):
            with self.assertRaises((TypeError, ValueError)):
                manager.controller_report(io.BytesIO(message))

    def test_each_clinic_uses_site_ssh_and_pins_its_own_desktop(self):
        site = self.pair()
        primary, secondary = site.profiles()
        fixture = {
            "client": secondary.provider_client,
            "callback": secondary.callback(),
            "staffEmail": "two@example.invalid",
            "uuid": "second",
        }
        with (
            patch.object(workspace, "Workspace") as launcher,
            patch.object(subprocess, "check_output", return_value=b"321\n") as run,
        ):
            launcher.return_value.manager_ssh.return_value = ["ssh"]
            for bad in (primary, site, replace(secondary, vmid=secondary.vmid + 1)):
                with self.assertRaises(ValueError):
                    clinic.subject(bad, fixture, "preflight", site=site)
            run.assert_not_called()
            self.assertEqual(
                clinic.subject(secondary, fixture, "preflight", site=site), "321"
            )
            launcher.assert_called_once_with(site)
            self.assertTrue(
                run.call_args.args[0][-1].endswith("--profile-id " + site.fingerprint())
            )
            request = json.loads(run.call_args.kwargs["input"])
            self.assertEqual(request["desktop_profile"], secondary.fingerprint())
            clinic.subject(secondary, fixture, "check")
            self.assertNotIn(
                "desktop_profile", json.loads(run.call_args.kwargs["input"])
            )

    def test_single_fingerprint_unchanged_and_each_guest_has_a_narrow_profile(self):
        original = self.cfg.settings()
        self.assertNotIn("additional_desktops", original)
        digest = hashlib.sha256(
            json.dumps(original, sort_keys=True).encode()
        ).hexdigest()
        self.assertEqual(self.cfg.fingerprint(), digest)
        cfg = self.pair()
        self.path.write_text(json.dumps(cfg.settings()))
        self.assertEqual(deployment.load(self.path), cfg)
        primary, secondary = cfg.profiles()
        self.assertEqual(primary, replace(self.cfg, https_port=19444))
        self.assertNotEqual(cfg.fingerprint(), primary.fingerprint())
        plan = json.loads(self.cli("plan"))
        self.assertEqual(plan["dns"][-1], secondary.host("desktop"))
        self.assertIn(secondary.origin("desktop"), self.cli("edge"))
        self.assertEqual(
            plan["desktops"][1]["netbird_peer"], secondary.peer_prefix + "-guests"
        )
        self.assertEqual(plan["desktops"][1]["callback"], secondary.callback())
        self.assertEqual(plan["desktops"][1]["bridge"], f"vmbr{secondary.vmid}")
        self.assertNotEqual(secondary.bridge, primary.bridge)
        with self.assertRaises(ValueError):
            replace(cfg, bridge=secondary.bridge)
        self.assertEqual(plan["google"], primary.plan()["google"])
        guest = self.folder / "guest.json"
        guest.write_bytes(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    ROOT / "pilot/deployment.py",
                    "guest-profile",
                    self.path,
                    "--desktop",
                    secondary.desktop,
                ]
            )
        )
        self.assertEqual(deployment.load(guest), secondary)
        self.assertNotIn(primary.desktop, guest.read_text())
        deployment_load = deployment.load
        with (
            patch.multiple(
                assignment, PROFILE=self.folder / "none", GUEST_PROFILE=guest
            ),
            patch.object(
                deployment, "load", wraps=lambda path, owner: deployment_load(path)
            ),
        ):
            self.assertEqual(
                assignment.hostname(secondary.assigned("desktop")),
                secondary.assigned("desktop"),
            )
            with self.assertRaises(ValueError):
                assignment.hostname(primary.assigned("desktop"))
            guest.write_text(self.path.read_text())
            with self.assertRaises(ValueError):
                assignment.hostname(secondary.assigned("desktop"))

    def test_extra_profile_refuses_reused_identifiers_and_unknown_overrides(self):
        cfg = self.pair()
        (extra,) = cfg.additional_desktops
        for field in deployment.Desktop.__annotations__:
            duplicate = getattr(cfg, field)
            if field == "tester_group":
                duplicate = duplicate.swapcase()
            with self.subTest(field=field), self.assertRaises(ValueError):
                replace(
                    cfg, additional_desktops=(replace(extra, **{field: duplicate}),)
                )
        for change in (
            {"vmid": cfg.template},
            {"vmid": True},
            {"guest_ip": cfg.gateway},
            {"guest_ip": "10.27.0.22"},
            {"desktop": cfg.clinic},
            {"tester_group": cfg.provider_group},
            {"provider_client": "ordinary-test"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(cfg, additional_desktops=(replace(extra, **change),))
        with self.assertRaises(ValueError):
            replace(cfg, assignment="loopback")
        for extra_rows in (
            [dict(asdict(extra), domain="other.invalid")],
            [dict(asdict(extra), secret="x")],
            {},
            None,
            [None],
        ):
            self.path.write_text(
                json.dumps({**cfg.settings(), "additional_desktops": extra_rows})
            )
            with self.assertRaises(ValueError):
                deployment.load(self.path)

    def test_signed_out_checks_reach_every_desktop_and_keep_failures_separate(self):
        cfg = self.pair()
        calls = []

        def probe(app, label, *, bookmark, route, member):
            self.assertEqual(app.cfg, cfg)
            endpoint = member or app.cfg
            calls.append((endpoint.desktop, label, route))
            return not (endpoint.desktop == "east-wing" and route == "wake")

        with patch.object(workspace.Workspace, "probe", probe):
            results = workspace.Workspace(cfg).routes()
        self.assertEqual(len(calls), 9)
        self.assertEqual(len(set(calls)), 9)
        self.assertEqual(len(results), 9)
        self.assertEqual([k for k, v in results.items() if not v], ["wake_2"])
        self.assertIn(("east-wing", "desktop", "viewer"), calls)

    def test_directory_and_clinician_bind_host_vm_and_lease_to_same_member(self):
        cfg = self.pair()
        self.path.write_text(json.dumps(cfg.settings()))
        self.enterContext(patch.object(assignment, "PROFILE", self.path))
        self.enterContext(patch.object(deployment, "load", return_value=cfg))
        self.enterContext(patch.object(manager, "CONFIG", self.folder))
        self.enterContext(
            patch.object(
                manager.os, "uname", return_value=SimpleNamespace(nodename=cfg.node)
            )
        )
        self.enterContext(patch.object(policy, "subject", return_value="321"))
        folder = self.folder / "assignments"
        folder.mkdir()
        for i, member in enumerate(cfg.profiles(), 1):
            desk = ProxmoxDesktop(
                f"user{i}@example.invalid",
                member.assigned("desktop"),
                f"100.81.0.{i}",
                "100.81.0.15",
                member.node,
                member.vmid,
                str(uuid4()),
            )
            (folder / f"{i}.json").write_text(json.dumps(asdict(desk)))
        desks = assignment.directory(folder, cfg.assigned("workspace"))
        self.assertEqual(cfg.require_assignments(desks)[desk.email], member)
        report = {"profile": cfg.fingerprint()}
        with self.assertRaises(ValueError):
            manager.proxy_peers(cfg, desks, report)
        peers = {
            p.peer_prefix + "-guests": f"100.81.0.{i}"
            for i, p in enumerate(cfg.profiles(), 1)
        }
        manager.proxy_peers(cfg, desks, {**report, "peers": peers})
        with self.assertRaises(ValueError):
            manager.proxy_peers(
                cfg,
                desks,
                {
                    **report,
                    "peers": dict(zip(peers, reversed(peers.values()), strict=True)),
                },
            )
        with self.assertRaises(ValueError):
            cfg.require_assignments({desk.email: desk})
        row = {
            "client_id": member.provider_client,
            "google_id": "321",
            "uuid": str(uuid4()),
        }
        request = {
            "action": "active",
            "email": desk.email,
            "desktop_profile": member.fingerprint(),
            "uuid": row["uuid"],
            "digest": "a" * 64,
        }
        lease = self.enterContext(patch.object(manager, "verify_lease"))
        for client in (cfg.provider_client, member.provider_client):
            row["client_id"] = client
            (self.folder / "clinic.json").write_text(
                json.dumps(
                    {"server": cfg.origin("clinic"), "bindings": {asset(desk): row}}
                )
            )
            if client == cfg.provider_client:
                with self.assertRaises(ValueError):
                    manager.clinician(cfg, request)
                lease.assert_not_called()
        for wrong in (None, cfg.fingerprint(), cfg.profiles()[0].fingerprint()):
            for action in ("preflight", "active"):
                bad = dict(request, action=action, desktop_profile=wrong)
                if wrong is None:
                    del bad["desktop_profile"]
                with self.assertRaises(ValueError):
                    manager.clinician(cfg, bad)
        lease.assert_not_called()
        row["secret"] = "dedicated-test"
        loaded = {"server": cfg.origin("clinic"), "bindings": {asset(desk): row}}
        (self.folder / "clinic.json").write_text(json.dumps(loaded))
        expected = dict(
            request,
            action="registration",
            digest=hashlib.sha256(row["secret"].encode()).hexdigest(),
        )
        with (
            patch.object(
                manager,
                "identity_records",
                return_value=(
                    {
                        "bindings": {
                            asset(desk): {"policy": "google", "google_id": "321"}
                        }
                    },
                    loaded,
                ),
            ) as identity,
            patch.object(policy, "subject", return_value=None),
        ):
            self.assertEqual(manager.clinician(cfg, expected), "321")
            for action in ("claim", "check", "active", "preflight"):
                with self.assertRaises(ValueError):
                    manager.clinician(cfg, dict(expected, action=action))
            with self.assertRaises(ValueError):
                manager.clinician(cfg, dict(expected, digest="b" * 64))
            identity.return_value = (identity.return_value[0], {"bindings": {}})
            with self.assertRaises(ValueError):
                manager.clinician(cfg, expected)
        self.assertEqual(manager.clinician(cfg, request), "321")
        lease.assert_called_once_with(member, desk, asset(desk), request["digest"])
        (folder / "1.json").unlink()
        for fields in (
            {"vmid": cfg.vmid},
            {"node": "another-node"},
            {"host": cfg.assigned("desktop")},
        ):
            (folder / "2.json").write_text(json.dumps({**asdict(desk), **fields}))
            with self.assertRaises(ValueError):
                assignment.directory(folder, None)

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
            {"tester_group": "DOD users"},
            {"tester_group": "ALL"},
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

    def test_profile_selects_both_private_api_paths_and_checks_each_tls_reply(self):
        site = replace(
            self.pair(),
            additional_desktops=(
                *self.application_site().additional_desktops,
                *self.pair().additional_desktops,
            ),
        )
        primary, office, secondary = site.profiles()
        app = workspace.Workspace(site)
        root = self.folder.resolve()
        remote = "/home/operator/dod-private-edge/private/links"
        with (
            patch.object(workspace, "BASE", root),
            patch.object(app, "controller_ssh", return_value=(["ssh"], "host")),
            patch.object(app, "manager_ssh", return_value=["ssh"]),
            patch.object(
                workspace,
                "output",
                side_effect=["ready", str(workspace.MANAGER_LINKS), remote],
            ),
        ):
            _, manager = app.supervisor_links()
            link = app.clinic_link()
        self.assertEqual(manager.count("-R"), 4)
        self.assertEqual(link.count("-L"), 3)
        self.assertEqual(link.count("-R"), 3)
        for m in (primary, secondary):
            self.assertIn(
                f"/run/dod-clinic-guests/{m.vmid}.sock:{root}/tls-{m.vmid}.sock",
                manager,
            )
            self.assertIn(
                f"{remote}/{m.clinic_route()}.sock:{root}/api-{m.vmid}.sock", link
            )
            self.assertIn(
                f"{root}/tls-{m.vmid}.sock:{Path(remote).parent}/ingress/{m.clinic_route()}.sock",
                link,
            )
        self.assertNotIn(f"/{office.vmid}.sock", str(manager))
        with self.assertRaises(ValueError):
            office.clinic_route()
        self.path.write_text(json.dumps(site.settings()))
        self.assertEqual(
            self.cli("primary-network").split()[-1],
            f"UNIX-CONNECT:/run/dod-clinic-guests/{primary.vmid}.sock",
        )
        self.path.write_text(json.dumps(self.application_site().settings()))
        self.assertEqual(
            self.cli("primary-network").split()[-1],
            f"TCP4:127.0.0.1:{primary.clinic_port}",
        )
        replies = [m.fingerprint() for m in (site, primary, secondary)]
        with patch.object(workspace, "output", side_effect=replies) as out:
            self.assertTrue(app.clinic_check())
            self.assertIn("--unix-socket", out.call_args.args[0])
        with patch.object(
            workspace, "output", side_effect=[replies[0], replies[2], replies[1]]
        ):
            self.assertFalse(app.clinic_check())
        with self.assertRaises(ValueError):
            workspace.relay_flags(site, Path("/long" + "a" * 100), root)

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

    def application_site(self):
        return replace(
            self.cfg,
            additional_desktops=(
                deployment.Application(
                    "billing", 3423, "10.26.0.5", "Billing", "Billing staff"
                ),
            ),
        )

    def test_single_clinic_and_application_use_one_clinical_link(self):
        site = self.application_site()
        primary, extra = site.profiles()
        supervisor = workspace.Workspace(site)
        self.assertEqual(site.clinicians(), (primary,))
        with self.assertRaises(ValueError):
            extra.clinicians()
        with (
            patch.object(supervisor, "controller_ssh", return_value=(["ssh"], "host")),
            patch.object(supervisor, "manager_ssh", return_value=["ssh"]),
            patch.object(
                workspace,
                "output",
                return_value="/home/pilot/dod-private-edge/private/links",
            ),
        ):
            links = supervisor.supervisor_links()
            self.assertEqual(len(links), 2)
            self.assertEqual(links[1].count("-R"), 2)
            self.assertEqual(supervisor.clinic_link().count("-R"), 1)
            self.assertNotIn(extra.host("desktop"), str(links))
        with patch.object(workspace, "output", return_value=primary.fingerprint()):
            self.assertFalse(supervisor.clinic_check())
        with patch.object(workspace, "output", return_value=site.fingerprint()):
            self.assertTrue(supervisor.clinic_check())

    def test_retained_clinic_uses_verified_original_kit_client_and_full_site(self):
        site = self.application_site()
        primary, _ = site.profiles()
        settings = self.folder / "assigned-desktop"
        settings.write_text(json.dumps(primary.clinic_settings()))
        fixture = self.folder / "fixture.json"
        data = {
            "staffEmail": "one@example.invalid",
            "callback": primary.callback(),
            "uuid": str(uuid4()),
        }
        fixture.write_text(json.dumps(data))
        self.enterContext(patch.object(clinic, "LAB", self.folder))
        checked = clinic.retained_fixture(primary)
        self.assertEqual(checked["client"], primary.provider_client)
        with (
            patch.object(clinic, "signal") as signals,
            patch.object(deployment, "load", return_value=site),
            patch.object(clinic, "database") as database,
            patch.object(clinic, "credentials", return_value={}),
            patch.object(clinic, "preflight", return_value=5),
            patch.object(clinic, "manager_subject", return_value="12") as lookup,
            patch.object(clinic, "Clinic") as app,
            patch.object(clinic, "serve"),
            patch.object(clinic.os, "umask"),
        ):
            clinic.main("serve")
            signals.signal.assert_called_once()
            database.assert_called_once_with(primary)
            app.assert_called_once_with(primary, {}, 5, checked, "12", site=site)
            self.assertEqual(lookup.call_args.args[0], site)
            self.assertEqual(
                lookup.call_args.args[1]["desktop_profile"], primary.fingerprint()
            )
        self.assertEqual(json.loads(fixture.read_text()), data)
        for change in (
            {"callback": "https://another.example.invalid/"},
            {"client": "another"},
        ):
            fixture.write_text(json.dumps({**data, **change}))
            with self.assertRaises(ValueError):
                clinic.retained_fixture(primary)
        fixture.write_text(json.dumps(data))
        settings.write_text(
            json.dumps({**primary.clinic_settings(), "client": "another"})
        )
        with self.assertRaises(ValueError):
            clinic.retained_fixture(primary)

    def test_manager_checks_both_assignments_without_starting_either(self):
        site = self.application_site()
        primary, extra = site.profiles()
        uid = "123"
        addr = "one@example.invalid"
        desk = ProxmoxDesktop(
            addr,
            primary.assigned("desktop"),
            "100.81.1.12",
            "100.81.1.31",
            primary.node,
            primary.vmid,
            str(uuid4()),
        )
        host = extra.assigned("desktop")
        app = ApplicationDesktop(
            addr,
            host,
            "100.81.1.14",
            "100.81.1.31",
            extra.node,
            extra.vmid,
            str(uuid4()),
            extra.application,
            ApplicationDesktop.binding(host, uid),
        )
        desks = {app.grant: app, desk.grant: desk}
        with patch.object(manager, "directory", return_value=desks):
            self.assertEqual(
                manager.clinic_and_apps(site), (primary, desk, [(extra, app)])
            )
            with self.assertRaises(ValueError):
                manager.target(site)
            with self.assertRaises(ValueError):
                manager.clinic_and_apps(self.pair())
            with (
                patch.dict(desks, {app.grant: app}, clear=True),
                self.assertRaises(ValueError),
            ):
                manager.clinic_and_apps(site)
        bindings = {
            asset(d): {"policy": "google", "google_id": uid} for d in (desk, app)
        }
        handoff = {
            "server": site.origin("clinic"),
            "bindings": {asset(desk): {"google_id": uid}},
        }
        provider = Mock()
        provider.api.request.return_value = {"status": "stopped"}
        self.enterContext(
            patch.object(
                manager,
                "identity_records",
                return_value=({"bindings": bindings}, handoff),
            )
        )
        self.enterContext(
            patch.object(
                manager,
                "inspect",
                side_effect=lambda *_: {
                    "guest": True,
                    "directory": True,
                    "proxy_source": True,
                    "private_tls": True,
                },
            )
        )
        self.enterContext(
            patch.object(
                secondary_network, "load", return_value=SimpleNamespace(member=extra)
            )
        )
        services = self.enterContext(patch.object(secondary_network, "check_services"))
        self.enterContext(patch.object(secondary_network, "check_link"))
        verify = self.enterContext(patch.object(secondary_network, "check_listeners"))
        self.enterContext(patch.object(policy, "proxy_source", return_value=app.proxy))
        lookup = self.enterContext(patch.object(policy, "subject", return_value=uid))

        def inspect():
            return manager.inspect_applications(
                site, primary, desk, [(extra, app)], provider
            )

        cert = self.enterContext(
            patch.object(manager, "application_certificate", return_value=True)
        )
        self.assertTrue(all(inspect().values()))
        cert.assert_called_once_with(extra, app)
        provider.ready.assert_not_called()
        provider.api.request.assert_called_once_with(
            "GET", app.path + "/status/current"
        )
        provider.api.request.return_value = {"status": "running"}
        provider.ready.return_value = True
        lookup.return_value = None
        self.assertFalse(inspect()["directory"])
        provider.ready.assert_called_once_with(app, False)
        cert.return_value = False
        self.assertFalse(inspect()["private_tls"])
        with (
            patch.dict(handoff["bindings"], {asset(app): {}}),
            self.assertRaises(ValueError),
        ):
            inspect()
        with (
            patch.dict(bindings[asset(app)], google_id="456"),
            self.assertRaises(ValueError),
        ):
            inspect()
        with (
            patch.object(
                secondary_network, "check_services", side_effect=ValueError("disabled")
            ),
            self.assertRaisesRegex(ValueError, "disabled"),
        ):
            inspect()
        self.assertTrue(services.called)
        verify.side_effect = ValueError("Wrong relay")
        with self.assertRaises(ValueError):
            inspect()
