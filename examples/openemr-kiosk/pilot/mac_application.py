"""Install or restore the local Mac profile while the manager holds both assignments."""

import argparse
import fcntl
import json
import os
import re
import runpy
import shlex
import sys
import tempfile
from pathlib import Path

from pilot import clinic, deployment, mac_roster, workspace
from pilot import controller_move as move
from pilot import controller_snapshot as snapshot
from pilot.controller_move import require


def profiles(revision, digest, candidate):
    """Recover even when the previous command stopped between two file renames."""
    require(
        re.fullmatch("[0-9a-f]{24}", revision) and re.fullmatch("[0-9a-f]{64}", digest)
    )
    folder = move.BASE / ("before-roster-" + revision)
    move.private(folder)
    before = deployment.load(folder / "deployment.json")
    target = deployment.load(folder / "destination.json")
    original, reserved = mac_roster.application_names(before, target, candidate)
    saved = mac_roster.saved_files(folder, before, target, candidate, digest, original)
    files = mac_roster.artifacts(before, target, candidate, original.decode())
    preview = mac_roster.review_folder(move.BASE, before, candidate)
    move.private(preview)
    require({p.name for p in preview.iterdir()} == set(files))
    for key, expected in files.items():
        require(snapshot.read(preview / key, len(expected) + 1) == expected)
    require(mac_roster.HOSTS.read_bytes() == reserved)
    mac_roster.check_names(candidate)
    current = {
        key: snapshot.read(path, 8193) for key, path in mac_roster.local_files().items()
    }
    require(all(raw in (saved[key], files[key]) for key, raw in current.items()))
    return before, target, saved, {key: files[key] for key in saved}, current


def install(current, desired):
    """Changing the binding first makes a mixed profile fail closed on relaunch."""
    install_files(mac_roster.local_files(), current, desired)


