"""Controller half of first enrollment. Run over the operator's private SSH pipe."""

import contextlib
import hashlib
import io
import ipaddress
import json
import os
import re
import sys
import time

if __package__:
    from netbird import pilot
else:
    import pilot

KEYS = "/api/setup-keys"
PEERS = "/api/peers"
GUEST_FLAGS = {
    "disable_client_routes": True,
    "disable_server_routes": True,
    "disable_dns": True,
    "disable_firewall": False,
    "server_ssh_allowed": False,
    "server_vnc_allowed": False,
    "remote_jobs_allowed": False,
}


def require(valid):
    if not valid:
        raise ValueError("Unexpected NetBird enrollment state")


def send(**values):
    print(json.dumps(values), flush=True)


def receive():
    line = sys.stdin.readline(16384)
    require(line.endswith("\n"))
    return json.loads(line, object_pairs_hook=pilot.deployment.unique)


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", value))
    return value


def inventory():
    return pilot.api(PEERS) or []


def validate_peer(peer, name, group, *, online=True):
    require(
        peer["name"] == name
        and peer["connected"] is online
        and peer["user_id"] in ("", None)
        and peer["approval_required"] is False
        and peer["login_expired"] is False
        and peer["ephemeral"] is False
        and peer.get("ssh_enabled") is False
    )
    flags = peer.get("local_flags")
    require(
        isinstance(flags, dict)
        and all(flags.get(key) is value for key, value in GUEST_FLAGS.items())
    )
    members = [g["id"] for g in peer["groups"] if g["name"] != "All"]
    require(members == [group])
    address = ipaddress.IPv4Address(peer["ip"])
    require(address in ipaddress.IPv4Network("100.64.0.0/10"))
    return identifier(peer["id"]), str(address)


def connected(name, group, *, attempts=30):
    for _ in range(attempts):
        matches = [p for p in inventory() if p["name"] == name]
        require(len(matches) <= 1)
        if matches and matches[0]["connected"]:
            return validate_peer(matches[0], name, group)
        time.sleep(1)
    raise TimeoutError("Controller did not confirm the new peer")


@contextlib.contextmanager
def one_time(name, group):
    require(not any(p["name"] == name for p in inventory()))
    require(not any(k["name"] == name for k in pilot.api(KEYS) or []))
    row = pilot.api(
        KEYS,
        "POST",
        {
            "name": name,
            "type": "one-off",
            "expires_in": 3600,
            "auto_groups": [group],
            "usage_limit": 1,
            "ephemeral": False,
        },
    )
    key_id = identifier(row["id"])
    try:
        require(
            row["name"] == name
            and row["type"] == "one-off"
            and row["auto_groups"] == [group]
            and row["usage_limit"] == 1
            and row["ephemeral"] is False
            and row["revoked"] is False
            and row["used_times"] == 0
            and row["valid"] is True
            and row["state"] == "valid"
            and row["allow_extra_dns_labels"] is False
            and re.fullmatch(r"[a-zA-Z0-9-]{24,100}", row["key"])
        )
        yield row["key"]
        state = pilot.api(KEYS + "/" + key_id)
        require(
            state["id"] == key_id
            and state["used_times"] == 1
            and state["auto_groups"] == [group]
        )
    finally:
        pilot.api(KEYS + "/" + key_id, "DELETE")
        require(not any(k["id"] == key_id for k in pilot.api(KEYS) or []))


def serve(*, lab=False, rehearsal=None, review_only=False):
    require(lab or rehearsal is None)
    require(not (lab and review_only))
    if not lab:
        return register(lab=False, review_only=review_only)
    # Only an empty, private synthetic controller may own this rollback.
    require(
        pilot.profile().zone == "example.invalid"
        and pilot.configured_origin() == pilot.local_origin()
    )
    pilot.require_empty()
    created = []
    try:
        register(lab=True, created=created, rehearsal=rehearsal)
    finally:
        # Do not remove a peer by name alone. Its authenticated API response
        # must have matched the one-off key's group and the guest's address.
        for identity in created:
            if any(p["id"] == identity for p in inventory()):
                pilot.api(PEERS + "/" + identity, "DELETE")
        pilot.require_empty()


