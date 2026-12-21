"""Interactive Google code flow against an empty loopback OpenEMR lab only."""

import json
import os
import re
import secrets
import ssl
import stat
import subprocess
import time
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.parse import parse_qs, urlsplit

import assigned
from check import Browser, Desk, Handoff, asset, callback, client, db, fixture

ASSIGNED = Path("assigned-desktop").is_file()
PORT = 18449  # The original, stand-alone Flutter regression fixture.
if ASSIGNED:
    origin = json.loads(Path("assigned-desktop").read_bytes())["clinic"]
    PORT = urlsplit(origin).port
    if not PORT or origin != f"https://localhost:{PORT}":
        raise ValueError("Expected loopback clinic")
HOST = f"localhost:{PORT}"
ORIGIN = "https://" + HOST
BASE = "/oauth2/default/"
RETURN = BASE + "workspace-return"
CONFIRM = BASE + "workspace-confirm"
CONSENT = BASE + "scope-authorize-confirm"
POST = BASE + "device/code"
COOKIE = "__Host-dod-lab"
HERE = Path(__file__).resolve().parent
FLUTTER = Path("flutter-guest").is_file()
GUEST_ORIGIN = "http://127.0.0.1:8765"
START = "/start/" + secrets.token_urlsafe(32)


def one(params, key):
    (value,) = params[key]
    if not value:
        raise ValueError
    return value


def load_client(path):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_size > 16384
    ):
        raise ValueError("Expected private Google web JSON")
    web = json.loads(path.read_bytes())["web"]
    local = ORIGIN + RETURN
    allowed = [[local]]
    if ASSIGNED:
        extra = json.loads(Path("assigned-desktop").read_bytes())["google_return"]
        allowed.extend(([local, extra], [extra, local]))
    if (
        web["redirect_uris"] not in allowed
        or web.get("javascript_origins")
        or not re.fullmatch(
            r"[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com", web["client_id"]
        )
        or not web["client_secret"]
        or web["token_uri"] != "https://oauth2.googleapis.com/token"
        or web["auth_uri"] != "https://accounts.google.com/o/oauth2/auth"
    ):
        raise ValueError(
            "Expected the local clinic callback and optionally its exact private demo callback"
        )
    return {k: web[k] for k in ("client_id", "client_secret")}


def identify(data):
    proc = subprocess.run(
        [
            "php",
            "-d",
            "display_errors=0",
            "-d",
            "zend.exception_ignore_args=1",
            str(HERE / "identify.php"),
        ],
        input=json.dumps(dict(data, redirect_uri=ORIGIN + RETURN)).encode(),
        check=False,
        capture_output=True,
        timeout=30,
    )
    if proc.returncode:
        raise ValueError("Google identity check failed")
    return json.loads(proc.stdout)


