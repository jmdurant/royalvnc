"""Install only reviewed Chromium updates on the idle retained Debian pilot."""

import argparse
import hashlib
import inspect
import json
import os
import re
import secrets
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


def require(value, why):
    if not value:
        raise ValueError(why)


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
    from maintenance.identity import asset
    from pilot import deployment, targets

    site = deployment.load(deployment.MANAGER, owner=0)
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


def manager_run(data, guest_script):
    from pilot import peer_tls

    cfg, desk, key = assigned_guest(data)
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
        with subprocess.Popen(command, stdin=subprocess.PIPE) as proc:
            proc.stdin.write(json.dumps(data).encode() + b"\n")
            for name in sorted(hashes):
                with (folder / name).open("rb") as src:
                    shutil.copyfileobj(src, proc.stdin, 1024 * 1024)
            proc.stdin.close()
            require(proc.wait(timeout=260) == 0, "Inspect guest before reopening")


def main():
    import deployment
    import observe
    import workspace

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["check", "apply", "check-restore", "restore"]
    )
    parser.add_argument("folder", help="Reviewed package directory on the manager")
    parser.add_argument("fingerprint", help="Approved SHA-256 of SHA256SUMS")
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
    app = workspace.Workspace(cfg)
    checks = app.health()
    require(
        workspace.status_view.healthy(checks),
        "Check pilot health first",
    )
    if not member.application:
        require(
            member == workspace.single_clinic(cfg),
            "Separate clinic verification required",
        )
        counts = observe.counts(member)
        require(
            not any(
                counts[k]
                for k in ("unrevoked", "refresh_unrevoked", "persistent_approvals")
            ),
            "Clinic is in use",
        )
    common = Path(__file__).read_text().split("\ndef main(", 1)[0]
    remote = common + "\nmanager_run(*json.load(sys.stdin))"
    cmd = "cd /opt/dod-workspace && sudo -n python3 -B -c " + shlex.quote(remote)
    subprocess.run(
        [*app.manager_ssh(), cfg.node, cmd],
        check=True,
        timeout=340,
        input=json.dumps(
            [
                dict(vars(args), site=cfg.fingerprint(), profile=member.fingerprint()),
                common,
            ]
        ).encode(),
    )


if __name__ == "__main__":
    main()
