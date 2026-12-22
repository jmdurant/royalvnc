"""Run a guarded maintenance operation against the enrolled controller on this Mac."""

import argparse
import fcntl
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
from pathlib import Path

from pilot import controller_move as move
from pilot import controller_restore, controller_snapshot
from pilot.controller_move import require

HOLD = r"""
from pathlib import Path
from maintenance.identity import asset
from pilot import deployment,manager
import time,os,sys,json
params=json.load(sys.stdin)
site=deployment.load(deployment.MANAGER,owner=0)
if site.fingerprint()!=params['profile'] or site.additional_desktops:
    sys.exit(1)
provider,desk=manager.target(site)
key=asset(desk)
file=manager.CONFIG/'maintenance'/key
ticket=params['ticket']
if params['release']:
    if file.is_symlink() or file.read_text()!=ticket:
        sys.exit(1)
    file.unlink()
else:
    with file.open('x') as out:
        out.write(ticket)
    try:
        if (provider.api.request("GET",desk.path+"/status/current")["status"]!=params['vm']
            or time.time()-manager.RUNTIME.stat().st_mtime<=310
            or any(manager.RUNTIME.glob('*.signin'))):
            sys.exit(1)
    except BaseException:
        if file.read_text()==ticket:
            file.unlink()
        raise
"""


def hold(app, ticket, *, release=False, vm="stopped"):
    data = {
        "ticket": ticket,
        "profile": app.cfg.fingerprint(),
        "release": release,
        "vm": vm,
    }
    move.remote(
        (app.manager_ssh(), app.cfg.node),
        "cd /opt/dod-workspace\n"
        + shlex.join(["sudo", "-n", "python3", "-B", "-c", HOLD]),
        data=json.dumps(data).encode(),
    )


def settings(site):
    return {
        "profile": site.fingerprint(),
        "issuer": site.origin("login") + "/oauth2",
        "proxy": move.inventory(site)[1],
        "reader": move.inventory(site)[2],
        "image": controller_restore.image(),
    }


def server(dest, site, call):
    folder = move.ROOT / "netbird"
    modules = [
        (folder / n).read_text()
        for n in ("rotate_store.py", "controller_maintenance.py")
    ]
    code = "\n".join(
        line
        for src in modules
        for line in src.splitlines()
        if not line.startswith("from rotate_store import")
    )
    command = "cd ~/dod-netbird-pilot\n" + shlex.join(
        [
            "sudo",
            "-n",
            "python3",
            "-IB",
            "-c",
            code + "\nparams=" + repr(settings(site)) + "\n" + call,
        ]
    )
    return move.remote(dest, command, timeout=310).decode().strip()


def await_recovery(app):
    for _ in range(40):
        try:
            app.sync_proxy()
            if move.workspace.status_view.healthy(app.health()) and all(
                app.routes().values()
            ):
                return
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        time.sleep(2)
    raise TimeoutError("Verify the controller services and maintenance marker")


def keys(site, target, apply, candidate=None, snapshot=None):
    app = move.workspace.Workspace(site)
    require(app.local == target)
    dest = app.controller_ssh()
    if apply:
        require(candidate is not None and snapshot is not None)
        controller_restore.run(site, target, candidate, snapshot)
        require(
            move.copied_inputs(move.snapshot(dest, site))
            == move.copied_inputs(
                controller_snapshot.read(snapshot / "credentials.tar", 4 * 1024**2)
            )
        )
    move.verify(site, target, dest, google=True)
    move.idle(site)
    print(server(dest, site, "key_change(params,False)"), flush=True)
    if not apply:
        return
    ticket = secrets.token_hex(16)
    marker = move.BASE / "key-maintenance.json"
    with marker.open("x") as out:
        json.dump({"ticket": ticket, "profile": site.fingerprint()}, out)
        out.flush()
        os.fsync(out.fileno())
    hold(app, ticket)
    try:
        move.idle(site)
        print(
            "Idle. Rotating the three keys on the assigned Mac controller.", flush=True
        )
        print(server(dest, site, "key_change(params,True)"), flush=True)
        await_recovery(app)
        move.verify(site, target, dest, google=True)
    except BaseException:
        # A lost SSH reply cannot establish which configuration is active.
        # Keep the desk closed until the installed services can be verified.
        if move.status(dest, site) != [["running", "unless-stopped"]] * 6:
            raise
        await_recovery(app)
        move.verify(site, target, dest, google=True)
        hold(app, ticket, release=True)
        marker.unlink()
        raise
    hold(app, ticket, release=True)
    marker.unlink()
    print("PASS live services verified, maintenance released")


