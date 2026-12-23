"""Operator-only cold start of two preassigned, idle pilot VMs. No employee login."""

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] if "__file__" in globals() else Path.cwd()
sys.path.insert(0, str(ROOT))

from pilot import deployment


def require(ok):
    if not ok:
        raise ValueError(
            "Expected a drained local pilot with one clinical and one application VM"
        )


def run(profile):
    from access import policy
    from broker.assignment import changing
    from maintenance.identity import asset
    from pilot import employees, manager
    from proxmox import prewarm

    site = deployment.load(deployment.MANAGER, owner=0)
    require(site.fingerprint() == profile and site.assignment == "https")
    primary, clinic, others = manager.clinic_and_apps(site)
    ((member, extra),) = others
    require(member.application and extra.email == clinic.email)
    desks = {d.grant: d for d in (clinic, extra)}
    for m, d in ((primary, clinic), (member, extra)):
        manager.checked_provider(m, d)
    p = employees.provider()
    job = "dod-prewarm@run.service"

    def status(unit):
        return subprocess.check_output(
            ["systemctl", "show", unit, "-p", "ActiveState", "--value"],
            text=True,
            timeout=5,
        ).strip()

    def verify():
        prewarm.broker_receipt(desks)
        require(site == deployment.load(deployment.MANAGER, owner=0))
        require(manager.clinic_and_apps(site) == (primary, clinic, others))
        require(not changing(manager.CONFIG / "maintenance"))
        require(not any((manager.CONFIG / "maintenance").iterdir()))
        user = policy.subject(asset(clinic))
        require(user and user == policy.subject(asset(extra)) and extra.matches(user))
        require(all(policy.proxy_source(asset(d)) for d in desks.values()))

    def running(d):
        return p.api.request("GET", d.path + "/status/current")["status"] == "running"

    verify()
    state = employees.audit(profile)
    require(state["approved"] == 2 and not state["running"] and state["eligible"] == 1)
    require(status(job) == "inactive" and status("dod-prewarm.timer") == "inactive")
    rows = (manager.CONFIG / "prewarm.list").read_text().splitlines()
    require(list(prewarm.select(desks, rows)) == [clinic])
    starts, deferred, budget = prewarm.local_plan(
        p, desks, [clinic, extra], employee=True
    )
    require(starts == {clinic, extra} and not deferred)
    start = time.monotonic()
    subprocess.run(["systemctl", "start", "--no-block", job], check=True, timeout=10)
    while not running(clinic):
        require(time.monotonic() - start < 40 and not running(extra))
        time.sleep(0.25)
    while True:
        require(status(job) == "activating" and not running(extra))
        require(time.monotonic() - start < 40)
        verify()
        refusal, _ = prewarm.employee_start(p, desks, extra, verify)
        if not refusal:
            break
        require(refusal == "429 Too Many Requests")
        time.sleep(0.25)
    submitted = time.monotonic() - start
    require(status(job) == "activating" and running(extra))
    ready = {}
    while len(ready) < 2:
        verify()
        for label, guest in (("clinical", clinic), ("application", extra)):
            if label not in ready and p.ready(guest, False):
                ready[label] = round(time.monotonic() - start, 2)
        require(time.monotonic() - start < 170)
        if len(ready) < 2:
            time.sleep(1)
    for _ in range(15):
        if status(job) == "inactive":
            break
        time.sleep(1)
    require(status(job) == "inactive")
    require(all(p.ready(d, False) for d in desks.values()))
    verify()
    print(
        json.dumps(
            {
                "available_mib": budget["available_mib"],
                "second_start_s": round(submitted, 2),
                "tunnel_ready_s": ready,
                "final_available_mib": prewarm.resources()[0],
            }
        )
    )


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--manager":
        require(os.geteuid() == 0 and ROOT == Path("/opt/dod-workspace"))
        run(sys.argv[2])
        return
    if sys.argv[1:] != ["--start-both"]:
        sys.exit(
            "Use --start-both during an idle test. The VMs remain warm until idle shutdown."
        )
    from pilot import observe, workspace

    site = deployment.load()
    app = workspace.Workspace(site)
    require(app.local and app.local.controller_transport == "lima")
    require(workspace.status_view.healthy(app.health()))
    observe.drained(site)
    code = Path(__file__).read_text()
    command = shlex.join(
        [
            "sudo",
            "-n",
            "python3",
            "-B",
            "-c",
            code,
            "--manager",
            site.fingerprint(),
        ]
    )
    subprocess.run(
        [*app.manager_ssh(), site.node, "cd /opt/dod-workspace && " + command],
        check=True,
        timeout=260,
    )
    observe.drained(site)


if __name__ == "__main__":
    main()
