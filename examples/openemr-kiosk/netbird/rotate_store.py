"""Offline rotation for a known NetBird 0.85.2 pilot schema. Use a disposable copy."""

import base64
import copy
import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import closing

# Pin the exact schema reviewed for the empty clinic. Refuse new versions,
# optional integrations, additional enrollments and unreviewed encrypted data.
SCHEMAS = {
    "store": "116526a70675d2257aea5bfdd49a470438ea85949f3cf28639bf2e8fa8dfd937",
    "events": "fbe53bf2e57bb9f1fb3b6ccac38772af639f1e27bbaacf3b4d3bb517d28692de",
    "idp": "5ddf8521d735c26d5d614ed5da9039f37727578a2eda9a58fd1e40dd200e32e1",
}


def require(value):
    if not value:
        raise ValueError("Unexpected controller rotation inputs")


def db_path(root, name):
    path = root / (name + ".db")
    require(path.is_file() and path.resolve() == path and path.stat().st_nlink == 1)
    return path.as_uri()


def check_staged(db, staged):
    """Require every permanent peer and its exact targets, including an inactive guest."""
    import ipaddress

    names = staged["peers"]
    count = 5 if "review_group" in staged else 4
    require(len(names) == len(set(names)) == count)
    require("review_host" not in staged or count == 5)
    require(count == 4 or "application" in staged)
    (account,) = db.execute("SELECT id FROM accounts").fetchone()
    peers = db.execute(
        """SELECT id, name, ip FROM peers
        WHERE ephemeral=0 AND account_id=? AND coalesce(user_id,'')=''
        AND peer_status_login_expired=0 AND peer_status_requires_approval=0 AND ssh_enabled=0""",
        (account,),
    ).fetchall()
    require(len(peers) == count and {row[1] for row in peers} == set(names))
    addresses = set()
    for key, name, raw in peers:
        address = ipaddress.IPv4Address(json.loads(raw))
        require(
            address in ipaddress.ip_network("100.64.0.0/10")
            and address not in addresses
        )
        addresses.add(address)
        groups = db.execute(
            """SELECT g.name FROM group_peers p LEFT JOIN groups g
                 ON p.account_id=g.account_id AND p.group_id=g.id
                 WHERE p.account_id=? AND p.peer_id=? ORDER BY g.name""",
            (account, key),
        ).fetchall()
        role = {names[0]: "frontend", names[1]: "broker"}.get(name, "guests")
        require(groups == [("All",), ("DOD " + role,)])
    for group, host in (("group", "application"), ("review_group", "review_host")):
        if group not in staged:
            continue
        matches = db.execute(
            "SELECT id,name FROM groups WHERE lower(name)=lower(?) AND account_id=?",
            (staged[group], account),
        ).fetchall()
        if host in staged:
            require(len(matches) == 1 and matches[0][1] == staged[group])
            require(
                not db.execute(
                    "SELECT 1 FROM group_peers WHERE group_id=?", (matches[0][0],)
                ).fetchone()
            )
        else:
            require(not matches)
    for table in ("routes", "network_routers", "network_resources", "networks"):
        require(not db.execute("SELECT 1 FROM " + table + " LIMIT 1").fetchone())
    workspace, desktop = staged["hosts"]
    expected = {
        (workspace, "/", names[1], 8445),
        (desktop, "/workspace", names[1], 8445),
        (desktop, "/open", names[2], 8444),
        (desktop, "/", names[2], 8443),
    }
    routes = [(workspace, "DOD users"), (desktop, staged.get("primary_group"))]
    for index, host, group in (
        (3, "application", "group"),
        (4, "review_host", "review_group"),
    ):
        if host in staged:
            app = staged[host]
            require(app not in {value for value, _ in routes})
            routes.append((app, staged[group]))
            expected.update(
                {
                    (app, "/workspace", names[1], 8445),
                    (app, "/open", names[index], 8444),
                    (app, "/", names[index], 8443),
                }
            )
    if "application" in staged:
        verify_published(db, account, routes, staged.get("owner_pins"))
    rows = db.execute(
        """SELECT s.domain,t.path,p.name,t.port FROM targets t
          JOIN peers p ON t.target_id=p.id AND p.account_id=t.account_id
          JOIN services s ON s.id=t.service_id AND s.account_id=t.account_id
          WHERE t.account_id=? AND p.ephemeral=0 AND t.enabled=1 AND t.target_type='peer'
          AND t.protocol='https' AND t.access_action='inherit' AND t.skip_tls_verify=0
          AND t.direct_upstream=0 AND t.custom_headers IS NULL AND t.path_rewrite=''
          AND t.middlewares IS NULL AND s.enabled=1 AND s.mode='http' AND s.terminated=0
          AND s.pass_host_header=1 AND s.proxy_cluster=? AND s.private=0
          AND s.listen_port=0 AND s.port_auto_assigned=0 AND s.rewrite_redirects=0
          AND s.source='permanent' AND s.source_peer='' AND s.access_groups IS NULL
          AND s.restrictions='{}'""",
        (account, staged["domain"]),
    ).fetchall()
    require(
        len(rows) == len(expected)
        and set(rows) == expected
        and db.execute("SELECT count(*) FROM targets").fetchone() == (len(expected),)
        and db.execute("SELECT count(*) FROM services").fetchone() == (len(routes),)
    )


