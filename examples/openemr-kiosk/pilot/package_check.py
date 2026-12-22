"""Read assigned desktops via the local Proxmox guest agent. No SSH login or VM wake."""

import argparse
import fcntl
import inspect
import json
import os
import subprocess
import sys
import time

from maintenance import fleet, guest
from maintenance.identity import asset
from pilot import deployment, manager, targets

# Send the inventory routine only. A guest without authenticated image
# provenance may be monitored but cannot qualify for a replacement.
HEADER = """
import json,platform,re,socket,subprocess,sys
from pathlib import Path
ROOT=Path('/etc/dod-kiosk')
sys.path.insert(0,'/usr/local/lib/dod-kiosk')
import deployment
"""
READ = """
cfg=deployment.load(Path('/usr/local/lib/dod-kiosk/deployment.json'),owner=0)
if (cfg.fingerprint()!=expected['profile'] or cfg.guest!=socket.gethostname()
        or (ROOT/'asset').read_text().strip()!=expected['asset']
        or Path('/sys/class/dmi/id/product_uuid').read_text().strip().lower()!=expected['uuid']):
    sys.exit(1)
print(json.dumps(desktop_inventory(expected['asset'],allow_unlabelled=True)))
"""


def collect(desk, op, *, profile=None):
    fleet.require(op == "inventory" and desk.provider == "proxmox", "Inventory only")
    site = deployment.load(deployment.MANAGER, owner=0)
    fleet.require(
        profile is None or profile == site.fingerprint(), "Unexpected deployment"
    )
    label = site.for_desk(desk).desktop
    cfg, provider, _ = targets.resolve(site, label, expected=desk)
    return read_guest(cfg, provider, desk)


def read_guest(cfg, provider, desk):
    cfg.require_desk(desk)
    status = provider.api.request("GET", desk.path + "/status/current")["status"]
    fleet.require(status == "running", "Desktop asleep")
    return guest_inventory(cfg, desk)


def guest_inventory(cfg, desk):
    """Read one already verified, running clone. The guest checks all pins again."""
    cfg.require_desk(desk)
    key = asset(desk)
    expected = {"asset": key, "profile": cfg.fingerprint(), "uuid": desk.uuid}
    script = (
        HEADER
        + inspect.getsource(guest.inventory)
        + inspect.getsource(guest.efi_grub)
        + inspect.getsource(guest.desktop_inventory)
        + "\nexpected="
        + repr(expected)
        + "\n"
        + READ
    )
    raw = subprocess.check_output(
        [
            "qm",
            "guest",
            "exec",
            str(cfg.vmid),
            "--timeout",
            "35",
            "--",
            "/usr/bin/python3",
            "-B",
            "-c",
            script,
        ],
        timeout=45,
        stderr=subprocess.DEVNULL,
    )
    result = json.loads(raw)
    fleet.require(
        result.get("exited") == 1
        and result.get("exitcode") == 0
        and result.get("out-truncated") == 0
        and not result.get("err-data"),
        "Incomplete agent response",
    )
    return fleet.parse_response(result["out-data"], key, "inventory")


def checked_report(desk, last, now):
    key = asset(desk)
    report = fleet.load(fleet.STATE / (key + ".json"))
    snap = report["snapshot"]
    fleet.require(
        snap["asset"] == key
        and fleet.fingerprint(report) == report["fingerprint"]
        and ("scanned" not in last or last["scanned"].get(key) == report["fingerprint"])
        and 0 < report["collected"] <= report["checked"] <= last["checked"] <= now
        and type(report["live"]) is bool
        and (not report["live"] or report["collected"] == report["checked"]),
        "Incomplete advisory state",
    )
    return report


def assigned(site, label=None):
    if label is not None:
        _, _, desk = targets.resolve(site, label)
        return {asset(desk): desk}
    desks = {}
    for member, desk in targets.assignments(site).values():
        manager.checked_provider(member, desk)
        desks[asset(desk)] = desk
    return desks


def kernel_counts(reports):
    """Keep fallback kernels in totals while distinguishing the booted revision."""
    tracked = matches = fixes = 0
    for report in reports:
        snap = report["snapshot"]
        running = snap.get("kernel_source")
        if (
            not running
            or ["linux", running] not in snap["sources"]
            or "linux" in report["unmatched_sources"]
        ):
            continue
        tracked += 1
        for f in report["findings"]:
            if f["source"] == "linux" and f["installed"] == running:
                matches += int(f["known_exploited"])
                fixes += bool(f["fixed"])
    return {
        "kernels_tracked": tracked,
        "running_kernel_kev": matches,
        "running_kernel_fixable": fixes,
    }


