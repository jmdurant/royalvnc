"""VM controls on the dedicated retained host. Never take a VM ID from HTTP."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from broker.assignment import directory
from maintenance.identity import asset
from pilot import deployment
from proxmox.desktop import Proxmox, clone_uuid
from proxmox.provision import PVE

CONFIG = Path("/etc/dod-workspace")

# Use the same lock and activity checks as the installed idle timer. A power
# request must not race an incoming launch. No forced power-off fallback.
STOP = """
import sys
sys.path.insert(0, '/usr/local/lib/dod-kiosk')
import idle
with idle.launch_lock():
    if idle.MAINTENANCE.exists() or not idle.idle():
        sys.exit(1)
    pending=idle.STATE/'powering-off'
    pending.parent.mkdir(exist_ok=True, mode=0o755)
    pending.touch(exist_ok=False)
    try:
        idle.output('systemctl','--no-block','poweroff')
    except Exception:
        pending.unlink(missing_ok=True)
        raise
"""


def target(cfg):
    (desk,) = directory(CONFIG / "assignments", None).values()
    cfg.require_desk(desk)
    if desk.node != os.uname().nodename:
        raise ValueError("Unexpected manager")
    pve = PVE.from_file("localhost", CONFIG / "pve-ca.pem", CONFIG / "wake.token")
    if clone_uuid(pve, desk.node, desk.vmid) != desk.uuid:
        raise ValueError("VM identity mismatch")
    return Proxmox(pve), desk


def shutdown(provider, desk):
    state = provider.api.request("GET", desk.path + "/status/current")["status"]
    if state == "stopped":
        return
    if state != "running":
        raise RuntimeError("Unexpected power state")
    result = json.loads(
        subprocess.check_output(
            [
                "qm",
                "guest",
                "exec",
                str(desk.vmid),
                "--",
                "/usr/bin/python3",
                "-B",
                "-c",
                STOP,
            ],
            timeout=20,
        )
    )
    if result.get("exited") != 1 or result.get("exitcode") != 0:
        raise RuntimeError("Guest is busy or unavailable")
    end = time.monotonic() + 100
    while time.monotonic() < end:
        if (
            provider.api.request("GET", desk.path + "/status/current")["status"]
            == "stopped"
        ):
            return
        time.sleep(2)
    raise TimeoutError("Shutdown pending")


def inspect(provider, desk, cfg):
    # No credential material, user information or IP addresses in health output.
    status = provider.api.request("GET", desk.path + "/status/current")["status"]

    def up(name):
        return (
            subprocess.run(
                ["systemctl", "is-active", "--quiet", name], check=False
            ).returncode
            == 0
        )

    def valid_for_two_days(path):
        return (
            subprocess.run(
                ["openssl", "x509", "-in", path, "-noout", "-checkend", "172800"],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )

    from access import policy

    key = asset(desk)
    auth = policy.subject(key)
    binding = json.loads(Path("/run/dod-pilot/handoff.json").read_bytes())[
        "bindings"
    ].get(key)
    health = {
        "manager": True,
        "template": provider.api.host == "localhost"
        and "template: 1"
        in subprocess.check_output(
            ["qm", "config", str(cfg.template)], text=True
        ).splitlines()
        and subprocess.check_output(
            ["qm", "status", str(cfg.template)], text=True
        ).strip()
        == "status: stopped",
        "broker": up("dod-workspace") and Path("/run/dod-workspace/loaded").is_file(),
        "frontend": up("dod-peer@frontend"),
        "private_tls": all(
            valid_for_two_days(file)
            for file in (
                "/root/nb/ca.crt",
                "/root/tls/lab-ca.crt",
                "/etc/dod-workspace/server.crt",
                "/root/tls/guests.crt",
            )
        ),
        "control": up("dod-peer@broker")
        and subprocess.run(
            [
                "curl",
                "-fsS",
                "--max-time",
                "5",
                "--cacert",
                "/root/nb/ca.crt",
                "-o",
                "/dev/null",
                cfg.controller_origin + "/",
            ],
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0,
        "vm": status,
        "guest": status == "stopped"
        or (status == "running" and provider.ready(desk, False)),
        "directory": bool(auth),
        "clinic_binding": bool(auth and binding and auth == binding.get("google_id")),
    }
    return health


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "start", "stop"])
    parser.add_argument("--profile-id")
    args = parser.parse_args()
    cfg = deployment.load(deployment.MANAGER, owner=0)
    if args.profile_id is not None and args.profile_id != cfg.fingerprint():
        raise ValueError("Manager and supervisor profiles differ")
    provider, desk = target(cfg)
    if args.action == "check":
        print(json.dumps(inspect(provider, desk, cfg)))
        return
    if args.action == "stop":
        shutdown(provider, desk)
        print(f"{cfg.desktop} stopped.")
        return
    start = time.monotonic()
    while time.monotonic() - start < 150:
        if provider.ready(desk, True):
            print(
                f"{cfg.desktop} guest tunnel ready after {time.monotonic() - start:.1f}s."
            )
            return
        time.sleep(1)
    raise TimeoutError("Desktop startup timed out")


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        subprocess.SubprocessError,
    ) as error:
        sys.exit(
            f"Manager check failed ({type(error).__name__}). Check VM identity, activity and services."
        )
