"""Prepare an unassigned Chromium replacement on the disposable Proxmox lab."""

import argparse
import hashlib
import inspect
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path

from pilot import browser_update as browser
from pilot.browser_update import require
from proxmox import image_guest, provision


def command(*args, timeout=40):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()


def config(vm, status="stopped", *, current=False):
    require(
        command("qm", "status", vm) == "status: " + status,
        f"Unexpected state of VM {vm}",
    )
    options = ["--current", "1"] if current else []
    return json.loads(
        command(
            "pvesh",
            "get",
            f"/nodes/{socket.gethostname()}/qemu/{vm}/config",
            "--output-format",
            "json",
            *options,
        )
    )


def layout(cfg, vm, role, source, *, attached=False):
    """Only the lab's fixed device layout. Don't accept inherited access or other disks."""
    helper = role == "builder"
    source_image = role == "template"
    common = {
        "agent",
        "arch",
        "bios",
        "boot",
        "ciupgrade",
        "cores",
        "cpu",
        "digest",
        "efidisk0",
        "machine",
        "memory",
        "meta",
        "name",
        "nameserver",
        "onboot",
        "scsi2",
        "scsihw",
        "searchdomain",
        "serial0",
        "smbios1",
        "vga",
        "vmgenid",
    }
    expected = common | ({"scsi3"} if helper else {"net0", "ipconfig0"})
    if source_image:
        expected.add("template")
        provision.validate_template(cfg)
    else:
        require(cfg["name"] == f"dod-image-{role}-{vm}", "Wrong build VM")
    if helper and attached:
        expected.add("scsi1")
        independent(cfg["scsi1"], vm)
    boot_disk = role != "candidate" or not attached
    if boot_disk:
        expected.add("scsi0")
        require(cfg["boot"] == "order=scsi0", "Wrong boot order")
        if role == "candidate":
            independent(cfg["scsi0"], vm)
        elif helper:
            require(
                re.fullmatch(
                    rf"local:{source}/base-{source}-disk-\d+\.qcow2/{vm}/vm-{vm}-disk-\d+\.qcow2,size=\d+G",
                    cfg["scsi0"],
                ),
                "Unexpected helper base",
            )
        else:
            require(
                re.fullmatch(
                    rf"local:{vm}/base-{vm}-disk-\d+\.qcow2,size=\d+G", cfg["scsi0"]
                ),
                "Unexpected template disk",
            )
    require(
        expected.issuperset(cfg)
        and cfg["agent"] == "enabled=1"
        and cfg["onboot"] == cfg["ciupgrade"] == 0
        and cfg["serial0"] == "socket"
        and cfg["scsihw"] == "virtio-scsi-pci"
        and cfg["bios"] == "ovmf"
        and cfg["arch"] == "aarch64"
        and re.fullmatch(
            rf"local:{vm}/vm-{vm}-cloudinit\.qcow2,media=cdrom(,size=\d+M)?",
            cfg["scsi2"],
        )
        and (helper or cfg["ipconfig0"] == "ip=dhcp" and "net0" in cfg),
        "Unexpected lab configuration",
    )
    if helper:
        require(
            re.fullmatch(
                r"local:iso/[\w.-]+\.iso,media=cdrom(,size=\d+[KMG])?", cfg["scsi3"]
            ),
            "Wrong media",
        )
    elif not source_image:
        require(
            re.fullmatch(
                rf"local:{vm}/vm-{vm}-disk-\d+\.qcow2,efitype=4m,pre-enrolled-keys=0,size=\d+M",
                cfg["efidisk0"],
            ),
            "Unexpected EFI disk",
        )


def independent(disk, vm):
    require(
        re.fullmatch(rf"local:{vm}/vm-{vm}-disk-\d+\.qcow2,size=\d+G", disk),
        "Expected a full local clone",
    )


def review(folder, fingerprint):
    require(
        folder.parent == Path("/root")
        and folder.name.startswith("dod-browser-review."),
        "Wrong review directory",
    )
    for path in (folder, folder / "before", folder / "after"):
        require(
            path.resolve(strict=True) == path
            and path.stat().st_uid == 0
            and not path.stat().st_mode & 0o077,
            "Unsafe review directory",
        )
    hashes = browser.inventory((folder / "SHA256SUMS").read_bytes(), fingerprint)
    before, after = browser.versions(folder, hashes)
    return {
        "hashes": {p: hashes["after/" + p + ".deb"] for p in browser.PACKAGES},
        "before": before,
        "after": after,
        "arch": command("dpkg", "--print-architecture"),
        "hook": hashlib.sha256(
            Path(__file__).with_name("first-boot").read_bytes()
        ).hexdigest(),
    }


