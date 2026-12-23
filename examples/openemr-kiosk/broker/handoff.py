"""One-worker lab broker for an OAuth code issued in the employee's browser."""

import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import time
from http.cookies import SimpleCookie
from pathlib import Path
from threading import Lock
from urllib.parse import urlencode, urlsplit

from maintenance.identity import asset

COOKIE = "__Host-dod-login"


def cookie(value):
    return (
        "Set-Cookie",
        (
            f"{COOKIE}={value}; Max-Age={300 if value else 0}; "
            "Path=/; Secure; HttpOnly; SameSite=Lax"
        ),
    )


def challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def session_id(env):
    value = env.get("HTTP_X_DOD_SESSION", "")
    if not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("Missing desktop session")
    return value


class Handoff:
    """At most one pending authorization per dedicated VM. Restarts lose it."""

    def __init__(self, config, profile, clock=time.monotonic, *, receipts=None):
        self.clock = clock
        self.lock = Lock()
        self.pending = {}
        self.receipts = receipts
        self.server = config["server"]
        parsed = urlsplit(self.server)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.query
            or parsed.fragment
            or self.server.endswith("/")
            or not re.fullmatch(r"(/[A-Za-z0-9_-]+)*", parsed.path)
        ):
            raise ValueError("Expected a fixed HTTPS OpenEMR installation")
        self.issuer = parsed
        self.context = ssl.create_default_context()
        self.bindings = config["bindings"]
        ids, users, clients = set(), set(), set()
        for key, row in self.bindings.items():
            if (
                not re.fullmatch("[a-f0-9]{64}", key)
                or not re.fullmatch("[0-9]{1,40}", row["google_id"])
                or not re.fullmatch("[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}", row["uuid"])
                or not row["client_id"]
                or not row["secret"]
                or row["uuid"] in users
                or row["google_id"] in ids
                or row["client_id"] in clients
            ):
                raise ValueError("Expected distinct staff, Google and confidential client IDs")
            ids.add(row["google_id"])
            users.add(row["uuid"])
            clients.add(row["client_id"])
        scopes = [s for s in profile["provider"]["scopes"] if s != "offline_access"]
        if (
            profile["provider"]["role"] != "user"
            or len(set(scopes)) != len(scopes)
            or "openid" not in scopes
            or "api:oemr" not in scopes
            or not any(s.startswith("user/") for s in scopes)
            or any(
                s not in {"openid", "api:oemr", "api:port", "api:fhir"}
                and not re.fullmatch(r"user/[a-zA-Z0-9_-]+\.(read|write)", s)
                for s in scopes
            )
        ):
            raise ValueError("Expected the provider scope manifest")
        self.scopes = scopes
        for row in self.bindings.values():
            self.scopes_for(row)

    def scopes_for(self, row):
        # Only the installed per-VM binding can select a different manifest.
        # Never take scopes from a browser request or a guest header.
        if "clinic_access" not in row:
            return self.scopes
        from pilot.deployment import CREDENTIALING, CREDENTIAL_SCOPES

        if row["clinic_access"] != CREDENTIALING:
            raise ValueError("Unrecognized clinic access policy")
        return CREDENTIAL_SCOPES

    @classmethod
    def configured(cls, credentials):
        folder = Path(credentials)
        receipts = None
        if os.environ.get("DOD_CLINIC_RECEIPTS") == "1":
            receipts = Path(os.environ["RUNTIME_DIRECTORY"])
        return cls(
            json.loads((folder / "handoff.json").read_bytes()),
            json.loads((folder / "oauth-client-profiles.json").read_bytes()),
            receipts=receipts,
        )

    @staticmethod
    def callback(desk):
        return f"https://{desk.host}/workspace/callback"

    def matches(self, key, subject):
        row = self.bindings.get(key)
        return row is not None and row["google_id"] == subject

    def matches_provider(self, key, env):
        row = self.bindings.get(key)
        return (
            row is not None
            and env.get("HTTP_X_DOD_SERVER") == self.server
            and env.get("HTTP_X_DOD_CLIENT") == row["client_id"]
        )

    def handle(self, desk, subject, env):
        key = asset(desk)
        if not self.matches(key, subject):
            raise ValueError("Unassigned Google identity")
        row = self.bindings[key]
        path = env["PATH_INFO"]
        with self.lock:
            now = self.clock()
            current = self.pending.get(key)
            if current and (now >= current["expires"] or subject != current["subject"]):
                del self.pending[key]
                current = None
            if path == "/signin":
                state = secrets.token_urlsafe(32)
                browser = secrets.token_urlsafe(32)
                verifier = secrets.token_urlsafe(48)
                self.pending[key] = {
                    "subject": subject,
                    "expires": now + 300,
                    "state": state,
                    "browser": browser,
                    "verifier": verifier,
                }
                params = urlencode(
                    {
                        "response_type": "code",
                        "response_mode": "fragment",
                        "client_id": row["client_id"],
                        "redirect_uri": self.callback(desk),
                        "scope": " ".join(self.scopes_for(row)),
                        "code_challenge": challenge(verifier),
                        "code_challenge_method": "S256",
                        "state": state,
                    }
                )
                url = self.server + "/oauth2/default/workspace-authorize?" + params
                if self.receipts is not None:
                    # One pending sign-in per VM. Store no URL, code or verifier.
                    record = {
                        "digest": hashlib.sha256(params.encode("ascii")).hexdigest(),
                        "started": time.clock_gettime(time.CLOCK_BOOTTIME),
                    }
                    dest = self.receipts / (key + ".signin")
                    tmp = dest.with_suffix(".next")
                    tmp.write_text(json.dumps(record))
                    tmp.replace(dest)
                return "200 OK", url.encode(), [cookie(browser)]
            if path == "/guest-handoff":
                session = session_id(env)
                if not current or "session" not in current:
                    return "425 Too Early", b"", []
                if session != current["session"] or not self.matches_provider(key, env):
                    raise ValueError("Incorrect desktop")
                # Consume before network I/O. Even a timeout cannot retry this code.
                del self.pending[key]
            else:
                cookies = SimpleCookie(env.get("HTTP_COOKIE", ""))
                if (
                    not current
                    or COOKIE not in cookies
                    or "browser" not in current
                    or not secrets.compare_digest(current["browser"], cookies[COOKIE].value)
                ):
                    raise ValueError("Missing browser binding")
                if path == "/callback" and "state" in current:
                    if env.get("QUERY_STRING"):
                        raise ValueError("Expected a fragment callback")
                    return "200 OK", Path(__file__).with_name("callback.html").read_bytes(), []
                if path == "/complete" and "state" in current:
                    args = env["dod.response"]
                    if (
                        args.get("state") != [current["state"]]
                        or "error" in args
                        or len(args.get("code", [])) != 1
                        or not args["code"][0]
                    ):
                        raise ValueError("Invalid callback")
                    current.pop("state")
                    current.update(code=args["code"][0], expires=now + 50)
                    return "204 No Content", b"", []
                if path == "/approved" and "code" in current:
                    return "204 No Content", b"", []
                if path == "/bind" and "code" in current:
                    current["session"] = session_id(env)
                    current.pop("browser")
                    return "204 No Content", b"", [cookie("")]
                raise ValueError("Wrong stage")
        result = self.exchange(desk, row, current)
        if self.clock() >= current["expires"]:
            raise ValueError("Authorization expired")
        return "200 OK", result, []

    def exchange(self, desk, row, current):
        conn = http.client.HTTPSConnection(
            self.issuer.hostname, self.issuer.port, timeout=5, context=self.context
        )
        try:
            body = urlencode(
                {
                    "grant_type": "authorization_code",
                    "code": current["code"],
                    "code_verifier": current["verifier"],
                    "redirect_uri": self.callback(desk),
                    "client_id": row["client_id"],
                    "client_secret": row["secret"],
                }
            )
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            if self.receipts is not None:
                # Private retained clinic only. Never send the session itself
                # or change the token request for a regular OpenEMR issuer.
                headers["X-DOD-Lease"] = hashlib.sha256(
                    current["session"].encode("ascii")
                ).hexdigest()
            conn.request(
                "POST",
                self.issuer.path + "/oauth2/default/token",
                body,
                headers,
            )
            response = conn.getresponse()
            if (
                response.status != 200
                or response.getheader("Content-Type", "").split(";")[0] != "application/json"
            ):
                raise ValueError("Token refused")
            payload_bytes = response.read(131073)
            data = json.loads(payload_bytes)
        finally:
            conn.close()
        # Metadata check on a direct TLS token response only. Never accept a
        # JWT from the viewer or guest. OpenEMR verifies it on API requests.
        if len(payload_bytes) > 131072 or "refresh_token" in data:
            raise ValueError("Unexpected token response")
        token = data["access_token"]
        header, payload, signature = token.split(".")
        claims = json.loads(
            base64.b64decode(payload + "=" * (-len(payload) % 4), altchars=b"-_", validate=True)
        )
        scopes = self.scopes_for(row)
        envelope = set(data["scope"].split())
        if (
            envelope
            not in (set(scopes), {s for s in scopes if not s.startswith("api:")})
            or not header
            or not signature
            or claims["sub"] != row["uuid"]
            or claims["aud"] not in (row["client_id"], [row["client_id"]])
            or not isinstance(claims["scopes"], list)
            or set(claims["scopes"]) != set(scopes)
            or data["token_type"] != "Bearer"
            or type(data["expires_in"]) is not int
            or not 0 < data["expires_in"] <= 3600
        ):
            raise ValueError("Unexpected OpenEMR grant")
        return json.dumps(
            {
                "access_token": token,
                "token_type": "Bearer",
                "expires_in": data["expires_in"],
                "scope": " ".join(scopes),
                "server": self.server,
                "client_id": row["client_id"],
            }
        ).encode()
