"""Check the private clinic adapter without using credentials or accepting a login."""

import http.client
import json
import secrets
import socket
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from uuid import uuid4

from access import policy
from broker.handoff import challenge
from maintenance.identity import asset
from pilot import clinic, clinic_routes, deployment, manager
from proxmox.desktop import ProxmoxDesktop


class ClinicTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = replace(
            deployment.load(
                Path(deployment.__file__).with_name("deployment.example.json")
            ),
            domain="practice.example.invalid",
            zone="example.invalid",
            clinic="record",
            desktop="chosen",
            https_port=443,
            assignment="https",
            provider_client="client-b",
        )
        self.app = Mock(
            cfg=self.cfg,
            uid="123",
            binding={
                "uuid": "first",
                "staff_id": 2,
                "staff_email": "one@example.invalid",
            },
            session=None,
            bearer=None,
            cleanup_pending=False,
            scope="openid api:oemr user/Patient.read",
        )
        self.socket = self.directory / "c"
        self.server = self.enterContext(
            clinic.Server(
                self.socket,
                clinic.SignIns([self.app]),
                desktop=self.app,
                timing=clinic.SearchTiming(self.directory),
            )
        )
        self.args = {
            "client_id": self.cfg.provider_client,
            "redirect_uri": self.cfg.callback(),
            "scope": self.app.scope,
            "state": secrets.token_urlsafe(32),
            "code_challenge": secrets.token_urlsafe(32),
            "response_type": "code",
            "response_mode": "fragment",
            "code_challenge_method": "S256",
        }

    def request(
        self, path, *, route="browser", method="GET", domain=None, body=None, **headers
    ):
        thread = threading.Thread(target=self.server.handle_request, daemon=True)
        thread.start()
        conn = http.client.HTTPConnection("localhost")
        conn.sock = socket.socket(socket.AF_UNIX)
        conn.sock.settimeout(4)
        conn.sock.connect(str(self.socket))
        conn.request(
            method,
            path,
            body=body,
            headers={
                "Host": domain or self.cfg.authority("clinic"),
                "X-DOD-Authority": self.cfg.authority("clinic"),
                "X-DOD-Clinic": route,
                **headers,
            },
        )
        response = conn.getresponse()
        self.headers = response.headers
        self.body = response.read()
        conn.close()
        thread.join(timeout=4)
        return response.status

    def colleague(self):
        return Mock(
            cfg=replace(self.cfg, provider_client="client-c", desktop="another"),
            uid="456",
            binding={
                "uuid": "second",
                "staff_id": 3,
                "staff_email": "two@example.invalid",
            },
            scope=self.app.scope,
            session=None,
        )

    def routed_desks(self):
        other = self.colleague()
        other.cfg = replace(other.cfg, vmid=self.cfg.vmid + 1)
        return [
            (
                app,
                ProxmoxDesktop(
                    app.binding["staff_email"],
                    app.cfg.authority("desktop"),
                    f"100.88.1.{n}",
                    f"100.88.2.{n}",
                    app.cfg.node,
                    app.cfg.vmid,
                    str(uuid4()),
                ),
            )
            for n, app in enumerate((self.app, other), 1)
        ]

    def link_inputs(self):
        desks = self.routed_desks()
        second = desks[1][0].cfg
        site = replace(
            self.cfg,
            additional_desktops=(
                deployment.Desktop(
                    second.desktop,
                    second.vmid,
                    str(second.subnet[17]),
                    second.provider_client,
                    "Secondary group",
                ),
            ),
        )
        root = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))
        ).resolve()
        rows = []
        for app, desk in desks:
            app.site = site
            app.cfg = site.for_desk(desk)
            rows.append((app, desk, root / str(desk.vmid)))
        return site, root, rows

    def test_health_reply_identifies_site_or_specific_desktop_by_listener(self):
        site, root, rows = self.link_inputs()
        self.enterContext(patch.object(clinic, "LAB", root))
        db = self.enterContext(socket.socket(socket.AF_UNIX))
        db.bind(str(root / "mysql.sock"))
        self.app.site = replace(
            site,
            additional_desktops=(
                deployment.Application(
                    "billing",
                    site.vmid + 1,
                    str(site.subnet[17]),
                    "Reports",
                    "Reports team",
                ),
            ),
        )
        self.assertEqual(self.request("/_pilot/clinic", route="check"), 200)
        self.assertEqual(self.body, self.app.site.fingerprint().encode())
        self.assertNotEqual(self.body, self.app.cfg.fingerprint().encode())
        self.app.site = site
        signins = clinic.SignIns(row[0] for row in rows)
        for app, desk, _ in rows:
            app.cleanup_pending = False
            self.socket = root / str(desk.vmid)
            self.server = self.enterContext(
                clinic.Server(
                    self.socket, signins, desktop=app, timing=clinic.SearchTiming(root)
                )
            )
            self.assertEqual(self.request("/_pilot/clinic", route="check"), 200)
            self.assertEqual(self.body, app.cfg.fingerprint().encode())
            self.assertNotEqual(self.body, site.fingerprint().encode())
            app.cleanup_pending = True
            self.assertEqual(self.request("/_pilot/clinic", route="check"), 403)
        self.socket = root / "shared"
        self.server = self.enterContext(clinic.Server(self.socket, signins))
        self.assertEqual(self.request("/_pilot/clinic", route="check"), 403)
        self.assertEqual(self.request("/_pilot/site", route="site"), 200)
        self.assertEqual(self.body, site.fingerprint().encode())

    def test_retained_api_routes_exclude_browser_broker_and_named_apps(self):
        site, _, _ = self.link_inputs()
        body = clinic_routes.clinical_routes(site)
        self.assertEqual(body.count("bind unix//run/ingress/"), 2)
        self.assertNotIn(clinic.TOKEN, body)
        self.assertNotIn(clinic.START, body)
        self.assertNotIn("/_pilot/site", body)
        for m in site.clinicians():
            self.assertIn("/run/ingress/" + m.clinic_route() + ".sock", body)
            self.assertIn("/run/links/" + m.clinic_route() + ".sock", body)
            self.assertNotIn(m.provider_client, body)
        self.assertEqual(clinic_routes.clinical_routes(site.clinicians()[0]), "")

    def test_private_links_resolve_reordered_desktops_by_assignment(self):
        site, root, rows = self.link_inputs()
        links = clinic_routes.ClinicLinks(site, root, reversed(rows))
        ids = [d.vmid for _, d, _ in rows]
        manager = links.manager_forwards("/run/private", ids)
        controller = links.controller_forwards("/run/edge")
        self.assertEqual(manager.count("-R"), 2)
        self.assertEqual(controller.count("-L"), 4)
        self.assertEqual(controller.count("-R"), 3)
        self.assertIn(f"/run/edge/links/signin.sock:{links.shared}", controller)
        for app, desk, folder in rows:
            name = app.cfg.clinic_route() + ".sock"
            self.assertIn((app, links.api(desk), folder), links.listeners)
            self.assertIn(
                f"/run/private/{desk.vmid}.sock:{root}/tls-{desk.vmid}.sock", manager
            )
            self.assertIn(
                f"{root}/tls-{desk.vmid}.sock:/run/edge/ingress/{name}", controller
            )
            self.assertIn(f"/run/edge/links/{name}:{links.api(desk)}", controller)
        for invalid in (
            ids[:1],
            ids * 2,
            [ids[0], ids[0]],
            [ids[0], 1],
            list(map(float, ids)),
        ):
            with self.assertRaises(ValueError):
                links.manager_forwards("/run/private", invalid)
        for path in ("../run", "/r/../x", "/r:x", "/r%h", "/" + "r" * 104):
            with self.assertRaises(ValueError):
                links.controller_forwards(path)
            with self.assertRaises(ValueError):
                links.manager_forwards(path, ids)

    def test_private_links_require_the_complete_site_and_private_directory(self):
        site, root, rows = self.link_inputs()
        with self.assertRaises(ValueError):
            clinic_routes.ClinicLinks(site, root, rows[:1])
        other = replace(site, controller="another")
        rows[1][0].site = other
        with self.assertRaises(ValueError):
            clinic_routes.ClinicLinks(site, root, rows)
        rows[1][0].site = site
        root.chmod(0o750)
        with self.assertRaises(ValueError):
            clinic_routes.ClinicLinks(site, root, rows)

    def test_application_does_not_get_a_clinic_socket(self):
        site, root, rows = self.link_inputs()
        other = site.additional_desktops[0]
        office = deployment.Application(
            other.desktop, other.vmid, other.guest_ip, "Billing", other.tester_group
        )
        site = replace(site, additional_desktops=(office,))
        rows[0][0].site = site
        links = clinic_routes.ClinicLinks(site, root, rows[:1])
        self.assertEqual(set(links.machines), {site.vmid})
        self.assertEqual(len(links.listeners), 1)
        self.assertEqual(
            clinic_routes.render(site.authority("clinic"), links.plan).count(
                "bind unix//run/ingress/"
            ),
            3,
        )
        with self.assertRaises(ValueError):
            links.manager_forwards("/run/private", [site.vmid, office.vmid])
        with self.assertRaises(ValueError):
            clinic_routes.ClinicLinks(site, root, rows)

    def test_clinic_routes_use_verified_assignment_sockets(self):
        desks = self.routed_desks()
        routes = clinic_routes.routes(desks)
        authority = self.cfg.authority("clinic")
        config = clinic_routes.render(authority, routes)
        self.assertEqual(len(routes), 4)
        self.assertEqual(config.count("bind unix//run/ingress/"), 4)
        self.assertEqual(config.count("request_header -X-DOD-Clinic"), 4)
        self.assertEqual(config.count("request_header -X-DOD-Authority"), 4)
        for (app, desk), route in zip(desks, routes[2:]):
            self.assertNotIn(desk.email, config)
            self.assertNotIn(app.cfg.provider_client, config)
            name = app.cfg.clinic_route()
            self.assertEqual(route.listener, name)
            self.assertIn(f"bind unix//run/ingress/{name}.sock", config)
            self.assertIn(f"unix//run/links/{name}.sock", config)
        for invalid in (
            "clinic.invalid:65536",
            "clinic.invalid\nimport evil",
            "*.invalid",
        ):
            with self.assertRaises(ValueError):
                clinic_routes.render(invalid, routes)
        for bad in (
            routes[2],
            replace(routes[3], upstream=routes[2].upstream),
            replace(routes[3], role="browser"),
        ):
            with self.assertRaises(ValueError):
                clinic_routes.render(authority, (*routes[:3], bad))

    def test_clinic_routes_reject_an_ambiguous_desktop(self):
        (a, left), (b, right) = self.routed_desks()
        for field in ("email", "uuid", "peer", "vmid", "host"):
            bad = replace(right, **{field: getattr(left, field)})
            with self.subTest(field=field), self.assertRaises(ValueError):
                clinic_routes.routes([(a, left), (b, bad)])
        with self.assertRaises(ValueError):
            clinic_routes.routes([(a, left)])

    def test_ambiguous_identity_or_mixed_site_rejected_at_startup(self):
        for field in self.app.binding:
            other = self.colleague()
            value = self.app.binding[field]
            other.binding[field] = value.upper() if isinstance(value, str) else value
            with self.subTest(field=field), self.assertRaises(ValueError):
                clinic.SignIns([self.app, other])
        for changes in (
            {"uid": self.app.uid},
            {"scope": "openid"},
            {"cfg": replace(self.cfg, desktop="another")},
            {"cfg": replace(self.cfg, provider_client="another")},
            {"cfg": replace(self.colleague().cfg, clinic="other")},
        ):
            other = self.colleague()
            other.configure_mock(**changes)
            with self.subTest(fields=list(changes)), self.assertRaises(ValueError):
                clinic.SignIns([self.app, other])

    def test_unknown_duplicate_or_completed_cookie_never_picks_first_account(self):
        other = self.colleague()
        site = clinic.SignIns([self.app, other])
        cookie = clinic.COOKIE + "=second"
        self.app.session = {"cookie": "first"}
        other.session = {"cookie": "second"}
        self.assertIs(site.browser("other=ignore; " + cookie), other)
        for bad in ("", "wrong=second", cookie + "; " + clinic.COOKIE + "=first"):
            with self.assertRaises(ValueError):
                site.browser(bad)
        for session in (None, {"step": clinic.TOKEN}, {"cookie": "first"}):
            other.session = session
            with self.assertRaises(ValueError):
                site.browser(
                    cookie if session != self.app.session else clinic.COOKIE + "=first"
                )

    def test_callback_rechecks_its_cookie_after_waiting_on_the_desktop(self):
        self.app.session = {"cookie": "first"}
        site = self.server.signins
        original = site.lock

        def expire_during_selection(app):
            self.assertIs(app, self.app)
            app.session = {"cookie": "replacement"}
            return original(app)

        with patch.object(site, "lock", side_effect=expire_during_selection):
            self.assertEqual(
                self.request(clinic.CONSENT, Cookie=clinic.COOKIE + "=first"), 403
            )
        self.app.verify.assert_not_called()
        self.app.advance.assert_not_called()

    def test_listener_checks_binding_before_consuming_exchange(self):
        self.app.redeem.return_value = b"{}"
        valid = {
            "client_id": self.cfg.provider_client,
            "redirect_uri": self.cfg.callback(),
        }
        for body in (
            b"bad",
            urlencode({**valid, "client_id": "unknown"}).encode(),
            urlencode(
                {**valid, "redirect_uri": self.colleague().cfg.callback()}
            ).encode(),
            urlencode(valid).encode() + b"&client_id=unknown",
        ):
            result = self.request(
                clinic.TOKEN,
                method="POST",
                route="token",
                body=body,
                **{"Content-Type": clinic.FORM, "X-DOD-Lease": secrets.token_hex(32)},
            )
            self.assertEqual(result, 403)
        self.app.redeem.assert_not_called()

    def test_shared_signin_does_not_accept_an_unbounded_queue(self):
        from concurrent.futures import Future

        site = clinic.SignIns([self.app, self.colleague()])
        with (
            clinic.SignInServer(self.directory / "bounded", site) as server,
            server.executor,
        ):
            a, b = Future(), Future()
            server.pending = {a, b}
            with patch.object(server, "handle_request") as accept:
                server.poll(0)
                accept.assert_not_called()
                a.set_result(None)
                server.poll(0)
                self.assertEqual(server.pending, {b})
                server.poll(0)
                accept.assert_called_once_with()
                b.set_exception(RuntimeError("worker failed"))
                with self.assertRaisesRegex(RuntimeError, "worker failed"):
                    server.poll(0)
                accept.assert_called_once_with()

    def test_slow_token_exchange_does_not_block_a_different_clinician(self):
        other = self.colleague()
        first, second, shared, folder = (
            self.directory / name for name in ("a", "b", "shared", "other")
        )
        folder.mkdir()
        started, release, stop = (threading.Event() for _ in range(3))

        def hold(*_):
            started.set()
            if not release.wait(6):
                raise ValueError("Exchange stalled")
            return b"first"

        def serve(poll):
            while not stop.is_set():
                poll(0.025)

        def exchange(cfg):
            conn = http.client.HTTPConnection("localhost")
            try:
                conn.sock = socket.socket(socket.AF_UNIX)
                conn.sock.settimeout(5)
                conn.sock.connect(str(shared))
                conn.request(
                    "POST",
                    clinic.TOKEN,
                    body=urlencode(
                        {
                            "client_id": cfg.provider_client,
                            "redirect_uri": cfg.callback(),
                        }
                    ),
                    headers={
                        "Host": cfg.authority("clinic"),
                        "X-DOD-Authority": cfg.authority("clinic"),
                        "X-DOD-Clinic": "token",
                        "Content-Type": clinic.FORM,
                        "X-DOD-Lease": secrets.token_hex(32),
                    },
                )
                reply = conn.getresponse()
                return reply.status, reply.read()
            finally:
                conn.close()

        self.app.redeem.side_effect = hold
        other.redeem.return_value = b"second"
        with (
            clinic.listeners(
                shared, [(self.app, first, self.directory), (other, second, folder)]
            ) as poll,
            ThreadPoolExecutor(3) as pool,
        ):
            worker = pool.submit(serve, poll)
            try:
                a = pool.submit(exchange, self.cfg)
                self.assertTrue(started.wait(2))
                b = pool.submit(exchange, other.cfg)
                self.assertEqual(b.result(timeout=2), (200, b"second"))
                self.assertFalse(a.done())
                release.set()
                self.assertEqual(a.result(timeout=2), (200, b"first"))
            finally:
                release.set()
                stop.set()
                worker.result(timeout=3)
        for path in (shared, first, second):
            self.assertFalse(path.exists())

    def test_listener_layout_and_idle_sweeps(self):
        other = self.colleague()
        shared, first, second, folder = (
            self.directory / name for name in ("shared", "a", "b", "other")
        )
        folder.mkdir()
        one = self.app, first, self.directory
        two = other, second, folder
        for wrong in (
            (other, first, folder),
            (other, shared, folder),
            (other, second, self.directory),
        ):
            with self.assertRaises(ValueError), clinic.listeners(shared, [one, wrong]):
                self.fail("Overlapping routes or receipts")
        first_sweep, second_sweep = threading.Event(), threading.Event()
        self.app.sweep.side_effect = first_sweep.set
        other.sweep.side_effect = second_sweep.set
        with clinic.listeners(shared, [one, two]) as poll:
            for path in (shared, first, second):
                self.assertTrue(path.is_socket())
            poll(0)
            self.assertTrue(first_sweep.wait(2))
            self.assertTrue(second_sweep.wait(2))
        for path in (shared, first, second):
            self.assertFalse(path.exists())
        with clinic.listeners(first, [one]) as poll:
            poll(0)
            self.assertTrue(first.is_socket())
        self.assertFalse(first.exists())

    def test_slow_search_does_not_block_another_search_or_idle_revocation(self):
        other = self.colleague()
        first, second, shared, folder = (
            self.directory / name for name in ("a", "b", "shared", "other")
        )
        folder.mkdir()
        started, release, swept = (threading.Event() for _ in range(3))

        def slow(*args):
            started.set()
            if not release.wait(5):
                raise ValueError("First request stalled")
            return 200, b"first"

        def search(path):
            conn = http.client.HTTPConnection("localhost")
            try:
                conn.sock = socket.socket(socket.AF_UNIX)
                conn.sock.settimeout(3)
                conn.sock.connect(str(path))
                conn.request(
                    "GET",
                    clinic.SEARCH + "?name=labtest&_count=50",
                    headers={
                        "Host": self.cfg.authority("clinic"),
                        "X-DOD-Authority": self.cfg.authority("clinic"),
                        "X-DOD-Clinic": "api",
                        "Origin": clinic.GUEST,
                        "Authorization": "Bearer fixture",
                    },
                )
                reply = conn.getresponse()
                return reply.status, reply.read()
            finally:
                conn.close()

        self.app.read.side_effect = slow
        other.read.return_value = (200, b"second")
        other.sweep.side_effect = swept.set
        with (
            clinic.listeners(
                shared, [(self.app, first, self.directory), (other, second, folder)]
            ),
            ThreadPoolExecutor(1) as pool,
        ):
            blocked = pool.submit(search, first)
            try:
                self.assertTrue(started.wait(2))
                self.assertEqual(search(second), (200, b"second"))
                swept.clear()
                self.assertTrue(swept.wait(2))
                self.assertFalse(blocked.done())
            finally:
                release.set()
            self.assertEqual(blocked.result(timeout=2), (200, b"first"))
        for path in (self.directory, folder):
            receipt = json.loads((path / "search-timing.json").read_bytes())
            self.assertEqual(receipt["total"], 1)

    def test_failed_desktop_worker_is_reported_and_sockets_close(self):
        other = self.colleague()
        first, second, shared, folder = (
            self.directory / name for name in ("a", "b", "shared", "other")
        )
        folder.mkdir()
        other.sweep.side_effect = RuntimeError("unexpected sweep failure")
        with (
            clinic.listeners(
                shared, [(self.app, first, self.directory), (other, second, folder)]
            ) as poll,
            self.assertRaisesRegex(RuntimeError, "unexpected sweep failure"),
        ):
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                poll(0.05)
        self.assertFalse(any(path.exists() for path in (first, second, shared)))

    def test_mfa_refusal_explains_retry_and_consumes_session(self):
        self.app.advance.side_effect = lambda *args: clinic.Clinic.advance(
            self.app, *args
        )
        path = clinic.RETURN + "?code=must-not-leak&state=must-not-leak"
        headers = {"Cookie": clinic.COOKIE + "=session"}
        for content in (clinic.MODULE_MFA_DENIAL, b"must-not-leak error"):
            self.app.session = {
                "cookie": "session",
                "cookies": {},
                "step": clinic.RETURN,
                "expires": time.monotonic() + 30,
            }
            self.app.cgi.return_value = (403, "", content)
            self.assertEqual(self.request(path, **headers), 403)
            self.assertNotIn(b"must-not-leak", self.body)
            if content == clinic.MODULE_MFA_DENIAL:
                self.assertEqual(self.body, clinic.verification_page(self.cfg))
                self.assertIn(b"<h1>Sign in again</h1>", self.body)
                self.assertIn(self.cfg.plan()["bookmark"].encode(), self.body)
                self.assertNotIn(self.cfg.origin("desktop").encode(), self.body)
                self.assertIn(b"two-step verification", self.body)
                self.assertIn(b"fresh private browsing session", self.body)
                self.assertIn(b"open OpenEMR first", self.body)
                self.assertNotIn(b"<form", self.body)
                self.assertNotIn(b"<script", self.body)
                self.assertNotIn("Location", self.headers)
                self.assertIn("text/html", self.headers["Content-Type"])
                self.assertIn(
                    "form-action 'none'", self.headers["Content-Security-Policy"]
                )
                self.assertEqual(self.headers["Cache-Control"], "no-store")
                self.assertEqual(self.headers["Referrer-Policy"], "no-referrer")
                self.assertIsNone(self.app.session)
                self.assertIn("Max-Age=0", self.headers["Set-Cookie"])
            else:
                self.assertNotIn(b"two-step", self.body)
                self.assertIn("text/plain", self.headers["Content-Type"])
            self.assertEqual(self.request(path, **headers), 403)
            self.assertNotIn(b"two-step", self.body)

    def test_form_can_send_its_origin_but_rejects_null_origin(self):
        self.app.session = {"cookie": "session"}
        self.app.advance.return_value = (200, "", b"form")
        headers = {"Cookie": clinic.COOKIE + "=session"}
        self.assertEqual(self.request(clinic.CONSENT, **headers), 200)
        self.assertEqual(self.headers["Referrer-Policy"], "same-origin")
        self.app.advance.return_value = (303, clinic.GOOGLE + "auth", b"")
        headers.update({"Content-Type": clinic.FORM, "Sec-Fetch-Site": "same-origin"})
        for origin, expected in (("null", 403), (self.cfg.origin("clinic"), 303)):
            self.assertEqual(
                self.request(
                    clinic.CONFIRM,
                    method="POST",
                    Origin=origin,
                    body=b"csrf_token_form=test",
                    **headers,
                ),
                expected,
            )
        self.assertEqual(self.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(self.app.advance.call_count, 2)

    def test_wrong_host_route_and_parameter_confusion(self):
        url = clinic.START + "?" + urlencode(self.args)
        for bad in ("&state=second", "&_REWRITE_COMMAND=other", "&site=other"):
            self.assertEqual(self.request(url + bad), 403)
        for key, value in (
            ("client_id", "other"),
            ("scope", "openid offline_access"),
            ("redirect_uri", "https://other.invalid/"),
            ("code_challenge_method", "plain"),
        ):
            self.assertEqual(
                self.request(clinic.START + "?" + urlencode({**self.args, key: value})),
                403,
            )
        self.assertEqual(self.request(url, domain=self.cfg.authority("workspace")), 403)
        self.assertEqual(self.request(clinic.TOKEN), 403)
        self.assertEqual(self.request(clinic.RETURN + "?code=bad&state=bad"), 403)
        self.assertEqual(self.request(clinic.SEARCH + "?name=labtest&_count=50"), 403)
        self.app.verify.assert_not_called()
        self.app.authorize.assert_not_called()

    def test_broker_request_and_exact_cors(self):
        self.app.authorize.return_value = clinic.GOOGLE + "auth"
        self.app.session = {"cookie": "private"}
        self.assertEqual(self.request(clinic.START + "?" + urlencode(self.args)), 303)
        self.app.verify.assert_called_once_with(urlencode(self.args))
        self.app.authorize.assert_called_once_with(self.args)
        headers = {"Access-Control-Request-Method": "GET", "Origin": clinic.GUEST}
        path = clinic.SEARCH + "?name=labtest&_count=50"
        self.assertEqual(
            self.request(path, route="api", method="OPTIONS", **headers), 204
        )
        for bad in (
            {"Origin": "https://elsewhere.invalid"},
            {"Access-Control-Request-Method": "POST"},
        ):
            self.assertEqual(
                self.request(path, route="api", method="OPTIONS", **{**headers, **bad}),
                403,
            )
        self.assertEqual(
            self.request(path + "&extra=1", route="api", method="OPTIONS", **headers),
            403,
        )
        self.app.read.assert_not_called()

    def test_record_only_successful_completed_search_on_test_socket(self):
        path = clinic.SEARCH + "?name=labtest&_count=50"
        args = {
            "route": "api",
            "Origin": clinic.GUEST,
            "Authorization": "Bearer synthetic",
        }
        receipt = self.directory / "search-timing.json"
        self.assertEqual(json.loads(receipt.read_bytes())["total"], 0)
        self.app.read.return_value = (403, b"{}")
        self.assertEqual(self.request(clinic.PRIVILEGED, **args), 403)
        self.assertEqual(self.request(path, **args), 403)
        self.assertEqual(json.loads(receipt.read_bytes())["total"], 0)
        self.app.read.return_value = (200, b'{"resourceType":"Bundle","total":0}')
        start = time.time_ns()
        self.assertEqual(self.request(path, **args), 200)
        timing = json.loads(receipt.read_bytes())
        self.assertEqual(set(timing), {"run", "total", "completed_ns"})
        self.assertEqual(timing["total"], 1)
        self.assertGreaterEqual(timing["completed_ns"], start)
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
        with patch.object(self.server.search_timing, "publish", side_effect=OSError):
            self.assertEqual(self.request(path, **args), 200)
        self.assertEqual(json.loads(receipt.read_bytes()), timing)

    def test_broker_verifier_matches_original_challenge_once(self):
        app = self.app
        digest = secrets.token_hex(32)
        app.issue.side_effect = lambda *args: clinic.Clinic.issue(app, *args)
        app.fixture = {"secret": "fixture"}
        verifier = secrets.token_urlsafe(48)
        self.assertEqual(len(verifier), 64)
        self.args["code_challenge"] = challenge(verifier)
        app.cgi.return_value = (303, "google", b"")
        clinic.Clinic.authorize(app, self.args)
        app.session["step"] = clinic.SUBMIT
        app.cgi.return_value = (
            303,
            self.cfg.callback() + "#code=single&state=" + self.args["state"],
            b"",
        )
        clinic.Clinic.advance(app, clinic.SUBMIT, "", b"csrf_token_form=test&proceed=1")

        def request(value):
            return urlencode(
                {
                    "client_id": self.cfg.provider_client,
                    "client_secret": "fixture",
                    "redirect_uri": self.cfg.callback(),
                    "grant_type": "authorization_code",
                    "code": "single",
                    "code_verifier": value,
                }
            ).encode()

        app.cgi.reset_mock()
        for bad in (verifier[:-1], "a" * 64, "x" * 129, "a+" * 32):
            with self.assertRaises(ValueError):
                clinic.Clinic.redeem(app, request(bad), digest)
        with self.assertRaises(ValueError):
            clinic.Clinic.redeem(app, request(verifier), "wrong")
        app.active.assert_not_called()
        app.cgi.assert_not_called()
        response = b'{"token_type":"Bearer","access_token":"example","expires_in":3600}'
        app.cgi.return_value = (200, "", response)
        self.assertEqual(clinic.Clinic.redeem(app, request(verifier), digest), response)
        self.assertEqual(app.bearer[2], digest)
        self.assertEqual(app.active.call_count, 2)
        with self.assertRaises(ValueError):
            clinic.Clinic.redeem(app, request(verifier), digest)
        app.cgi.assert_called_once_with(clinic.TOKEN, body=request(verifier))

    def test_session_loss_while_issuing_revokes_before_returning(self):
        app = self.grant()
        app.bearer = None
        app.fixture["secret"] = "demo"
        verifier = secrets.token_urlsafe(48)
        app.session = {
            "step": clinic.TOKEN,
            "expires": time.monotonic() + 10,
            "code": "once",
            "challenge": challenge(verifier),
        }
        body = urlencode(
            {
                "client_id": self.cfg.provider_client,
                "client_secret": "demo",
                "redirect_uri": self.cfg.callback(),
                "grant_type": "authorization_code",
                "code": "once",
                "code_verifier": verifier,
            }
        ).encode()
        with (
            patch.object(app, "active", side_effect=[None, ValueError]),
            patch.object(
                app,
                "cgi",
                return_value=(
                    200,
                    "",
                    b'{"token_type":"Bearer","access_token":"example","expires_in":60}',
                ),
            ),
            patch.object(
                clinic.subprocess, "run", return_value=Mock(stdout=b"CLEARED")
            ) as run,
        ):
            with self.assertRaises(ValueError):
                app.redeem(body, "a" * 64)
            self.assertIsNone(app.bearer)
            self.assertIsNone(app.session)
            run.assert_called_once()

    def test_manager_selects_only_the_pinned_assignment_from_directory(self):
        assignments = self.directory / "assignments"
        assignments.mkdir()
        desk = ProxmoxDesktop(
            "employee@example.invalid",
            self.cfg.assigned("desktop"),
            "100.80.0.2",
            "100.80.0.1",
            self.cfg.node,
            self.cfg.vmid,
            str(uuid4()),
        )
        other = replace(
            desk,
            host="other.example.invalid",
            email="other@example.invalid",
            peer="100.80.0.3",
            vmid=desk.vmid + 1,
            uuid=str(uuid4()),
        )
        for item in (desk, other):
            (assignments / f"{item.vmid}.json").write_text(json.dumps(asdict(item)))
        fixture = {"uuid": str(uuid4()), "staffEmail": desk.email}
        row = {
            "google_id": "123",
            "client_id": self.cfg.provider_client,
            "uuid": fixture["uuid"],
        }
        (self.directory / "clinic.json").write_text(
            json.dumps(
                {"server": self.cfg.origin("clinic"), "bindings": {asset(desk): row}}
            )
        )
        request = clinic.manager_request(fixture, "active", "a" * 64)
        with (
            patch.object(manager, "CONFIG", self.directory),
            patch.object(manager.os, "uname", return_value=Mock(nodename=desk.node)),
            patch.object(policy, "subject", return_value="123") as decision,
            patch.object(manager, "verify_lease") as lease,
        ):
            for changes in (
                {"email": "unknown@example.invalid"},
                {"email": other.email},
                {"email": other.email, "action": "preflight"},
                {"uuid": str(uuid4())},
            ):
                with self.assertRaises(ValueError):
                    manager.clinician(self.cfg, request | changes)
            for uid in (None, "456"):
                decision.return_value = uid
                with self.assertRaises(ValueError):
                    manager.clinician(self.cfg, request)
            lease.assert_not_called()
            decision.return_value = "123"
            self.assertEqual(manager.clinician(self.cfg, request), "123")
            lease.assert_called_once_with(
                self.cfg, desk, asset(desk), request["digest"]
            )

    def test_manager_requires_positive_reply_from_assigned_guest(self):
        digest = "a" * 64
        with (
            patch.object(policy, "proxy_source", return_value="100.64.0.2") as route,
            patch.object(
                manager.subprocess, "check_output", return_value=b"active\n"
            ) as call,
        ):
            manager.verify_lease(self.cfg, Mock(uuid="id"), "asset", digest)
            cmd = call.call_args.args[0]
            self.assertEqual(cmd[-2], self.cfg.desktop)
            self.assertIn("StrictHostKeyChecking=yes", cmd)
            self.assertNotIn(digest, cmd[-1])
            self.assertEqual(
                json.loads(call.call_args.kwargs["input"])["digest"], digest
            )
            call.return_value = b""
            with self.assertRaises(ValueError):
                manager.verify_lease(self.cfg, Mock(uuid="id"), "asset", digest)
            with self.assertRaises(ValueError):
                manager.verify_lease(self.cfg, Mock(uuid="id"), "asset", "bad")
            self.assertEqual(call.call_count, 2)
            route.side_effect = [None, "100.64.0.2", None]
            call.return_value = b"active\n"
            # Withdrawn before SSH, then withdrawn during the round trip.
            for _ in range(2):
                with self.assertRaises(ValueError):
                    manager.verify_lease(self.cfg, Mock(uuid="id"), "asset", digest)
            self.assertEqual(call.call_count, 3)

    def test_private_exchange_requires_lease(self):
        body = urlencode(
            {"client_id": self.cfg.provider_client, "redirect_uri": self.cfg.callback()}
        ).encode()
        args = dict(
            method="POST",
            route="token",
            body=body,
            **{"Content-Type": clinic.FORM},
        )
        self.assertEqual(self.request(clinic.TOKEN, **args), 403)
        self.app.redeem.assert_not_called()
        digest = secrets.token_hex(32)
        self.app.redeem.return_value = b"{}"
        self.assertEqual(
            self.request(clinic.TOKEN, **args, **{"X-DOD-Lease": digest}), 200
        )
        self.app.redeem.assert_called_once_with(body, digest)

    def grant(self):
        (self.directory / "scopes").write_text("openid")
        with patch.object(clinic, "LAB", self.directory):
            app = clinic.Clinic(
                self.cfg,
                {},
                1,
                {
                    "staffEmail": "test@example.invalid",
                    "callback": self.cfg.callback(),
                    "uuid": "test",
                },
                "123",
            )
        app.bearer = ("Bearer test", time.monotonic() + 60, "a" * 64)
        return app

    def test_admin_queue_requires_exact_empty_result_and_unchanged_grant(self):
        self.cfg = replace(self.cfg, clinic_access=deployment.CREDENTIALING)
        app = self.grant()
        self.assertEqual(app.scope.split(), list(deployment.CREDENTIAL_SCOPES))
        self.assertNotIn("user/Patient.read", app.scope)
        query = {"state": "ready_for_review", "limit": "100"}
        body = {
            "resourceType": "Parameters",
            "parameter": [
                {"name": "filter", "valueString": "ready_for_review"},
                {"name": "scope", "valueString": "pre_review"},
                {"name": "total", "valueInteger": 0},
                {"name": "entries", "valueString": "[]"},
            ],
        }
        with patch.object(app, "check_grant") as check, patch.object(app, "cgi") as cgi:
            for path, params in [
                (clinic.SEARCH, {"name": "labtest", "_count": "50"}),
                (clinic.QUEUE, dict(query, extra="1")),
            ]:
                with self.assertRaises(ValueError):
                    app.read(path, params, "Bearer test")
            cgi.assert_not_called()
            for index, bad in (
                (3, {"valueString": "[{}]"}),
                (2, {"valueInteger": False}),
                (2, {"valueInteger": 1}),
                (0, {"valueString": "active"}),
            ):
                with (
                    patch.dict(body["parameter"][index], bad),
                    self.assertRaises(ValueError),
                ):
                    cgi.return_value = (200, "", json.dumps(body).encode())
                    app.read(clinic.QUEUE, query, "Bearer test")
            cgi.return_value = (200, "", json.dumps(body).encode())
            check.side_effect = [None, ValueError()]
            with self.assertRaises(ValueError):
                app.read(clinic.QUEUE, query, "Bearer test")

    def test_search_only_capability_denied_without_forwarding_bearer(self):
        app = self.grant()
        app.scope = "openid api:fhir user/Patient.read"
        with patch.object(app, "check_grant") as check, patch.object(app, "cgi") as cgi:
            with self.assertRaises(ValueError):
                app.read(clinic.PRIVILEGED, {}, "Bearer wrong")
            self.assertEqual(
                app.read(clinic.PRIVILEGED, {}, "Bearer test"), (403, b"{}")
            )
            check.assert_called_once()
            cgi.assert_not_called()
            app.scope += " user/LicenseVerification.read"
            cgi.return_value = (200, "", b"private")
            with self.assertRaises(ValueError):
                app.read(clinic.PRIVILEGED, {}, "Bearer test")
            cgi.return_value = (403, "", b"private")
            self.assertEqual(
                app.read(clinic.PRIVILEGED, {}, "Bearer test"), (403, b"{}")
            )

    def test_revoked_during_read_never_returns_data(self):
        app = self.grant()
        with (
            patch.object(clinic, "subject", side_effect=["123", "321"]) as check,
            patch.object(app, "registration") as local,
            patch.object(
                clinic.subprocess, "run", return_value=Mock(stdout=b"CLEARED")
            ),
            patch.object(
                app,
                "cgi",
                return_value=(200, "", b'{"resourceType":"Bundle","total":0}'),
            ) as cgi,
        ):
            with self.assertRaises(ValueError):
                app.read(clinic.SEARCH, {}, "Bearer wrong")
            cgi.assert_not_called()
            check.assert_not_called()
            self.assertIsNotNone(app.bearer)
            with self.assertRaises(ValueError):
                app.read(clinic.SEARCH, {}, "Bearer test")
            self.assertEqual(check.call_count, 2)
            local.assert_called_once()
            self.assertIsNone(app.bearer)
            self.assertFalse(app.cleanup_pending)

    def test_disabled_staff_or_unreadable_registry_blocks_even_a_healthy_lease(self):
        for failure in (ValueError, OSError):
            app = self.grant()
            with (
                self.subTest(failure=failure),
                patch.object(app, "lease") as lease,
                patch.object(app, "registration", side_effect=failure),
                patch.object(app, "cgi") as cgi,
                patch.object(
                    clinic.subprocess, "run", return_value=Mock(stdout=b"CLEARED")
                ) as clear,
            ):
                with self.assertRaises(failure):
                    app.read(clinic.SEARCH, {}, "Bearer test")
                lease.assert_called_once_with("a" * 64)
                self.assertIsNone(app.bearer)
                self.assertFalse(app.cleanup_pending)
                cgi.assert_not_called()
                clear.assert_called_once()

    def test_local_access_change_during_read_discards_the_response(self):
        app = self.grant()
        with (
            patch.object(app, "lease"),
            patch.object(app, "registration", side_effect=[None, ValueError]),
            patch.object(
                app,
                "cgi",
                return_value=(200, "", b'{"resourceType":"Bundle","total":0}'),
            ) as cgi,
            patch.object(
                clinic.subprocess, "run", return_value=Mock(stdout=b"CLEARED")
            ),
        ):
            with self.assertRaises(ValueError):
                app.read(clinic.SEARCH, {}, "Bearer test")
            cgi.assert_called_once()
            self.assertIsNone(app.bearer)

    def test_cleanup_failure_blocks_new_logins_and_retries(self):
        app = self.grant()
        with (
            patch.object(clinic, "subject", side_effect=OSError),
            patch.object(
                clinic.subprocess, "run", side_effect=[OSError, Mock(stdout=b"CLEARED")]
            ) as run,
        ):
            app.sweep()
            self.assertIsNone(app.bearer)
            self.assertTrue(app.cleanup_pending)
            with self.assertRaises(ValueError):
                app.authorize(self.args)
            app.next_check = 0
            app.sweep()
            self.assertFalse(app.cleanup_pending)
            self.assertEqual(run.call_count, 2)

    def test_expiry_preempts_next_poll(self):
        app = self.grant()
        app.next_check = time.monotonic() + 60
        app.bearer = ("Bearer test", 1, "a" * 64)
        with patch.object(
            clinic.subprocess, "run", return_value=Mock(stdout=b"CLEARED")
        ) as run:
            app.sweep()
            self.assertIsNone(app.bearer)
            run.assert_called_once()

    def test_guest_lease_binds_session_asset_and_deadline(self):
        sid = secrets.token_hex(16)
        expected = {
            "uuid": "assigned",
            "asset": "key",
            "guest": "desktop",
            "digest": clinic.hashlib.sha256(sid.encode()).hexdigest(),
        }
        lease = [sid, 125]
        table = {"a" * 64: {"role": "controller"}}
        revoked = set()
        with (
            patch("socket.gethostname", return_value="desktop"),
            patch.object(
                Path,
                "read_bytes",
                side_effect=lambda path: json.dumps(
                    lease if path.name == "lease" else table
                ).encode(),
                autospec=True,
            ),
            patch.object(
                Path,
                "read_text",
                autospec=True,
                side_effect=lambda path: (
                    "assigned" if path.name == "product_uuid" else "key"
                ),
            ),
            patch.object(
                Path,
                "exists",
                autospec=True,
                side_effect=lambda path: path.name in revoked,
            ),
            patch("time.monotonic", return_value=100),
            patch.object(
                manager.subprocess,
                "check_output",
                return_value="ActiveState=active\nInvocationID=" + sid,
            ) as show,
        ):
            self.assertTrue(manager.guest_lease(expected))
            for key in expected:
                self.assertFalse(manager.guest_lease({**expected, key: "wrong"}))
            for invalid in (99, 100, 131, float("nan")):
                lease[1] = invalid
                self.assertFalse(manager.guest_lease(expected))
            lease[1] = 115
            for marker in ("dod-revoked", "dod-maintenance", "powering-off"):
                revoked.add(marker)
                self.assertFalse(manager.guest_lease(expected))
                revoked.clear()
            show.return_value = "ActiveState=inactive\nInvocationID=" + sid
            self.assertFalse(manager.guest_lease(expected))

    def test_only_the_clinic_google_client(self):
        path = self.directory / "web"
        data = {
            "client_id": "123-client.apps.googleusercontent.com",
            "client_secret": "demo",
            "auth_uri": clinic.GOOGLE + "auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [self.cfg.plan()["google"]["clinic"]],
        }
        path.write_text(json.dumps({"web": data}))
        path.chmod(0o600)
        self.assertEqual(clinic.credentials(self.cfg, path), data)
        for bad in (
            {"redirect_uris": [self.cfg.plan()["google"]["netbird"]]},
            {"javascript_origins": ["https://elsewhere.invalid"]},
            {"token_uri": "https://elsewhere.invalid/token"},
        ):
            path.write_text(json.dumps({"web": data | bad}))
            with self.assertRaises(ValueError):
                clinic.credentials(self.cfg, path)
