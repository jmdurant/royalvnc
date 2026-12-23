"""Install only reviewed Chromium updates on the idle retained Debian pilot."""

import argparse
import base64
import hashlib
import inspect
import json
import os
import re
import secrets
import select
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

PACKAGES = ("chromium", "chromium-common", "chromium-sandbox")
STAGES = ("before", "after")


class ReviewError(ValueError):
    """A fixed operator-facing reason for stopping the transaction."""


def require(value, why):
    if not value:
        raise ReviewError(why)


def inventory(manifest, fingerprint):
    require(hashlib.sha256(manifest).hexdigest() == fingerprint, "Review manifest hash")
    hashes = {}
    for line in manifest.decode("ascii").splitlines():
        digest, name = line.split("  ")
        require(
            re.fullmatch("[0-9a-f]{64}", digest) and name not in hashes, "Invalid hash"
        )
        hashes[name] = digest
    require(
        set(hashes) == {f"{s}/{p}.deb" for s in STAGES for p in PACKAGES},
        "Expected both complete package sets",
    )
    return hashes


def output(*args):
    return subprocess.check_output(args, timeout=25, text=True).strip()


def versions(folder, hashes):
    found = {s: set() for s in STAGES}
    arch = output("dpkg", "--print-architecture")
    for name, digest in hashes.items():
        path = folder / name
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == 0
            and not info.st_mode & 0o022
            and 0 < info.st_size < 200_000_000,
            "Unsafe package",
        )
        with path.open("rb") as f:
            require(
                hashlib.file_digest(f, "sha256").hexdigest() == digest,
                "Package changed",
            )
        require(
            output("dpkg-deb", "-f", path, "Package") == path.stem
            and output("dpkg-deb", "-f", path, "Architecture") == arch,
            "Wrong package or architecture",
        )
        found[path.parent.name].add(output("dpkg-deb", "-f", path, "Version"))
    (old,) = found["before"]
    (new,) = found["after"]
    subprocess.run(["dpkg", "--compare-versions", old, "lt", new], check=True)
    return old, new


def plan(text, expected=PACKAGES):
    changed = [
        line.split()[1] for line in text.splitlines() if line.startswith("Inst ")
    ]
    require(
        sorted(changed) == sorted(expected)
        and not any(line.startswith(("Remv ", "Purg ")) for line in text.splitlines()),
        "Unexpected APT transaction",
    )


def confirm(expected):
    require(not output("dpkg", "--audit"), "Incomplete package operation")
    for name in PACKAGES:
        require(
            output("dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", name)
            == "installed " + expected,
            "Package mismatch",
        )
    require(
        output("chromium", "--version").startswith(
            "Chromium " + expected.split("-")[0] + " "
        ),
        "Wrong browser",
    )


def guest(data, guest_hold):
    lib = Path("/usr/local/lib/dod-kiosk")
    sys.path.insert(0, str(lib))
    import deployment
    import idle

    cfg = deployment.load(lib / "deployment.json", owner=0)
    require(
        cfg.fingerprint() == data["profile"]
        and cfg.guest == socket.gethostname()
        and Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower()
        == data["uuid"]
        and Path("/etc/dod-kiosk/asset").read_text().strip() == data["asset"],
        "Wrong guest",
    )
    require(
        not Path("/etc/dod-revoked").exists()
        and shutil.disk_usage("/var").free > 1_500_000_000,
        "Guest unavailable",
    )
    os.environ.update(LC_ALL="C", DEBIAN_FRONTEND="noninteractive")
    with (
        guest_hold(idle, data["ticket"]),
        tempfile.TemporaryDirectory(dir="/var/tmp") as tmp,
    ):
        folder = Path(tmp)
        for stage in STAGES:
            (folder / stage).mkdir()
        hashes = inventory(data["manifest"].encode("ascii"), data["fingerprint"])
        for name in sorted(hashes):
            size = data["sizes"][name]
            require(
                type(size) is int and 0 < size < 200_000_000, "Invalid package size"
            )
            with (folder / name).open("xb") as target:
                while size:
                    chunk = sys.stdin.buffer.read(min(1024 * 1024, size))
                    require(chunk, "Truncated transfer")
                    target.write(chunk)
                    size -= len(chunk)
        require(not sys.stdin.buffer.read(1), "Excess transfer")
        before, after = versions(folder, hashes)
        stage = "before" if data["action"].endswith("restore") else "after"
        confirm(after if stage == "before" else before)
        # Local archives only. Ignore APT source lists and forbid removals.
        (folder / "empty.list").touch()
        (folder / "empty.d").mkdir()
        args = [
            "apt-get",
            "--no-remove",
            "--only-upgrade",
            "--no-install-recommends",
            "-o",
            f"Dir::Etc::sourcelist={folder}/empty.list",
            "-o",
            f"Dir::Etc::sourceparts={folder}/empty.d",
        ]
        if stage == "before":
            args.append("--allow-downgrades")
        files = [str(folder / stage / (name + ".deb")) for name in PACKAGES]
        plan(output(*args, "-s", "install", *files))
        if data["action"].startswith("check"):
            print("Verified current version, candidate and rollback", before, after)
            return
        # Leave a failed package operation blocked for inspection, including
        # if the operator connection drops during dpkg.
        marker = idle.MAINTENANCE
        require(marker.read_text() == data["ticket"], "Maintenance changed")
        hold = "inspect-browser-" + data["ticket"]
        marker.write_text(hold)
        subprocess.run(
            [*args, "-y", "install", *files],
            check=True,
            timeout=180,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
        )
        confirm(before if stage == "before" else after)
        require(marker.read_text() == hold, "Maintenance changed")
        marker.write_text(data["ticket"])
        print(
            "Verified installed browser packages",
            before if stage == "before" else after,
        )


