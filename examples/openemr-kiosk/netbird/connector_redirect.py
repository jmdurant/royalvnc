"""Offline migration for the NetBird 0.85.2 pilot's single Google connector."""

import json
import re
import sqlite3
import sys
from contextlib import closing

LOCAL = "https://localhost:18445/oauth2/callback"
DEMO = "https://login.dod.vr2fit.com:19443/oauth2/callback"


def update(db, connector, client_id, target):
    if target not in (LOCAL, DEMO) or not re.fullmatch("google-[a-z0-9]+", connector):
        raise ValueError("Unexpected target")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("pragma quick_check").fetchall() != [("ok",)]:
            raise ValueError("Failed integrity check")
        (row,) = db.execute(
            "SELECT id,type,config FROM connector WHERE type = 'google'"
        ).fetchall()
        key, kind, raw = row
        if key != connector or kind != "google" or not isinstance(raw, bytes):
            raise ValueError("Unexpected connector")
        info = json.loads(raw)
        if (
            set(info) != {"clientID", "clientSecret", "redirectURI"}
            or info["clientID"] != client_id
            or not info["clientSecret"]
            or info["redirectURI"] not in (LOCAL, DEMO)
        ):
            raise ValueError("Unexpected Google settings")
        old = info["redirectURI"].encode()
        if raw.count(old) != 1:
            raise ValueError("Ambiguous callback")
        if target == info["redirectURI"]:
            return False
        changed = raw.replace(old, target.encode())
        if json.loads(changed) != dict(info, redirectURI=target):
            raise ValueError("Unexpected change")
        cursor = db.execute(
            "UPDATE connector SET config=? WHERE id=? AND type='google' AND config=?",
            (changed, key, raw),
        )
        if cursor.rowcount != 1 or db.execute(
            "SELECT config FROM connector WHERE id=?", (key,)
        ).fetchall() != [(changed,)]:
            raise ValueError("Unexpected write")
        if db.execute("pragma quick_check").fetchall() != [("ok",)]:
            raise ValueError("Failed integrity check")
    return True


if __name__ == "__main__":
    try:
        with closing(
            sqlite3.connect("file:/data/idp.db?mode=rw", uri=True, timeout=1)
        ) as database:
            changed = update(database, **json.load(sys.stdin))
        print("Verified Google callback", "updated" if changed else "unchanged")
    except Exception:  # noqa: BLE001 - never print the connector configuration
        sys.exit("Unexpected pilot connector. Offline migration refused.")
