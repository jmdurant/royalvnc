"""One disposable stock clinic, two isolated clients and overlapping desktop leases."""

import hashlib
import http.client
import json
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import check as lab

from broker.handoff import Handoff
from maintenance.identity import asset
from pilot import clinic, manager


def refused(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("Cross-assignment operation accepted")


def together(a, b, action):
    with ThreadPoolExecutor(2) as pool:
        left, right = (pool.submit(action, user) for user in (a, b))
        return left.result(), right.result()


SHARED = lab.lab / "signin.sock"
HOST = "clinic.invalid"
SEARCH = clinic.SEARCH + "?name=labtest&_count=50"


class LocalHTTP(http.client.HTTPConnection):
    """Replace only the reverse proxy's TLS hop with a private Unix socket."""

    def __init__(
        self, host, port=None, *, timeout=15, context=None, role="token", address=SHARED
    ):
        assert host == HOST and port in (None, 443)
        super().__init__(host, timeout=timeout)
        self.role = role
        self.address = str(address)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.address)

    def request(self, method, path, body=None, headers=None):
        if self.role == "token":
            assert method == "POST" and path == lab.prefix + clinic.TOKEN
            path = clinic.TOKEN
        super().request(
            method,
            path,
            body,
            {
                **(headers or {}),
                "X-DOD-Authority": HOST,
                "X-DOD-Clinic": self.role,
            },
        )


def request(path, *, headers=None, body=None, role="browser", address=SHARED):
    conn = LocalHTTP(HOST, role=role, address=address)
    try:
        conn.request("POST" if body is not None else "GET", path, body, headers)
        resp = conn.getresponse()
        return resp.status, resp.headers, resp.read()
    finally:
        conn.close()


@contextmanager
def gateway(employees):
    assignments = [(e.adapter, e.address, e.folder) for e in employees]
    stop = threading.Event()

    def run(poll):
        while not stop.is_set():
            poll(0.05)

    def subject(cfg, fixture, action, digest=None):
        (e,) = (e for e in employees if e.adapter.cfg is cfg)
        clinic.require(e.active and fixture is e.record)
        if action == "claim":
            manager.claim(e.key, digest, time.clock_gettime(time.CLOCK_BOOTTIME))
        elif action == "active":
            clinic.require(digest == e.digest)
        else:
            clinic.require(action == "check" and digest is None)
        return e.subject

    with (
        patch.object(clinic, "subject", subject),
        clinic.listeners(SHARED, assignments) as poll,
        ThreadPoolExecutor(1) as pool,
    ):
        thread = pool.submit(run, poll)
        try:
            yield
        finally:
            stop.set()
            thread.result(timeout=20)


