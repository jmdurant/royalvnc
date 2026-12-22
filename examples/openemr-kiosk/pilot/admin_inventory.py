"""Run on the manager via the pinned admin SSH channel. No secrets on stdout."""

import fcntl
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import syslog
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

from access import policy, refresh, renewable, suspension
from broker.assignment import directory
from maintenance.identity import asset
from pilot import deployment, employees, peer_tls, roster
from pilot.roster import require
from proxmox import prewarm


def candidate(site, label, root=Path("/root/dod-application-lab")):
    """An unassigned linked lab clone is available for planning only."""
    if not label:
        return site, {}
    require(re.fullmatch(deployment.LABEL, label) and not site.additional_desktops)
    roster.check_file(root, folder=True)
    receipt = roster.private(root / (label + ".json"))
    app = deployment.Application(**receipt["row"])
    require(receipt["site"] == site.fingerprint() and app.desktop == label)
    cfg = replace(site, additional_desktops=(app,))
    member = cfg.profiles()[1]
    raw = subprocess.check_output(
        ["qm", "config", str(member.vmid)], text=True, timeout=10
    )
    fields = deployment.unique([line.split(": ", 1) for line in raw.splitlines()])
    require(
        fields["name"] == member.guest
        and "template" not in fields
        and "lock" not in fields
    )
    identity = dict(x.split("=", 1) for x in fields["smbios1"].split(","))["uuid"]
    require(str(UUID(identity)) == receipt["uuid"])
    require(
        fields["ipconfig0"] == f"ip={member.guest_ip}/{member.subnet.prefixlen}"
        and fields["net0"].endswith(",bridge=" + member.bridge)
    )
    return cfg, {member.vmid: identity}


def verify_staff(addresses, desks, bindings, lookup):
    """Read only explicitly selected Google accounts using the existing credential."""
    require(1 <= len(addresses) <= deployment.MAX_DESKTOPS)
    known = {
        d.email.casefold(): bindings[asset(d)]["google_id"] for d in desks.values()
    }
    result = {}
    for email in addresses:
        require(
            re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+", email)
            and email not in result
        )
        user = lookup(quote(email, safe=""))
        require(isinstance(user, dict))
        uid = user.get("id")
        require(
            isinstance(uid, str)
            and re.fullmatch("[0-9]{1,40}", uid)
            and refresh.google_permits(user, uid, email)
            and user["primaryEmail"] == email
            and known.get(email.casefold(), uid) == uid
            and all(
                other == email.casefold() or known_id != uid
                for other, known_id in known.items()
            )
        )
        marker = policy.suspension(uid)
        require(not marker.exists() and not marker.is_symlink())
        result[email] = hashlib.sha256(uid.encode("ascii")).hexdigest()
    require(len(set(result.values())) == len(result))
    return result


