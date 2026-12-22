"""Compare offline guest packages against the same public feeds. No assignments."""

import argparse
import inspect
import json
import os
import shlex
import sys
import time
from pathlib import Path

from offline_pair import require, run, wait_for_pair

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maintenance import advisories, guest
from pilot.browser_update import PACKAGES


def collect(vm):
    code = (
        "import platform,re,subprocess,json\nfrom pathlib import Path\n"
        "ROOT=Path('/etc/dod-kiosk')\n"
        + inspect.getsource(guest.inventory)
        + "\nprint(json.dumps(inventory(allow_unlabelled=True)))"
    )
    result = run(
        vm, "stopped\npython3 -I -B -c " + shlex.quote(code), label="image inventory"
    )
    snapshot = json.loads("\n".join(result))
    require(
        snapshot["release"] == "unlabelled"
        and snapshot["kernel_source"]
        and snapshot["architecture"] == "arm64"
        and not snapshot["reboot"],
        "Unexpected guest inventory",
    )
    return snapshot


def compare(candidate, recovery, brotli):
    packages = candidate["packages"]
    baseline = recovery["packages"]
    require(packages.keys() == baseline.keys(), "Installed package list changed")
    expected = set(PACKAGES)
    if brotli:
        expected.add("libbrotli1:arm64")
        require(packages["libbrotli1:arm64"] == brotli, "Unexpected Brotli version")
    changed = {k for k in packages if packages[k] != baseline[k]}
    require(changed == expected, "Unexpected package changes")
    require(
        candidate["kernel"] == recovery["kernel"]
        and candidate["kernel_source"] == recovery["kernel_source"],
        "Kernel changed",
    )
    return sorted(changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vms", nargs=2, metavar=("CANDIDATE", "RECOVERY"))
    parser.add_argument("out", type=Path, help="Fresh private report directory")
    parser.add_argument("--brotli", help="Expected libbrotli1 revision if included")
    args = parser.parse_args()
    require(
        os.geteuid() == 0 and len(set(args.vms)) == 2, "Use two distinct offline VMs"
    )
    os.umask(0o077)
    args.out.mkdir(mode=0o700)
    wait_for_pair(args.vms)
    snapshots = [collect(vm) for vm in args.vms]
    print("Changed packages", *compare(*snapshots, args.brotli), flush=True)
    tracker, kev, inputs = advisories.feeds()
    print("Feed dates", inputs["debian_updated"], inputs["kev_version"], flush=True)
    for vm, snapshot in zip(args.vms, snapshots, strict=True):
        result = advisories.scan(snapshot, tracker, kev)
        report = {
            "snapshot": snapshot,
            "scan": result,
            "inputs": inputs,
            "checked": int(time.time()),
        }
        (args.out / (vm + ".json")).write_text(json.dumps(report, sort_keys=True))
        print(
            "VM",
            vm,
            "packages",
            len(snapshot["packages"]),
            "matches",
            len(result["findings"]),
            "with fixes",
            result["fixable"],
            "KEV",
            result["known_exploited"],
            "unmatched sources",
            len(result["unmatched_sources"]),
            flush=True,
        )
    print("Inventory comparison only. Keep images offline pending review.")


if __name__ == "__main__":
    main()
