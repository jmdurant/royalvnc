"""Operator-only warm-up for a bounded set of preassigned Proxmox desktops."""

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from access import policy
from broker.assignment import directory
from maintenance.identity import asset
from proxmox.desktop import Proxmox, clone_uuid

CONFIG = Path("/etc/dod-workspace")
RECEIPT = Path("/run/dod-workspace/loaded")
MAX_DESKS = 8


def require(ok):
    if not ok:
        raise ValueError("Cannot verify the scheduled assignment")


def binding(desk, subject):
    require(isinstance(subject, str) and re.fullmatch("[0-9]{1,40}", subject))
    return hashlib.sha256(f"{asset(desk)}:{subject}".encode("ascii")).hexdigest()


def select(desks, rows):
    """Pin every target to the reviewed employee, guest and route together."""
    indexed = {asset(d): d for d in desks.values() if d.provider == "proxmox"}
    require(1 <= len(rows) <= MAX_DESKS)
    result = {}
    for row in rows:
        require(re.fullmatch("[0-9a-f]{64} [0-9a-f]{64}", row))
        key, expected = row.split()
        require(key in indexed and indexed[key] not in result)
        result[indexed[key]] = expected
    return result


def rows(desks, assignments, handoff):
    """Render pinned selections. Actual wake always rechecks live eligibility."""
    lines = []
    for desk in assignments:
        key = asset(desk)
        subject = handoff["bindings"][key]["google_id"]
        lines.append(f"{key} {binding(desk, subject)}")
    select(desks, lines)
    return "\n".join(lines) + "\n"


def review(desks, assignments, handoff):
    """Run during provisioning. Store fingerprints only, never OAuth secrets."""
    assignments = tuple(assignments)
    for desk in assignments:
        key = asset(desk)
        require(policy.subject(key) == handoff["bindings"][key]["google_id"])
    return rows(desks, assignments, handoff)


def broker_receipt(desks):
    unit = "dod-workspace.service"
    invocation = subprocess.check_output(
        ["systemctl", "show", "-p", "InvocationID", "--value", unit],
        text=True,
        timeout=5,
    ).strip()
    require(re.fullmatch("[0-9a-f]{32}", invocation))
    require(
        RECEIPT.read_text().splitlines()
        == [invocation, *sorted(map(asset, desks.values()))]
    )
    subprocess.run(["systemctl", "is-active", "--quiet", unit], check=True, timeout=5)
    return invocation


def eligible(desk, expected, embedded):
    key = asset(desk)
    # Fail closed even on an inaccessible hold directory or a dangling marker.
    if any(p.name == key for p in (CONFIG / "maintenance").iterdir()):
        return False
    if embedded and not policy.proxy_source(key):
        return False
    subject = policy.subject(key)
    return bool(subject) and binding(desk, subject) == expected


def warm(provider, desks, rows, *, embedded, apply, timeout=150):
    """Check the complete plan first. Start once per clone, observe thereafter."""
    targets = select(desks, rows)
    invocation = broker_receipt(desks)

    def verify():
        require(directory(CONFIG / "assignments", None) == desks)
        require(broker_receipt(desks) == invocation)

    for desk in targets:
        require(clone_uuid(provider.api, desk.node, desk.vmid) == desk.uuid)
    pending = set(targets)
    attempted = set()
    ready = set()
    blocked = planned = 0
    started = time.monotonic()
    while pending:
        verify()
        for desk, expected in targets.items():
            if desk not in pending:
                continue
            wake = desk not in attempted
            if wake:
                verify()
            if not eligible(desk, expected, embedded):
                pending.remove(desk)
                blocked += 1
                continue
            if not apply:
                planned += 1
                pending.remove(desk)
                continue
            # A scheduled start must never become a restart loop.
            attempted.add(desk)
            if provider.ready(desk, wake):
                pending.remove(desk)
                if eligible(desk, expected, embedded):
                    ready.add(desk)
                else:
                    blocked += 1
        if not pending or time.monotonic() - started >= timeout:
            break
        time.sleep(1)

    verify()
    # A slow peer can outlast the Directory decision for an earlier desktop.
    lost = sum(not eligible(desk, targets[desk], embedded) for desk in ready)
    return {
        "selected": len(targets),
        "planned": planned,
        "tunnel_ready": len(ready) - lost,
        "blocked": blocked + lost,
        "pending": len(pending),
        "seconds": round(time.monotonic() - started, 2),
    }


def main():
    require(sys.argv[1:] in (["plan"], ["run"]))
    require(os.environ.get("DOD_ACCESS") == "directory")
    require(os.environ.get("DOD_HANDOFF") == "1")
    embedded = os.environ["DOD_EMBEDDED_PROXY"]
    require(embedded in ("0", "1"))
    desks = directory(CONFIG / "assignments", os.environ["DOD_ENTRY_HOST"])
    if (CONFIG / "deployment.json").exists():
        from pilot import deployment

        cfg = deployment.load(deployment.MANAGER, owner=0)
        require(embedded == "1" and cfg.assignment == "https")
        (desk,) = desks.values()
        cfg.require_desk(desk)
        require(cfg.assigned("workspace") == os.environ["DOD_ENTRY_HOST"])
        require(os.environ["DOD_PVE_HOST"] == "localhost")
    rows = (CONFIG / "prewarm.list").read_text().splitlines()
    result = warm(
        Proxmox.configured(),
        desks,
        rows,
        embedded=embedded == "1",
        apply=sys.argv[1] == "run",
    )
    print(json.dumps(result, sort_keys=True))
    return 1 if result["pending"] or result["blocked"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
        http.client.HTTPException,
    ) as error:
        # Never interpolate errors that could contain assignments or credentials.
        sys.exit(
            f"Warm-up unavailable ({type(error).__name__}). Check the broker, policy and VM identity."
        )