class Session:
    def __init__(self, web, email):
        self.credentials = web
        self.email = email
        self.cookie = secrets.token_urlsafe(32)
        self.deadline = time.monotonic() + 300
        self.initial = dict(
            web,
            email=email,
            start=int(time.time()),
            state=secrets.token_hex(32),
            nonce=secrets.token_hex(32),
        )
        self.stage = "identify"
        self.browser = None

    def begin(self):
        self.deadline = time.monotonic() + 300
        self.initial["start"] = int(time.time())
        request = identify(self.initial)
        self.initial["verifier"] = request["verifier"]
        return request["url"]

    def request(self, path, query=None, data=None):
        return self.browser.send(
            path,
            query=query,
            data=data,
            extra={
                "SERVER_NAME": "localhost",
                "SERVER_PORT": str(PORT),
                "HTTP_HOST": HOST,
                "OPENEMR_DESKTOP_GOOGLE_CLIENT_ID": self.credentials["client_id"],
                "OPENEMR_DESKTOP_GOOGLE_SECRET": self.credentials["client_secret"],
            },
        )

    def authorize(self, params):
        assert secrets.compare_digest(self.initial["state"], one(params, "state"))
        result = identify(dict(self.initial, code=one(params, "code")))
        self.initial.clear()
        print(
            "Expected identity verified.",
            result["decision"],
            flush=True,
        )
        self.subject = result["google_id"]
        self.browser = Browser(
            "google_only", email=self.email, google_id=self.subject, hd=result["hd"]
        )
        self.desk = Desk()
        row = {
            "google_id": self.subject,
            "client_id": client,
            "secret": fixture["secret"],
            "uuid": fixture["uuid"],
        }
        self.broker = Handoff(
            {"server": ORIGIN, "bindings": {asset(self.desk): row}},
            {
                "provider": {
                    "role": "user",
                    "scopes": self.browser.args["scope"].split(),
                }
            },
        )
        self.broker.context = ssl.create_default_context(cafile="loop.crt")
        rc, url, headers = self.broker.handle(
            self.desk, self.subject, {"PATH_INFO": "/signin"}
        )
        assert rc == "200 OK" and url.startswith(
            (ORIGIN + BASE + "workspace-authorize?").encode()
        )
        self.broker_cookie = headers[0][1].split(";")[0]
        args = parse_qs(urlsplit(url.decode()).query)
        return self.silent({k: one(args, k) for k in args})

    def silent(self, params):
        status, location, _ = self.request("workspace-authorize", params)
        assert status == 303
        google = parse_qs(urlsplit(location).query)
        assert one(google, "client_id") == self.credentials["client_id"]
        assert (
            one(google, "prompt") == "none"
            and one(google, "redirect_uri") == ORIGIN + RETURN
        )
        self.stage = "silent"
        self.deadline = time.monotonic() + 180
        return location

    def finish(self, form):
        status, location, _ = self.request("device/code", data=form)
        assert status == 303 and location.startswith(callback + "#")
        args = parse_qs(urlsplit(location).fragment)
        if "error" in args:
            assert args["error"] == ["access_denied"] and "code" not in args
            return False
        session = secrets.token_hex(16)
        for path in ("/complete", "/bind"):
            rc, _, _ = self.broker.handle(
                self.desk,
                self.subject,
                {
                    "PATH_INFO": path,
                    "HTTP_COOKIE": self.broker_cookie,
                    "HTTP_X_DOD_SESSION": session,
                    "dod.response": args,
                },
            )
            assert rc == "204 No Content"
        if FLUTTER:
            from guest_driver import run_guest

            self.reads = {}
            try:
                run_guest(session, lambda: self.redeem(session))
            finally:
                self.bearer = None
            assert self.reads == {
                "fhir/Patient": 200,
                "fhir/LicenseVerification/access": 403,
            }, "Expected the Flutter search and administrative denial"
            assert (
                db(
                    f"SELECT COUNT(*) FROM api_log WHERE user_id=1 AND client_id='{client}' "
                    "AND method='GET' AND request_url LIKE '%/fhir/Patient?%name=labtest%'"
                )
                == "1"
            ), "Expected exactly one audited search from the Flutter app"
            print(
                "PASS Flutter claimed one grant with",
                len(self.broker.scopes),
                "provider scopes",
                flush=True,
            )
            print(
                "PASS audited Flutter search, empty result and denied administrative access",
                flush=True,
            )
        else:
            self.redeem(session)
        return True

    def redeem(self, session):
        env = {
            "PATH_INFO": "/guest-handoff",
            "HTTP_X_DOD_SESSION": session,
            "HTTP_X_DOD_SERVER": ORIGIN,
            "HTTP_X_DOD_CLIENT": client,
        }
        rc, body, _ = self.broker.handle(self.desk, self.subject, env)
        assert rc == "200 OK" and json.loads(body)["access_token"]
        assert self.broker.handle(self.desk, self.subject, env)[0] == "425 Too Early"
        # Always exercise the anonymous denial and clinician audit before delivery.
        local = {
            "SERVER_NAME": "localhost",
            "SERVER_PORT": str(PORT),
            "HTTP_HOST": HOST,
        }
        assert Browser().send("fhir/Patient", query={"_count": 1}, extra=local)[0] in (
            401,
            403,
        )
        local["HTTP_AUTHORIZATION"] = "Bearer " + json.loads(body)["access_token"]
        status, _, bundle = Browser().send(
            "fhir/Patient", query={"_count": 1}, extra=local
        )
        assert status == 200 and json.loads(bundle)["total"] == 0
        assert (
            db(
                f"SELECT COUNT(*) FROM api_log WHERE user_id=1 AND client_id='{client}' AND method='GET' AND request_url LIKE '%/fhir/Patient?%'"
            )
            == "1"
        )
        print(
            "PASS authenticated empty FHIR result, denied anonymous read and verified user audit",
            flush=True,
        )
        assert (
            db(
                f"SELECT COUNT(*) FROM oauth_trusted_user WHERE client_id='{client}' AND persist_login=0"
            )
            == "1"
        )
        print(
            "PASS OpenEMR consent, one broker PKCE exchange, no refresh or replay",
            flush=True,
        )
        if FLUTTER:
            self.bearer = "Bearer " + json.loads(body)["access_token"]
        return body


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, text="", location=None, cookie=None, html=False):
        body = text if isinstance(text, bytes) else text.encode()
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Referrer-Policy",
            "same-origin"
            if html and urlsplit(self.path).path in (CONSENT, RETURN)
            else "no-referrer",
        )
        self.send_header(
            "Content-Type", ("text/html" if html else "text/plain") + "; charset=utf-8"
        )
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
            + (" " + callback if ASSIGNED else "")
            + (
                " https://accounts.google.com"
                if html and urlsplit(self.path).path == RETURN
                else ""
            ),
        )
        self.send_header("Content-Length", str(len(body)))
        if location:
            self.send_header("Location", location)
        if cookie:
            self.send_header(
                "Set-Cookie",
                f"{COOKIE}={cookie}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=900",
            )
        self.end_headers()
        self.wfile.write(body)

    def google(self, url, cookie=None):
        assert url.startswith("https://accounts.google.com/o/oauth2/")
        self.reply(303, location=url, cookie=cookie)

    def do_OPTIONS(self):
        self.dispatch(False)

    def api(self, url):
        s = self.server.session
        if (
            not s
            or not getattr(s, "bearer", None)
            or self.headers.get_all("Origin") != [GUEST_ORIGIN]
            or self.command not in ("GET", "OPTIONS")
        ):
            return self.reply(403)
        path = url.path[len("/apis/default/") :]
        queries = {
            "fhir/Patient": {"name": ["labtest"], "_count": ["50"]},
            "fhir/LicenseVerification/access": {},
        }
        if (
            path not in queries
            or parse_qs(url.query, keep_blank_values=True, max_num_fields=3)
            != queries[path]
        ):
            return self.reply(403)
        status, body = 204, b""
        if self.command == "OPTIONS":
            if self.headers.get_all("Access-Control-Request-Method") != ["GET"]:
                return self.reply(403)
        else:
            auth = self.headers.get_all("Authorization") or []
            if len(auth) != 1 or not secrets.compare_digest(auth[0], s.bearer):
                return self.reply(403)
            params = queries[path]
            status, _, body = Browser().send(
                path,
                query={k: one(params, k) for k in params},
                extra={
                    "SERVER_NAME": "localhost",
                    "SERVER_PORT": str(PORT),
                    "HTTP_HOST": HOST,
                    "HTTP_AUTHORIZATION": auth[0],
                },
            )
            print("OpenEMR", path, status, flush=True)
            if path == "fhir/Patient":
                data = json.loads(body)
                assert (
                    status == 200
                    and data["resourceType"] == "Bundle"
                    and data["total"] == 0
                )
            else:
                assert status == 403
                body = b"{}"
            s.reads[path] = status
            if ASSIGNED and assigned.audit(s):
                self.server.success = True
                print(
                    "PASS clinician audit, empty Flutter search and admin denial",
                    flush=True,
                )
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", GUEST_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET")
        self.send_header(
            "Access-Control-Allow-Headers", "authorization, content-type, accept"
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

    def dispatch(self, post):
        if self.headers.get_all("Host") != [HOST] or len(self.path) > 8192:
            return self.reply(403)
        url = urlsplit(self.path)
        path = url.path
        if FLUTTER and path.startswith("/apis/default/"):
            try:
                return self.api(url)
            except (ValueError, AssertionError, OSError):
                return self.reply(403)
        if self.command == "OPTIONS":
            return self.reply(403)
        if ASSIGNED and path in (START, "/begin", "/result"):
            return self.reply(404)
        if path not in (
            assigned.AUTHORIZE if ASSIGNED else START,
            CONFIRM,
            RETURN,
            CONSENT,
            POST,
            BASE + "token",
            "/begin",
            "/result",
        ):
            return self.reply(404)
        try:
            form = {}
            if post:
                length = int(self.headers["Content-Length"])
                if (
                    not 0
                    < length
                    <= (65536 if FLUTTER and self.path == POST else 24576)
                    or self.headers.get_content_type()
                    != "application/x-www-form-urlencoded"
                ):
                    return self.reply(400)
                data = self.rfile.read(length).decode()
                # A resource can produce several checked actions for a single scope.
                limit = 1000 if FLUTTER and self.path == POST else 64
                if data.count("&") >= limit:
                    return self.reply(400)
                form = parse_qs(data, keep_blank_values=True, max_num_fields=limit)
            if post and self.path == BASE + "token":
                if (
                    not secrets.compare_digest(
                        one(form, "client_secret"), fixture["secret"]
                    )
                    or one(form, "client_id") != client
                ):
                    return self.reply(403)
                if ASSIGNED:
                    s = self.server.session
                    if not s or s.stage != "approved":
                        return self.reply(403)
                    s.stage = "redeeming"
                status, _, response = Browser().send(
                    "token",
                    data=form,
                    extra={
                        "SERVER_NAME": "localhost",
                        "SERVER_PORT": str(PORT),
                        "HTTP_HOST": HOST,
                    },
                )
                if ASSIGNED:
                    result = json.loads(response)
                    assert status == 200 and "refresh_token" not in result
                    s.bearer = "Bearer " + result["access_token"]
                    s.stage = "redeemed"
                    print(
                        "PASS external broker redeemed OpenEMR code without refresh access",
                        flush=True,
                    )
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)
                return
            with self.server.lock:
                self.flow(post, url, form)
        except Exception as exc:  # noqa: BLE001 - redact all callback details
            print(
                "Stopped at",
                path if path != START else "start",
                type(exc).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-4:]
                ],
                flush=True,
            )
            self.reply(
                403,
                "The OpenEMR test could not finish. Reopen the workspace bookmark."
                if ASSIGNED
                else "The OpenEMR test could not finish. Close this tab.",
            )
            if not ASSIGNED:
                self.server.done.set()

    def flow(self, post, url, form):
        s = self.server.session
        if ASSIGNED and not post and url.path == assigned.AUTHORIZE:
            if (
                s
                and s.stage
                not in ("silent", "confirmation", "interactive", "consent", "done")
                and not (s.stage == "approved" and time.monotonic() >= s.deadline)
            ):
                return self.reply(403)
            s = Session(self.server.web, self.server.email)
            args = assigned.start(s, url.query)
            location = s.silent(args)
            self.server.session = s
            print("PASS received assigned desktop authorization request", flush=True)
            return self.google(location, cookie=s.cookie)
        if not post and self.path == START and not s:
            s = Session(self.server.web, self.server.email)
            self.server.session = s
            return self.reply(
                200,
                "<h1>OpenEMR sign-in test</h1><p>This temporary clinic has no patients. Sign in with Google and complete MFA.</p>"
                + (
                    "<p>OpenEMR will ask for the full Flutter provider permissions, including write permissions in this empty clinic. The lab will only read the staff access check and search the empty patient list in the Debian test desktop. Allow about 20 seconds after approval.</p>"
                    if FLUTTER
                    else "<p>Review the OpenEMR permissions to read the empty patient list.</p>"
                )
                + "<a href='/begin'>Continue with Google</a>",
                cookie=s.cookie,
                html=True,
            )
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        if (
            not s
            or COOKIE not in cookie
            or not secrets.compare_digest(cookie[COOKIE].value, s.cookie)
            or ("verifier" in s.initial or s.stage != "identify")
            and time.monotonic() >= s.deadline
        ):
            return self.reply(403, "No active test.")
        if (
            not post
            and not ASSIGNED
            and self.path == "/begin"
            and s.stage == "identify"
            and "verifier" not in s.initial
        ):
            return self.google(s.begin())
        if post and self.path == CONFIRM and s.stage == "confirmation":
            if (
                self.headers.get_all("Origin") != [ORIGIN]
                or self.headers.get_all("Sec-Fetch-Site") != ["same-origin"]
                or set(form) != {"csrf_token_form"}
            ):
                return self.reply(403)
            status, location, _ = s.request(
                "workspace-confirm",
                data={"csrf_token_form": one(form, "csrf_token_form")},
            )
            if status != 303:
                s.stage = "done"
                return self.reply(
                    403, "Confirmation expired. Reopen the workspace bookmark."
                )
            s.stage = "interactive"
            return self.google(location)
        if not post and url.path == RETURN:
            params = parse_qs(url.query, keep_blank_values=True, max_num_fields=24)
            if s.stage == "identify" and not ASSIGNED:
                if "error" in params:
                    assert secrets.compare_digest(
                        s.initial["state"], one(params, "state")
                    )
                    s.stage = "done"
                    self.reply(403, "Google sign-in did not complete.")
                    self.server.done.set()
                    return
                return self.google(s.authorize(params))
            if s.stage in ("silent", "interactive"):
                s.stage = "checking"
                # Only the OpenEMR module interprets the Google response and
                # decides if another browser interaction is permitted.
                status, location, body = s.request(
                    "workspace-return",
                    {
                        k: one(params, k)
                        for k in ("state", "code", "error")
                        if k in params
                    },
                )
                if status == 200:
                    assert (
                        not location
                        and b"workspace-confirm" in body
                        and b"csrf_token_form" in body
                    )
                    s.stage = "confirmation"
                    return self.reply(200, body, html=True)
                if status == 403:
                    stale = b"Recent Google multi-factor" in body
                    print("OpenEMR refused. Fresh MFA required:", stale, flush=True)
                    s.stage = "done"
                    self.reply(403, body)
                    if not ASSIGNED:
                        self.server.done.set()
                    return
                assert status == 303 and location == ORIGIN + CONSENT
                s.stage = "consent"
                print(
                    "PASS OpenEMR verified Google callback and accepted recent MFA",
                    flush=True,
                )
                return self.reply(303, location=CONSENT)
        if s.stage == "consent" and self.path == CONSENT and not post:
            status, _, body = s.request("scope-authorize-confirm")
            assert status == 200 and b"csrf_token_form" in body
            return self.reply(200, body, html=True)
        if (
            self.path == POST
            and post
            and self.headers.get_all("Origin") == [ORIGIN]
            and self.headers.get_all("Sec-Fetch-Site") == ["same-origin"]
        ):
            if s.stage == "consent":
                if ASSIGNED:
                    return self.reply(303, location=assigned.consent(s, form))
                s.stage = "checking-desktop"
                print("Consent form fields", sum(map(len, form.values())), flush=True)
                self.server.worker = Thread(target=self.server.complete, args=(form,))
                self.server.worker.start()
            if s.stage in ("checking-desktop", "done"):
                return self.reply(303, location="/result")
        if not post and self.path == "/result":
            if s.stage == "checking-desktop":
                return self.reply(
                    200,
                    '<meta http-equiv="refresh" content="2"><h1>Checking the OpenEMR session</h1><p>This page updates automatically. Leave this tab open.</p>',
                    html=True,
                )
            if s.stage == "done":
                self.reply(self.server.result_code, self.server.message)
                self.server.done.set()
                return
        self.reply(403)