def status(profile, label=None):
    """Report only counts and oldest timestamps. Never return identity or inventory."""
    site = deployment.load(deployment.MANAGER, owner=0)
    fleet.require(site.fingerprint() == profile, "Unexpected deployment")
    desks = assigned(site, label)
    last = fleet.load(fleet.STATE / "refresh.json")
    notices = fleet.load(fleet.STATE / "upstream.json")
    now = int(time.time())
    fleet.require(
        last["complete"] is True
        and 0 < notices["checked"] <= now
        and (not site.additional_desktops or "scanned" in last)
        and (
            label is not None
            or "scanned" not in last
            or last["scanned"].keys() == desks.keys()
        ),
        "Incomplete advisory state",
    )
    reports = [checked_report(d, last, now) for d in desks.values()]
    kernels = kernel_counts(reports)
    checked = min(r["checked"] for r in reports)
    collected = min(r["collected"] for r in reports)
    live = sum(r["live"] for r in reports)
    arm64 = [r["snapshot"] for r in reports if r["snapshot"]["architecture"] == "arm64"]
    overdue = now - checked >= 26 * 3600 or now - notices["checked"] >= 7 * 3600
    timers = {}
    for op in ("watch", "refresh"):
        name = "dod-pilot-audit@" + op

        def prop(unit, field):
            return subprocess.check_output(
                ["systemctl", "show", "--value", "-p", field, unit],
                text=True,
                timeout=4,
            ).strip()

        timers[op] = (
            prop(name + ".timer", "ActiveState") == "active"
            and prop(name + ".timer", "UnitFileState") == "enabled"
            and prop(name + ".service", "Result") == "success"
        )
    return {
        "timers": timers,
        **kernels,
        "kernel_selections_matched": sum(
            fleet.boot_matches_packages(r["snapshot"]) for r in reports
        ),
        "arm64_desktops": len(arm64),
        "efi_grub_matched": sum(fleet.efi_matches_packages(snap) for snap in arm64),
        "overdue": overdue,
        "desktops": len(reports),
        "live_inventories": live,
        "live": live == len(reports),
        "packages_checked": checked,
        "inventory_collected": collected,
        "inventory_overdue": now - collected >= 26 * 3600,
        "kev_matches": sum(r["known_exploited"] for r in reports),
        "fixable_matches": sum(r["fixable"] for r in reports),
        "reboot_pending": any(r["snapshot"]["reboot"] for r in reports),
        "release_labelled": all(
            r["snapshot"]["release"] != "unlabelled" for r in reports
        ),
        "upstream_checked": notices["checked"],
        "upstream_tracked": len(notices["notices"]),
        "upstream_changed": notices["changed"],
        "review": bool(
            notices["changed"]
            or (label is None and last["alerts"])
            or kernels["kernels_tracked"] != len(reports)
            or any(fleet.needs_review(r) for r in reports)
        ),
    }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("watch", "refresh", "collect", "status"))
    parser.add_argument("profile", nargs="?")
    parser.add_argument("--desktop")
    args = parser.parse_args()
    if args.action in ("watch", "refresh") and (
        args.desktop is not None or args.profile is not None
    ):
        parser.error("Scheduled checks always cover the whole deployment")
    if args.action == "status" and not args.profile:
        parser.error("Status requires the deployed site fingerprint")
    with (fleet.STATE / "lock").open("a") as lock:
        if args.action == "status":
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            print(json.dumps(status(args.profile, args.desktop), sort_keys=True))
            return 0
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == "watch":
            return fleet.watch()
        site = deployment.load(deployment.MANAGER, owner=0)
        if args.action == "collect":
            fleet.require(
                args.profile is None or args.profile == site.fingerprint(),
                "Unexpected deployment",
            )
            member, provider, desk = targets.resolve(site, args.desktop)
            snap = read_guest(member, provider, desk)
            print(
                "Packages",
                len(snap["packages"]),
                "sources",
                len(snap["sources"]),
                "identified kernel",
                bool(snap["kernel_source"]),
            )
            return 0
        profile = site.fingerprint()
        return fleet.refresh(
            lambda desk, op: collect(desk, op, profile=profile), assets=assigned(site)
        )


if __name__ == "__main__":
    sys.exit(main())
