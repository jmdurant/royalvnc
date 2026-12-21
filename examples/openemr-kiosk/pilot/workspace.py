#!/usr/bin/env python3
"""Run from the local Application Support copy. No secrets or browser overrides."""

import concurrent.futures
import ipaddress
import json
import os
import plistlib
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
BASE = HOME / "Library/Application Support/DesktopOnDemand/OpenEMR-Pilot"
DESK = BASE / "desk02"
SCRIPT = BASE / "workspace.py"
LIMA = "/opt/homebrew/bin/limactl"
MACHINE = "dod-desk02"
SSH_CONFIG = HOME / ".lima" / MACHINE / "ssh.config"
LABEL = "com.desktopondemand.openemr"
PLIST = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
ORIGIN = "https://workspace.dod.vr2fit.com:19443/"
NAMES = ("workspace", "desk02", "clinic", "login")
SSH = [
    "/usr/bin/ssh",
    "-F",
    "/dev/null",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=7",
    "-o",
    "ServerAliveInterval=15",
    "-o",
    "ServerAliveCountMax=3",
    "-o",
    "BatchMode=yes",
    "-o",
    "ExitOnForwardFailure=yes",
    "-o",
    "ControlPath=none",
    "-o",
    "ControlMaster=no",
    "-T",
]


def output(args, timeout=15):
    return subprocess.check_output(
        args, text=True, timeout=timeout, stderr=subprocess.DEVNULL
    ).strip()


def machine():
    row = json.loads(output([LIMA, "list", "--json", MACHINE]))
    if row["name"] != MACHINE:
        raise ValueError("Unexpected manager")
    return row["status"]


def supervisor_links():
    peers = json.loads(output(["/usr/local/bin/tailscale", "status", "--json"]))["Peer"]
    (host,) = (
        p["DNSName"]
        for p in peers.values()
        if p["HostName"].lower() == "james-alienware-aurora-r12" and p["Online"]
    )
    known = HOME / "Library/Application Support/Tailscale/ssh_known_hosts"
    if not host.endswith(".ts.net.") or not output(
        ["/usr/bin/ssh-keygen", "-F", host, "-f", str(known)]
    ):
        raise ValueError("Missing trusted controller host")
    return [
        SSH
        + [
            "-o",
            f'UserKnownHostsFile="{known}"',
            "-o",
            "HostKeyAlias=" + host,
            "-N",
            "-L",
            "127.0.0.1:18445:127.0.0.1:18445",
            "james@" + host[:-1],
        ],
        manager_ssh()
        + [
            "-N",
            "-R",
            "127.0.0.1:18445:127.0.0.1:18445",
            "-R",
            "127.0.0.1:18449:127.0.0.1:18449",
            "lima-" + MACHINE,
        ],
    ]


def manager_ssh():
    known = DESK / "manager_hosts"
    if (
        not known.is_file()
        or known.is_symlink()
        or known.stat().st_uid != os.getuid()
        or known.stat().st_mode & 0o022
    ):
        raise ValueError("Check the pinned manager host key")
    return [
        *SSH[:2],
        str(SSH_CONFIG),
        *SSH[3:],
        "-o",
        f'UserKnownHostsFile="{known}"',
        "-o",
        "HostKeyAlias=" + MACHINE,
        "-o",
        "NoHostAuthenticationForLocalhost=no",
    ]


def manager(action):
    if action not in ("check", "stop", "start"):
        raise ValueError("Unknown VM operation")
    return output(
        manager_ssh()
        + [
            "lima-" + MACHINE,
            "cd /opt/dod-workspace && sudo -n /usr/bin/python3 -B -m pilot.manager "
            + action,
        ],
        200 if action != "check" else 30,
    )


def ensure():
    if machine() == "Running":
        return
    if (
        machine() != "Stopped"
        or "plain: true"
        not in (SSH_CONFIG.parent / "lima.yaml").read_text().splitlines()
    ):
        raise RuntimeError("Manager unavailable or automatic forwarding enabled")
    output([LIMA, "start", "--tty=false", "--timeout=180s", MACHINE], 210)


