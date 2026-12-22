"""Install a temporary overlap or a single controller pin on the enrolled peers."""

import fcntl
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

PIN = Path("/root/nb/ca.crt")


def require(ok):
    if not ok:
        raise ValueError("Unexpected peer identity or maintenance state")


def update(data, roles):
    # Keep the old and new public trust together until the new server is live.
    old, new = data["old"].encode(), data["new"].encode()
    require(
        old != new
        and all(
            v.startswith(b"-----BEGIN CERTIFICATE-----")
            and v.count(b"BEGIN") == 1
            and v.endswith(b"-----END CERTIFICATE-----\n")
            and len(v) < 4096
            for v in (old, new)
        )
    )
    values = {"old": old, "overlap": old + b"\n" + new, "new": new}
    require(
        PIN.resolve() == PIN
        and PIN.stat().st_uid == 0
        and PIN.stat().st_nlink == 1
        and not PIN.stat().st_mode & 0o022
    )
    current = PIN.read_bytes()
    target = values[data["action"]]
    if target == current:
        return
    require(current in values.values() and values["overlap"] in (target, current))

    def replace(value):
        with tempfile.NamedTemporaryFile(dir=PIN.parent, delete=False) as file:
            try:
                file.write(value)
                file.flush()
                os.fsync(file.fileno())
                os.replace(file.name, PIN)
            finally:
                Path(file.name).unlink(missing_ok=True)
        units = [f"dod-peer@{r}.service" for r in roles]
        subprocess.run(["systemctl", "restart", *units], check=True, timeout=55)
        for unit in units:
            subprocess.run(
                ["systemctl", "is-active", "--quiet", unit], check=True, timeout=8
            )

    try:
        replace(target)
    except BaseException:
        replace(current)
        raise


def guest(data):
    sys.path.insert(0, "/usr/local/lib/dod-kiosk")
    import deployment
    import idle

    cfg = deployment.load(Path("/usr/local/lib/dod-kiosk/deployment.json"), owner=0)
    require(
        cfg.guest == socket.gethostname()
        and cfg.fingerprint() == data["profile"]
        and Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower()
        == data["uuid"]
        and Path("/etc/dod-kiosk/asset").read_text().strip() == data["asset"]
    )
    own = re.search(r"/session-([0-9]+)\.scope", Path("/proc/self/cgroup").read_text())
    with idle.launch_lock():
        require(
            own
            and idle.idle(exclude=own[1])
            and not (idle.STATE / "powering-off").exists()
        )
        ticket = data["ticket"]
        if data["action"] == "hold":
            with idle.MAINTENANCE.open("x") as file:
                file.write(ticket)
            return
        require(
            not idle.MAINTENANCE.is_symlink() and idle.MAINTENANCE.read_text() == ticket
        )
        if data["action"] == "release":
            idle.MAINTENANCE.unlink()
        else:
            update(data, ["guests"])


def manager_host(data, source):
    from maintenance.identity import asset
    from pilot import deployment, manager

    cfg = deployment.load(deployment.MANAGER, owner=0)
    require(
        cfg.assignment == "https"
        and cfg.fingerprint() == data["profile"]
        and not cfg.additional_desktops
    )
    provider, desk = manager.target(cfg)
    key = asset(desk)
    with Path("/run/dod-peer-tls.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(
            (manager.CONFIG / "maintenance" / key).read_text() == data["ticket"]
            and provider.api.request("GET", desk.path + "/status/current")["status"]
            == "running"
        )
        command = shlex.join(
            [
                "sudo",
                "-n",
                "/usr/bin/python3",
                "-B",
                "-c",
                source + "\nguest(json.load(sys.stdin))",
            ]
        )
        subprocess.run(
            [
                "ssh",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=6",
                cfg.desktop,
                command,
            ],
            input=json.dumps(dict(data, uuid=desk.uuid, asset=key)).encode(),
            check=True,
            timeout=85,
        )
        if data["action"] not in ("hold", "release"):
            update(data, ["frontend", "broker"])
