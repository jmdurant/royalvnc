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
    if "debian" in data:
        approved = data["debian"]["archives"]
        require(
            approved and set(approved) == {p.name for p in folder.iterdir()},
            "Unexpected Debian media",
        )
        for name, sha in approved.items():
            path = folder / name
            require(
                name.endswith(".deb")
                and path.is_file()
                and not path.is_symlink()
                and digest(path) == sha,
                "Unexpected Debian archive",
            )
        return ["/run/media/" + name for name in sorted(approved)]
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
    debian = data.get("debian")

    def verify_efi(stage):
        import hashlib

        efi = Path("/boot/efi/EFI")
        signed = Path("/usr/lib/grub/arm64-efi-signed/grubaa64.efi.signed")
        require(
            output("findmnt", "-nro", "SOURCE", "/boot/efi") == "/dev/sdb15"
            and output("findmnt", "-nro", "FSTYPE", "/boot/efi") == "vfat",
            "Expected the candidate EFI partition",
        )
        digest = hashlib.sha256(signed.read_bytes()).hexdigest()
        require(
            (digest == debian["efi"]) == (stage == "after"),
            "Wrong GRUB package payload",
        )
        for location in ("BOOT", "debian"):
            target = efi / location / "grubaa64.efi"
            require(
                target.is_file()
                and hashlib.sha256(target.read_bytes()).hexdigest() == digest,
                "GRUB differs from signed package in " + location,
            )
        for filename, binary in (
            ("BOOT/BOOTAA64.EFI", "shimaa64"),
            ("debian/shimaa64.efi", "shimaa64"),
            ("debian/mmaa64.efi", "mmaa64"),
            ("BOOT/mmaa64.efi", "mmaa64"),
        ):
            require(
                (efi / filename).read_bytes()
                == (Path("/usr/lib/shim") / (binary + ".efi.signed")).read_bytes(),
                "Unexpected EFI loader",
            )
        require(
            debian["uuid"] in (efi / "debian/grub.cfg").read_text()
            and Path("/boot/grub/arm64-efi/normal.mod").read_bytes()
            == Path("/usr/lib/grub/arm64-efi/normal.mod").read_bytes(),
            "Unexpected EFI root or module",
        )

    def verify_menu(menu, abis):
        command = []
        for line in menu.splitlines():
            parts = line.split()
            if parts and parts[0] in ("linux", "initrd"):
                require(len(parts) >= 2, "Incomplete GRUB entry")
                command.append(parts)
        require(command and len(command) % 2 == 0, "Missing GRUB menu")
        found = set()
        for linux, initrd in zip(command[::2], command[1::2], strict=True):
            abi = linux[1].removeprefix("/boot/vmlinuz-")
            require(
                linux[:2] == ["linux", "/boot/vmlinuz-" + abi]
                and abi in abis
                and initrd == ["initrd", "/boot/initrd.img-" + abi]
                and [v for v in linux if v.startswith("root=")]
                == ["root=PARTUUID=" + debian["partuuid"]],
                "Unexpected GRUB boot device or image",
            )
            found.add(abi)
        require(
            found == set(abis) and command[0][1] == "/boot/vmlinuz-" + abis[-1],
            "Unexpected GRUB kernel selection",
        )

    def check(stage, *, pending_menu=False):
        if debian:
            confirm(debian["browser"])
            lines = output(
                "dpkg-query",
                "-W",
                "-f=${db:Status-Status}\\t${binary:Package}\\t${Version}\\n",
            )
            rows = [line.split("\t") for line in lines.splitlines()]
            installed = {
                name: version for status, name, version in rows if status == "installed"
            }
            require(installed == debian[stage], "Unexpected full inventory " + stage)
            require(
                output("grub-probe", "--target=device", "/") == "/dev/sdb1"
                and output("grub-probe", "--target=fs_uuid", "/") == debian["uuid"]
                and not Path("/sys/firmware/efi/efivars").is_mount(),
                "Cannot identify the unbooted volume",
            )
            verify_efi(stage)
            require(
                not output("grub-script-check", "/boot/grub/grub.cfg"),
                "Invalid GRUB menu",
            )
            abis = debian["kernels"][: 1 if stage == "before" else 2]
            current = Path("/boot/grub/grub.cfg").read_text()
            verify_menu(current, abis[:1] if pending_menu else abis)
            if pending_menu:
                verify_menu(output("grub-mkconfig"), abis)
            for abi in abis:
                for name in ("vmlinuz-", "initrd.img-"):
                    boot = Path("/boot") / (name + abi)
                    require(
                        boot.is_file()
                        and not boot.is_symlink()
                        and boot.stat().st_size,
                        "Missing boot file or entry",
                    )
            return
        confirm(data[stage])
        if "brotli" in data:
            state = output(
                "dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", "libbrotli1"
            )
            if state != "installed " + data["brotli"][stage]:
                raise ValueError("Unexpected Brotli version")

    if data.get("finish_menu"):
        require(debian, "Expected a reviewed Debian upgrade")
        check("after", pending_menu=True)
        if data["apply"]:
            output("update-grub")
            check("after")
        return
    check("before")
    Path("/run/empty.list").touch()
    Path("/run/empty.d").mkdir()
    cmd = [
        "apt-get",
        "--no-remove",
        *([] if debian else ["--only-upgrade"]),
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
        policy = Path("/usr/sbin/policy-rc.d")
        if debian:
            with policy.open("x") as script:
                script.write("#!/bin/sh\nexit 101\n")
            policy.chmod(0o755)
        try:
            subprocess.run(
                [*cmd, "-y", "install", *data["files"]],
                check=True,
                timeout=600 if debian else 180,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
            if debian:
                # grub-cloud-arm64 may skip its trigger on cloud images. Use its
                # no-NVRAM install for both EFI paths and verify the result.
                subprocess.run(
                    [
                        "grub-install",
                        "--target=arm64-efi",
                        "--no-nvram",
                        "--uefi-secure-boot",
                        "--force-extra-removable",
                        "--efi-directory=/boot/efi",
                        "--bootloader-id=debian",
                    ],
                    check=True,
                    timeout=40,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                )
                # The kernel hook skips containers, including this chroot.
                output("update-grub")
            check("after")
        finally:
            if debian:
                policy.unlink()


def boot_mounts(root, data):
    # Distinct mount namespace. Neither the builder disk nor EFI firmware
    # variables may be reachable from the package transaction.
    apply = data["apply"]
    efi = root / "boot/efi"
    for path in (root / "sys", root / "boot", efi):
        require(path.is_dir() and not path.is_symlink(), "Unexpected boot mount")
    require(
        read("blkid", "-s", "TYPE", "-o", "value", "/dev/sdb15") == "vfat"
        and read("lsblk", "-ndo", "PKNAME", "/dev/sdb15") == "sdb",
        "Check EFI partition",
    )
    require(
        not (root / "usr/sbin/policy-rc.d").exists()
        and not (root / "usr/sbin/policy-rc.d").is_symlink(),
        "Unexpected service policy",
    )
    for key in ("UUID", "PARTUUID"):
        value = read("blkid", "-s", key, "-o", "value", "/dev/sdb1")
        require(
            re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value),
            "Invalid boot identifier",
        )
        data["debian"][key.lower()] = value
        folder = root / "dev/disk" / ("by-" + key.lower())
        folder.mkdir(parents=True)
        (folder / value).symlink_to("../../sdb1")
    run(
        "mount",
        "-o",
        ("rw" if apply else "ro") + ",nosuid,nodev,noexec",
        "/dev/sdb15",
        efi,
    )
    run("mount", "-t", "sysfs", "-o", "ro,nosuid,nodev,noexec", "sysfs", root / "sys")
    require(
        not (root / "sys/firmware/efi/efivars").is_mount(), "Unexpected firmware access"
    )
    for name in ("sdb", "sdb1", "sdb15"):
        device = Path("/dev") / name
        require(
            device.is_block_device() and not device.is_symlink(), "Unexpected device"
        )
        dest = root / "dev" / name
        dest.touch()
        run("mount", "--bind", device, dest)
        if not apply:
            run("mount", "-o", "remount,bind,ro", dest)
    (root / "dev/fd").symlink_to("/proc/self/fd")
    (root / "dev/pts").mkdir()
    run(
        "mount",
        "-t",
        "devpts",
        "-o",
        "newinstance,ptmxmode=0666,nosuid,noexec",
        "devpts",
        root / "dev/pts",
    )
    (root / "dev/ptmx").symlink_to("pts/ptmx")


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
    if "debian" in data:
        boot_mounts(root, data)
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
        timeout=680 if "debian" in data else 215,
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
        and read("blkid", "-s", "LABEL", "-o", "value", "/dev/sr0")
        == ("DODKERNEL" if "debian" in data else "DODUPDATE")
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
