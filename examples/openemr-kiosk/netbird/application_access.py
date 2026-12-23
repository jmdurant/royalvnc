"""Apply one reviewed application grant, or undo only its own changes."""

import fcntl
import hashlib
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

if __package__:
    from . import application_route as route
    from . import enroll, pilot, proxy_check
else:
    import application_route as route
    import enroll
    import proxy_check

    import pilot

GROUPS = "/api/groups"
USERS = "/api/users"
SERVICES = proxy_check.SERVICES
require = route.require


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def memberships(users):
    rows = {
        u["id"]: (
            u["role"],
            u["is_blocked"],
            u["is_service_user"],
            u["pending_approval"],
            u.get("idp_id"),
            u["status"],
            sorted(u["auto_groups"] or []),
        )
        for u in users
    }
    require(len(rows) == len(users))
    return rows


@contextmanager
def journal(folder):
    """Caller supplies a private per-review directory outside server mounts."""
    require(folder.resolve() == folder)
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = folder / "access.json"
        try:
            info = path.lstat()
        except FileNotFoundError:
            receipt = None
        else:
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and info.st_size <= 2048
            )
            receipt = pilot.check_private(path)
            require(isinstance(receipt, dict))

        def save(record):
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
                try:
                    tmp.write(json.dumps(record, sort_keys=True).encode())
                    tmp.flush()
                    os.fsync(tmp.fileno())
                    os.replace(tmp.name, path)
                    os.fsync(fd)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)

        yield receipt, save
    finally:
        os.close(fd)


def reviewer(users, connector, subject):
    """Select an approved regular user by the exact reviewed Google ID digest."""
    matches = []
    for user in users:
        uid = route.proxy_source.google_subject(user["id"], connector)
        if uid and hashlib.sha256(uid.encode()).hexdigest() == subject:
            matches.append(user)
    (person,) = matches
    return person


def inspect(
    api, before, after, connector, receipt, *, offline_restore, plan, subject=None
):
    """Reconstruct and recheck the original inventory, even partway through rollback."""
    new = after.profiles()[-1]
    name = new.tester_group
    domain = new.host("desktop")
    rows = api(GROUPS)
    groups = {g["name"]: enroll.identifier(g["id"]) for g in rows}
    require(len(rows) == len(groups) == len(set(groups.values())))
    base = groups.copy()
    group = base.pop(name, None)
    services = api(SERVICES)
    original = [s for s in services if s["domain"] != domain]
    ids, addresses = route.inventory(
        before,
        after,
        base,
        api(enroll.PEERS),
        original,
        offline_restore=offline_restore,
    )
    if plan is not None:
        require(
            route.service_plan(before, after, ids, addresses, base, original) == plan
        )
    service = None
    if group is not None:
        require(receipt is not None and group == receipt["group"])
        (row,) = [g for g in rows if g["id"] == group]
        require(
            not row.get("peers")
            and not row.get("resources")
            and not row.get("peers_count")
            and not row.get("resources_count")
        )
    if len(original) != len(services):
        require(group is not None and len(original) + 1 == len(services))
        (item,) = [s for s in services if s["domain"] == domain]
        service = enroll.identifier(item["id"])
        require(service == receipt["service"])
        route.check_services(after, ids, groups, services)

    users = [dict(u) for u in api(USERS)]
    require(bool(new.clinic_access) == (subject is not None))
    if subject is not None:
        person = reviewer(users, connector, subject)
    else:
        (person,) = [
            u for u in users if base[before.tester_group] in (u["auto_groups"] or [])
        ]
    granted = group is not None and group in person["auto_groups"]
    if group is not None:
        require(
            all(group not in (u["auto_groups"] or []) for u in users if u is not person)
        )
    if granted:
        require(service and person["auto_groups"].count(group) == 1)
        if subject is not None:
            require(
                sorted(person["auto_groups"]) == sorted([groups["DOD users"], group])
            )
            person["auto_groups"] = []
        else:
            person["auto_groups"] = [g for g in person["auto_groups"] if g != group]
    uid = route.tester(before, base, users, connector)
    if subject is not None:
        employee = route.active_user(person, connector, [])
        require(uid != employee)
        uid = employee
    baseline = digest(
        [
            ids,
            addresses,
            base,
            {s["domain"]: s["id"] for s in original},
            memberships(users),
        ]
    )
    return baseline, ids, groups, uid, person, group, service, granted


