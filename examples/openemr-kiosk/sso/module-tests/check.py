"""Run only in the private, disposable database created by run-lab."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import struct
import subprocess
import sys
import time
import urllib.parse as u
from dataclasses import dataclass
from email.parser import BytesParser
from html.parser import HTMLParser
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from broker.handoff import Handoff
from maintenance.identity import asset
from pilot import clinic

root = Path.cwd() / "openemr"
lab = Path(os.environ["LAB"])
if (
    not __debug__
    or lab != root.parent
    or not (lab / "isolated-lab").is_file()
    or not (lab / "mysql.sock").is_socket()
    or not (root.parent / "fixture.json").is_file()
):
    raise RuntimeError("Use run-lab with assertions enabled")
fixture = json.loads(Path("fixture.json").read_text())
prefix = "/openemr" if Path("mounted").exists() else ""
callback = fixture["callback"]
client = fixture["client"]
assert re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,79}", client)
ordinary_audience = "123456789-main.apps.googleusercontent.com"
desk_audience = "123456789-desktop.apps.googleusercontent.com"
binding = {
    "google_id": "123456789",
    "email": "demo@example.invalid",
    "hd": "example.invalid",
    "staff_id": 1,
    "staff_email": fixture["staffEmail"],
    "uuid": fixture["uuid"],
    "callback": callback,
}


class Browser:
    def __init__(self, mode=None, *, identity=None, clients=None, **policy):
        self.mode = mode
        self.policy = policy
        self.identity = identity or binding
        self.clients = clients
        self.cookies = {}
        self.verifier = secrets.token_urlsafe(48)
        self.args = {
            "response_type": "code",
            "response_mode": "fragment",
            "client_id": client,
            "redirect_uri": callback,
            "scope": Path("scopes").read_text().strip(),
            "state": secrets.token_urlsafe(32),
            "code_challenge": base64.urlsafe_b64encode(
                hashlib.sha256(self.verifier.encode()).digest()
            )
            .decode()
            .rstrip("="),
            "code_challenge_method": "S256",
        }

    def send(self, path, query=None, data=None, extra=None):
        settings = {**self.identity, **self.policy}
        if self.mode is not None:
            settings["google_mfa"] = self.mode
        api = path.startswith(("api/", "fhir/"))
        script = "/apis/dispatch.php" if api else "/oauth2/authorize.php"
        query = u.urlencode({"_REWRITE_COMMAND": "default/" + path, **(query or {})})
        body = u.urlencode(data or {}, doseq=True).encode()
        env = {
            "DOXIMITY_API_TOKEN": "lab-inert",
            "GV_API_TOKEN": "lab-inert",
            "PATH": os.environ["PATH"],
            "REDIRECT_STATUS": "200",
            "REQUEST_METHOD": "POST" if data is not None else "GET",
            "REQUEST_URI": prefix
            + ("/apis/default/" if api else "/oauth2/default/")
            + path
            + "?"
            + query,
            "SCRIPT_FILENAME": str(root) + script,
            "SCRIPT_NAME": prefix + script,
            "QUERY_STRING": query,
            "SERVER_PROTOCOL": "HTTP/1.1",
            "DOCUMENT_ROOT": str(root.parent if prefix else root),
            "SERVER_NAME": "clinic.invalid",
            "HTTP_HOST": "clinic.invalid",
            "SERVER_PORT": "443",
            "HTTP_COOKIE": "; ".join(k + "=" + v for k, v in self.cookies.items()),
            "HTTPS": "on",
            "REQUEST_SCHEME": "https",
            "REMOTE_ADDR": "127.0.0.1",
            "CONTENT_LENGTH": str(len(body)),
            "CONTENT_TYPE": "application/x-www-form-urlencoded",
            "OPENEMR_DESKTOP_CLIENTS": json.dumps(
                self.clients if self.clients is not None else {client: settings}
            ),
            "OPENEMR_DESKTOP_GOOGLE_SECRET": "demo-secret",
            "OPENEMR_DESKTOP_GOOGLE_CLIENT_ID": desk_audience,
            "OPENEMR_WORKSPACE_SSO": "pilot",
            **(extra or {}),
        }
        cmd = [
            "php-cgi",
            "-d",
            "pdo_mysql.default_socket=" + str(lab / "mysql.sock"),
            "-d",
            "mysqli.default_socket=" + str(lab / "mysql.sock"),
            "-d",
            "session.save_path=" + str(lab),
            "-d",
            "display_errors=0",
            "-d",
            "log_errors=1",
            "-d",
            "error_log=" + str(lab / "php.log"),
        ]
        r = subprocess.run(
            cmd,
            input=body,
            env=env,
            cwd=root,
            capture_output=True,
            check=True,
            timeout=20,
        )
        h, _, payload = r.stdout.partition(b"\r\n\r\n")
        headers = BytesParser().parsebytes(h)
        for value in headers.get_all("Set-Cookie", []):
            self.cookies.update({k: v.value for k, v in SimpleCookie(value).items()})
        status = int(headers.get("Status", "200").split()[0])
        location = headers.get("Location", "")
        assert r.returncode == 0 and headers and b"Fatal error" not in payload, (
            path,
            status,
        )
        if (
            path.startswith("workspace-") or path == "scope-authorize-confirm"
        ) and status != 404:
            assert "no-store" in ",".join(headers.get_all("Cache-Control", []))
            assert headers.get("Referrer-Policy") == "no-referrer"
        if status == 200 and path in ("workspace-mfa", "scope-authorize-confirm"):
            assert (lab / ("sess_" + self.cookies["authserverOpenEMR"])).is_file()
        if "authserverOpenEMR" in self.cookies:
            f = lab / ("sess_" + self.cookies["authserverOpenEMR"])
            if f.exists():
                raw = f.read_bytes()
                assert all(
                    k not in raw
                    for k in (b'"user_id";', b'"authUserID";', b'"claims";')
                ), "identity persisted in browser session"

        return status, location, payload


def db(query):
    return subprocess.check_output(
        [
            "mariadb",
            "--no-defaults",
            "--protocol=socket",
            "--socket=" + str(lab / "mysql.sock"),
            "-N",
            "workslab",
            "-e",
            query,
        ],
        text=True,
    ).strip()


def totp(offset=0):
    step = int(time.time()) // 30 + offset
    mac = hmac.digest(
        base64.b32decode(fixture["totp"]), struct.pack(">Q", step), "sha1"
    )
    index = mac[-1] & 15
    return (
        f"{(int.from_bytes(mac[index : index + 4], 'big') & 0x7FFFFFFF) % 1000000:06d}"
    )


def google(b, wrong_state=False, wrong_key=False, **changes):
    status, url, _ = b.send("workspace-authorize", b.args)
    assert status == 303 and u.urlsplit(url).hostname == "accounts.google.com"
    q = dict(u.parse_qsl(u.urlsplit(url).query))
    assert (
        q["prompt"] == "none"
        and q["client_id"] == desk_audience
        and q["login_hint"] == b.identity["google_id"]
        and q["code_challenge_method"] == "S256"
    )
    if b.mode in ("accept_recent", "observe", "google_only"):
        assert json.loads(q["claims"]) == {
            "id_token": {"amr": {"essential": True}, "auth_time": {"essential": True}}
        }
    else:
        assert "claims" not in q
    return google_return(b, q, wrong_state, wrong_key, **changes)


def google_return(b, q, wrong_state=False, wrong_key=False, **changes):
    claims = {
        "iss": "https://accounts.google.com",
        "iat": int(time.time()),
        "exp": int(time.time()) + 240,
        "nonce": q["nonce"],
        "aud": desk_audience,
        "email_verified": True,
        "email": b.identity["email"],
        "hd": b.identity["hd"],
        "sub": b.identity["google_id"],
    }
    claims.update(changes)
    b.callback = {
        "state": "wrong" if wrong_state else q["state"],
        "code": "fixture-code",
    }
    b.oidc = {
        "LAB_OIDC": json.dumps(
            {"challenge": q["code_challenge"], "claims": claims, "wrong_key": wrong_key}
        )
    }
    status, b.next_page, _ = b.send("workspace-return", b.callback, extra=b.oidc)
    return status


def form(b, **claims):
    assert google(b, **claims) == 303 and b.next_page.endswith("/workspace-mfa")
    status, _, page = b.send("workspace-mfa")
    assert status == 200 and b"password" not in page
    return re.search(rb'name="csrf_token_form" value="([^"]+)"', page).group(1).decode()


def deny(b, path, **kw):
    status, loc, _ = b.send(path, **kw)
    assert status == 403 and not loc, (path, status)


def check_refusals():
    b = Browser()
    for audience in (
        "",
        "bad",
        ordinary_audience,
        "999-other.apps.googleusercontent.com",
    ):
        deny(
            b,
            "workspace-authorize",
            query=b.args,
            extra={"OPENEMR_DESKTOP_GOOGLE_CLIENT_ID": audience},
        )
    assert (
        google(
            Browser("google_only"),
            aud=ordinary_audience,
            amr=["mfa"],
            auth_time=int(time.time()) - 1,
        )
        == 403
    )
    assert (
        google(
            Browser("google_only"),
            azp=ordinary_audience,
            amr=["mfa"],
            auth_time=int(time.time()) - 1,
        )
        == 403
    )
    b = Browser("google_only")
    consent(b, recent=True)
    deny(
        b,
        "scope-authorize-confirm",
        extra={
            "OPENEMR_DESKTOP_GOOGLE_CLIENT_ID": "123456789-rotated.apps.googleusercontent.com"
        },
    )
    b = Browser()
    # The same client reached the stock password form with our pilot flag off.
    assert b.send("authorize", b.args, extra={"OPENEMR_WORKSPACE_SSO": ""})[0] == 307
    assert (
        b"password" in b.send("provider/login", extra={"OPENEMR_WORKSPACE_SSO": ""})[2]
    )
    assert (
        b.send("workspace-authorize", b.args, extra={"OPENEMR_WORKSPACE_SSO": ""})[0]
        == 404
    )
    normal = Browser()
    assert (
        normal.send("authorize", {**normal.args, "client_id": "ordinary-test"})[0]
        == 307
    )
    assert b"password" in normal.send("provider/login")[2]
    deny(b, "authorize", query=b.args)
    deny(b, "authorize", data=b.args)
    deny(b, "authorize", query=b.args, data={"client_id": "ordinary-test"})
    for delta in [
        {"code_challenge_method": "plain"},
        {"code_challenge": ""},
        {"launch": "unexpected"},
        {"response_mode": "query"},
        {"redirect_uri": "https://other.invalid"},
        {"scope": b.args["scope"] + " offline_access"},
        {"scope": b.args["scope"] + " openid"},
    ]:
        deny(b, "workspace-authorize", query={**b.args, **delta})
    for delta in [
        {"sub": "999"},
        {"nonce": "wrong"},
        {"email_verified": False},
        {"hd": "other.invalid"},
        {"aud": "other"},
        {"email": "someone@example.invalid"},
        {"exp": int(time.time()) - 3600},
        {"wrong_state": True},
        {"wrong_key": True},
    ]:
        assert google(Browser(), **delta) == 403
    b = Browser()
    assert google(b) == 303
    deny(b, "workspace-return", query=b.callback, extra=b.oidc)
    b = Browser()
    assert google(b) == 303
    deny(b, "scope-authorize-confirm")
    b = Browser()
    assert google(b) == 303
    deny(b, "device/code", data={"proceed": 1})
    b = Browser()
    csrf = form(b)
    deny(b, "workspace-mfa", data={"csrf_token_form": csrf, "mfa_token": "bad"})
    assert db("SELECT mfa_fail_counter FROM users_secure WHERE id=1") == "1"
    b = Browser()
    csrf = form(b)
    wrong = next(
        f"{i:06d}"
        for i in range(10)
        if f"{i:06d}" not in {totp(n) for n in range(-2, 3)}
    )
    deny(b, "workspace-mfa", data={"csrf_token_form": csrf, "mfa_token": wrong})
    assert db("SELECT mfa_fail_counter FROM users_secure WHERE id=1") == "2"
    b = Browser()
    form(b)
    deny(b, "workspace-mfa", data={"csrf_token_form": "wrong", "mfa_token": totp()})
    for change, restore in [
        (
            "UPDATE users SET google_signin_email=NULL WHERE id=1",
            "UPDATE users SET google_signin_email='demo@alias.invalid' WHERE id=1",
        ),
        (
            "UPDATE users SET active=0 WHERE id=1",
            "UPDATE users SET active=1 WHERE id=1",
        ),
        (
            "UPDATE users_secure SET login_fail_counter=1000 WHERE id=1",
            "UPDATE users_secure SET login_fail_counter=0 WHERE id=1",
        ),
        (
            "UPDATE login_mfa_registrations SET name='Changed' WHERE user_id=1",
            "UPDATE login_mfa_registrations SET name='Pilot' WHERE user_id=1",
        ),
        (
            "UPDATE login_mfa_registrations SET user_id=2 WHERE user_id=1",
            "UPDATE login_mfa_registrations SET user_id=1 WHERE user_id=2",
        ),
        (
            "UPDATE oauth_clients SET is_enabled=0 WHERE client_id='workspace-test'",
            "UPDATE oauth_clients SET is_enabled=1 WHERE client_id='workspace-test'",
        ),
    ]:
        b = Browser()
        csrf = form(b)
        db(change)
        try:
            deny(
                b, "workspace-mfa", data={"csrf_token_form": csrf, "mfa_token": totp()}
            )
        finally:
            db(restore)
    assert (
        db("SELECT COUNT(*) FROM oauth_trusted_user WHERE client_id='workspace-test'")
        == "0"
    )
    print(
        "PASS stock login, opt-out, client restrictions, signed OIDC, MFA, policy changes and early consent refusals"
    )


@dataclass(frozen=True)
class Desk:
    host: str = "desk.example.invalid"
    provider = "demo"


class Fields(HTMLParser):
    def __init__(self):
        super().__init__()
        self.data = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if (
            tag == "input"
            and "name" in a
            and ("checked" in a or a["type"] == "hidden")
            and a["name"] != "persist_login"
        ):
            self.data.setdefault(a["name"], []).append(a.get("value", "on"))


def consent_page(b):
    status, _, page = b.send("scope-authorize-confirm")
    assert status == 200
    fields = Fields()
    fields.feed(page.decode())
    assert "csrf_token_form" in fields.data and "scope[openid]" in fields.data
    return fields.data


def consent(b, recent=False):
    if recent:
        assert google(b, amr=["pwd", "mfa"], auth_time=int(time.time()) - 5) == 303
        assert b.next_page.endswith("/scope-authorize-confirm")
    else:
        csrf = form(b)
        status, loc, _ = b.send(
            "workspace-mfa", data={"csrf_token_form": csrf, "mfa_token": totp()}
        )
        assert status == 303 and loc.endswith("/scope-authorize-confirm")
    return consent_page(b)


def check_cancel():
    b = Browser()
    values = consent(b)
    status, url, _ = b.send("device/code", data={**values, "deny": 1})
    assert status == 303 and url.startswith(callback + "#")
    args = dict(u.parse_qsl(u.urlsplit(url).fragment))
    assert args.get("error") == "access_denied" and "code" not in args
    assert (
        db("SELECT COUNT(*) FROM oauth_trusted_user WHERE client_id='workspace-test'")
        == "0"
    )
    print("PASS OpenEMR consent cancellation")


def check_google_mfa():
    def last_decision():
        return db(
            "SELECT FROM_BASE64(comments) FROM log WHERE user='labclinician' AND event='api' "
            "AND FROM_BASE64(comments) LIKE 'Workspace Google MFA decision%' ORDER BY id DESC LIMIT 1"
        )

    now = int(time.time())
    fresh = {"amr": ["mfa", "pwd"], "auth_time": now - 10}
    for mode in (None, "off", "observe"):
        b = Browser(mode)
        form(b, **fresh)
        deny(b, "scope-authorize-confirm")
    assert last_decision().endswith("observed recent MFA")
    b = Browser("unknown")
    deny(b, "workspace-authorize", query=b.args)
    for changes in [
        {"amr": None},
        {"auth_time": None},
        {"amr": "mfa"},
        {"amr": ["pwd", "swk"]},
        {"amr": ["mfa", 1]},
        {"amr": {"method": "mfa"}},
        {"amr": ["MFA"]},
        {"auth_time": str(now)},
        {"auth_time": True},
        {"auth_time": now + 600},
        {"iat": now - 100},
        {"auth_time": now - 300},
    ]:
        b = Browser("accept_recent")
        form(b, **{**fresh, **changes})
        deny(b, "scope-authorize-confirm")
    assert last_decision().endswith("stale evidence")
    for changes in [
        {"sub": "999"},
        {"wrong_key": True},
        {"wrong_state": True},
        {"nonce": "bad"},
    ]:
        assert google(Browser("accept_recent"), **fresh, **changes) == 403

    b = Browser("accept_recent")
    consent(b, recent=True)
    assert last_decision().endswith("accepted")
    deny(b, "workspace-return", query=b.callback, extra=b.oidc)
    b = Browser("accept_recent")
    values = consent(b, recent=True)
    b.mode = "observe"
    deny(b, "device/code", data={**values, "proceed": 1})
    b = Browser("accept_recent")
    values = consent(b, recent=True)
    db("UPDATE users SET active=0 WHERE id=1")
    try:
        deny(b, "device/code", data={**values, "proceed": 1})
    finally:
        db("UPDATE users SET active=1 WHERE id=1")
    assert db("SELECT mfa_fail_counter FROM users_secure WHERE id=1") == "2"

    # Cross the exact freshness boundary without changing the system clock.
    deadline = int(time.time()) + 90
    boundary = {"LAB_NOW": str(deadline)}
    b = Browser("accept_recent")
    assert google(b, amr=["mfa"], auth_time=deadline - 300) == 303
    values = consent_page(b)
    status, loc, _ = b.send(
        "device/code", data={**values, "proceed": 1}, extra=boundary
    )
    assert status == 303 and loc.endswith("/workspace-mfa")
    assert last_decision().endswith("expired during consent")
    assert b.send("workspace-mfa")[0] == 200
    deny(b, "device/code", data={**values, "proceed": 1})
    b = Browser("accept_recent")
    assert google(b, amr=["mfa"], auth_time=deadline - 300) == 303
    values = consent_page(b)
    status, loc, _ = b.send("device/code", data={**values, "deny": 1}, extra=boundary)
    assert status == 303 and loc.startswith(callback + "#")
    denied = u.parse_qs(u.urlsplit(loc).fragment)
    assert denied.get("error") == ["access_denied"] and "code" not in denied
    b = Browser("accept_recent")
    assert google(b, amr=["mfa"], auth_time=deadline - 300) == 303
    status, loc, _ = b.send("scope-authorize-confirm", extra=boundary)
    assert status == 303 and loc.endswith("/workspace-mfa")
    b = Browser("accept_recent")
    assert google(b, **fresh, exp=deadline) == 303
    assert b.next_page.endswith("/scope-authorize-confirm")
    status, loc, _ = b.send("scope-authorize-confirm", extra=boundary)
    assert status == 303 and loc.endswith("/workspace-mfa")
    assert (
        db("SELECT COUNT(*) FROM oauth_trusted_user WHERE client_id='workspace-test'")
        == "0"
    )
    print(
        "PASS Google MFA observation, fallback, signed identity, replay, policy and consent expiry"
    )


def silent_start(b=None):
    b = b or Browser("google_only")
    status, url, _ = b.send("workspace-authorize", b.args)
    assert status == 303
    q = dict(u.parse_qsl(u.urlsplit(url).query))
    assert q["prompt"] == "none"
    return b, q


def confirm(reason="consent_required", b=None):
    b, q = silent_start(b)
    status, location, page = b.send(
        "workspace-return", {"error": reason, "state": q["state"]}
    )
    assert status == 200 and not location and b"Confirm your Google account" in page
    assert b"/oauth2/default/workspace-confirm" in page
    assert q["state"].encode() not in page and binding["email"].encode() not in page
    parsed = Fields()
    parsed.feed(page.decode())
    assert set(parsed.data) == {"csrf_token_form"}
    return b, q, parsed.data


def retry(reason="consent_required", b=None):
    b, original, form = confirm(reason, b)
    status, url, _ = b.send("workspace-confirm", data=form)
    assert status == 303 and u.urlsplit(url).hostname == "accounts.google.com", status
    q = dict(u.parse_qsl(u.urlsplit(url).query))
    assert "prompt" not in q and "offline" not in q.values()
    for field in ("state", "nonce", "code_challenge"):
        assert original[field] != q[field]
    for field in (
        "client_id",
        "redirect_uri",
        "claims",
        "scope",
        "login_hint",
        "code_challenge_method",
    ):
        assert original[field] == q[field]
    return b, original, form, q


def check_confirmation():
    fresh = {"amr": ["pwd", "mfa"], "auth_time": int(time.time()) - 5}
    b, _, _, q = retry()
    assert google_return(b, q, **fresh) == 303 and b.next_page.endswith(
        "/scope-authorize-confirm"
    )
    consent_page(b)
    for error in ("access_denied", "server_error", "invalid_request"):
        b, original = silent_start()
        deny(b, "workspace-return", query={"error": error, "state": original["state"]})
    for changes in ({"state": "wrong"}, {"code": "mixed"}):
        b, original = silent_start()
        deny(
            b,
            "workspace-return",
            query={"error": "login_required", "state": original["state"], **changes},
        )
    b, _, form = confirm("account_selection_required")
    deny(b, "workspace-confirm", data={"csrf_token_form": "wrong"})
    deny(b, "workspace-confirm", data=form)
    b, _, form = confirm()
    deny(b, "workspace-confirm", query=form)
    b, _, form = confirm()
    deny(
        b,
        "workspace-confirm",
        data=form,
        extra={"LAB_NOW": str(int(time.time()) + 181)},
    )
    b, _, form, _ = retry("interaction_required")
    deny(b, "workspace-confirm", data=form)
    b, _, _, q = retry("login_required")
    deny(b, "workspace-return", query={"error": "login_required", "state": q["state"]})
    b, original, _, _ = retry()
    assert google_return(b, original, **fresh) == 403
    b, _, _, q = retry()
    assert google_return(b, q, sub="999", **fresh) == 403
    b, _, _, q = retry()
    assert google_return(b, q, amr=["pwd"], auth_time=int(time.time())) == 403
    print(
        "PASS module-owned confirmation, fresh Google PKCE, native consent, CSRF, replay, wrong identity and missing MFA"
    )


def check_google_only():
    now = int(time.time())
    fresh = {"amr": ["pwd", "mfa"], "auth_time": now - 5}
    # A local device, even a working one, must never substitute for Google MFA.
    b = Browser("google_only")
    assert google(b, auth_time=now - 5, amr=["pwd"]) == 403 and not b.next_page
    deny(b, "workspace-mfa", data={"mfa_token": totp()})
    consent(Browser("google_only"), recent=True)
    for age in [0, -1, 3601, "300", True, None, 12.5]:
        b = Browser("google_only", google_mfa_max_age_seconds=age)
        deny(b, "workspace-authorize", query=b.args)
    b = Browser("accept_recent", google_mfa_max_age_seconds=600)
    deny(b, "workspace-authorize", query=b.args)

    db("UPDATE login_mfa_registrations SET user_id=2 WHERE user_id=1")
    try:
        assert db("SELECT COUNT(*) FROM login_mfa_registrations WHERE user_id=1") == "0"
        for mode in (None, "off", "observe", "accept_recent"):
            assert google(Browser(mode), **fresh) == 403
        for changes in [
            {"auth_time": now - 300},
            {"auth_time": now + 600},
            {"auth_time": str(now)},
            {"auth_time": None},
            {"amr": ["pwd"]},
            {"amr": "mfa"},
            {"amr": ["mfa", None]},
            {"amr": None},
            {"sub": "999"},
            {"nonce": "wrong"},
            {"wrong_key": True},
        ]:
            b = Browser("google_only")
            assert google(b, **{**fresh, **changes}) == 403 and not b.next_page
            deny(b, "workspace-return", query=b.callback, extra=b.oidc)
        assert google(Browser("google_only")) == 403
        b = Browser("google_only", google_mfa_max_age_seconds=60)
        assert google(b, amr=["mfa"], auth_time=now - 61) == 403
        b = Browser("google_only", google_mfa_max_age_seconds=600)
        assert google(b, amr=["mfa"], auth_time=now - 350) == 303
        values = consent_page(b)
        b.policy["google_mfa_max_age_seconds"] = 300
        deny(b, "device/code", data={**values, "proceed": 1})
        b = Browser("google_only")
        values = consent(b, recent=True)
        b.mode = "accept_recent"
        deny(b, "device/code", data={**values, "proceed": 1})
        b = Browser("google_only")
        values = consent(b, recent=True)
        db("UPDATE users_secure SET login_fail_counter=1000 WHERE id=1")
        try:
            deny(b, "device/code", data={**values, "proceed": 1})
        finally:
            db("UPDATE users_secure SET login_fail_counter=0 WHERE id=1")
        assert db("SELECT mfa_fail_counter FROM users_secure WHERE id=1") == "2"

        deadline = int(time.time()) + 90
        boundary = {"LAB_NOW": str(deadline)}
        for proof in [
            {"amr": ["mfa"], "auth_time": deadline - 300},
            {**fresh, "exp": deadline},
        ]:
            b = Browser("google_only")
            assert google(b, **proof) == 303
            deny(b, "scope-authorize-confirm", extra=boundary)
            b = Browser("google_only")
            assert google(b, **proof) == 303
            values = consent_page(b)
            deny(b, "device/code", data={**values, "proceed": 1}, extra=boundary)
            # After invalidation, stock OpenEMR ignores a consent POST with no
            # authorization request. It must return no redirect, code or body.
            assert b.send("device/code", data={**values, "proceed": 1}) == (
                204,
                "",
                b"",
            )
            deny(b, "workspace-mfa")
        b = Browser("google_only")
        assert google(b, amr=["mfa"], auth_time=deadline - 300) == 303
        values = consent_page(b)
        status, loc, _ = b.send(
            "device/code", data={**values, "deny": 1}, extra=boundary
        )
        assert status == 303 and loc.startswith(callback + "#")
        args = u.parse_qs(u.urlsplit(loc).fragment)
        assert args.get("error") == ["access_denied"] and "code" not in args
        assert (
            db(
                "SELECT COUNT(*) FROM oauth_trusted_user WHERE client_id='workspace-test'"
            )
            == "0"
        )
    finally:
        db("UPDATE login_mfa_registrations SET user_id=1 WHERE user_id=2")
    print(
        "PASS Google-only MFA without enrollment, no fallback, policy, lockout, expiry and cancellation"
    )


class ClinicBrowser(Browser):
    """Exercise the retained adapter with the disposable lab's CGI transport."""

    def __init__(self, mode, *, employee=None, clients=None, cfg=None, site=None):
        record = employee or fixture
        identity = clients[record["client"]] if clients else binding
        super().__init__(mode, identity=identity, clients=clients)
        self.args.update(client_id=record["client"], redirect_uri=record["callback"])
        origin = "https://clinic.invalid" + prefix
        cfg = cfg or SimpleNamespace(
            provider_client=record["client"],
            callback=lambda: record["callback"],
            origin=lambda role: origin,
            plan=lambda: {"google": {"clinic": origin + clinic.RETURN}},
        )
        with patch.object(clinic, "LAB", lab):
            self.adapter = clinic.Clinic(
                cfg,
                {"client_id": desk_audience},
                identity["staff_id"],
                record,
                identity["google_id"],
                site=site,
            )
        self.adapter.cgi = self.cgi
        # Directory/SSH are outside the disposable lab. CGI still checks the
        # Google identity, MFA, consent, broker challenge, client and token.
        self.adapter.lease = lambda digest: None
        self.extra = None

    def cgi(self, path, *, query=None, body=None, cookies=None, bearer=None):
        data = u.parse_qs(body, keep_blank_values=True) if body is not None else None
        if path == clinic.TOKEN:
            return Browser(self.mode, clients=self.clients).send("token", data=data)
        if path.startswith(clinic.API):
            return Browser(clients=self.clients).send(
                path.removeprefix(clinic.API),
                query=query,
                extra={"HTTP_AUTHORIZATION": bearer},
            )
        return super().send(path.removeprefix(clinic.OAUTH), query, data, self.extra)

    def send(self, path, query=None, data=None, extra=None):
        self.extra = extra
        raw = u.urlencode(query or {})
        if clinic.OAUTH + path == clinic.START:
            args = clinic.start_query(self.adapter.cfg, self.adapter.scope, raw)
            return 303, self.adapter.authorize(args), b""
        body = None if data is None else u.urlencode(data, doseq=True).encode()
        return self.adapter.advance(clinic.OAUTH + path, raw, body)


