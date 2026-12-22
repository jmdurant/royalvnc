"""Review and exercise signed Debian point and security updates on a new offline VM."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

import kernel_rehearsal as kernel
import kernel_rollback as rollback
from kernel_rehearsal import images, offline, require


def selection(installed, rows, release, compare):
    """Only upgrade existing guest binaries. The kernel ABI is the sole addition."""
    installed_by_name = {}
    for pkg in installed:
        name = pkg.removesuffix(":arm64")
        require(
            re.fullmatch("[a-z0-9][a-z0-9+.-]+", name)
            and name not in installed_by_name,
            "Ambiguous guest package",
        )
        installed_by_name[name] = pkg
    picked = {}
    for row in rows:
        name = row["Package"]
        if (
            name not in installed_by_name
            or name.startswith("linux-image-")
            or row["Architecture"] not in ("arm64", "all")
        ):
            continue
        binary = installed_by_name[name]
        version = row["Version"]
        require(
            re.fullmatch(r"[0-9][a-zA-Z0-9.:+~-]*", version)
            and (":" not in binary or row["Architecture"] == "arm64"),
            "Invalid binary record",
        )
        if compare(version, installed[binary]) <= 0:
            continue
        require(
            re.fullmatch(rollback.HEX, row["SHA256"])
            and 0 < int(row["Size"]) < 180_000_000,
            "Invalid Debian archive",
        )
        candidate = {
            "binary": binary,
            "from": installed[binary],
            "to": version,
            "arch": row["Architecture"],
            "sha256": row["SHA256"],
        }
        if name in picked:
            order = compare(version, picked[name]["to"])
            require(
                order != 0 or candidate == picked[name], "Conflicting signed packages"
            )
            if order <= 0:
                continue
        picked[name] = candidate
    for name, sha in release["hashes"].items():
        require(
            (name == kernel.META) == (name in installed)
            and (
                name != kernel.META or compare(release["version"], installed[name]) > 0
            ),
            "Expected exactly one new cloud kernel",
        )
        picked[name] = {
            "binary": name,
            "from": installed.get(name),
            "to": release["version"],
            "arch": "arm64",
            "sha256": sha,
        }
    return picked


def reviewed(folder, pin, stable):
    import apt_pkg

    review, before, _ = rollback.read_review(folder, pin)
    require(
        re.fullmatch(rollback.HEX, stable), "Expected reviewed Debian point release"
    )
    security = kernel.signed_index()
    release = kernel.package_set(security, review["review"]["version"])
    require(release == review["review"], "Kernel review differs")
    packages = {p.removesuffix(":arm64") for p in before["packages"]}
    base = kernel.signed_index(stable_digest=stable, packages=packages)
    selected = selection(
        before["packages"], base + security, release, apt_pkg.version_compare
    )
    return review, before, selected


def archive_name(name, row):
    return f"{name}_{row['to'].replace(':', '%3a')}_{row['arch']}.deb"


def verify_archives(folder, selected, *, cache=False):
    files = {}
    for name, row in selected.items():
        path = folder / archive_name(name, row)
        require(
            path.is_file()
            and path.resolve() == path
            and kernel.digest(path) == row["sha256"],
            f"Missing or changed archive for {name}",
        )
        files[path.name] = row["sha256"]
    require(
        cache or {x.name for x in folder.iterdir()} == set(files),
        "Unexpected package media",
    )
    return files


def check_delta(before, after, selected, release):
    packages = before["packages"] | {v["binary"]: v["to"] for v in selected.values()}
    require(
        after["packages"] == packages
        and after["kernel"] == release["abi"]
        and after["kernel_source"] == release["version"]
        and not after["reboot"]
        and "linux-image-" + before["kernel"] in packages,
        "Unexpected OS changes, booted kernel or reboot state",
    )


def manifest(pin, stable, selected, provider):
    return (
        json.dumps(
            {
                "report": pin,
                "stable": stable,
                "packages": selected,
                "provider": provider,
            },
            sort_keys=True,
            indent=2,
        )
        + "\n"
    )


def rehearse(review, before, selected, cache, provider, document):
    source = review["source"]
    out = Path(tempfile.mkdtemp(dir="/root", prefix="dod-debian-report."))
    print("Private update results", out, flush=True)
    (out / "plan.json").write_text(document)
    folder = out / "archives"
    folder.mkdir(mode=0o700)
    for name, row in selected.items():
        filename = archive_name(name, row)
        shutil.copyfile(cache / filename, folder / filename)
    vm, media, files = kernel.prepare(
        source, review["baseline"], folder, selected, verify_archives=verify_archives
    )
    (out / "guest.json").write_text(
        json.dumps(dict(review, vm=vm, media=media), sort_keys=True)
    )
    images.command("qm", "start", vm, timeout=110)
    release = review["review"]
    kernel.stage(
        vm,
        source,
        media,
        files,
        release,
        out,
        expected=before,
        updates=selected.keys() - release["hashes"].keys(),
    )
    kernel.stop_clone(vm, source, media)
    kernel.idle_manager()
    images.command("qm", "start", vm, timeout=110)
    offline.wait_for_pair([vm], timeout=360)
    kernel.isolated(vm, source, media, "running")
    after = kernel.image_inventory.collect(vm)
    check_delta(before, after, selected, release)
    (out / "after.json").write_text(json.dumps(after, sort_keys=True))
    rollback.boot_state(vm, after["kernel"], before["kernel"])
    offline.check_browser(vm, after["packages"]["chromium"])
    rollback.desktop(vm, "updated", provider)
    require(
        kernel.image_inventory.collect(vm) == after,
        "Unexpected package changes after startup",
    )
    kernel.stop_clone(vm, source, media)
    rollback.check_source(review)
    kernel.report(before, after, out)
    print(
        "PASS offline Debian update, matching boot and browser, source retained. No promotion.",
        flush=True,
    )


FALLBACK_FILES = ("guest.json", "before.json", "after.json", "plan.json")


def fallback_inputs(folder, pin, review, before, selected, document):
    """Bind the full Debian upgrade to its original kernel rehearsal and plan."""
    guest, original, after, plan = rollback.read_records(folder, pin, FALLBACK_FILES)
    rollback.validate_target(guest, original, after)
    require(
        guest == dict(review, vm=guest["vm"], media=guest["media"])
        and guest["vm"] != review["vm"]
        and guest["media"] != review["media"]
        and original == before
        and plan == json.loads(document),
        "Debian clone, source inventory or approved plan mismatch",
    )
    check_delta(before, after, selected, review["review"])
    verify_archives(folder / "archives", selected)
    return guest, after


def fallback(args, review, before, selected, document):
    folder, pin = args.fallback
    guest, after = fallback_inputs(
        Path(folder), pin, review, before, selected, document
    )
    with open("/run/dod-clinic-guests.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        kernel.idle_manager()
        kernel.isolated(guest["vm"], guest["source"], guest["media"], "stopped")
        rollback.check_source(guest)
        print("Verified Debian clone, template, reviews, plan and archives", flush=True)
        if not args.rehearse:
            return
        out = Path(tempfile.mkdtemp(dir="/root", prefix="dod-debian-fallback."))
        print("Private results", out, flush=True)
        (out / "inputs.json").write_text(
            json.dumps(
                {
                    "kernel_report": args.fingerprint,
                    "debian_report": pin,
                    "plan": args.rehearse,
                    "provider": args.provider,
                },
                sort_keys=True,
            )
        )
        observed = rollback.rehearse(guest, before, after, args.provider, out)
    kernel.scan_snapshots(observed, before, out)
    print(
        "PASS Debian fallback and return with three verified inventories. No promotion.",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("fingerprint")
    parser.add_argument("stable", help="SHA-256 of the Debian stable InRelease file")
    parser.add_argument("provider", help="SHA-256 of the verified Customizer archive")
    parser.add_argument("--cache", type=Path, default=Path("/var/cache/apt/archives"))
    parser.add_argument(
        "--rehearse",
        metavar="PLAN_SHA256",
        help="Run the exact plan on a new clone or exercise the specified fallback clone",
    )
    parser.add_argument(
        "--fallback",
        nargs=2,
        metavar=("DEBIAN_REPORT", "DEBIAN_PIN"),
        help="Verify the existing Debian clone and optionally exercise one fallback boot",
    )
    args = parser.parse_args()
    os.umask(0o077)
    require(
        os.geteuid() == 0
        and args.cache.is_absolute()
        and kernel.digest(Path(offline.__file__).with_name("web.tgz")) == args.provider,
        "Check provider and cache on the manager",
    )
    review, before, selected = reviewed(args.report, args.fingerprint, args.stable)
    document = manifest(args.fingerprint, args.stable, selected, args.provider)
    digest = hashlib.sha256(document.encode()).hexdigest()
    if args.rehearse is not None:
        require(args.rehearse == digest, "Debian update plan changed")
    if args.fallback:
        fallback(args, review, before, selected, document)
        return
    if not args.rehearse:
        print(document, end="")
        print("Review SHA256", digest, flush=True)
        return
    verify_archives(args.cache, selected, cache=True)
    with open("/run/dod-clinic-guests.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        kernel.idle_manager()
        rehearse(review, before, selected, args.cache, args.provider, document)


if __name__ == "__main__":
    main()
