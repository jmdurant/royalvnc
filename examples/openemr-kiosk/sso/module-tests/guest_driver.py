"""Bridge a disposable clinic to the pre-staged Debian guest. Never serves a deployed assignment."""

import ipaddress
import json
import os
import re
import secrets
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HOST = "lima-dod-kiosk-check"
SSH = [
    "ssh",
    "-F",
    str(Path.home() / ".lima/dod-kiosk-check/ssh.config"),
    "-o",
    "ControlPath=none",
    "-o",
    "ConnectTimeout=5",
    "-o",
    "ExitOnForwardFailure=yes",
]


class Claim(BaseHTTPRequestHandler):
    """Lab-only adapter between the guest AccessCheck and the real pending Handoff."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        if (
            self.path != "/guest-handoff"
            or self.headers.get_all("Host") != [self.server.manager + ":8445"]
            or self.headers.get_all("X-DOD-Server") != ["https://localhost:18449"]
            or self.headers.get_all("X-DOD-Client") != ["workspace-test"]
            or self.headers.get_all("Content-Length") != ["0"]
            or "Origin" in self.headers
            or "X-NetBird-User" in self.headers
            or not secrets.compare_digest(
                self.headers.get("X-DOD-Asset", ""), self.server.asset
            )
            or not secrets.compare_digest(
                self.headers.get("X-DOD-Session", ""), self.server.session
            )
        ):
            return self.send_error(403)
        if self.server.used:
            return self.send_error(425)
        self.server.used = True
        data = self.server.redeem()
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def run_guest(session, redeem):
    folder = os.environ["DOD_LAB_GUEST"]
    if not re.fullmatch(r"/tmp/dod-assigned\.[a-zA-Z0-9]{8}", folder):
        raise ValueError("Expected the private guest staging folder")
    here = Path(__file__).resolve().parent
    for src in (
        here / "flutter_guest.py",
        here.parents[1] / "launcher/desktop_request.py",
        here.parents[1] / "launcher/access_check.py",
    ):
        subprocess.run(
            [
                *SSH,
                HOST,
                f"cd {folder} && test $(stat -c %a .) = 700 && umask 077 && cat >{src.name}",
            ],
            input=src.read_bytes(),
            check=True,
            timeout=10,
        )

    manager = ipaddress.IPv4Address(os.environ["DOD_LAB_BROKER"])
    if manager not in ipaddress.IPv4Network("100.64.0.0/10"):
        raise ValueError("Expected the NetBird broker peer")
    subprocess.run(
        [
            "openssl",
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-x509",
            "-days",
            "1",
            "-keyout",
            "manager.key",
            "-out",
            "manager.crt",
            "-subj",
            "/CN=lab-broker",
            "-addext",
            "subjectAltName=IP:" + str(manager),
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
        ],
        stderr=subprocess.DEVNULL,
        check=True,
    )
    with HTTPServer(("127.0.0.1", 18451), Claim) as server:
        server.manager = str(manager)
        server.asset = secrets.token_hex(32)
        server.session = session
        server.used = False
        server.redeem = redeem
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain("manager.crt", "manager.key")
        server.socket = context.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        request = {
            "cert": Path("loop.crt").read_text(),
            "manager": str(manager),
            "ca": Path("manager.crt").read_text(),
            "asset": server.asset,
            "session": session,
        }
        cmd = f"cd {folder} && sudo -n ip netns exec dod-g setpriv --reuid=$(id -u) --regid=$(id -g) --clear-groups timeout 45 xvfb-run -a -s '-screen 0 1280x860x24' python3 -B flutter_guest.py"
        try:
            result = subprocess.run(
                [*SSH, HOST, cmd],
                input=json.dumps(request).encode(),
                stdout=subprocess.PIPE,
                timeout=50,
                check=True,
            )
            assert server.used and result.stdout.strip() == b"complete"
        finally:
            server.shutdown()
