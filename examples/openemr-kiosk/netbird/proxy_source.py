"""Read only the connected embedded peer and approved routing data on NetBird 0.85.2."""

import ipaddress
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path


def resolve(db, settings, *, with_peers=False):
    # Ordinary /api/peers omits embedded clients. Do not read login or session keys.
    domain, workspace, desktop, group, prefix, token_id, *extra = settings
    (peer,) = db.execute(
        """
        SELECT p.ip, p.account_id
        FROM peers p
        JOIN peer_connections c ON c.peer_id=p.id AND c.account_id=p.account_id
        JOIN management_instances m ON m.id=c.instance_id
        JOIN proxies x ON x.cluster_address=p.proxy_meta_cluster AND x.account_id=p.account_id
        JOIN proxy_access_tokens t ON t.account_id=p.account_id
        WHERE p.ephemeral=1 AND p.proxy_meta_embedded=1 AND p.proxy_meta_cluster=?
          AND x.status='connected' AND x.disconnected_at IS NULL AND t.id=? AND t.revoked=0
          AND t.expires_at IS NULL AND t.name=?
          AND unixepoch('now')-unixepoch(x.last_seen) BETWEEN 0 AND 100
          AND unixepoch('now')-unixepoch(m.last_seen) BETWEEN 0 AND 100
    """,
        (domain, token_id, prefix + "-proxy"),
    ).fetchall()
    ip, account = peer
    source = ipaddress.IPv4Address(json.loads(ip))
    if source not in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("Unexpected embedded source")
    broker = prefix + "-broker"
    expected = {workspace: ("DOD users", {("/", broker, 8445)})}
    if len(extra) % 3:
        raise ValueError("Incomplete desktop route")
    seen_groups, seen_peers = {"dod users"}, {broker}
    for host, name, guest in [
        (desktop, group, prefix + "-guests"),
        *zip(extra[::3], extra[1::3], extra[2::3], strict=True),
    ]:
        if host in expected or name.casefold() in seen_groups or guest in seen_peers:
            raise ValueError("Duplicate desktop route")
        seen_groups.add(name.casefold())
        seen_peers.add(guest)
        expected[host] = (
            name,
            {("/workspace", broker, 8445), ("/open", guest, 8444), ("/", guest, 8443)},
        )
    addresses = {}
    for name in seen_peers:
        records = db.execute(
            "SELECT ip FROM peers WHERE account_id=? AND name=? AND ephemeral=0",
            (account, name),
        ).fetchall()
        if len(records) != 1:
            raise ValueError("Ambiguous peer")
        if with_peers and name != broker:
            address = ipaddress.IPv4Address(json.loads(records[0][0]))
            if (
                address not in ipaddress.ip_network("100.64.0.0/10")
                or address == source
                or str(address) in addresses.values()
            ):
                raise ValueError("Unexpected desktop tunnel address")
            addresses[name] = str(address)
    rows = db.execute(
        """SELECT id,domain,auth FROM services WHERE account_id=?
        AND proxy_cluster=? AND enabled=1 AND terminated=0 AND pass_host_header=1
        AND meta_status='active' AND mode='http'""",
        (account, domain),
    ).fetchall()
    if (
        len(rows) != len(expected)
        or {row[1] for row in rows} != expected.keys()
        or db.execute("SELECT COUNT(*) FROM services").fetchone() != (len(expected),)
    ):
        raise ValueError("Unexpected active services")
    for service, host, auth in rows:
        name, routes = expected[host]
        ((group_id,),) = db.execute(
            "SELECT id FROM groups WHERE account_id=? AND name=?", (account, name)
        ).fetchall()
        if json.loads(auth) != {
            "bearer_auth": {"enabled": True, "distribution_groups": [group_id]}
        }:
            raise ValueError("Different authentication policy")
        targets = db.execute(
            """SELECT t.path,p.name,t.port FROM targets t
            JOIN peers p ON t.target_id=p.id AND t.account_id=p.account_id
            WHERE t.account_id=? AND t.service_id=? AND t.target_type='peer' AND p.ephemeral=0
            AND t.enabled=1 AND t.protocol='https' AND t.access_action='inherit' AND t.skip_tls_verify=0
            AND t.direct_upstream=0 AND t.custom_headers IS NULL AND t.path_rewrite='' AND t.middlewares IS NULL
        """,
            (account, service),
        ).fetchall()
        if (
            set(targets) != routes
            or len(targets) != len(routes)
            or db.execute(
                "SELECT COUNT(*) FROM targets WHERE service_id=?", (service,)
            ).fetchone()
            != (len(routes),)
        ):
            raise ValueError("Unexpected backend")
    if with_peers:
        return {"ip": str(source), "peers": addresses}
    return str(source)


