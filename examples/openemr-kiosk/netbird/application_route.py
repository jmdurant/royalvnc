"""Inspect the existing pilot and plan one additional application for its tester."""

import contextlib
import hashlib
import io
import json
import re
import subprocess
import sys

if __package__:
    from . import (
        enroll,
        enrollment_login,
        pilot,
        proxy_check,
        proxy_source,
        retained_proxy,
    )
else:
    import enroll
    import enrollment_login
    import proxy_check
    import proxy_source
    import retained_proxy

    import pilot


def require(condition):
    if not condition:
        raise ValueError("Unexpected application route")


def active_user(user, connector, expected):
    uid = proxy_source.google_subject(user["id"], connector)
    require(
        uid
        and user["idp_id"] == connector
        and user["role"] == "user"
        and user["status"] == "active"
        and user["is_blocked"] is False
        and user["pending_approval"] is False
        and user["is_service_user"] is False
        and sorted(user["auto_groups"]) == sorted(expected)
    )
    return uid


def tester(site, groups, users, connector):
    """The current clinician must be the sole owner of each original tile."""
    grants = [groups[m.tester_group] for m in site.profiles()]
    (user,) = [u for u in users if set(grants).intersection(u["auto_groups"] or [])]
    return active_user(user, connector, [groups["DOD users"], *grants])


def addition(before, after):
    require(
        before.assignment == "https"
        and not before.application
        and not before.clinic_access
        and after.profiles()[:-1] == before.profiles()
    )
    member = after.profiles()[-1]
    if before.additional_desktops:
        require(
            len(before.additional_desktops) == 1
            and before.profiles()[1].application
            and member.clinic_access == pilot.deployment.CREDENTIALING
        )
    else:
        require(member.application and not member.provider_client)
    return member


def inventory(before, after, groups, peers, services, *, offline_restore=False):
    """Keep the existing services exact and the intended guest unassigned."""
    member = addition(before, after)
    require(member.tester_group.casefold() not in {g.casefold() for g in groups})
    ids = {}
    addresses = {}
    roles = [
        (before, "frontend"),
        (before, "broker"),
        *((m, "guests") for m in after.profiles()),
    ]
    require(len(peers) == len(roles))
    for profile, role in roles:
        name = profile.peer_prefix + "-" + role
        (peer,) = [p for p in peers if p["name"] == name]
        online = role != "guests"
        if offline_restore and online:
            # Only the saved heartbeat is available for infrastructure peers.
            require(type(peer["connected"]) is bool)
            online = peer["connected"]
        identifier, address = enroll.validate_peer(
            peer, name, groups["DOD " + role], online=online
        )
        require(identifier not in ids.values() and address not in addresses.values())
        key = name if role == "guests" else role
        ids[key] = identifier
        addresses[key] = address
    check_services(before, ids, groups, services)
    return ids, addresses


def check_services(site, ids, groups, services):
    specs = proxy_check.service_specs(ids, groups, deployment=site)
    require(
        len(services) == len(specs)
        and len({s["id"] for s in services}) == len(services)
    )
    for spec in specs:
        (actual,) = [s for s in services if s["domain"] == spec["domain"]]
        retained_proxy.validate_service(spec, actual)
        require(
            actual["proxy_cluster"] == site.domain
            and actual["terminated"] is False
            and actual["private"] is False
            and actual["listen_port"] == 0
            and actual["port_auto_assigned"] is False
            and all(
                not t.get("options") and t["access_action"] == "inherit"
                for t in actual["targets"]
            )
        )


def plan(site, candidate, groups, users, connector, peers, services, source, nonce):
    require(not site.additional_desktops)
    ids, addresses = inventory(site, candidate, groups, peers, services)
    uid = tester(site, groups, users, connector)
    new = candidate.profiles()[-1]
    old_peer = site.peer_prefix + "-guests"
    new_peer = new.peer_prefix + "-guests"
    require(
        source["profile"] == site.fingerprint()
        and source["peers"] == {old_peer: addresses[old_peer]}
        and source["owners"]
        == {
            old_peer: hashlib.sha256(
                f"{source['nonce']}:{old_peer}:{uid}".encode()
            ).hexdigest()
        }
        and source["ip"] not in addresses.values()
        and re.fullmatch("[a-f0-9]{32}", nonce)
    )
    fingerprint = service_plan(site, candidate, ids, addresses, groups, services)
    return {
        "service_plan": fingerprint,
        "frontend": addresses["frontend"],
        "application_peer": addresses[new_peer],
        "tester": hashlib.sha256(
            f"{nonce}:application-review:{new_peer}:{uid}".encode()
        ).hexdigest(),
        "active": source,
    }


def service_plan(site, candidate, ids, addresses, groups, services):
    new = candidate.profiles()[-1]
    # Never present an uncreated NetBird group as a live controller report.
    request = {"name": new.tester_group, "peers": []}
    # Resolve the plan by group name. Only a later transaction may bind the group's ID.
    names = {g: g for g in (*groups, new.tester_group)}
    spec = proxy_check.service_specs(ids, names, deployment=candidate)[-1]
    require(
        spec["domain"] == new.host("desktop")
        and spec["auth"]
        == {"bearer_auth": {"enabled": True, "distribution_groups": [new.tester_group]}}
    )
    return hashlib.sha256(
        json.dumps(
            [
                site.fingerprint(),
                candidate.fingerprint(),
                ids,
                addresses,
                groups,
                request,
                spec,
                sorted(s["id"] for s in services),
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()


def current(request):
    site = pilot.profile()
    after = pilot.deployment.parse(request["candidate"])
    require(
        site.fingerprint() == request["current"]
        and after.fingerprint() == request["after"]
    )
    pin = hashlib.sha256((pilot.PRIVATE / "tls.crt").read_bytes()).hexdigest()
    with enrollment_login.session(site, pin, review_only=True):
        with contextlib.redirect_stdout(io.StringIO()):
            providers, groups, users = pilot.inspect_pilot()
        (provider,) = providers
        (cluster,) = pilot.api(proxy_check.CLUSTERS)
        (token,) = [row for row in pilot.api(proxy_check.TOKENS) if not row["revoked"]]
        record = pilot.check_private(retained_proxy.TOKEN)
        require(
            provider["type"] == "google"
            and cluster["address"] == site.domain
            and cluster["online"] is True
            and cluster["connected_proxies"] == 1
            and record["profile"] == site.fingerprint()
            and record["id"] == token["id"]
            and record["name"] == token["name"] == site.peer_prefix + "-proxy"
            and not token.get("expires_at")
            and not any(
                k["valid"] or k["name"] == after.profiles()[-1].peer_prefix + "-guests"
                for k in pilot.api(enroll.KEYS) or []
            )
        )
        source = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", "proxy_source.py", "source"], timeout=25
            ),
            object_pairs_hook=pilot.deployment.unique,
        )
        result = plan(
            site,
            after,
            groups,
            users,
            provider["id"],
            pilot.api(enroll.PEERS),
            pilot.api(proxy_check.SERVICES),
            source,
            request["nonce"],
        )
        require(pilot.profile() == site)
    return result


def inspect(request):
    print(json.dumps(current(request)))