def advance(
    api,
    before,
    after,
    connector,
    review,
    folder,
    owners,
    step,
    *,
    withdraw=False,
    offline_restore=False,
    plan=None,
    subject=None,
):
    """Read back the entire inventory on every entry. Make at most one API write."""
    with journal(folder) as (record, save):
        binding = digest(
            [
                before.fingerprint(),
                after.fingerprint(),
                review,
                connector,
                offline_restore,
                *([subject] if subject is not None else []),
            ]
        )
        if record is not None:
            require(
                record.keys()
                == {"review", "inventory", "group", "service", "withdraw", "pending"}
                and record["review"] == binding
                and record["pending"]
                in (
                    "group",
                    "service",
                    "grant",
                    "granted",
                    "withdraw",
                    "withdrew",
                    "remove-service",
                    "remove-group",
                    "withdrawn",
                )
                and type(record["withdraw"]) is bool
                and (withdraw or not record["withdraw"])
            )
        baseline, ids, groups, uid, person, group, service, granted = inspect(
            api,
            before,
            after,
            connector,
            record,
            offline_restore=offline_restore,
            plan=plan,
            subject=subject,
        )
        if record is None:
            require(not withdraw)
            record = {
                "review": binding,
                "inventory": baseline,
                "group": None,
                "service": None,
                "withdraw": False,
                "pending": None,
            }
        require(record["inventory"] == baseline)
        owners(groups, uid, granted)
        # A lost create reply must never authorize adoption or removal by name.
        # For a lost DELETE reply only absence of the recorded ID is acceptable.
        if record["service"] != service:
            require(record["pending"] == "remove-service" and group and service is None)
            record["service"] = None
        if record["group"] != group:
            require(record["pending"] == "remove-group" and group is None)
            record["group"] = None
        # Do not restore a grant that vanished outside this transaction.
        if record["pending"] in ("granted", "grant"):
            require(granted or withdraw)
        if granted:
            require(record["pending"] in ("grant", "granted", "withdraw"))
        if (withdraw and not group) or (not withdraw and granted):
            record.update(
                withdraw=withdraw, pending="withdrawn" if withdraw else "granted"
            )
            save(record)
            return True

        def intent(action):
            step(action)
            record.update(withdraw=withdraw, pending=action)
            save(record)

        new = after.profiles()[-1]
        if not withdraw and not group:
            require(record["pending"] is None)
            intent("group")
            row = api(GROUPS, "POST", {"name": new.tester_group, "peers": []})
            identifier = enroll.identifier(row["id"])
            require(
                identifier not in groups.values()
                and row["name"] == new.tester_group
                and not row.get("peers")
            )
            record["group"] = identifier
            save(record)
        elif not withdraw and not service:
            require(record["pending"] == "group")
            spec = proxy_check.service_specs(ids, groups, deployment=after)[-1]
            intent("service")
            row = api(SERVICES, "POST", spec)
            require(row["domain"] == new.host("desktop"))
            record["service"] = enroll.identifier(row["id"])
            save(record)
        elif granted == withdraw:
            extra = [groups["DOD users"], group] if subject is not None else [group]
            values = sorted(person["auto_groups"] + ([] if withdraw else extra))
            intent("withdraw" if withdraw else "grant")
            api(
                USERS + "/" + person["id"],
                "PUT",
                {"auto_groups": values, "role": "user", "is_blocked": False},
            )
            record["pending"] = "withdrew" if withdraw else "granted"
            save(record)
        elif service:
            intent("remove-service")
            api(SERVICES + "/" + service, "DELETE")
        else:
            intent("remove-group")
            api(GROUPS + "/" + group, "DELETE")
        return False
