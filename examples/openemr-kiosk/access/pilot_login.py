"""Loopback Directory approval. Offline access requires explicit opt-in."""

import http.client
import json
import os
import re
import secrets
import stat
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from broker.handoff import challenge

from . import refresh

RETURN = "/directory-return"


def redirect(port):
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("Expected a local callback port")
    return f"http://127.0.0.1:{port}" + RETURN


def client(path, port):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_size > 16384
    ):
        raise ValueError("Expected a private Directory client")
    web = json.loads(path.read_bytes())["web"]
    if (
        web["redirect_uris"] != [redirect(port)]
        or web.get("javascript_origins")
        or web["token_uri"] != "https://oauth2.googleapis.com/token"
        or web["auth_uri"] != "https://accounts.google.com/o/oauth2/auth"
        or not re.fullmatch(
            r"[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com", web["client_id"]
        )
        or not web["client_secret"]
    ):
        raise ValueError("Use a dedicated Google web client")
    return {key: web[key] for key in ("client_id", "client_secret")}


def authorization(client_id, state, verifier, *, port, renewable=False):
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect(port),
            "response_type": "code",
            "state": state,
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
            "scope": refresh.USER_SCOPE,
            "include_granted_scopes": "false",
            "access_type": "offline" if renewable else "online",
            "prompt": "select_account consent",
        }
    )


def callback(query, state):
    data = parse_qs(
        query, keep_blank_values=True, strict_parsing=True, max_num_fields=12
    )
    if len(data.get("state", [])) != 1 or not secrets.compare_digest(
        data["state"][0], state
    ):
        raise ValueError("Invalid state")
    if "error" in data:
        raise PermissionError("Directory consent cancelled")
    (code,) = data["code"]
    if not code or data.get("scope") != [refresh.USER_SCOPE]:
        raise ValueError("Unexpected callback")
    return code


def token_request(fields):
    conn = http.client.HTTPSConnection("oauth2.googleapis.com", 443, timeout=10)
    started = int(time.time())
    try:
        body = urlencode(fields)
        conn.request(
            "POST",
            "/token",
            body,
            {"Content-Type": "application/x-www-form-urlencoded"},
        )
        response = conn.getresponse()
        if (
            response.status != 200
            or response.headers.get_content_type() != "application/json"
        ):
            raise ValueError("Directory grant failed")
        return json.loads(response.read(32768)), started
    finally:
        conn.close()


def exchange(web, verifier, code, port):
    return token_request(
        dict(
            web,
            code=code,
            code_verifier=verifier,
            grant_type="authorization_code",
            redirect_uri=redirect(port),
        )
    )


class Ineligible(ValueError):
    pass


def select(grant, started, email, key):
    if (
        grant["token_type"] != "Bearer"
        or grant["scope"] != refresh.USER_SCOPE
        or "refresh_token" in grant
        or type(grant["expires_in"]) is not int
        or not 45 < grant["expires_in"] <= 3600
        or not re.fullmatch(r"[!-~]{1,8192}", grant["access_token"])
        or not re.fullmatch(r"[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+", email)
        or not re.fullmatch("[a-f0-9]{64}", key)
    ):
        raise ValueError("Invalid Directory grant or assignment")
    user = refresh.directory_reader(grant["access_token"])(quote(email, safe="@"))
    uid = user.get("id", "") if isinstance(user, dict) else ""
    if not re.fullmatch("[0-9]{1,40}", uid) or not refresh.google_permits(
        user, uid, email
    ):
        raise Ineligible("Directory identity or MFA mismatch")
    return {
        "asset": key,
        "email": email,
        "google_id": uid,
        "scope": refresh.USER_SCOPE,
        "access_token": grant["access_token"],
        "expires": started + grant["expires_in"],
    }


class Reader(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # The request may include an OAuth code.

    def answer(self, status, message, location=None):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header(
            "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
        )
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(message.encode())

    def do_GET(self):
        parsed = urlsplit(self.path)
        if (
            self.headers.get_all("Host") != [self.server.host]
            or parsed.netloc
            or parsed.scheme
        ):
            return self.answer(400, "Invalid local request.")
        if self.path == "/directory-start":
            return self.answer(303, "", self.server.location)
        if parsed.path != RETURN:
            return self.answer(404, "Unknown path.")
        try:
            self.server.code = callback(parsed.query, self.server.state)
        except PermissionError:
            self.server.cancelled = True
            return self.answer(403, "Cancelled. No desktop was approved.")
        except (KeyError, TypeError, ValueError):
            return self.answer(400, "Invalid return. No desktop was approved.")
        self.answer(
            200,
            "Google returned to the private pilot. Close this tab. The manager will verify eligibility.",
        )


class Loopback(HTTPServer):
    def handle_error(self, *args):
        pass

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(4)
        return conn, address


def consent(web, *, port, renewable=False):
    verifier = secrets.token_urlsafe(48)
    host = urlsplit(redirect(port)).netloc
    with Loopback(("127.0.0.1", port), Reader) as server:
        server.host = host
        server.code = None
        server.cancelled = False
        server.timeout = 1
        server.state = secrets.token_urlsafe(32)
        server.location = authorization(
            web["client_id"], server.state, verifier, port=port, renewable=renewable
        )
        end = time.monotonic() + 600
        print(
            "Open http://"
            + host
            + "/directory-start with the Workspace administrator.",
            flush=True,
        )
        while not server.code:
            if server.cancelled or time.monotonic() >= end:
                raise PermissionError("Approval unavailable")
            server.handle_request()
    return exchange(web, verifier, server.code, port)


def read(web, email, key, port):
    return select(*consent(web, port=port), email, key)
