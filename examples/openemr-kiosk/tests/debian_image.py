"""Build an unassigned Debian template only from the reviewed offline rehearsal."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
from pathlib import Path

import debian_rehearsal as debian
import kernel_rollback as rollback
from clinic_guests import running
from kernel_rehearsal import images, require

from maintenance import fleet

kernel = debian.kernel
BOOTS = ("patched", "fallback", "restored")
EVIDENCE = (
    "inputs.json",
    *(n + ".json" for n in BOOTS),
    *(n + "-scan.json" for n in BOOTS),
)
MIB = 2**20
VOLUMES = Path("/var/lib/vz/images")


def verify_boots(records, before, after):
    inputs = records[0]
    require(
        set(inputs) == {"debian_report", "kernel_report", "plan", "provider"}
        and all(re.fullmatch(rollback.HEX, value) for value in inputs.values()),
        "Unexpected rollback inputs",
    )
    first = records[1]
    reference = records[4]
    for name, boot, scan in zip(BOOTS, records[1:4], records[4:], strict=True):
        snap = scan["snapshot"]
        previous = name == "fallback"
        require(
            snap == rollback.expected_boot(before, after, previous)
            and fleet.boot_matches_packages(snap) == (not previous)
            and boot["stopped"] is True
            and boot["kernel"] == snap["kernel"]
            and boot["kernel_source"] == snap["kernel_source"]
            and boot["packages"] == len(snap["packages"])
            and boot["provider"] == inputs["provider"]
            and len(boot["boot_files"]) == 5
            and all(re.fullmatch(rollback.HEX, h) for h in boot["boot_files"])
            and boot["boot_files"] == first["boot_files"]
            and scan["inputs"] == reference["inputs"]
            and scan["scan"] == reference["scan"]
            and scan["fixable_by_role"]
            == kernel.fixable_counts(snap, scan["scan"], before)
            and scan["running_kernel"]["fixable"] == scan["fixable_by_role"]["running"],
            "Missing or inconsistent boot evidence for " + name,
        )


def reviewed(args):
    records = rollback.read_records(
        args.boots, args.boot_pin, EVIDENCE, max_bytes=8_000_000
    )
    inputs = records[0]
    require(
        kernel.digest(Path(kernel.offline.__file__).with_name("web.tgz"))
        == inputs["provider"],
        "Different provider",
    )
    document = args.debian / "plan.json"
    # Check the complete pinned record before using any of its fields.
    *_, plan = rollback.read_records(
        args.debian, inputs["debian_report"], debian.FALLBACK_FILES
    )
    review, before, selected = debian.reviewed(
        args.kernel, inputs["kernel_report"], plan["stable"]
    )
    regenerated = debian.manifest(
        inputs["kernel_report"], plan["stable"], selected, inputs["provider"]
    )
    require(
        hashlib.sha256(regenerated.encode()).hexdigest()
        == inputs["plan"]
        == kernel.digest(document),
        "Debian plan changed since rollback",
    )
    guest, after = debian.fallback_inputs(
        args.debian, inputs["debian_report"], review, before, selected, regenerated
    )
    verify_boots(records, before, after)
    rollback.check_source(guest)
    kernel.isolated(guest["vm"], guest["source"], guest["media"], "stopped")
    iso = Path(images.command("pvesm", "path", guest["media"]))
    require(
        iso.resolve(strict=True) == iso
        and iso.is_file()
        and iso.stat().st_uid == 0
        and not iso.stat().st_mode & 0o022
        and kernel.digest(iso) == args.media_pin,
        "Check reviewed media",
    )
    print(
        "Verified signed package indexes, plan, archives, provider, three boots, ISO and source",
        flush=True,
    )
    return guest, before, after, selected, inputs


def space(reserve, extra):
    free = shutil.disk_usage(VOLUMES).free // MIB
    require(
        reserve >= 1 and extra > 0 and free >= reserve + extra,
        "Insufficient space above the configured reserve",
    )
    print(
        "Manager space MiB",
        free,
        "reserve",
        reserve,
        "required headroom",
        extra,
        flush=True,
    )


def source_disk(source, cfg):
    images.layout(cfg, source, "template", source)
    volume = cfg["scsi0"].split(",")[0]
    disk = Path(images.command("pvesm", "path", volume))
    require(
        disk.resolve(strict=True) == disk
        and disk.parent == VOLUMES / source
        and disk.is_file()
        and disk.stat().st_uid == 0
        and not disk.stat().st_mode & 0o222,
        "Check source path and ownership",
    )
    return disk


def preview(source, reserve):
    kernel.idle_manager()
    disk = source_disk(source, images.config(source))
    size = json.loads(
        images.command(
            "qemu-img",
            "measure",
            "--output=json",
            "-O",
            "qcow2",
            str(disk),
            timeout=120,
        )
    )["required"]
    require(
        type(size) is int
        and size > 0
        and int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
        > 2500000,
        "Check source and manager memory",
    )
    # Budget for an uncompressed sparse copy, EFI, helper and guest updates.
    space(reserve, (size + MIB - 1) // MIB + 1152)


def hardware(cfg):
    net = re.fullmatch(
        r"virtio=(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2},(bridge=vmbr[0-9]+)", cfg["net0"]
    )
    require(
        net
        and cfg["machine"] == "virt"
        and cfg["cpu"] == "host"
        and cfg["vga"] == "serial0",
        "Unknown source hardware",
    )
    options = []
    for key in (
        "agent",
        "arch",
        "bios",
        "cpu",
        "machine",
        "memory",
        "cores",
        "serial0",
        "vga",
        "scsihw",
        "onboot",
        "ciupgrade",
        "ipconfig0",
        "nameserver",
        "searchdomain",
    ):
        options += ["--" + key, str(cfg[key])]
    return [
        *options,
        "--net0",
        "virtio," + net[1],
        "--efidisk0",
        "local:0,efitype=4m,pre-enrolled-keys=0,format=qcow2",
        "--scsi2",
        "local:cloudinit,format=qcow2",
    ]


def independent_copy(source, reserve):
    cfg = images.config(source)
    disk = source_disk(source, cfg)
    image = images.command("pvesh", "get", "/cluster/nextid")
    require(
        re.fullmatch("[1-9][0-9]{2,8}", image)
        and image != source
        and not (VOLUMES / image).exists(),
        "Expected a new VM directory",
    )
    print("Allocating empty candidate", image, flush=True)
    images.command(
        "qm",
        "create",
        image,
        "--name",
        "dod-image-candidate-" + image,
        *hardware(cfg),
        timeout=120,
    )
    empty = images.config(image)
    images.layout(empty, image, "candidate", source, attached=True)
    require(
        empty["net0"] != cfg["net0"] and empty["smbios1"] != cfg["smbios1"],
        "Reused VM identity",
    )
    folder = VOLUMES / image
    require(
        folder.resolve(strict=True) == folder
        and folder.stat().st_uid == 0
        and not folder.stat().st_mode & 0o022,
        "Check new VM folder",
    )
    name = f"vm-{image}-disk-1.qcow2"
    target = folder / name
    volume = f"local:{image}/{name}"
    require(
        Path(images.command("pvesm", "path", volume)) == target
        and not target.exists()
        and not target.is_symlink(),
        "Target disk exists",
    )
    # Keep partial output out of the PVE disk namespace. Publish only by
    # exclusive link after an independent logical comparison of every sector.
    private = Path(tempfile.mkdtemp(dir=folder, prefix=".build-"))
    copy = private / "root.qcow2"
    images.command(
        "qemu-img",
        "convert",
        "-f",
        "qcow2",
        "-O",
        "qcow2",
        "-c",
        "-o",
        "compression_type=zstd",
        "-m",
        "2",
        str(disk),
        str(copy),
        timeout=900,
    )
    images.command(
        "qemu-img",
        "compare",
        "-f",
        "qcow2",
        "-F",
        "qcow2",
        str(disk),
        str(copy),
        timeout=600,
    )
    space(reserve, 1152)
    require(
        images.config(image)["digest"] == empty["digest"]
        and images.config(source)["digest"] == cfg["digest"],
        "VM changed during copy",
    )
    os.link(copy, target)
    copy.unlink()
    private.rmdir()
    images.command("qm", "set", image, "--digest", empty["digest"], "--scsi0", volume)
    images.command("qm", "set", image, "--boot", "order=scsi0")
    print(
        "Compared independent root disk, allocated MiB",
        target.stat().st_blocks // 2048,
        flush=True,
    )
    return image


def prepare(guest, args):
    source, media = guest["source"], guest["media"]
    preview(source, args.reserve_mib)
    image = independent_copy(source, args.reserve_mib)
    kernel.idle_manager()
    helper = images.start_helper(source, media)
    images.attach_candidate(source, helper, image)
    images.attached(source, helper, image)
    receipt = {
        "source": source,
        "baseline": guest["baseline"],
        "helper": helper,
        "image": image,
        "media": media,
        "media_pin": args.media_pin,
        "boot_pin": args.boot_pin,
        "builder_config": images.config(helper, "running")["digest"],
        "image_config": images.config(image)["digest"],
    }
    with Path("prepared.json").open("x") as out:
        json.dump(receipt, out, sort_keys=True)
    print(
        "Private prepared.json SHA256", kernel.digest(Path("prepared.json")), flush=True
    )


def read_receipt(name, pin):
    path = Path(name)
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.geteuid()
        and not info.st_mode & 0o077
        and info.st_nlink == 1
        and 0 < info.st_size < 4096,
        "Unsafe build receipt",
    )
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin, "Build receipt changed")
    return json.loads(raw)


def check_attached(receipt, guest, args):
    source = guest["source"]
    helper, image = receipt["helper"], receipt["image"]
    require(
        all(re.fullmatch(r"[1-9][0-9]{2,8}", v) for v in [helper, image])
        and len({source, helper, image, guest["vm"]}) == 4
        and receipt["boot_pin"] == args.boot_pin
        and receipt["media_pin"] == args.media_pin
        and all(receipt[k] == guest[k] for k in ("source", "baseline", "media")),
        "Prepared volumes differ from review",
    )
    require(running() == {helper}, "Expected the isolated helper alone")
    images.attached(source, helper, image)
    cfg = images.config(helper, "running")
    require(
        cfg["scsi3"].split(",")[0] == guest["media"]
        and cfg["digest"] == receipt["builder_config"]
        and images.config(image)["digest"] == receipt["image_config"],
        "Helper, candidate or media changed",
    )
    space(args.reserve_mib, 1152)


def efi_digest(folder, selected):
    name = "grub-efi-arm64-signed"
    archive = folder / debian.archive_name(name, selected[name])
    require(kernel.digest(archive) == selected[name]["sha256"], "Changed EFI archive")
    images_found = []
    with (
        subprocess.Popen(
            ["dpkg-deb", "--fsys-tarfile", archive], stdout=subprocess.PIPE
        ) as proc,
        tarfile.open(fileobj=proc.stdout, mode="r|") as stream,
    ):
        for row in stream:
            if row.name == "./usr/lib/grub/arm64-efi-signed/grubaa64.efi.signed":
                require(
                    row.isfile() and 0 < row.size < 16_000_000, "Unexpected EFI binary"
                )
                images_found.append(
                    hashlib.sha256(stream.extractfile(row).read()).hexdigest()
                )
        require(
            proc.wait(timeout=30) == 0 and len(images_found) == 1,
            "Expected a single Arm64 GRUB program",
        )
    return images_found[0]


def transaction(before, after, selected, efi):
    return {
        "before": before["kernel"],
        "after": after["kernel"],
        "hook": kernel.digest(Path(images.__file__).with_name("first-boot")),
        "hashes": {name: row["sha256"] for name, row in selected.items()},
        "debian": {
            "efi": efi,
            "archives": {
                debian.archive_name(name, row): row["sha256"]
                for name, row in selected.items()
            },
            "before": before["packages"],
            "after": after["packages"],
            "kernels": [before["kernel"], after["kernel"]],
            "browser": after["packages"]["chromium"],
        },
    }


def install(args, guest, before, after, selected):
    pin = args.check or args.apply or args.finish_menu
    receipt = read_receipt("prepared.json", pin)
    efi = efi_digest(args.debian / "archives", selected)
    print("Signed EFI program SHA256", efi, flush=True)
    data = transaction(before, after, selected, efi)
    helper, image = receipt["helper"], receipt["image"]
    if args.finish_menu:
        require(
            read_receipt("started.json", pin) == receipt,
            "Inspect the incomplete transaction",
        )
        data["finish_menu"] = True
    check_attached(receipt, guest, args)
    images.guest(helper, data, False)
    if args.check:
        return
    check_attached(receipt, guest, args)
    if not args.finish_menu:
        with Path("started.json").open("x") as log:
            json.dump(receipt, log, sort_keys=True)
    images.guest(helper, data, True)
    digest = images.finish(guest["source"], helper, image, guest["baseline"])
    with Path("candidate.json").open("x") as log:
        json.dump(
            {
                "prepared": pin,
                "efi": efi,
                "image": image,
                "sha256": digest,
                "boot_pin": args.boot_pin,
            },
            log,
            sort_keys=True,
        )
    print(
        "Private candidate.json SHA256",
        kernel.digest(Path("candidate.json")),
        flush=True,
    )


def prove_candidate(args, guest, before, after, selected, inputs):
    candidate = read_receipt("candidate.json", args.prove)
    receipt = read_receipt("prepared.json", candidate["prepared"])
    image = candidate["image"]
    require(
        re.fullmatch(r"[1-9][0-9]{2,8}", image)
        and receipt["image"] == image
        and image not in {guest["vm"], guest["source"], receipt["helper"]}
        and all(receipt[key] == guest[key] for key in ("baseline", "media", "source"))
        and receipt["boot_pin"] == candidate["boot_pin"] == args.boot_pin
        and receipt["media_pin"] == args.media_pin
        and candidate["efi"] == efi_digest(args.debian / "archives", selected),
        "Different candidate or EFI release",
    )
    current = {
        "source": image,
        "media": guest["media"],
        "baseline": candidate["sha256"],
        "efi": candidate["efi"],
    }
    kernel.idle_manager()
    cfg = images.config(image)
    require(cfg["name"] == "dod-image-candidate-" + image, "Different template")
    rollback.check_source(current)
    space(args.reserve_mib, 640)
    require(
        shutil.disk_usage(VOLUMES).free > 10 * 2**30
        and int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
        > 2500000,
        "Check manager disk and RAM before testing",
    )
    out = Path("proof")
    out.mkdir(mode=0o700)
    (out / "inputs.json").write_text(
        json.dumps({"candidate": args.prove, **inputs}, sort_keys=True)
    )
    current["vm"] = kernel.new_offline_clone(image, guest["media"])
    (out / "guest.json").write_text(json.dumps(current, sort_keys=True))
    inventories = rollback.rehearse(
        current, before, after, inputs["provider"], out, reserve_mib=args.reserve_mib
    )
    rollback.check_source(guest)
    kernel.scan_snapshots(inventories, before, out)
    print(
        "PASS new template and signed EFI paths through three boots. Retain offline for review.",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("debian", type=Path)
    parser.add_argument("boots", type=Path)
    parser.add_argument("boot_pin")
    parser.add_argument("media_pin")
    parser.add_argument("--reserve-mib", required=True, type=int)
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--prepare",
        action="store_true",
        help="Make an independent copy and attach it to a fresh networkless helper",
    )
    action.add_argument(
        "--check",
        metavar="PREPARED_SHA",
        help="Verify the unbooted disk and simulate the exact transaction read-only",
    )
    action.add_argument(
        "--apply",
        metavar="PREPARED_SHA",
        help="Repeat verification, install and seal a new offline template",
    )
    action.add_argument(
        "--finish-menu",
        metavar="PREPARED_SHA",
        help="Recover a fully installed disk only if just its original GRUB menu remains",
    )
    action.add_argument(
        "--prove",
        metavar="CANDIDATE_SHA",
        help="Boot one new disconnected clone and verify EFI, fallback, automatic return, Flutter and cleanup",
    )
    args = parser.parse_args()
    os.umask(0o077)
    require(
        os.geteuid() == 0
        and Path.cwd().stat().st_uid == 0
        and not Path.cwd().stat().st_mode & 0o077
        and re.fullmatch(rollback.HEX, args.boot_pin)
        and re.fullmatch(rollback.HEX, args.media_pin),
        "Use private manager runner and reviewed fingerprints",
    )
    with open("/run/dod-clinic-guests.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        guest, before, after, selected, inputs = reviewed(args)
        if args.prove is not None:
            prove_candidate(args, guest, before, after, selected, inputs)
            return
        require(
            not Path("candidate.json").exists()
            and (not Path("started.json").exists() or args.finish_menu),
            "Inspect prior installation before proceeding",
        )
        if any(v is not None for v in (args.check, args.apply, args.finish_menu)):
            require(
                bool(args.check or args.apply or args.finish_menu),
                "Missing prepared digest",
            )
            install(args, guest, before, after, selected)
            return
        require(not Path("prepared.json").exists(), "Check prior build")
        if args.prepare:
            prepare(guest, args)
        else:
            preview(guest["source"], args.reserve_mib)


if __name__ == "__main__":
    main()
