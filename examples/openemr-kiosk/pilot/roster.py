"""Build a private assignment set from commissioned peers and clinic registrations.

The employee roster and the VM inventory are independent inputs. The registered
callback selects the VM. File order and browser parameters never select it.
"""

import json
import os
import re
import stat
import tempfile
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from access import policy, refresh
from broker.assignment import directory
from broker.handoff import Handoff
from maintenance.identity import asset
from pilot.deployment import unique
from proxmox import prewarm
from proxmox.desktop import ProxmoxDesktop

SCOPES = ["openid", "api:oemr", "api:port", "api:fhir", "user/Patient.read"]


def require(test):
    if not test:
        raise ValueError("Inconsistent employee, desktop or clinic registration")


def check_file(path, *, folder=False):
    info = path.lstat()
    kind = stat.S_ISDIR if folder else stat.S_ISREG
    require(
        kind(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077
    )
    if not folder:
        require(info.st_nlink == 1 and 0 < info.st_size <= 2**20)


def private(path):
    check_file(path)
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def validate(desks, access, clinic, profile, entry, proxy):
    """Check effective data using the same validators as the running broker."""
    from ipaddress import IPv4Address

    from broker.assignment import VPN, hostname

    hostname(entry, "workspace")
    require(IPv4Address(proxy) in VPN)
    rows = access["bindings"]
    handoff = Handoff(clinic, profile)
    require(
        handoff.scopes == SCOPES
        and profile["provider"]["scopes"].count("offline_access") <= 1
    )
    require(set(rows) == set(handoff.bindings) == {asset(d) for d in desks.values()})
    require(
        not {d.peer for d in desks.values()}
        & {proxy, *(d.proxy for d in desks.values())}
    )
    require(len({row["secret"] for row in handoff.bindings.values()}) == len(desks))
    for email, desk in desks.items():
        key = asset(desk)
        binding = handoff.bindings[key]
        require(
            desk.provider == "proxmox" and email == desk.email and desk.host != entry
        )
        require(rows[key] == {"policy": "google", "google_id": binding["google_id"]})
        require(
            UUID(binding["uuid"]).int
            and isinstance(binding["secret"], str)
            and re.fullmatch(r"[!-~]{1,4096}", binding["secret"])
        )
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", binding["client_id"]))
        require(binding["client_id"] != "ordinary-test")
    return handoff


def save(path, value):
    with path.open("x") as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(value, out, sort_keys=True)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())


def stage(root, *, entry, proxy, server, machines, employees, profile, lookup):
    """Create a new, unpublished version. Never edit a deployed assignment."""
    check_file(root, folder=True)
    require(len(machines) == len(employees) > 0)
    by_callback = {}
    for machine in machines:
        require(machine.keys() == {"host", "peer", "proxy", "node", "vmid", "uuid"})
        callback = "https://" + machine["host"] + "/workspace/callback"
        require(callback not in by_callback)
        by_callback[callback] = machine
    access = {"bindings": {}}
    clinic = {"server": server, "bindings": {}}
    selected = []
    desks = []
    for record in employees:
        require(record.keys() == {"email", "google_id", "registration", "warm"})
        registration = record["registration"]
        require(registration["staffEmail"] == record["email"])
        require(type(record["warm"]) is bool)
        callback = registration["callback"]
        require(callback in by_callback)
        desk = ProxmoxDesktop(email=record["email"], **by_callback.pop(callback))
        require(Handoff.callback(desk) == callback)
        key = asset(desk)
        uid = record["google_id"]
        access["bindings"][key] = {"google_id": uid, "policy": "google"}
        clinic["bindings"][key] = {
            "google_id": uid,
            "client_id": registration["client"],
            "uuid": registration["uuid"],
            "secret": registration["secret"],
        }
        if record["warm"]:
            selected.append(desk)
        desks.append(desk)
    return write_version(
        root, entry, proxy, desks, access, clinic, selected, profile, lookup
    )


def write_version(
    root, entry, proxy, machines, access, clinic, selected, profile, lookup
):
    check_file(root, folder=True)
    with tempfile.TemporaryDirectory(dir=root) as staging:
        folder = Path(staging) / "new"
        folder.mkdir(mode=0o700)
        assignments = folder / "assignments"
        assignments.mkdir(mode=0o700)
        for desk in machines:
            save(
                assignments / f"{desk.vmid}.json",
                dict(provider=desk.provider, **asdict(desk)),
            )
        desks = directory(assignments, entry)
        validate(desks, access, clinic, profile, entry, proxy)
        decisions = refresh.decisions(desks, access["bindings"], lookup)
        require(decisions.keys() == access["bindings"].keys())
        save(folder / "access.json", access)
        save(folder / "clinic.json", clinic)
        if selected:
            rows = prewarm.rows(desks, selected, clinic)
            with (folder / "prewarm.list").open("x") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(rows)
        # No shared "current" pointer. A partial set can never become active.
        version = root / ("roster-" + os.urandom(12).hex())
        folder.rename(version)
    return version


def retire(current, *, entry, proxy, key, profile, lookup):
    """Stage removal only after a local suspension. Never release or recycle a VM."""
    check_file(current, folder=True)
    check_file(current / "assignments", folder=True)
    for path in (current / "assignments").glob("*.json"):
        private(path)
    desks = directory(current / "assignments", entry)
    access = private(current / "access.json")
    clinic = private(current / "clinic.json")
    validate(desks, access, clinic, profile, entry, proxy)
    indexed = {asset(d): d for d in desks.values()}
    require(key in indexed and len(indexed) > 1)
    target = indexed.pop(key)
    uid = access["bindings"][key]["google_id"]
    marker = private(policy.suspension(uid))
    require(marker["asset"] == key and policy.subject(key) is None)
    selected = []
    warm = current / "prewarm.list"
    if warm.exists() or warm.is_symlink():
        check_file(warm)
        for desk, expected in prewarm.select(
            desks, warm.read_text().splitlines()
        ).items():
            require(
                prewarm.binding(desk, access["bindings"][asset(desk)]["google_id"])
                == expected
            )
            if desk != target:
                selected.append(desk)
    del access["bindings"][key]
    del clinic["bindings"][key]
    return write_version(
        current.parent,
        entry,
        proxy,
        indexed.values(),
        access,
        clinic,
        selected,
        profile,
        lookup,
    )
