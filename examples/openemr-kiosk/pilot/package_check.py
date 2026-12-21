"""Read the assigned desktop via the local Proxmox guest agent. No SSH login or VM wake."""

import fcntl
import inspect
import json
import os
import subprocess
import sys
import time

from maintenance import fleet, guest
from maintenance.identity import asset
from pilot import deployment, manager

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
print(json.dumps(dict(asset=expected['asset'],**inventory(allow_unlabelled=True))))
"""


def collect(desk, op):
    fleet.require(op == "inventory" and desk.provider == "proxmox", "Inventory only")
    cfg = deployment.load(deployment.MANAGER, owner=0)
    provider, assigned = manager.target(cfg)
    fleet.require(cfg.assignment == "https" and desk == assigned, "Unexpected desk")
    status = provider.api.request("GET", desk.path + "/status/current")["status"]
    fleet.require(status == "running", "Desktop asleep")
    key = asset(desk)
    expected = {"asset": key, "profile": cfg.fingerprint(), "uuid": desk.uuid}
    script = (
        HEADER
        + inspect.getsource(guest.inventory)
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
    return fleet.parse_response(result["out-data"], key, op)


def status(desk, profile):
    """Report only operator counts and timestamps. Never return identity or inventory."""
    cfg = deployment.load(deployment.MANAGER, owner=0)
    fleet.require(
        cfg.assignment == "https" and cfg.fingerprint() == profile,
        "Unexpected deployment",
    )
    _, assigned = manager.target(cfg)
    fleet.require(desk == assigned, "Unexpected desk")
    key = asset(desk)
    last = fleet.load(fleet.STATE / "refresh.json")
    notices = fleet.load(fleet.STATE / "upstream.json")
    report = fleet.load(fleet.STATE / (key + ".json"))
    snap = report["snapshot"]
    now = int(time.time())
    fleet.require(
        last["complete"]
        and snap["asset"] == key
        and fleet.fingerprint(report) == report["fingerprint"]
        and 0 < report["collected"] <= report["checked"] <= last["checked"] <= now
        and 0 < notices["checked"] <= now
        and (not report["live"] or report["collected"] == report["checked"]),
        "Incomplete advisory state",
    )
    overdue = (
        now - report["checked"] >= 26 * 3600 or now - notices["checked"] >= 7 * 3600
    )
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
        "overdue": overdue,
        "live": report["live"],
        "packages_checked": report["checked"],
        "inventory_collected": report["collected"],
        "inventory_overdue": now - report["collected"] >= 26 * 3600,
        "kev_matches": report["known_exploited"],
        "fixable_matches": report["fixable"],
        "reboot_pending": snap["reboot"],
        "release_labelled": snap["release"] != "unlabelled",
        "upstream_checked": notices["checked"],
        "upstream_tracked": len(notices["notices"]),
        "upstream_changed": notices["changed"],
        "review": bool(last["alerts"] or notices["changed"]),
    }


def main():
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == "status":
        (desk,) = fleet.inventory().values()
        print(json.dumps(status(desk, sys.argv[2]), sort_keys=True))
        return 0
    fleet.require(
        len(sys.argv) == 2 and sys.argv[1] in ("watch", "refresh", "collect"),
        "Unknown check",
    )
    with (fleet.STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if sys.argv[1] == "watch":
            return fleet.watch()
        desks = fleet.inventory()
        (desk,) = desks.values()
        if sys.argv[1] == "collect":
            snap = collect(desk, "inventory")
            print(
                "Packages",
                len(snap["packages"]),
                "sources",
                len(snap["sources"]),
                "identified kernel",
                bool(snap["kernel_source"]),
            )
            return 0
        return fleet.refresh(collect)


if __name__ == "__main__":
    sys.exit(main())
