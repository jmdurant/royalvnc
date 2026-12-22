"""Single assigned lab VM. NetBird strips and replaces X-NetBird-User at the proxy."""
import ipaddress
import json
import math
import os
import re
import socket
import stat
import subprocess
import time
from html import escape
from pathlib import Path

import idle
from capture import QUIET
from idle import MAINTENANCE, STATE, launch_lock

from endpoint import interface_address

if __package__:
    from . import desktop_request
else:
    import desktop_request

UNIT = "dod-kiosk.service"
TOKENS = Path("/run/dod-kiosk-access/tokens.json")
REVOKED = Path("/etc/dod-revoked")
LEASE_SECONDS = 30
# The broker independently expires the code 50 seconds after consent.
CLAIM_SECONDS = 45
PAGE = Path(__file__).with_name("launch.html").read_bytes()
HOST = os.environ["DOD_LAUNCH_HOST"]
ASSIGNEE = os.environ["DOD_ASSIGNEE"]
PROXY = str(ipaddress.IPv4Address(os.environ["DOD_PROXY_IP"]))
APPLICATION = os.environ.get("DOD_APPLICATION", "")


def launcher_host(host):
    profile = Path(__file__).with_name("deployment.json")
    try:
        profile.lstat()
    except FileNotFoundError:
        if APPLICATION:
            return False
        label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        return len(host) <= 253 and re.fullmatch(rf"{label}(?:\.{label})*\.[a-z]{{2,63}}", host)
    if __package__:
        from pilot.deployment import load
    else:
        from deployment import load

    cfg = load(profile, owner=0)
    return (host == cfg.assigned("desktop") and socket.gethostname() == cfg.guest
            and getattr(cfg, "application", "") == APPLICATION
            and not getattr(cfg, "additional_desktops", ()))


if not launcher_host(HOST) or not re.fullmatch(r"[^,\s@]+@[^,\s@]+", ASSIGNEE):
    raise ValueError("Specify one launcher hostname and one assigned email")
if not ipaddress.IPv4Address(PROXY) in ipaddress.IPv4Network("100.64.0.0/10"):
    raise ValueError("Expected the proxy's NetBird tunnel IPv4 address")


def access_policy():
    mode = os.environ.get("DOD_ACCESS", "lab")
    if mode == "lab":
        return None
    if mode != "directory":
        raise ValueError("Unknown desktop access policy")
    from access_check import configured

    if APPLICATION:
        return configured(os.environ["CREDENTIALS_DIRECTORY"], application=True)
    return configured(
        os.environ["CREDENTIALS_DIRECTORY"],
        provider_url=os.environ["DOD_URL"] if HANDOFF else None,
    )


HANDOFF = os.environ.get("DOD_HANDOFF") == "1"
EMBEDDED = os.environ.get("DOD_EMBEDDED_PROXY") == "1"
ACCESS = access_policy()
if APPLICATION:
    if HANDOFF or not EMBEDDED or ACCESS is None or os.environ.get("DOD_MEDIA") != "browser":
        raise ValueError("Expected a dedicated managed application desktop")
    name = escape(APPLICATION).encode()
    if b"dataset.application" not in PAGE:
        raise ValueError("Expected the application launcher")
    PAGE = PAGE.replace(b'<html lang="en">', b'<html lang="en" data-application="' + name + b'">')
    PAGE = PAGE.replace(b"OpenEMR workspace", name + b" workspace").replace(b"OpenEMR lab", name)
elif EMBEDDED and not HANDOFF:
    raise ValueError("Managed NetBird proxy requires desktop handoff")
if HANDOFF and (ACCESS is None or os.environ.get("DOD_MEDIA") != "browser"):
    raise ValueError("Desktop sign-in requires directory access and a local provider build")


def permitted():
    return not REVOKED.exists() and (ACCESS is None or ACCESS())


def systemctl(*args):
    return subprocess.check_output(
        ["systemctl", "--no-ask-password", *args, UNIT], timeout=14, text=True
    ).strip()


def active_session():
    props = dict(line.split("=", 1) for line in systemctl(
        "show", "-p", "ActiveState", "-p", "InvocationID",
        "-p", "ActiveEnterTimestampMonotonic").splitlines())
    if props.get("ActiveState") != "active":
        return None, 0
    # Read systemd's numeric limit, including any local override, in microseconds.
    limit = int(subprocess.check_output([
        "busctl", "get-property", "org.freedesktop.systemd1",
        "/org/freedesktop/systemd1/unit/dod_2dkiosk_2eservice",
        "org.freedesktop.systemd1.Service", "RuntimeMaxUSec"
    ], timeout=3, text=True).split()[1])
    if limit == 2**64 - 1:
        raise RuntimeError("A finite kiosk lifetime is required")
    end = (int(props["ActiveEnterTimestampMonotonic"]) + limit) / 1_000_000
    return props["InvocationID"], max(0, math.ceil(end - time.monotonic()))


