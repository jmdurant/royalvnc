"""Exercise the actual Mac service on a disposable stock OpenEMR installation."""

import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pilot import admin, clinic, deployment, observe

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
primary, second = site.clinicians()
shared = ROOT / "clinic.sock"
folder = ROOT / "registrations" / str(second.vmid)
web = {
    "client_id": "123456789-main.apps.googleusercontent.com",
    "client_secret": "private-inert",
}


def prepare():
    folder.mkdir(parents=True, mode=0o700)
    for m, dest in ((primary, ROOT), (second, folder)):
        (dest / "assigned-desktop").write_text(json.dumps(m.clinic_settings()))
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


def verify():
    import http.client

    with clinic.database(primary):
        assert len(admin.staff(site)) == 2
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


if __name__ == "__main__":
    os.umask(0o077)
    with (
        patch.multiple(
            clinic, LAB=ROOT, BASE=ROOT, SOCKET=shared, manager_subject=subject
        ),
        patch.object(deployment, "load", return_value=site),
    ):
        if sys.argv[1] == "serve":
            clinic.main("serve")
        else:
            {"prepare": prepare, "verify": verify}[sys.argv[1]]()
