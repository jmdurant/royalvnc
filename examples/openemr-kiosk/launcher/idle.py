"""Optional guest-local shutdown for unused, dedicated lab VMs."""

import fcntl
import json
import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

STATE = Path("/run/dod-idle")
LOCK = Path("/run/dod-launch")
TOKENS = Path("/run/dod-kiosk-access/tokens.json")
RUNTIME = Path("/run/dod-kiosk")
HOLD = Path("/etc/dod-kiosk/keep-running")
MAINTENANCE = Path("/etc/dod-maintenance")


def output(*args):
    return subprocess.check_output(args, text=True, timeout=5).strip()


def idle(exclude=None):
    # Even a disconnected browser may have a live session. Never infer
    # inactivity from viewer traffic, input or the lack of an open tab.
    props = output(
        "systemctl",
        "show",
        "dod-kiosk.service",
        "-p",
        "ActiveState",
        "-p",
        "LoadState",
        "-p",
        "Job",
        "-p",
        "Result",
        "-p",
        "ControlGroup",
    )
    status = dict(line.split("=", 1) for line in props.splitlines())
    # RuntimeMaxSec ends a normal session with failed/timeout on Debian.
    # Require systemd to have released the cgroup as well as the profile.
    state = status.pop("ActiveState", None), status.pop("Result", None)
    if state not in (("inactive", "success"), ("failed", "timeout")):
        return False
    if status != {"LoadState": "loaded", "Job": "", "ControlGroup": ""}:
        return False
    if RUNTIME.exists() or HOLD.exists():
        return False
    if TOKENS.exists() and json.loads(TOKENS.read_bytes()) != {}:
        return False
    sessions = json.loads(output("loginctl", "list-sessions", "--json=short"))
    return isinstance(sessions, list) and all(
        s.get("class") in ("manager", "manager-early")
        or (exclude and s.get("session") == exclude)
        for s in sessions
    )


@contextmanager
def launch_lock():
    fd = os.open(LOCK, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def check(delay):
    if not 60 <= delay <= 86400:
        raise ValueError("Set an idle delay between 60 seconds and 24 hours")
    since = STATE / "since"
    pending = STATE / "powering-off"
    with launch_lock():
        if pending.exists():
            return
        # Require consecutive successful samples. A stopped timer or a failed
        # check must not leave a previous countdown ready to expire.
        record = since.read_text() if since.exists() else None
        since.unlink(missing_ok=True)
        if MAINTENANCE.exists() or not idle():
            return
        # The grant file is replaced on every start and stop. Detect even a
        # complete short session between timer samples.
        stamp = TOKENS.stat().st_mtime_ns if TOKENS.exists() else 0
        now = start = time.monotonic()
        if record:
            previous, first, last = json.loads(record)
            if previous == stamp and 0 <= now - last <= 75:
                start = first
        if now - start < delay:
            since.write_text(json.dumps([stamp, start, now]))
            return
        if idle():
            pending.touch(exist_ok=False)
            try:
                output("systemctl", "--no-block", "poweroff")
            except Exception:
                pending.unlink(missing_ok=True)
                raise


if __name__ == "__main__":
    subprocess.run(["systemd-detect-virt", "--quiet", "--vm"], check=True)
    check(int(os.environ.get("DOD_IDLE_SECONDS", "900")))