class Employee:
    def __init__(self, record, number):
        self.record = record
        self.client = record["client"]
        self.desk = lab.Desk(urlsplit(record["callback"]).netloc)
        self.key = asset(self.desk)
        self.subject = str(123456789 + number)
        self.binding = {
            "email": "employee" + str(number) + "@example.invalid",
            "hd": "example.invalid",
            "staff_email": record["staffEmail"],
            "staff_id": record["staff_id"],
            "uuid": record["uuid"],
            "callback": record["callback"],
            "google_id": self.subject,
            "google_mfa": "google_only",
        }
        self.session = secrets.token_hex(16)
        self.digest = hashlib.sha256(self.session.encode()).hexdigest()
        self.active = True

    def attach(self, clients, broker):
        self.broker = broker
        self.b = lab.ClinicBrowser("google_only", employee=self.record, clients=clients)
        self.adapter = self.b.adapter
        self.adapter.cfg.authority = lambda role: HOST
        self.adapter.cfg.assignment = "https"
        # Keep the real lease and registration checks. Only the manager's
        # remote Directory and guest state are supplied by the test.
        del self.adapter.lease
        self.folder = lab.lab / ("timing-" + self.session[:8])
        self.folder.mkdir(mode=0o700)
        self.address = self.folder / "api"
        self.clinic_cookie = ""
        self.b.send = self.browser
        self.claim = {
            "PATH_INFO": "/guest-handoff",
            "HTTP_X_DOD_SESSION": self.session,
            "HTTP_X_DOD_CLIENT": self.client,
            "HTTP_X_DOD_SERVER": broker.server,
        }

    def browser(self, path, query=None, data=None, extra=None):
        self.b.extra = extra
        target = clinic.OAUTH + path
        headers = {}
        if query:
            target += "?" + urlencode(query)
        if self.clinic_cookie:
            headers["Cookie"] = self.clinic_cookie
        body = None
        if data is not None:
            body = urlencode(data, doseq=True).encode()
            headers.update(
                {
                    "Content-Type": clinic.FORM,
                    "Origin": self.adapter.cfg.origin("clinic"),
                    "Sec-Fetch-Site": "same-origin",
                }
            )
        status, reply, content = request(target, headers=headers, body=body)
        if "Set-Cookie" in reply:
            assert "Secure; HttpOnly; SameSite=Lax" in reply["Set-Cookie"]
            self.clinic_cookie = reply["Set-Cookie"].split(";")[0]
        if path == "scope-authorize-confirm":
            assert reply["Content-Security-Policy"].endswith(
                " " + self.record["callback"]
            )
        return status, reply.get("Location", ""), content

    def handle(self, env):
        return self.broker.handle(self.desk, self.subject, env)

    def begin(self):
        rc, url, headers = self.handle({"PATH_INFO": "/signin"})
        assert rc == "200 OK"
        raw = urlsplit(url.decode()).query
        self.b.args = dict(parse_qsl(raw))
        self.cookie = headers[0][1].split(";")[0]
        self.values = lab.consent(self.b, recent=True)
        assert not (lab.lab / (self.key + ".signin")).exists()

    def consent(self):
        status, url, _ = self.b.send("device/code", data={**self.values, "proceed": 1})
        assert status == 303 and url.startswith(self.record["callback"] + "#")
        self.response = parse_qs(urlsplit(url).fragment)
        assert (
            self.response["state"] == [self.b.args["state"]] and self.response["code"]
        )

    def complete(self):
        assert (
            self.handle(
                {
                    "PATH_INFO": "/complete",
                    "HTTP_COOKIE": self.cookie,
                    "dod.response": self.response,
                }
            )[0]
            == "204 No Content"
        )
        assert (
            self.handle(
                {
                    "PATH_INFO": "/bind",
                    "HTTP_COOKIE": self.cookie,
                    "HTTP_X_DOD_SESSION": self.session,
                }
            )[0]
            == "204 No Content"
        )

    def redeem(self):
        status, data, _ = self.handle(self.claim)
        assert status == "200 OK"
        granted = json.loads(data)
        assert granted["client_id"] == self.client and "refresh_token" not in granted
        self.auth = "Bearer " + granted["access_token"]
        assert self.handle(self.claim)[0] == "425 Too Early"

    def api(self, bearer=None, address=None):
        return request(
            SEARCH,
            role="api",
            address=address or self.address,
            headers={"Origin": clinic.GUEST, "Authorization": bearer or self.auth},
        )

    def search(self):
        status, _, body = self.api()
        assert status == 200 and json.loads(body)["total"] == 0

    def timing(self):
        return json.loads((self.folder / "search-timing.json").read_bytes())

    def timed_search(self):
        start = time.time_ns()
        self.search()
        # The handler publishes immediately after writing the response.
        deadline = time.monotonic() + 2
        while self.timing()["total"] == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        timing = self.timing()
        assert (
            timing["total"] == 1 and start <= timing["completed_ns"] <= time.time_ns()
        )
        return timing["run"]

    def native_status(self):
        return lab.Browser().send(
            "fhir/Patient",
            query={"name": "labtest", "_count": "50"},
            extra={"HTTP_AUTHORIZATION": self.auth},
        )[0]

    def tokens(self):
        return tuple(
            int(
                lab.db(
                    f"SELECT COUNT(*) FROM {table} WHERE client_id='{self.client}' AND revoked=0"
                )
            )
            for table in ("api_token", "api_refresh_token")
        )

    def revoke(self):
        self.active = False
        wait_for_cleanup(self)
        assert self.tokens() == (0, 0) and self.native_status() in (401, 403)