def compare_roster(
    current, site, desks, access, clinic, selected, changes, verified, data
):
    """Compare exact recipients with the manager's private, unactivated inputs."""
    require(site.profiles()[: len(current.profiles())] == current.profiles())
    require(
        set(data) == {"machines", "employees", "server"}
        and data["server"] == site.origin("clinic")
    )
    members = {m.assigned("desktop"): m for m in site.profiles()}
    machines = {m["host"]: m for m in data["machines"]}
    require(
        members.keys() == machines.keys()
        and len(members) == len(data["machines"]) == len(data["employees"])
    )
    employees.preserve(
        desks,
        data["machines"],
        data["employees"],
        {"bindings": access},
        {"bindings": clinic},
    )
    existing = {d.host: d for d in desks.values()}
    changes_by_label = {c["label"]: c for c in changes}
    require(len(changes_by_label) == len(changes) == len(members) - len(existing))
    seen = set()
    for employee in data["employees"]:
        if "registration" in employee:
            record = employee["registration"]
            host = (
                record["callback"]
                .removeprefix("https://")
                .removesuffix("/workspace/callback")
            )
            require(
                set(employee) == {"registration", "warm", "email", "google_id"}
                and record["staffEmail"] == employee["email"]
                and record["client"] == members[host].provider_client
                and record["callback"] == members[host].callback()
            )
        else:
            host = employee["host"]
            require(
                set(employee) == {"host", "application", "warm", "email", "google_id"}
                and members[host].application
                and employee["application"] == members[host].application
            )
        m = members[host]
        require(
            host not in seen
            and machines[host]["vmid"] == m.vmid
            and machines[host]["node"] == m.node
        )
        seen.add(host)
        if host in existing:
            require(employee["warm"] is (existing[host] in selected))
            continue
        item = changes_by_label[m.desktop]
        require(
            item["state"] == "Planned"
            and item["vmid"] == m.vmid
            and item["netbird_group"] == m.tester_group
            and item["application"] == (m.application or "OpenEMR")
            and item["email"] == employee["email"]
            and item["warm"] is employee["warm"]
            and verified[item["email"]]
            == hashlib.sha256(employee["google_id"].encode("ascii")).hexdigest()
        )
        if not m.application:
            require(
                item["person"]
                == hashlib.sha256(
                    json.dumps([record["uuid"], item["email"]], sort_keys=True).encode()
                ).hexdigest()
            )
    require(seen == members.keys())


def account_ref(desks, access, email):
    """Pin all grants, the immutable Directory identity and the current hold."""
    grants = sorted(asset(d) for d in desks.values() if d.email == email)
    require(grants)
    uid = access[grants[0]]["google_id"]
    require(
        {key for key, item in access.items() if item["google_id"] == uid} == set(grants)
    )
    marker = policy.suspension(uid)
    try:
        details = marker.lstat()
        held = [details.st_dev, details.st_ino, details.st_ctime_ns]
    except FileNotFoundError:
        held = None
    return hashlib.sha256(json.dumps([grants, uid, held]).encode()).hexdigest()


