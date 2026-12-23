"""Boot a transferred controller snapshot inside a separate, offline Lima VM."""

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
from pathlib import Path

from pilot import controller_move as move
from pilot import controller_snapshot as snapshot
from pilot.controller_move import require


# Run within the pinned operator VM. Scratch space is RAM only and contains
# only the input databases and server config. No host volumes or network.
def script():
    base = move.ROOT / "netbird"
    drill = (base / "restore_trial.py").read_text()
    return (
        (base / "rotate_store.py").read_text()
        + "\n"
        + "\n".join(
            l
            for l in drill.splitlines()
            if not l.startswith("from rotate_store import")
        )
    )


def image():
    (value,) = re.findall(
        r"image: (netbirdio/netbird-server:0\.85\.2@sha256:[a-f0-9]{64})",
        (move.ROOT / "netbird/compose.yaml").read_text(),
    )
    return value


def staged_network(site, proposed):
    if proposed is None:
        if not site.additional_desktops:
            return None
        return published_network(site)
    require(
        site.assignment == "https"
        and not site.application
        and not site.clinic_access
        and proposed.profiles()[:-1] == site.profiles()
    )
    member = proposed.profiles()[-1]
    if site.additional_desktops:
        spec = published_network(site)
        require(
            "review_group" not in spec
            and member.clinic_access == move.deployment.CREDENTIALING
        )
        return dict(
            spec,
            peers=[*spec["peers"], member.peer_prefix + "-guests"],
            review_group=member.tester_group,
        )
    require(member.application and not member.provider_client)
    return {
        "peers": [
            site.peer_prefix + "-frontend",
            site.peer_prefix + "-broker",
            site.peer_prefix + "-guests",
            member.peer_prefix + "-guests",
        ],
        "hosts": [site.host("workspace"), site.host("desktop")],
        "domain": site.domain,
        "group": member.tester_group,
    }


def published_network(site):
    if len(site.profiles()) == 3:
        member = site.profiles()[-1]
        spec = staged_network(site.without([member.vmid]), site)
        return dict(spec, review_host=member.host("desktop"))
    (primary, application) = site.profiles()
    spec = staged_network(primary, site)
    return {
        **spec,
        "application": application.host("desktop"),
        "primary_group": primary.tester_group,
    }


def access_inputs(site, proposed, archive):
    """Only ship the operator code from this checkout, never from the archive."""
    require(proposed is not None)
    modules = {"deployment": move.ROOT / "pilot/deployment.py"}
    for name in (
        "pilot",
        "proxy_check",
        "proxy_source",
        "retained_proxy",
        "enrollment_login",
        "enroll",
        "application_route",
        "application_access",
        "access_trial",
    ):
        modules[name] = move.ROOT / "netbird" / (name + ".py")
    return {
        "modules": {name: path.read_text() for name, path in modules.items()},
        "site": site.settings(),
        "proposed": proposed.settings(),
        "published": published_network(proposed),
        "owner": json.load(
            archive.extractfile(move.CONTROL + "/private/owner.json"),
            object_pairs_hook=move.deployment.unique,
        ),
    }


def run(site, target, candidate, folder, *, proposed=None, rehearse_access=False):
    require(
        candidate.controller_transport == "lima"
        and candidate.controller != target.controller
        and candidate.manager == site.manager
        and candidate.zone == "example.invalid"
        and not candidate.additional_desktops
        and not candidate.platform_ip
    )
    move.workspace.require_lab_machine(site, candidate.controller)
    staged = staged_network(site, proposed)
    require(not rehearse_access or (proposed is not None and staged is not None))
    snapshot.verify(folder, site)
    payload = snapshot.read(folder / "credentials.tar", 4 * 1024**2)
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as tape:
        cfg = tape.extractfile(move.CONTROL + "/private/config.yaml").read()
        access = access_inputs(site, proposed, tape) if rehearse_access else None
    raw = snapshot.read(folder / "database.tar", 256 * 1024**2)
    cfg = json.dumps([json.loads(cfg), staged, access]).encode()
    payload = cfg + raw
    args = (image(), len(cfg), hashlib.sha256(payload).hexdigest())
    app = move.workspace.Workspace(candidate)
    app.ensure_controller()
    result = move.remote(
        app.controller_ssh(),
        shlex.join(["python3", "-IB", "-c", script() + "\ntrial(*" + repr(args) + ")"]),
        data=payload,
        timeout=180,
    )
    report = json.loads(result)
    require(
        report["boots"] == (5 if rehearse_access else 3)
        and report["fields"] >= 2
        and report["access"] is rehearse_access
    )
    if rehearse_access:
        # The offline reviewer adds an encrypted name and address as well as a service.
        review = "review_group" in staged
        require(report["published_fields"] == report["fields"] + (3 if review else 1))
        print(
            "PASS isolated reviewer approval, grant, withdrawal and block. Replacement keys for"
            if review
            else "PASS isolated application grant, replacement keys for",
            report["published_fields"],
            "fields. Cold restore and original access verified.",
        )
    print(
        "PASS isolated restore, three new keys and rollback. Verified",
        report["fields"],
        "encrypted fields and",
        report["boots"],
        "signed-out discovery responses. Scratch data removed.",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument(
        "--staged-application",
        type=Path,
        help="Proposed site with one more enrolled application or credentialing peer and no assigned service",
    )
    parser.add_argument(
        "--rehearse-access",
        action="store_true",
        help="Exercise the application grant and withdrawal on a fresh offline copy only",
    )
    args = parser.parse_args()
    if args.rehearse_access and not args.staged_application:
        parser.error("--rehearse-access requires --staged-application")
    os.umask(0o077)
    site, target = move.pair(allow_application=True)
    require(re.fullmatch(snapshot.NAME, args.snapshot))
    parent = move.BASE / "snapshots"
    move.private(parent)
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        proposed = (
            move.deployment.load(args.staged_application)
            if args.staged_application
            else None
        )
        run(
            site,
            target,
            move.deployment.load(args.candidate),
            parent / args.snapshot,
            proposed=proposed,
            rehearse_access=args.rehearse_access,
        )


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
    ) as exc:
        reason = re.search(r"step=[a-z0-9_-]{1,35}", str(exc))
        sys.exit(
            "Recovery drill stopped. Check the isolated candidate VM. "
            + (reason[0] if reason else type(exc).__name__)
        )
