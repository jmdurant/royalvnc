"""Stage a trusted pair for one added Mac desktop without moving the DNS token."""

import argparse
import copy
import fcntl
import hashlib
import json
import os
import re
import shlex
from pathlib import Path

from pilot import controller_move as move
from pilot import deployment, mac_roster, workspace
from pilot.controller_move import require


def next_name(site, after):
    previous = site.profiles()
    require(after.profiles()[:-1] == previous)
    name = after.profiles()[-1].host("desktop")
    require(
        after.plan()["dns"] == [*site.plan()["dns"], name]
        and name not in site.plan()["dns"]
    )
    return name


def record(site, after, name):
    return hashlib.sha256(
        json.dumps(
            [site.fingerprint(), after.fingerprint(), name], sort_keys=True
        ).encode()
    ).hexdigest()


def run(app, after, approval):
    site = app.cfg
    require(app.local is not None and site.controller_transport == "tailscale")
    name = next_name(site, after)
    pin = record(site, after, name)
    require(approval is None or approval == pin)
    missing = mac_roster.review(app, after)
    if not missing:
        print("All desktop certificates verified. No issuer connection needed.")
        return
    require(missing == [name])
    origin = copy.copy(app)
    origin.local = None
    issuer = origin.controller_ssh()
    dest = app.controller_ssh()
    require(issuer != dest)
    source = Path(__file__).with_name("issue_desktop.py").read_bytes()

    # The stopped issuer keeps the original single-desktop configuration.
    # Only the Mac receives roster additions. Verify both exact profiles
    # independently, even after adding a second or third hostname.
    issuer_profile = site.profiles()[0].fingerprint()

    def command(action):
        return "cd ~/dod-private-edge && " + shlex.join(
            ["python3", "-B", "-", issuer_profile, name, action]
        )

    state = move.remote(issuer, command("check"), data=source, timeout=75).strip()
    require(state in (b"ready", b"retained"))
    if approval is None:
        print("Pending desktop", name)
        print("Issuer", state.decode())
        print("Review digest", pin)
        return
    data = move.remote(issuer, command("issue"), data=source, timeout=325)
    require(
        len(data) < 393216
        and set(json.loads(data, object_pairs_hook=deployment.unique))
        == {"key", "crt", "json"}
    )
    require(mac_roster.review(app, after) == [name] and app.controller_ssh() == dest)
    loader = f"""import sys
scope={{"__name__":"certificate_receiver"}}
exec(compile(sys.stdin.buffer.read({len(source)}),"issue_desktop.py","exec"),scope)
scope["install"](sys.argv[1],sys.argv[2],sys.stdin.buffer.read(393216))
"""
    shell = "cd ~/dod-private-edge && " + shlex.join(
        ["python3", "-B", "-c", loader, site.fingerprint(), name]
    )
    require(move.remote(dest, shell, data=source + data) == b"verified\n")
    del data
    require(not mac_roster.review(app, after, save=True))
    print(
        "Verified pending certificate and saved private preview. Active routes unchanged."
    )


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--candidate", type=Path, required=True)
    options.add_argument("--apply", metavar="REVIEW")
    args = options.parse_args()
    if args.apply is not None and not re.fullmatch("[a-f0-9]{64}", args.apply):
        options.error("Use the preview digest for the selected site and candidate")
    os.umask(0o077)
    move.private(move.BASE)
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(
            workspace.Workspace(deployment.load()),
            deployment.load(args.candidate),
            args.apply,
        )


if __name__ == "__main__":
    main()
