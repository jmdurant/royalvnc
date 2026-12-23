"""Snapshot a transferred controller using only its installed read-only route reader."""

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from pilot import controller_move as move
from pilot.controller_move import require


def read_volume(dest, site):
    return run_reader(
        dest, site, Path(__file__).with_name("snapshot_reader.py").read_bytes()
    )


def run_reader(dest, site, program):
    """Use the pinned read-only, networkless helper for operator-supplied code."""
    return move.remote(
        dest,
        f"""echo step=read-volume >&2
cd ~/dod-netbird-pilot
python3 -B -c 'import demo, pilot, proxy_source as source, subprocess, sys
profile = pilot.profile().fingerprint()
if profile != "{site.fingerprint()}":
    sys.exit(1)
reader = source.helper(pilot.check_private(pilot.PRIVATE/source.READER)["id"],demo.PYTHON,profile)
subprocess.run(["docker","exec","-i",reader,"/usr/local/bin/python","-IB","-"],check=True,timeout=30)'""",
        data=program,
        timeout=45,
    )


def write(path, data):
    with path.open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def read(path, limit):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077
        and 0 < info.st_size < limit
    )
    return path.read_bytes()


PARTS = ("credentials.tar", "code.tar", "database.tar")
NAME = r"[0-9]{8}T[0-9]{6}Z"


def check_assignment(site, registration, raw):
    """Check archived route ownership without using a stale peer heartbeat as a live grant."""
    from contextlib import ExitStack, closing

    from netbird import proxy_source

    with (
        tempfile.TemporaryDirectory(dir=move.BASE) as stage,
        tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tape,
        ExitStack() as stack,
    ):

        def database(name):
            path = Path(stage) / name
            write(path, tape.extractfile("./" + name).read())
            db = stack.enter_context(
                closing(
                    sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
                )
            )
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            return db

        connector = proxy_source.google_connector(database("idp.db"))
        db = database("store.db")
        ((account,),) = db.execute(
            "SELECT account_id FROM proxy_access_tokens WHERE id=? AND name=? AND revoked=0 AND expires_at IS NULL",
            (registration, site.peer_prefix + "-proxy"),
        ).fetchall()
        check_owners(db, site, account, connector)


def check_owners(db, site, account, connector):
    from netbird import proxy_source

    members = site.profiles()
    require(
        len(members) == 1
        or (
            len(members) == 2
            and not site.application
            and members[1].application
            and not members[1].provider_client
        )
    )
    require(
        db.execute("SELECT count(*) FROM services").fetchone() == (len(members) + 1,)
    )

    def group_for(host, name):
        ((group_id, auth),) = db.execute(
            """SELECT g.id,s.auth FROM groups g JOIN services s ON s.account_id=g.account_id
            WHERE g.account_id=? AND g.name=? AND s.domain=? AND s.proxy_cluster=?
              AND s.enabled=1 AND s.terminated=0""",
            (account, name, host, site.domain),
        ).fetchall()
        require(
            json.loads(auth, object_pairs_hook=move.deployment.unique)
            == {"bearer_auth": {"enabled": True, "distribution_groups": [group_id]}}
        )
        return group_id

    common = group_for(site.host("workspace"), "DOD users")
    desktops = {
        group_for(m.host("desktop"), m.tester_group): m.peer_prefix + "-guests"
        for m in members
    }
    require(len(desktops) == len(members))
    report = proxy_source.ownership(db, account, connector, common, desktops)
    require(all(report["owners"].values()))
    if len(members) == 2:
        # The approved application shares the primary tester. Two independent
        # employees with one grant apiece must never pass this recovery check.
        (tester,) = [
            row[0]
            for row in db.execute(
                "SELECT id,auto_groups FROM users WHERE account_id=?", (account,)
            )
            if set(json.loads(row[1])) == {common, *desktops}
        ]
        uid = proxy_source.google_subject(tester, connector)
        require(
            uid
            and all(
                report["owners"][peer]
                == hashlib.sha256(
                    f"{report['nonce']}:{peer}:{uid}".encode()
                ).hexdigest()
                for peer in desktops.values()
            )
        )


