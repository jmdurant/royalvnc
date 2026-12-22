"""Exercise a one-boot fallback and return to the patched kernel on an offline clone."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import tempfile
from pathlib import Path

import kernel_rehearsal as kernel
from kernel_rehearsal import images, offline, require

HEX = r"[0-9a-f]{64}"
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
FILES = ("review.json", "before.json", "after.json")


def read_records(folder, fingerprint, names, *, max_bytes=1_000_000):
    info = folder.lstat()
    require(
        folder.resolve() == folder
        and stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and not info.st_mode & 0o077,
        "Use the private kernel report folder",
    )
    contents = []
    for name in names:
        path = folder / name
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and not info.st_mode & 0o077
            and info.st_nlink == 1
            and 0 < info.st_size < max_bytes,
            "Untrusted kernel report",
        )
        contents.append(path.read_bytes())
    hashes = "".join(
        hashlib.sha256(data).hexdigest() + "  " + name + "\n"
        for data, name in zip(contents, names, strict=True)
    )
    require(
        hashlib.sha256(hashes.encode()).hexdigest() == fingerprint,
        "Review report digest",
    )
    return tuple(map(json.loads, contents))


def validate_target(review, before, after):
    require(
        all(re.fullmatch(r"[1-9][0-9]{2,8}", review[key]) for key in ("vm", "source"))
        and review["source"] != review["vm"]
        and re.fullmatch(HEX, review["baseline"])
        and re.fullmatch(r"local:iso/kernel-[0-9a-f]{16}\.iso", review["media"])
        and re.fullmatch(kernel.ABI, before["kernel"])
        and re.fullmatch(kernel.ABI, after["kernel"])
        and before["kernel"] != after["kernel"],
        "Invalid kernel rehearsal inputs",
    )


def read_review(folder, fingerprint):
    review, before, after = read_records(folder, fingerprint, FILES)
    validate_target(review, before, after)
    kernel.expected_delta(before, after, review["review"])
    return review, before, after


def expected_boot(before, after, fallback):
    # The installed set stays upgraded, even during a one-boot fallback.
    return (
        after | {k: before[k] for k in ("kernel", "kernel_source")}
        if fallback
        else after
    )


MENU = r"""
stopped
cfg=/boot/grub/grub.cfg
env=/boot/grub/grubenv
[[ -f $cfg && ! -L $cfg && -f $env && ! -L $env && $(stat -c %s "$env") == 1024 ]]
[[ $(findmnt -nro FSTYPE -T "$env") == ext4 ]]
grub-script-check "$cfg"
settings=$(grub-editenv "$env" list)
[[ -z $settings || $settings == next_entry= ]]
cat /proc/sys/kernel/random/boot_id
for item in "$cfg" /boot/{vmlinuz,initrd.img}-{"$updated","$fallback"}; do
    [[ -s $item && ! -L $item ]]
    sha256sum "$item" | cut -c1-64