def assigned_guest(data):
    from access import policy
    from broker.assignment import changing
    from maintenance.identity import asset
    from pilot import deployment, targets

    site = deployment.load(deployment.MANAGER, owner=0)
    require(
        not changing(deployment.MANAGER.parent / "maintenance"), "Roster change pending"
    )
    require(
        site.assignment == "https" and site.fingerprint() == data["site"],
        "Different manager",
    )
    cfg, provider, desk = targets.resolve(site, data["desktop"])
    require(cfg.fingerprint() == data["profile"], "Different guest profile")
    require(
        provider.api.request("GET", desk.path + "/status/current")["status"]
        == "running",
        "Selected desktop must already be running",
    )
    key = asset(desk)
    subject = policy.subject(key)
    require(
        subject
        and (not cfg.application or desk.matches(subject))
        and policy.proxy_source(key),
        "Ineligible desktop",
    )
    return cfg, desk, key


def secondary_pin(cfg, desk, key, fingerprint):
    """Verify the selected guest out of band before any SSH authentication."""
    from pilot import secondary_network

    net = secondary_network.load(str(cfg.vmid))
    require(net.member == cfg and cfg.application, "Different application network")
    secondary_network.check_services(net)
    secondary_network.check_link(net)
    secondary_network.check_listeners(net)
    result = json.loads(
        output(
            "qm",
            "guest",
            "exec",
            str(cfg.vmid),
            "--timeout",
            "12",
            "--",
            "/bin/bash",
            "-ec",
            """[[ $(hostname) == "$1" && $(cat /sys/class/dmi/id/product_uuid) == "$2" ]]
[[ $(cat /etc/dod-kiosk/asset) == "$3" && ! -e /etc/dod-revoked ]]
cat /etc/ssh/ssh_host_ed25519_key.pub""",
            "verify",
            cfg.guest,
            desk.uuid,
            key,
        )
    )
    require(
        result.get("exited") == 1
        and result.get("exitcode") == 0
        and result.get("out-truncated") == 0
        and not result.get("err-data"),
        "Guest identity check failed",
    )
    return checked_key(result["out-data"], fingerprint)


def checked_key(public, fingerprint):
    lines = public.splitlines()
    require(len(lines) == 1, "Expected one guest key")
    kind, encoded, *_ = lines[0].split()
    raw = base64.b64decode(encoded, validate=True)
    digest = base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    require(
        kind == "ssh-ed25519"
        and len(raw) == 51
        and raw.startswith(b"\0\0\0\x0bssh-ed25519\0\0\0\x20")
        and fingerprint == "SHA256:" + digest,
        "Guest SSH host key changed",
    )
    return kind + " " + encoded


