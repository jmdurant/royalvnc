"""Manager-only employee provisioning and read-only operating checks."""

import argparse
import json
import os
import re
import sys
import syslog
import tempfile
from dataclasses import asdict
from pathlib import Path

from access import policy, refresh, renewable
from broker.assignment import changing, directory
from maintenance.identity import asset
from pilot import deployment, manager, peer_tls, roster
from pilot.roster import require
from proxmox import prewarm
from proxmox.desktop import Proxmox, clone_uuid, tunnel_ip, vm_path
from proxmox.provision import PVE

CONFIG = manager.CONFIG
LOADED = Path("/run/credentials/dod-workspace.service")
STAGING = Path("/root/dod-rosters")


def settings():
    values = {}
    for line in peer_tls.read(CONFIG / "config", private=True).decode().splitlines():
        if not line or line.startswith("#"):
            continue
        key, value = line.split("=", 1)
        require(key not in values)
        values[key] = value
    require(
        values["DOD_ACCESS"] == "directory"
        and values["DOD_HANDOFF"] == "1"
        and values["DOD_PVE_HOST"] == "localhost"
    )
    return values["DOD_ENTRY_HOST"], values["DOD_ENTRY_PROXY"]


WAKE_RIGHTS = {"VM.Audit", "VM.GuestAgent.Audit", "VM.PowerMgmt"}


def wake_permissions(rights):
    # PVE /access/permissions maps each effective privilege to its propagation
    # flag. Both 0 and 1 grant access here. Missing and extra keys both fail.
    return (
        isinstance(rights, dict)
        and rights.keys() == WAKE_RIGHTS
        and all(type(v) in (bool, int) and v in (0, 1) for v in rights.values())
    )


def provider():
    return Proxmox(
        PVE.from_file("localhost", CONFIG / "pve-ca.pem", CONFIG / "wake.token")
    )


def read_loaded(name, credential):
    source = peer_tls.read(CONFIG / name, private=True)
    require(peer_tls.read(LOADED / credential) == source)
    return json.loads(source, object_pairs_hook=deployment.unique)


def inventory(desks, access, clinic, profile, entry, proxy, rows, pve):
    """Export counts only. Never start a guest or refresh a stale decision."""
    roster.validate(desks, access, clinic, profile, entry, proxy)
    selected = prewarm.select(desks, rows) if rows else {}
    states = {}
    eligible = set()
    totals = dict.fromkeys(
        (
            "assigned",
            "approved",
            "suspended",
            "unavailable",
            "running",
            "selected",
            "eligible",
            "warm",
        ),
        0,
    )
    for desk in desks.values():
        key = asset(desk)
        uid = access["bindings"][key]["google_id"]
        require(clone_uuid(pve.api, desk.node, desk.vmid) == desk.uuid)
        states[desk] = pve.api.request("GET", desk.path + "/status/current")
        state = states[desk]["status"]
        require(state in ("running", "stopped"))
        totals["assigned"] += 1
        totals["running"] += int(state == "running")
        marker = policy.suspension(uid)
        if marker.exists() or marker.is_symlink():
            totals["suspended"] += 1
            continue
        if policy.subject(key) != uid:
            totals["unavailable"] += 1
            continue
        totals["approved"] += 1
        if desk in selected and prewarm.eligible(desk, selected[desk], True):
            eligible.add(desk)
            totals["eligible"] += 1
            if state == "running" and pve.ready(desk, False):
                totals["warm"] += 1
    for desk, expected in selected.items():
        require(
            prewarm.binding(desk, access["bindings"][asset(desk)]["google_id"])
            == expected
        )
    totals["selected"] = len(selected)
    if rows:
        require(pve.api.host == "localhost")
        require(all(d.node == os.uname().nodename for d in desks.values()))
        _, _, totals["capacity"] = prewarm.capacity(
            states,
            [d for d in selected if d in eligible],
            prewarm.limits(),
            *prewarm.resources(),
        )
    return totals


def active_holds(desks):
    # A retired asset may intentionally remain blocked after replacement.
    active = {asset(d) for d in desks.values()}
    return sum(p.name in active for p in (CONFIG / "maintenance").iterdir())