def probe(label, *, discovery=False):
    if label not in NAMES or (discovery and label != "login"):
        return False
    host = label + ".dod.vr2fit.com"
    ip = output(["/usr/local/bin/tailscale", "ip", "-4", "james-alienware-aurora-r12"])
    if ipaddress.ip_address(ip) not in ipaddress.ip_network("100.64.0.0/10") or set(
        socket.gethostbyname_ex(host)[2]
    ) != {ip}:
        return False
    # Check DNS first. Pin this request to the same endpoint even across DNS changes.
    reply = output(
        [
            "/usr/bin/curl",
            "-q",
            "--noproxy",
            "*",
            "--connect-timeout",
            "4",
            "--max-time",
            "7",
            "--resolve",
            f"{host}:19443:{ip}",
            "-sS",
            *(
                [
                    "--fail",
                    "--max-filesize",
                    "131072",
                    f"https://{host}:19443/oauth2/.well-known/openid-configuration",
                ]
                if discovery
                else [
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    f"https://{host}:19443/_pilot/tls",
                ]
            ),
        ]
    )
    if not discovery:
        return reply == "204"
    doc = json.loads(reply)
    issuer = f"https://{host}:19443/oauth2"
    return isinstance(doc, dict) and all(
        doc.get(k) == issuer + path
        for k, path in (
            ("issuer", ""),
            ("authorization_endpoint", "/auth"),
            ("jwks_uri", "/keys"),
            ("token_endpoint", "/token"),
        )
    )


def health():
    info = {}
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        jobs = {"tls_" + label: pool.submit(probe, label) for label in NAMES}
        jobs["login_issuer"] = pool.submit(probe, "login", discovery=True)
        jobs["manager"] = pool.submit(manager, "check")
        for name, future in jobs.items():
            try:
                if name == "manager":
                    info.update(json.loads(future.result()))
                else:
                    info[name] = future.result()
            except (OSError, ValueError, subprocess.SubprocessError):
                info[name] = False
    return info


def supervise():
    children = []

    def finish(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, finish)
    try:
        ensure()
        for link in supervisor_links():
            children.append(
                subprocess.Popen(
                    link,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            )
        while all(child.poll() is None for child in children):
            report = {"checked": int(time.time()), "checks": health()}
            tmp = BASE / "health.tmp"
            tmp.write_text(json.dumps(report) + "\n")
            tmp.replace(BASE / "health.json")
            for _ in range(30):
                if any(child.poll() is not None for child in children):
                    return
                time.sleep(1)
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            child.wait(timeout=8)


def install():
    if not DESK.is_dir() or not (DESK / "manager_hosts").is_file():
        raise RuntimeError("The retained manager has not been provisioned")
    dest = BASE / "workspace.next"
    dest.write_bytes(Path(__file__).read_bytes())
    dest.chmod(0o700)
    dest.replace(SCRIPT)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    job = {
        "Label": LABEL,
        "ProgramArguments": ["/usr/bin/python3", "-B", str(SCRIPT), "supervise"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 20,
        "WorkingDirectory": str(BASE),
        "EnvironmentVariables": {
            "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        },
    }
    PLIST.write_bytes(plistlib.dumps(job))
    (BASE / "OpenEMR Workspace.webloc").write_bytes(plistlib.dumps({"URL": ORIGIN}))
    command = BASE / "OpenEMR Pilot.command"
    command.write_text(
        '#!/bin/sh\nexec /usr/bin/python3 -B "$(dirname "$0")/workspace.py" open\n'
    )
    command.chmod(0o700)
    print("Installed LaunchAgent and bookmark under Application Support.")


def main():
    os.umask(0o077)
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    if action == "install":
        install()
    elif action == "supervise":
        supervise()
    elif action in ("start", "stop"):
        print(manager(action))
    elif action == "check":
        report = health()
        print(json.dumps(report, sort_keys=True))
        if not all(report.values()):
            sys.exit(1)
    elif action == "open":
        if not probe("workspace"):
            sys.exit(
                "The private workspace cannot be reached over trusted HTTPS. Check the VPN."
            )
        subprocess.run(["/usr/bin/open", ORIGIN], check=True)
    else:
        sys.exit("Usage: workspace.py install|check|start|stop|open|supervise")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(
            f"Workspace unavailable ({type(error).__name__}). Run the health check or inspect the manager."
        )