def verify(folder, site):
    move.private(folder)
    require({p.name for p in folder.iterdir()} == {*PARTS, "manifest.json"})
    record = json.loads(
        read(folder / "manifest.json", 4096), object_pairs_hook=move.deployment.unique
    )
    require(
        isinstance(record, dict)
        and isinstance(record.get("sha256"), dict)
        and record.keys() == {"profile", "created", "sha256"}
        and record["profile"] == site.fingerprint()
        and re.fullmatch(NAME, record["created"])
        and folder.name == record["created"]
        and set(record["sha256"]) == set(PARTS)
    )

    def checked(name):
        raw = read(folder / name, (256 if name == "database.tar" else 4) * 1024**2)
        require(hashlib.sha256(raw).hexdigest() == record["sha256"][name])
        return raw

    move.check_code(checked("code.tar"))
    with tarfile.open(
        fileobj=io.BytesIO(checked("credentials.tar")), mode="r:"
    ) as tape:
        move.validate(tape, site)
        registration = json.load(
            tape.extractfile(move.CONTROL + "/private/retained-proxy/credential.json")
        )["id"]
    raw = checked("database.tar")
    files = move.check_databases(raw)
    check_assignment(site, registration, raw)
    print(
        "PASS private files, profile, assignment, manifest and integrity of",
        sum(n.endswith(".db") for n in files),
        "databases",
    )


def save(parent, site, inputs):
    created = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    final = parent / created
    require(not os.path.lexists(final) and set(inputs) == set(PARTS))
    with tempfile.TemporaryDirectory(dir=parent) as stage:
        folder = Path(stage) / created
        folder.mkdir(mode=0o700)
        hashes = {}
        for name, data in inputs.items():
            write(folder / name, data)
            hashes[name] = hashlib.sha256(data).hexdigest()
        record = {"profile": site.fingerprint(), "created": created, "sha256": hashes}
        write(folder / "manifest.json", json.dumps(record).encode())
        verify(folder, site)
        folder.rename(final)
    return final


def capture(site, target):
    parent = move.BASE / "snapshots"
    parent.mkdir(mode=0o700, exist_ok=True)
    move.private(parent)
    require(shutil.disk_usage(parent).free > 2 * 1024**3)
    app = move.workspace.Workspace(site)
    require(app.local == target)
    dest = app.controller_ssh()
    move.verify(site, target, dest, google=False)
    code = move.code_tar()
    manifest = "".join(
        f"{value.hex()}  {name}\n" for name, value in move.copied_inputs(code).items()
    )
    # The renderer currently derives the active browser pairs from the
    # original certificate tree. Refuse a snapshot if those copies diverge.
    checks = []
    for i, host in enumerate(site.plan()["dns"]):
        require(re.fullmatch("[a-z0-9.-]+", host))
        for ext in ("crt", "key"):
            checks.append(
                f"cmp -s data/caddy/certificates/*/{host}/{host}.{ext} site/{i}.{ext}"
            )
    compare = (
        'cd "$HOME"\nsha256sum --check --status -\ncd dod-private-edge/private\n'
        + "\n".join(checks)
    )
    move.remote(dest, compare, data=manifest.encode())
    files = move.snapshot(dest, site)
    move.idle(site)
    raw = read_volume(dest, site)
    require(files == move.snapshot(dest, site))
    move.remote(dest, compare, data=manifest.encode())
    move.ready(site)
    move.idle(site)
    result = save(
        parent, site, {"credentials.tar": files, "code.tar": code, "database.tar": raw}
    )
    print("Controller snapshot saved", result.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--capture", action="store_true")
    group.add_argument("--verify", metavar="UTC_ID")
    args = parser.parse_args()
    os.umask(0o077)
    move.private(move.BASE)
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.capture:
            capture(*move.pair(allow_application=True))
        else:
            require(re.fullmatch(NAME, args.verify))
            parent = move.BASE / "snapshots"
            move.private(parent)
            verify(parent / args.verify, move.deployment.load())


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
        tarfile.TarError,
        sqlite3.Error,
    ) as exc:
        sys.exit(
            f"Controller snapshot failed ({type(exc).__name__}). Check the assigned site and private files."
        )
