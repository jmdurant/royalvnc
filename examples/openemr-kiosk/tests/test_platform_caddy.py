"""The public authority stays stable when adding a private platform listener."""

import hashlib
import io
import ipaddress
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
from urllib.parse import urlencode

from netbird import lab_gateway, pilot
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


class LoginRehearsalTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(
            sys.modules, deployment=deployment, platform_caddy=platform_caddy
        ):
            self.probe = runpy.run_path(str(ROOT / "pilot/check-platform-login"))
        self.site = replace(
            deployment.load(ROOT / "pilot/deployment.example.json"),
            assignment="https",
            zone="example.org",
            domain="docs.example.org",
            desktop="app",
        )
        self.login = self.site.origin("login")
        self.auth = self.login + "/oauth2/auth?"
        self.fields = {
            "client_id": "netbird-dashboard",
            "state": "state+token",
            "response_type": "code",
            "scope": "openid profile email",
            "redirect_uri": self.login + "/api/reverse-proxy/callback",
            "code_challenge_method": "S256",
            "code_challenge": "a" * 43,
        }
        self.query = urlencode(self.fields)
        self.client = "123-test.apps.googleusercontent.com"
        self.out = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            {
                "client_id": self.client,
                "response_type": "code",
                "scope": "openid email profile",
                "redirect_uri": self.login + "/oauth2/callback",
                "state": "fixture",
            }
        )

    def candidate_response(self, address, host, site, uri, *, method="GET"):
        if uri == "/_pilot/tls":
            return 204, "", b""
        if uri.endswith("/openid-configuration"):
            issuer = self.login + "/oauth2"
            return (
                200,
                "",
                json.dumps(
                    {
                        "issuer": issuer,
                        "authorization_endpoint": issuer + "/auth",
                        "token_endpoint": issuer + "/token",
                        "jwks_uri": issuer + "/keys",
                    }
                ).encode(),
            )
        if host in (site.host("login"), site.host("clinic")):
            return (
                (
                    503
                    if host == site.host("login") and str(address) == GATEWAY
                    else 403
                ),
                "",
                b"",
            )
        return 302, self.auth + self.query, b""

    def test_private_lab_certificate_cannot_override_site_or_network_trust(self):
        request = self.probe["request"]
        lab = replace(self.site, zone="example.invalid", domain="next.example.invalid")
        local = replace(lab, controller_transport="lima")
        loopback = ipaddress.IPv4Address("127.0.0.1")
        for site, dest in (
            (self.site, Path("/tmp/example.sock")),
            (lab, GATEWAY),
            (lab, loopback),
            (self.site, loopback),
            (local, ipaddress.IPv4Address(GATEWAY)),
            (local, ipaddress.IPv4Address("127.0.0.2")),
            (replace(local, https_port=443), loopback),
        ):
            with self.assertRaises(self.probe["Refusal"]):
                request(
                    dest, site.host("login"), site, "/_pilot/tls", lab_cert="disallowed"
                )

    def test_check_each_candidate_ip_without_dns_wake_or_google(self):
        run = self.probe["candidate_checks"]
        site = replace(self.site, platform_ip=LISTENER)
        calls = []

        def reply(*args, **kwargs):
            calls.append((str(args[0]), args[1], args[3], kwargs["method"]))
            return self.candidate_response(*args, **kwargs)

        with patch.dict(run.__globals__, request=reply), redirect_stdout(io.StringIO()):
            run(site, GATEWAY)
            for dest in (GATEWAY, LISTENER):
                observed = [
                    (host, uri, method) for ip, host, uri, method in calls if ip == dest
                ]
                self.assertEqual(len(observed), 13)
                self.assertEqual(
                    {host for host, _, _ in observed}, set(site.plan()["dns"])
                )
                self.assertIn(
                    (site.host("clinic"), "/oauth2/default/token", "POST"), observed
                )
                self.assertNotIn(
                    (site.host("desktop"), "/workspace/wake", "POST"), observed
                )
                self.assertNotIn((site.host("login"), "/oauth2/auth", "GET"), observed)
            calls.clear()
            run(self.site, GATEWAY)
            self.assertEqual({r[0] for r in calls}, {GATEWAY})
            calls.clear()
            for bad in ("", "127.0.0.1", "192.0.2.1", "10.0.0.4", "1.1.1.1"):
                with self.assertRaises(ValueError):
                    run(site, bad)
            with self.assertRaises(ValueError):
                run(replace(self.site, platform_ip=GATEWAY), GATEWAY)
            self.assertFalse(calls)

    def test_preflight_denies_partial_outage_wrong_authority_or_open_api(self):
        run = self.probe["candidate_checks"]
        site = replace(self.site, platform_ip=LISTENER)
        for stop in (GATEWAY, LISTENER):
            for path, failure in (
                ("/oauth2/.well-known/openid-configuration", (502, "", b"")),
                (
                    "/oauth2/.well-known/openid-configuration",
                    (200, "", b'{"issuer":"https://other.invalid/oauth2"}'),
                ),
                (
                    "/oauth2/.well-known/openid-configuration",
                    (200, "", b'{"private":"opaque", "private":"two"}'),
                ),
                ("/oauth2/default/token", (200, "", b"private")),
                ("/oauth2/auth/local", (302, "https://other.invalid", "")),
                ("/workspace", (302, "https://other.invalid/private", "")),
            ):

                def reply(*args, stop=stop, path=path, failure=failure, **kwargs):
                    if str(args[0]) == stop and args[3] == path:
                        return failure
                    return self.candidate_response(*args, **kwargs)

                with (
                    patch.dict(run.__globals__, request=reply),
                    redirect_stdout(io.StringIO()),
                    self.assertRaises(self.probe["Refusal"]) as error,
                ):
                    run(site, GATEWAY)
                self.assertNotIn("opaque", str(error.exception))
                self.assertNotIn("other.invalid", str(error.exception))

    def test_lab_caddy_only_binds_loopback_and_uses_the_configured_authorities(self):
        for port in (443, 19876):
            site = replace(self.site, https_port=port)
            inner, outer = lab_gateway.configs(site)
            self.assertEqual(outer.count("bind " + lab_gateway.OUTER + "\n"), 4)
            self.assertIn("tls_trust_pool file /run/controller.crt", inner)
            self.assertIn("bind {$DOD_PRIVATE_IP}\n", inner)
            self.assertIn("tls_server_name " + site.host("desktop"), outer)
            self.assertIn("header_up Host " + site.authority("desktop") + "\n", outer)
            for text in (inner, outer):
                for forbidden in (
                    "tls_insecure_skip_verify",
                    "acme",
                    "cloudflare",
                    "vr2fit",
                    "desk02",
                    "100.64.0.",
                ):
                    self.assertNotIn(forbidden, text)

    def test_google_connector_is_optional_and_bounded(self):
        site = replace(self.site, platform_ip=LISTENER)
        standard = platform_caddy.render(site, GATEWAY)
        self.assertNotIn("rewrite @employee_login", standard)
        args = {"google_connector": "google-ab01"}
        active = platform_caddy.render(site, GATEWAY, **args)
        self.assertEqual(
            active.count("rewrite @employee_login /oauth2/auth/google-ab01"), 1
        )
        self.assertIn("query redirect_uri=" + self.fields["redirect_uri"], active)
        self.assertNotIn("/pins/", active)
        self.assertNotIn("browser.sock", active)
        private = platform_caddy.rehearsal(self.site, GATEWAY, **args)
        self.assertEqual(private.count("bind unix//probe/browser.sock"), 4)
        self.assertNotIn("bind " + LISTENER, private)
        with self.assertRaises(ValueError):
            platform_caddy.rehearsal(site, GATEWAY)
        for bad in (
            "",
            "local",
            "google-",
            "google-other/..",
            "google-a\nimport foo",
            "google-" + "x" * 81,
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                platform_caddy.render(site, GATEWAY, google_connector=bad)

    def test_netbird_requires_exact_issuer_client_pkce_callback_and_state(self):
        check = self.probe["authorization"]
        self.assertEqual(
            check(self.site, 302, self.auth + self.query), "/oauth2/auth?" + self.query
        )
        for bad in (
            self.auth + self.query + "&state=second",
            self.auth + self.query + "#fragment",
            self.auth.replace("https", "http") + self.query,
            self.auth.replace("login.", "login.other.") + self.query,
            self.auth + self.query + "&secret=unexpected",
            *(
                self.auth + urlencode(self.fields | change)
                for change in (
                    {"client_id": "other"},
                    {"state": ""},
                    {"code_challenge": "too-short"},
                    {"code_challenge_method": "plain"},
                    {"redirect_uri": self.login + "/oauth2/callback"},
                    {"response_type": "token"},
                    {"scope": "openid email profile extra"},
                )
            ),
        ):
            with self.assertRaises(ValueError):
                check(self.site, 302, bad)
        with self.assertRaises(ValueError):
            check(self.site, 301, self.auth + self.query)

    def test_button_must_be_unique_and_keep_original_pkce_query(self):
        check = self.probe["choice"]
        src = "/oauth2/auth?" + self.query
        button = "/oauth2/auth/google-xyz?" + self.query
        page = ('<a href="' + button.replace("&", "&amp;") + '">Google</a>').encode()
        self.assertEqual(check(src, page), ("google-xyz", button))
        for bad in (
            page + page,
            page.replace(b"S256", b"plain"),
            page.replace(b"google-xyz", b"local"),
            page.replace(b"/oauth2/", b"https://other.invalid/oauth2/"),
            page.replace(b"google-xyz", b"google-X"),
            page.replace(b"state=", b"unused="),
        ):
            with self.assertRaises(ValueError):
                check(src, bad)

    def test_google_url_validation_refuses_unexpected_input_before_get(self):
        pilot.validate_google_redirect(302, self.out, self.client, self.login)
        for target in (
            self.out + "&state=second",
            self.out.replace("openid", "openid+openid"),
            self.out.replace("fixture", "value\r\n"),
            self.out.replace(self.client, "other"),
            self.out.replace("accounts.google.com", "accounts.google.com.example.org"),
            self.out.replace("callback", "other"),
            self.out + "&extra",
        ):
            with self.assertRaises(ValueError):
                pilot.validate_google_redirect(302, target, self.client, self.login)

    def test_google_entry_stops_at_first_redirect_without_credentials(self):
        entry = self.probe["google_entry"]
        with patch("http.client.HTTPSConnection") as make:
            conn = make.return_value
            reply = conn.getresponse.return_value.__enter__.return_value
            reply.status = 302
            reply.getheader.return_value = (
                "https://accounts.google.com/v3/signin/identifier?flow=1"
            )
            entry(self.out)
            make.assert_called_once_with("accounts.google.com", timeout=10)
            conn.request.assert_called_once_with(
                "GET",
                self.out.removeprefix("https://accounts.google.com"),
                headers={"Accept": "text/html"},
            )
            conn.close.assert_called_once()
            for blocked in (
                "https://accounts.google.com/v3/signin/error?code=2",
                "https://bad.invalid/v3/signin/",
                "https://accounts.google.com/signin/?error=invalid",
                "http://accounts.google.com/v3/signin/",
            ):
                reply.getheader.return_value = blocked
                with self.assertRaises(ValueError):
                    entry(self.out)
            make.reset_mock()
            with self.assertRaises(ValueError):
                entry("https://other.invalid/o/oauth2/v2/auth")
            make.assert_not_called()

    def test_certificate_mounts_are_owner_only_read_only_and_unambiguous(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder).resolve()
            name = self.site.host("login")
            path = store / "ca" / name
            path.mkdir(parents=True)
            for suffix in ("crt", "key"):
                file = path / (name + "." + suffix)
                file.write_text("fixture")
                file.chmod(0o600)
            args = list(self.probe["pins"](store, [name]))
            self.assertEqual(len(args), 4)
            self.assertEqual(args[-1], f"{file}:/pins/0.key:ro")
            file.chmod(0o644)
            with self.assertRaises(ValueError):
                list(self.probe["pins"](store, [name]))
            file.chmod(0o600)
            (store / "other" / name).mkdir(parents=True)
            with self.assertRaises(ValueError):
                list(self.probe["pins"](store, [name]))

    def test_failed_start_only_removes_the_new_container(self):
        cid = "a" * 64
        calls = []

        def command(*args):
            calls.append(args)
            if args[1] == "start":
                raise RuntimeError("failed start")
            return cid

        probe = self.probe["proxy"]
        with (
            patch.dict(probe.__wrapped__.__globals__, pins=lambda *_: (), read=command),
            self.assertRaisesRegex(RuntimeError, "failed start"),
            probe(self.site, GATEWAY, None, "sha256:" + "b" * 64, None),
        ):
            self.fail("listener should be unavailable")
        self.assertEqual(calls[-1], ("docker", "rm", "-f", cid))
        create = calls[0]
        self.assertIn("--read-only", create)
        self.assertNotIn("--network=host", create)
        self.assertNotIn("--publish", create)
        self.assertIn("--log-driver=none", create)
