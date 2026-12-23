"""Retained empty OpenEMR clinic. Socket-only MariaDB and a private SSH upstream."""

import base64
import errno
import fcntl
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from email.parser import BytesParser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

if __package__:
    from . import deployment, workspace
else:
    import deployment
    import workspace

BASE = deployment.BASE
LAB = BASE / "clinic"
HERE = Path(__file__).resolve().parent
SOCKET = BASE / "clinic.sock"
OAUTH = "/oauth2/default/"
API = "/apis/default/"
COOKIE = "__Host-workspace-clinic"
START = OAUTH + "workspace-authorize"
RETURN = OAUTH + "workspace-return"
CONFIRM = OAUTH + "workspace-confirm"
CONSENT = OAUTH + "scope-authorize-confirm"
SUBMIT = OAUTH + "device/code"
TOKEN = OAUTH + "token"
SEARCH, PRIVILEGED = deployment.CLINIC_READ_PATHS
QUEUE = deployment.QUEUE
QUEUE_REQUESTS = (
    {"state": "ready_for_review", "limit": "100"},
    {"attention": "true", "scope": "pre_review", "limit": "100"},
    {"attention": "true", "scope": "active", "limit": "100"},
)


def credentialing(cfg):
    return getattr(cfg, "clinic_access", "") == deployment.CREDENTIALING


def allowed_read(cfg, path, query):
    if path == PRIVILEGED:
        return not query
    if credentialing(cfg):
        return path == QUEUE and query in QUEUE_REQUESTS
    return path == SEARCH and query == {"name": "labtest", "_count": "50"}


# This origin is fixed by the guest's loopback-only application server.
GUEST = "http://127.0.0.1:8765"
FORM = "application/x-www-form-urlencoded"
GOOGLE = "https://accounts.google.com/o/oauth2/"
MODULE_MFA_DENIAL = (
    b"Recent Google multi-factor sign-in is required. "
    b"Sign in to Google again, then restart from your assigned desktop."
)


def verification_page(cfg):
    """A second visit in the same browser can reuse the same stale proof."""
    bookmark = html.escape(cfg.plan()["bookmark"])
    return f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in again | OpenEMR workspace</title>
<style>
* {{ box-sizing:border-box }}
body {{ margin:0; padding:1rem; background:#eef4f7; color:#123549; font:1rem/1.5 system-ui;
       min-height:100vh; min-height:100dvh; display:flex }}
