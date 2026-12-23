"""Compare an additional desktop with the installed roster and NetBird routes."""

import argparse
import fcntl
import hashlib
import inspect
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
from pathlib import Path

from pilot import controller_move as move
from pilot import deployment, mac_roster, proxy_certificate, workspace
from pilot.controller_move import require


def control(app, after, nonce, *, reviewer=None):
    root = move.ROOT / "netbird"
    sources = bytearray()
    script = "import sys,types,json\n"
    for name in ("enroll", "enrollment_login", "application_route"):
        source = (root / (name + ".py")).read_bytes()
        sources.extend(source)
        script += f"""mod=types.ModuleType('{name}')
sys.modules[mod.__name__]=mod
exec(compile(sys.stdin.buffer.read({len(source)}),'{name}.py','exec'),mod.__dict__)
"""
    script += "mod.inspect(json.load(sys.stdin.buffer))"
    request = {
        "current": app.cfg.fingerprint(),
        "after": after.fingerprint(),
        "candidate": after.settings(),
        "nonce": nonce,
    }
    if reviewer is not None:
        request["reviewer"] = {
            key: reviewer[key] for key in ("address", "subject", "state")
        }
    result = move.remote(
        app.controller_ssh(),
        "cd ~/dod-netbird-pilot && " + shlex.join(["python3", "-B", "-c", script]),
        data=bytes(sources) + json.dumps(request).encode(),
        timeout=65,
    )
    require(len(result) <= 8192)
    data = json.loads(result, object_pairs_hook=deployment.unique)
    require(
        set(data)
        == {"active", "tester", "application_peer", "frontend", "service_plan"}
        and all(
            re.fullmatch("[a-f0-9]{64}", data[k]) for k in ("tester", "service_plan")
        )
    )
    return data


def peer_match(before, after, claim, nonce):
    """Keep Directory subjects and email addresses on their original hosts."""
    from maintenance.identity import asset

    member = after.site.profiles()[-1]
    (primary,) = before.desks.values()
    (desk,) = [d for d in after.desks.values() if d.vmid == member.vmid]
    uid = before.access["bindings"][asset(primary)]["google_id"]
    peer = member.peer_prefix + "-guests"
    require(
        after.site.profiles()[:-1] == before.site.profiles()
        and member.application
        and desk.email == primary.email
        and desk.proxy == primary.proxy == claim["frontend"]
        and desk.peer == claim["application_peer"]
        and desk.peer != primary.peer
        and desk.matches(uid)
        and after.access["bindings"][asset(desk)]["google_id"] == uid
        and asset(desk) not in after.clinic["bindings"]
        and claim["tester"]
        == hashlib.sha256(
            f"{nonce}:application-review:{peer}:{uid}".encode()
        ).hexdigest()
    )
    return desk


def reviewer_match(before, after, claim, nonce, reviewer):
    """Compare the staged identity and disabled clinic registration on the manager."""
    from maintenance.identity import asset
    from pilot import deployment

    member = after.site.profiles()[-1]
    require(
        len(before.desks) == 2
        and len(after.desks) == 3
        and before.site.profiles()[1].application
        and after.site.profiles()[:-1] == before.site.profiles()
        and member.clinic_access == deployment.CREDENTIALING
        and reviewer["state"] in ("absent", "pending-approval", "unassigned")
        and after.client_pins(before.site) == {member.desktop: reviewer["registration"]}
    )
    (desk,) = [d for d in after.desks.values() if d.vmid == member.vmid]
    (clinician,) = {
        before.access["bindings"][asset(d)]["google_id"] for d in before.desks.values()
    }
    employee = after.access["bindings"][asset(desk)]["google_id"]
    peer = member.peer_prefix + "-guests"
    require(
        employee != clinician
        and all(
            desk.email.casefold() != d.email.casefold()
            and desk.peer != d.peer
            and desk.proxy == d.proxy
            for d in before.desks.values()
        )
        and desk.proxy == claim["frontend"]
        and desk.peer == claim["application_peer"]
        and hashlib.sha256(desk.email.casefold().encode()).hexdigest()
        == reviewer["address"]
        and hashlib.sha256(employee.encode()).hexdigest() == reviewer["subject"]
        and claim["tester"]
        == hashlib.sha256(
            f"{nonce}:application-review:{peer}:{clinician}".encode()
        ).hexdigest()
    )
    return desk


