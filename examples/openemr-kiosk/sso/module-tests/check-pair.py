"""One disposable stock clinic, two isolated clients and overlapping desktop leases."""

import hashlib
import http.client
import io
import json
import os
import secrets
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urlsplit
from uuid import uuid4

import check as lab

from access import policy, refresh, renewable, suspension
from broker.assignment import directory
from broker.handoff import Handoff
from broker.workspace import Workspace
from maintenance.identity import asset
from pilot import (
    activation,
    admin,
    admin_inventory,
    clinic,
    clinic_routes,
    deployment,
    employees,
    manager,
    roster,
)
from proxmox import prewarm
from proxmox.desktop import ProxmoxDesktop


def refused(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("Cross-assignment operation accepted")


def together(a, b, action, *, pool=None):
    """Time the slower of two synchronized actions without logging identities."""
    gate = threading.Barrier(3, timeout=10)

    def execute(employee):
        gate.wait()
        value = action(employee)
        return value, time.monotonic_ns()

    with nullcontext(pool) if pool else ThreadPoolExecutor(2) as executor:
        left, right = (executor.submit(execute, user) for user in (a, b))
        start = time.monotonic_ns()
        gate.wait()
        first, finish_a = left.result()
        second, finish_b = right.result()
    duration = round((max(finish_a, finish_b) - start) / 1e6, 1)
    return first, second, duration


def measure_searches(a, b):
    """Time the slower of two synchronized searches, including both receipts."""
    rounds = int(os.environ.get("DOD_PAIR_ROUNDS", "1"))
    if not 1 <= rounds <= 8:
        raise ValueError("Choose one to eight search rounds")
    samples = []
    with ThreadPoolExecutor(2) as pool:
        for _ in range(rounds):
            first, second, duration = together(a, b, Employee.search, pool=pool)
            assert first != second
            samples.append(duration)
    for employee in (a, b):
        assert employee.timing()["total"] == rounds
    return samples


ENTRY = "workspace.example.invalid"
PROXY = "100.80.0.1"
CURRENT = lab.lab / "current"
DESKS = CURRENT / "assignments"
SHARED = lab.lab / "signin.sock"
HOST = "clinic.invalid"
SEARCH = clinic.SEARCH + "?name=labtest&_count=50"
CREDENTIALING = (lab.lab / "credentialing-lab").is_file()


class MountedClinic(deployment.Deployment):
    """The disposable PHP site is mounted under /openemr on a separate domain."""

    __annotations__ = deployment.Deployment.__annotations__

    def host(self, role, loopback=False):
        if role == "clinic" and not loopback:
            return HOST
        return super().host(role, loopback)

    def origin(self, role, loopback=False):
        base = super().origin(role, loopback)
        return base + lab.prefix if role == "clinic" and not loopback else base


def paired_site(records, machines):
    base = (
        deployment.load()
        if "DOD_PAIR_VMS" in os.environ
        else deployment.load(
            Path(deployment.__file__).with_name("deployment.example.json")
        )
    )
    first, second = records
    ids = [machine[0] if machine else 100 + i for i, machine in enumerate(machines)]
    address = next(
        str(ip)
        for ip in base.subnet.hosts()
        if str(ip) not in (base.gateway, base.frontend_ip, base.guest_ip)
    )
    settings = base.settings()
    settings.update(
        zone="example.invalid",
        domain="example.invalid",
        https_port=443,
        assignment="https",
        workspace=ENTRY.split(".")[0],
        login="login",
        clinic="clinic",
        desktop=urlsplit(first["callback"]).hostname.split(".")[0],
        provider_client=first["client"],
        vmid=ids[0],
        additional_desktops=(
            deployment.Desktop(
                urlsplit(second["callback"]).hostname.split(".")[0],
                ids[1],
                address,
                second["client"],
                "Clinic secondary",
            ),
        ),
    )
    if CREDENTIALING:
        (member,) = settings["additional_desktops"]
        settings["additional_desktops"] = (
            deployment.Credentialing(
                **asdict(member), clinic_access=deployment.CREDENTIALING
            ),
        )
    return MountedClinic(**settings)


class LocalHTTP(http.client.HTTPConnection):
    """Use local sockets by default or the isolated TLS edge when requested."""

    edge = None
    guests = None

    def __init__(
        self, host, port=None, *, timeout=15, context=None, role="token", address=SHARED
    ):
        assert host == HOST and port in (None, 443)
        super().__init__(host, timeout=timeout)
        self.role = role
        self.address = address

    def connect(self):
        if self.edge:
            self.sock = self.edge.connect(self.address, self.role, self.timeout)
            return
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.address))

    def request(self, method, path, body=None, headers=None):
        if self.role == "token":
            assert method == "POST" and path == lab.prefix + clinic.TOKEN
            path = clinic.TOKEN
        # In edge mode deliberately supply wrong routing headers. Caddy must
        # replace both and choose the upstream solely by the ingress socket.
        super().request(
            method,
            path,
            body,
            {
                **(headers or {}),
                "X-DOD-Authority": "wrong.invalid" if self.edge else HOST,
                "X-DOD-Clinic": "wrong" if self.edge else self.role,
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
def gateway(site, employees):
    # Exercise the same routing with the clinic and VM inventories reversed.
    links = clinic_routes.ClinicLinks(
        site, lab.lab, ((e.adapter, e.desk, e.folder) for e in reversed(employees))
    )
    assert links.shared == SHARED
    for e in employees:
        e.address = links.api(e.desk)
    stop = threading.Event()

    def run(poll):
        while not stop.is_set():
            poll(0.05)

    def manager_subject(cfg, request):
        # Replace the SSH hop only. Resolve the desk again on the manager.
        clinic.require(cfg.fingerprint() == site.fingerprint())
        return manager.clinician(site, request)

    def verify_guest(cfg, desk, key, digest):
        (e,) = (e for e in employees if e.adapter.cfg == cfg)
        clinic.require(
            e.active and e.desk == desk and key == e.key and digest == e.digest
        )

    with (
        patch.object(clinic, "manager_subject", manager_subject),
        patch.object(manager.os, "uname", return_value=Mock(nodename=site.node)),
        patch.object(manager, "verify_lease", verify_guest),
        clinic.listeners(links.shared, links.listeners) as poll,
        ThreadPoolExecutor(1) as pool,
    ):
        thread = pool.submit(run, poll)
        try:
            edge = nullcontext()
            if os.environ.get("DOD_PAIR_EDGE") == "1":
                from pair_edge import isolated_edge

                edge = isolated_edge(lab.lab, links)
            with edge as test, patch.object(LocalHTTP, "edge", test):
                # Check the per-VM route even on machines without Proxmox.
                expected = set()
                for employee in employees:
                    status, _, body = request(
                        "/_pilot/clinic", role="check", address=employee.address
                    )
                    assert (
                        status == 200
                        and body == employee.adapter.cfg.fingerprint().encode()
                    )
                    assert body != site.fingerprint().encode() and body not in expected
                    expected.add(body)
                print(
                    "PASS distinct clinic checks on each private desktop connection",
                    flush=True,
                )
                if test and "DOD_PAIR_VMS" in os.environ:
                    from pair_vms import connected

                    with (
                        connected(test, employees) as guests,
                        patch.object(LocalHTTP, "guests", guests),
                    ):
                        yield
                else:
                    yield
        finally:
            stop.set()
            thread.result(timeout=20)


class Employee:
    def __init__(self, record, number, site, machine=None):
        self.record = record
        self.client = record["client"]
        self.desk = ProxmoxDesktop(
            record["staffEmail"],
            urlsplit(record["callback"]).netloc,
            f"100.80.1.{number + 1}",
            f"100.80.2.{number + 1}",
            site.node,
            machine[0] if machine else 100 + number,
            machine[1] if machine else str(uuid4()),
        )
        self.key = asset(self.desk)
        self.subject = str(123456789 + number)
        self.binding = {
            "email": self.desk.email,
            "hd": self.desk.email.split("@")[1],
            "staff_email": record["staffEmail"],
            "staff_id": record["staff_id"],
            "uuid": record["uuid"],
            "callback": record["callback"],
            "google_id": self.subject,
            "google_mfa": "google_only",
        }
        self.new_session()

    def new_session(self):
        self.session = secrets.token_hex(16)
        self.digest = hashlib.sha256(self.session.encode()).hexdigest()
        self.active = True

    def attach(self, clients, workspace, site):
        self.workspace = workspace
        self.b = lab.ClinicBrowser(
            "google_only",
            employee=self.record,
            clients=clients,
            cfg=site.for_desk(self.desk),
            site=site,
        )
        self.adapter = self.b.adapter
        # Keep the real lease and registration checks. Only the manager's
        # remote Directory and guest state are supplied by the test.
        del self.adapter.lease
        self.folder = lab.lab / ("timing-" + self.session[:8])
        self.folder.mkdir(mode=0o700)
        self.clinic_cookie = ""
        self.b.send = self.browser
        self.claim = {
            "PATH_INFO": "/guest-handoff",
            "HTTP_X_DOD_SESSION": self.session,
            "HTTP_X_DOD_CLIENT": self.client,
            "HTTP_X_DOD_SERVER": workspace.handoff.server,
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
        path = env["PATH_INFO"]
        if path in ("/guest-handoff", "/guest-access"):
            defaults = {
                "REQUEST_METHOD": "POST",
                "HTTP_X_DOD_ASSET": self.key,
                "REMOTE_ADDR": self.desk.peer,
            }
        else:
            entry = path == "/"
            defaults = {
                "REQUEST_METHOD": "GET" if entry or path == "/callback" else "POST",
                "HTTP_X_NETBIRD_USER": self.desk.email,
                "REMOTE_ADDR": PROXY if entry else self.desk.proxy,
                "HTTP_HOST": ENTRY if entry else self.desk.host,
                "HTTP_ORIGIN": "https://" + self.desk.host,
                "HTTP_X_DOD_REQUEST": "1",
            }
        env = {**defaults, **env}
        if path == "/complete":
            body = urlencode(env.pop("fragment"), doseq=True).encode("ascii")
            env.update(
                CONTENT_LENGTH=str(len(body)),
                CONTENT_TYPE=clinic.FORM,
                **{"wsgi.input": io.BytesIO(body)},
            )
        reply = []
        (body,) = self.workspace(
            env, lambda status, headers: reply.append((status, dict(headers)))
        )
        ((status, headers),) = reply
        assert headers["Cache-Control"] == "no-store"
        return status, body, headers

    def guest_access(self):
        return self.handle({**self.claim, "PATH_INFO": "/guest-access"})[0]

    def begin(self):
        rc, url, headers = self.handle({"PATH_INFO": "/signin"})
        assert rc == "200 OK"
        raw = urlsplit(url.decode()).query
        self.b.args = dict(parse_qsl(raw))
        self.cookie = headers["Set-Cookie"].split(";")[0]
        self.values = lab.consent(self.b, recent=True)
        assert not (lab.lab / (self.key + ".signin")).exists()

    def consent(self):
        status, url, _ = self.b.send("device/code", data={**self.values, "proceed": 1})
        assert status == 303 and url.startswith(self.record["callback"] + "#")
        self.response = parse_qs(urlsplit(url).fragment)
        assert (
            self.response["state"] == [self.b.args["state"]] and self.response["code"]
        )

    def complete(self, *, bind=True):
        status, body, _ = self.handle(
            {"PATH_INFO": "/callback", "HTTP_COOKIE": self.cookie}
        )
        assert status == "200 OK" and b"history.replaceState" in body
        assert (
            self.handle(
                {
                    "PATH_INFO": "/complete",
                    "HTTP_COOKIE": self.cookie,
                    "fragment": self.response,
                }
            )[0]
            == "204 No Content"
        )
        if bind:
            self.bind()

    def bind(self):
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
        assert status == "200 OK", status
        granted = json.loads(data)
        assert granted["client_id"] == self.client and "refresh_token" not in granted
        self.auth = "Bearer " + granted["access_token"]
        assert self.handle(self.claim)[0] == "425 Too Early"
        return granted

    def api(self, bearer=None, address=None):
        if LocalHTTP.guests and address != SHARED:
            status = LocalHTTP.guests.query(
                address or self.address, bearer or self.auth
            )
            return status, {}, None
        return request(
            SEARCH,
            role="api",
            address=address or self.address,
            headers={"Origin": clinic.GUEST, "Authorization": bearer or self.auth},
        )

    def search(self):
        before = self.timing()
        start = time.time_ns()
        status, _, body = self.api()
        assert status == 200
        if LocalHTTP.guests:
            # The guest itself verified the empty Bundle before reporting success.
            assert body is None
        else:
            assert json.loads(body)["total"] == 0
        # The handler publishes immediately after writing the response.
        # Observe every success before checking for a later denied request.
        deadline = time.monotonic() + 2
        while self.timing() == before and time.monotonic() < deadline:
            time.sleep(0.01)
        timing = self.timing()
        assert timing["run"] == before["run"]
        assert (
            timing["total"] == before["total"] + 1
            and start <= timing["completed_ns"] <= time.time_ns()
        )
        return timing["run"]

    def timing(self):
        return json.loads((self.folder / "search-timing.json").read_bytes())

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

    def resume(self):
        previous = self.auth
        self.new_session()
        self.claim["HTTP_X_DOD_SESSION"] = self.session
        self.b.cookies.clear()
        self.clinic_cookie = ""
        self.begin()
        self.consent()
        self.complete()
        with patch("http.client.HTTPSConnection", LocalHTTP):
            self.redeem()
        assert self.auth != previous and self.api(previous)[0] == 403
        assert self.tokens() == (1, 1)
        self.search()

    def suspend(self, site, other):
        # Keep a valid Directory decision and a valid VM lease throughout.
        started = time.monotonic()
        result = operator_action(site, self, other, "suspend")
        assert result == {"count": 1}
        assert self.active and policy.directory_subject(self.key) == self.subject
        assert self.guest_access() == "403 Forbidden"
        assert self.handle({"PATH_INFO": "/"})[0] == "403 Forbidden"
        assert self.handle(self.claim)[0] == "403 Forbidden"
        denied = time.monotonic()
        # Retry immediately while the idle sweep would still be waiting.
        before = self.timing()
        status, _, body = self.api()
        assert status == 403, status
        assert body is None or b"Bundle" not in body
        assert self.timing() == before
        wait_for_cleanup(self)
        cleared = time.monotonic()
        print(
            f"PASS operator review and suspension through broker checks {(denied - started) * 1000:.1f} ms, "
            f"first API retry refused and cleanup observed after {cleared - started:.3f} s",
            flush=True,
        )
        assert self.tokens() == (0, 0) and self.native_status() in (401, 403)


def wait_for_cleanup(e):
    deadline = time.monotonic() + 10
    while (
        e.adapter.bearer or e.adapter.cleanup_pending
    ) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not e.adapter.cleanup_pending and e.adapter.bearer is None


def directory_lookup(employees):
    return {
        e.subject: {
            "id": e.subject,
            "primaryEmail": e.desk.email,
            "suspended": False,
            "archived": False,
            "isEnrolledIn2Sv": True,
            "isEnforcedIn2Sv": True,
        }
        for e in employees
    }.get


def scope_manifest():
    return {"provider": {"role": "user", "scopes": Path("scopes").read_text().split()}}


def review_providers(a, b, site, machines, employees):
    """Use the disposable clinic's staff records. Never send these to Google."""
    linked = json.loads(Path("staff-review.json").read_bytes())
    current = replace(site, additional_desktops=())
    existing = {
        "vmid": a.desk.vmid,
        "email": a.desk.email,
        "warm": True,
        "state": "Assigned",
        "uuid": a.desk.uuid,
        "staff": a.record["uuid"],
    }
    # Parse the site in the same representation as the operator's private reader.
    model = admin.snapshot(
        deployment.parse(current.settings()),
        {"site": current.settings(), "rows": [existing]},
        linked,
        deployment.parse(json.loads(json.dumps(site.settings()))),
    )
    people = {p["email"]: p for p in model["people"]}
    second = people[b.desk.email]
    assert people[a.desk.email]["clinical"]
    assert (
        second["credentialing"] is CREDENTIALING
        and second["clinical"] is not CREDENTIALING
    )
    machine = model["machines"][1]
    choice = {
        "machine": machine["key"],
        "person": second["key"],
        "group": site.profiles()[1].staff_group,
        "warm": True,
    }

    def choose(**edit):
        return admin.selection(
            model, {"version": model["version"], "changes": [{**choice, **edit}]}
        )

    if not CREDENTIALING:
        officer = people["operator@example.invalid"]
        assert not officer["clinical"]
        refused(lambda: choose(person=officer["key"], group="Administrators"))
    refused(lambda: choose(person=people[a.desk.email]["key"]))
    refused(lambda: choose(group="Clinicians" if CREDENTIALING else "Administrators"))
    changes = choose()
    lookup = directory_lookup((a, b))
    access = {a.key: {"google_id": a.subject, "policy": "google"}}
    existing_desks = {a.desk.email: a.desk}

    def verify(user):
        return admin_inventory.verify_staff(
            [b.desk.email],
            existing_desks,
            access,
            {quote(b.desk.email, safe=""): user}.get,
        )

    user = lookup(b.subject)
    for flag in ("isEnrolledIn2Sv", "isEnforcedIn2Sv"):
        refused(lambda flag=flag: verify({**user, flag: False}))
    verified = verify(user)
    binding = {
        "google_id": a.subject,
        "uuid": a.record["uuid"],
        "secret": a.record["secret"],
        "client_id": a.client,
    }
    data = {
        "machines": machines,
        "server": site.origin("clinic"),
        "employees": employees,
    }

    def compare():
        admin_inventory.compare_roster(
            current,
            site,
            existing_desks,
            access,
            {a.key: binding},
            {a.desk},
            changes,
            verified,
            data,
        )

    compare()
    with patch.dict(employees[1], warm=False):
        refused(compare)
    with patch.dict(employees[1]["registration"], uuid=str(uuid4())):
        refused(compare)
    print(
        "PASS operator plan matched both roles, mismatched groups and missing Google two-step refused",
        flush=True,
    )


def stage_provider(a, b, site, current):
    """Exercise the operator path from one registered provider to two."""
    cfg = replace(site, additional_desktops=())
    candidate = lab.lab / "next-site.json"
    roster.save(candidate, site.settings())
    linked = json.loads(Path("staff-review.json").read_bytes())
    inputs = lab.lab / "additions"
    inputs.mkdir(mode=0o700)
    name = "provider.json"
    record = {
        key: b.record[key]
        for key in ("staffEmail", "uuid", "callback", "client", "secret")
    }
    roster.save(
        inputs / name,
        {
            "profile": site.fingerprint(),
            "desktops": {
                site.profiles()[1].desktop: {
                    "uuid": b.desk.uuid,
                    "peer": b.desk.peer,
                    "proxy": b.desk.proxy,
                    "registration": record,
                }
            },
        },
    )
    review = admin.Review(
        candidate=candidate,
        folder=lab.lab.resolve() / "administration",
        enrollment=name,
    )
    lookup = directory_lookup((a, b))
    parse = deployment.parse
    chrome = os.environ.get("DOD_PAIR_ADMIN_CHROME") == "1"
    missing = ["isEnrolledIn2Sv", "isEnforcedIn2Sv"] if chrome else []

    def google(key):
        if key == quote(b.desk.email, safe=""):
            user = lookup(b.subject)
            if missing:
                return {**user, missing.pop(0): False}
            return user
        return lookup(key)

    def mounted(data):
        return MountedClinic(**vars(parse(data)))

    def load(path=None, **kwargs):
        assert path in (None, deployment.MANAGER, candidate)
        return mounted(roster.private(path)) if path == candidate else cfg

    def transport(config, label, addresses=(), comparison=None, command=None):
        assert config == cfg and not label
        # Exercise the same JSON boundary as the pinned SSH transport.
        result = admin_inventory.report(
            config.fingerprint(),
            label,
            *json.loads(json.dumps([addresses, comparison, command])),
        )
        assert all(e.record["secret"] not in json.dumps(result) for e in (a, b))
        return json.loads(json.dumps(result))

    def loaded(file, _):
        return (
            scope_manifest()
            if file == "oauth-client-profiles.json"
            else roster.private(current / file)
        )

    with (
        patch.object(deployment, "parse", side_effect=mounted),
        patch.object(deployment, "load", side_effect=load),
        patch.object(admin, "staff", return_value=linked),
        patch.object(admin, "inventory", side_effect=transport),
        patch.object(admin_inventory, "INPUTS", inputs),
        patch.object(admin_inventory, "syslog"),
        patch.object(admin_inventory.socket, "gethostname", return_value=cfg.node),
        patch.object(admin_inventory, "clone_uuid", return_value=b.desk.uuid),
        patch.object(admin_inventory, "tunnel_ip", return_value=b.desk.peer),
        patch.object(admin_inventory.peer_tls, "read", side_effect=Path.read_bytes),
        patch.object(renewable, "CONFIG", current),
        patch.object(policy, "subject", return_value=a.subject),
        patch.object(policy, "proxy_source", return_value=a.desk.proxy),
        patch.multiple(
            employees,
            CONFIG=current,
            STAGING=lab.lab,
            provider=Mock(),
            settings=lambda: (ENTRY, PROXY),
            reader=lambda: google,
            read_loaded=loaded,
            audit=lambda _: {"selected": 1},
        ),
    ):
        if chrome:
            script = Path(admin.__file__).resolve().parents[1] / "tests/admin-view.cjs"
            with admin.Console(review) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    subprocess.run(
                        ["node", script, "onboard"],
                        input=f"http://{server.authority}/#{server.key}".encode(),
                        timeout=55,
                        check=True,
                    )
                finally:
                    server.shutdown()
                    thread.join(3)
        else:
            model = review.show()
            proposal = review.save(
                {
                    "version": model["version"],
                    "changes": [
                        {
                            "machine": model["machines"][1]["key"],
                            "person": next(
                                p["key"]
                                for p in model["people"]
                                if p["email"] == b.desk.email
                            ),
                            "group": site.profiles()[1].staff_group,
                            "warm": True,
                        }
                    ],
                }
            )
            review.stage({"revision": proposal["revision"]})
    assert not missing
    (proposal,) = review.folder.glob("proposal-*.json")
    revision = roster.private(proposal)["revision"]
    version = lab.lab / ("roster-" + revision)
    assert roster.private(version / "review.json")["base"] == cfg.fingerprint()
    assert directory(DESKS, ENTRY) == {a.desk.email: a.desk}
    assert directory(version / "assignments", ENTRY) == {
        a.desk.email: a.desk,
        b.desk.email: b.desk,
    }
    audit = (review.folder / "audit.jsonl").read_text()
    assert audit.count("two-step-required") == (2 if chrome else 0)
    assert (
        "stage-additions" in audit
        and a.desk.email not in audit
        and b.desk.email not in audit
    )
    print(
        "PASS onboarding staged both assignments from one addition, active roster unchanged",
        flush=True,
    )
    return version


def load_provider(a, b, site, first, version):
    """Use separate manager and reader files like the installed systemd services."""
    base = replace(site, additional_desktops=())
    config = lab.lab.resolve() / "manager"
    reader = lab.lab.resolve() / "reader"
    for folder in (config, config / "assignments", config / "maintenance", reader):
        folder.mkdir()
        # macOS /private/tmp can inherit group wheel, unlike the Linux manager.
        os.chown(folder, -1, os.getegid())
        folder.chmod(0o700 if folder == reader else 0o750)
    for file in version.rglob("*"):
        if file.is_file():
            os.chown(file, -1, os.getegid())
    layout = activation.Layout(config, reader, os.getegid())
    files = {
        key: (first / key).read_bytes()
        for key in layout.paths(base)
        if key != "deployment.json"
    }
    files["deployment.json"] = json.dumps(base.settings()).encode()
    layout.replace(base, files)
    # Account for the fixture's /openemr mount on the disposable host.
    parse = deployment.parse

    def mounted(data):
        return MountedClinic(**vars(parse(data)))

    revision = version.name.removeprefix("roster-")
    change = activation.Transition(
        layout, lab.lab.resolve(), revision, PROXY, scope_manifest()
    )
    lookup = directory_lookup((a, b))

    class Services:
        def stop(self):
            assert layout.hold.is_file()

        def drained(self, records):
            # The two lab guests have no broker, launch path or employee sessions.
            assert records.site == site and set(records.access["bindings"]) == {
                a.key,
                b.key,
            }

        def start(self, records):
            assert layout.hold.is_file()
            desks = directory(config / "assignments", ENTRY)
            app = Workspace(
                ENTRY,
                PROXY,
                desks,
                {},
                assignments=config / "assignments",
                holds=config / "maintenance",
                protected=True,
                handoff=Handoff(
                    roster.private(config / "clinic.json"), scope_manifest()
                ),
            )
            assert all(
                app.refusal(d) == "503 Service Unavailable" for d in desks.values()
            )

    def verify(records):
        records.eligible(lookup)
        nonce = secrets.token_hex(16)
        peers = {site.for_desk(e.desk).peer_prefix + "-guests": e for e in (a, b)}
        report = {
            "ip": "100.80.0.9",
            "profile": site.fingerprint(),
            "nonce": nonce,
            "peers": {name: e.desk.peer for name, e in peers.items()},
            "owners": {
                name: hashlib.sha256(f"{nonce}:{name}:{e.subject}".encode()).hexdigest()
                for name, e in peers.items()
            },
        }
        wrong = {**report, "owners": dict.fromkeys(peers, None)}
        refused(lambda: records.routes(wrong))
        records.routes(report)

    with patch.object(deployment, "parse", side_effect=mounted):
        prepared = change.prepare(base)
        change.load(prepared, Services())
        refused(
            lambda: change.release(site, lambda r: r.eligible(directory_lookup((a,))))
        )
        assert layout.hold.is_file()
        change.release(site, verify)
    assert not layout.hold.exists()
    # Keep the stale-map removal exercise independent of the drained cutover.
    # Use the installed records, including the reader's copy, for this session.
    suspension.BINDINGS = reader / "access.json"
    link = lab.lab / "onboard"
    link.symlink_to(config.name, target_is_directory=True)
    link.replace(CURRENT)
    print(
        "PASS manager files loaded under hold, missing Directory user and wrong route owner denied, both grants released",
        flush=True,
    )


def onboard(a, b, site):
    # Read VM inventory in the opposite order from the clinic registrations.
    # Use precisely the inputs accepted by the manager's provisioning tool.
    machines = []
    for e in (b, a):
        machine = asdict(e.desk)
        del machine["email"]
        machines.append(machine)
    employees = [
        {
            "email": e.desk.email,
            "google_id": e.subject,
            "registration": e.record,
            "warm": True,
        }
        for e in (a, b)
    ]
    review_providers(a, b, site, machines, employees)
    first = roster.stage(
        lab.lab,
        entry=ENTRY,
        proxy=PROXY,
        server="https://clinic.invalid" + lab.prefix,
        machines=machines[1:],
        employees=employees[:1],
        profile=scope_manifest(),
        lookup=directory_lookup((a, b)),
    )
    CURRENT.symlink_to(first.name, target_is_directory=True)
    version = stage_provider(a, b, site, first)
    load_provider(a, b, site, first, version)
    desks = directory(DESKS, ENTRY)
    assert desks == {e.desk.email: e.desk for e in (a, b)}
    rows = (CURRENT / "prewarm.list").read_text().splitlines()
    assert set(prewarm.select(desks, rows)) == {a.desk, b.desk}
    print(
        "PASS two employees matched to distinct VMs, Directory, clinic and warm-up records",
        flush=True,
    )


def operator_action(site, a, b, action):
    """Exercise the operator flow using the disposable roster and clinic only."""
    cfg = deployment.parse(json.loads(json.dumps(site.settings())))
    linked = json.loads(Path("staff-review.json").read_bytes())
    review = admin.Review(folder=lab.lab.resolve() / "administration", manage=True)
    responses = []

    def transport(config, label, addresses=(), comparison=None, command=None):
        assert config == cfg and not label and not addresses and not comparison
        desks = directory(DESKS, ENTRY)
        cfg.require_assignments(desks)
        access = roster.private(suspension.BINDINGS)["bindings"]
        clinic_data = roster.private(CURRENT / "clinic.json")
        warm = prewarm.select(
            desks, (CURRENT / "prewarm.list").read_text().splitlines()
        )
        if command:
            assert command["action"] == action
            assert command["account"] == admin_inventory.account_ref(
                desks, access, a.desk.email
            )
            result = admin_inventory.apply_access(
                command, desks, access, clinic_data, warm
            )
            responses.append(result)
            return result
        rows = []
        for e in (a, b):
            rows.append(
                {
                    "vmid": e.desk.vmid,
                    "uuid": e.desk.uuid,
                    "staff": e.record["uuid"],
                    "account": admin_inventory.account_ref(desks, access, e.desk.email),
                    "warm": e.desk in warm,
                    "email": e.desk.email,
                    "state": "Suspended"
                    if policy.suspension(e.subject).exists()
                    else "Assigned",
                }
            )
        return {
            "site": json.loads(json.dumps(cfg.settings())),
            "rows": rows,
            "verified": {},
        }

    with (
        patch.object(deployment, "load", return_value=cfg),
        patch.object(admin, "staff", return_value=linked),
        patch.object(admin, "inventory", side_effect=transport),
        patch.object(admin_inventory, "syslog"),
        patch.object(employees, "STAGING", lab.lab),
        patch.object(employees, "reader", return_value=directory_lookup((b,))),
        patch.object(employees, "settings", return_value=(ENTRY, PROXY)),
        patch.object(employees, "read_loaded", return_value=scope_manifest()),
    ):
        if os.environ.get("DOD_PAIR_ADMIN_CHROME") == "1":
            script = (
                Path(admin.__file__).resolve().parents[1] / "tests/admin-access.cjs"
            )
            with admin.Console(review) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    subprocess.run(
                        ["node", script, action],
                        input=f"http://{server.authority}/#{server.key}".encode(),
                        timeout=50,
                        check=True,
                    )
                finally:
                    server.shutdown()
                    thread.join(3)
        else:
            model = review.show()
            confirmation = review.prepare(
                {
                    "version": model["version"],
                    "action": action,
                    "account": model["machines"][0]["account"],
                }
            )
            assert confirmation["email"] == a.desk.email
            review.commit_access(
                {"operation": confirmation["operation"], "email": a.desk.email}
            )
    (result,) = responses
    audit = (review.folder / "audit.jsonl").read_text()
    assert a.desk.email not in audit and b.desk.email not in audit
    events = [json.loads(line) for line in audit.splitlines()]
    assert [e["action"] for e in events if e["action"] != "review"][-2:] == [
        action + "-requested",
        action,
    ]
    assert directory(DESKS, ENTRY) == {e.desk.email: e.desk for e in (a, b)}
    return result


def offboard(a, b, site):
    assert a.tokens() == (0, 0) and a.adapter.bearer is None
    staged = operator_action(site, a, b, "stage-removal")
    assert staged["count"] == 1
    successor = lab.lab / staged["roster"]
    assert a.guest_access() == "403 Forbidden" and b.guest_access() == "204 No Content"
    # Simulate the configuration cutover only in the disposable lab. Keep
    # the running broker's old in-memory map for the stale access checks.
    link = lab.lab / "next"
    link.symlink_to(successor.name, target_is_directory=True)
    link.replace(CURRENT)
    desks = directory(DESKS, ENTRY)
    assert desks == {b.desk.email: b.desk}
    suspension.BINDINGS = CURRENT / "access.json"
    for path in ("clinic.json", "access.json"):
        assert set(roster.private(CURRENT / path)["bindings"]) == {b.key}
    rows = (CURRENT / "prewarm.list").read_text().splitlines()
    assert set(prewarm.select(desks, rows)) == {b.desk}
    assert (
        a.guest_access() == "403 Forbidden"
        and a.handle({"PATH_INFO": "/"})[0] == "403 Forbidden"
    )
    assert a.handle(a.claim)[0] == "403 Forbidden" and a.api()[0] == 403
    assert b.guest_access() == "204 No Content"
    b.search()
    print(
        "PASS suspended employee removed from all four records, stale broker denied, other grant still usable",
        flush=True,
    )


def run():
    if not __debug__:
        raise RuntimeError("Enable assertions for clinic checks")
    if "DOD_PAIR_VMS" in os.environ and os.environ.get("DOD_PAIR_EDGE") != "1":
        raise ValueError("VM checks require the isolated HTTPS edge")
    assert Path("pair-lab").is_file() and not Path("retained-clinic").exists()
    policy.SUSPENSIONS.mkdir(mode=0o700)
    suspension.BOOT.write_text(str(uuid4()))
    records = json.loads(Path("pair.json").read_bytes())
    assert set(records) == {"workspace-test", "workspace-secondary"}
    machines = [None, None]
    if "DOD_PAIR_VMS" in os.environ:
        from pair_vms import inventory

        machines = inventory()
    pair = (records["workspace-test"], records["workspace-secondary"])
    site = paired_site(pair, machines)
    a, b = (Employee(row, n, site, machines[n]) for n, row in enumerate(pair))
    clients = {e.client: e.binding for e in (a, b)}
    onboard(a, b, site)
    broker = Handoff(
        roster.private(CURRENT / "clinic.json"),
        scope_manifest(),
        receipts=lab.lab,
    )
    workspace = Workspace(
        ENTRY,
        PROXY,
        directory(DESKS, ENTRY),
        {},
        assignments=DESKS,
        protected=True,
        handoff=broker,
    )
    for e in (a, b):
        e.attach(clients, workspace, site)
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
    with gateway(site, (a, b)):
        exercise(a, b, broker, site)


def exercise_credentialing(a, b):
    assert a.b.args["scope"] == " ".join(roster.SCOPES)
    assert b.b.args["scope"] == " ".join(deployment.CREDENTIAL_SCOPES)

    def read(e, path, bearer=None):
        return request(
            path,
            role="api",
            address=e.address,
            headers={"Origin": clinic.GUEST, "Authorization": bearer or e.auth},
        )

    def capability(e):
        status, _, data = read(e, clinic.PRIVILEGED)
        assert status == 200, ("capability", status)
        result = json.loads(data)
        assert result["parameter"][1]["valueString"] == e.record["uuid"]
        return True

    assert a.tokens() == b.tokens() == (1, 1)
    assert read(a, clinic.PRIVILEGED)[0] == 403
    assert b.api()[0] == 403 and b.native_status() in (401, 403)
    assert read(b, clinic.PRIVILEGED, a.auth)[0] == 403
    assert read(a, clinic.PRIVILEGED, b.auth)[0] == 403
    assert lab.Browser().send(
        "fhir/ProviderOnboarding", extra={"HTTP_AUTHORIZATION": a.auth}
    )[0] in (401, 403)
    _, _, elapsed = together(a, b, lambda e: e.search() if e is a else capability(e))
    print(
        "PASS simultaneous patient search and administrator access, ms",
        elapsed,
        flush=True,
    )
    for query in clinic.QUEUE_REQUESTS:
        route = clinic.QUEUE + "?" + urlencode(query)
        assert read(a, route)[0] == 403 and read(b, route, a.auth)[0] == 403
        status, _, data = read(b, route)
        assert status == 200, ("queue status", status)
        assert json.loads(data)["parameter"][2]["valueInteger"] == 0
    assert read(b, clinic.QUEUE + "?state=active&limit=100")[0] == 403
    assert read(b, clinic.QUEUE + "?state=ready_for_review&limit=101")[0] == 403
    assert read(b, clinic.QUEUE + "/transition")[0] == 403
    assert (
        lab.db(
            f"SELECT COUNT(*) FROM api_log WHERE user_id={b.record['staff_id']} AND client_id='workspace-secondary' AND method='GET' AND request_url LIKE '%/fhir/ProviderOnboarding?%'"
        )
        == "3"
    )
    print(
        "PASS three administrative queue views, dedicated audit identity and crossed-token denials",
        flush=True,
    )
    # Keep the user and lease active. Losing only the direct ACL must end access.
    lab.db(
        "UPDATE gacl_groups_aro_map m JOIN gacl_aro a ON a.id=m.aro_id JOIN gacl_aro_groups g ON g.name='Clinicians' SET m.group_id=g.id WHERE a.value='labsecond' AND a.section_value='users'"
    )
    assert read(b, clinic.PRIVILEGED)[0] == 403
    wait_for_cleanup(b)
    assert b.tokens() == (0, 0)
    assert lab.Browser().send(
        "fhir/LicenseVerification/access", extra={"HTTP_AUTHORIZATION": b.auth}
    )[0] in (401, 403)
    a.search()
    a.active = False
    a.adapter.next_check = 0
    wait_for_cleanup(a)
    assert a.tokens() == (0, 0)
    assert (
        lab.db("SELECT COUNT(*) FROM oauth_trusted_user WHERE persist_login=1") == "0"
    )
    print(
        "PASS admin role withdrawal revoked access and refresh records while clinician retained search",
        flush=True,
    )


def exercise(a, b, broker, site):
    def publish(*employees):
        keys = refresh.decisions(
            directory(DESKS, ENTRY),
            roster.private(suspension.BINDINGS)["bindings"],
            directory_lookup(employees),
        )
        refresh.publish(
            policy.SNAPSHOT,
            policy.now(),
            keys,
        )

    if os.environ.get("DOD_PAIR_FLUTTER") == "1":
        from pair_flutter import exercise_browsers

        return exercise_browsers(a, b, LocalHTTP, publish, together, wait_for_cleanup)

    publish(a, b)
    for e, other in ((a, b), (b, a)):
        rc, _, headers = e.handle({"PATH_INFO": "/"})
        assert (
            rc == "302 Found"
            and headers["Location"] == "https://" + e.desk.host + "/workspace"
        )
        assert e.guest_access() == "204 No Content"
        assert (
            e.handle({"PATH_INFO": "/signin", "HTTP_X_NETBIRD_USER": other.desk.email})[
                0
            ]
            == "403 Forbidden"
        )
        assert (
            e.handle({"PATH_INFO": "/signin", "HTTP_HOST": other.desk.host})[0]
            == "403 Forbidden"
        )
        assert (
            e.handle({**e.claim, "REMOTE_ADDR": other.desk.peer})[0] == "403 Forbidden"
        )
        assert (
            e.handle({**e.claim, "HTTP_X_DOD_ASSET": other.key})[0] == "403 Forbidden"
        )
        refused(
            lambda e=e, other=other: clinic.subject(
                e.adapter.cfg, other.record, "check", site=e.adapter.site
            )
        )
    assert not broker.pending
    print(
        "PASS shared workspace broker, bookmark routing, crossed identities, hosts, VM peers and assets denied",
        flush=True,
    )
    _, _, begin_ms = together(a, b, Employee.begin)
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
    _, _, consent_ms = together(a, b, Employee.consent)
    assert request(clinic.CONSENT, headers={"Cookie": old_cookie})[0] == 403
    assert a.clinic_cookie == b.clinic_cookie == clinic.COOKIE + "="
    print(
        "PASS shared HTTP sign-in, manager receipts, separate callback policies and expired cookies",
        flush=True,
    )
    for e, other in ((a, b), (b, a)):
        for cookie, fragment in (
            (other.cookie, e.response),
            (e.cookie, other.response),
        ):
            assert (
                e.handle(
                    {
                        "PATH_INFO": "/complete",
                        "HTTP_COOKIE": cookie,
                        "fragment": fragment,
                    }
                )[0]
                == "403 Forbidden"
            )
    _, _, complete_ms = together(a, b, Employee.complete)
    for e, other in ((a, b), (b, a)):
        for header, wrong in (
            ("HTTP_X_DOD_SESSION", other.session),
            ("HTTP_X_DOD_CLIENT", other.client),
            ("HTTP_X_DOD_ASSET", other.key),
            ("REMOTE_ADDR", other.desk.peer),
        ):
            assert e.handle({**e.claim, header: wrong})[0] == "403 Forbidden"
    print(
        "PASS overlapping staff consent, distinct sessions, wrong account, cookie, state, client and lease refused",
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
        _, _, redeem_ms = together(a, b, Employee.redeem)
    assert a.auth != b.auth and not broker.pending
    for e, other in ((a, b), (b, a)):
        assert e.api(other.auth)[0] == e.api(address=SHARED)[0] == 403
        assert request(clinic.CONSENT, address=e.address)[0] == 403
        assert e.timing()["total"] == 0
    print(
        "PASS shared broker exchange, crossed API tokens denied and no API on shared listener",
        flush=True,
    )
    print(
        "PASS paired sign-in stages, ms",
        {
            "begin": begin_ms,
            "consent": consent_ms,
            "callback": complete_ms,
            "redeem": redeem_ms,
        },
        flush=True,
    )
    publish(a, b)
    if CREDENTIALING:
        return exercise_credentialing(a, b)
    samples = measure_searches(a, b)
    print(
        "PASS separate completed search receipts after both successful HTTP responses",
        flush=True,
    )
    for e, other in ((a, b), (b, a)):
        refused(lambda e=e, other=other: e.adapter.read(clinic.SEARCH, {}, other.auth))
        assert e.tokens() == (1, 1)
        users = lab.db(
            f"SELECT user_id FROM api_log WHERE client_id='{e.client}' AND method='GET' AND request_url LIKE '%/fhir/Patient?%'"
        ).splitlines()
        assert users == [str(e.record["staff_id"])] * len(samples)
    print("PASS paired searches through both receipts, ms", samples, flush=True)
    if LocalHTTP.guests:
        for number, e in enumerate((a, b), 1):
            timings = LocalHTTP.guests.search_ms[e.address]
            assert len(timings) == len(samples)
            print(f"PASS guest {number} HTTPS search, ms", timings, flush=True)
    print(
        "PASS simultaneous grants, one exchange per client, isolated search results and two audit identities",
        flush=True,
    )
    publish(a, b)
    # Preserve the background-cleanup case. No requests after the guest exits.
    a.active = False
    wait_for_cleanup(a)
    assert a.tokens() == (0, 0) and a.native_status() in (401, 403)
    assert b.guest_access() == "204 No Content"
    b.search()
    publish(a, b)
    a.resume()
    print(
        "PASS guest exit while idle, new lease and new consent, old token still denied",
        flush=True,
    )

    # Hold A's successful result inside the handler. Remove its approval and
    # require B to finish a new search before A is even allowed to return.
    cgi = a.adapter.cgi
    held = threading.Event()
    release = threading.Event()

    def withdraw_on_return(path, **kwargs):
        response = cgi(path, **kwargs)
        if path == clinic.SEARCH:
            assert response[0] == 200 and json.loads(response[2])["total"] == 0
            held.set()
            assert release.wait(8)
        return response

    before = a.timing()
    with (
        patch.object(a.adapter, "cgi", withdraw_on_return),
        ThreadPoolExecutor(1) as pool,
    ):
        pending = pool.submit(a.api)
        try:
            assert held.wait(10)
            publish(b)
            assert a.guest_access() == "403 Forbidden"
            b.search()
            assert not pending.done()
        finally:
            release.set()
        status, _, body = pending.result()
    assert status == 403, status
    assert body is None or b"Bundle" not in body
    assert a.timing() == before
    assert policy.subject(a.key) is None and a.guest_access() == "403 Forbidden"
    assert a.tokens() == (0, 0) and a.native_status() in (401, 403)
    b.search()
    publish(a, b)
    assert a.api()[0] == 403
    a.resume()
    print(
        "PASS second search completed during first withdrawal, first response discarded and previous token denied after reapproval",
        flush=True,
    )
    a.suspend(site, b)
    publish(a, b)
    assert a.guest_access() == "403 Forbidden"
    assert b.guest_access() == "204 No Content"
    assert a.api()[0] == 403
    assert b.tokens() == (1, 1)
    b.search()
    assert b.native_status() == 200
    print(
        "PASS first employee revoked, reused token refused, second employee still working",
        flush=True,
    )
    offboard(a, b, site)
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
        patch.object(manager, "CONFIG", CURRENT),
        patch.object(policy, "SNAPSHOT", lab.lab / "directory.json"),
        patch.object(policy, "SUSPENSIONS", lab.lab / "suspensions"),
        patch.object(policy, "OWNER", os.getuid()),
        patch.object(suspension, "BOOT", lab.lab / "boot-id"),
        patch.object(suspension, "ASSIGNMENTS", DESKS),
        patch.object(suspension, "BINDINGS", CURRENT / "access.json"),
        patch.object(
            time,
            "CLOCK_BOOTTIME",
            getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC),
            create=True,
        ),
    ):
        run()
