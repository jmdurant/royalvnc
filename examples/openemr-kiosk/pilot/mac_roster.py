"""Review Mac gateway changes before an enrolled roster is paused."""

import argparse
import fcntl
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time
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


def supported_addition(before, after):
    if (
        after.profiles()[:-1] != before.profiles()
        or before.application
        or before.clinic_access
    ):
        return False
    member = after.profiles()[-1]
    if not before.additional_desktops:
        return bool(member.application)
    return (
        len(before.profiles()) == 2
        and bool(before.profiles()[1].application)
        and member.clinic_access == deployment.CREDENTIALING
    )


def planned_files(before, target, after, raw):
    """Accept only the installed block or that exact block with one extra application."""
    if supported_addition(before, after):
        backup = snapshot.read(move.BASE / "hosts.before", 65536)
        installed = move.edit_hosts(backup.decode(), before, True)
        files = artifacts(before, target, after, installed)
        require(raw in (installed.encode(), files["hosts.preview"]))
        return files
    return artifacts(before, target, after, raw.decode())


def check_names(site):
    for name in site.plan()["dns"]:
        replies = socket.getaddrinfo(name, site.https_port, type=socket.SOCK_STREAM)
        require({addr[4][0] for addr in replies} == {"127.0.0.1"})


def application_names(before, target, after):
    """Require a reviewed single-application addition with no other file edits."""
    require(
        not before.additional_desktops
        and after.profiles()[:-1] == before.profiles()
        and after.profiles()[-1].application
    )
    return reviewed_names(before, target, after)


def reviewed_names(before, target, after):
    require(supported_addition(before, after))
    require(
        HOSTS.resolve() == HOSTS
        and HOSTS.is_file()
        and HOSTS.stat().st_uid == 0
        and HOSTS.stat().st_nlink == 1
        and not HOSTS.stat().st_mode & 0o022
    )
    backup = snapshot.read(move.BASE / "hosts.before", 65536)
    original = move.edit_hosts(backup.decode(), before, True).encode()
    files = planned_files(before, target, after, HOSTS.read_bytes())
    require(after.plan()["dns"][:-1] == before.plan()["dns"])
    return original, files["hosts.preview"]


def require_local_names(app, after, revision, digest):
    require(
        re.fullmatch("[0-9a-f]{24}", revision) and re.fullmatch("[a-f0-9]{64}", digest)
    )
    original, preview = application_names(app.cfg, app.local, after)
    verify_original(
        move.BASE / ("before-roster-" + revision),
        app.cfg,
        app.local,
        after,
        digest,
        original,
    )
    require(HOSTS.read_bytes() == preview)
    check_names(after)


def local_files():
    return {
        "deployment.json": deployment.MAC,
        "destination.json": move.BASE / "destination.json",
        "controller-local.json": move.BINDING,
    }


def approval(before, after, digest):
    return {
        "original": before.fingerprint(),
        "candidate": after.fingerprint(),
        "route_review": digest,
    }


def saved_files(folder, before, target, after, digest, original):
    move.private(folder)
    require(
        {p.name for p in folder.iterdir()}
        == set(local_files()) | {"hosts.original", "approval.json"}
    )
    require(
        json.loads(
            snapshot.read(folder / "approval.json", 1024),
            object_pairs_hook=deployment.unique,
        )
        == approval(before, after, digest)
    )
    require(snapshot.read(folder / "hosts.original", 65536) == original)
    require(
        deployment.load(folder / "deployment.json") == before
        and deployment.load(folder / "destination.json") == target
        and workspace.local_binding(before, folder / "controller-local.json") == target
    )
    return {key: snapshot.read(folder / key, 8193) for key in local_files()}


def verify_original(folder, before, target, after, digest, original):
    saved = saved_files(folder, before, target, after, digest, original)
    for key, path in local_files().items():
        require(saved[key] == snapshot.read(path, 8193))