def apply_access(command, desks, access, clinic, selected):
    """Serialise with the local suspension tool. No administrator-supplied VM IDs."""
    require(command.keys() == {"account", "action", "operation"})
    action, operation = command["action"], command["operation"]
    require(
        action in ("suspend", "stage-removal")
        and re.fullmatch("[a-f0-9]{24}", operation)
    )
    folder = os.open(policy.SUSPENSIONS, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(directory(suspension.ASSIGNMENTS, None) == desks)
        require(roster.private(suspension.BINDINGS)["bindings"] == access)
        targets = [
            d
            for d in desks.values()
            if account_ref(desks, access, d.email) == command["account"]
        ]
        require(targets and len({d.email for d in targets}) == 1)
        email = targets[0].email
        key, uid, marker = suspension.find(email)
        require(key in {asset(d) for d in targets} and uid == access[key]["google_id"])
        require(os.path.samestat(os.fstat(folder), marker.parent.lstat()))
        log = f"action={action} operation={operation} asset={key[:12]} grants={len(targets)}"
        syslog.openlog("dod-access-admin", facility=syslog.LOG_AUTHPRIV)
        syslog.syslog(syslog.LOG_NOTICE, log + " result=requested")
        result = {"count": len(targets)}
        try:
            if action == "suspend":
                require(suspension.apply(action, email, folder) == "suspended")
                require(roster.private(marker)["asset"] == key)
            else:
                require(marker.exists() and len(targets) < len(desks))
                entry, proxy = employees.settings()
                scopes = employees.read_loaded(
                    "oauth-client-profiles.json", "oauth-client-profiles.json"
                )
                employees.STAGING.mkdir(mode=0o700, exist_ok=True)
                version = roster.stage_removal(
                    employees.STAGING,
                    desks,
                    {"bindings": access},
                    clinic,
                    selected,
                    entry=entry,
                    proxy=proxy,
                    key=key,
                    profile=scopes,
                    lookup=employees.reader(),
                )
                result["roster"] = version.name
            require(all(policy.subject(asset(d)) is None for d in targets))
            require(directory(suspension.ASSIGNMENTS, None) == desks)
            require(roster.private(suspension.BINDINGS)["bindings"] == access)
        except Exception:
            syslog.syslog(syslog.LOG_WARNING, log + " result=unconfirmed")
            raise
        syslog.syslog(
            syslog.LOG_NOTICE, log + " result=" + result.get("roster", "suspended")
        )
        return result
    finally:
        os.close(folder)


def report(profile, label, requested=(), comparison=None, command=None):
    cfg = deployment.load(deployment.MANAGER, owner=0)
    require(cfg.fingerprint() == profile and cfg.node == socket.gethostname())
    before = employees.audit(profile)
    desks = directory(employees.CONFIG / "assignments", cfg.assigned("workspace"))
    members = cfg.require_assignments(desks)
    loaded = employees.read_loaded("clinic.json", "handoff.json")
    clinic = loaded["bindings"]
    access = roster.private(renewable.CONFIG / "access.json")["bindings"]
    warm = employees.CONFIG / "prewarm.list"
    selected = (
        prewarm.select(desks, peer_tls.read(warm).decode().splitlines())
        if before["selected"]
        else {}
    )
    proposed, trial = candidate(cfg, label)
    rows = []
    for grant, d in desks.items():
        member = members[grant]
        key = asset(d)
        subject = access[key]["google_id"]
        marker = policy.suspension(subject)
        approved = policy.subject(key) == subject
        ready = (
            bool(policy.proxy_source(key))
            and not (employees.CONFIG / "maintenance" / key).exists()
        )
        state = (
            "Suspended"
            if marker.exists() or marker.is_symlink()
            else ("Assigned" if approved and ready else "Access unavailable")
        )
        rows.append(
            {
                "vmid": member.vmid,
                "uuid": d.uuid,
                "email": d.email,
                "account": account_ref(desks, access, d.email),
                "staff": None if member.application else clinic[key]["uuid"],
                "state": state,
                "warm": d in selected,
            }
        )
    for vmid, identity in trial.items():
        rows.append(
            {
                "vmid": vmid,
                "uuid": identity,
                "state": "Lab only",
                "email": None,
                "staff": None,
                "warm": False,
            }
        )
    verified = (
        verify_staff(requested, desks, access, employees.reader()) if requested else {}
    )
    if comparison is not None:
        require(
            not label and re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", comparison["name"])
        )
        inputs = Path("/root/dod-roster-inputs")
        roster.check_file(inputs, folder=True)
        data = roster.private(inputs / comparison["name"])
        compare_roster(
            cfg,
            deployment.parse(comparison["candidate"]),
            desks,
            access,
            clinic,
            selected,
            comparison["changes"],
            verified,
            data,
        )
    require(directory(employees.CONFIG / "assignments", None) == desks)
    require(employees.read_loaded("clinic.json", "handoff.json")["bindings"] == clinic)
    require(roster.private(renewable.CONFIG / "access.json")["bindings"] == access)
    if command is not None:
        require(not label and not requested and comparison is None)
        return apply_access(command, desks, access, loaded, selected)
    return {"site": proposed.settings(), "rows": rows, "verified": verified}


if __name__ == "__main__":
    require(os.geteuid() == 0 and len(sys.argv) == 3)
    request = json.loads(
        sys.stdin.buffer.read(65536), object_pairs_hook=deployment.unique
    )
    require(isinstance(request["addresses"], list))
    os.umask(0o077)
    if request["command"] is not None:
        # Exclude coordinated manager upgrades while checking the installed bindings.
        with open("/run/dod-install-employees.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(
                json.dumps(
                    report(
                        *sys.argv[1:],
                        request["addresses"],
                        request["comparison"],
                        request["command"],
                    )
                )
            )
    else:
        print(
            json.dumps(
                report(*sys.argv[1:], request["addresses"], request["comparison"])
            )
        )
