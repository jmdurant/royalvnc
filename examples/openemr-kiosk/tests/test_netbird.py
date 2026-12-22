"""Offline checks for the isolated NetBird pilot. No credentials or Docker needed."""

import contextlib
import io
import json
import os
import socket
import ssl
import subprocess
import tempfile
import unittest
import urllib.parse
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from netbird import check_peers, pilot, proxy_check, proxy_source, retained_proxy
from pilot import deployment


def google_client():
    return {
        "web": {
            "client_id": "123-test.apps.googleusercontent.com",
            "client_secret": "fake-secret",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["https://localhost:18445/oauth2/callback"],
        }
    }


class PilotTests(unittest.TestCase):
    def setUp(self):
        cfg = deployment.load(
            Path(__file__).resolve().parents[1] / "pilot/deployment.example.json"
        )
        self.enterContext(patch.object(pilot, "profile", return_value=cfg))
        self.groups = {name: "id-" + name for name in pilot.required_groups() | {"All"}}
        self.settings = {
            "embedded_idp_enabled": True,
            "extra": {"user_approval_required": True},
            "peer_expose_enabled": False,
            "regular_users_view_blocked": True,
            "peer_login_expiration_enabled": True,
        }
        self.data = {
            "/api/accounts": [{"settings": self.settings}],
            "/api/users": [{"email": pilot.OWNER}],
            "/api/groups": [
                {"name": name, "id": ident} for name, ident in self.groups.items()
            ],
            "/api/policies": [],
            pilot.PROVIDERS: [],
        }
        for name in pilot.RULES:
            policy = pilot.rule_spec(name, self.groups)
            rule = policy["rules"][0]
            for field in ("sources", "destinations"):
                rule[field] = [{"id": i} for i in rule[field]]
            self.data["/api/policies"].append(policy)
        self.writes = []

        def call(path, method="GET", body=None, *, public=False):
            if method == "GET":
                return self.data.get(path, [])
            self.writes.append((path, method))
            if path == pilot.PROVIDERS and method == "POST":
                self.data[path].append(
                    {"type": body["type"], "client_id": body["client_id"]}
                )
                return self.data[path][0]
            self.fail("Unexpected write")

        self.enterContext(patch.object(pilot, "api", side_effect=call))
        self.enterContext(patch.object(pilot, "ready"))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def pilot_accounts(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("DOD_PILOT_TESTER", None)
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DOD_PILOT_PROVIDER": "provider@example.invalid",
                    "DOD_PILOT_PENDING": "pending@example.invalid",
                },
            )
        )
        self.data[pilot.PROVIDERS] = [{"type": "google", "id": "google"}]
        provider = {
            "email": os.environ["DOD_PILOT_PROVIDER"],
            "role": "user",
            "is_service_user": False,
            "idp_id": "google",
            "status": "active",
            "is_blocked": False,
            "pending_approval": False,
            "auto_groups": [self.groups["DOD users"], self.groups["DOD desk 01"]],
        }
        pending = dict(
            provider,
            email=os.environ["DOD_PILOT_PENDING"],
            status="blocked",
            pending_approval=True,
            is_blocked=True,
            auto_groups=[],
        )
        users = self.data["/api/users"]
        users.extend([provider, pending])
        return users, provider, pending

    def test_pilot_accounts_are_distinct_and_least_privileged(self):
        users, provider, pending = self.pilot_accounts()
        pilot.check_assignment()
        for change in (
            {"role": "admin"},
            {"is_service_user": True},
            {"idp_id": "other"},
            {"auto_groups": []},
            {"auto_groups": provider["auto_groups"] + [self.groups["DOD broker"]]},
            {"email": provider["email"].upper()},
            {"is_blocked": True},
        ):
            with patch.dict(provider, change), self.assertRaises(ValueError):
                pilot.check_assignment()
        with patch.dict(pending, is_blocked=False), self.assertRaises(ValueError):
            pilot.check_assignment()
        users.append(dict(provider))
        with self.assertRaises(ValueError):
            pilot.check_assignment()
        self.assertNotIn("@example.invalid", self.output.getvalue())
        self.assertFalse(self.writes)

    def test_private_user_map_and_distinct_peers_drive_multi_desktop_routes(self):
        users, provider, _ = self.pilot_accounts()
        users[0].update(role="owner", auto_groups=[])
        cfg = pilot.profile()
        extra = deployment.Desktop(
            "next-room",
            cfg.vmid + 1,
            str(list(cfg.subnet.hosts())[-1]),
            "next-client",
            "Next room staff",
        )
        cfg = replace(cfg, assignment="https", additional_desktops=(extra,))
        pilot.profile.return_value = cfg
        primary, second = cfg.profiles()
        os.environ["DOD_PILOT_TESTER"] = "first@example.invalid"
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(pilot, "PRIVATE", folder))
        self.enterContext(
            patch.object(pilot, "configured_origin", return_value=cfg.origin("login"))
        )
        staff = folder / "desktop-users.json"
        staff.write_text(json.dumps({extra.desktop: "second@example.invalid"}))
        staff.chmod(0o600)
        for i, m in enumerate((primary, second), 1):
            self.data["/api/groups"].append({"name": m.tester_group, "id": f"desk{i}"})
            users.append(
                dict(
                    provider,
                    email=("first" if i == 1 else "second") + "@example.invalid",
                    auto_groups=[self.groups["DOD users"], f"desk{i}"],
                )
            )
        for i, user in enumerate(users):
            user["id"] = str(i)
        peers = []
        self.data["/api/peers"] = peers
        for i, (member, role) in enumerate(
            (
                (cfg, "broker"),
                (cfg, "frontend"),
                (primary, "guests"),
                (second, "guests"),
            )
        ):
            peers.append(
                {
                    "name": member.peer_prefix + "-" + role,
                    "id": f"peer{i}",
                    "ephemeral": False,
                    "login_expired": False,
                    "groups": [{"name": "All"}, {"name": "DOD " + role}],
                    "connected": role != "guests",
                }
            )
        entry, first, last = retained_proxy.selected(cfg)
        self.assertEqual(entry["domain"], cfg.host("workspace"))
        for i, (m, spec) in enumerate(((primary, first), (second, last)), 1):
            self.assertEqual(spec["domain"], m.host("desktop"))
            self.assertEqual(
                spec["auth"]["bearer_auth"]["distribution_groups"], [f"desk{i}"]
            )
            self.assertEqual(
                [t["target_id"] for t in spec["targets"]],
                ["peer0", f"peer{i + 1}", f"peer{i + 1}"],
            )
        args = proxy_source.source_args(
            cfg, {"profile": cfg.fingerprint(), "id": "token"}
        )
        self.assertEqual(
            args[-3:], [last["domain"], second.tester_group, peers[-1]["name"]]
        )
        for item, change in (
            (users[-1], {"auto_groups": users[-2]["auto_groups"]}),
            (users[-1], {"pending_approval": True}),
            (peers[-1], {"id": peers[-2]["id"]}),
            (peers[-1], {"name": peers[-2]["name"]}),
        ):
            with patch.dict(item, change), self.assertRaises(ValueError):
                retained_proxy.selected(cfg)
        for bad in (
            "{}",
            '{"next-room":"a@example.invalid","next-room":"second@example.invalid"}',
            json.dumps({extra.desktop: users[-2]["email"]}),
        ):
            staff.write_text(bad)
            with self.assertRaises(ValueError):
                retained_proxy.selected(cfg)
        # Only a dedicated application can reuse the primary user's membership.
        app = deployment.Application(
            extra.desktop, extra.vmid, extra.guest_ip, "Reports", extra.tester_group
        )
        mixed = replace(cfg, additional_desktops=(app,))
        pilot.profile.return_value = mixed
        users.pop()
        with self.assertRaises(ValueError):
            retained_proxy.selected(mixed)
        users[-1]["auto_groups"].append("desk2")
        self.assertEqual(len(retained_proxy.selected(mixed)), 3)
        users[-1]["auto_groups"].append(self.groups["DOD broker"])
        with self.assertRaises(ValueError):
            retained_proxy.selected(mixed)
        self.assertNotIn("@example.invalid", self.output.getvalue())
        self.assertFalse(self.writes)

    def test_tester_is_blocked_until_separately_assigned(self):
        users, provider, pending = self.pilot_accounts()
        users[0].update(role="owner", auto_groups=[])
        os.environ["DOD_PILOT_TESTER"] = "tester@example.invalid"
        tester = dict(pending, email=os.environ["DOD_PILOT_TESTER"])
        users.append(tester)
        for i, user in enumerate(users):
            user["id"] = str(i)
        pilot.check_assignment(pending_tester=True)
        with self.assertRaises(ValueError):
            pilot.check_assignment()
        with (
            patch.dict(tester, auto_groups=provider["auto_groups"]),
            self.assertRaises(ValueError),
        ):
            pilot.check_assignment(pending_tester=True)
        with (
            patch.dict(os.environ, DOD_PILOT_TESTER=pending["email"].upper()),
            self.assertRaises(ValueError),
        ):
            pilot.check_assignment(pending_tester=True)

        group = {"name": "DOD desk 02", "id": "id-desk-02"}
        self.data["/api/groups"].append(group)
        with self.assertRaises(ValueError):
            pilot.check_assignment()
        tester.update(
            is_blocked=False,
            pending_approval=False,
            status="active",
            auto_groups=[self.groups["DOD users"], group["id"]],
        )
        pilot.check_assignment()
        for user, change in (
            (tester, {"auto_groups": provider["auto_groups"]}),
            (provider, {"auto_groups": tester["auto_groups"]}),
            (
                tester,
                {"auto_groups": tester["auto_groups"] + [self.groups["DOD desk 01"]]},
            ),
            (tester, {"id": provider["id"]}),
            (tester, {"role": "admin"}),
            (pending, {"is_blocked": False}),
            (group, {"id": self.groups["DOD desk 01"]}),
            (group, {"name": "DOD desk 03"}),
        ):
            with (
                self.subTest(change=change),
                patch.dict(user, change),
                self.assertRaises(ValueError),
            ):
                pilot.check_assignment()
        users.append(dict(tester, id="extra", email="extra@example.invalid"))
        with self.assertRaises(ValueError):
            pilot.check_assignment()
        self.assertNotIn("@example.invalid", self.output.getvalue())
        self.assertFalse(self.writes)

    def device_responses(self, status=400, **token):
        self.data["/oauth2/.well-known/openid-configuration"] = {
            "device_authorization_endpoint": pilot.local_issuer() + "/device/code",
            "token_endpoint": pilot.local_issuer() + "/token",
        }
        return [
            (
                200,
                json.dumps(
                    {
                        "verification_uri": pilot.local_issuer() + "/device",
                        "user_code": "user-fixture",
                        "device_code": "device-fixture",
                        "expires_in": 300,
                    }
                ).encode(),
            ),
            (200, b"<form><input name='user_code'></form>"),
            (status, json.dumps(token).encode()),
        ]

    def test_device_pending_without_admin_token_or_code_output(self):
        responses = self.device_responses(error="authorization_pending")
        with patch.object(pilot, "request_local", side_effect=responses) as request:
            pilot.check_device()
        self.assertEqual(request.call_count, 3)
        self.assertTrue(all(call.kwargs["public"] for call in request.call_args_list))
        self.assertNotIn("fixture", self.output.getvalue())

    def test_device_rejects_surprising_token_response(self):
        for response in (
            self.device_responses(200, access_token="fixture"),
            self.device_responses(error="invalid_request"),
            self.device_responses(error="authorization_pending", id_token="fixture"),
        ):
            with (
                patch.object(pilot, "request_local", side_effect=response),
                self.assertRaises(RuntimeError),
            ):
                pilot.check_device()
        self.assertNotIn("fixture", self.output.getvalue())

    def test_baseline_is_idempotent(self):
        pilot.baseline()
        self.assertFalse(self.writes)

    def test_pending_user_counts_without_identifiers_and_blocks_fixtures(self):
        self.data["/api/users"].append(
            {"email": "pending@example.invalid", "pending_approval": True}
        )
        pilot.verify()
        self.assertEqual(json.loads(self.output.getvalue())["pending_users"], 1)
        self.assertNotIn("pending@example.invalid", self.output.getvalue())
        with self.assertRaises(ValueError):
            pilot.require_empty()
        self.assertFalse(self.writes)

    def test_proxy_waits_only_for_initial_tcp_listener(self):
        def run_probe():
            # Run the exact checked-in container script with sockets mocked.
            exec(proxy_check.CHECK, {})  # noqa: S102

        args = [
            "probe",
            "127.0.0.1",
            "desk.example.invalid",
            "/",
            "GET",
            "https://example.invalid",
        ]
        for phase, failures, outcome, attempts in (
            ("startup", [ConnectionRefusedError(), ssl.SSLError()], ssl.SSLError, 2),
            ("ready", [ConnectionRefusedError()], ConnectionRefusedError, 1),
            ("startup", [TimeoutError()], TimeoutError, 1),
        ):
            with (
                self.subTest(phase=phase, error=outcome),
                patch("sys.argv", [*args, phase]),
                patch("ssl.create_default_context"),
                patch("time.sleep"),
                patch.object(
                    socket, "create_connection", side_effect=failures
                ) as start,
                self.assertRaises(outcome),
            ):
                run_probe()
            self.assertEqual(start.call_count, attempts)
        with (
            patch("sys.argv", [*args, "startup"]),
            patch("ssl.create_default_context"),
            patch("time.monotonic", side_effect=[0, 21]),
            patch.object(
                socket, "create_connection", side_effect=ConnectionRefusedError
            ),
            self.assertRaises(ConnectionRefusedError),
        ):
            run_probe()

    def test_proxy_errors_report_class_without_private_output(self):
        result = subprocess.CompletedProcess(
            [], 1, "", "ConnectionRefusedError: confidential"
        )
        with (
            patch.object(subprocess, "run", return_value=result),
            self.assertRaisesRegex(RuntimeError, "ConnectionRefusedError") as failure,
        ):
            check_peers.docker("run", "private-argument")
        self.assertNotIn("private-argument", str(failure.exception))
        self.assertNotIn("confidential", str(failure.exception))

    def test_timeout_after_container_creation_cleans_only_this_run(self):
        def setup(path, method="GET", body=None):
            if method == "POST":
                return {"id": "one", "key": "fixture"}
            return self.data.get(path, [])

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(pilot, "PRIVATE", Path(tmp)),
            patch.object(pilot, "api", side_effect=setup) as api,
            patch.object(
                check_peers,
                "docker",
                side_effect=[
                    subprocess.TimeoutExpired("docker", 90),
                    "created-id",
                    "",
                    "",
                ],
            ) as docker,
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            check_peers.run()
        launch, inventory, remove, verify = docker.call_args_list
        label = launch.args[launch.args.index("--label") + 1]
        self.assertTrue(label.startswith("dod.netbird.test="))
        self.assertEqual(inventory.args[-1], "label=" + label)
        self.assertEqual(remove.args, ("rm", "-f", "created-id"))
        self.assertEqual(verify, inventory)
        api.assert_any_call("/api/setup-keys/one", "DELETE")

    def test_baseline_refuses_existing_network_or_active_proxy_token(self):
        for path in (
            "peers",
            "networks",
            "routes",
            "setup-keys",
            "reverse-proxies/clusters",
            "reverse-proxies/proxy-tokens",
        ):
            with self.subTest(path=path):
                self.data["/api/" + path] = [{"revoked": False}]
                with self.assertRaises(ValueError):
                    pilot.baseline()
                del self.data["/api/" + path]
        self.assertFalse(self.writes)

    def test_refuse_drift_before_deleting_default(self):
        policies = self.data["/api/policies"]
        policies[0]["rules"][0]["ports"].append("8444")
        group = [{"id": self.groups["All"]}]
        policies.insert(
            0,
            {
                "name": "Default",
                "id": "default",
                "rules": [
                    {
                        "protocol": "all",
                        "action": "accept",
                        "bidirectional": True,
                        "sources": group,
                        "destinations": group,
                    }
                ],
            },
        )
        with self.assertRaises(ValueError):
            pilot.baseline()
        self.assertFalse(self.writes)

    def test_reject_excess_access(self):
        rule = self.data["/api/policies"][0]["rules"][0]
        for change in (
            {"bidirectional": True},
            {"destinations": rule["sources"]},
            {"sources": [{"id": self.groups["All"]}]},
            {"ports": ["443", "8444"]},
            {"port_ranges": [{"start": 1, "end": 65535}]},
        ):
            with (
                self.subTest(change=change),
                patch.dict(rule, change),
                self.assertRaises(ValueError),
            ):
                pilot.verify()

    def test_reject_unsafe_account(self):
        for change in (
            {"extra": {}},
            {"peer_expose_enabled": True},
            {"peer_login_expiration_enabled": False},
        ):
            with (
                self.subTest(change=change),
                patch.dict(self.settings, change),
                self.assertRaises(ValueError),
            ):
                pilot.verify()

    def test_reject_wrong_google_client(self):
        for change in (
            {"client_secret": ""},
            {"client_id": "123-x.apps.googleusercontent.com.invalid"},
            {"token_uri": "https://other.invalid"},
            {"javascript_origins": ["https://other.invalid"]},
            {
                "redirect_uris": [
                    "https://localhost:18445/oauth2/callback",
                    "https://other.invalid",
                ]
            },
            {"redirect_uris": ["https://localhost:18445/callback"]},
        ):
            doc = google_client()
            doc["web"].update(change)
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                pilot.google_request(doc)
        with self.assertRaises(ValueError):
            pilot.google_request({"installed": google_client()["web"]})

    def test_netbird_accepts_only_its_own_additional_demo_callback(self):
        doc = google_client()
        redirects = doc["web"]["redirect_uris"]
        redirects.append("https://login.dod.vr2fit.com:19443/oauth2/callback")
        pilot.google_request(doc)
        redirects.reverse()
        pilot.google_request(doc)
        redirects[0] = (
            "https://clinic.dod.vr2fit.com:19443/oauth2/default/workspace-return"
        )
        with self.assertRaises(ValueError):
            pilot.google_request(doc)

    def test_google_registration_never_overwrites_or_logs_credentials(self):
        doc = google_client()
        with patch.object(pilot, "check_private", return_value=doc):
            pilot.google()
            pilot.google()
            self.data[pilot.PROVIDERS][0]["client_id"] = "different"
            with self.assertRaises(ValueError):
                pilot.google()
        self.assertEqual(self.writes, [(pilot.PROVIDERS, "POST")])
        for key in ("client_id", "client_secret"):
            self.assertNotIn(doc["web"][key], self.output.getvalue())

    def check_google_redirect(self, host="accounts.google.com", **changes):
        client_id = google_client()["web"]["client_id"]
        self.data[pilot.PROVIDERS] = [
            {"id": "g1", "type": "google", "client_id": client_id}
        ]
        page = b'<a href="/oauth2/auth/g1?req=fixture&amp;id=1">Google Workspace</a>'
        params = {
            "client_id": client_id,
            "redirect_uri": pilot.local_issuer() + "/callback",
            "scope": "openid email profile",
            "state": "fixture",
            "response_type": "code",
            **changes,
        }
        location = f"https://{host}/o/oauth2/v2/auth?" + urllib.parse.urlencode(
            params, doseq=True
        )
        with patch.object(
            pilot, "request_local", side_effect=[(200, page), (302, location)]
        ) as fetch:
            pilot.check_google()
        self.assertEqual(fetch.call_count, 2)
        self.assertTrue(all(call.kwargs["public"] for call in fetch.call_args_list))
        fetch.assert_called_with(
            "/oauth2/auth/g1?req=fixture&id=1", public=True, redirect=True
        )

    def test_google_link_stops_before_google(self):
        self.check_google_redirect()
        self.assertNotIn("fixture", self.output.getvalue())
        self.assertFalse(self.writes)

    def test_google_rejects_redirect_drift(self):
        for change in (
            {"host": "accounts.google.com.invalid"},
            {"client_id": "different"},
            {
                "redirect_uri": [
                    pilot.local_issuer() + "/callback",
                    "https://elsewhere.invalid",
                ]
            },
            {"scope": "openid email profile extra"},
            {"state": ""},
            {"response_type": "token"},
            {"client_secret": "fixture"},
        ):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                self.check_google_redirect(**change)
        self.assertNotIn("fixture", self.output.getvalue())

    def test_private_google_file(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "client.json"
            file.write_text(json.dumps(google_client()))
            file.chmod(0o640)
            with self.assertRaises(ValueError):
                pilot.check_private(file)
            file.chmod(0o600)
            link = file.with_suffix(".link")
            link.symlink_to(file)
            with self.assertRaises(ValueError):
                pilot.check_private(link)
            self.assertEqual(pilot.check_private(file), google_client())