main {{ background:white; margin:auto; padding:clamp(1.25rem,5vw,2rem);
       width:min(100%,31rem); border:1px solid #cedee6; border-radius:1rem }}
strong {{ color:#056558 }}
h1 {{ margin:1rem 0 .5rem; font-size:1.55rem; line-height:1.2 }}
p {{ color:#435f70; margin:.5rem 0 }}
ol {{ padding-left:1.3rem }}
li {{ margin:.5rem 0 }}
code {{ display:block; margin-top:.5rem; padding:.7rem; overflow-wrap:anywhere;
       background:#eef4f7; border-radius:.5rem; user-select:all }}
</style>
<main>
<strong>OpenEMR workspace</strong>
<h1>Sign in again</h1>
<p>Google could not confirm a recent two-step sign-in. OpenEMR needs a fresh sign-in to continue.</p>
<ol>
<li>Start a fresh private browsing session. If you already use private browsing,
save your work and close all private windows first.</li>
<li>Open your workspace bookmark or enter this address in the new window.
<code dir="ltr">{bookmark}</code></li>
<li>Use your assigned Google account and complete two-step verification.
If you see My applications, open OpenEMR first and complete sign-in right away.</li>
</ol>
<p>Refreshing this page won’t restart sign-in.</p>
</main>
</html>""".encode()


def require(ok):
    if not ok:
        raise ValueError("Clinic check failed")


def owned(path, kind=stat.S_ISREG):
    info = path.lstat()
    require(
        kind(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
    )


def credentials(cfg, path):
    owned(path)
    require(path.stat().st_size < 16384)
    web = json.loads(path.read_bytes(), object_pairs_hook=deployment.unique)["web"]
    # A download can predate adding the HTTPS URI in Google Cloud. Check the
    # exact live URI separately by following a request to the provider.
    redirects = web["redirect_uris"]
    allowed = {cfg.plan()[k]["clinic"] for k in ("google", "loopback_google")}
    require(
        redirects
        and len(redirects) == len(set(redirects))
        and set(redirects) <= allowed
        and not web.get("javascript_origins")
        and web["auth_uri"] == GOOGLE + "auth"
        and web["token_uri"] == "https://oauth2.googleapis.com/token"
        and re.fullmatch(
            r"[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com", web["client_id"]
        )
        and isinstance(web["client_secret"], str)
        and web["client_secret"]
    )
    return web


def php_options():
    return [
        "-d",
        "mysqli.default_socket=" + str(LAB / "mysql.sock"),
        "-d",
        "pdo_mysql.default_socket=" + str(LAB / "mysql.sock"),
        "-d",
        "session.save_path=" + str(LAB),
        "-d",
        "display_errors=0",
        "-d",
        "log_errors=0",
        "-d",
        "zend.exception_ignore_args=1",
    ]


@contextmanager
def database(cfg):
    owned(BASE, stat.S_ISDIR)
    owned(LAB, stat.S_ISDIR)
    for name in (
        "clinic-ready",
        "isolated-lab",
        "retained-clinic",
        "fixture.json",
        "assigned-desktop",
        "scopes",
    ):
        owned(LAB / name)
    require(
        json.loads((LAB / "assigned-desktop").read_bytes()) == cfg.clinic_settings()
    )
    with (LAB / ".db.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        sock = LAB / "mysql.sock"
        pid = LAB / "db.pid"
        if pid.exists():
            owned(pid)
            number = int(pid.read_text().strip())
            require(number > 1)
            try:
                os.kill(number, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError("Database already active")
        if sock.exists():
            require(
                stat.S_ISSOCK(sock.lstat().st_mode)
                and sock.lstat().st_uid == os.getuid()
            )
            with socket.socket(socket.AF_UNIX) as probe:
                require(probe.connect_ex(str(sock)) == errno.ECONNREFUSED)
            sock.unlink()
        binary = Path(shutil.which("mariadbd") or "").resolve(strict=True)
        require(binary.is_file())
        db = subprocess.Popen(
            [
                str(binary),
                "--no-defaults",
                "--basedir=" + str(binary.parent.parent),
                "--datadir=" + str(LAB / "data"),
                "--skip-networking",
                "--socket=" + str(sock),
                "--pid-file=" + str(pid),
                "--tmpdir=" + str(LAB),
                "--secure-file-priv=" + str(LAB),
                "--log-error=" + str(LAB / "db.log"),
            ],
            # MariaDB uses its own creation modes even with a private parent
            # umask. A stale pid file must still pass owned() after a crash.
            env={**os.environ, "UMASK": "0600", "UMASK_DIR": "0700"},
            cwd=LAB,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(100):
                require(db.poll() is None)
                if (
                    sock.is_socket()
                    and pid.is_file()
                    and pid.read_text().strip() == str(db.pid)
                ) and (
                    subprocess.run(
                        [
                            str(binary.parent / "mariadb"),
                            "--no-defaults",
                            "--protocol=socket",
                            "--socket=" + str(sock),
                            "-e",
                            "SELECT 1",
                        ],
                        timeout=4,
                        check=False,
                        capture_output=True,
                    ).returncode
                    == 0
                ):
                    break
                time.sleep(0.2)
            else:
                raise TimeoutError("Database unavailable")
            owned(pid)
            yield db
        finally:
            if db.poll() is None:
                db.terminate()
            db.wait(timeout=30)


def preflight(web=None, configure=False, *, site=None):
    env = {"LAB": str(LAB), "PATH": os.environ["PATH"]}
    args = ["php", *php_options(), str(HERE / "check-clinic.php")]
    if web:
        env["DOD_CLINIC_CLIENT"] = web["client_id"]
        args.append("configure" if configure else "verify")
    members = site.clinicians() if site else ()
    files = [m.vmid for m in members[1:]]
    proc = subprocess.run(
        args,
        cwd=LAB,
        env=env,
        input=json.dumps(files).encode(),
        capture_output=True,
        timeout=25,
        check=False,
    )
    checks = re.findall(rb"^(?:PASS|FAIL) [a-zA-Z ]+$", proc.stdout, re.MULTILINE)
    (LAB / "preflight.log").write_bytes(b"\n".join(checks) + b"\n")
    for line in checks:
        print(line.decode())
    require(
        proc.returncode == 0
        and len(checks) == 8 * (1 + len(files))
        and all(s.startswith(b"PASS ") for s in checks)
    )
    if web:
        ids = [
            int(x)
            for x in re.findall(rb"^STAFF ([1-9][0-9]*)$", proc.stdout, re.MULTILINE)
        ]
        require(len(set(ids)) == len(ids) == 1 + len(files))
        return dict(zip(members, ids)) if members else ids[0]


def manager_request(fixture, action, digest):
    return {
        "email": fixture["staffEmail"],
        "uuid": fixture["uuid"],
        "action": action,
        "digest": digest,
    }


def subject(cfg, fixture, action, digest=None, *, site=None):
    # SSH uses the site's pinned manager key and full deployment fingerprint.
    # The manager independently selects the member from the employee directory.
    site = site if site is not None else cfg
    request = manager_request(fixture, action, digest)
    if site.additional_desktops:
        require(
            cfg in site.profiles()
            and fixture["callback"] == cfg.callback()
            and fixture["client"] == cfg.provider_client
        )
        request["desktop_profile"] = cfg.fingerprint()
    else:
        require(cfg == site)
    return manager_subject(site, request)


def manager_subject(cfg, request):
    app = workspace.Workspace(cfg)
    cmd = (
        "cd /opt/dod-workspace && sudo -n /usr/bin/python3 -B -m pilot.manager clinic --profile-id "
        + cfg.fingerprint()
    )
    value = (
        subprocess.check_output(
            [*app.manager_ssh(), cfg.node, cmd],
            input=json.dumps(request).encode(),
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
        .decode()
        .strip()
    )
    require(re.fullmatch("[0-9]{1,40}", value))
    return value


def params(query, limit=12):
    fields = parse_qs(
        query,
        keep_blank_values=True,
        strict_parsing=True,
        max_num_fields=limit,
        errors="strict",
    )
    require(all(len(v) == 1 and v[0] and "\x00" not in v[0] for v in fields.values()))
    return {k: v[0] for k, v in fields.items()}


def start_query(cfg, scopes, raw):
    return validate_start(cfg, scopes, params(raw, 8))


def validate_start(cfg, scopes, query):
    for key in ("state", "code_challenge"):
        require(re.fullmatch("[a-zA-Z0-9_-]{43}", query[key]))
    require(
        query
        == {
            "state": query["state"],
            "code_challenge": query["code_challenge"],
            "response_type": "code",
            "response_mode": "fragment",
            "client_id": cfg.provider_client,
            "redirect_uri": cfg.callback(),
            "scope": scopes,
            "code_challenge_method": "S256",
        }
    )
    return query


class Clinic:
    def __init__(self, cfg, web, staff, fixture, uid, *, site=None):
        self.cfg = cfg
        self.site = site if site is not None else cfg
        self.web = web
        self.fixture = fixture
        self.db_socket = LAB / "mysql.sock"
        self.scope = (
            " ".join(deployment.CREDENTIAL_SCOPES)
            if credentialing(cfg)
            else (LAB / "scopes").read_text().strip()
        )
        self.uid = uid
        email = fixture["staffEmail"]
        require(fixture["callback"] == cfg.callback() and email.count("@") == 1)
        self.binding = {
            "google_id": uid,
            "google_mfa": "google_only",
            "staff_id": staff,
            "email": email,
            "staff_email": email,
            "hd": email.split("@")[1],
            "uuid": fixture["uuid"],
            "callback": cfg.callback(),
        }
        self.session = None
        self.bearer = None
        self.cleanup_pending = False
        self.next_check = 0

    def revocation(self):
        row = {"client": self.cfg.provider_client, "uuid": self.fixture["uuid"]}
        if (
            getattr(self.site, "additional_desktops", ())
            and self.cfg.vmid != self.site.vmid
        ):
            row["vmid"] = self.cfg.vmid
        return row

    def revoke(self):
        # One isolated synthetic user/client pair. Drop local authorization
        # first. Do not issue a replacement until OpenEMR confirms cleanup.
        self.bearer = None
        self.cleanup_pending = True
        result = subprocess.run(
            ["php", *php_options(), str(HERE / "revoke-clinic.php")],
            cwd=LAB,
            env={"PATH": os.environ["PATH"], "LAB": str(LAB)},
            input=json.dumps(self.revocation()).encode(),
            timeout=8,
            capture_output=True,
            check=True,
        )
        require(result.stdout.strip() == b"CLEARED")
        self.cleanup_pending = False

    def lease(self, digest):
        require(self.cfg.assignment == "https" and not self.cleanup_pending)
        require(
            subject(self.cfg, self.fixture, "active", digest, site=self.site)
            == self.uid
        )

    def registration(self):
        """Recheck the empty pilot's local assignment even with a healthy VM."""
        # The socket and every comparison come from the local commissioning
        # record. Never send the bearer, a query string or a login to the CLI.
        info = self.db_socket.lstat()
        require(stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid())
        staff = self.binding["staff_id"]
        require(type(staff) is int and staff > 0)

        def digest(value):
            return hashlib.sha256(value.encode("utf-8")).hexdigest()

        role = "Administrators" if credentialing(self.cfg) else "Clinicians"
        provider = int(not credentialing(self.cfg))
        sql = f"""
        START TRANSACTION READ ONLY;
        SELECT COUNT(*) = 1
          AND MIN(g.name = '{role}') = 1
          AND ({provider}=1 OR (SELECT COUNT(*) FROM modules
              WHERE mod_directory='oe-module-provider-sync' AND mod_active=1 AND sql_run=1)=1)
          AND (SELECT COUNT(*) FROM users WHERE google_signin_email =
               (SELECT google_signin_email FROM users WHERE id={staff})) = 1
          AND (SELECT COUNT(*) FROM modules WHERE mod_directory='oe-module-workspace-sso'
               AND mod_active=1) = 1
          AND NOT EXISTS (SELECT 1 FROM patient_data)
        FROM users u
        JOIN users_secure s ON s.id=u.id AND BINARY s.username=u.username AND s.password<>''
        JOIN gacl_aro a ON a.section_value='users' AND a.value=u.username
        JOIN gacl_groups_aro_map m ON m.aro_id=a.id
        JOIN gacl_aro_groups g ON g.id=m.group_id
        JOIN oauth_clients c ON SHA2(c.client_id,256)='{digest(self.cfg.provider_client)}'
        WHERE u.id={staff} AND u.active=1 AND u.authorized={provider}
          AND SHA2(LOWER(HEX(u.uuid)),256)='{digest(self.fixture["uuid"].replace("-", ""))}'
          AND SHA2(u.google_signin_email,256)='{digest(self.fixture["staffEmail"])}'
          AND c.is_enabled=1 AND c.is_confidential=1 AND c.client_role='user'
          AND c.skip_ehr_launch_authorization_flow=0 AND c.grant_types='authorization_code'
          AND SHA2(c.redirect_uri,256)='{digest(self.cfg.callback())}'
          AND SHA2(c.scope,256)='{digest(self.scope)}';
        ROLLBACK;
        """
        result = subprocess.check_output(
            [
                "mariadb",
                "--no-defaults",
                "--protocol=socket",
                "--socket=" + str(self.db_socket),
                "-N",
                "-B",
                "workslab",
            ],
            input=sql.encode("ascii"),
            timeout=4,
            stderr=subprocess.DEVNULL,
        )
        require(result.strip() == b"1")

    def active(self, digest):
        self.lease(digest)
        self.registration()

    def check_grant(self):
        try:
            require(time.monotonic() < self.bearer[1])
            self.active(self.bearer[2])
            require(time.monotonic() < self.bearer[1])
        except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
            self.revoke()
            raise
        self.next_check = time.monotonic() + 4

    def sweep(self):
        now = time.monotonic()
        if self.session and now >= self.session["expires"]:
            self.session = None
        if now < self.next_check and not (self.bearer and now >= self.bearer[1]):
            return
        self.next_check = now + 4
        try:
            if self.cleanup_pending:
                self.revoke()
            elif self.bearer:
                self.check_grant()
        except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
            # A failed revocation remains unhealthy and will be retried.
            print(
                "Clinic cleanup pending"
                if self.cleanup_pending
                else "Clinic grant ended",
                file=sys.stderr,
            )

    def verify(self, raw=None):
        digest = hashlib.sha256(raw.encode("ascii")).hexdigest() if raw else None
        require(self.cfg.assignment == "https")
        self.registration()
        require(
            subject(
                self.cfg,
                self.fixture,
                "claim" if raw else "check",
                digest,
                site=self.site,
            )
            == self.uid
        )

    def cgi(self, path, *, query=None, body=None, cookies=None, bearer=None):
        api = path.startswith(API)
        script = "/apis/dispatch.php" if api else "/oauth2/authorize.php"
        root = LAB / "openemr"
        route = path[len(API if api else OAUTH) :]
        encoded = urlencode({"_REWRITE_COMMAND": "default/" + route, **(query or {})})
        env = {
            "PATH": os.environ["PATH"],
            "DOXIMITY_API_TOKEN": "lab-inert",
            "GV_API_TOKEN": "lab-inert",
            "REDIRECT_STATUS": "200",
            "REQUEST_METHOD": "POST" if body is not None else "GET",
            "REQUEST_URI": path + "?" + encoded,
            "SCRIPT_FILENAME": str(root) + script,
            "SCRIPT_NAME": script,
            "QUERY_STRING": encoded,
            "SERVER_PROTOCOL": "HTTP/1.1",
            "DOCUMENT_ROOT": str(root),
            "SERVER_NAME": self.cfg.host("clinic"),
            "HTTP_HOST": self.cfg.authority("clinic"),
            "SERVER_PORT": str(self.cfg.https_port),
            "HTTP_COOKIE": "; ".join(k + "=" + v for k, v in (cookies or {}).items()),
            "HTTPS": "on",
            "REQUEST_SCHEME": "https",
            "REMOTE_ADDR": "127.0.0.1",
            "CONTENT_LENGTH": str(len(body or b"")),
            "CONTENT_TYPE": FORM,
            "OPENEMR_DESKTOP_CLIENTS": json.dumps(
                {self.cfg.provider_client: self.binding}
            ),
            "OPENEMR_WORKSPACE_SSO": "pilot",
        }
        if path in (START, RETURN, CONFIRM, CONSENT, SUBMIT):
            env["OPENEMR_DESKTOP_GOOGLE_SECRET"] = self.web["client_secret"]
        if bearer:
            env["HTTP_AUTHORIZATION"] = bearer
        result = subprocess.run(
            ["php-cgi", *php_options()],
            input=body or b"",
            cwd=root,
            env=env,
            capture_output=True,
            check=True,
            timeout=22,
        )
        head, separator, content = result.stdout.partition(b"\r\n\r\n")
        require(separator and head and b"Fatal error" not in content)
        headers = BytesParser().parsebytes(head)
        if cookies is not None:
            for line in headers.get_all("Set-Cookie", []):
                cookies.update({k: v.value for k, v in SimpleCookie(line).items()})
        return (
            int(headers.get("Status", "200").split()[0]),
            headers.get("Location", ""),
            content,
        )

    def authorize(self, args):
        require(not self.cleanup_pending and self.bearer is None)
        cookies = {}
        status, url, _ = self.cgi(START, query=args, cookies=cookies)
        self.google(status, url, silent=True)
        self.session = {
            "cookie": secrets.token_urlsafe(32),
            "cookies": cookies,
            "state": args["state"],
            "challenge": args["code_challenge"],
            "expires": time.monotonic() + 180,
            "step": RETURN,
        }
        return url

    def google(self, status, url, *, silent):
        require(status == 303 and url.startswith(GOOGLE))
        google = params(urlsplit(url).query, 24)
        require(
            google["redirect_uri"] == self.cfg.plan()["google"]["clinic"]
            and google["client_id"] == self.web["client_id"]
            and google.get("prompt") == ("none" if silent else None)
            and google["code_challenge_method"] == "S256"
            and google["login_hint"] == self.uid
        )

    def advance(self, path, raw, body):
        s = self.session
        require(s and time.monotonic() < s["expires"] and path == s["step"])
        s["step"] = None
        query = {}
        if path == RETURN:
            data = params(raw, 24)
            require(("error" in data) != ("code" in data) and "state" in data)
            query = {k: v for k, v in data.items() if k in ("error", "code", "state")}
        else:
            require(not raw)
        if path == CONFIRM:
            require(params(body.decode("ascii"), 1).keys() == {"csrf_token_form"})
        if path == SUBMIT:
            form = parse_qs(
                body.decode("ascii"),
                keep_blank_values=True,
                strict_parsing=True,
                max_num_fields=1000,
            )
            require(
                len(form["csrf_token_form"]) == 1
                and not ("proceed" in form and "deny" in form)
            )
            for key, values in form.items():
                require(
                    key in ("csrf_token_form", "proceed", "deny", "persist_login")
                    or re.fullmatch(r"scope\[[A-Za-z0-9_:./-]+\]", key)
                    or re.fullmatch(
                        r"grant\[[A-Za-z0-9_:./-]+\]\[(actions|categories)\]\[\]", key
                    )
                )
                require(key.endswith("[]") or len(values) == 1)
            form.pop("persist_login", None)
            body = urlencode(form, doseq=True).encode()
        status, url, content = self.cgi(
            path, query=query, body=body, cookies=s["cookies"]
        )
        require(time.monotonic() < s["expires"])
        # Keep only this known, non-identifying module outcome. Never relay
        # arbitrary CGI error bodies or keep a denied flow available for replay.
        if (
            path in (RETURN, CONSENT, SUBMIT)
            and status == 403
            and not url
            and content == MODULE_MFA_DENIAL
        ):
            self.session = None
            return 403, "", verification_page(self.cfg)
        if path == CONFIRM:
            self.google(status, url, silent=False)
            s["step"] = RETURN
        elif path == RETURN and status == 303:
            require(url == self.cfg.origin("clinic") + CONSENT)
            s["step"] = CONSENT
        elif path in (RETURN, CONSENT):
            require(status == 200 and not url and b"csrf_token_form" in content)
            s["step"] = CONFIRM if path == RETURN else SUBMIT
            require(s["step"].encode() in content)
            return status, "", content
        else:
            require(
                path == SUBMIT
                and status == 303
                and url.startswith(self.cfg.callback() + "#")
            )
            fields = params(urlsplit(url).fragment, 3)
            require(
                fields["state"] == s["state"]
                and "code" in fields
                and "error" not in fields
            )
            self.session = {
                "step": TOKEN,
                "code": fields["code"],
                "challenge": s["challenge"],
                "expires": time.monotonic() + 60,
            }
        return 303, url, b""

    def redeem(self, body, digest):
        require(
            not self.cleanup_pending
            and self.bearer is None
            and re.fullmatch("[a-f0-9]{64}", digest)
        )
        fields = params(body.decode("ascii"), 6)
        s = self.session
        require(
            s
            and s["step"] == TOKEN
            and time.monotonic() < s["expires"]
            and fields["client_id"] == self.cfg.provider_client
            and fields["redirect_uri"] == self.cfg.callback()
            and fields["grant_type"] == "authorization_code"
            and secrets.compare_digest(fields["client_secret"], self.fixture["secret"])
            and secrets.compare_digest(fields["code"], s["code"])
            and re.fullmatch("[A-Za-z0-9._~-]{43,128}", fields["code_verifier"])
            and secrets.compare_digest(
                base64.urlsafe_b64encode(
                    hashlib.sha256(fields["code_verifier"].encode("ascii")).digest()
                )
                .decode("ascii")
                .rstrip("="),
                s["challenge"],
            )
        )
        self.active(digest)
        self.session = None
        try:
            return self.issue(body, digest)
        except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
            # Even an invalid or timed-out CGI response may have minted a token.
            self.revoke()
            raise

    def issue(self, body, digest):
        status, location, result = self.cgi(TOKEN, body=body)
        data = json.loads(result)
        require(
            status == 200
            and not location
            and "refresh_token" not in data
            and data["token_type"] == "Bearer"
            and data["access_token"]
            and type(data["expires_in"]) is int
            and 0 < data["expires_in"] <= 3600
        )
        self.active(digest)
        self.bearer = (
            "Bearer " + data["access_token"],
            time.monotonic() + data["expires_in"],
            digest,
        )
        self.next_check = time.monotonic() + 4
        return result

    def read(self, path, query, bearer):
        require(self.bearer and secrets.compare_digest(self.bearer[0], bearer))
        self.check_grant()
        if credentialing(self.cfg):
            require(allowed_read(self.cfg, path, query))
            status, url, data = self.cgi(path, query=query, bearer=bearer)
            self.check_grant()
            require(not url and status == 200)
            body = json.loads(data, object_pairs_hook=deployment.unique)
            require(isinstance(body, dict) and body.get("resourceType") == "Parameters")
            if path == PRIVILEGED:
                require(
                    body["parameter"]
                    == [
                        {"name": "administrator", "valueBoolean": True},
                        {"name": "openemr_id", "valueString": self.fixture["uuid"]},
                    ]
                    and body["parameter"][0]["valueBoolean"] is True
                )
            else:
                # Only the dedicated, empty pilot queue is commissioned.
                scope = query.get("scope", "pre_review")
                expected_filter = query.get("state", "attention:" + scope)
                require(
                    body["parameter"]
                    == [
                        {"name": "filter", "valueString": expected_filter},
                        {"name": "scope", "valueString": scope},
                        {"name": "total", "valueInteger": 0},
                        {"name": "entries", "valueString": "[]"},
                    ]
                    and type(body["parameter"][2]["valueInteger"]) is int
                )
            require(set(body) == {"resourceType", "parameter"})
            return 200, data
        require(path in (SEARCH, PRIVILEGED))
        # A search-only session has no reason to call the admin endpoint.
        # Keep the capability denial separate from an expired login (401).
        if (
            path == PRIVILEGED
            and "user/LicenseVerification.read" not in self.scope.split()
        ):
            return 403, b"{}"
        status, url, data = self.cgi(path, query=query, bearer=bearer)
        self.check_grant()
        require(not url)
        if path == SEARCH:
            bundle = json.loads(data)
            require(
                status == 200
                and bundle["resourceType"] == "Bundle"
                and bundle["total"] == 0
                and not bundle.get("entry")
            )
            return 200, data
        require(path == PRIVILEGED and status == 403)
        return 403, b"{}"


class SearchTiming:
    """One private receipt for the last successful synthetic search response."""

    def __init__(self, folder):
        self.path = folder / "search-timing.json"
        self.run = secrets.token_hex(16)
        self.total = 0
        self.publish(0)

    def completed(self):
        self.total += 1
        try:
            self.publish(time.time_ns())
        except OSError:
            # A reporting failure must never change a response already sent.
            # A missing count will leave the trial incomplete.
            pass

    def publish(self, when):
        record = {"run": self.run, "total": self.total, "completed_ns": when}
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(json.dumps(record).encode())
                f.flush()
                tmp.replace(self.path)
            finally:
                tmp.unlink(missing_ok=True)


class SignIns:
    """Select one registered client on the shared browser and broker listener."""

    def __init__(self, apps):
        apps = tuple(apps)
        require(apps)
        self.authority = apps[0].cfg.authority("clinic")
        self.origin = apps[0].cfg.origin("clinic")
        self.clients = {}
        ordinary = {app.scope for app in apps if not credentialing(app.cfg)}
        require(len(ordinary) == 1)
        self.locks = {}
        seen = set()
        for app in apps:
            cfg = app.cfg
            require(
                cfg.authority("clinic") == self.authority
                and cfg.origin("clinic") == self.origin
                and (
                    not credentialing(cfg)
                    or app.scope == " ".join(deployment.CREDENTIAL_SCOPES)
                )
            )
            for key, value in (
                ("client", cfg.provider_client),
                ("callback", cfg.callback()),
                ("subject", app.uid),
                ("user", app.binding["uuid"].lower()),
                ("staff", app.binding["staff_id"]),
                ("email", app.binding["staff_email"].casefold()),
            ):
                require(value and (key, value) not in seen)
                seen.add((key, value))
            self.clients[cfg.provider_client] = app
            self.locks[cfg.provider_client] = threading.Lock()

    def lock(self, app):
        return self.locks[app.cfg.provider_client]

    def client(self, fields):
        app = self.clients.get(fields["client_id"])
        require(app and fields["redirect_uri"] == app.cfg.callback())
        return app

    def browser(self, header):
        # Cookie parsers can silently choose the last of two identical names.
        pairs = (part.strip().partition("=") for part in header.split(";"))
        (cookie,) = (value for key, _, value in pairs if key.strip() == COOKIE)
        require(re.fullmatch("[A-Za-z0-9_-]+", cookie))
        (app,) = (
            app
            for app in self.clients.values()
            if (session := app.session)
            and secrets.compare_digest(session.get("cookie", ""), cookie)
        )
        return app


class Handler(BaseHTTPRequestHandler):
    # No access/error log. A request target can contain a Google code or state.
    timeout = 8

    def log_message(self, *args):
        pass

    def one(self, name):
        (value,) = self.headers.get_all(name, [])
        return value

    def reply(
        self, status, data=b"", *, location=None, cookie=None, api=False, html=False
    ):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        # Chrome sends Origin: null for form POSTs under no-referrer.
        # Keep the origin check strict. Never forward a referrer to Google.
        self.send_header(
            "Referrer-Policy",
            "same-origin" if html and status == 200 else "no-referrer",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        if api:
            self.send_header("Access-Control-Allow-Origin", GUEST)
            self.send_header("Access-Control-Allow-Methods", "GET")
            self.send_header(
                "Access-Control-Allow-Headers", "authorization, content-type, accept"
            )
        if html:
            action = "'none'"
            if status == 200:
                target = (
                    self.callback
                    if self.path == CONSENT
                    else "https://accounts.google.com"
                )
                action = "'self' " + target
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; "
                "base-uri 'none'; frame-ancestors 'none'; form-action " + action,
            )
            self.send_header("Content-Type", "text/html; charset=utf-8")
        elif api or self.path == TOKEN:
            self.send_header("Content-Type", "application/json")
        else:
            self.send_header("Content-Type", "text/plain; charset=utf-8")
        if location:
            self.send_header("Location", location)
        if cookie is not None:
            self.send_header(
                "Set-Cookie",
                f"{COOKIE}={cookie}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age={180 if cookie else 0}",
            )
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        try:
            self.route()
        except (
            KeyError,
            TypeError,
            ValueError,
            OSError,
            subprocess.SubprocessError,
        ) as error:
            if HERE == BASE and (
                self.path in (SUBMIT, CONFIRM, TOKEN)
                or self.path.startswith(RETURN + "?")
            ):
                # No query, payload, identity, cookies or exception text.
                (BASE / "clinic-refusal.json").write_text(
                    json.dumps(
                        {
                            "time": int(time.time()),
                            "stage": self.path.split("?")[0].split("/")[-1],
                            "type": type(error).__name__,
                            "origin_matches": self.headers.get("Origin")
                            == self.server.signins.origin,
                            "same_origin": self.headers.get("Sec-Fetch-Site")
                            == "same-origin",
                            "has_cookie": COOKIE + "="
                            in self.headers.get("Cookie", ""),
                        }
                    )
                )
            self.reply(
                403,
                b"Sign-in unavailable. Please reopen your workspace."
                if self.command == "GET" or self.path in (CONFIRM, SUBMIT)
                else b"",
            )

    do_GET = do_POST = do_OPTIONS = dispatch

    def route(self):
        site = self.server.signins
        require(
            self.one("Host") == site.authority == self.one("X-DOD-Authority")
            and "Transfer-Encoding" not in self.headers
            and "#" not in self.path
            and self.path.startswith("/")
            and not self.path.startswith("//")
        )
        role = self.one("X-DOD-Clinic")
        require(role in self.server.roles)
        if role == "site":
            require(self.command == "GET" and self.path == "/_pilot/site")
            (profile,) = {app.site.fingerprint() for app in site.clients.values()}
            return self.reply(200, profile.encode())
        if role == "check":
            app = self.server.desktop
            require(self.command == "GET" and self.path == "/_pilot/clinic")
            with site.lock(app):
                require((LAB / "mysql.sock").is_socket() and not app.cleanup_pending)
                app.registration()
            # The supervisor probes its combined site listener. A guest probes
            # its own API socket and must be able to detect a crossed relay.
            target = app.site if "browser" in self.server.roles else app.cfg
            return self.reply(200, target.fingerprint().encode())
        path, _, raw = self.path.partition("?")
        body = None
        post = self.command == "POST"
        if post:
            size = int(self.one("Content-Length"))
            require(
                self.one("Content-Type").split(";")[0].strip() == FORM
                and 0 < size <= (65536 if path == SUBMIT else 24576)
                and self.path == path
            )
            body = self.rfile.read(size)
            require(len(body) == size)
        else:
            require(self.headers.get_all("Content-Length", ["0"]) == ["0"])
        if role == "api":
            # The socket, never a request field or bearer, identifies the VM.
            app = self.server.desktop
            query = params(raw, 3)
            require(
                not post
                and self.one("Origin") == GUEST
                and allowed_read(app.cfg, path, query)
            )
            if self.command == "OPTIONS":
                require(self.one("Access-Control-Request-Method") == "GET")
                return self.reply(204, api=True)
            with site.lock(app):
                status, result = app.read(path, query, self.one("Authorization"))
            self.reply(status, result, api=True)
            if path == SEARCH and status == 200:
                self.server.search_timing.completed()
            return
        if role == "token":
            require(post and path == TOKEN and "Origin" not in self.headers)
            app = site.client(params(body.decode("ascii"), 6))
            with site.lock(app):
                result = app.redeem(body, self.one("X-DOD-Lease"))
            return self.reply(200, result)
        require(
            role == "browser"
            and self.command in ("GET", "POST")
            and path in (START, RETURN, CONFIRM, CONSENT, SUBMIT)
            and post == (path in (CONFIRM, SUBMIT))
        )
        if post:
            require(
                self.one("Origin") == site.origin
                and self.one("Sec-Fetch-Site") == "same-origin"
            )
        if path == START:
            args = params(raw, 8)
            app = site.client(args)
            validate_start(app.cfg, app.scope, args)
            with site.lock(app):
                app.verify(raw)
                location = app.authorize(args)
                cookie = app.session["cookie"]
            return self.reply(303, location=location, cookie=cookie)
        header = self.one("Cookie")
        app = site.browser(header)
        self.callback = app.cfg.callback()
        with site.lock(app):
            # A private worker may have expired this session during selection.
            require(site.browser(header) is app)
            app.verify()
            status, location, data = app.advance(path, raw, body)
        return self.reply(
            status,
            data,
            location=location,
            cookie="" if path == SUBMIT or status == 403 else None,
            html=status in (200, 403),
        )


class Server(socketserver.UnixStreamServer):
    def __init__(self, address, signins, *, desktop=None, timing=None):
        # One commissioned VM keeps its existing combined listener. A pool
        # needs a shared sign-in socket plus one private API socket per VM.
        self.signins = signins
        self.roles = (
            {"browser", "token"}
            if desktop is None or len(signins.clients) == 1
            else set()
        )
        if desktop is None:
            self.roles.add("site")
        if desktop is not None:
            require(
                signins.clients.get(desktop.cfg.provider_client) is desktop
                and timing is not None
            )
            self.desktop = desktop
            self.search_timing = timing
            self.roles.update(("check", "api"))
        super().__init__(str(address), Handler)

    def handle_error(self, *args):
        pass


class SignInServer(Server):
    """One accept loop, at most one outstanding request per configured slot."""

    def __init__(self, address, signins):
        super().__init__(address, signins)
        self.capacity = len(signins.clients)
        self.pending = set()
        self.executor = ThreadPoolExecutor(max_workers=self.capacity)

    def process_request(self, request, client_address):
        # Only the accept loop mutates pending. The worker takes ownership
        # of the accepted socket until the complete response has been sent.
        self.pending.add(
            self.executor.submit(
                socketserver.ThreadingMixIn.process_request_thread,
                self,
                request,
                client_address,
            )
        )

    def poll(self, timeout):
        # Leave excess requests in the bounded socket backlog. Never queue
        # an unbounded number of accepted sockets in the executor.
        if self.pending:
            full = len(self.pending) >= self.capacity
            completed, self.pending = wait(
                self.pending,
                timeout=timeout if full else 0,
                return_when=FIRST_COMPLETED,
            )
            for worker in completed:
                worker.result()
            if full:
                return
        self.timeout = timeout
        self.handle_request()


@contextmanager
def listeners(shared, assignments):
    """Serialize one desktop's state while independent desktops can search.

    Assignments are (app, private socket path, private timing directory).
    Only a single commissioned VM can reuse the shared socket for its API.
    """
    assignments = tuple(assignments)
    site = SignIns(app for app, _, _ in assignments)
    shared = Path(shared).resolve()
    sockets = {Path(path).resolve() for _, path, _ in assignments}
    folders = {Path(folder).resolve() for _, _, folder in assignments}
    require(len(folders) == len(sockets) == len(assignments))
    require((shared in sockets) == (len(assignments) == 1))

    with ExitStack() as stack:

        def register(path, kind=Server, **kwargs):
            path = Path(path)
            server = kind(path, site, **kwargs)
            stack.callback(path.unlink, missing_ok=True)
            stack.enter_context(server)
            return server

        desktops = [
            register(path, desktop=app, timing=SearchTiming(folder))
            for app, path, folder in assignments
        ]
        if len(desktops) == 1:
            # Retain a single combined listener on the commissioned pilot.
            server = desktops[0]

            def combined(timeout=1):
                server.timeout = timeout
                server.handle_request()
                server.desktop.sweep()

            yield combined
            return

        # Each client has its own lock across sign-in, API requests and
        # withdrawal. An unrelated OAuth exchange can proceed independently.
        # Drain all request handlers before closing the sockets and database.
        signin = register(shared, SignInServer)
        stack.enter_context(signin.executor)
        stopping = threading.Event()

        def serve_desktop(server):
            # One worker per configured socket, never one per incoming request.
            # Even an idle desktop must notice expired or withdrawn access.
            server.timeout = 0.2
            while not stopping.is_set():
                server.handle_request()
                with site.lock(server.desktop):
                    server.desktop.sweep()

        pool = stack.enter_context(ThreadPoolExecutor(max_workers=len(desktops)))
        stack.callback(stopping.set)
        workers = [pool.submit(serve_desktop, server) for server in desktops]

        def poll(timeout=1):
            for worker in workers:
                if worker.done():
                    worker.result()
                    raise RuntimeError("Clinic worker stopped unexpectedly")
            signin.poll(timeout)

        yield poll


def release_socket(path):
    if path.exists() or path.is_symlink():
        owned(path, stat.S_ISSOCK)
        with socket.socket(socket.AF_UNIX) as probe:
            require(probe.connect_ex(str(path)) == errno.ECONNREFUSED)
        path.unlink()


def serve(apps, db):
    # Cover crashes before opening any socket. Attempt every cleanup even
    # when an earlier user has a broken registration or the worker failed.
    apps = tuple(apps)
    SignIns(apps)
    assignments = []
    with ExitStack() as shutdown:
        for app in apps:
            shutdown.callback(lambda a=app: db.poll() is None and a.revoke())
        for app in apps:
            app.revoke()
            path = SOCKET if len(apps) == 1 else BASE / app.cfg.clinic_socket("api")
            assignments.append((app, path, registration_folder(app.site, app.cfg)))
        for path in {SOCKET, *(path for _, path, _ in assignments)}:
            release_socket(path)
        with listeners(SOCKET, assignments) as poll:
            while db.poll() is None:
                poll()
        raise RuntimeError("Clinic database exited")


def rehearse(app):
    """Exercise the real module up to the provider. Never redeem an identity."""
    args = {
        "response_type": "code",
        "response_mode": "fragment",
        "client_id": app.cfg.provider_client,
        "redirect_uri": app.cfg.callback(),
        "scope": app.scope,
        "state": secrets.token_urlsafe(32),
        "code_challenge": secrets.token_urlsafe(32),
        "code_challenge_method": "S256",
    }
    url = app.authorize(start_query(app.cfg, app.scope, urlencode(args)))
    state = params(urlsplit(url).query, 24)["state"]
    print("PASS Google authorization URL and exact callback")
    _, _, page = app.advance(
        RETURN, urlencode({"error": "interaction_required", "state": state}), None
    )
    (csrf,) = re.findall(rb'name="csrf_token_form" value="([^"]+)"', page)
    _, interactive, _ = app.advance(
        CONFIRM, "", urlencode({"csrf_token_form": csrf.decode()}).encode()
    )
    second = params(urlsplit(interactive).query, 24)
    first = params(urlsplit(url).query, 24)
    require(all(first[k] != second[k] for k in ("state", "nonce", "code_challenge")))
    print("PASS module confirmation and fresh Google PKCE request")
    status, _, _ = app.cgi(
        RETURN,
        query={"error": "interaction_required", "state": second["state"]},
        cookies=app.session["cookies"],
    )
    require(status == 403)
    print("PASS repeated confirmation refused")


def registration_folder(site, cfg):
    require(cfg in site.clinicians())
    if cfg.vmid == site.vmid:
        return LAB
    root = LAB / "registrations"
    folder = root / str(cfg.vmid)
    for path in (root, folder):
        owned(path, stat.S_ISDIR)
    for name in ("fixture.json", "assigned-desktop"):
        path = folder / name
        owned(path)
        require(path.stat().st_nlink == 1 and 0 < path.stat().st_size <= 16384)
    return folder


def retained_fixture(cfg, *, site=None):
    """The original kit stored the client only in its validated assignment."""
    folder = registration_folder(site or cfg, cfg)
    fixture = json.loads(
        (folder / "fixture.json").read_bytes(), object_pairs_hook=deployment.unique
    )
    settings = json.loads(
        (folder / "assigned-desktop").read_bytes(), object_pairs_hook=deployment.unique
    )
    require(settings == cfg.clinic_settings() and fixture["callback"] == cfg.callback())
    if folder == LAB:
        fixture.setdefault("client", settings["client"])
    require(fixture["client"] == cfg.provider_client)
    return fixture


def registrations(site):
    records = {m: retained_fixture(m, site=site) for m in site.clinicians()}
    if len(records) > 1:
        for field in ("secret", "uuid", "staffEmail"):
            values = [row[field] for row in records.values()]
            require(all(isinstance(v, str) and v for v in values))
            require(
                len({v if field == "secret" else v.casefold() for v in values})
                == len(records)
            )
    return records


def retained_apps(site, web, *, configure=False):
    records = registrations(site)
    multiple = len(records) > 1
    staff = preflight(web, configure=configure, site=site if multiple else None)
    apps = []
    for cfg, fixture in records.items():
        uid = subject(
            cfg,
            fixture,
            "registration" if multiple else "preflight",
            hashlib.sha256(fixture["secret"].encode()).hexdigest()
            if multiple
            else None,
            site=site,
        )
        app = Clinic(
            cfg, web, staff[cfg] if multiple else staff, fixture, uid, site=site
        )
        if multiple:
            app.registration()
        apps.append(app)
    if multiple:
        SignIns(apps)
    return apps


def main(action):
    os.umask(0o077)
    require(action in ("offline", "configure", "rehearse", "serve"))
    site = deployment.load()
    cfg = site.clinicians()[0]

    def stop(*_):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    with database(cfg) as db:
        if action == "offline":
            registrations(site)
            preflight(site=site)
            return
        web = credentials(cfg, BASE / "google-web.json")
        apps = retained_apps(site, web, configure=action == "configure")
        if action == "serve":
            serve(apps, db)
        else:
            for app in apps:
                rehearse(app)


if __name__ == "__main__":
    try:
        main(sys.argv[1] if len(sys.argv) == 2 else "")
    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        sys.exit(
            f"Clinic unavailable ({type(error).__name__}). Verify the profile, database and Directory."
        )
