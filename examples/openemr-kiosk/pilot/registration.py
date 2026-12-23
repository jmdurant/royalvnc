"""Prepare dedicated clients for the empty retained OpenEMR pilot.

The browser supplies only a reviewed revision. Credentials travel on private
pipes to the CLI and the pinned manager, never in proposals or HTTP responses.
"""

import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import tempfile
from pathlib import Path

from pilot import clinic
from pilot.clinic import require

HERE = Path(__file__).resolve().parent
FIELDS = {"client", "staffEmail", "uuid", "callback", "secret"}


def additions(before, after):
    previous = before.profiles()
    require(
        before.assignment == after.assignment == "https"
        and after.profiles()[: len(previous)] == previous
        and len(after.profiles()) > len(previous)
    )
    return after.clinicians()[len(before.clinicians()) :]


def pin(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()


def save(folder, name, data):
    with (folder / name).open("x") as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(data, out, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())


def prepare(before, after, changes, linked):
    """A retry may reuse an exact pending client but can never reassign it."""
    clinicians = {m.vmid: m for m in additions(before, after)}
    requests = [row for row in changes if row.get("prepare_client")]
    require(requests and len({r["vmid"] for r in requests}) == len(requests))
    records = {}
    for row in requests:
        member = clinicians[row["vmid"]]
        person = linked[row["person"]]
        require(
            person["groups"] == [member.staff_group]
            and person["authorized"] is (not member.clinic_access)
            and person["email"] == row["email"]
            and row["group"] == member.staff_group
            and row["label"] == member.desktop
            and row["application"] == member.title
            and pin([person["uuid"], person["email"]]) == row["person"]
        )
        records[member] = {
            "staffEmail": person["email"],
            "uuid": person["uuid"],
            "client": member.provider_client,
            "callback": member.callback(),
        }
    return clients(before, after, "prepare", records)


def clients(before, after, action, creating=None, *, expected=None):
    if action in ("check-removal", "retire", "retired"):
        members = [m for m in before.removed(after) if not m.application]
        before, after = after, before
    else:
        members = additions(before, after)
        require(action in ("prepare", "check", "enable", "disable"))
    require(members)
    require((action == "prepare") == bool(creating))
    require(
        (action in ("enable", "disable", "retire", "retired")) == (expected is not None)
    )
    root = clinic.LAB
    clinic.owned(root, stat.S_ISDIR)
    require(root.resolve() == root)
    for name in (
        "clinic-ready",
        "retained-clinic",
        "isolated-lab",
        "scopes",
        "assigned-desktop",
        "fixture.json",
    ):
        clinic.owned(root / name)
    sock = (root / "mysql.sock").lstat()
    require(stat.S_ISSOCK(sock.st_mode) and sock.st_uid == os.getuid())
    parent = root / "registrations"
    if creating:
        parent.mkdir(mode=0o700, exist_ok=True)
    clinic.owned(parent, stat.S_ISDIR)
    fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = clinic.registrations(before)
        rows = {}
        for member in members:
            if creating and member not in creating:
                continue
            dest = parent / str(member.vmid)
            if creating and not dest.exists():
                require(not dest.is_symlink())
                record = creating[member]
                for field in ("staffEmail", "uuid"):
                    require(
                        all(
                            r[field].casefold() != record[field].casefold()
                            for r in saved.values()
                        )
                    )
                with tempfile.TemporaryDirectory(dir=parent) as temp:
                    folder = Path(temp)
                    save(folder, "assigned-desktop", member.clinic_settings())
                    save(
                        folder,
                        "fixture.json",
                        dict(record, secret=secrets.token_urlsafe(64)),
                    )
                    require(not dest.exists() and not dest.is_symlink())
                    folder.rename(dest)
                    os.fsync(fd)
            row = clinic.retained_fixture(member, site=after)
            require(
                set(row) == FIELDS
                and isinstance(row["secret"], str)
                and re.fullmatch(r"[!-~]{1,4096}", row["secret"])
            )
            if creating:
                require(row == dict(creating[member], secret=row["secret"]))
            for key in ("staffEmail", "uuid", "secret"):
                require(
                    all(
                        other[key] != row[key]
                        if key == "secret"
                        else other[key].casefold() != row[key].casefold()
                        for other in saved.values()
                    )
                )
            saved[member] = rows[member.desktop] = row
        require(not creating or len(rows) == len(creating))
        if expected is not None:
            require(expected == {key: pin(row) for key, row in rows.items()})
        payload = {
            "action": action,
            "primary": before.clinicians()[0].clinic_settings(),
            "current": [m.provider_client for m in before.clinicians()],
            "rows": [
                dict(rows[m.desktop], clinic_access=m.clinic_access)
                if m.clinic_access
                else rows[m.desktop]
                for m in members
                if m.desktop in rows
            ],
        }
        apply_clients(payload)
        return rows
    finally:
        os.close(fd)


def apply_clients(payload):
    response = subprocess.run(
        ["php", *clinic.php_options(), str(HERE / "registration.php")],
        cwd=clinic.LAB,
        env={"LAB": str(clinic.LAB), "PATH": os.environ["PATH"]},
        input=json.dumps(payload).encode(),
        capture_output=True,
        timeout=32,
        check=True,
    )
    require(response.stdout.strip() == b"VERIFIED")