def audit(fingerprint):
    cfg = deployment.load(deployment.MANAGER, owner=0)
    entry, proxy = settings()
    require(
        cfg.fingerprint() == fingerprint
        and cfg.assignment == "https"
        and entry == cfg.assigned("workspace")
        and cfg.node == os.uname().nodename
    )
    desks = directory(CONFIG / "assignments", entry)
    members = cfg.require_assignments(desks)
    invocation = prewarm.broker_receipt(desks)
    access = roster.private(renewable.CONFIG / "access.json")
    clinic = read_loaded("clinic.json", "handoff.json")
    require(
        clinic["server"] == cfg.origin("clinic")
        and all(
            clinic["bindings"][asset(desk)]["client_id"]
            == members[grant].provider_client
            and clinic["bindings"][asset(desk)].get("clinic_access", "")
            == members[grant].clinic_access
            for grant, desk in desks.items()
            if not members[grant].application
        )
    )
    profile = read_loaded("oauth-client-profiles.json", "oauth-client-profiles.json")
    warm = CONFIG / "prewarm.list"
    rows = (
        peer_tls.read(warm).decode().splitlines()
        if warm.exists() or warm.is_symlink()
        else []
    )
    result = inventory(desks, access, clinic, profile, entry, proxy, rows, provider())
    result["maintenance"] = active_holds(desks)
    if changing(CONFIG / "maintenance"):
        result["roster_pending"] = True
    require(
        prewarm.broker_receipt(desks) == invocation
        and directory(CONFIG / "assignments", entry) == desks
    )
    return result


def reader():
    web = roster.private(renewable.CONFIG / "google.json")
    return refresh.directory_reader(renewable.renew(web)["token"])


def preserve(current, machines, employees, access, clinic, *, site=None):
    """Adding staff cannot drop an existing assignment or repurpose a VM."""
    for desk in current.values():
        key = asset(desk)
        machine = asdict(desk)
        email = machine.pop("email")
        app = machine.pop("application", None)
        machine.pop("owner", None)
        require(machine in machines)
        if app:
            (person,) = (item for item in employees if item.get("host") == desk.host)
            require(
                person["email"] == email
                and person["application"] == app
                and access["bindings"][key]
                == {"policy": "google", "google_id": person["google_id"]}
                and key not in clinic["bindings"]
            )
            continue
        (person,) = (
            item
            for item in employees
            if item["email"] == email and "registration" in item
        )
        record = person["registration"]
        binding = clinic["bindings"][key]
        policy_name = site.for_desk(desk).clinic_access if site else ""
        require(
            access["bindings"][key]
            == {"policy": "google", "google_id": person["google_id"]}
            and binding
            == {
                "google_id": person["google_id"],
                "client_id": record["client"],
                "uuid": record["uuid"],
                "secret": record["secret"],
                **({"clinic_access": policy_name} if policy_name else {}),
            }
            and record["callback"] == "https://" + desk.host + "/workspace/callback"
        )


def rehearse(fingerprint):
    """Rebuild the commissioned assignment in tmpfs, compare and discard it."""
    before = audit(fingerprint)
    require(before["approved"] == before["assigned"] > 0)
    entry, proxy = settings()
    desks = directory(CONFIG / "assignments", entry)
    cfg = deployment.load(deployment.MANAGER, owner=0)
    members = cfg.require_assignments(desks)
    clinic = read_loaded("clinic.json", "handoff.json")
    profile = read_loaded("oauth-client-profiles.json", "oauth-client-profiles.json")
    access = roster.private(renewable.CONFIG / "access.json")
    selected = (
        prewarm.select(
            desks, peer_tls.read(CONFIG / "prewarm.list").decode().splitlines()
        )
        if before["selected"]
        else {}
    )
    data = current_inputs(desks, members, access, clinic, selected)
    with tempfile.TemporaryDirectory(dir="/run", prefix="dod-rehearse-") as tmp:
        version = roster.stage(
            Path(tmp),
            entry=entry,
            proxy=proxy,
            profile=profile,
            lookup=reader(),
            candidate=cfg,
            **data,
        )
        require(directory(version / "assignments", entry) == desks)
        require(roster.private(version / "clinic.json") == clinic)
        require(roster.private(version / "access.json") == access)
        if before["selected"]:
            require(
                (version / "prewarm.list").read_bytes()
                == peer_tls.read(CONFIG / "prewarm.list")
            )
    # RAM availability can change during the live Directory lookup.
    after = audit(fingerprint)
    require(all(after[k] == v for k, v in before.items() if k != "capacity"))
    return after