def register(
    *, lab, created=None, rehearsal=None, review_only=False, login=None, reconnect=False
):
    os.umask(0o077)
    require(not sys.stdout.isatty() and not sys.stdin.isatty())
    site = pilot.profile()
    request = receive()
    require(request["current"] == site.fingerprint())
    candidate = pilot.deployment.parse(request["candidate"])
    old = site.profiles()
    members = candidate.profiles()[len(old) :]
    require(
        site.assignment == "https"
        and members
        and candidate.profiles()[: len(old)] == old
    )
    require(rehearsal is None or (lab and len(members) == 1 and members[0].application))
    cert = (pilot.PRIVATE / "tls.crt").read_bytes()
    pin = hashlib.sha256(cert).hexdigest()
    if lab:
        pilot.require_empty()
    else:
        require(pilot.configured_origin() == pilot.demo_origin())
    require(not lab or (login is None and not reconnect))
    context = (
        login(site, pin, review_only=review_only or reconnect)
        if login
        else contextlib.nullcontext()
    )
    with context:
        if reconnect:
            return resume_members(members, pin, review_only)
        enroll_members(members, cert, pin, lab, created, rehearsal, review_only)


def resume_members(members, pin, review_only):
    """Prove the previously enrolled devices came back without issuing a key."""
    with contextlib.redirect_stdout(io.StringIO()):
        providers, groups, _ = pilot.inspect_pilot()
    require(bool(providers))
    group = identifier(groups["DOD guests"])
    initial = inventory()
    keys = {k["name"] for k in pilot.api(KEYS) or []}
    peers = {}
    for m in members:
        name = m.peer_prefix + "-guests"
        require(name not in keys and name not in peers)
        (peer,) = [p for p in initial if p["name"] == name]
        peers[name] = validate_peer(peer, name, group, online=False)
    require(
        all(
            len(set(values)) == len(members)
            for values in zip(*peers.values(), strict=True)
        )
    )
    send(
        pin=pin,
        peers=hashlib.sha256(json.dumps(peers, sort_keys=True).encode()).hexdigest(),
    )
    if review_only:
        return
    for m, (name, identity) in zip(members, peers.items(), strict=True):
        require(receive() == {"ready": m.vmid, "pin": pin})
        send(resume=m.vmid)
        require(receive() == {"vmid": m.vmid, "address": identity[1]})
        require(connected(name, group) == identity)
        send(verified=m.vmid)
    require(receive() == {"verify": True})
    for name, identity in peers.items():
        require(connected(name, group) == identity)
    send(confirmed=len(peers))


def enroll_members(members, cert, pin, lab, created, rehearsal, review_only):
    with contextlib.redirect_stdout(io.StringIO()):
        providers, groups, _ = pilot.inspect_pilot()
    require(bool(providers) != lab)
    group = identifier(groups["DOD guests"])
    names = [m.peer_prefix + "-guests" for m in members]
    require(set(names).isdisjoint(p["name"] for p in inventory()))
    if review_only:
        require(
            not lab and set(names).isdisjoint(k["name"] for k in pilot.api(KEYS) or [])
        )
        send(pin=pin)
        return
    send(pin=pin, **({"cert": cert.decode()} if lab else {}))
    peers = []
    for m, name in zip(members, names, strict=True):
        require(receive() == {"ready": m.vmid, "pin": pin})
        with one_time(name, group) as key:
            send(vmid=m.vmid, key=key)
            confirmation = receive()
            identity, address = connected(name, group)
            require(confirmation == {"vmid": m.vmid, "address": address})
            if lab:
                created.append(identity)
        peers.append((identity, address))
        send(verified=m.vmid)
    require(receive() == {"verify": True})
    require(len({x[0] for x in peers}) == len(set(names)) == len({x[1] for x in peers}))
    for name, peer in zip(names, peers, strict=True):
        require(connected(name, group) == peer)
    send(confirmed=len(peers))
    if lab:
        if rehearsal is not None:
            rehearsal(names[0], group, peers[0])
        require(receive() == {"remove": True})
        for identity, _ in peers:
            pilot.api(PEERS + "/" + identity, "DELETE")
        pilot.require_empty()
        send(removed=True)


if __name__ == "__main__":
    try:
        serve()
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        sys.exit(
            f"Controller enrollment stopped ({type(exc).__name__}). Verify guest peers and setup key cleanup."
        )
