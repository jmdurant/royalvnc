"""Exercise the actual Mac service on a disposable stock OpenEMR installation."""

import json
import os
import re
import runpy
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pilot import admin, clinic, deployment, observe, registration, workspace

ROOT = Path.cwd()
if (
    not __debug__
    or str(ROOT) != os.environ["LAB"]
    or not re.fullmatch(r"/(private/)?tmp/dod-sso\.[a-zA-Z0-9]{8}", str(ROOT))
    or not all(
        (ROOT / f).is_file()
        for f in ("retained-drill", "retained-clinic", "isolated-lab")
    )
    or any((ROOT / f).exists() for f in ("transport.php", "pair-lab", "mounted"))
):
    raise RuntimeError("Use only in the temporary offline drill")
site = replace(
    deployment.load(Path(deployment.__file__).with_name("deployment.example.json")),
    zone="example.invalid",
    domain="example.invalid",
    https_port=443,
    assignment="https",
    desktop="first",
    vmid=3421,
    guest_ip="10.96.91.2",
    provider_client="retained-primary",
    additional_desktops=(
        deployment.Application("office", 3423, "10.96.91.3", "Office", "Office team"),
        deployment.Desktop(
            "second", 3422, "10.96.91.4", "retained-second", "Second provider"
        ),
    ),
)
if (ROOT / "credentialing-lab").exists():
    other, secondary = site.additional_desktops
    site = replace(
        site,
        additional_desktops=(
            other,
            deployment.Credentialing(
                **vars(secondary), clinic_access=deployment.CREDENTIALING
            ),
        ),
    )
primary, second = site.clinicians()
shared = ROOT / "clinic.sock"
folder = ROOT / "registrations" / str(second.vmid)
web = {
    "client_id": "123456789-main.apps.googleusercontent.com",
    "client_secret": "private-inert",
}


def prepare():
    (ROOT / "assigned-desktop").write_text(json.dumps(primary.clinic_settings()))
    doc = dict(
        web,
        redirect_uris=[site.plan()["google"]["clinic"]],
        auth_uri=clinic.GOOGLE + "auth",
        token_uri="https://oauth2.googleapis.com/token",
    )
    (ROOT / "google-web.json").write_text(json.dumps({"web": doc}))


def subject(cfg, request):
    assert cfg == site and request["action"] == "registration"
    for i, m in enumerate(site.clinicians()):
        if request["desktop_profile"] == m.fingerprint():
            assert request["email"] == ("one", "two")[i] + "@example.invalid"
            return str(123456789 + i)
    raise ValueError("Wrong VM")


def browser(users):
    """Stub the remote services only. Use the operator's real local clinic."""
    base = replace(site, additional_desktops=site.additional_desktops[:1])
    review = admin.Review(
        candidate=ROOT / "candidate.json", folder=ROOT / "review", enrollment="new.json"
    )
    missing = ["enrollment", "enforcement"]
    received = []

    def inventory(current, label, addresses=(), comparison=None, command=None):
        assert current == base and not label
        if command is not None:
            assert command["action"] == "stage-additions"
            received.append(command["clients"])
            return {"roster": "roster-" + command["operation"], "count": 1}
        if addresses and missing:
            assert not folder.exists()
            return {"two_step": missing.pop(0), "position": 0}
        rows = [
            {
                "vmid": m.vmid,
                "email": users[0]["email"],
                "staff": None if m.application else users[0]["uuid"],
                "state": "Assigned",
                "warm": False,
                "uuid": f"60b73cf3-53b2-4ffa-9fb6-{m.vmid:012d}",
            }
            for m in base.profiles()
        ]
        return {
            "site": json.loads(json.dumps(base.settings())),
            "pin": "b" * 64,
            "prepare_clients": [second.desktop],
            "rows": rows,
            "verified": dict.fromkeys(addresses, "a" * 64),
        }

    with (
        patch.object(admin, "inventory", side_effect=inventory),
        patch.object(deployment, "load", side_effect=lambda *a: site if a else base),
        admin.Console(review) as server,
    ):
        review.show()
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            subprocess.run(
                [
                    "node",
                    Path(admin.__file__).resolve().parents[1] / "tests/admin-view.cjs",
                    "credentialing" if second.clinic_access else "register",
                ],
                input=f"http://{server.authority}/#{server.key}".encode(),
                timeout=90,
                check=True,
            )
        finally:
            server.shutdown()
            t.join(5)
    assert not missing and len(received) == 1
    secret = received[0][second.desktop]["secret"]
    for path in review.folder.iterdir():
        assert secret not in path.read_text()
    return received[0]


