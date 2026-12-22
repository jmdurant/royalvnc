"""Rehearse the second tile only inside an isolated NetBird recovery container."""

import hashlib
import io
import json
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from http.client import HTTPResponse
from urllib.parse import urlencode

if __package__:
    from . import application_route as route
    from . import enroll, pilot, proxy_check, proxy_source
    from . import enrollment_login as login
else:
    import application_route as route
    import enroll
    import enrollment_login as login
    import proxy_check
    import proxy_source

    import pilot

GROUPS = "/api/groups"
USERS = "/api/users"
SERVICES = proxy_check.SERVICES
require = route.require


def step(label):
    print("step=access-" + label, file=sys.stderr, flush=True)


def channel(cid):
    """HTTP on the isolated server's loopback. Pass headers and body only via stdin."""
    require(re.fullmatch("[0-9a-f]{64}", cid))
    info = json.loads(subprocess.check_output(["docker", "inspect", cid], timeout=5))[0]
    require(
        info["Id"] == cid
        and re.fullmatch("/dod-offline-[0-9a-f]{24}", info["Name"])
        and info["HostConfig"]["NetworkMode"] == "none"
        and not info["HostConfig"]["PortBindings"]
        and info["HostConfig"]["LogConfig"]["Type"] == "none"
        and info["State"]["Running"]
    )

    def request(path, method="GET", body=None, *, session=None):
        require(re.fullmatch(r"/(?:oauth2|api)/[!-~]+", path))
        require(method in ("GET", "POST", "PUT", "DELETE"))
        headers = [
            method + " " + path + " HTTP/1.0",
            "Host: localhost",
            "Connection: close",
        ]
        data = b""
        if session is not None:
            require(
                path.startswith("/api/")
                and re.fullmatch(r"[A-Za-z0-9._~-]{32,16384}", session)
            )
            headers.append("Authorization: Bearer " + session)
            if body is not None:
                headers.append("Content-Type: application/json")
                data = json.dumps(body).encode()
        else:
            require(path.startswith("/oauth2/") and method in ("GET", "POST"))
            if body is not None:
                headers.append("Content-Type: application/x-www-form-urlencoded")
                data = urlencode(body).encode()
        headers.append("Content-Length: " + str(len(data)))
        raw = ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + data
        result = subprocess.check_output(
            [
                "docker",
                "exec",
                "-i",
                cid,
                "timeout",
                "7",
                "bash",
                "-ec",
                "exec 3<>/dev/tcp/127.0.0.1/8080; cat >&3; head -c 1100000 <&3",
            ],
            input=raw,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        require(len(result) < 1100000)

        class Reply:
            def makefile(self, mode):
                return io.BytesIO(result)

        with HTTPResponse(Reply()) as response:
            response.begin()
            data = response.read()
            require(len(data) <= 2**20)
            return response.status, response.getheader("Location", ""), data

    return request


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


def verify_owner(root, site, groups, connector, uid, *, granted):
    """Read membership from the running copy, independent of the HTTP responses."""
    path = root / "store.db"
    require(path.resolve() == path and path.is_file())
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("BEGIN")
        ((account,),) = db.execute("SELECT id FROM accounts").fetchall()
        desktops = {
            groups[m.tester_group]: m.peer_prefix + "-guests"
            for m in site.profiles()
            if m.tester_group in groups
        }
        report = proxy_source.ownership(
            db, account, connector, groups["DOD users"], desktops
        )
    for member in site.profiles():
        expected = None
        key = member.peer_prefix + "-guests"
        if not member.application or granted:
            expected = hashlib.sha256(
                f"{report['nonce']}:{key}:{uid}".encode()
            ).hexdigest()
        require(report["owners"].get(key) == expected)


def exercise(cid, root, settings):
    step("login")
    request = channel(cid)
    site = pilot.profile()
    after = pilot.deployment.parse(settings)
    require(not site.additional_desktops and after.profiles()[:-1] == site.profiles())
    require(
        after.profiles()[-1].application and not after.profiles()[-1].provider_client
    )
    token = login.authorize(
        request,
        site.controller_origin,
        site.origin("login") + "/oauth2",
        offline_restore=True,
    )

    def api(path, method="GET", body=None):
        status, location, raw = request(path, method, body, session=token)
        if status not in (200, 201, 204) or location:
            step(method.lower() + "-" + str(status))
            raise ValueError("Controller refused rehearsal")
        return login.parse(raw) if raw else None

    step("owner")
    owner = api(login.SELF)
    require(
        owner["role"] == "owner"
        and owner["email"] == pilot.OWNER
        and owner["is_current"] is True
        and owner["is_service_user"] is False
        and owner["pending_approval"] is False
        and owner["is_blocked"] is False
    )
    step("inventory")
    (provider,) = api(pilot.PROVIDERS)
    require(provider["type"] == "google")
    rows = api(GROUPS)
    groups = {g["name"]: enroll.identifier(g["id"]) for g in rows}
    require(len(rows) == len(groups) == len(set(groups.values())))
    require(set(groups) == pilot.required_groups() | {"All", site.tester_group})
    require(not api("/api/networks") and not api("/api/routes"))
    services = api(SERVICES)
    users = api(USERS)
    uid = route.tester(site, groups, users, provider["id"])
    (person,) = [
        u for u in users if groups[site.tester_group] in (u["auto_groups"] or [])
    ]
    ids, _ = route.inventory(
        site, after, groups, api(enroll.PEERS), services, offline_restore=True
    )
    step("proxy")
    (cluster,) = api(proxy_check.CLUSTERS)
    require(cluster["address"] == site.domain and cluster["online"] is True)
    step("owners")

    def owners(expected, granted):
        verify_owner(root, after, expected, provider["id"], uid, granted=granted)

    grant_cycle(api, site, after, ids, groups, services, users, person, owners)


def grant_cycle(api, site, after, ids, groups, services, users, person, owners):
    """Read back each transition. Grant last, withdraw first, then remove the empty group."""
    new = after.profiles()[-1]
    require(new.tester_group.casefold() not in {g.casefold() for g in groups})
    user = person["id"]
    require(re.fullmatch(r"[a-zA-Z0-9_-]{8,180}", user))
    old = memberships(users)
    original = {s["domain"]: s["id"] for s in services}

    def check(expected_groups, expected_services, expected_users):
        rows = api(GROUPS)
        require(
            len(rows) == len(expected_groups)
            and {g["name"]: g["id"] for g in rows} == expected_groups
        )
        current = api(SERVICES)
        require({s["domain"]: s["id"] for s in current} == expected_services)
        route.check_services(
            site if expected_services == original else after,
            ids,
            expected_groups,
            current,
        )
        require(memberships(api(USERS)) == expected_users)
        owners(expected_groups, expected_users != old)

    owners(groups, False)
    step("group")
    record = api(GROUPS, "POST", {"name": new.tester_group, "peers": []})
    group = enroll.identifier(record["id"])
    require(
        group not in groups.values()
        and record["name"] == new.tester_group
        and not record.get("peers")
    )
    expanded = {**groups, new.tester_group: group}
    check(expanded, original, old)
    step("service")
    spec = proxy_check.service_specs(ids, expanded, deployment=after)[-1]
    created = api(SERVICES, "POST", spec)
    service = enroll.identifier(created["id"])
    require(
        service not in original.values() and created["domain"] == new.host("desktop")
    )
    published = {**original, created["domain"]: service}
    check(expanded, published, old)

    def set_groups(values):
        api(
            USERS + "/" + user,
            "PUT",
            {"auto_groups": values, "role": "user", "is_blocked": False},
        )

    step("grant")
    allowed = sorted([*person["auto_groups"], group])
    updated = {**old, user: (*old[user][:-1], allowed)}
    set_groups(allowed)
    check(expanded, published, updated)
    step("withdraw")
    set_groups(person["auto_groups"])
    check(expanded, published, old)
    step("remove-service")
    api(SERVICES + "/" + service, "DELETE")
    check(expanded, original, old)
    step("remove-group")
    api(GROUPS + "/" + group, "DELETE")
    check(groups, original, old)
