"""Single assigned lab VM. NetBird strips and replaces X-NetBird-User at the proxy."""
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import time

from endpoint import interface_address
from idle import MAINTENANCE, STATE, launch_lock

UNIT = "dod-kiosk.service"
TOKENS = Path("/run/dod-kiosk-access/tokens.json")
PAGE = Path(__file__).with_name("launch.html").read_bytes()
HOST = os.environ["DOD_LAUNCH_HOST"]
ASSIGNEE = os.environ["DOD_ASSIGNEE"]
PROXY = str(ipaddress.IPv4Address(os.environ["DOD_PROXY_IP"]))
if not re.fullmatch(r"[a-z0-9.-]+", HOST) or not re.fullmatch(r"[^,\s@]+@[^,\s@]+", ASSIGNEE):
    raise ValueError("Specify one launcher hostname and one assigned email")
if not ipaddress.IPv4Address(PROXY) in ipaddress.IPv4Network("100.64.0.0/10"):
    raise ValueError("Expected the proxy's NetBird tunnel IPv4 address")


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


def launch():
    # Starting an already active unit preserves its original RuntimeMaxSec deadline.
    with launch_lock():
        if MAINTENANCE.exists():
            raise Maintenance()
        if (STATE / "powering-off").exists():
            raise RuntimeError("Desktop shutdown is already queued")
        systemctl("start")
    session, _ = active_session()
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
    table = json.loads(TOKENS.read_bytes())
    token, = table
    current, remaining = active_session()
    if (not re.fullmatch("[0-9a-f]{64}", token)
            or table[token].get("role") != "controller" or current != session or not remaining):
        raise RuntimeError("Desktop changed during launch")
    return json.dumps(dict(token=token, session=session, remaining=remaining)).encode()


def application(env, start_response):
    def reply(status, body=b"", mime="text/plain"):
        start_response(status, [
            ("Content-Type", mime + "; charset=utf-8"), ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
            ("X-Content-Type-Options", "nosniff"),
            ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; "
             "base-uri 'none'; connect-src 'self'; frame-src 'self'; "
             "script-src 'unsafe-inline'; style-src 'unsafe-inline'"),
        ])
        return [body]

    # REMOTE_ADDR is the socket peer. Never take it from forwarding headers.
    if (env.get("REMOTE_ADDR") != PROXY or env.get("HTTP_HOST") != HOST or
            env.get("HTTP_X_NETBIRD_USER") != ASSIGNEE):
        return reply("403 Forbidden", b"This desktop is not assigned to this account.")
    path = env["PATH_INFO"]
    if env["REQUEST_METHOD"] == "GET" and path == "/":
        return reply("200 OK", PAGE, "text/html")
    if (env["REQUEST_METHOD"] != "POST" or env.get("HTTP_ORIGIN") != "https://" + HOST
            or env.get("HTTP_X_DOD_REQUEST") != "1"):
        return reply("403 Forbidden")
    try:
        if path == "/ready":
            if MAINTENANCE.exists():
                raise Maintenance()
            if (STATE / "powering-off").exists():
                return reply("503 Service Unavailable")
            return reply("204 No Content")
        if path == "/begin":
            return reply("200 OK", launch(), "application/json")
        if path in ("/status", "/end"):
            session, remaining = active_session()
            if not session or env.get("HTTP_X_DOD_SESSION") != session:
                return reply("410 Gone")
            if path == "/end":
                systemctl("stop")
                return reply("204 No Content")
            return reply("200 OK", json.dumps(dict(remaining=remaining)).encode(), "application/json")
    except Maintenance:
        return reply("409 Conflict", b"Desktop maintenance")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return reply("503 Service Unavailable", b"Desktop unavailable.")
    return reply("404 Not Found")
