"""Build a private assignment set from commissioned peers and clinic registrations.

The employee roster and the VM inventory are independent inputs. The registered
callback selects the VM. File order and browser parameters never select it.
"""

import hashlib
import json
import os
import re
import stat
import tempfile
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from access import policy, refresh
from broker.assignment import directory, index
from broker.handoff import Handoff
from maintenance.identity import asset
from pilot.deployment import unique
from proxmox import prewarm
from proxmox.desktop import ApplicationDesktop, ProxmoxDesktop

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


def fingerprint(site, desks, access, clinic, selected, scopes):
    """Bind all effective records, including warm order and the clinic secrets."""
    data = [
        site.fingerprint(),
        sorted(asset(d) for d in desks.values()),
        access,
        clinic,
        [[asset(d), pin] for d, pin in selected.items()],
        scopes,
    ]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def candidate_types(candidate):
    # Only an offline reader or builder can opt into a proposed profile.
    # The broker still resolves all hosts from the installed profile.
    class ProposedClinic(ProxmoxDesktop):
        def check_host(self):
            candidate.for_desk(self)

    class ProposedApplication(ApplicationDesktop):
        def check_host(self):
            candidate.for_desk(self)

    return ProposedClinic, ProposedApplication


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
    clinical = {
        asset(d) for d in desks.values() if not isinstance(d, ApplicationDesktop)
    }
    require(set(rows) == {asset(d) for d in desks.values()})
    require(clinical == set(handoff.bindings))
    require(
        not {d.peer for d in desks.values()}
        & {proxy, *(d.proxy for d in desks.values())}
    )
    require(len({row["secret"] for row in handoff.bindings.values()}) == len(clinical))
    identities, emails = {}, {}
    for grant, desk in desks.items():
        key = asset(desk)
        uid = rows[key]["google_id"]
        require(
            desk.provider == "proxmox"
            and grant == desk.grant
            and desk.host != entry
            and isinstance(uid, str)
            and re.fullmatch("[0-9]{1,40}", uid)
            and identities.setdefault(desk.email, uid) == uid
            and emails.setdefault(uid, desk.email) == desk.email
            and rows[key] == {"policy": "google", "google_id": uid}
        )
        if key not in clinical:
            require(desk.matches(uid))
            continue
        binding = handoff.bindings[key]
        require(uid == binding["google_id"])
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


def stage(
    root,
    *,
    entry,
    proxy,
    server,
    machines,
    employees,
    profile,
    lookup,
    candidate=None,
    review=None,
):
    """Create a new, unpublished version. Never edit a deployed assignment."""
    check_file(root, folder=True)
    require(len(machines) == len(employees) > 0)
    clinical, application = ProxmoxDesktop, ApplicationDesktop
    if candidate is not None:
        require(
            candidate.assignment == "https"
            and entry == candidate.assigned("workspace")
            and server == candidate.origin("clinic")
        )

        clinical, application = candidate_types(candidate)
    by_host = {}
    for machine in machines:
        require(machine.keys() == {"host", "peer", "proxy", "node", "vmid", "uuid"})
        host = machine["host"]
        require(host not in by_host)
        by_host[host] = machine
    access = {"bindings": {}}
    clinic = {"server": server, "bindings": {}}
    selected = []
    desks = []
    for record in employees:
        if "application" in record:
            require(
                record.keys() == {"email", "google_id", "application", "host", "warm"}
            )
            require(type(record["warm"]) is bool)
            host = record["host"]
            require(host in by_host)
            desk = application(
                email=record["email"],
                application=record["application"],
                owner=ApplicationDesktop.binding(host, record["google_id"]),
                **by_host.pop(host),
            )
            access["bindings"][asset(desk)] = {
                "google_id": record["google_id"],
                "policy": "google",
            }
            if record["warm"]:
                selected.append(desk)
            desks.append(desk)
            continue
        require(record.keys() == {"email", "google_id", "registration", "warm"})
        registration = record["registration"]
        require(registration["staffEmail"] == record["email"])
        require(type(record["warm"]) is bool)
        callback = registration["callback"]
        host = callback.removeprefix("https://").removesuffix("/workspace/callback")
        require(host in by_host)
        desk = clinical(email=record["email"], **by_host.pop(host))
        require(Handoff.callback(desk) == callback)
        member = candidate.for_desk(desk) if candidate is not None else None
        if member:
            require(member.provider_client == registration["client"])
        key = asset(desk)
        uid = record["google_id"]
        access["bindings"][key] = {"google_id": uid, "policy": "google"}
        clinic["bindings"][key] = {
            "google_id": uid,
            "client_id": registration["client"],
            "uuid": registration["uuid"],
            "secret": registration["secret"],
        }
        if member and member.clinic_access:
            clinic["bindings"][key]["clinic_access"] = member.clinic_access
        if record["warm"]:
            selected.append(desk)
        desks.append(desk)
    return write_version(
        root,
        entry,
        proxy,
        desks,
        access,
        clinic,
        selected,
        profile,
        lookup,
        candidate=candidate,
        review=review,
    )