def manager_run(data, guest_script):
    from pilot import peer_tls

    cfg, desk, key = assigned_guest(data)
    require(
        bool(cfg.application) == bool(data.get("guest_fingerprint")),
        "Expected the selected desktop's SSH verification method",
    )
    folder = Path(data["folder"])
    require(
        folder.parent == Path("/root")
        and folder.name.startswith("dod-browser-review."),
        "Use private manager review directory",
    )
    for path in [folder, folder / "before", folder / "after"]:
        require(
            path.resolve(strict=True) == path
            and path.stat().st_uid == 0
            and not path.stat().st_mode & 0o077,
            "Unsafe package folder",
        )
    manifest = (folder / "SHA256SUMS").read_bytes()
    hashes = inventory(manifest, data["fingerprint"])
    versions(folder, hashes)
    data.update(
        uuid=desk.uuid,
        asset=key,
        ticket=secrets.token_hex(16),
        manifest=manifest.decode("ascii"),
        sizes={n: (folder / n).stat().st_size for n in hashes},
    )
    code = (
        guest_script
        + "\nfrom contextlib import contextmanager\n"
        + inspect.getsource(peer_tls.guest_hold)
        + "\nguest(json.loads(sys.stdin.buffer.readline()),guest_hold)"
    )
    transfer(data, cfg, desk, key, code, folder, hashes)


def transfer(data, cfg, desk, key, code, folder, hashes):
    from pilot import manager, peer_tls

    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=5",
        cfg.desktop,
        "sudo -n python3 -B -c " + shlex.quote(code),
    ]
    with peer_tls.hold(
        manager.CONFIG / "maintenance" / key, manager.RUNTIME, data["ticket"]
    ):
        require(
            assigned_guest(data) == (cfg, desk, key), "Desktop changed during review"
        )
        if cfg.application:
            public = secondary_pin(cfg, desk, key, data["guest_fingerprint"])
            # The Mac pipes this stream into its own, separately pinned SSH client.
            # Keep the manager hold until the client confirms the guest exited.
            print(json.dumps([public, code, data]), flush=True)
            for name in sorted(hashes):
                with (folder / name).open("rb") as src:
                    shutil.copyfileobj(src, sys.stdout.buffer, 1024 * 1024)
            sys.stdout.buffer.flush()
            require(
                select.select([sys.stdin.buffer], [], [], 280)[0]
                and sys.stdin.buffer.readline(16) == b"done\n",
                "Guest not confirmed",
            )
            return
        with subprocess.Popen(command, stdin=subprocess.PIPE) as proc:
            proc.stdin.write(json.dumps(data).encode() + b"\n")
            for name in sorted(hashes):
                with (folder / name).open("rb") as src:
                    shutil.copyfileobj(src, proc.stdin, 1024 * 1024)
            proc.stdin.close()
            require(proc.wait(timeout=260) == 0, "Inspect guest before reopening")