def add_brotli(data, before, after, fingerprint):
    require(
        re.fullmatch("[0-9a-f]{64}", fingerprint)
        and all(re.fullmatch(r"[0-9][a-zA-Z0-9.+~-]*", v) for v in (before, after)),
        "Expected reviewed Brotli versions and digest",
    )
    command("dpkg", "--compare-versions", before, "lt", after)
    data["brotli"] = {"before": before, "after": after}
    data["hashes"]["libbrotli1"] = fingerprint


def guest(helper, data, apply):
    common = (
        "import json,subprocess,sys\nfrom pathlib import Path\nPACKAGES="
        + repr(browser.PACKAGES)
        + "\n"
    )
    common += "\n".join(
        inspect.getsource(fn)
        for fn in (browser.require, browser.output, browser.plan, browser.confirm)
    )
    payload = dict(
        data,
        helper="dod-image-builder-" + helper,
        common=common,
        apply=apply,
        transaction=inspect.getsource(image_guest.transaction),
    )
    proc = subprocess.run(
        [
            "qm",
            "guest",
            "exec",
            helper,
            "--pass-stdin",
            "1",
            "--timeout",
            "760" if "debian" in data else "275",
            "--",
            "unshare",
            "--mount",
            "--propagation",
            "private",
            "--pid",
            "--fork",
            "--mount-proc",
            "python3",
            "-I",
            "-B",
            "-c",
            inspect.getsource(image_guest),
        ],
        input=json.dumps(payload).encode(),
        stdout=subprocess.PIPE,
        timeout=790 if "debian" in data else 290,
        check=True,
    )
    result = json.loads(proc.stdout)
    expected = "applied" if apply else "checked"
    if (
        result.get("exited") != 1
        or result.get("exitcode") != 0
        or result.get("out-truncated") != 0
        or result.get("out-data", "").strip() != expected
    ):
        # Do not print the guest's command line or full traceback.
        errors = result.get("err-data", "").splitlines()
        for line in errors:
            if line.startswith(
                (
                    "ValueError: ",
                    "E: ",
                    "mount:",
                    "umount:",
                    "dpkg: error",
                    "grub-probe:",
                    "grub-install:",
                    "grub-mkconfig:",
                    "grub-script-check:",
                    "update-initramfs:",
                    "FileNotFoundError:",
                    "PermissionError:",
                    "OSError:",
                )
            ):
                print(line[:180], flush=True)
        raise RuntimeError("Inspect isolated helper and candidate before proceeding")
    print(
        "Reviewed Debian update" if "debian" in data else "Reviewed browser update",
        expected,
        data["before"],
        "->",
        data["after"],
        flush=True,
    )


def attached(source, helper, image):
    layout(config(source), source, "template", source)
    layout(config(image), image, "candidate", source, attached=True)
    cfg = config(helper, "running")
    layout(cfg, helper, "builder", source, attached=True)
    actual = config(helper, "running", current=True)
    # Updating a running helper's boot order may still be pending.
    require(
        actual["boot"] in ("order=scsi0", "order=scsi0;scsi3"),
        "Wrong current boot order",
    )
    actual["boot"] = cfg["boot"]
    layout(actual, helper, "builder", source, attached=True)
    require(
        all(actual[k] == cfg[k] for k in ("scsi0", "scsi1", "scsi3")),
        "Pending disk change",
    )


def disk_check(cfg, vm):
    disk = cfg["scsi0"].split(",")[0]
    path = command("pvesm", "path", disk)
    info = json.loads(command("qemu-img", "info", "--output=json", path))
    require(
        info["format"] == "qcow2"
        and "backing-filename" not in info
        and not info.get("snapshots"),
        f"VM {vm} expected a standalone disk",
    )
    command("qemu-img", "check", "-q", path, timeout=150)
    return command("sha256sum", path, timeout=150).split()[0]


def move(src, src_cfg, drive, dst, dst_cfg, slot):
    command(
        "qm",
        "disk",
        "move",
        src,
        drive,
        "--target-vmid",
        dst,
        "--target-disk",
        slot,
        "--digest",
        src_cfg["digest"],
        "--target-digest",
        dst_cfg["digest"],
        timeout=100,
    )


def finish(source, helper, image, baseline):
    attached(source, helper, image)
    command("qm", "shutdown", helper, "--timeout", "90", timeout=110)
    build = config(helper)
    empty = config(image)
    layout(build, helper, "builder", source, attached=True)
    layout(empty, image, "candidate", source, attached=True)
    move(helper, build, "scsi1", image, empty, "scsi0")
    command("qm", "set", image, "--boot", "order=scsi0")
    restored = config(image)
    layout(restored, image, "candidate", source)
    layout(config(helper), helper, "builder", source)
    updated = disk_check(restored, image)
    original = config(source)
    layout(original, source, "template", source)
    require(
        disk_check(original, source) == baseline and updated != baseline,
        "Check disk identities",
    )
    require(config(image)["digest"] == restored["digest"], "Candidate changed")
    command("qm", "template", image, timeout=120)
    new = config(image)
    layout(new, image, "template", image)
    require(disk_check(new, image) == updated, "Check converted disk")
    print(f"Retained original template {source} SHA256 {baseline}", flush=True)
    print(f"Unassigned candidate template {image} SHA256 {updated}", flush=True)
    return updated