def current_inputs(desks, members, access, clinic, selected):
    """Reconstruct existing grants on the manager, preserving warm-up priority."""
    machines, employees = [], []
    for desk in [*selected, *(d for d in desks.values() if d not in selected)]:
        key = asset(desk)
        machine = asdict(desk)
        email = machine.pop("email")
        app = machine.pop("application", None)
        machine.pop("owner", None)
        machines.append(machine)
        if app:
            employees.append(
                {
                    "email": email,
                    "google_id": access["bindings"][key]["google_id"],
                    "application": app,
                    "host": desk.host,
                    "warm": desk in selected,
                }
            )
            continue
        binding = clinic["bindings"][key]
        employees.append(
            {
                "email": email,
                "warm": desk in selected,
                "google_id": access["bindings"][key]["google_id"],
                "registration": {
                    "staffEmail": email,
                    "client": binding["client_id"],
                    "secret": binding["secret"],
                    "uuid": binding["uuid"],
                    "callback": members[email].callback(),
                },
            }
        )
    return {"server": clinic["server"], "machines": machines, "employees": employees}


def stage(source, retiring):
    """Construct a private, inactive revision, including Directory revalidation."""
    entry, proxy = settings()
    profile = json.loads(
        peer_tls.read(CONFIG / "oauth-client-profiles.json", private=True),
        object_pairs_hook=deployment.unique,
    )
    previous = STAGING / source if retiring else None
    if previous is not None:
        require(re.fullmatch("roster-[0-9a-f]{24}", source))
        roster.check_file(STAGING, folder=True)
        # The caller supplies the reviewed asset digest on stdin, never in logs.
        key = sys.stdin.readline(128).strip()
        return roster.retire(
            previous,
            entry=entry,
            proxy=proxy,
            key=key,
            profile=profile,
            lookup=reader(),
        )
    data = roster.private(Path(source))
    require(data.keys() == {"machines", "employees", "server"})
    cfg = None
    if deployment.MANAGER.exists() or deployment.MANAGER.is_symlink():
        cfg = deployment.load(deployment.MANAGER, owner=0)
    existing = CONFIG / "assignments"
    if any(existing.glob("*.json")):
        clinic = read_loaded("clinic.json", "handoff.json")
        require(clinic["server"] == data["server"])
        preserve(
            directory(existing, entry),
            data["machines"],
            data["employees"],
            roster.private(renewable.CONFIG / "access.json"),
            clinic,
            site=cfg,
        )
    if cfg:
        require(
            cfg.node == os.uname().nodename
            and cfg.assignment == "https"
            and entry == cfg.assigned("workspace")
            and data["server"] == cfg.origin("clinic")
        )
        members = {m.assigned("desktop"): m for m in cfg.profiles()}
        require(len(data["machines"]) == len(members))
        clients = {
            m.callback(): m.provider_client
            for m in members.values()
            if not m.application
        }
    pve = provider()
    for machine in data["machines"]:
        node, vmid = machine["node"], machine["vmid"]
        require(node == os.uname().nodename)
        if cfg:
            require(
                machine["host"] in members and vmid == members[machine["host"]].vmid
            )
        require(clone_uuid(pve.api, node, vmid) == machine["uuid"])
        require(tunnel_ip(pve.api, vm_path(node, vmid)) == machine["peer"])
    for employee in data["employees"]:
        if "application" in employee:
            require(
                cfg
                and employee["host"] in members
                and members[employee["host"]].application == employee["application"]
            )
        elif cfg:
            record = employee["registration"]
            require(
                record["callback"] in clients
                and record["client"] == clients[record["callback"]]
            )
        marker = policy.suspension(employee["google_id"])
        require(not marker.exists() and not marker.is_symlink())
    STAGING.mkdir(mode=0o700, exist_ok=True)
    return roster.stage(
        STAGING,
        entry=entry,
        proxy=proxy,
        profile=profile,
        lookup=reader(),
        candidate=cfg,
        **data,
    )


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "rehearse", "stage", "retire"))
    parser.add_argument("source")
    args = parser.parse_args()
    require(os.geteuid() == 0)
    if args.action == "audit":
        print(json.dumps(audit(args.source), sort_keys=True))
        return
    syslog.openlog("dod-employee-admin", facility=syslog.LOG_AUTHPRIV)
    try:
        if args.action == "rehearse":
            result = rehearse(args.source)
            syslog.syslog(syslog.LOG_NOTICE, "action=rehearse result=matched")
            print(json.dumps(result, sort_keys=True))
            return
        version = stage(args.source, args.action == "retire")
    except Exception:
        syslog.syslog(syslog.LOG_WARNING, f"action={args.action} result=failed")
        raise
    syslog.syslog(syslog.LOG_NOTICE, f"action={args.action} staged={version.name}")
    print(version.name)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - never expose private input or credentials.
        sys.exit(
            "Could not verify the employee assignments. Check the private inputs and active deployment."
        )