def install_files(paths, current, desired):
    require(
        set(current)
        == set(desired)
        == set(paths)
        == {"destination.json", "controller-local.json", "deployment.json"}
    )
    require(
        all(snapshot.read(path, 8193) == current[name] for name, path in paths.items())
    )
    for name in ("destination.json", "controller-local.json", "deployment.json"):
        path = paths[name]
        require(snapshot.read(path, 8193) == current[name])
        if desired[name] == current[name]:
            continue
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            staged = Path(folder) / name
            snapshot.write(staged, desired[name])
            require(
                snapshot.read(staged, 8193) == desired[name]
                and snapshot.read(path, 8193) == current[name]
            )
            staged.replace(path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    require(
        all(snapshot.read(path, 8193) == desired[key] for key, path in paths.items())
    )


def verify_copy(paths, site, target):
    from dataclasses import replace

    local = replace(target, additional_desktops=site.additional_desktops)
    require(
        deployment.load(paths["deployment.json"]) == site
        and deployment.load(paths["destination.json"]) == local
        and workspace.local_binding(site, paths["controller-local.json"]) == local
    )


def rehearse_files(before, target, after):
    """Exercise both recovery directions for every partial Mac binding on private copies."""
    agent = move.agent_tools()
    require(agent["bundle"](agent["ROOT"]) == agent["bundle"](agent["HERE"]))
    original, reserved = mac_roster.reviewed_names(before, target, after)
    inputs = mac_roster.local_files()
    verify_copy(inputs, before, target)
    old = {name: snapshot.read(path, 8193) for name, path in inputs.items()}
    preview = mac_roster.artifacts(before, target, after, original.decode())
    require(
        preview["hosts.preview"] == reserved
        and mac_roster.HOSTS.read_bytes() == original
    )
    new = {name: preview[name] for name in inputs}
    require(all(new[k] != old[k] for k in old))
    runs = 0
    with tempfile.TemporaryDirectory(dir=move.BASE) as tmp:
        for mask in range(1 << len(inputs)):
            for desired, site in ((new, after), (old, before)):
                folder = Path(tmp) / str(runs)
                folder.mkdir(mode=0o700)
                paths = {name: folder / name for name in inputs}
                current = {
                    name: (new if mask & (1 << index) else old)[name]
                    for index, name in enumerate(inputs)
                }
                for name, path in paths.items():
                    snapshot.write(path, current[name])
                install_files(paths, current, desired)
                verify_copy(paths, site, target)
                runs += 1
    require(
        mac_roster.HOSTS.read_bytes() == original
        and all(snapshot.read(p, 8193) == old[k] for k, p in inputs.items())
    )
    return runs


# This is read-only. The existing manager release command, run separately,
# owns the final access decision and removal of the hold.
HELD = """
import fcntl,grp,json,os,sys
from pilot import activation as a, deployment,employees,manager,roster
with open("/run/dod-install-employees.lock","a") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    request=json.load(sys.stdin,object_pairs_hook=deployment.unique)
    layout=a.Layout(manager.CONFIG,a.renewable.CONFIG,grp.getgrnam("dod-workspace").gr_gid)
    scopes=roster.private(layout.config/"oauth-client-profiles.json")
    transition=a.Transition(layout,employees.STAGING,request["revision"],employees.settings()[1],scopes)
    old,new,record=transition.pending()
    site=deployment.load(deployment.MANAGER,owner=0)
    a.require("removal" not in record and site.node==os.uname().nodename
        and site=={"candidate":new,"original":old}[request["outcome"]]
        and old.fingerprint()==request["before"] and new.fingerprint()==request["after"])
    records=transition.verify(site,record["previous" if site==old else "contents"])
    services=a.Services()
    services.loaded(records)
    services.drained(records)
    if "controller_review" in request:
        import hashlib
        pins=request["controller_review"]
        expected=hashlib.sha256(json.dumps([request["revision"],record["previous"],record["contents"],
            pins["plan"],pins["proxy"]]).encode()).hexdigest()
        a.require(expected==pins["review"])
    else:
        records.routes(request["report"])
    if site==new:
        records.eligible(employees.reader())
    a.require(transition.pending()==(old,new,record))
    if "controller_review" in request:
        (uid,)={d["google_id"] for d in records.access["bindings"].values()}
        print(hashlib.sha256((pins["review"]+":approval:"+uid).encode()).hexdigest())
    else:
        print(site.fingerprint())
"""


def routes(app):
    # The retained route checker imports its siblings as top-level modules.
    folder = move.ROOT / "pilot"
    sys.path.insert(0, str(folder))
    try:
        reader = runpy.run_path(str(folder / "check-employee-routes"))
        return json.loads(
            reader["controller_report"](app.cfg, app, "current"),
            object_pairs_hook=deployment.unique,
        )
    finally:
        sys.path.pop(0)


def held(app, before, after, revision, outcome, report):
    require(report["profile"] == app.cfg.fingerprint())
    verify_hold(app, before, after, revision, outcome, {"report": report})


def verify_hold(app, before, after, revision, outcome, check):
    require(set(check) in ({"report"}, {"controller_review"}))
    request = {
        **check,
        "revision": revision,
        "outcome": outcome,
        "before": before.fingerprint(),
        "after": after.fingerprint(),
    }
    cmd = "cd /opt/dod-workspace && " + shlex.join(
        ["sudo", "-n", "/usr/bin/python3", "-B", "-c", HELD]
    )
    reply = move.remote(
        (app.manager_ssh(), app.cfg.node),
        cmd,
        data=json.dumps(request).encode(),
        timeout=75,
    )
    if "controller_review" in check:
        require(re.fullmatch(rb"[a-f0-9]{64}", reply.strip()))
        return reply.strip().decode()
    require(reply.strip() == app.cfg.fingerprint().encode())
    return None


def local_app(site, target):
    # Use the verified local machine even if the Mac binding is half-installed.
    from dataclasses import replace

    local = replace(target, additional_desktops=site.additional_desktops)
    app = workspace.Workspace(local)
    app.cfg = site
    app.local = local
    require(
        app.controller_ssh()
        == workspace.local_ssh(target.controller, site.manager, target.ssh_user)
    )
    return app


def run(after, revision, digest, outcome, *, apply):
    before, target, saved, new, current = profiles(revision, digest, after)
    site, desired = {"candidate": (after, new), "original": (before, saved)}[outcome]
    agent = move.agent_tools()
    require(agent["bundle"](agent["ROOT"]) == agent["bundle"](agent["HERE"]))
    app = local_app(site, target)
    report = routes(app)
    held(app, before, after, revision, outcome, report)
    if not apply:
        print("Verified hold, routes, manager and local rollback files. No changes.")
        return
    require(profiles(revision, digest, after) == (before, target, saved, new, current))
    # The manager remains closed if any of the following steps fail.
    install(current, desired)
    require(
        deployment.load() == site
        and workspace.Workspace(site).local == app.local
        and deployment.load(move.BASE / "destination.json") == app.local
    )
    move.restart_agents()
    require(app.clinic_check() and workspace.status_view.healthy(app.health()))
    app.certificates()
    checks = app.routes()
    require(len(checks) == 1 + 4 * len(site.profiles()) and all(checks.values()))
    held(app, before, after, revision, outcome, routes(app))
    print(
        "Verified Mac agents and",
        len(checks),
        "signed-out checks. Sign-ins remain paused.",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--route-review", required=True)
    parser.add_argument("--outcome", choices=("original", "candidate"), required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    move.private(move.BASE)
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fd = os.open(clinic.LAB, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(
                deployment.load(args.candidate),
                args.revision,
                args.route_review,
                args.outcome,
                apply=args.apply,
            )
        finally:
            os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - never display remote or credential data
        sys.exit(
            "Mac switch unconfirmed. Verify the original files, local names, manager hold, controller routes and agent status before retrying."
        )
