"""First Google login for the reviewed employee on the retained Mac."""

import argparse
import base64
import contextlib
import hashlib
import http.client
import http.server
import json
import re
import secrets
import selectors
import shlex
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

from netbird import employee_login as employee
from netbird import enrollment_login as login
from netbird import pilot as netbird
from pilot import admin, credentialing_identity, workspace
from pilot import controller_move as move
from pilot.admin import need


def controller(app, payload):
    # Keep the code, PKCE verifier and nonce off the process list. Only the
    # controller sees the tokens. Its read-only owner check is separate.
    code = "import sys,types,json\n"
    source = bytearray()
    for name in ("enrollment_login", "employee_login"):
        raw = (move.ROOT / "netbird" / (name + ".py")).read_bytes()
        code += f"""mod=types.ModuleType('{name}')
sys.modules[mod.__name__]=mod
exec(compile(sys.stdin.buffer.read({len(raw)}),'{name}.py','exec'),mod.__dict__)
"""
        source.extend(raw)
    code += "print(json.dumps(mod.run(json.load(sys.stdin.buffer))))"
    reply = move.remote(
        app.controller_ssh(),
        "cd ~/dod-netbird-pilot && " + shlex.join(["python3", "-B", "-c", code]),
        data=bytes(source) + json.dumps(payload).encode(),
        timeout=50,
    )
    need(len(reply) < 2048)
    return login.parse(reply)


def review(candidate, revision):
    app, after, email, subject, status = credentialing_identity.reviewed(
        candidate, revision, enrolling=True
    )
    pin = workspace.output(
        [*app.manager_ssh(), app.cfg.node, "sudo -n sha256sum /root/nb/ca.crt"]
    ).removesuffix("  /root/nb/ca.crt")
    need(re.fullmatch("[0-9a-f]{64}", pin))
    payload = {
        "site": app.cfg.fingerprint(),
        "pin": pin,
        "subject": subject,
        "connector": status.decode().splitlines()[1],
        "email": hashlib.sha256(email.encode()).hexdigest(),
        "address": hashlib.sha256(email.casefold().encode()).hexdigest(),
    }
    return app, after, payload


def parameters(expected):
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    return verifier, {
        "client_id": employee.CLIENT,
        "redirect_uri": expected["redirect"],
        "scope": "openid profile email",
        "response_type": "code",
        "state": secrets.token_urlsafe(32),
        "nonce": secrets.token_urlsafe(32),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }


def probe(site, expected, params):
    host = site.host("login")
    origin = site.origin("login")
    need(
        expected["issuer"] == origin + "/oauth2"
        and re.fullmatch("google-[a-z0-9]{1,80}", expected["connector"])
        and set(socket.gethostbyname_ex(host)[2]) == {"127.0.0.1"}
    )
    path = login.AUTH + "/" + expected["connector"] + "?" + urlencode(params)
    # Check the real browser-facing HTTPS route. Do not follow the Google redirect.
    with contextlib.closing(
        http.client.HTTPSConnection(
            host, site.https_port, context=ssl.create_default_context(), timeout=8
        )
    ) as conn:
        conn.connect()
        need(conn.sock.getpeername()[0] == "127.0.0.1")
        conn.request("GET", path)
        with conn.getresponse() as response:
            netbird.validate_google_redirect(
                response.status,
                response.getheader("Location"),
                expected["google"],
                origin,
            )


def authorization_code(path, state):
    args = login.query(path, "/")
    need(set(args) == {"code", "state"} and args["state"] == [state])
    (code,) = args["code"]
    need(re.fullmatch("[A-Za-z0-9_-]{16,512}", code))
    return code


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # The query may contain the authorization code.

    def do_GET(self):
        flow = self.server.flow
        if self.headers.get_all("Host") != [
            flow["host"]
        ] or not self.requestline.startswith("GET /?"):
            return self.send_error(403)
        try:
            code = authorization_code(self.path, flow["state"])
        except (ValueError, TypeError):
            return self.send_error(403)
        flow["code"] = code
        body = b"""<!doctype html><meta charset="utf-8"><title>OpenEMR workspace</title>
        <h1>Sign-in received</h1><p>Return to the workspace operator to check your account.
        This step does not give access to a desktop. You can close this tab.</p>"""
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
        )
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Listener(http.server.HTTPServer):
    allow_reuse_address = False
    allow_reuse_port = False

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(3)
        return sock, addr

    def handle_error(self, *args):
        pass  # No callback tracebacks on interrupted client connections.