def fresh_clone(source, role, *options):
    vm = command("pvesh", "get", "/cluster/nextid")
    require(
        re.fullmatch("[1-9][0-9]{2,8}", vm) and vm != source, "Expected a new VM ID"
    )
    print(f"Creating {role} {vm} from {source}", flush=True)
    command(
        "qm",
        "clone",
        source,
        vm,
        "--name",
        f"dod-image-{role}-{vm}",
        *options,
        timeout=600,
    )
    return vm


def start_helper(source, media):
    helper = fresh_clone(source, "builder", "--full", "0")
    command(
        "qm",
        "set",
        helper,
        "--onboot",
        "0",
        "--memory",
        "1280",
        "--cores",
        "1",
        "--delete",
        "net0,ipconfig0",
        "--scsi3",
        media + ",media=cdrom",
    )
    # Proxmox appends the new CD drive after processing --boot in one request.
    command("qm", "set", helper, "--boot", "order=scsi0")
    layout(config(helper), helper, "builder", source)
    command("qm", "start", helper, timeout=100)
    return helper


def attach_candidate(source, helper, image):
    target = config(image)
    layout(target, image, "candidate", source)
    disk_check(target, image)
    # Never boot with both copies of the root filesystem attached.
    end = time.monotonic() + 240
    while not ready(helper):
        require(time.monotonic() < end, "Wait for offline cloud-init failed")
        time.sleep(4)
    build_cfg = config(helper, "running")
    layout(build_cfg, helper, "builder", source)
    layout(config(helper, "running", current=True), helper, "builder", source)
    require(config(image)["digest"] == target["digest"], "Candidate changed")
    move(image, target, "scsi0", helper, build_cfg, "scsi1")


def build(source, media, data, baseline):
    helper = start_helper(source, media)
    image = fresh_clone(
        source, "candidate", "--full", "1", "--storage", "local", "--format", "qcow2"
    )
    attach_candidate(source, helper, image)
    for apply in (False, True):
        attached(source, helper, image)
        guest(helper, data, apply)
    finish(source, helper, image, baseline)


def ready(vm):
    try:
        result = json.loads(
            command(
                "qm",
                "guest",
                "exec",
                vm,
                "--timeout",
                "12",
                "--",
                "/bin/bash",
                "-ec",
                "test -f /etc/dod-kiosk-ready && cloud-init status",
                timeout=20,
            )
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False
    return (
        result.get("exitcode") == 0
        and result.get("out-data", "").strip() == "status: done"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Unassigned lab template VMID")
    parser.add_argument(
        "media", help="Reviewed local:iso/NAME.iso with volume label DODUPDATE"
    )
    parser.add_argument("review", type=Path)
    parser.add_argument("fingerprint", help="Approved SHA256 of the package manifest")
    parser.add_argument(
        "--brotli",
        nargs=3,
        metavar=("OLD", "NEW", "SHA256"),
        help="Include one reviewed libbrotli1 update from the same ISO",
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="Allocate and update a new, unassigned template",
    )
    args = parser.parse_args()
    require(
        os.geteuid() == 0
        and re.fullmatch("[1-9][0-9]{2,8}", args.source)
        and re.fullmatch(r"local:iso/[\w.-]+\.iso", args.media),
        "Check manager, template and ISO",
    )
    os.umask(0o077)
    data = review(args.review, args.fingerprint)
    if args.brotli:
        add_brotli(data, *args.brotli)
        print(
            "Brotli",
            data["brotli"]["before"],
            "->",
            data["brotli"]["after"],
            flush=True,
        )
    source = config(args.source)
    layout(source, args.source, "template", args.source)
    media = Path(command("pvesm", "path", args.media))
    require(
        media.is_file()
        and not media.is_symlink()
        and media.stat().st_uid == 0
        and not media.stat().st_mode & 0o022,
        "Unsafe ISO",
    )
    baseline = disk_check(source, args.source)
    print(f"Template {args.source} SHA256 {baseline}", flush=True)
    print("Reviewed package sets", data["before"], "->", data["after"], flush=True)
    if args.build:
        require(config(args.source)["digest"] == source["digest"], "Template changed")
        build(args.source, args.media, data, baseline)


if __name__ == "__main__":
    main()