def switch(initial):
    """Run the private DB switch with the manager response supplied by the drill."""
    command = runpy.run_path(str(Path(admin.__file__).with_name("activate-roster")))
    args = SimpleNamespace(
        action="clients",
        route_review=None,
        revision="b" * 24,
        original=ROOT / "original.json",
        candidate=ROOT / "candidate.json",
        outcome="candidate",
    )

    def confirm(app, action, revision, data, loaded):
        assert app.local is None and app.desk.parent == ROOT
        req = json.loads(data)
        assert req["registrations"] == {
            second.desktop: registration.pin(initial[second.desktop])
        }
        assert loaded == (site if args.outcome == "candidate" else primary)
        assert (
            req["outcome"] == args.outcome
            and action == "clients"
            and revision == args.revision
        )
        assert initial[second.desktop]["secret"].encode() not in data

    run = command["run"]

    def load(path):
        return {args.original: primary, args.candidate: site}[path]

    with patch.object(deployment, "load", side_effect=load):
        with patch.dict(run.__globals__, confirm=Mock(side_effect=ValueError)):
            try:
                run(args)
            except ValueError:
                pass
            else:
                raise AssertionError("Unconfirmed client was activated")
        with clinic.database(primary):
            observe.drained(primary)
        with patch.dict(run.__globals__, confirm=confirm):
            for outcome in (
                "candidate",
                "candidate",
                "original",
                "original",
                "candidate",
            ):
                args.outcome = outcome
                run(args)
    print(
        "PASS private client command, refused manager check, activation and rollback retries",
        flush=True,
    )


def remove_second(initial):
    """The second clinician leaves after both sessions have ended."""
    folder = ROOT / "removal"
    folder.mkdir(mode=0o700)
    remaining = site.without([second.vmid])
    revision, account = "9" * 24, "b" * 64
    expected = {second.desktop: registration.pin(initial[second.desktop])}
    args = SimpleNamespace(revision=revision, action="plan-removal", route_review=None)
    paths = admin.removal_files(folder, revision)
    receipt = {
        "original": site.fingerprint(),
        "candidate": remaining.fingerprint(),
        "revision": revision,
        "account": account,
    }
    for path, data in zip(paths, (site.settings(), remaining.settings(), receipt)):
        registration.save(folder, path.name, data)
    run = runpy.run_path(str(Path(admin.__file__).with_name("activate-roster")))[
        "remove"
    ]
    calls = []

    def load(path=None):
        if path:
            return deployment.parse(json.loads(path.read_bytes()))
        return remaining if args.action == "release-removal" else site

    def confirm(app, action, result, data, loaded):
        fields = json.loads(data)
        assert fields["removal"] == account and fields["registrations"] == expected
        assert initial[second.desktop]["secret"].encode() not in data
        assert fields["candidate"] == remaining.fingerprint()
        assert loaded == remaining and result == revision
        calls.append(action)

    with (
        patch.object(deployment, "load", side_effect=load),
        patch.dict(
            run.__globals__,
            confirm=confirm,
            acceptance=lambda app, removed: json.dumps({"absent": removed}).encode(),
        ),
    ):
        with clinic.database(primary):
            run(args, folder)
            args.action = "release-removal"
            try:
                run(args, folder)
            except subprocess.CalledProcessError:
                pass
            else:
                raise AssertionError("Released while second client enabled")
            observe.drained(site)
            # Retiring access must also work if staff have already been deactivated.
            subprocess.run(
                [
                    "mariadb",
                    "--no-defaults",
                    "--protocol=socket",
                    "--socket=" + str(ROOT / "mysql.sock"),
                    "workslab",
                    "-e",
                    "UPDATE users SET active=0 WHERE username='labsecond'",
                ],
                check=True,
                timeout=5,
            )
            assert len(admin.staff(site)) == 1
        args.action = "disable-removed"
        with patch.dict(run.__globals__, confirm=Mock(side_effect=ValueError)):
            try:
                run(args, folder)
            except ValueError:
                pass
            else:
                raise AssertionError("Retirement without manager confirmation")
        with clinic.database(primary):
            observe.drained(site)
        run(args, folder)
        run(args, folder)
        with clinic.database(primary):
            observe.drained(remaining)
        args.action = "retry-removal"
        args.outcome = args.candidate = args.original = None
        with patch.object(admin, "BASE", folder):
            run.__globals__["run"](args)
        with clinic.database(primary):
            args.action = "release-removal"
            run(args, folder)
    assert calls == ["plan-removal", "clients", "clients", "retry-removal", "release"]
    assert not any((ROOT / name).exists() for name in ("db.pid", "mysql.sock"))
    print(
        "PASS removal after staff deactivation, enabled client refused, private DB retry, remaining client verified",
        flush=True,
    )


