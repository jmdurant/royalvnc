"""Manage the isolated lab's short-lived owner token on the controller itself."""

import contextlib
import datetime as dt
import fcntl
import http.client
import json
import os
import re
import secrets
import ssl
import subprocess
import sys
from pathlib import Path

if __package__:
    from . import pilot
else:
    import pilot

DAYS = 7
MARGIN = dt.timedelta(days=2)
NAME = "dod-controller-lab-"
VALID_NAME = r"(?:setup-token|dod-controller-lab-[0-9a-f]{16})"


def need(ok):
    if not ok:
        raise ValueError("Check the dedicated controller lab and owner token inventory")


def current_owner(user):
    need(
        user["role"] == "owner"
        and user["email"] == pilot.OWNER
        and user["is_current"] is True
        and user["is_blocked"] is False
        and user["pending_approval"] is False
        and user["is_service_user"] is False
        and re.fullmatch("[A-Za-z0-9_-]{1,128}", user["id"])
    )
    return user["id"]


def expiry(row, owner):
    need(
        row["created_by"] == owner
        and re.fullmatch("[a-z0-9]{1,80}", row["id"])
        and re.fullmatch(VALID_NAME, row["name"])
    )
    start = dt.datetime.fromisoformat(row["created_at"])
    end = dt.datetime.fromisoformat(row["expiration_date"])
    need(
        start.tzinfo
        and end.tzinfo
        and dt.timedelta(0) < end - start <= dt.timedelta(days=DAYS, seconds=2)
    )
    return end


def owner_reply(status, body):
    if status == 401:
        return None
    doc = json.loads(body, object_pairs_hook=pilot.deployment.unique)
    if status == 404:
        # v0.85.2 returns a structured missing-PAT error for revoked tokens.
        # A generic 404, a proxy error or an unexpected route proves nothing.
        need(
            set(doc) == {"code", "message"}
            and doc["code"] == 404
            and re.fullmatch(
                r"invalid token: pat: \S{1,256} not found",
                doc["message"],
                re.IGNORECASE,
            )
        )
        return None
    need(status == 200)
    return current_owner(doc)


def authenticated(token):
    """Use a candidate only on the lab's pinned localhost owner endpoint."""
    need(isinstance(token, str) and re.fullmatch("[A-Za-z0-9_-]{32,256}", token))
    context = ssl.create_default_context(cafile=str(pilot.PRIVATE / "tls.crt"))
    with contextlib.closing(
        http.client.HTTPSConnection(
            "localhost", pilot.profile().controller_port, timeout=10, context=context
        )
    ) as client:
        client.request(
            "GET", "/api/users/current", headers={"Authorization": "Token " + token}
        )
        with client.getresponse() as response:
            return owner_reply(response.status, response.read(65536))


def check_lab():
    cfg = pilot.profile()
    need(
        cfg.zone == "example.invalid"
        and cfg.domain == "local.example.invalid"
        and cfg.ssh_user == "dodcontrol"
        and cfg.peer_prefix == "local-test"
        and not getattr(cfg, "platform_ip", "")
        and not cfg.additional_desktops
        and pilot.configured_origin() == pilot.local_origin()
    )
    pilot.require_empty()
    need(pilot.verify() == [])
    return current_owner(pilot.api("/api/users/current"))


def write_private(file, data):
    with file.open("x") as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())


def publish(source, target):
    source.replace(target)
    fd = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def credentials(renew=False, *, rotate=False):
    owner = check_lab()
    path = "/api/users/" + owner + "/tokens"
    file = pilot.PRIVATE / "pat.json"
    next_file = pilot.PRIVATE / "pat.next"
    need(
        file.lstat().st_nlink == 1
        and not next_file.is_symlink()
        and not next_file.exists()
    )
    previous = pilot.check_private(file)
    need(set(previous) == {"token"} and authenticated(previous["token"]) == owner)
    (old,) = pilot.api(path)
    deadline = expiry(old, owner)
    now = dt.datetime.now(dt.UTC)
    need(deadline > now)
    due = deadline - now <= MARGIN
    report = {
        "expires": deadline.isoformat(timespec="seconds"),
        "renew_due": due,
        "changed": False,
    }
    if not rotate and (not renew or not due):
        return report

    # Keep the setup owner and the same authorization boundary. Never enable
    # setup issuance or discard an unidentified token on a partial operation.
    name = NAME + secrets.token_hex(8)
    result = pilot.api(path, "POST", {"name": name, "expires_in": DAYS})
    new = result["personal_access_token"]
    end = expiry(new, owner)
    need(
        new["name"] == name
        and new["id"] != old["id"]
        and now + dt.timedelta(days=DAYS, minutes=-1)
        < end
        <= now + dt.timedelta(days=DAYS, minutes=1)
    )
    active = {row["id"]: row["name"] for row in pilot.api(path)}
    need(active == {old["id"]: old["name"], new["id"]: name})
    value = result["plain_token"]
    try:
        need(value != previous["token"] and authenticated(value) == owner)
        write_private(next_file, {"token": value})
        need(
            pilot.check_private(file) == previous
            and pilot.check_private(next_file) == {"token": value}
        )
        publish(next_file, file)
        need(check_lab() == owner)
    except Exception:
        # Deletion has not begun. Restore the previous working file before
        # retiring only the exact candidate from this request.
        if pilot.check_private(file) == {"token": value}:
            write_private(next_file, previous)
            publish(next_file, file)
        need(
            pilot.check_private(file) == previous
            and authenticated(previous["token"]) == owner
        )
        pilot.api(path + "/" + new["id"], "DELETE")
        if next_file.is_file() and pilot.check_private(next_file) == {"token": value}:
            next_file.unlink()
        raise
    # A timeout after issuing DELETE is ambiguous. Never revert the installed
    # file here. Verify both the inventory and actual old-token rejection.
    pilot.api(path + "/" + old["id"], "DELETE")
    (remaining,) = pilot.api(path)
    need(remaining["id"] == new["id"] and expiry(remaining, owner) == end)
    need(authenticated(previous["token"]) is None and check_lab() == owner)
    return {
        "expires": end.isoformat(timespec="seconds"),
        "renew_due": False,
        "changed": True,
        "old_rejected": True,
    }


def main():
    os.umask(0o077)
    need(
        pilot.ROOT == Path.cwd() == Path.home() / "dod-controller-lab"
        and os.getuid() == 1000
        and not pilot.PRIVATE.is_symlink()
        and sys.argv[1:] in (["credentials"], ["renew-token"], ["rotate-token"])
    )
    with (pilot.PRIVATE / ".lab-maintenance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(
            json.dumps(
                credentials(
                    sys.argv[1] == "renew-token", rotate=sys.argv[1] == "rotate-token"
                )
            )
        )


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        TypeError,
        OSError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
        http.client.HTTPException,
    ) as exc:
        sys.exit(
            "Lab credential check failed ("
            + type(exc).__name__
            + "). Inspect the private recovery dashboard before retrying."
        )
