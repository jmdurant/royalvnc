"""Create or verify one non-provider administrator in the empty pilot clinic."""

import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

from pilot import admin, clinic, deployment, observe


def review(site, username, email, staff):
    """Bind an explicit choice to the live site and the exact Directory identity."""
    clinic.require(
        site.assignment == "https"
        and not site.application
        and re.fullmatch(r"pilot[a-z0-9_]{2,20}", username)
        and re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+", email)
    )
    report = admin.inventory(site, "", [email])
    clinic.require(deployment.parse(report["site"]) == site)
    model = admin.snapshot(site, report, staff)
    verified = report["verified"]
    clinic.require(
        set(verified) == {email}
        and re.fullmatch("[0-9a-f]{64}", verified[email])
        and all(
            row["state"] == "Assigned" and row["email"].casefold() != email.casefold()
            for row in model["machines"]
        )
    )
    observe.drained(site)
    return admin.digest(
        [
            site.fingerprint(),
            model["machines"],
            username,
            email,
            verified[email],
            "Administrators",
        ]
    )


def account(site, username, email, action):
    primary = site.clinicians()[0]
    payload = {
        "primary": primary.clinic_settings(),
        "username": username,
        "email": email,
        "action": action,
    }
    result = subprocess.run(
        ["php", *clinic.php_options(), str(Path(__file__).with_suffix(".php"))],
        cwd=clinic.LAB,
        env={"LAB": str(clinic.LAB), "PATH": os.environ["PATH"]},
        input=json.dumps(payload).encode(),
        capture_output=True,
        timeout=30,
        check=True,
    )
    clinic.require(result.stdout.strip() == b"VERIFIED")


def run(username, email, *, apply=None, verify=False, capabilities=False):
    site = deployment.load()
    folder = clinic.LAB
    clinic.owned(folder, stat.S_ISDIR)
    clinic.require(
        folder.resolve() == folder
        and (apply is None or not verify)
        and (verify or not capabilities)
    )
    for name in (
        "isolated-lab",
        "retained-clinic",
        "clinic-ready",
        "assigned-desktop",
        "fixture.json",
    ):
        clinic.owned(folder / name)
    admin.BASE.mkdir(mode=0o700, exist_ok=True)
    clinic.owned(admin.BASE, stat.S_ISDIR)
    clinic.require(admin.BASE.resolve() == admin.BASE)
    lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = admin.staff(site)
        revision = review(site, username, email, before)
        if not verify:
            clinic.require(
                all(row["email"].casefold() != email.casefold() for row in before)
            )
            account(site, username, email, "check")
            if apply is None:
                print("Unassigned Directory account eligible for Administrators only.")
                print("Review digest", revision)
                return
            clinic.require(apply == revision and deployment.load() == site)
            admin.audit(admin.BASE, "pilot-admin-requested", revision, 1)
            account(site, username, email, "create")
        account(site, username, email, "capabilities" if capabilities else "verify")
        after = admin.staff(site)
        (person,) = [row for row in after if row["email"] == email]
        clinic.require(
            person["groups"] == ["Administrators"]
            and person["authorized"] is False
            and not admin.person(person)["clinical"]
            and (
                before == after
                if verify
                else before == [r for r in after if r != person]
            )
            and deployment.load() == site
            and review(site, username, email, after) == revision
        )
        admin.audit(admin.BASE, "pilot-admin-verified", revision, 1)
        print(
            "PASS administrator permissions, provider off, existing staff unchanged, no desktop assigned"
        )
        if capabilities:
            print(
                "PASS provider module controller returned administrator UUID for admin and forbidden for clinician (local test only)"
            )
            print(
                "PASS empty installed queue and temporary review item, clinician and patient-search scope denied"
            )
    finally:
        os.close(lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--username", required=True, help="New local username beginning with pilot"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", metavar="REVIEW")
    mode.add_argument("--verify", action="store_true")
    mode.add_argument(
        "--capabilities",
        action="store_true",
        help="Verify and test the local provider module without an OAuth session",
    )
    args = parser.parse_args()
    os.umask(0o077)
    email = sys.stdin.readline(256).rstrip("\n")
    try:
        run(
            args.username,
            email,
            apply=args.apply,
            verify=args.verify or args.capabilities,
            capabilities=args.capabilities,
        )
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        sys.exit(
            "Pilot administrator check failed. Inspect the clinic and the operator audit before retrying."
        )


if __name__ == "__main__":
    main()
