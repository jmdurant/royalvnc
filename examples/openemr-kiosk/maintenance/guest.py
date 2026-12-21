"""Restricted, one-request maintenance endpoint. Run only as an SSH forced command."""

import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path("/etc/dod-kiosk")


def inventory(*, allow_unlabelled=False):
    osinfo = platform.freedesktop_os_release()
    if osinfo.get("ID") != "debian" or osinfo.get("VERSION_CODENAME") != "trixie":
        raise ValueError("Expected Debian 13")
    fmt = (
        "\\t".join(
            "${" + key + "}"
            for key in (
                "db:Status-Status",
                "binary:Package",
                "Version",
                "source:Package",
                "source:Version",
                "Built-Using",
            )
        )
        + "\\n"
    )
    packages, sources, running = {}, set(), None
    for line in subprocess.check_output(
        ["dpkg-query", "-W", "-f=" + fmt], timeout=25, text=True
    ).splitlines():
        status, binary, version, source, revision, built = line.split("\t")
        if status != "installed":
            continue
        packages[binary] = version
        sources.add((source, revision))
        # Debian signed kernel binaries carry the linux source version here.
        included = re.findall(r"([a-z0-9+.-]+) \(= ([^() ]+)\)", built)
        sources.update(included)
        if binary == "linux-image-" + platform.release():
            running = dict(included).get(
                "linux", revision if source == "linux" else None
            )
    release = ROOT / "release"
    return {
        "release": "unlabelled"
        if allow_unlabelled and not release.exists()
        else release.read_text().strip(),
        "architecture": subprocess.check_output(
            ["dpkg", "--print-architecture"], text=True, timeout=5
        ).strip(),
        "kernel": platform.release(),
        "kernel_source": running,
        "reboot": Path("/run/reboot-required").exists(),
        "packages": packages,
        "sources": sorted(sources),
    }


def request(op, asset, ticket):
    if __package__:
        from launcher import idle
    else:
        import idle

    identity = (ROOT / "asset").read_text().strip()
    if identity != asset or not re.fullmatch("[0-9a-f]{64}", identity):
        raise ValueError("Incorrect assignment")
    if op == "inventory":
        return dict(asset=identity, **inventory())
    if op not in ("drain", "release") or not re.fullmatch("[0-9a-f]{32}", ticket):
        raise ValueError("Unknown operation")
    with idle.launch_lock():
        marker = idle.MAINTENANCE
        if (idle.STATE / "powering-off").exists():
            raise RuntimeError("Shutdown pending")
        if marker.exists() and marker.read_text() != ticket:
            raise RuntimeError("Other maintenance in progress")
        if op == "release":
            marker.unlink(missing_ok=True)
            return {"asset": identity, "state": "available"}
        if not marker.exists():
            with marker.open("x") as out:
                out.write(ticket)
                out.flush()
                os.fsync(out.fileno())
        # The controlling SSH login itself must not keep the desktop busy.
        session = idle.output("loginctl", "show-session", "self", "-p", "Id", "--value")
        if not session:
            raise RuntimeError("Unknown management session")
        return {
            "asset": identity,
            "state": "idle" if idle.idle(exclude=session) else "busy",
        }


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if os.geteuid() != 0:
            raise PermissionError()
        data = json.loads(sys.stdin.buffer.read(512))
        print(json.dumps(request(**data)))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ):
        sys.exit("Maintenance request refused")