def peer_action(app, record, action):
    source = (move.ROOT / "pilot/controller_pins.py").read_text()
    code = source + "\nmanager_host(json.load(sys.stdin)," + repr(source) + ")"
    move.remote(
        (app.manager_ssh(), app.cfg.node),
        "cd /opt/dod-workspace\n"
        + shlex.join(["sudo", "-n", "python3", "-B", "-c", code]),
        data=json.dumps(dict(record, action=action)).encode(),
        timeout=170,
    )


def running_check(app):
    from pilot import controller_check, observe

    observe.drained(app.cfg)
    require(
        move.workspace.status_view.healthy(app.health())
        and app.health()["vm"] == "running"
    )
    require(controller_check.check(app)[1] == 0 and all(app.routes().values()))
    for command in (["check-session", "--idle-check"], ["renew-peers", "check"]):
        subprocess.run(
            [sys.executable, "-B", str(move.ROOT / "pilot" / command[0]), *command[1:]],
            check=True,
            timeout=90,
        )
    move.verify_login(app.cfg, app.controller_ssh(), google=True)


def served(app, pem):
    from hashlib import sha256

    response = json.loads(
        move.remote(
            app.controller_ssh(),
            "cd ~/dod-netbird-pilot\n"
            + shlex.join(
                [
                    "python3",
                    "-B",
                    "-c",
                    move.workspace.CONTROL_TLS,
                    app.cfg.fingerprint(),
                ]
            ),
        )
    )
    require(response["pin"] == sha256(pem.encode()).hexdigest())


def switch_trust(app, record, forward):
    ticket = record["ticket"]
    require(re.fullmatch("[a-f0-9]{32}", ticket))
    dest = app.controller_ssh()
    peer_action(app, record, "overlap")
    print(
        "Installed overlapping public trust on broker, frontend and desktop.",
        flush=True,
    )
    server(dest, app.cfg, f"activate_trust(params,{ticket!r},{forward!r})")
    side = "new" if forward else "old"
    served(app, record[side])
    print("Verified served controller identity and gateway trust.", flush=True)
    peer_action(app, record, side)
    await_recovery(app)
    from pilot import controller_check

    require(controller_check.check(app)[1] == 0)
    move.verify_login(app.cfg, dest, google=True)


def trust(site, target, apply, days):
    app = move.workspace.Workspace(site)
    require(app.local == target and 90 <= days <= 365)
    running_check(app)
    if not apply:
        print("PASS complete assigned peer and trust preflight")
        return
    ticket = secrets.token_hex(16)
    marker = move.BASE / "trust-maintenance.json"
    require(
        not os.path.lexists(marker)
        and not os.path.lexists(move.BASE / "key-maintenance.json")
    )
    hold(app, ticket, vm="running")
    record = {"profile": site.fingerprint(), "ticket": ticket}
    try:
        with marker.open("x") as file:
            pins = json.loads(
                server(
                    app.controller_ssh(),
                    site,
                    f"stage_certificate(params,{ticket!r},{days!r})",
                )
            )
            require(set(pins) == {"old", "new"})
            served(app, pins["old"])
            record.update(pins)
            json.dump(record, file)
            file.flush()
            os.fsync(file.fileno())
        peer_action(app, record, "hold")
    except BaseException:
        # A lost reply from the guest is ambiguous. Preserve a complete journal if staged.
        if "new" not in record:
            hold(app, ticket, release=True)
            marker.unlink(missing_ok=True)
        raise
    try:
        switch_trust(app, record, True)
    except BaseException:
        print(
            "Cutover failed. Restoring original trust before releasing the desktop.",
            flush=True,
        )
        switch_trust(app, record, False)
        release_trust(app, marker, record)
        raise
    release_trust(app, marker, record)
    print("PASS restored employee access with replacement trust")
    running_check(app)


def release_trust(app, marker, record):
    peer_action(app, record, "release")
    hold(app, record["ticket"], release=True)
    marker.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("keys", "trust"))
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--snapshot")
    args = parser.parse_args()
    os.umask(0o077)
    site, target = move.pair()
    candidate = folder = None
    if args.apply and args.action == "keys":
        require(
            args.candidate
            and args.snapshot
            and re.fullmatch(controller_snapshot.NAME, args.snapshot)
        )
        candidate = move.deployment.load(args.candidate)
        parent = move.BASE / "snapshots"
        move.private(parent)
        folder = parent / args.snapshot
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "keys":
            keys(site, target, args.apply, candidate, folder)
        else:
            trust(site, target, args.apply, args.days)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        reason = re.search(r"step=[a-z0-9_-]{1,35}", str(exc))
        sys.exit(
            "Maintenance stopped. Inspect the service and assignment before retrying. "
            + (reason[0] if reason else type(exc).__name__)
        )