def wait_for_cleanup(e):
    deadline = time.monotonic() + 10
    while (
        e.adapter.bearer or e.adapter.cleanup_pending
    ) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not e.adapter.cleanup_pending and e.adapter.bearer is None


def run():
    assert Path("pair-lab").is_file() and not Path("retained-clinic").exists()
    records = json.loads(Path("pair.json").read_bytes())
    assert set(records) == {"workspace-test", "workspace-secondary"}
    a, b = (Employee(row, n) for n, row in enumerate(records.values()))
    clients = {e.client: e.binding for e in (a, b)}
    broker = Handoff(
        {
            "server": "https://clinic.invalid" + lab.prefix,
            "bindings": {
                e.key: {
                    "google_id": e.subject,
                    "uuid": e.record["uuid"],
                    "client_id": e.client,
                    "secret": e.record["secret"],
                }
                for e in (a, b)
            },
        },
        {"provider": {"role": "user", "scopes": Path("scopes").read_text().split()}},
        receipts=lab.lab,
    )
    for e in (a, b):
        e.attach(clients, broker)
    # A wrong client, staff mapping or extra role must fail only its own
    # registration check. Roll each change back before authorizing anyone.
    for change, restore in (
        (
            "UPDATE oauth_clients SET is_enabled=0 WHERE client_id='workspace-test'",
            "UPDATE oauth_clients SET is_enabled=1 WHERE client_id='workspace-test'",
        ),
        (
            "UPDATE users SET google_signin_email='other@alias.invalid' WHERE username='labfirst'",
            "UPDATE users SET google_signin_email='first@alias.invalid' WHERE username='labfirst'",
        ),
        (
            "UPDATE users SET authorized=0 WHERE username='labfirst'",
            "UPDATE users SET authorized=1 WHERE username='labfirst'",
        ),
        (
            (
                "INSERT INTO gacl_groups_aro_map(group_id,aro_id) SELECT g.id,a.id FROM gacl_aro_groups g "
                "JOIN gacl_aro a ON a.value='labfirst' AND a.section_value='users' WHERE g.name='Administrators'"
            ),
            (
                "DELETE m FROM gacl_groups_aro_map m JOIN gacl_aro_groups g ON m.group_id=g.id "
                "JOIN gacl_aro a ON m.aro_id=a.id WHERE a.value='labfirst' AND g.name='Administrators'"
            ),
        ),
    ):
        lab.db(change)
        refused(a.adapter.registration)
        b.adapter.registration()
        lab.db(restore)
        a.adapter.registration()
    print(
        "PASS disabled client, changed mapping, lost authorization and additional role denied",
        flush=True,
    )
    # Stock OpenEMR creates its site keys on the first OAuth request.
    # Commission once, as on the retained clinic, before simultaneous visits.
    warmup = lab.Browser(clients=clients)
    assert warmup.send("workspace-authorize", warmup.args)[0] == 303
    assert (lab.root / "sites/default/documents/certificates/oapublic.key").is_file()
    with gateway((a, b)):
        exercise(a, b, broker)


