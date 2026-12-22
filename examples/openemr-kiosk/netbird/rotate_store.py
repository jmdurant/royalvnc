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


def check(root):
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
                    == (3,)
                )
                require(db.execute("SELECT count(*) FROM services").fetchone() == (2,))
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


def fields(db, old, new):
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
            require(len(rows) == 2)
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


def rotate(root, config):
    check(root)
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
            count = fields(db, old, new)
    check(root)
    return result, count
