"""Verify a sealed provider VM without starting Chromium or requesting a grant."""

import hashlib
import http.client
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

LIB = Path("/usr/local/lib/dod-kiosk")
WEB = Path("/srv/dod-web")
BASE = Path("/etc/dod-kiosk")
HOSTS = (Path("/etc/hosts"), Path("/etc/cloud/templates/hosts.debian.tmpl"))


def require(value):
    if not value:
        raise ValueError("Check the assigned credentialing guest")


def tree_digest(root):
    files = {}
    for path in [root, *root.rglob("*")]:
        info = path.lstat()
        require(not path.is_symlink() and info.st_uid == 0 and not info.st_mode & 0o022)
        if path.is_dir():
            continue
        require(path.is_file() and info.st_nlink == 1)
        files[path.relative_to(root).as_posix()] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def main():
    sys.path.insert(0, str(LIB))
    from deployment import CREDENTIALING, load

    site = load(LIB / "deployment.json", owner=0)
    require(
        os.geteuid() == 0
        and site.assignment == "https"
        and site.clinic_access == CREDENTIALING
        and not site.additional_desktops
        and site.guest == socket.gethostname()
    )
    host = site.host("clinic")
    line = "127.0.0.1 " + host + " # dod-clinic"
    if sys.argv[1] == "hosts":
        for path in HOSTS:
            require(
                path.is_file()
                and not path.is_symlink()
                and path.stat().st_uid == 0
                and host not in path.read_text()
            )
        for path in HOSTS:
            with path.open("a") as out:
                out.write("\n" + line + "\n")
        return
    from access_check import provider_identity

    require(sys.argv[1] == "check" and tree_digest(WEB) == sys.argv[2])
    for path in HOSTS:
        require([row for row in path.read_text().splitlines() if host in row] == [line])
    require(socket.gethostbyname(host) == "127.0.0.1")
    (url,) = [
        r.split("=", 1)[1]
        for r in (BASE / "config").read_text().splitlines()
        if r.startswith("DOD_URL=")
    ]
    require(provider_identity(url) == (site.origin("clinic"), site.provider_client))
    for port in (site.clinic_port, site.https_port, 8766):
        rows = subprocess.check_output(
            ["ss", "-Hlt4n", f"sport = :{port}"], text=True
        ).splitlines()
        require([row.split()[3] for row in rows] == [f"127.0.0.1:{port}"])
        require(not subprocess.check_output(["ss", "-Hlt6n", f"sport = :{port}"]))
    # The management bridge serves only the controller during commissioning.
    with socket.socket() as check:
        check.settimeout(3)
        try:
            check.connect((site.gateway, site.clinic_port))
        except ConnectionRefusedError:
            pass
        else:
            raise ValueError("Unexpected upstream clinic")
    session = url.removeprefix("http://127.0.0.1:8765") + "session"
    for origin, code in (
        ("http://127.0.0.1:8765", 204),
        ("https://example.invalid", 403),
    ):
        conn = http.client.HTTPConnection("127.0.0.1", 8766, timeout=3)
        try:
            conn.request("OPTIONS", session, headers={"Origin": origin})
            require(conn.getresponse().status == code)
        finally:
            conn.close()
    print(
        json.dumps(
            {
                "X-DOD-Server": site.origin("clinic"),
                "X-DOD-Client": site.provider_client,
            }
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 - never log site or client data
        frame = error.__traceback__
        while frame.tb_next and frame.tb_next.tb_frame.f_code.co_filename == __file__:
            frame = frame.tb_next
        sys.exit(f"Credentialing check at {frame.tb_lineno}")
