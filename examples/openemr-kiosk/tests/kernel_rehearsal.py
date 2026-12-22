"""Rehearse one signed Arm64 cloud kernel update on a fresh, networkless clone."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import image_inventory
import offline_pair as offline
from clinic_guests import idle_manager

from maintenance import advisories
from pilot.browser_update import plan, require
from proxmox import image_update as images

META = "linux-image-cloud-arm64"
RELEASE = "trixie-security"
INDEX = "main/binary-arm64/Packages"
VERSION = r"6\.12\.[0-9]+-[0-9]+(?:\+deb13u[0-9]+)?"
ABI = r"6\.12\.[0-9]+\+deb13-cloud-arm64"


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def verify_index(release, raw, now, *, stable=False):
    from email.parser import Parser

    header = Parser().parsestr(release)
    require(
        header["Origin"] == "Debian"
        and header["Codename"] == ("trixie" if stable else RELEASE)
        and parsedate_to_datetime(header["Date"]) <= now
        and (
            not stable or (header["Suite"] == "stable" and header["Label"] == "Debian")
        )
        and (stable or header["Valid-Until"])
        and (
            not header["Valid-Until"]
            or now < parsedate_to_datetime(header["Valid-Until"])
        ),
        "Wrong or expired Debian index",
    )
    rows = [line.split() for line in header["SHA256"].splitlines() if line.strip()]
    require(
        [row for row in rows if row[-1] == INDEX]
        == [[hashlib.sha256(raw).hexdigest(), str(len(raw)), INDEX]],
        "Packages index mismatch",
    )


def signed_index(*, stable_digest=None, packages=None):
    import apt_pkg

    apt_pkg.init()
    base = Path("/var/lib/apt/lists")
    stable = stable_digest is not None
    suite = "trixie" if stable else RELEASE
    key = "stable" if stable else "security-automatic"
    # The Proxmox repository may have the same suite name. Stable point
    # releases lack Valid-Until, so also require the reviewed InRelease pin.
    paths = base.glob("*_dists_" + suite + "_InRelease")
    (source,) = [p for p in paths if not stable or digest(p) == stable_digest]
    with tempfile.TemporaryDirectory() as temp:
        verified = Path(temp) / "release"
        signed = Path(temp) / "InRelease"
        signed.write_bytes(source.read_bytes())
        require(not stable or digest(signed) == stable_digest, "Stable index changed")
        subprocess.run(
            [
                "sqv",
                f"--keyring=/usr/share/keyrings/debian-archive-trixie-{key}.gpg",
                "--cleartext",
                "--output=" + str(verified),
                signed,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=15,
        )
        raw = source.with_name(
            source.name.removesuffix("InRelease") + INDEX.replace("/", "_")
        ).read_bytes()
        verify_index(verified.read_text(), raw, datetime.now(UTC), stable=stable)
        fields = [
            "Package",
            "Architecture",
            "Version",
            "Source",
            "Size",
            "SHA256",
            "Built-Using",
            "Depends",
        ]
        with tempfile.TemporaryFile() as index:
            index.write(raw)
            index.seek(0)
            return [
                {key: row.get(key, "") for key in fields}
                for row in apt_pkg.TagFile(index)
                if packages is None or row["Package"] in packages
            ]


def package_set(rows, version):
    require(re.fullmatch(VERSION, version), "Expected a Debian 13 cloud kernel version")

    def record(name):
        (row,) = [
            r
            for r in rows
            if r["Package"] == name
            and r["Architecture"] == "arm64"
            and r["Version"] == version
        ]
        require(
            re.fullmatch(r"linux-signed-arm64 \([0-9][a-zA-Z0-9.+~-]+\)", row["Source"])
            and re.fullmatch("[a-f0-9]{64}", row["SHA256"])
            and 0 < int(row["Size"]) < 180_000_000,
            "Unexpected kernel metadata",
        )
        return row

    meta = record(META)
    match = re.fullmatch(
        r"linux-image-(" + ABI + r") \(= " + re.escape(version) + r"\)", meta["Depends"]
    )
    require(match, "Ambiguous kernel dependency")
    abi = match[1]
    name = "linux-image-" + abi
    image = record(name)
    require(
        image["Built-Using"] == "linux (= " + version + ")"
        and image["Source"] == meta["Source"],
        "Wrong kernel source",
    )
    return {
        "version": version,
        "abi": abi,
        "hashes": {p: r["SHA256"] for p, r in [(META, meta), (name, image)]},
    }


def archives(folder, review):
    files = {}
    for pkg, sha in review["hashes"].items():
        path = folder / (pkg + "_" + review["version"] + "_arm64.deb")
        require(
            path.is_file() and path.resolve() == path and digest(path) == sha,
            "Kernel archive missing or changed",
        )
        for field, value in (
            ("Package", pkg),
            ("Architecture", "arm64"),
            ("Version", review["version"]),
        ):
            require(
                images.command("dpkg-deb", "-f", str(path), field) == value,
                "Archive header mismatch",
            )
        files[path.name] = sha
    require(
        set(folder.iterdir()) == {folder / name for name in files},
        "Unexpected file in kernel media",
    )
    return files


def expected_delta(before, after, review):
    image = "linux-image-" + review["abi"]
    require(
        image not in before["packages"]
        and before["packages"][META] == before["kernel_source"]
        and before["packages"]["linux-image-" + before["kernel"]]
        == before["kernel_source"]
        and after["packages"]
        == before["packages"] | {META: review["version"], image: review["version"]}
        and after["kernel"] == review["abi"]
        and after["kernel_source"] == review["version"],
        "Unexpected binary changes or running kernel",
    )


def isolated(vm, source, media, state):
    offline.verify(vm)
    for current in (False, True):
        cfg = images.config(vm, state, current=current)
        require(
            re.fullmatch(
                rf"local:{source}/base-{source}-disk-\d+\.qcow2/{vm}/vm-{vm}-disk-\d+\.qcow2,size=\d+G",
                cfg["scsi0"],
            )
            and re.fullmatch(
                re.escape(media) + r",media=cdrom(,size=\d+[KMG])?", cfg["scsi3"]
            )
            and not any(
                re.fullmatch(
                    r"((scsi(?![023]$)|ide|sata|virtio|unused)\d+|tpmstate\d+)", k
                )
                for k in cfg
            )
            and cfg["boot"] == "order=scsi0"
            and cfg["ciupgrade"] == 0
            and cfg["agent"] == "enabled=1"
            and cfg["onboot"] == 0
            and cfg["arch"] == "aarch64"
            and cfg["bios"] == "ovmf"
            and cfg["serial0"] == "socket"
            and cfg["name"] == "dod-pair-" + vm
            and str(cfg["memory"]) == "1280"
            and cfg["cores"] == 1
            and not any(
                re.fullmatch(r"(net|ipconfig|hostpci|usb|virtiofs|parallel)\d+", k)
                for k in cfg
            )
            and not {
                "args",
                "hookscript",
                "template",
                "sshkeys",
                "cipassword",
                "cicustom",
                "lock",
            }.intersection(cfg)
            and re.fullmatch(
                rf"local:{vm}/vm-{vm}-cloudinit\.qcow2,media=cdrom(,size=\d+M)?",
                cfg["scsi2"],
            )
            and re.fullmatch(
                rf"local:{source}/base-{source}-disk-\d+\.qcow2/{vm}/vm-{vm}-disk-\d+\.qcow2,efitype=4m,pre-enrolled-keys=0,size=\d+M",
                cfg["efidisk0"],
            ),
            "Unexpected offline clone layout",
        )


def prepare(source, baseline, folder, review, *, verify_archives=archives):
    require(
        re.fullmatch("[1-9][0-9]{2,8}", source)
        and re.fullmatch("[0-9a-f]{64}", baseline),
        "Expected source template number and approved hash",
    )
    idle_manager()
    require(
        shutil.disk_usage("/var/lib/vz").free > 10 * 2**30
        and int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
        > 2500000,
        "Check free space and memory",
    )
    cfg = images.config(source)
    images.layout(cfg, source, "template", source)
    require(images.disk_check(cfg, source) == baseline, "Source changed")
    files = verify_archives(folder, review)
    label = "kernel-" + os.urandom(8).hex()
    media = "local:iso/" + label + ".iso"
    iso = Path(images.command("pvesm", "path", media))
    require(not iso.is_symlink() and not iso.exists(), "Media already exists")
    images.command(
        "genisoimage", "-quiet", "-R", "-V", "DODKERNEL", "-o", str(iso), str(folder)
    )
    require(verify_archives(folder, review) == files, "Media changed")
    return new_offline_clone(source, media), media, files


def new_offline_clone(source, media):
    require(
        re.fullmatch("[1-9][0-9]{2,8}", source)
        and re.fullmatch(r"local:iso/kernel-[0-9a-f]{16}\.iso", media),
        "Check source and package ISO",
    )
    vm = images.command("pvesh", "get", "/cluster/nextid")
    require(re.fullmatch("[1-9][0-9]{2,8}", vm) and vm != source, "Expected new target")
    print(
        "Creating networkless kernel rehearsal VM",
        vm,
        "from",
        source,
        "with",
        media,
        flush=True,
    )
    images.command(
        "qm",
        "clone",
        source,
        vm,
        "--full",
        "0",
        "--name",
        "dod-pair-" + vm,
        timeout=160,
    )
    images.command(
        "qm",
        "set",
        vm,
        "--delete",
        "net0,ipconfig0",
        "--onboot",
        "0",
        "--memory",
        "1280",
        "--cores",
        "1",
        "--scsi3",
        media + ",media=cdrom",
    )
    images.command("qm", "set", vm, "--boot", "order=scsi0")
    isolated(vm, source, media, "stopped")
    return vm


GUEST = r"""
stopped
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
[[ $(dpkg --print-architecture) == arm64 && -z $(dpkg --audit) ]]
[[ ! -e /run/reboot-required && -s /boot/grub/grub.cfg && $(df -m --output=avail /boot | tail -1) -gt 350 ]]
[[ $(df -m --output=avail /var | tail -1) -gt 1500 ]]
[[ $(uname -r) == "$old" && $(dpkg-query -W -f='${db:Status-Status} ${Version}' linux-image-cloud-arm64) == "installed $before" ]]
dir=$(mktemp -d /run/dod-kernel.XXXXXXXX)
mkdir "$dir/media" "$dir/empty.d"
touch "$dir/empty.list"
device=$(blkid -l -t LABEL=DODKERNEL -o device)
[[ $device =~ ^/dev/sr[0-9]+$ ]]
mount -o ro,nosuid,nodev,noexec "$device" "$dir/media"
trap 'cd /; umount "$dir/media"' EXIT
cd "$dir/media"
[[ $(blkid -s LABEL -o value "$device") == DODKERNEL ]]
files=(./*.deb)
[[ ${#files[@]} == "$count" ]]
printf '%s\n' "$hashes" | sha256sum -c --status
args=(apt-get --no-remove --no-install-recommends -o "Dir::Etc::sourcelist=$dir/empty.list" -o "Dir::Etc::sourceparts=$dir/empty.d"
      -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=)
if [[ $action == simulate ]]; then
    "${args[@]}" -s install "${files[@]}"
else
    "${args[@]}" -y install "${files[@]}" </dev/null >"$dir/apt.log" 2>&1
    [[ -z $(dpkg --audit) ]]
    for pkg in "linux-image-$new" linux-image-cloud-arm64; do
        [[ $(dpkg-query -W -f='${db:Status-Status} ${Version}' "$pkg") == "installed $after" ]]
    done
    for kernel in "$new" "$old"; do
        [[ -s /boot/vmlinuz-$kernel && -s /boot/initrd.img-$kernel ]]
        grep -Fq "vmlinuz-$kernel" /boot/grub/grub.cfg
    done
fi
"""


def stage(vm, source, media, files, review, out, *, expected=None, updates=()):
    offline.wait_for_pair([vm])
    isolated(vm, source, media, "running")
    before = image_inventory.collect(vm)
    require(expected is None or before == expected, "Unexpected baseline inventory")
    require(
        len(files) == len(review["hashes"]) + len(updates), "Unexpected archive count"
    )
    require(
        re.fullmatch(ABI, before["kernel"])
        and "linux-image-" + review["abi"] not in before["packages"]
        and before["packages"][META]
        == before["kernel_source"]
        == before["packages"]["linux-image-" + before["kernel"]],
        "Expected an older booted kernel and matching metapackage",
    )
    images.command(
        "dpkg", "--compare-versions", before["kernel_source"], "lt", review["version"]
    )
    inputs = {
        "count": str(len(files)),
        "old": before["kernel"],
        "before": before["kernel_source"],
        "after": review["version"],
        "new": review["abi"],
        "hashes": "\n".join(sha + "  " + name for name, sha in sorted(files.items())),
    }
    script = "\n".join(k + "=" + shlex.quote(v) for k, v in inputs.items()) + "\n"
    (out / "before.json").write_text(json.dumps(before, sort_keys=True))
    dry = offline.run(
        vm, script + "action=simulate\n" + GUEST, label="kernel simulation"
    )
    plan("\n".join(dry), [*review["hashes"], *updates])
    (out / "plan.txt").write_text("\n".join(dry))
    print("Verified kernel transaction", inputs["old"], "to", inputs["new"], flush=True)
    isolated(vm, source, media, "running")
    require(image_inventory.collect(vm) == before, "Guest changed after simulation")
    offline.run(
        vm,
        script + "action=apply\n" + GUEST,
        label="kernel install and boot entries",
        timeout=340,
    )
    print("Installed on test clone with previous boot entry retained", flush=True)
    return before


def stop_clone(vm, source, media):
    isolated(vm, source, media, "running")
    offline.run(vm, 'stopped; test -z "$(dpkg --audit)"', label="pre-shutdown check")
    images.command(
        "qm", "shutdown", vm, "--forceStop", "0", "--timeout", "90", timeout=110
    )
    isolated(vm, source, media, "stopped")
    print("Stopped and retained", vm, flush=True)


def fixable_counts(inventory, scan, previous):
    """Separate matches for the retained boot option from other installed code."""
    running = inventory["kernel_source"]
    require(
        ["linux", running] in inventory["sources"]
        and "linux" not in scan["unmatched_sources"],
        "Running kernel not covered by the scan",
    )
    old = previous["kernel_source"]
    retained = (
        old != running
        and inventory["packages"].get("linux-image-" + previous["kernel"]) == old
        and ["linux", old] in inventory["sources"]
    )
    counts = {"running": 0, "fallback": 0, "other": 0}
    for f in scan["findings"]:
        if not f["fixed"]:
            continue
        if f["source"] == "linux" and f["installed"] == running:
            counts["running"] += 1
        elif retained and f["source"] == "linux" and f["installed"] == old:
            counts["fallback"] += 1
        else:
            counts["other"] += 1
    require(sum(counts.values()) == scan["fixable"], "Inconsistent scan totals")
    return counts


def report(before, after, out):
    scan_snapshots({"before": before, "after": after}, before, out)


def scan_snapshots(snapshots, previous, out):
    tracker, kev, metadata = advisories.feeds()
    for name, inventory in snapshots.items():
        running = inventory["kernel_source"]
        full = advisories.scan(inventory, tracker, kev)
        counts = fixable_counts(inventory, full, previous)
        active = advisories.scan({"sources": [["linux", running]]}, tracker, kev)
        require(counts["running"] == active["fixable"], "Kernel scan mismatch")
        (out / (name + "-scan.json")).write_text(
            json.dumps(
                {
                    "inputs": metadata,
                    "snapshot": inventory,
                    "scan": full,
                    "running_kernel": active,
                    "fixable_by_role": counts,
                },
                sort_keys=True,
            )
        )
        print(
            name,
            "running kernel",
            inventory["kernel"],
            "source matches with fixes",
            active["fixable"],
            "running KEV",
            active["known_exploited"],
            "retained previous kernel with fixes",
            counts["fallback"],
            "other installed with fixes",
            counts["other"],
            "all installed with fixes",
            full["fixable"],
            "all installed KEV",
            full["known_exploited"],
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument(
        "baseline", help="Recorded SHA-256 of the unassigned template disk"
    )
    parser.add_argument(
        "version", help="Reviewed version from the trixie-security index"
    )
    parser.add_argument(
        "folder",
        type=Path,
        help="Absolute path to a directory containing exactly both .debs",
    )
    parser.add_argument(
        "--rehearse",
        action="store_true",
        help="Allocate and update a new offline clone",
    )
    args = parser.parse_args()
    os.umask(0o077)
    require(
        os.geteuid() == 0 and args.folder.is_absolute(),
        "Run on the private manager as root",
    )
    review = package_set(signed_index(), args.version)
    archives(args.folder, review)
    print("Verified security index and archives", review["abi"], flush=True)
    if not args.rehearse:
        return
    with open("/run/dod-clinic-guests.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out = Path(tempfile.mkdtemp(dir="/root", prefix="dod-kernel-report."))
        print("Private rehearsal report", out, flush=True)
        vm, media, files = prepare(args.source, args.baseline, args.folder, review)
        (out / "review.json").write_text(
            json.dumps(
                {
                    "vm": vm,
                    "source": args.source,
                    "baseline": args.baseline,
                    "media": media,
                    "review": review,
                },
                sort_keys=True,
            )
        )
        images.command("qm", "start", vm, timeout=110)
        before = stage(vm, args.source, media, files, review, out)
        stop_clone(vm, args.source, media)
        idle_manager()
        images.command("qm", "start", vm, timeout=110)
        offline.wait_for_pair([vm])
        isolated(vm, args.source, media, "running")
        after = image_inventory.collect(vm)
        expected_delta(before, after, review)
        (out / "after.json").write_text(json.dumps(after, sort_keys=True))
        offline.check_browser(vm, before["packages"]["chromium"])
        stop_clone(vm, args.source, media)
        require(
            images.disk_check(images.config(args.source), args.source) == args.baseline,
            "Source changed",
        )
        report(before, after, out)
        print(
            "PASS verified running kernel, package delta and unchanged source image. No promotion.",
            flush=True,
        )


if __name__ == "__main__":
    main()