def logins(db, settings):
    """Timing only. Never read encrypted emails, keys or browser sessions."""
    resolve(db, settings)
    domain, _, desktop, group, *_ = settings
    ((account, desk, common),) = db.execute(
        """SELECT s.account_id,d.id,c.id FROM services s
        JOIN groups d ON d.account_id=s.account_id AND d.name=?
        JOIN groups c ON c.account_id=s.account_id AND c.name='DOD users'
        WHERE s.domain=? AND s.proxy_cluster=? AND d.id<>c.id""",
        (group, desktop, domain),
    ).fetchall()
    assigned, other = [], []
    for role, blocked, pending, groups, timestamp in db.execute(
        """SELECT role,blocked,pending_approval,auto_groups,
        CASE WHEN last_login IS NULL OR last_login LIKE '0001-%' THEN 0
             ELSE unixepoch(last_login) END
        FROM users WHERE account_id=? AND is_service_user=0""",
        (account,),
    ):
        memberships = json.loads(groups)
        if not isinstance(memberships, list) or timestamp is None:
            raise ValueError("Unknown login record")
        if desk in memberships:
            if (role, blocked, pending) != ("user", 0, 0) or (
                len(memberships) != 2 or common not in memberships
            ):
                raise ValueError("Unexpected desktop membership")
            assigned.append(timestamp)
        else:
            other.append(timestamp)
    (value,) = assigned
    return [value, max(other, default=0)]


def source_args(cfg, token):
    if token["profile"] != cfg.fingerprint():
        raise ValueError("Different controller")
    args = [
        cfg.domain,
        cfg.host("workspace"),
        cfg.host("desktop"),
        cfg.tester_group,
        cfg.peer_prefix,
        token["id"],
    ]
    for member in cfg.profiles()[1:]:
        args.extend(
            (
                member.host("desktop"),
                member.tester_group,
                member.peer_prefix + "-guests",
            )
        )
    return args


def lookup(timing=False):
    import demo
    import retained_proxy

    import pilot

    cfg = pilot.profile()
    args = source_args(cfg, pilot.check_private(retained_proxy.TOKEN))
    source = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--memory=96m",
            "--pids-limit=20",
            "-v",
            "dod-netbird-pilot_data:/data:ro",
            "-v",
            str(Path(__file__).resolve()) + ":/reader.py:ro",
            demo.PYTHON,
            "python",
            "-B",
            "/reader.py",
            "times" if timing else "routes",
            *args,
        ],
        timeout=10,
        text=True,
    ).strip()
    if timing:
        print(json.dumps(json.loads(source)))
        return
    report = json.loads(source)
    if report.keys() != {"ip", "peers"} or set(report["peers"]) != {
        m.peer_prefix + "-guests" for m in cfg.profiles()
    }:
        raise ValueError("Incomplete controller report")
    print(json.dumps({"profile": cfg.fingerprint(), **report}))


if __name__ == "__main__":
    if sys.argv[1:] == ["source"]:
        lookup()
    elif sys.argv[1:] == ["logins"]:
        lookup(timing=True)
    elif sys.argv[1] in ("read", "times", "routes"):
        with closing(sqlite3.connect("file:/data/store.db?mode=ro", uri=True)) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            if sys.argv[1] == "times":
                print(json.dumps(logins(conn, sys.argv[2:])))
            elif sys.argv[1] == "routes":
                print(json.dumps(resolve(conn, sys.argv[2:], with_peers=True)))
            else:
                print(resolve(conn, sys.argv[2:]))
    else:
        sys.exit(1)