class Maintenance(Exception):
    pass


class Occupied(Exception):
    pass


class Revoked(Exception):
    pass


def renew(session):
    # Only dod-launch can write here. Use the systemd invocation, never a
    # browser-supplied filename or timestamp. The directory is boot-local.
    tmp = idle.LOCK / "lease.tmp"
    tmp.write_text(json.dumps([session, time.monotonic() + LEASE_SECONDS]))
    tmp.replace(idle.LOCK / "lease")


def controller(session):
    try:
        issued, expires = json.loads((idle.LOCK / "lease").read_bytes())
        table = json.loads(TOKENS.read_bytes())
        token, = table
        if (not REVOKED.exists() and issued == session
                and 0 < expires - time.monotonic() <= LEASE_SECONDS
                and re.fullmatch("[0-9a-f]{64}", token)
                and table[token].get("role") == "controller"):
            return token
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def capture_marker(path):
    # This signal comes from the kiosk user. Never follow a link or read
    # file contents. Distinguish consecutive releases between status polls.
    try:
        info = path.lstat()
    except (FileNotFoundError, PermissionError):
        return None  # The monitor has not published its first sample yet.
    return str(info.st_mtime_ns) if stat.S_ISREG(info.st_mode) else None


def last_release():
    return capture_marker(QUIET)


def enforce():
    with launch_lock():
        session, remaining = active_session()
        if session and (not remaining or not controller(session) or not permitted()):
            systemctl("stop")


def launch():
    # Starting an already active unit preserves its original RuntimeMaxSec deadline.
    with launch_lock():
        if not permitted():
            raise Revoked()
        if MAINTENANCE.exists():
            raise Maintenance()
        if (STATE / "powering-off").exists():
            raise RuntimeError("Desktop shutdown is already queued")
        session, remaining = active_session()
        if session and (not remaining or not controller(session)):
            systemctl("stop")
            session = None
        # A NetBird header alone cannot reopen an authenticated clinical session.
        if (HANDOFF or APPLICATION) and session:
            raise Occupied()
        resumed = bool(session)
        if not session:
            systemctl("start")
            session, _ = active_session()
            if not session:
                raise RuntimeError("Desktop did not start")
            renew(session)
    address = interface_address(os.environ["DOD_INTERFACE"])
    deadline = time.monotonic() + 12
    while session and time.monotonic() < deadline:
        try:
            with socket.create_connection((address, 8443), timeout=0.4):
                break
        except OSError:
            time.sleep(0.25)
    else:
        raise RuntimeError("Desktop failed to start")
    with launch_lock():
        current, remaining = active_session()
        if current == session and not permitted():
            systemctl("stop")
            raise Revoked()
        token = controller(current)
        if current != session or not remaining or not token:
            raise RuntimeError("Desktop changed during launch")
        renew(session)
        if HANDOFF and not resumed:
            (idle.LOCK / "first-claim-ms").unlink(missing_ok=True)
            (idle.LOCK / "handoff").write_text(json.dumps([session, time.monotonic() + CLAIM_SECONDS]))
        grant = {
            "handoff": HANDOFF,
            "token": token, "session": session, "remaining": remaining,
            "resumed": resumed, "lastRelease": last_release(),
        }
    return json.dumps(grant).encode()


