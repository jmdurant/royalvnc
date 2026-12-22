#!/usr/bin/env python3
"""Read-only inventory of the private controller's mounted and peer trust copies."""

import hashlib
import inspect
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

if __package__:
    from . import workspace
else:
    import workspace


def require(ok):
    if not ok:
        raise ValueError("Controller trust mismatch")


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 16384)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(*args):
    return subprocess.check_output(
        args, text=True, timeout=15, stderr=subprocess.DEVNULL
    ).strip()


def mounts(controller, edge, roots, proxy, profile):
    """Read the live bind mounts, including stale inodes after atomic replacement."""

    def docker(*args):
        return command("docker", *args)

    def service(project, role):
        (container,) = docker(
            "ps",
            "--no-trunc",
            "-q",
            "--filter",
            "label=com.docker.compose.project=" + project,
            "--filter",
            "label=com.docker.compose.service=" + role,
        ).split()
        return container

    registration = docker(
        "inspect", "-f", '{{.Id}} {{index .Config.Labels "dod.profile"}}', proxy
    ).split()
    require(len(registration) == 2 and registration[1] == profile)
    groups = [
        (
            controller,
            [
                (service("dod-netbird-pilot", "edge"), "/tls.crt"),
                (service("dod-netbird-pilot", "management"), "/etc/netbird/tls.crt"),
            ],
        ),
        (edge, [(service("dod-private-edge", "tls"), "/run/controller.crt")]),
        (roots, [(registration[0], "/trust.crt")]),
    ]
    seen = set()
    for source, targets in groups:
        mounted = docker(
            "ps", "-aq", "--no-trunc", "--filter", "volume=" + str(source)
        ).split()
        require(sorted(mounted) == sorted(cid for cid, _ in targets))
        expected = digest(source)
        for cid, target in targets:
            require(cid not in seen)
            seen.add(cid)
            fmt = (
                '{{range .Mounts}}{{if eq .Destination "'
                + target
                + '"}}{{.Type}} {{.RW}} {{.Source}}{{end}}{{end}}'
            )
            require(docker("inspect", "-f", fmt, cid) == "bind false " + str(source))
            require(
                docker("exec", cid, "sha256sum", target).split() == [expected, target]
            )
    require(len(seen) == 4)


def peer_pin(roles):
    path = Path("/root/nb/ca.crt")
    for role in roles:
        unit = "dod-peer@" + role + ".service"
        require(command("systemctl", "is-active", unit) == "active")
        pid = int(command("systemctl", "show", "-p", "MainPID", "--value", unit))
        require(pid > 1)
        proc = Path("/proc") / str(pid)
        require(
            b"SSL_CERT_FILE=/root/nb/ca.crt"
            in (proc / "environ").read_bytes().split(b"\0")
        )
        require((proc / "root/root/nb/ca.crt").samefile(path))
    return digest(path)


def guest_pin(expected):
    import socket

    sys.path.insert(0, "/usr/local/lib/dod-kiosk")
    import deployment

    cfg = deployment.load(Path("/usr/local/lib/dod-kiosk/deployment.json"), owner=0)
    require(
        cfg.fingerprint() == expected["profile"] and cfg.guest == socket.gethostname()
    )
    require(Path("/etc/dod-kiosk/asset").read_text().strip() == expected["asset"])
    require(
        Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower()
        == expected["uuid"]
    )
    print(peer_pin(["guests"]))