def save_original(folder, before, target, after, digest, original):
    if not os.path.lexists(folder):
        with tempfile.TemporaryDirectory(dir=move.BASE) as temp:
            pending = Path(temp) / "original"
            pending.mkdir(mode=0o700)
            for name, path in local_files().items():
                snapshot.write(pending / name, snapshot.read(path, 8193))
            snapshot.write(
                pending / "approval.json",
                json.dumps(approval(before, after, digest)).encode(),
            )
            snapshot.write(pending / "hosts.original", original)
            verify_original(pending, before, target, after, digest, original)
            require(not os.path.lexists(folder))
            pending.rename(folder)
    verify_original(folder, before, target, after, digest, original)


def reserve(app, after, revision, digest, *, undo=False):
    """The public hostname need never receive a browser request during the switch."""
    from pilot import application_route

    require(
        re.fullmatch("[a-f0-9]{64}", digest) and re.fullmatch("[a-f0-9]{24}", revision)
    )
    before, target = app.cfg, app.local
    require(target is not None and before == deployment.load())
    original, preview = application_names(before, target, after)
    folder = move.BASE / ("before-roster-" + revision)
    if not undo:
        require(application_route.review(app, after, revision) == digest)
        move.ready(before)
        move.idle(before)
        export(
            move.BASE,
            before,
            target,
            after,
            artifacts(before, target, after, original.decode()),
        )
        save_original(folder, before, target, after, digest, original)
    else:
        verify_original(folder, before, target, after, digest, original)
        # Permit recovery if the proposed network is no longer available.
        # The original deployment must still be installed on all three machines.
        require(
            deployment.load(move.BASE / "destination.json") == target
            and workspace.local_binding(before, move.BINDING) == target
        )
        require(not inspect(app, before))
        move.ready(before)
    require(application_names(before, target, after) == (original, preview))
    verify_original(folder, before, target, after, digest, original)
    current, desired = (preview, original) if undo else (original, preview)
    if HOSTS.read_bytes() != desired:
        try:
            move.write_hosts(current, desired, "undo" if undo else "append")
        except (ValueError, OSError, subprocess.SubprocessError):
            if HOSTS.read_bytes() == current:
                sys.exit(
                    "Administrator step incomplete. The hosts file is unchanged. Retry the same command when ready."
                )
            sys.exit(
                "Administrator step unconfirmed. Recheck the Mac hostname block before continuing."
            )
    for _ in range(20):
        try:
            check_names(before if undo else after)
            break
        except (ValueError, OSError):
            time.sleep(0.5)
    else:
        raise ValueError("Check local resolution")
    require(
        HOSTS.read_bytes() == desired
        and deployment.load() == before
        and workspace.local_binding(before, move.BINDING) == target
    )
    print(
        "Verified local names for",
        len((before if undo else after).plan()["dns"]),
        "hosts. Active roster unchanged.",
    )


def review_folder(parent, before, after):
    return parent / (
        "review-" + before.fingerprint()[:16] + "-" + after.fingerprint()[:16]
    )


def export(parent, before, target, after, files):
    """No overwrite, no publication to the installed paths, no employee credentials."""
    move.private(parent)
    dest = review_folder(parent, before, after)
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
    files = planned_files(site, target, after, original)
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
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--reserve-name", action="store_true")
    operation.add_argument("--undo-name", action="store_true")
    parser.add_argument("--revision")
    parser.add_argument("--route-review")
    args = parser.parse_args()
    if args.reserve_name or args.undo_name:
        if not (args.candidate and args.revision and args.route_review) or args.save:
            parser.error(
                "Name changes require --candidate, --revision and --route-review"
            )
    elif args.revision or args.route_review:
        parser.error("Use --reserve-name or --undo-name with a review")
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
        if args.reserve_name or args.undo_name:
            reserve(app, after, args.revision, args.route_review, undo=args.undo_name)
            return 0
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
