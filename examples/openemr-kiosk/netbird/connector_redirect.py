"""Offline migration for the NetBird 0.85.2 pilot's single Google connector."""

import json
import re
import sqlite3
import sys
from contextlib import closing


def update(db, connector, client_id, target, *, demo, local):
    if not re.fullmatch(r"https://localhost:[1-9][0-9]{3,4}/oauth2/callback", local):
        raise ValueError("Expected the controller callback")
    if not re.fullmatch(
        r"https://[a-z0-9.-]+\.[a-z]{2,63}(?::[1-9][0-9]{0,4})?/oauth2/callback", demo
    ):
        raise ValueError("Expected the approved login callback")
    if target not in (local, demo) or not re.fullmatch("google-[a-z0-9]+", connector):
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
            or info["redirectURI"] not in (local, demo)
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