def verify_published(db, account, routes, owner_pins=None):
    """The clinician owns both original desktops. A reviewer may hold only the third."""
    groups = []
    for host, name in routes:
        ((gid, auth),) = db.execute(
            """SELECT g.id,s.auth FROM groups g JOIN services s
            ON s.account_id=g.account_id WHERE g.account_id=? AND g.name=? AND s.domain=?""",
            (account, name, host),
        ).fetchall()
        require(
            json.loads(auth)
            == {"bearer_auth": {"enabled": True, "distribution_groups": [gid]}}
        )
        groups.append(gid)
    require(len(groups) in (3, 4) and len(set(groups)) == len(groups))
    remaining = {frozenset(groups[:3]): "clinician"}
    if len(groups) == 4:
        remaining[frozenset((groups[0], groups[3]))] = "reviewer"
    if owner_pins is not None:
        require(
            set(owner_pins) == set(remaining.values())
            and len(set(owner_pins.values())) == len(remaining)
        )
    for identifier, role, service, blocked, pending, raw in db.execute(
        "SELECT id,role,is_service_user,blocked,pending_approval,auto_groups FROM users WHERE account_id=?",
        (account,),
    ):
        values = json.loads(raw)
        require(isinstance(values, list))
        if set(groups[1:]).intersection(values):
            require(
                (role, service, blocked, pending) == ("user", 0, 0, 0)
                and len(values) == len(set(values))
                and frozenset(values) in remaining
            )
            expected = remaining.pop(frozenset(values))
            if owner_pins is not None:
                require(
                    hashlib.sha256(identifier.encode()).hexdigest()
                    == owner_pins[expected]
                )
    require(not remaining)


def check(root, *, staged=None):
    for name, expected in SCHEMAS.items():
        with closing(sqlite3.connect(db_path(root, name) + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            rows = db.execute(
                "SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
            ).fetchall()
            require(
                hashlib.sha256(
                    json.dumps(rows, separators=(",", ":")).encode()
                ).hexdigest()
                == expected
            )
            require(db.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",))
            if name == "store":
                for table in ("user_invites", "agent_network_providers"):
                    require(
                        not db.execute("SELECT 1 FROM " + table + " LIMIT 1").fetchone()
                    )
                require(db.execute("SELECT count(*) FROM accounts").fetchone() == (1,))
                require(
                    db.execute(
                        "SELECT count(*) FROM peers WHERE ephemeral=0"
                    ).fetchone()
                    == (3 if staged is None else len(staged["peers"]),)
                )
                if staged is not None:
                    check_staged(db, staged)
                else:
                    require(
                        db.execute("SELECT count(*) FROM services").fetchone() == (2,)
                    )
                require(
                    not db.execute(
                        "SELECT 1 FROM setup_keys WHERE NOT revoked AND (usage_limit<=0 OR used_times<usage_limit)"
                    ).fetchone()
                )
            if name == "events":
                require(not db.execute("SELECT 1 FROM deleted_users").fetchone())
            if name == "idp":
                for table in (
                    "refresh_token",
                    "offline_session",
                    "auth_code",
                    "device_token",
                    "device_request",
                ):
                    require(
                        not db.execute("SELECT 1 FROM " + table + " LIMIT 1").fetchone()
                    )


def fields(db, old, new, *, published=False, credentialing=False):
    # Pinned upstream util/crypt and types.User, service.Service. All
    # plaintext stays in memory. Verify each write before committing.
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    require(len(old) == len(new) == 32 and old != new)
    original, replacement = AESGCM(old), AESGCM(new)
    count = 0
    for table, column in (
        ("users", "name"),
        ("users", "email"),
        ("services", "session_private_key"),
    ):
        query = f"SELECT rowid,{column} FROM {table} WHERE {column}<>''"
        rows = db.execute(query).fetchall()
        if table == "services":
            require(not credentialing or published)
            require(len(rows) == 2 + int(published) + int(credentialing))
        for row, encoded in rows:
            raw = base64.b64decode(encoded, validate=True)
            require(len(raw) > 28)
            data = original.decrypt(raw[:12], raw[12:], None)
            iv = os.urandom(12)
            value = base64.b64encode(iv + replacement.encrypt(iv, data, None)).decode()
            require(
                db.execute(
                    f"UPDATE {table} SET {column}=? WHERE rowid=? AND {column}=?",
                    (value, row, encoded),
                ).rowcount
                == 1
            )
            (saved,) = db.execute(
                f"SELECT {column} FROM {table} WHERE rowid=?", (row,)
            ).fetchone()
            buf = base64.b64decode(saved, validate=True)
            require(
                saved != encoded
                and replacement.decrypt(buf[:12], buf[12:], None) == data
            )
            count += 1
    return count


def rotate(root, config, *, staged=None):
    check(root, staged=staged)
    result = copy.deepcopy(config)
    server = result["server"]
    require(server["store"]["engine"] == "sqlite")
    old = base64.b64decode(server["store"]["encryptionKey"], validate=True)
    new = secrets.token_bytes(32)
    server["authSecret"] = (
        base64.b64encode(secrets.token_bytes(32)).decode().rstrip("=")
    )
    server["auth"]["sessionCookieEncryptionKey"] = base64.b64encode(
        secrets.token_bytes(32)
    ).decode()
    server["store"]["encryptionKey"] = base64.b64encode(new).decode()
    with closing(sqlite3.connect(db_path(root, "store") + "?mode=rw", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        with db:
            db.execute("BEGIN IMMEDIATE")
            count = fields(
                db,
                old,
                new,
                published=staged is not None and "application" in staged,
                credentialing=staged is not None and "review_host" in staged,
            )
    check(root, staged=staged)
    return result, count