done
awk '
$1=="set" && ($2 ~ /^default=/ || $2 ~ /^next_entry=/) {print $1,$2}
$1=="save_env" && $2=="next_entry" {print $1,$2}
$1=="menuentry" || $1=="submenu" {print $1,$(NF-1)}
$1=="linux" || $1=="initrd" {print $1,$2}
' "$cfg"
"""


def menu_entry(lines, updated, fallback):
    """Use menu IDs. A recovery shell or a similarly named kernel is not a fallback."""
    require(
        re.fullmatch(kernel.ABI, updated)
        and re.fullmatch(kernel.ABI, fallback)
        and updated != fallback,
        "Unexpected kernel names",
    )
    expected = [
        'set default="${next_entry}"',
        "set next_entry=",
        "save_env next_entry",
        'set default="0"',
    ]
    require(
        lines[:4] == expected
        and not any(line.startswith(("set ", "save_env ")) for line in lines[4:]),
        "Unexpected GRUB defaults",
    )
    first = re.fullmatch(
        r"menuentry 'gnulinux-simple-(" + UUID + r")'",
        lines[4] if len(lines) > 4 else "",
    )
    require(first, "Unexpected default boot entry")
    suffix = first[1]
    group = "gnulinux-advanced-" + suffix
    child = f"gnulinux-{fallback}-advanced-{suffix}"

    def paths(abi):
        return ["linux /boot/vmlinuz-" + abi, "initrd /boot/initrd.img-" + abi]

    parent = f"submenu '{group}'"
    entry = f"menuentry '{child}'"
    require(
        lines[5:8] == [*paths(updated), parent]
        and lines.count(parent) == 1
        and lines.count(entry) == 1,
        "Unexpected kernel menu or submenu",
    )
    index = lines.index(entry)
    require(
        index > 7
        and lines[index + 1 : index + 3] == paths(fallback)
        and not any(row.startswith("submenu ") for row in lines[8:index]),
        "Unexpected fallback entry",
    )
    return group + ">" + child


def boot_state(vm, updated, fallback):
    script = f"updated={shlex.quote(updated)}\nfallback={shlex.quote(fallback)}\n"
    rows = offline.run(
        vm, script + MENU, label="GRUB boot entries and consumed one-shot setting"
    )
    require(
        len(rows) > 6
        and re.fullmatch(UUID, rows[0])
        and all(re.fullmatch(HEX, h) for h in rows[1:6]),
        "Missing boot evidence",
    )
    return rows[0], tuple(rows[1:6]), menu_entry(rows[6:], updated, fallback)


def select_once(vm, digest, entry):
    require(
        re.fullmatch(HEX, digest)
        and re.fullmatch(
            r"gnulinux-advanced-"
            + UUID
            + r">gnulinux-"
            + kernel.ABI
            + r"-advanced-"
            + UUID,
            entry,
        ),
        "Invalid boot selection",
    )
    offline.run(
        vm,
        "entry="
        + shlex.quote(entry)
        + "\nexpected="
        + digest
        + "\n"
        + r"""
stopped
[[ $(sha256sum /boot/grub/grub.cfg | cut -c1-64) == "$expected" ]]
current=$(grub-editenv - list)
[[ -z $current || $current == next_entry= ]]
grub-reboot "$entry"
[[ $(grub-editenv - list) == "next_entry=$entry" ]]
[[ $(sha256sum /boot/grub/grub.cfg | cut -c1-64) == "$expected" ]]
""",
        label="one-time normal kernel selection",
    )


def desktop(vm, label, provider):
    require(
        kernel.digest(Path(offline.__file__).with_name("web.tgz")) == provider,
        "Wrong Customizer release",
    )
    identity = offline.run(vm, offline.PREPARE)
    try:
        require(
            len(identity) == 3 and all(re.fullmatch(HEX, v) for v in identity),
            "Invalid clone identity",
        )
        offline.stage_provider(vm)
        offline.run(vm, offline.START)
        (session,) = offline.measure([vm], label, memory=True)
        return identity, session
    finally:
        offline.run(vm, offline.CLEANUP)
        print(
            "PASS browser profile, grant, listeners and runtime files cleared",
            flush=True,
        )


def check_source(review):
    source = review["source"]
    cfg = images.config(source)
    images.layout(cfg, source, "template", source)
    require(
        images.disk_check(cfg, source) == review["baseline"], "Source template changed"
    )


def verify_efi(vm, expected):
    require(re.fullmatch(HEX, expected), "Invalid EFI digest")
    result = offline.run(
        vm,
        r"""
stopped
[[ $(findmnt -no SOURCE /boot/efi) == /dev/sda15 && $(findmnt -no FSTYPE /boot/efi) == vfat ]]
cmp /usr/lib/grub/arm64-efi/normal.mod /boot/grub/arm64-efi/normal.mod
cmp /usr/lib/shim/shimaa64.efi.signed /boot/efi/EFI/BOOT/BOOTAA64.EFI
cmp /usr/lib/shim/shimaa64.efi.signed /boot/efi/EFI/debian/shimaa64.efi
for path in /boot/efi/EFI/{BOOT,debian}/grubaa64.efi /usr/lib/grub/arm64-efi-signed/grubaa64.efi.signed; do
  sha256sum "$path" | cut -c1-64