def exercise(a, b, broker):
    together(a, b, Employee.begin)
    assert a.clinic_cookie != b.clinic_cookie
    assert (
        request(
            clinic.CONSENT, headers={"Cookie": a.clinic_cookie + "; " + b.clinic_cookie}
        )[0]
        == 403
    )
    old_cookie = a.clinic_cookie
    assert a.b.cookies["authserverOpenEMR"] != b.b.cookies["authserverOpenEMR"]
    assert a.b.args["state"] != b.b.args["state"] and a.cookie != b.cookie
    together(a, b, Employee.consent)
    assert request(clinic.CONSENT, headers={"Cookie": old_cookie})[0] == 403
    assert a.clinic_cookie == b.clinic_cookie == clinic.COOKIE + "="
    print(
        "PASS shared HTTP sign-in, manager receipts, separate callback policies and expired cookies",
        flush=True,
    )
    for e, other in ((a, b), (b, a)):
        refused(
            lambda e=e, other=other: broker.handle(
                e.desk, other.subject, {"PATH_INFO": "/signin"}
            )
        )
        refused(
            lambda e=e, other=other: e.handle(
                {
                    "PATH_INFO": "/complete",
                    "HTTP_COOKIE": other.cookie,
                    "dod.response": e.response,
                }
            )
        )
        refused(
            lambda e=e, other=other: e.handle(
                {
                    "PATH_INFO": "/complete",
                    "HTTP_COOKIE": e.cookie,
                    "dod.response": other.response,
                }
            )
        )
    together(a, b, Employee.complete)
    for e, other in ((a, b), (b, a)):
        refused(
            lambda e=e, other=other: e.handle(
                {**e.claim, "HTTP_X_DOD_SESSION": other.session}
            )
        )
        refused(
            lambda e=e, other=other: e.handle(
                {**e.claim, "HTTP_X_DOD_CLIENT": other.client}
            )
        )
    print(
        "PASS overlapping clinician consent, distinct sessions, wrong account, cookie, state, client and lease refused",
        flush=True,
    )

    for e, other in ((a, b), (b, a)):
        for client, callback in (
            (other.client, e.record["callback"]),
            (e.client, other.record["callback"]),
        ):
            status, _, _ = request(
                lab.prefix + clinic.TOKEN,
                role="token",
                body=urlencode(
                    {"client_id": client, "redirect_uri": callback}
                ).encode(),
                headers={"Content-Type": clinic.FORM, "X-DOD-Lease": e.digest},
            )
            assert status == 403
    with patch("http.client.HTTPSConnection", LocalHTTP):
        together(a, b, Employee.redeem)
    assert a.auth != b.auth and not broker.pending
    for e, other in ((a, b), (b, a)):
        assert e.api(other.auth)[0] == e.api(address=SHARED)[0] == 403
        assert request(clinic.CONSENT, address=e.address)[0] == 403
        assert e.timing()["total"] == 0
    print(
        "PASS shared broker exchange, crossed API tokens denied and no API on shared listener",
        flush=True,
    )
    first, second = together(a, b, Employee.timed_search)
    assert first != second
    print(
        "PASS separate completed search receipts after both successful HTTP responses",
        flush=True,
    )
    for e, other in ((a, b), (b, a)):
        refused(lambda e=e, other=other: e.adapter.read(clinic.SEARCH, {}, other.auth))
        assert e.tokens() == (1, 1)
        assert lab.db(
            f"SELECT user_id FROM api_log WHERE client_id='{e.client}' AND method='GET' AND request_url LIKE '%/fhir/Patient?%'"
        ) == str(e.record["staff_id"])
    print(
        "PASS simultaneous grants, one exchange per client, isolated search results and two audit identities",
        flush=True,
    )
    a.revoke()
    assert a.api()[0] == 403
    assert b.tokens() == (1, 1)
    b.search()
    assert b.native_status() == 200
    print(
        "PASS first employee revoked, reused token refused, second employee still working",
        flush=True,
    )
    # Simulate an OpenEMR administrator offboarding an employee while
    # Directory and the desktop lease still report an active assignment.
    assert b.record["username"] == "labsecond"
    lab.db("UPDATE users SET active=0 WHERE username='labsecond'")
    wait_for_cleanup(b)
    assert b.adapter.bearer is None and b.tokens() == (0, 0)
    lab.db("UPDATE users SET active=1 WHERE username='labsecond'")
    assert b.api()[0] == 403
    assert b.native_status() in (401, 403)
    print(
        "PASS local account disablement revoked the grant with a valid lease",
        flush=True,
    )
    assert (
        lab.db("SELECT COUNT(*) FROM oauth_trusted_user WHERE persist_login=1") == "0"
    )
    print(
        "PASS both employees closed, all access and refresh records revoked, no persistent consent",
        flush=True,
    )


if __name__ == "__main__":
    with (
        patch.object(clinic, "LAB", lab.lab),
        patch.object(manager, "RUNTIME", lab.lab),
        patch.object(
            time,
            "CLOCK_BOOTTIME",
            getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC),
            create=True,
        ),
    ):
        run()