def failed_batch(who):
    """A valid first insert must disappear if the next clinician is missing."""
    valid = {
        "client": second.provider_client,
        "callback": second.callback(),
        "uuid": who["uuid"],
        "staffEmail": who["email"],
        "secret": "a" * 86,
        **({"clinic_access": second.clinic_access} if second.clinic_access else {}),
    }
    invalid = {
        **valid,
        "client": "missing",
        "callback": "https://missing.example.invalid/workspace/callback",
        "staffEmail": "missing@example.invalid",
        "secret": "b" * 86,
    }
    payload = {
        "primary": primary.clinic_settings(),
        "action": "prepare",
        "current": [primary.provider_client],
        "rows": [valid, invalid],
    }
    try:
        registration.apply_clients(payload)
    except subprocess.CalledProcessError:
        pass
    else:
        raise RuntimeError("Accepted unlinked clinician")
    # Count all clients, including disabled rows. A second connection observes only commits.
    count = subprocess.check_output(
        [
            "mariadb",
            "--no-defaults",
            "--protocol=socket",
            "--socket=" + str(ROOT / "mysql.sock"),
            "-N",
            "-B",
            "workslab",
            "-e",
            "SELECT COUNT(*) FROM oauth_clients WHERE client_id IN ('retained-second','missing')",
        ],
        timeout=5,
    )
    assert count.strip() == b"0"
    print(
        "PASS invalid second registration left no first client in the database",
        flush=True,
    )


def verify():
    import http.client

    with clinic.database(primary):
        users = admin.staff(site)
        assert len(users) == 2
        who = next(row for row in users if row["email"] == "two@example.invalid")
        key = admin.person(who)["key"]
        changes = [
            {
                "prepare_client": True,
                "vmid": second.vmid,
                "label": second.desktop,
                "group": second.staff_group,
                "application": second.title,
                "email": who["email"],
                "person": key,
            }
        ]

        def stage():
            return registration.prepare(primary, site, changes, {key: who})

        assert who["groups"] == [second.staff_group] and who["authorized"] is (
            not second.clinic_access
        )
        failed_batch(who)
        initial = (
            browser(users)
            if os.environ.get("DOD_PAIR_ADMIN_CHROME") == "1"
            else stage()
        )
        assert initial == stage() == registration.clients(primary, site, "check")
        observe.drained(primary)
        path = folder / "fixture.json"
        before = path.read_bytes()
        try:
            path.write_text(json.dumps(dict(initial[second.desktop], secret="wrong")))
            try:
                stage()
            except subprocess.CalledProcessError:
                pass
            else:
                raise RuntimeError("Replaced secret accepted")
        finally:
            path.write_bytes(before)
    switch(initial)
    with clinic.database(primary):
        observe.drained(site)
        try:
            stage()
        except subprocess.CalledProcessError:
            pass
        else:
            raise RuntimeError("Restaging an enabled client succeeded")
        print(
            "PASS disabled registration, retry, invalid secret refusal, activation and rollback",
            flush=True,
        )
        apps = clinic.retained_apps(site, web)
        for app in apps:
            clinic.rehearse(app)
            app.revoke()
        observe.drained(site)
        path = folder / "fixture.json"
        before = path.read_bytes()
        try:
            path.write_bytes((ROOT / "fixture.json").read_bytes())
            try:
                clinic.retained_apps(site, web)
            except ValueError:
                pass
            else:
                raise RuntimeError("Crossed clinic accepted")
        finally:
            path.write_bytes(before)
        print(
            "PASS two real registrations and account confirmation, wrong registration refused",
            flush=True,
        )

    def request(path, role="check"):
        conn = http.client.HTTPConnection(site.authority("clinic"))
        conn.sock = socket.socket(socket.AF_UNIX)
        conn.sock.settimeout(4)
        try:
            conn.sock.connect(str(path))
            conn.request(
                "GET",
                "/_pilot/clinic",
                headers={
                    "X-DOD-Authority": site.authority("clinic"),
                    "X-DOD-Clinic": role,
                },
            )
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    for iteration in range(2):
        proc = subprocess.Popen(
            [sys.executable, "-B", __file__, "serve"], stdin=subprocess.DEVNULL
        )
        try:
            deadline = time.monotonic() + 40
            while True:
                assert proc.poll() is None and time.monotonic() < deadline
                try:
                    assert request(shared)[0] == 403
                    break
                except (OSError, http.client.HTTPException):
                    time.sleep(0.1)
            for m in (second, primary):
                path = ROOT / m.clinic_socket("api")
                assert request(path) == (200, m.fingerprint().encode())
                assert request(path, "browser")[0] == 403
            observe.drained(site)
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
            assert proc.wait(timeout=38) == 0
        assert not any(
            (ROOT / name).exists()
            for name in (
                "db.pid",
                "mysql.sock",
                shared,
                primary.clinic_socket("api"),
                second.clinic_socket("api"),
            )
        )
        print(
            "PASS two independent clinic sockets, shared API denied, clean shutdown",
            iteration + 1,
            flush=True,
        )

    remove_second(initial)


if __name__ == "__main__":
    os.umask(0o077)
    with (
        patch.multiple(
            clinic, LAB=ROOT, BASE=ROOT, SOCKET=shared, manager_subject=subject
        ),
        # Never read a real Mac controller binding from the operator's home.
        patch.object(workspace, "BASE", ROOT),
        patch.object(deployment, "MAC", ROOT / "deployment.json"),
        patch.object(deployment, "load", return_value=site),
    ):
        if sys.argv[1] == "serve":
            clinic.main("serve")
        else:
            {"prepare": prepare, "verify": verify}[sys.argv[1]]()