done
""",
        label="installed EFI programs",
    )
    require(result == [expected] * 3, "EFI program differs from signed package")


def rehearse(review, before, after, provider, out, *, reserve_mib=0):
    vm, source, media = (review[k] for k in ("vm", "source", "media"))
    boots = set()
    sessions = set()
    observed = {}
    evidence = None
    for index, label in enumerate(("patched", "fallback", "restored")):
        kernel.idle_manager()
        require(
            shutil.disk_usage("/var/lib/vz").free
            > max(10 * 2**30, (reserve_mib + 512) * 2**20)
            and int(
                Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]
            )
            > 2500000,
            "Check manager disk and memory",
        )
        kernel.isolated(vm, source, media, "stopped")
        print("Starting", vm, label, flush=True)
        images.command("qm", "start", vm, timeout=110)
        offline.wait_for_pair([vm], timeout=360)
        kernel.isolated(vm, source, media, "running")
        expected = expected_boot(before, after, index == 1)
        require(
            (snapshot := kernel.image_inventory.collect(vm)) == expected,
            "Unexpected boot or package changes",
        )
        if "efi" in review:
            verify_efi(vm, review["efi"])
            print(
                "PASS signed GRUB payload in both EFI paths and installed module",
                flush=True,
            )
        boot, hashes, entry = boot_state(vm, after["kernel"], before["kernel"])
        require(boot not in boots, "Boot ID repeated")
        boots.add(boot)
        host = offline.check_browser(vm, after["packages"]["chromium"])
        print(
            "PASS",
            label,
            "booted",
            expected["kernel"],
            "with unchanged packages and no pending override",
            flush=True,
        )
        stable = (hashes, entry, host)
        require(
            evidence is None or stable == evidence[:3],
            "Boot files or guest key changed",
        )
        identity, session = desktop(vm, label, provider)
        require(
            len(set(session)) == 2 and sessions.isdisjoint(session),
            "Browser session reused",
        )
        sessions.update(session)
        require(evidence is None or identity == evidence[3], "Clone identity changed")
        evidence = (*stable, identity)
        require(
            boot_state(vm, after["kernel"], before["kernel"]) == (boot, hashes, entry)
            and kernel.image_inventory.collect(vm) == expected,
            "Guest changed during browser exercise",
        )
        kernel.isolated(vm, source, media, "running")
        if index == 0:
            select_once(vm, hashes[0], entry)
            print("Verified single-use GRUB fallback selection", flush=True)
        kernel.stop_clone(vm, source, media)
        observed[label] = snapshot
        with (out / (label + ".json")).open("x") as log:
            json.dump(
                {
                    "kernel": expected["kernel"],
                    "kernel_source": expected["kernel_source"],
                    "packages": len(expected["packages"]),
                    "boot_files": hashes,
                    **({"efi": review["efi"]} if "efi" in review else {}),
                    "provider": provider,
                    "stopped": True,
                },
                log,
                sort_keys=True,
            )
    check_source(review)
    print(
        "PASS patched, previous and restored kernel boots with Flutter, fresh sessions, unchanged template and stopped clone",
        flush=True,
    )
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument(
        "fingerprint",
        help="SHA-256 of the ordered sha256sum manifest of review, before and after",
    )
    parser.add_argument("provider", help="Reviewed Customizer web.tgz SHA-256")
    parser.add_argument(
        "--rehearse",
        action="store_true",
        help="Boot the retained offline clone three times",
    )
    args = parser.parse_args()
    os.umask(0o077)
    require(
        os.geteuid() == 0 and re.fullmatch(HEX, args.provider),
        "Run as root with the reviewed provider digest",
    )
    review, before, after = read_review(args.report, args.fingerprint)
    require(
        kernel.package_set(kernel.signed_index(), review["review"]["version"])
        == review["review"],
        "Signed kernel review mismatch",
    )
    require(
        kernel.digest(Path(offline.__file__).with_name("web.tgz")) == args.provider,
        "Provider mismatch",
    )
    with open("/run/dod-clinic-guests.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        kernel.idle_manager()
        kernel.isolated(review["vm"], review["source"], review["media"], "stopped")
        check_source(review)
        print("Verified offline clone, source, provider and kernel reports", flush=True)
        if args.rehearse:
            out = Path(tempfile.mkdtemp(dir="/root", prefix="dod-rollback-report."))
            print("Private results", out, flush=True)
            rehearse(review, before, after, args.provider, out)


if __name__ == "__main__":
    main()