class Server(ThreadingHTTPServer):
    session = None
    success = False
    worker = None
    finished = None

    def __init__(self, *args):
        super().__init__(*args)
        self.lock = Lock()
        self.done = Event()

    def complete(self, form):
        try:
            success = self.session.finish(form)
            code = 200
            message = "OpenEMR consent cancelled."
            if success:
                message = (
                    "Test complete. Flutter opened the provider desktop, searched the empty clinic and was denied administrator access. You can close this tab."
                    if FLUTTER
                    else "OpenEMR test complete. One access token was issued for the empty clinic."
                )
        except Exception as exc:  # noqa: BLE001 - never output authorization data
            success, code = False, 403
            message = "The OpenEMR test could not finish. Close this tab."
            print(
                "Consent test stopped",
                type(exc).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-4:]
                ],
                flush=True,
            )
        with self.lock:
            self.success, self.result_code, self.message = success, code, message
            self.session.stage = "done"
            self.finished = time.monotonic()

    def handle_error(self, *args):
        pass


def run():
    email = os.environ["DOD_LAB_EMAIL"]
    assert re.fullmatch(r"[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+", email)
    if ASSIGNED:
        assert fixture["staffEmail"] == email
        assert (
            db(
                "SELECT google_signin_email FROM users WHERE id=1 AND username='labclinician'"
            )
            == email
        )
        assert (
            db(
                "SELECT COUNT(*) FROM users WHERE active=1 AND google_signin_email IS NOT NULL AND google_signin_email<>''"
            )
            == "1"
        )
        assert (
            db(f"SELECT redirect_uri FROM oauth_clients WHERE client_id='{client}'")
            == callback
        )
    web = load_client(Path(os.environ["DOD_LAB_GOOGLE_WEB"]))
    assert db("SELECT COUNT(*) FROM patient_data") == "0"
    assert db("SELECT COUNT(*) FROM login_mfa_registrations") == "0"
    assert (
        db(
            "SELECT g.name FROM gacl_aro_groups g JOIN gacl_groups_aro_map m ON m.group_id=g.id JOIN gacl_aro a ON a.id=m.aro_id WHERE a.value='labclinician'"
        )
        == "Clinicians"
    )
    project = web["client_id"].split("-")[0]
    db(
        f"UPDATE globals SET gl_value='{project}-main.apps.googleusercontent.com' WHERE gl_name='google_signin_client_id'"
    )
    with Server(("127.0.0.1", PORT), Handler) as server:
        server.web = web
        server.email = email
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain("loop.crt", "loop.key")
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.timeout = 1
        end = time.monotonic() + (3600 if ASSIGNED else 900)
        if ASSIGNED:
            print("Waiting for assigned workspace in", Path.cwd(), flush=True)
        else:
            print(ORIGIN + START, flush=True)
        while not server.done.is_set():
            now = time.monotonic()
            if ASSIGNED and server.success and Path("finish").exists():
                break
            if server.finished is not None and now - server.finished > 20:
                break
            if now >= end and not (server.worker and server.worker.is_alive()):
                break
            server.handle_request()
        if not server.success:
            raise SystemExit("No completed OpenEMR grant")


if __name__ == "__main__":
    run()
