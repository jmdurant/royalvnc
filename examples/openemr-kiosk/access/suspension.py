"""Root-only local suspension for Google Directory protected desktops."""

import argparse
import fcntl
import getpass
import json
import os
import re
import stat
import subprocess
import sys
import syslog
from contextlib import ExitStack
from pathlib import Path

from broker.assignment import changing, directory
from maintenance.identity import asset

from . import policy

ASSIGNMENTS = Path("/etc/dod-workspace/assignments")
BINDINGS = Path("/etc/dod-access/access.json")
BOOT = Path("/proc/sys/kernel/random/boot_id")
# The broker keeps an outstanding sign-in for at most 300 seconds.
DRAIN = 310


def require(ok):
    if not ok:
        raise ValueError("Check the protected assignment and suspension state")


def find(email):
    desks = directory(ASSIGNMENTS, None)
    targets = [d for d in desks.values() if d.email == email]
    require(targets)
    # One marker per Google subject covers every application. Prefer the
    # existing clinic key for compatibility with earlier suspension records.
    key = asset(desks.get(email) or min(targets, key=lambda d: d.host))
    info = BINDINGS.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == policy.OWNER
        and not info.st_mode & 0o077
    )
    bindings = json.loads(BINDINGS.read_bytes())["bindings"]
    row = bindings[key]
    require(row["policy"] in ("google", "google+defguard"))
    uid = row["google_id"]
    require(all(bindings[asset(d)]["google_id"] == uid for d in targets))
    return key, uid, policy.suspension(uid)


def restore_ready(record, boot, now):
    started = record["since"]
    require(type(started) in (float, int) and 0 <= started < 1e12)
    for value in (boot, record["boot"]):
        require(re.fullmatch("[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value))
    # A new boot loses all in-memory authorizations. Still wait through a
    # complete sign-in window following that boot, independent of wall time.
    elapsed = now - started if record["boot"] == boot else now
    return elapsed >= DRAIN


def refresh():
    start = policy.now()
    subprocess.run(
        ["systemctl", "start", "dod-access.service"],
        check=True,
        timeout=30,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    checked = json.loads(policy.SNAPSHOT.read_bytes())["checked"]
    require(type(checked) in (float, int) and start <= checked <= policy.now())


def apply(action, email, folder):
    key, uid, marker = find(email)
    require(os.path.samestat(os.fstat(folder), marker.parent.lstat()))
    try:
        saved = marker.lstat()
    except FileNotFoundError:
        saved = None
    if action == "status":
        if saved is not None:
            return "suspended"
        return "approved" if policy.subject(key) == uid else "unapproved"
    if action == "suspend":
        if saved is not None:
            return "already suspended"
        with marker.open("x", encoding="ascii") as out:
            os.fchmod(out.fileno(), 0o600)
            json.dump(
                {"boot": BOOT.read_text().strip(), "since": policy.now(), "asset": key},
                out,
            )
            out.flush()
            os.fsync(out.fileno())
        os.fsync(folder)
        require(policy.subject(key) is None)
        return "suspended"
    require(
        action == "restore"
        and not changing(ASSIGNMENTS.parent / "maintenance")
        and saved is not None
        and stat.S_ISREG(saved.st_mode)
        and saved.st_uid == policy.OWNER
        and not saved.st_mode & 0o077
    )
    record = json.loads(marker.read_bytes())
    require(record["asset"] == key)
    if not restore_ready(record, BOOT.read_text().strip(), policy.now()):
        raise RuntimeError(
            "Wait through the 310-second sign-in window before restoration."
        )
    refresh()
    require(find(email) == (key, uid, marker) and policy.directory_subject(key) == uid)
    require(
        marker.lstat() == saved
        and not changing(ASSIGNMENTS.parent / "maintenance")
        and os.path.samestat(os.fstat(folder), marker.parent.lstat())
    )
    marker.unlink()
    os.fsync(folder)
    return "local suspension lifted"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "suspend", "restore"))
    args = parser.parse_args()
    os.umask(0o077)
    require(os.geteuid() == 0 and sys.stdin.isatty())
    email = getpass.getpass("Exact assigned Google address (hidden): ")
    with ExitStack() as stack:
        # Restoration must not race a reviewed removal. Emergency suspensions
        # stay available even when a deployment is in progress.
        if args.action == "restore":
            lock = stack.enter_context(open("/run/dod-install-employees.lock", "a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fd = os.open(policy.SUSPENSIONS, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        stack.callback(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        key, _, _ = find(email)
        result = apply(args.action, email, fd)
        syslog.openlog("dod-access-admin", facility=syslog.LOG_AUTHPRIV)
        syslog.syslog(
            syslog.LOG_NOTICE, f"action={args.action} asset={key[:12]} result={result}"
        )
        print("Workspace access:", result)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        subprocess.SubprocessError,
        EOFError,
    ):
        sys.exit(
            "Could not confirm workspace access. Check the assignment, status and Directory service."
        )