def manager_review(request):
    import grp
    import io

    from pilot import (
        activation,
        deployment,
        employees,
        manager,
        roster,
        secondary_network,
    )

    site = deployment.load(deployment.MANAGER, owner=0)
    require(
        site.fingerprint() == request["current"] and site.node == os.uname().nodename
    )
    layout = activation.Layout(
        manager.CONFIG,
        activation.renewable.CONFIG,
        grp.getgrnam("dod-workspace").gr_gid,
    )
    claim = request["claim"]
    active = manager.controller_report(io.BytesIO(json.dumps(claim["active"]).encode()))
    change = activation.Transition(
        layout,
        employees.STAGING,
        request["revision"],
        employees.settings()[1],
        roster.private(layout.config / "oauth-client-profiles.json"),
    )
    before, _, after, _ = change.prepare(site)
    require(after.site.fingerprint() == request["after"])
    services = activation.Services()
    services.confirm(before, active)
    services.drained(after)
    after.eligible(employees.reader())
    reviewer = request.get("reviewer")
    if reviewer is None:
        desk = peer_match(before, after, claim, request["nonce"])
    else:
        desk = reviewer_match(before, after, claim, request["nonce"], reviewer)
    member = after.site.profiles()[-1]
    require(manager.application_certificate(member, desk))
    net = secondary_network.load(str(member.vmid))
    require(net.member == member and net.staged)
    secondary_network.check_services(net)
    secondary_network.check_link(net, stopped=True)
    secondary_network.check_listeners(net)
    return hashlib.sha256(
        json.dumps(
            [
                request["revision"],
                before.fingerprint(),
                after.fingerprint(),
                claim["service_plan"],
                request["proxy"],
                *([reviewer["state"]] if reviewer is not None else []),
            ]
        ).encode()
    ).hexdigest()


def review(app, after, revision):
    site = app.cfg
    require(
        app.local
        and not site.additional_desktops
        and re.fullmatch("[0-9a-f]{24}", revision)
        and after.profiles()[:-1] == site.profiles()
        and after.profiles()[-1].application
    )
    return inspect_routes(app, after, revision)


def inspect_routes(app, after, revision, *, reviewer=None):
    site = app.cfg
    require(app.local and re.fullmatch("[0-9a-f]{24}", revision))
    require(not mac_roster.review(app, after))
    proxy = proxy_certificate.inspect(app, after)
    require(proxy["ready"])
    nonce = secrets.token_hex(16)
    claim = control(app, after, nonce, reviewer=reviewer)
    script = "import sys,hashlib,json,fcntl,os\n"
    for fn in (require, peer_match, reviewer_match, manager_review):
        script += inspect.getsource(fn) + "\n"
    script += """
with open("/run/dod-install-employees.lock","a") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    print(manager_review(json.load(sys.stdin.buffer)))
"""
    data = {
        "current": site.fingerprint(),
        "after": after.fingerprint(),
        "revision": revision,
        "nonce": nonce,
        "claim": claim,
        "proxy": proxy["review"],
    }
    if reviewer is not None:
        data["reviewer"] = reviewer
    result = (
        move.remote(
            (app.manager_ssh(), site.node),
            "cd /opt/dod-workspace && "
            + shlex.join(["sudo", "-n", "/usr/bin/python3", "-B", "-c", script]),
            data=json.dumps(data).encode(),
            timeout=90,
        )
        .decode()
        .strip()
    )
    require(
        re.fullmatch("[a-f0-9]{64}", result)
        and deployment.load() == site
        and workspace.local_binding(site, move.BINDING) == app.local
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    move.private(move.BASE)
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        candidate = deployment.load(args.candidate)
        result = review(
            workspace.Workspace(deployment.load()), candidate, args.revision
        )
        require(candidate == deployment.load(args.candidate))
    print(
        "PASS current Google tester matches the reviewed owner, private relay and offline application peer."
    )
    print(
        "Planned one additional group, membership and service. No changes to access or routing."
    )
    print("Review digest", result)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        sys.exit(
            "Route review failed. Check the current tester, inactive roster, controller peers, services and network."
        )
