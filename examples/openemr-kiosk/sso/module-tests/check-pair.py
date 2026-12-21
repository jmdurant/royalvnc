"""One disposable stock clinic, two isolated clients and overlapping desktop leases."""

import hashlib
import http.client
import json
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, parse_qsl, urlsplit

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
        self.adapter.lease = self.check
        self.claim = {
            "PATH_INFO": "/guest-handoff",
            "HTTP_X_DOD_SESSION": self.session,
            "HTTP_X_DOD_CLIENT": self.client,
            "HTTP_X_DOD_SERVER": broker.server,
        }

    def check(self, digest):
        clinic.require(self.active and digest == self.digest)

    def handle(self, env):
        return self.broker.handle(self.desk, self.subject, env)

    def begin(self):
        rc, url, headers = self.handle({"PATH_INFO": "/signin"})
        assert rc == "200 OK"
        raw = urlsplit(url.decode()).query
        manager.claim(
            self.key,
            hashlib.sha256(raw.encode()).hexdigest(),
            time.clock_gettime(time.CLOCK_BOOTTIME),
        )
        self.b.args = dict(parse_qsl(raw))
        self.cookie = headers[0][1].split(";")[0]
        self.values = lab.consent(self.b, recent=True)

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

    def search(self):
        status, body = self.adapter.read(
            clinic.SEARCH, {"name": "labtest", "_count": "50"}, self.auth
        )
        assert status == 200 and json.loads(body)["total"] == 0

    def timed_search(self):
        """Exercise the production HTTP handler over a private per-employee socket."""
        folder = lab.lab / ("timing-" + self.session[:8])
        folder.mkdir(mode=0o700)
        address = str(folder / "c")
        self.adapter.cfg.authority = lambda role: "clinic.invalid"
        with clinic.Server(address, clinic.Handler) as server:
            server.timeout = 10
            server.search_timing = clinic.SearchTiming(folder)
            server.clinic = self.adapter
            handler = threading.Thread(target=server.handle_request, daemon=True)
            handler.start()
            client = http.client.HTTPConnection("localhost")
            try:
                client.sock = socket.socket(socket.AF_UNIX)
                client.sock.settimeout(15)
                client.sock.connect(address)
                start = time.time_ns()
                client.request(
                    "GET",
                    clinic.SEARCH + "?name=labtest&_count=50",
                    headers={
                        "Host": "clinic.invalid",
                        "X-DOD-Authority": "clinic.invalid",
                        "X-DOD-Clinic": "api",
                        "Origin": clinic.GUEST,
                        "Authorization": self.auth,
                    },
                )
                reply = client.getresponse()
                assert reply.status == 200 and json.loads(reply.read())["total"] == 0
            finally:
                client.close()
                handler.join(timeout=15)
            assert not handler.is_alive()
            timing = json.loads((folder / "search-timing.json").read_bytes())
            assert (
                timing["total"] == 1
                and start <= timing["completed_ns"] <= time.time_ns()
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
        self.adapter.next_check = 0
        self.adapter.sweep()
        assert not self.adapter.cleanup_pending and self.adapter.bearer is None
        assert self.tokens() == (0, 0) and self.native_status() in (401, 403)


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
    together(a, b, Employee.begin)
    assert a.b.cookies["authserverOpenEMR"] != b.b.cookies["authserverOpenEMR"]
    assert a.b.args["state"] != b.b.args["state"] and a.cookie != b.cookie
    together(a, b, Employee.consent)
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

    class Connection:
        def __init__(self, host, port, **kwargs):
            assert host == "clinic.invalid"

        def request(self, method, path, body, headers):
            assert method == "POST" and path == lab.prefix + clinic.TOKEN
            fields = dict(parse_qsl(body))
            target, other = (a, b) if fields["client_id"] == a.client else (b, a)
            digest = headers["X-DOD-Lease"]
            refused(lambda: other.adapter.redeem(body.encode(), digest))
            self.body = target.adapter.redeem(body.encode(), digest)

        def getresponse(self):
            return self

        status = 200

        def read(self, _limit):
            return self.body

        def getheader(self, _name, _default):
            return "application/json"

        def close(self):
            pass

    with patch("http.client.HTTPSConnection", Connection):
        together(a, b, Employee.redeem)
    assert a.auth != b.auth and not broker.pending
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
    b.adapter.next_check = 0
    b.adapter.sweep()
    assert b.adapter.bearer is None and b.tokens() == (0, 0)
    lab.db("UPDATE users SET active=1 WHERE username='labsecond'")
    refused(b.search)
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