def application(env, start_response):
    def reply(status, body=b"", mime="text/plain", extra=()):
        start_response(status, [
            *extra, ("Content-Type", mime + "; charset=utf-8"), ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
            ("X-Content-Type-Options", "nosniff"),
            ("Permissions-Policy", "camera=(), microphone=()" if APPLICATION else "camera=(self), microphone=(self)"),
            ("Content-Security-Policy", ("default-src 'none'; frame-ancestors 'none'; "
             "base-uri 'none'; connect-src 'self'; frame-src 'self'; "
             "script-src 'unsafe-inline'; style-src 'unsafe-inline'")),
        ])
        return [body]

    # REMOTE_ADDR is the socket peer. Never take it from forwarding headers.
    source = env.get("REMOTE_ADDR")
    if (not source or env.get("HTTP_HOST") != HOST or
            env.get("HTTP_X_NETBIRD_USER") != ASSIGNEE or
            not (ACCESS.check(source) if EMBEDDED else source == PROXY)):
        return reply("403 Forbidden", b"This desktop is not assigned to this account.")
    path = env["PATH_INFO"]
    if path != "/end" and REVOKED.exists():
        return reply("403 Forbidden")
    if env["REQUEST_METHOD"] == "GET" and path == "/":
        return reply("200 OK", PAGE, "text/html")
    if (env["REQUEST_METHOD"] != "POST" or env.get("HTTP_ORIGIN") != "https://" + HOST
            or env.get("HTTP_X_DOD_REQUEST") != "1"):
        return reply("403 Forbidden")
    try:
        if path == "/ready":
            if not permitted():
                raise Revoked()
            if MAINTENANCE.exists():
                raise Maintenance()
            if (STATE / "powering-off").exists():
                return reply("503 Service Unavailable")
            if HANDOFF or APPLICATION:
                with launch_lock():
                    session, left = active_session()
                    if session and left and controller(session):
                        raise Occupied()
                    if HANDOFF:
                        return reply("204 No Content", extra=[("X-DOD-Signin", "1")])
            return reply("204 No Content")
        if path == "/begin":
            return reply("200 OK", launch(), "application/json")
        if path in ("/status", "/end"):
            with launch_lock():
                session, remaining = active_session()
                if not session or env.get("HTTP_X_DOD_SESSION") != session:
                    return reply("410 Gone")
                if path == "/end":
                    systemctl("stop")
                    return reply("204 No Content")
                if not permitted():
                    systemctl("stop")
                    raise Revoked()
                if not remaining or not controller(session):
                    systemctl("stop")
                    return reply("410 Gone")
                status = {"remaining": remaining, "lastRelease": last_release()}
                if capture_marker(QUIET.parent / "active"):
                    status["captureActive"] = True
                if HANDOFF:
                    status["handoff"] = handoff_status(session)
                renew(session)
            return reply("200 OK", json.dumps(status).encode(), "application/json")
    except Occupied:
        return reply("423 Locked")
    except Revoked:
        return reply("403 Forbidden")
    except Maintenance:
        return reply("409 Conflict", b"Desktop maintenance")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return reply("503 Service Unavailable", b"Desktop unavailable.")
    return reply("404 Not Found")


def eligible(session):
    current, left = active_session()
    return (current == session and left > 0 and not MAINTENANCE.exists()
            and not (STATE / "powering-off").exists() and controller(session) and permitted())


def desktop(env, start_response):
    """Separate listener. Never dispatch this handler from the proxy application."""
    url = os.environ["DOD_URL"] if HANDOFF and ACCESS is not None else None
    return desktop_request.handle(env, start_response, url, issue)


def handoff_status(session):
    # Called under the launch lock. Never send the marker or credentials to the viewer.
    try:
        current, deadline = json.loads((idle.LOCK / "handoff").read_bytes())
        if session == current and 0 < deadline - time.monotonic() <= CLAIM_SECONDS:
            return "waiting"
    except FileNotFoundError:
        try:
            if (idle.LOCK / "delivered").read_text() == session:
                return "delivered"
        except OSError:
            pass
    except (OSError, TypeError, ValueError):
        pass
    return "failed"


def issue(args, reply):
    received = time.monotonic()
    marker = idle.LOCK / "handoff"
    with launch_lock():
        current, left = active_session()
        if not current or not left or not controller(current):
            return reply("403 Forbidden")
        if not marker.exists():
            return reply("425 Too Early")
        session, deadline = json.loads(marker.read_bytes())
        if session != current:
            return reply("425 Too Early")
        if not 0 < deadline - time.monotonic() <= CLAIM_SECONDS or not eligible(session):
            return reply("403 Forbidden")
        # A duration only, never a request body, identifier or grant. Record
        # once even if the desktop is still waiting for the browser to bind.
        try:
            with (idle.LOCK / "first-claim-ms").open("x") as timing:
                timing.write(str(max(0, round((received - deadline + CLAIM_SECONDS) * 1000))))
        except OSError:
            pass
        status, data = ACCESS.claim(session, args["server"], args["client_id"])
        if status == 425:
            return reply("425 Too Early")
        marker.unlink()
        if status == 200 and time.monotonic() < deadline and eligible(session):
            (idle.LOCK / "delivered").write_text(session)
            return reply("200 OK", data)
    return reply("403 Forbidden")


if __name__ == "__main__":
    # Independent of HTTP traffic and Gunicorn worker restarts. An unexpected
    # exit takes down dod-launch and its bound kiosk.
    while True:
        enforce()
        time.sleep(2)