def check_broker(clinician=False, recent=False, mode="accept_recent"):
    b = ClinicBrowser(mode) if mode == "google_only" else Browser(mode)
    desk = Desk()
    key = asset(desk)
    server = "https://clinic.invalid" + prefix
    subject = binding["google_id"]
    row = {
        "google_id": subject,
        "client_id": client,
        "secret": fixture["secret"],
        "uuid": binding["uuid"],
    }
    scopes = b.args["scope"].split()
    broker = Handoff(
        {"server": server, "bindings": {key: row}},
        {"provider": {"role": "user", "scopes": scopes}},
        receipts=lab if isinstance(b, ClinicBrowser) else None,
    )
    # macOS has no Linux CLOCK_BOOTTIME. The replay never suspends the VM
    # or consumes this receipt on the manager.
    with patch.object(
        time,
        "CLOCK_BOOTTIME",
        getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC),
        create=True,
    ):
        rc, url, headers = broker.handle(desk, subject, {"PATH_INFO": "/signin"})
    assert rc == "200 OK" and url.startswith(
        (server + "/oauth2/default/workspace-authorize?").encode()
    )
    b.args = dict(u.parse_qsl(u.urlsplit(url.decode()).query))
    if mode == "google_only":
        # Prove that replacing the Google verifier preserves the broker verifier,
        # original native grant, client binding and clinician identity.
        _, _, _, q = retry(b=b)
        assert (
            google_return(b, q, amr=["pwd", "mfa"], auth_time=int(time.time()) - 5)
            == 303
        )
        assert b.next_page.endswith("/scope-authorize-confirm")
        values = consent_page(b)
    else:
        values = consent(b, recent)
    status, url, _ = b.send(
        "device/code", data={**values, "proceed": 1, "persist_login": 1}
    )
    assert (
        status == 303 and url.startswith(callback + "#") and not u.urlsplit(url).query
    )
    args = u.parse_qs(u.urlsplit(url).fragment)
    assert args["state"] == [b.args["state"]] and args["code"]
    assert (
        db(
            "SELECT COUNT(*) FROM oauth_trusted_user WHERE client_id='workspace-test' AND persist_login=0 AND session_cache NOT LIKE '%workspace_sso_v1%' AND session_cache NOT LIKE '%fixture-code%'"
        )
        == "1"
    )
    cookie = headers[0][1].split(";")[0]
    session = secrets.token_hex(16)
    assert (
        broker.handle(
            desk,
            subject,
            {"PATH_INFO": "/complete", "HTTP_COOKIE": cookie, "dod.response": args},
        )[0]
        == "204 No Content"
    )
    assert (
        broker.handle(
            desk,
            subject,
            {
                "PATH_INFO": "/bind",
                "HTTP_COOKIE": cookie,
                "HTTP_X_DOD_SESSION": session,
            },
        )[0]
        == "204 No Content"
    )
    # Replace only the wire transport. The broker constructs its own token POST,
    # and each call executes unmodified OpenEMR PHP in a fresh CGI process.
    with patch("http.client.HTTPSConnection") as connection:
        conn = connection.return_value
        grant = {}

        def exchange(method, path, body, headers):
            assert method == "POST" and path == prefix + "/oauth2/default/token"
            grant.update(dict(u.parse_qsl(body)))
            if isinstance(b, ClinicBrowser):
                digest = headers["X-DOD-Lease"]
                assert digest == hashlib.sha256(session.encode()).hexdigest()
                data = b.adapter.redeem(body.encode("ascii"), digest)
                status = 200
            else:
                assert "X-DOD-Lease" not in headers
                status, _, data = Browser(b.mode).send("token", data=grant)
            assert status == 200 and "refresh_token" not in json.loads(data)
            response = conn.getresponse.return_value
            response.status = status
            response.getheader.return_value = "application/json"
            response.read.return_value = data

        conn.request.side_effect = exchange
        env = {
            "PATH_INFO": "/guest-handoff",
            "HTTP_X_DOD_SESSION": session,
            "HTTP_X_DOD_SERVER": server,
            "HTTP_X_DOD_CLIENT": client,
        }
        result, body, _ = broker.handle(desk, subject, env)
        payload = json.loads(body)
        assert (
            result == "200 OK"
            and "access_token" in payload
            and "id_token" not in payload
        )
        assert payload["scope"].split() == scopes and 0 < payload["expires_in"] <= 3600
        assert broker.handle(desk, subject, env)[0] == "425 Too Early"
        auth = {"HTTP_AUTHORIZATION": "Bearer " + payload["access_token"]}
        if clinician:
            practitioner = Browser().send(
                "fhir/Practitioner/" + binding["uuid"], extra=auth
            )[0]
            # Stock HttpRestRouteHandler returns 401 for a missing resource
            # scope. With that scope, the clinician still fails the ACL (403).
            expected = 403 if "user/Practitioner.read" in scopes else 401
            assert practitioner == expected, ("practitioner", practitioner)
            if "user/LicenseVerification.read" not in scopes:
                assert (
                    Browser().send("fhir/LicenseVerification/access", extra=auth)[0]
                    == 401
                )
                print("PASS stock OpenEMR denied both out-of-scope resources")
            bearer = auth["HTTP_AUTHORIZATION"]
            assert b.adapter.read(clinic.PRIVILEGED, {}, bearer)[0] == 403
            status, data = b.adapter.read(
                clinic.SEARCH, {"name": "labtest", "_count": "50"}, bearer
            )
            assert (
                status == 200
                and json.loads(data)["resourceType"] == "Bundle"
                and json.loads(data)["total"] == 0
            )
            assert (
                db(
                    "SELECT COUNT(*) FROM api_log WHERE user_id=1 AND client_id='workspace-test' "
                    "AND method='GET' AND request_url LIKE '%/fhir/Patient?%'"
                )
                == "1"
            )
            print(
                "PASS retained clinic adapter delivered a clinician grant, empty search and denied administrative read"
            )
        elif "user/Practitioner.read" in scopes:
            route = "fhir/Practitioner/" + binding["uuid"]
            assert Browser().send(route)[0] in (401, 403)
            status, _, data = Browser().send(route, extra=auth)
            assert status == 200, ("practitioner read", status)
            practitioner = json.loads(data)
            assert (
                practitioner["resourceType"] == "Practitioner"
                and practitioner["id"] == binding["uuid"]
            )
            assert (
                db(
                    "SELECT COUNT(*) FROM api_log WHERE user_id=1 AND client_id='workspace-test' "
                    "AND method='GET' AND request_url LIKE '%/fhir/Practitioner/%'"
                )
                == "1"
            )
            print(
                "PASS synthetic practitioner read, audit user and client, anonymous request refused"
            )
        if clinician:
            with (
                patch.object(clinic, "LAB", lab),
                patch.object(
                    b.adapter, "active", side_effect=ValueError("Desktop ended")
                ),
            ):
                assert (
                    db(
                        "SELECT COUNT(*) FROM api_token WHERE client_id='workspace-test' AND revoked=0"
                    )
                    != "0"
                )
                b.adapter.next_check = 0
                b.adapter.sweep()
                assert b.adapter.bearer is None and not b.adapter.cleanup_pending
                # Stock OpenEMR can retain a refresh record even when its
                # response excludes the refresh token. Both tables must close.
                assert (
                    db(
                        "SELECT COUNT(*) FROM api_refresh_token WHERE client_id='workspace-test' AND revoked=0"
                    )
                    == "0"
                )
                assert (
                    db(
                        "SELECT COUNT(*) FROM api_token WHERE client_id='workspace-test' AND revoked=0"
                    )
                    == "0"
                )
                assert Browser().send(
                    "fhir/Patient",
                    query={"name": "labtest", "_count": "50"},
                    extra=auth,
                )[0] in (401, 403)
                b.adapter.revoke()
            print(
                "PASS closed desktop revoked the native OpenEMR grant and the same token was refused"
            )
        assert Browser(b.mode).send("token", data=grant)[0] in (400, 401)
    assert (
        db(
            "SELECT COUNT(*) FROM api_log WHERE request_url LIKE '%fixture-code%' OR request_url LIKE '%client_id=%'"
        )
        == "0"
    )
    print(
        f"PASS {mode} broker accepted {len(scopes)} scopes, {len(u.urlsplit(url).fragment)} byte fragment, {payload['expires_in']}s token, no refresh, one exchange"
    )