def manager_pins(profile, guest_code):
    from maintenance.identity import asset
    from pilot import deployment, manager

    cfg = deployment.load(deployment.MANAGER, owner=0)
    require(cfg.assignment == "https" and cfg.fingerprint() == profile)
    if cfg.additional_desktops:
        primary, desk, more = manager.clinic_and_apps(cfg)
        assignments = [
            (member, *manager.checked_provider(member, row))
            for member, row in [(primary, desk), *more]
        ]
    else:
        assignments = [(cfg, *manager.target(cfg))]
    require([m for m, _, _ in assignments] == list(cfg.profiles()))
    pin = peer_pin(["broker", "frontend"])
    guests = {}
    for member, provider, desk in assignments:
        status = provider.api.request("GET", desk.path + "/status/current")["status"]
        require(status in ("running", "stopped"))
        if status == "running":
            expected = {
                "profile": member.fingerprint(),
                "uuid": desk.uuid,
                "asset": asset(desk),
            }
            result = json.loads(
                command(
                    "qm",
                    "guest",
                    "exec",
                    str(desk.vmid),
                    "--timeout",
                    "10",
                    "--",
                    "/usr/bin/python3",
                    "-B",
                    "-c",
                    guest_code + "\nguest_pin(" + repr(expected) + ")",
                )
            )
            require(
                result.get("exited") == 1
                and result.get("exitcode") == 0
                and result.get("out-truncated") == 0
                and not result.get("err-data")
                and result["out-data"].strip() == pin
            )
        guests[str(member.vmid)] = status
    require(
        deployment.load(deployment.MANAGER, owner=0) == cfg
        and peer_pin(["broker", "frontend"]) == pin
    )
    print(json.dumps({"pin": pin, "guests": guests}))


def code(*functions):
    return (
        "import hashlib, json, subprocess, sys\nfrom pathlib import Path\n"
        + "\n".join(
            inspect.getsource(f) for f in (require, digest, command, *functions)
        )
    )


def check(app):
    require(app.cfg.assignment == "https")
    profile = app.cfg.fingerprint()
    ssh, host = app.controller_ssh()
    remote = (
        code(mounts)
        + workspace.CONTROL_TLS
        + """
roots = retained_proxy.ROOT/"roots.crt"
broker = pilot.PRIVATE/"broker-ca.crt"
require(roots.read_bytes() == pin.read_bytes()+b"\\n"+broker.read_bytes())
mounts(pin, edge/"private/controller.crt", roots, record["name"], cfg.fingerprint())
require(digest(pin) == report["pin"] == digest(edge/"private/controller.crt"))
"""
    )
    controller = json.loads(
        workspace.output(
            [
                *ssh,
                host,
                "cd ~/dod-netbird-pilot && "
                + shlex.join(["python3", "-B", "-c", remote, profile]),
            ],
            timeout=45,
        )
    )
    manager = code(peer_pin, manager_pins) + "\nmanager_pins(sys.argv[1],sys.argv[2])"
    peers = json.loads(
        workspace.output(
            [
                *app.manager_ssh(),
                app.cfg.node,
                "cd /opt/dod-workspace && "
                + shlex.join(
                    [
                        "sudo",
                        "-n",
                        "/usr/bin/python3",
                        "-B",
                        "-c",
                        manager,
                        profile,
                        code(peer_pin, guest_pin),
                    ]
                ),
            ],
            timeout=30 + 20 * len(app.cfg.additional_desktops),
        )
    )
    summary = workspace.certificate_report(controller, peers["pin"], time.time())
    guests = peers["guests"]
    require(
        type(guests) is dict
        and set(guests) == {str(m.vmid) for m in app.cfg.profiles()}
        and all(value in ("running", "stopped") for value in guests.values())
    )
    verified = sum(value == "running" for value in guests.values())
    complete = verified == len(guests)
    return {
        "controller": summary["controller"],
        "mounted_copies_verified": 4,
        "peer_process_paths_verified": 2 + verified,
        "assigned_guest": "verified"
        if complete
        else "partial"
        if verified
        else "asleep_unchecked",
        "assigned_guests_verified": verified,
        "assigned_guests_asleep": len(guests) - verified,
    }, 0 if complete else 3


if __name__ == "__main__":
    if len(sys.argv) != 1:
        sys.exit("Usage: python3 -B pilot/controller_check.py")
    try:
        report, rc = check(workspace.Workspace(workspace.deployment.load()))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        subprocess.SubprocessError,
    ):
        sys.exit(
            "Controller trust check failed. Check the profile, mounted copies and peer services."
        )
    print(json.dumps(report, indent=2))
    sys.exit(rc)