def write_version(
    root,
    entry,
    proxy,
    machines,
    access,
    clinic,
    selected,
    profile,
    lookup,
    *,
    candidate=None,
    review=None,
):
    check_file(root, folder=True)
    with tempfile.TemporaryDirectory(dir=root) as staging:
        folder = Path(staging) / "new"
        folder.mkdir(mode=0o700)
        assignments = folder / "assignments"
        assignments.mkdir(mode=0o700)
        if candidate is not None:
            desks = index(machines, entry)
            candidate.require_assignments(desks)
        for desk in machines:
            path = assignments / f"{desk.vmid}.json"
            data = dict(provider=desk.provider, **asdict(desk))
            save(path, data)
            require(private(path) == data)
        if candidate is None:
            desks = directory(assignments, entry)
        validate(desks, access, clinic, profile, entry, proxy)
        decisions = refresh.decisions(desks, access["bindings"], lookup)
        require(decisions.keys() == access["bindings"].keys())
        save(folder / "access.json", access)
        save(folder / "clinic.json", clinic)
        if selected:
            rows = prewarm.rows(desks, selected, access)
            with (folder / "prewarm.list").open("x") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(rows)
        if review is not None:
            require(candidate is not None)
            ordered = prewarm.select(desks, rows.splitlines()) if selected else {}
            save(
                folder / "review.json",
                {
                    **review,
                    "candidate": candidate.settings(),
                    "contents": fingerprint(
                        candidate, desks, access, clinic, ordered, profile
                    ),
                },
            )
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
    warm = current / "prewarm.list"
    selected = {}
    if warm.exists() or warm.is_symlink():
        check_file(warm)
        selected = prewarm.select(desks, warm.read_text().splitlines())
    return stage_removal(
        current.parent,
        desks,
        access,
        clinic,
        selected,
        entry=entry,
        proxy=proxy,
        key=key,
        profile=profile,
        lookup=lookup,
    )


def account_ref(desks, access, email):
    """Pin all grants, the immutable Directory identity and the current hold."""
    grants = sorted(asset(d) for d in desks.values() if d.email == email)
    require(grants)
    uid = access[grants[0]]["google_id"]
    require(
        {key for key, item in access.items() if item["google_id"] == uid} == set(grants)
    )
    return suspension_ref(grants, uid)


def suspension_ref(grants, uid):
    marker = policy.suspension(uid)
    try:
        details = marker.lstat()
        held = [details.st_dev, details.st_ino, details.st_ctime_ns]
    except FileNotFoundError:
        held = None
    return hashlib.sha256(json.dumps([grants, uid, held]).encode()).hexdigest()


def stage_removal(
    root,
    desks,
    access,
    clinic,
    selected,
    *,
    entry,
    proxy,
    key,
    profile,
    lookup,
    site=None,
    revision=None,
):
    """Rebuild from the exact reviewed records without modifying the active set."""
    check_file(root, folder=True)
    validate(desks, access, clinic, profile, entry, proxy)
    indexed = {asset(d): d for d in desks.values()}
    require(key in indexed and len(indexed) > 1)
    uid = access["bindings"][key]["google_id"]
    marker = private(policy.suspension(uid))
    retiring = {k for k, row in access["bindings"].items() if row["google_id"] == uid}
    require(
        marker["asset"] in retiring and all(policy.subject(k) is None for k in retiring)
    )
    require(retiring < indexed.keys())
    for desk, expected in selected.items():
        require(
            desk in indexed.values()
            and prewarm.binding(desk, access["bindings"][asset(desk)]["google_id"])
            == expected
        )

    def remaining(records):
        return {
            **records,
            "bindings": {
                k: row for k, row in records["bindings"].items() if k not in retiring
            },
        }

    candidate = review = None
    if site is not None:
        site.require_assignments(desks)
        require(
            re.fullmatch("[a-f0-9]{24}", revision)
            and entry == site.assigned("workspace")
        )
        candidate = site.without([indexed[k].vmid for k in retiring])
        review = {
            "revision": revision,
            "base": site.fingerprint(),
            "previous": fingerprint(site, desks, access, clinic, selected, profile),
            "removal": account_ref(desks, access["bindings"], indexed[key].email),
        }
    version = write_version(
        root,
        entry,
        proxy,
        [desk for k, desk in indexed.items() if k not in retiring],
        remaining(access),
        remaining(clinic),
        [desk for desk in selected if asset(desk) not in retiring],
        profile,
        lookup,
        candidate=candidate,
        review=review,
    )
    if review:
        require(
            account_ref(desks, access["bindings"], indexed[key].email)
            == review["removal"]
        )
        dest = root / ("roster-" + revision)
        require(not dest.exists() and not dest.is_symlink())
        version.rename(dest)
        return dest
    return version
