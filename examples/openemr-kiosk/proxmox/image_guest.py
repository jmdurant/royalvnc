"""Sent to a fresh offline helper via QGA. Only the second, unbooted disk is updated."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=25).strip()


def run(*cmd):
    subprocess.run(cmd, check=True, timeout=30, stdout=subprocess.DEVNULL)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def clean(root, hook):
    # Never follow an absolute symlink out of the image (dbus points at /etc).
    machine = root / "etc/machine-id"
    require(
        not machine.is_symlink()
        and machine.read_bytes().strip() in (b"", b"uninitialized"),
        "Expected fresh machine ID",
    )
    require(
        os.readlink(root / "var/lib/dbus/machine-id") == "/etc/machine-id",
        "Unexpected D-Bus identity",
    )
    first = root / "var/lib/cloud/scripts/per-instance/10-dod-kiosk"
    require(
        not first.is_symlink() and digest(first) == hook and os.access(first, os.X_OK),
        "Unknown first boot hook",
    )
    for pattern in (
        "etc/dod-*",
        "etc/netbird*",
        "var/lib/netbird*",
        "var/lib/tailscale*",
        "etc/ssh/ssh_host_*",
        "etc/wireguard/*.conf",
        "root/.ssh/*",
        "home/*/.ssh/*",
        "var/lib/cloud/instance*",
        "var/lib/cloud/seed/*",
        "var/lib/cloud/data/*",
        "etc/systemd/system/dod-*.service",
        "srv/dod-web/**/.dod-handoff",
    ):
        require(not any(root.glob(pattern)), "Image contains state matching " + pattern)


def scrub(root):
    # The powered-off builder can leave a final random seed and binary journal.
    (root / "var/lib/systemd/random-seed").unlink(missing_ok=True)
    for entry in (root / "var/log/journal").iterdir():
        require(
            re.fullmatch("[0-9a-f]{32}", entry.name) and not entry.is_symlink(),
            "Unexpected journal entry",
        )
        shutil.rmtree(entry)


def archives(folder, data):
    files = sorted(folder.glob("*.deb"))
    require(len(files) == len(data["hashes"]), "Wrong archive count")
    checked = []
    for name, expected in data["hashes"].items():
        version = data["brotli"]["after"] if name == "libbrotli1" else data["after"]
        file = folder / (name + "_" + version + "_" + data["arch"] + ".deb")
        require(
            file in files
            and file.is_file()
            and not file.is_symlink()
            and digest(file) == expected,
            "Unreviewed archive",
        )
        checked.append("/run/media/" + file.name)
    return checked


def transaction(data, confirm, plan, output):
    # Runs inside chroot. The manager injects the same confirm/plan functions
    # used to review the retained pilot's browser upgrade.
    def check(stage):
        confirm(data[stage])
        if "brotli" in data:
            state = output(
                "dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", "libbrotli1"
            )
            if state != "installed " + data["brotli"][stage]:
                raise ValueError("Unexpected Brotli version")

    check("before")
    Path("/run/empty.list").touch()
    Path("/run/empty.d").mkdir()
    cmd = [
        "apt-get",
        "--no-remove",
        "--only-upgrade",
        "--no-install-recommends",
        "-o",
        "Dir::Etc::sourcelist=/run/empty.list",
        "-o",
        "Dir::Etc::sourceparts=/run/empty.d",
        "-o",
        "Dir::Cache::pkgcache=",
        "-o",
        "Dir::Cache::srcpkgcache=",
    ]
    plan(output(*cmd, "-s", "install", *data["files"]), data["hashes"])
    if data["apply"]:
        subprocess.run(
            [*cmd, "-y", "install", *data["files"]],
            check=True,
            timeout=180,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
        )
        check("after")


def update(root, data):
    clean(root, data["hook"])
    require(shutil.disk_usage(root).free > 1_500_000_000, "Low space")
    for name in ("dev", "proc", "run", "tmp"):
        path = root / name
        require(path.is_dir() and not path.is_symlink(), "Unexpected mount point")
    for name in ("dev", "run", "tmp"):
        mode = "1777" if name == "tmp" else "755"
        run("mount", "-t", "tmpfs", "-o", "nosuid,mode=" + mode, "tmpfs", root / name)
    for name in ("null", "zero", "random", "urandom"):
        dest = root / "dev" / name
        dest.touch()
        run("mount", "--bind", "/dev/" + name, dest)
    run("mount", "-t", "proc", "-o", "nosuid,nodev,noexec", "proc", root / "proc")
    media = root / "run/media"
    media.mkdir()
    run("mount", "-o", "ro,nosuid,nodev,noexec", "/dev/sr0", media)
    data["files"] = archives(media, data)
    code = (
        data.pop("common")
        + "\n"
        + data.pop("transaction")
        + "\ntransaction(json.load(sys.stdin), confirm, plan, output)"
    )
    subprocess.run(
        ["chroot", root, "/usr/bin/python3", "-I", "-B", "-c", code],
        input=json.dumps(data).encode(),
        check=True,
        timeout=215,
        env={
            "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
            "LC_ALL": "C",
            "DEBIAN_FRONTEND": "noninteractive",
        },
    )
    if data["apply"]:
        scrub(root)
        clean(root, data["hook"])


def main(data):
    require(
        read("hostname") == data["helper"]
        and read("ls", "/sys/class/net") == "lo"
        and read("cloud-init", "status") == "status: done"
        and read("findmnt", "-no", "SOURCE", "/") == "/dev/sda1"
        and not Path("/etc/dod-kiosk/asset").exists()
        and not Path("/etc/netbird/config.json").exists(),
        "Expected isolated helper",
    )
    require(
        not read("lsblk", "-nr", "-o", "MOUNTPOINTS", "/dev/sdb")
        and Path("/sys/block/sda/device").resolve(strict=True).name == "0:0:0:0"
        and Path("/sys/block/sdb/device").resolve(strict=True).name == "0:0:0:1"
        and Path("/sys/block/sr0/device").resolve(strict=True).name == "0:0:0:3"
        and read("blkid", "-s", "LABEL", "-o", "value", "/dev/sr0") == "DODUPDATE"
        and read("blkid", "-s", "TYPE", "-o", "value", "/dev/sdb1") == "ext4",
        "Check SCSI slots, update media and mount state",
    )
    root = Path("/mnt")
    require(not root.is_mount() and not any(root.iterdir()), "Busy mountpoint")
    run("mount", "-o", "rw" if data["apply"] else "ro,noload", "/dev/sdb1", root)
    try:
        update(root, data)
    finally:
        run("umount", "-R", root)
    print("applied" if data["apply"] else "checked")


if __name__ == "__main__":
    main(json.load(sys.stdin))
