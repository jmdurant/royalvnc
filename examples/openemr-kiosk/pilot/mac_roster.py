"""Review Mac gateway changes before an enrolled roster is paused."""

import argparse
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from netbird import mac_gateway
from pilot import controller_move as move
from pilot import controller_snapshot as snapshot
from pilot import deployment, workspace
from pilot.controller_move import require

HOSTS = Path("/private/etc/hosts")


def prepare(before, target, after, text):
    """Build the next binding from the verified operator, never from an input address."""
    current = before.profiles()
    future = after.profiles()
    require(
        before.controller_transport == "tailscale"
        and before.https_port >= 1024
        and not before.platform_ip
        and not before.application
        and target.controller_transport == "lima"
        and target.controller != before.controller
        and replace(
            before,
            controller_transport="lima",
            controller=target.controller,
            ssh_user=target.ssh_user,
        )
        == target
    )
    workspace.operator_template(b"", target.ssh_user)
    if len(future) > len(current):
        require(future[: len(current)] == current)
    else:
        before.removed(after)
    previous = move.edit_hosts(text, before, False)
    require(
        previous != text and move.edit_hosts(previous, before, True) == text,
        "Expected one exact installed Mac hosts block",
    )
    updated = move.edit_hosts(previous, after, True)
    require(move.edit_hosts(updated, after, False) == previous)
    local = replace(target, additional_desktops=after.additional_desktops)
    return local, updated


def artifacts(before, target, after, text):
    local, hosts = prepare(before, target, after, text)

    def encode(data):
        return (json.dumps(data, indent=2) + "\n").encode()

    files = {
        "deployment.json": encode(after.settings()),
        "destination.json": encode(local.settings()),
        "controller-local.json": encode(move.binding(after, local)),
        "hosts.preview": hosts.encode(),
        "Caddyfile.local": mac_gateway.caddy(
            (move.ROOT / "pilot/Caddyfile").read_text(), after
        ).encode(),
    }
    for name, limit in (
        ("deployment.json", 8192),
        ("destination.json", 8192),
        ("controller-local.json", 2048),
    ):
        require(len(files[name]) <= limit)
    return files


def export(parent, before, target, after, files):
    """No overwrite, no publication to the installed paths, no employee credentials."""
    move.private(parent)
    dest = parent / (
        "review-" + before.fingerprint()[:16] + "-" + after.fingerprint()[:16]
    )
    with tempfile.TemporaryDirectory(dir=parent) as temp:
        folder = Path(temp) / "review"
        folder.mkdir(mode=0o700)
        for name, raw in files.items():
            snapshot.write(folder / name, raw)
        require(deployment.load(folder / "deployment.json") == after)
        local = deployment.load(folder / "destination.json")
        require(
            workspace.local_binding(after, folder / "controller-local.json") == local
            and local == replace(target, additional_desktops=after.additional_desktops)
        )
        if os.path.lexists(dest):
            move.private(dest)
            require({p.name for p in dest.iterdir()} == set(files))
            for name, raw in files.items():
                require(
                    snapshot.read(dest / name, len(raw) + 1) == raw,
                    "Review has changed",
                )
        else:
            folder.rename(dest)
    return dest


# Inspect only the public certificate inventory and key matches through the
# pinned operator. Never return DNS credentials, certificate bodies or key data.
CHECK = r"""
import json,sys,ssl,subprocess
from pathlib import Path
import deployment,mac_gateway
before=deployment.load(Path("deployment.json"))
after=deployment.parse(json.load(sys.stdin))
edge=Path.home()/"dod-private-edge"
if (before.fingerprint()!=sys.argv[1] or deployment.load(edge/"deployment.json")!=before
    or (edge/"Caddyfile.local").read_text()!=mac_gateway.caddy((edge/"Caddyfile").read_text(),before)):
    sys.exit(1)
private=edge/"private"
names=before.plan()["dns"]
for i,host in enumerate(names):
    for ext in ("key","crt"):
        (src,)=(private/"data/caddy/certificates").glob("*/"+host+"/"+host+"."+ext)
        if mac_gateway.private_file(src)!=mac_gateway.private_file(private/"site"/f"{i}.{ext}"):
            sys.exit(1)
results=[]
for name in after.plan()["dns"]:
    folders=list((private/"data/caddy/certificates").glob("*/"+name))
    if not folders and name not in names:
        results.append("missing")
        continue
    (folder,)=folders
    crt,key=(folder/(name+"."+ext) for ext in ("crt","key"))
    mac_gateway.private_file(crt)
    mac_gateway.private_file(key)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(crt,key,password=b"")
    subprocess.check_output(["openssl","verify","-purpose","sslserver","-verify_hostname",name,
                             "-untrusted",crt,crt],timeout=5)
    subprocess.check_output(["openssl","x509","-noout","-in",crt,"-checkend","604800"],timeout=5)
    results.append("verified")
print(json.dumps(results))
"""


def inspect(app, after):
    require(app.local is not None)
    command = "cd ~/dod-netbird-pilot\n" + shlex.join(
        ["python3", "-B", "-c", CHECK, app.cfg.fingerprint()]
    )
    report = json.loads(
        move.remote(
            app.controller_ssh(),
            command,
            data=json.dumps(after.settings()).encode(),
            timeout=40,
        )
    )
    names = after.plan()["dns"]
    require(
        type(report) is list
        and len(report) == len(names)
        and all(v in ("missing", "verified") for v in report)
        and all(
            v == "verified"
            for name, v in zip(names, report)
            if name in app.cfg.plan()["dns"]
        )
    )
    return [name for name, status in zip(names, report) if status == "missing"]


def review(app, after, *, save=False):
    site, target = app.cfg, app.local
    move.private(move.BASE)
    require(
        site == deployment.load()
        and target is not None
        and workspace.local_binding(site, move.BINDING) == target
        and deployment.load(move.BASE / "destination.json") == target
    )
    require(
        HOSTS.resolve() == HOSTS
        and HOSTS.stat().st_uid == 0
        and not HOSTS.stat().st_mode & 0o022
    )
    original = HOSTS.read_bytes()
    files = artifacts(site, target, after, original.decode())
    missing = inspect(app, after)
    require(
        original == HOSTS.read_bytes()
        and site == deployment.load()
        and workspace.local_binding(site, move.BINDING) == target
        and deployment.load(move.BASE / "destination.json") == target
    )
    if save:
        print("Private preview", export(move.BASE, site, target, after, files).name)
    print(
        "Mac review",
        len(site.profiles()),
        "to",
        len(after.profiles()),
        "desktops,",
        len(after.plan()["dns"]) - len(missing),
        "verified browser names,",
        len(missing),
        "missing. No settings changed.",
    )
    return missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--candidate", type=Path)
    choice.add_argument(
        "--lab", help="Existing manager application label, for review only"
    )
    parser.add_argument(
        "--save", action="store_true", help="Write a private offline preview"
    )
    args = parser.parse_args()
    os.umask(0o077)
    move.private(move.BASE)
    with (move.BASE / "migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        site = deployment.load()
        app = workspace.Workspace(site)
        require(app.local is not None)
        if args.lab is not None:
            from pilot import admin

            require(re.fullmatch(deployment.LABEL, args.lab) and not args.save)
            after = deployment.parse(admin.inventory(site, args.lab)["site"])
        else:
            after = deployment.load(args.candidate)
        missing = review(app, after, save=args.save)
        if missing:
            print("Certificate required for", ", ".join(missing))
            return 3
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        sys.exit(
            "Mac review failed. Check the deployment, local binding, hosts block and browser certificates."
        )
