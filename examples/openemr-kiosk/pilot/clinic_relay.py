"""Private manager-side SSH sockets for the secondary network services."""

import grp
import os
import pwd
import socket
import stat
import subprocess
import sys
import time

from pilot import deployment, guest_network
from pilot.guest_network import check
from pilot.secondary_network import CLINIC


def directory(path, uid, gid):
    check(uid > 0 and gid > 0, "Expected an unprivileged SSH owner and relay group")
    # Parent is /run, writable only by root. Never chown an existing path.
    if not path.exists() and not path.is_symlink():
        path.mkdir(mode=0o700)
        os.chown(path, uid, gid)
        path.chmod(0o2710)
    info = path.lstat()
    check(
        stat.S_ISDIR(info.st_mode)
        and path.resolve() == path
        and info.st_uid == uid
        and info.st_gid == gid
        and stat.S_IMODE(info.st_mode) == 0o2710,
        "Untrusted socket directory",
    )


def sockets(path, vmids, uid, gid, *, connect=False):
    targets = {path / f"{vmid}.sock" for vmid in vmids}
    if connect:
        for _ in range(120):
            if set(path.iterdir()) == targets:
                break
            time.sleep(0.1)
    check(set(path.iterdir()) == targets, "Incomplete clinic socket set")
    listeners = subprocess.check_output(["ss", "-xlH"], text=True, timeout=4).split()
    for target in targets:
        info = target.lstat()
        check(
            stat.S_ISSOCK(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == uid
            and info.st_gid == gid
            and str(target) in listeners,
            "Unexpected SSH socket",
        )
        if connect:
            # Run as its owner. A replacement symlink must never cause a
            # privileged chmod, including while SSH reconnects.
            subprocess.run(
                ["/bin/chmod", "0620", target],
                check=True,
                timeout=3,
                user=uid,
                group=gid,
                extra_groups=(),
                cwd="/",
                env={},
            )
        current = target.lstat()
        check(
            os.path.samestat(info, current) and stat.S_IMODE(current.st_mode) == 0o620,
            "Inaccessible clinic forward",
        )


def verify(site, *, action="check"):
    uid = int(os.environ["SUDO_UID"])
    group = grp.getgrnam(guest_network.CLINIC_GROUP)
    check(
        not group.gr_mem
        and group.gr_gid > 0
        and not any(u.pw_gid == group.gr_gid for u in pwd.getpwall()),
        "Use a dedicated relay group",
    )
    members = site.clinicians()
    check(len(members) > 1 and socket.gethostname() == site.node, "Wrong relay site")
    directory(CLINIC, uid, group.gr_gid)
    if action != "prepare":
        sockets(
            CLINIC,
            [m.vmid for m in members],
            uid,
            group.gr_gid,
            connect=action == "connect",
        )


def probe(site):
    """Check the actual primary relay and every TLS upstream before release."""
    pid = guest_network.output(
        "systemctl", "show", "dod-bridge-clinic.service", "-p", "MainPID", "--value"
    )
    check(pid.isdigit() and int(pid) > 1, "Primary relay missing")
    from pathlib import Path

    cmd = (Path("/proc") / pid / "cmdline").read_bytes().split(b"\0")
    check(
        cmd[1:]
        == [
            f"TCP4-LISTEN:{site.clinic_port},bind={site.gateway},so-bindtodevice={site.bridge},reuseaddr,fork,range={site.guest_ip}/32".encode(),
            f"UNIX-CONNECT:{CLINIC}/{site.vmid}.sock".encode(),
            b"",
        ],
        "Wrong primary clinic upstream",
    )
    for m in site.clinicians():
        check(
            subprocess.check_output(
                [
                    "/usr/bin/curl",
                    "-q",
                    "--noproxy",
                    "*",
                    "--max-time",
                    "6",
                    "-fsS",
                    "--unix-socket",
                    str(CLINIC / f"{m.vmid}.sock"),
                    m.origin("clinic") + "/_pilot/clinic",
                ],
                user="nobody",
                group="nogroup",
                extra_groups=(guest_network.CLINIC_GROUP,),
                cwd="/",
                env={},
                timeout=9,
                stderr=subprocess.DEVNULL,
            )
            == m.fingerprint().encode(),
            "Wrong manager clinic upstream",
        )


def main():
    _, action, fingerprint = sys.argv
    site = deployment.load(deployment.MANAGER, owner=0)
    check(
        action in ("prepare", "connect") and site.fingerprint() == fingerprint,
        "Unexpected profile",
    )
    verify(site, action=action)
    print("ready")


if __name__ == "__main__":
    main()