class Listener6(Listener):
    address_family = socket.AF_INET6


@contextlib.contextmanager
def callback(redirect, state):
    port = employee.callback(redirect)
    hosts = {
        a[4][0] for a in socket.getaddrinfo("localhost", port, type=socket.SOCK_STREAM)
    }
    need(hosts and hosts <= {"127.0.0.1", "::1"})
    flow = {"host": f"localhost:{port}", "state": state}
    with contextlib.ExitStack() as stack:
        poll = stack.enter_context(selectors.DefaultSelector())
        for host, cls in (("127.0.0.1", Listener), ("::1", Listener6)):
            server = stack.enter_context(cls((host, port), Handler))
            server.flow = flow
            poll.register(server, selectors.EVENT_READ)

        def wait():
            end = time.monotonic() + 300
            while "code" not in flow:
                ready = poll.select(max(0, end - time.monotonic()))
                if not ready or time.monotonic() >= end:
                    raise TimeoutError("Sign-in expired")
                ready[0][0].fileobj.handle_request()
            return flow.pop("code")

        yield wait


def run(candidate, revision, sign_in):
    app, after, payload = review(candidate, revision)
    expected = controller(app, payload)
    need(all(expected[k] == payload[k] for k in ("connector", "email", "subject")))
    # Never reuse the test transaction's state or challenge in the browser.
    probe(app.cfg, expected, parameters(expected)[1])
    verifier, params = parameters(expected)
    with callback(expected["redirect"], params["state"]) as wait:
        url = (
            expected["issuer"]
            + "/auth/"
            + expected["connector"]
            + "?"
            + urlencode(params)
        )
        if not sign_in:
            return "Verified private Google redirect, manual approval and local callback. No employee signed in."
        admin.audit(admin.BASE, "employee-login-started", revision, 1)
        print(
            "Choose the reviewed Google account in the browser on this Mac.", flush=True
        )
        subprocess.run(
            ["/usr/bin/open", url], check=True, capture_output=True, timeout=10
        )
        code = wait()
    # Verify the registration, Directory and manual approval setting again after MFA.
    current, proposed, fresh = review(candidate, revision)
    need((current.cfg, proposed, fresh) == (app.cfg, after, payload))
    data = {"code": code, "verifier": verifier, "nonce": params["nonce"]}
    need(
        controller(current, dict(payload, expected=expected, exchange=data))
        == {"attempted": True}
    )
    _, final, _, subject, status = credentialing_identity.reviewed(candidate, revision)
    need(
        final == after
        and subject == payload["subject"]
        and status == b"pending-approval\n"
    )
    admin.audit(admin.BASE, "employee-login-pending", revision, 1)
    return "Verified the matching NetBird user is pending, blocked and has no groups."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("--candidate", type=Path, required=True)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "--install", action="store_true", help="Install a launcher for this proposal"
    )
    actions.add_argument(
        "--sign-in", action="store_true", help="Open Google and request a pending user"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check only, including from the installed launcher",
    )
    args = parser.parse_args()
    try:
        if args.install and not args.check:
            admin.install(
                admin.Review(candidate=args.candidate), employee_revision=args.revision
            )
            return
        print(run(args.candidate, args.revision, args.sign_in and not args.check))
    except (
        ValueError,
        TypeError,
        LookupError,
        OSError,
        http.client.HTTPException,
        subprocess.SubprocessError,
    ):
        sys.exit(
            "Could not confirm enrollment. Check the staged identity before retrying."
        )


if __name__ == "__main__":
    main()
