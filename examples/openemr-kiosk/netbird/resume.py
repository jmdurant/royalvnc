"""Retry only NetBird management's failed join to the existing Caddy namespace."""

import fcntl
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PROJECT = "dod-netbird-pilot"
SERVICES = {"management", "edge", "dashboard"}
ERROR = "cannot join network of a non running container: "


def require(ok):
    if not ok:
        raise ValueError("Check the retained lab controller before retrying startup")


def command(*args):
    return subprocess.check_output(
        args, timeout=20, text=True, stderr=subprocess.DEVNULL
    ).strip()


def select(rows, spec, root, port, *, moved=False):
    """Return only the known failed container ID. No other state authorizes a start."""
    require(
        len(rows) == 3 and spec["name"] == PROJECT and set(spec["services"]) == SERVICES
    )
    services = {}
    for row in rows:
        labels = row["Config"]["Labels"]
        role = labels["com.docker.compose.service"]
        require(role in SERVICES and role not in services)
        image = spec["services"][role]["image"]
        require(
            re.fullmatch("[a-f0-9]{64}", row["Id"])
            and labels["com.docker.compose.project"] == PROJECT
            and labels["com.docker.compose.project.working_dir"] == str(root)
            and labels["com.docker.compose.project.config_files"]
            == str(root / ("compose.local.yaml" if moved else "compose.yaml"))
            and row["Config"]["Image"] == image
            and re.fullmatch(r"[\w./:-]+@sha256:[a-f0-9]{64}", image)
            and row["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped"
            and row["HostConfig"]["NetworkMode"] != "host"
            and (role == "edge" or not row["HostConfig"]["PortBindings"])
        )
        services[role] = row
    edge, management = services["edge"], services["management"]
    edge_id = edge["Id"]
    require(
        management["HostConfig"]["NetworkMode"] == "container:" + edge_id
        and edge["HostConfig"]["PortBindings"]
        == {f"{port}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}
        and "NB_SETUP_PAT_ENABLED=false" in management["Config"]["Env"]
    )
    state = management["State"]
    if not state["Error"]:
        return None
    require(
        state["Status"] == "exited"
        and state["ExitCode"] == 128
        and state["Error"] == ERROR + edge_id
        and not state["OOMKilled"]
        and all(
            services[key]["State"]["Status"] == "running"
            for key in ("edge", "dashboard")
        )
    )
    return management["Id"]


def resume(pilot, fingerprint, *, moved=False):
    root = Path.cwd()
    cfg = pilot.profile()
    require(
        root == pilot.ROOT
        and cfg.fingerprint() == fingerprint
        and (
            (
                root == Path.home() / "dod-netbird-pilot"
                and os.getuid() == 1000
                and cfg.assignment == "https"
                and not cfg.platform_ip
                and pilot.configured_origin() == cfg.origin("login")
                and (root / "private" / "retained-proxy" / "credential.json").is_file()
            )
            if moved
            else (
                cfg.domain == "local.example.invalid"
                and cfg.ssh_user == "dodcontrol"
                and pilot.configured_origin() == pilot.local_origin()
            )
        )
        and root.stat().st_uid == os.getuid()
        and not root.stat().st_mode & 0o077
        and not pilot.PRIVATE.is_symlink()
        and not os.path.lexists(pilot.PRIVATE / "tls-rehearsal")
        and not any(pilot.PRIVATE.glob("proxy-test-*"))
    )
    extra = ["-f", "compose.local.yaml"] if moved else []
    spec = json.loads(
        command("docker", "compose", *extra, "config", "--format", "json")
    )
    ids = command(
        "docker",
        "ps",
        "-aq",
        "--no-trunc",
        "--filter",
        "label=com.docker.compose.project=" + PROJECT,
    ).splitlines()
    require(len(ids) == 3)
    rows = json.loads(command("docker", "inspect", *ids))
    failed = select(rows, spec, root, cfg.controller_port, moved=moved)
    if failed is None:
        print("No failed namespace join. Left the controller unchanged.")
        return
    require(command("docker", "start", failed) == failed)
    pilot.ready()
    print("Restored management after Caddy started. Verified the HTTPS issuer.")


if __name__ == "__main__":
    try:
        moved = sys.argv[2:] == ["--moved"]
        if os.getuid() == 0 or (len(sys.argv) != 2 and not moved):
            sys.exit("Run as the controller owner with its profile fingerprint")
        sys.path.insert(0, str(Path.cwd()))
        import pilot

        with (pilot.PRIVATE / ".lab-maintenance.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            resume(pilot, sys.argv[1], moved=moved)
    except Exception as error:  # noqa: BLE001 - never write Docker output or operator inputs to the journal
        sys.exit(f"Controller startup check failed ({type(error).__name__})")
