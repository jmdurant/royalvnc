"""One Mac. Use a real Proxmox guest and the dedicated Lima lab controller."""

import argparse
import io
import os
import re
import runpy
import secrets
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pilot import admin, deployment, peer_setup, workspace

local = runpy.run_path(str(ROOT / "pilot/local-controller"))
need = local["need"]


@contextmanager
def link(cfg):
    # The temporary listener on the operator Mac is a private Unix socket.
    # No host TCP listener, DNS change, Tailscale login or employee controller.
    vm = cfg.controller
    site = deployment.load()
    ssh, host = workspace.local_operator(site, vm).controller_ssh()
    with tempfile.TemporaryDirectory(prefix="dod-nb-", dir="/tmp") as tmp:
        sock = Path(tmp) / "control"
        cmd = [
            *ssh,
            "-NT",
            "-L",
            f"{sock}:127.0.0.1:{cfg.controller_port}",
            host,
        ]
        with subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, start_new_session=True
        ) as proc:
            try:
                for _ in range(70):
                    need(proc.poll() is None)
                    if sock.is_socket():
                        break
                    time.sleep(0.1)
                need(sock.is_socket())
                yield sock
            finally:
                proc.terminate()
                proc.wait(timeout=15)


def harness(app):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w") as archive:
        for name in (
            "pilot/enrollment.py",
            "pilot/enroll_guest.py",
            "tests/check_enrollment.py",
            "tests/clinic_guests.py",
            "tests/secondary_vm.py",
        ):
            archive.add(ROOT / name, arcname=name, recursive=False)
    cmd = 'set -e; umask 077; stage=$(mktemp -d /root/dod-local-enroll.XXXXXXXX); tar --no-same-owner -xf - -C "$stage"; echo "$stage"'
    stage = (
        subprocess.check_output(
            [
                *app.manager_ssh(),
                app.cfg.node,
                shlex.join(["sudo", "-n", "bash", "-ec", cmd]),
            ],
            input=payload.getvalue(),
            timeout=25,
            text=False,
        )
        .decode()
        .strip()
    )
    need(re.fullmatch(r"/root/dod-local-enroll\.[a-zA-Z0-9]{8}", stage))
    return stage


def check(app, cfg, label, *, rehearse_tls=False):
    need(re.fullmatch(deployment.LABEL, label) and cfg.controller != app.cfg.manager)
    capacity = app.storage()
    reserve = capacity["reserve_mib"]
    need(min(capacity["mac_mib"], capacity["manager_mib"]) > reserve + 512)
    proposed = deployment.parse(admin.inventory(app.cfg, label)["site"])
    (row,) = proposed.additional_desktops
    need(row.desktop == label and isinstance(row, deployment.Application))
    candidate = replace(cfg, additional_desktops=(row,))
    local["pin_controller"](cfg.controller, app.cfg.manager)
    local["lab_token"](app.cfg, cfg, "renew-token")
    manager = harness(app)
    port = 49152 + secrets.randbelow(16384)
    need(
        port
        not in (
            cfg.controller_port,
            cfg.https_port,
            cfg.clinic_port,
            cfg.directory_port,
        )
    )
    run = shlex.join(
        [
            "sudo",
            "-n",
            "env",
            f"PYTHONPATH={manager}:{manager}/tests:/opt/dod-workspace",
            "/usr/bin/python3",
            "-Bu",
            manager + "/tests/check_enrollment.py",
            label,
            str(reserve),
            "--local",
        ]
    )

    def isolated(command):
        return local["remote"](cfg, local["CHECK"] + command)

    with (
        link(cfg) as sock,
        peer_setup.controller(
            None, cfg, candidate, lab_command=isolated, rehearse_tls=rehearse_tls
        ) as (
            controller,
            trust,
        ),
        peer_setup.channel(
            [*app.manager_ssh(), "-R", f"127.0.0.1:{port}:{sock}", app.cfg.node, run]
        ) as guest,
    ):
        peer_setup.send(
            guest,
            dict(trust, port=port, prefix=cfg.peer_prefix, rehearse_tls=rehearse_tls),
        )
        peer_setup.relay(
            guest,
            controller,
            candidate.profiles()[1:],
            trust["pin"],
            lab=True,
            rehearse_tls=rehearse_tls,
        )
        need(peer_setup.receive(guest) == {"stopped": True})
    print("PASS Proxmox and local controller enrollment and cleanup")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("controller")
    parser.add_argument("label")
    parser.add_argument(
        "--rehearse-tls",
        action="store_true",
        help="Temporarily change the lab controller trust and roll it back",
    )
    args = parser.parse_args()
    site = deployment.load()
    check(
        workspace.Workspace(site),
        local["profile"](site, args.controller),
        args.label,
        rehearse_tls=args.rehearse_tls,
    )