def application_command(app, member, identity, user, known, code):
    """Open one outgoing stream through the assigned VM's isolated bridge."""
    import ipaddress

    require(
        member.application and member in app.cfg.profiles()[1:],
        "Expected a commissioned secondary application",
    )
    require(
        identity.resolve(strict=True) == identity
        and identity.is_file()
        and identity.stat().st_uid == os.getuid()
        and not identity.stat().st_mode & 0o077,
        "Expected private operator key",
    )
    require(re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", user), "Invalid guest login")
    target = str(ipaddress.IPv4Address(member.guest_ip))
    route = shlex.join(
        [
            "sudo",
            "-n",
            "/usr/sbin/ip",
            "netns",
            "exec",
            "dodvm" + str(member.vmid),
            "/usr/bin/socat",
            "STDIO",
            "TCP4:" + target + ":22,connect-timeout=5",
        ]
    )
    proxy = shlex.join([*app.manager_ssh(), app.cfg.node, route])
    return [
        "/usr/bin/ssh",
        "-F",
        "/dev/null",
        "-T",
        "-i",
        str(identity),
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "IdentityAgent=none",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "GlobalKnownHostsFile=/dev/null",
        "-o",
        f'UserKnownHostsFile="{known}"',
        "-o",
        "HostKeyAlias=" + member.desktop,
        "-o",
        "HostKeyAlgorithms=ssh-ed25519",
        "-o",
        "ConnectTimeout=12",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "ProxyCommand=" + proxy.replace("%", "%%"),
        user + "@" + target,
        "sudo -n python3 -B -c " + shlex.quote(code),
    ]


def relay(app, member, identity, user, manager_cmd, request, common):
    with (
        tempfile.TemporaryDirectory() as tmp,
        subprocess.Popen(
            manager_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as parent,
    ):
        try:
            parent.stdin.write(json.dumps([request, common]).encode() + b"\n")
            parent.stdin.flush()
            header = parent.stdout.readline(100_000)
            require(header.endswith(b"\n"), "Manager declined application maintenance")
            public, code, data = json.loads(header)
            public = checked_key(public, request["guest_fingerprint"])
            require(all(data[k] == v for k, v in request.items()), "Review changed")
            hashes = inventory(data["manifest"].encode(), request["fingerprint"])
            known = Path(tmp) / "guest"
            known.write_text(member.desktop + " " + public + "\n")
            cmd = application_command(app, member, identity, user, known, code)
            with subprocess.Popen(cmd, stdin=subprocess.PIPE) as child:
                child.stdin.write(json.dumps(data).encode() + b"\n")
                for name in sorted(hashes):
                    left = data["sizes"][name]
                    require(
                        type(left) is int and 0 < left < 200_000_000, "Invalid size"
                    )
                    while left:
                        chunk = parent.stdout.read(min(1024 * 1024, left))
                        require(chunk, "Interrupted review stream")
                        child.stdin.write(chunk)
                        left -= len(chunk)
                child.stdin.close()
                require(child.wait(timeout=260) == 0, "Inspect guest before reopening")
            parent.stdin.write(b"done\n")
            parent.stdin.close()
            require(parent.wait(timeout=25) == 0, "Verify manager hold")
        finally:
            parent.stdin.close()
            parent.stdout.close()


def main():
    import deployment
    import observe
    import workspace

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "action", choices=["check", "apply", "check-restore", "restore"]
    )
    parser.add_argument("folder", help="Reviewed package directory on the manager")
    parser.add_argument("fingerprint", help="Approved SHA-256 of SHA256SUMS")
    parser.add_argument("--guest-user", help="SSH login on the secondary guest image")
    parser.add_argument(
        "--operator-key", type=Path, help="Mac key for a secondary application"
    )
    parser.add_argument(
        "--guest-fingerprint", help="Reviewed Ed25519 SHA256 host fingerprint"
    )
    parser.add_argument(
        "--desktop", help="Configured desktop label, required for multiple desktops"
    )
    args = parser.parse_args()
    require(re.fullmatch("[a-f0-9]{64}", args.fingerprint), "Expected manifest digest")
    cfg = deployment.load()
    if args.desktop is None:
        if cfg.additional_desktops:
            parser.error("Specify --desktop on a multi-desktop site")
        args.desktop = cfg.desktop
    member = next((m for m in cfg.profiles() if m.desktop == args.desktop), None)
    if member is None:
        parser.error("Unknown desktop label")
    identity = vars(args).pop("operator_key")
    user = vars(args).pop("guest_user")
    if member.application:
        if (
            not identity
            or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", user or "")
            or not re.fullmatch(
                r"SHA256:[A-Za-z0-9+/]{43}", args.guest_fingerprint or ""
            )
        ):
            parser.error(
                "Specify --guest-user, --operator-key and --guest-fingerprint for an application"
            )
    elif identity or user is not None or args.guest_fingerprint is not None:
        parser.error("Clinical desktops use the manager's pinned SSH alias")
    app = workspace.Workspace(cfg)
    checks = app.health()
    require(
        workspace.status_view.healthy(checks),
        "Check pilot health first",
    )
    if not member.application:
        counts = observe.counts(member, site=cfg)
        require(
            not any(
                counts[k]
                for k in ("unrevoked", "refresh_unrevoked", "persistent_approvals")
            ),
            "Clinic is in use",
        )
    common = Path(__file__).read_text().split("\ndef application_command(", 1)[0]
    remote = common + "\nmanager_run(*json.loads(sys.stdin.buffer.readline()))"
    cmd = "cd /opt/dod-workspace && sudo -n python3 -B -c " + shlex.quote(remote)
    command = [*app.manager_ssh(), cfg.node, cmd]
    request = dict(vars(args), site=cfg.fingerprint(), profile=member.fingerprint())
    if identity:
        return relay(app, member, identity, user, command, request, common)
    subprocess.run(
        command,
        check=True,
        timeout=340,
        input=json.dumps([request, common]).encode(),
    )


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
        # Never dump the remote invocation, key path or maintenance payload.
        reason = str(exc) if isinstance(exc, ReviewError) else type(exc).__name__
        sys.exit(
            f"Browser maintenance stopped ({reason}). Check the guest and maintenance holds before retrying."
        )