def reenroll():
    # Use a new synthetic TOTP device rather than waiting for another time step.
    subprocess.run(
        [
            "php",
            "-d",
            "mysqli.default_socket=" + str(lab / "mysql.sock"),
            "-d",
            "pdo_mysql.default_socket=" + str(lab / "mysql.sock"),
            "-d",
            "session.save_path=" + str(lab),
            "seed.php",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    return json.loads(Path("fixture.json").read_text())


def check_scope_change():
    full = Path("scopes").read_text().strip()
    limited = "openid api:oemr api:port api:fhir user/Patient.read"
    if not prefix or full == limited or not set(limited.split()) <= set(full.split()):
        return
    script = Path(__file__).resolve().parents[2] / "pilot" / "provider-scopes.php"

    def edit(before, after):
        return subprocess.run(
            ["php", *clinic.php_options(), script],
            check=False,  # This drill includes two deliberate refusals.
            input=json.dumps(
                {"client": client, "before": before, "after": after}
            ).encode(),
            capture_output=True,
            timeout=20,
        )

    with patch.object(clinic, "LAB", lab):
        assert edit(full, limited + " user/Patient.write").returncode != 0
        assert edit(full, limited).stdout == b"UPDATED\n"
        assert edit(full, limited).returncode != 0
        assert edit(limited, full).stdout == b"UPDATED\n"
        assert (
            db("SELECT scope FROM oauth_clients WHERE client_id='workspace-test'")
            == full
        )
    print("PASS stock scope reduction, stale profile refusal and registration rollback")


if __name__ == "__main__":
    check_confirmation()
    check_refusals()
    check_google_mfa()
    check_google_only()
    check_cancel()
    fixture = reenroll()
    check_broker(recent=not prefix)
    # Change only the fresh fixture's role. Repeat all login steps and the
    # exchange with the same client and scope set.
    db(
        "UPDATE gacl_groups_aro_map m JOIN gacl_aro a ON a.id=m.aro_id "
        "JOIN gacl_aro_groups g ON g.name='Clinicians' SET m.group_id=g.id "
        "WHERE a.value='labclinician' AND a.section_value='users'"
    )
    assert (
        db(
            "SELECT g.name FROM gacl_aro_groups g JOIN gacl_groups_aro_map m ON m.group_id=g.id "
            "JOIN gacl_aro a ON a.id=m.aro_id WHERE a.value='labclinician'"
        )
        == "Clinicians"
    )
    db("DELETE FROM login_mfa_registrations WHERE user_id=1")
    check_broker(clinician=bool(prefix), recent=True, mode="google_only")
    assert db("SELECT COUNT(*) FROM login_mfa_registrations WHERE user_id=1") == "0"
    check_scope_change()
