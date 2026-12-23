"""Check a staged administrator's first NetBird sign-in without granting access."""

import argparse
import hashlib
import inspect
import json
import re
import subprocess
import sys
from pathlib import Path

from netbird.proxy_source import google_connector, google_subject
from pilot import admin, controller_snapshot, deployment, registration, workspace
from pilot.admin import need


def identity_state(store, idp, domain, workspace_host, subject):
    """Run inside the controller reader. Only a fixed state may leave it."""
    connector = google_connector(idp)
    ((account,),) = store.execute(
        """SELECT account_id FROM services
           WHERE proxy_cluster=? AND domain=? AND enabled=1 AND terminated=0""",
        (domain, workspace_host),
    ).fetchall()
    found = []
    for tenant, identifier, role, service, blocked, pending, groups in store.execute(
        "SELECT account_id,id,role,is_service_user,blocked,pending_approval,auto_groups FROM users"
    ):
        uid = google_subject(identifier, connector)
        if uid is None or hashlib.sha256(uid.encode("ascii")).hexdigest() != subject:
            continue
        if (
            not account
            or tenant != account
            or role != "user"
            or service != 0
            or json.loads(groups) != []
        ):
            raise ValueError("Unexpected identity or assignments")
        found.append((blocked, pending))
    if not found:
        return "absent"
    (state,) = found
    return {(1, 1): "pending-approval", (1, 0): "blocked", (0, 0): "unassigned"}[state]


def enrollment_policy(store, email_hash):
    ((approval, hidden, expose, synced),) = store.execute(
        """SELECT settings_extra_user_approval_required,settings_regular_users_view_blocked,
           settings_peer_expose_enabled,settings_jwt_groups_enabled FROM accounts"""
    ).fetchall()
    if (approval, hidden, expose, synced) != (1, 1, 0, 0):
        raise ValueError("Check the manual approval policy")
    for (address,) in store.execute("SELECT email FROM users"):
        if (
            address
            and hashlib.sha256(address.casefold().encode()).hexdigest() == email_hash
        ):
            raise ValueError("Existing user with this email")


def reader(site, subject, *, enrolling=None):
    # Use the deployed database format and the route reader's exact Dex decoder.
    # All inputs travel through stdin, never the process list or command log.
    need(re.fullmatch("[a-f0-9]{64}", subject))
    args = (site.domain, site.host("workspace"), subject)
    program = """import base64, hashlib, json, re, sqlite3
from contextlib import closing
def database(name):
    db = sqlite3.connect("file:/data/" + name + ".db?mode=ro", uri=True)
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("BEGIN")
    return db
"""
    for function in (
        google_connector,
        google_subject,
        identity_state,
        enrollment_policy,
    ):
        program += inspect.getsource(function) + "\n"
    program += f"""with closing(database("store")) as store, closing(database("idp")) as idp:
    print(identity_state(store, idp, *{args!r}))
"""
    if enrolling is not None:
        email_hash = hashlib.sha256(enrolling.casefold().encode()).hexdigest()
        program += f"    enrollment_policy(store, {email_hash!r})\n    print(google_connector(idp))\n"
    return program.encode()


def staged_subject(site, candidate, proposal):
    (member,) = registration.additions(site, candidate)
    (row,) = proposal["changes"]
    need(
        len(candidate.profiles()) == len(site.profiles()) + 1
        and member.clinic_access == deployment.CREDENTIALING
        and row["state"] == "Planned"
        and row["prepare_client"] is True
        and row["vmid"] == member.vmid
        and row["label"] == member.desktop
        and row["netbird_group"] == member.tester_group
        and row["application"] == member.title
        and row["group"] == member.staff_group
    )
    # The PHP check also verifies Provider Sync, the linked non-provider
    # administrator in the SSO module and the disabled read-only registration.
    record = registration.clients(site, candidate, "check")[member.desktop]
    email = record["staffEmail"]
    need(
        row["email"] == email and row["person"] == admin.digest([record["uuid"], email])
    )
    verified = admin.inventory(site, "", [email])["verified"]
    need(verified == {email: row["subject"]})
    return verified[email]


def reviewed(candidate_path, revision, *, enrolling=False):
    site = deployment.load()
    app = workspace.Workspace(site)
    need(app.local is not None)
    candidate = deployment.load(candidate_path)
    proposal = admin.Review(candidate=candidate_path).proposal(revision)
    subject = staged_subject(site, candidate, proposal)
    email = proposal["changes"][0]["email"]
    result = controller_snapshot.run_reader(
        app.controller_ssh(),
        site,
        reader(site, subject, enrolling=email if enrolling else None),
    )
    need(deployment.load() == site and deployment.load(candidate_path) == candidate)
    if enrolling:
        need(re.fullmatch(rb"absent\ngoogle-[a-z0-9]{1,80}\n", result))
    return app, candidate, email, subject, result


def check(candidate_path, revision):
    *_, result = reviewed(candidate_path, revision)
    return {
        b"absent\n": "No NetBird identity yet. First Google sign-in is outstanding.",
        b"pending-approval\n": "NetBird approval pending. The user is blocked with no groups.",
        b"blocked\n": "NetBird user blocked with no groups. Review the block before proceeding.",
        b"unassigned\n": "NetBird user enrolled without a desktop group.",
    }[result]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(check(args.candidate, args.revision))
    except (ValueError, TypeError, LookupError, OSError, subprocess.SubprocessError):
        sys.exit(
            "Unable to verify the staged administrator and NetBird identity. No changes made."
        )


if __name__ == "__main__":
    main()
