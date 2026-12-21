#!/usr/bin/env python3
"""Read-only pilot login progress. Only timestamps and event counts in output."""

import argparse
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time
import uuid
from datetime import datetime
from time import gmtime, strftime

if __package__:
    from . import clinic, deployment, workspace
else:
    import clinic
    import deployment
    import workspace


# Keep the list of accounts and the pilot's API credential on the controller.
# Other accounts are deliberately combined and never named in the report.
CONTROLLER = """
import json,sys,pilot
from datetime import datetime
cfg=pilot.profile()
data=json.load(sys.stdin)
if data['profile']!=cfg.fingerprint():
    raise ValueError('Controller profile mismatch')
assigned,others=[],[]
for user in pilot.api('/api/users'):
    correct=user.get('email','').casefold()==data['staff'].casefold()
    if correct and (user.get('is_blocked') or user.get('pending_approval')):
        raise ValueError('Blocked or pending')
    stamp=user.get("last_login")
    epoch=0
    if stamp and not stamp.startswith("0001-"):
        parsed=datetime.fromisoformat(stamp.replace('Z','+00:00'))
        if parsed.tzinfo is None:
            raise ValueError('Invalid time')
        epoch=int(parsed.timestamp())
    (assigned if correct else others).append(epoch)
(value,)=assigned
print(json.dumps([value,max(others,default=0)]))
"""

# Compare cumulative counts instead of mixing timestamp columns.
SQL = """
START TRANSACTION READ ONLY;
SET @staff = (SELECT id FROM users WHERE uuid=UNHEX('{staff}'));
SET @username = (SELECT username FROM users WHERE id=@staff);
SET @uuid = (SELECT LOWER(HEX(uuid)) FROM users WHERE id=@staff);
SET @client = (SELECT client_id FROM oauth_clients WHERE is_enabled=1);
SELECT
    (SELECT COUNT(*) FROM patient_data),
    @uuid IS NOT NULL AND @client = '{client}' AND
        (SELECT SHA2(scope,256) FROM oauth_clients WHERE client_id=@client) = '{scope_hash}',
    (SELECT COUNT(*) FROM api_log WHERE request_url LIKE '%/workspace-authorize%'),
    (SELECT COUNT(*) FROM log WHERE user=@username
        AND FROM_BASE64(comments)='Workspace Google MFA decision - accepted'),
    (SELECT COUNT(*) FROM log WHERE user=@username
        AND FROM_BASE64(comments) LIKE 'Workspace Google MFA decision - %'
        AND FROM_BASE64(comments)<>'Workspace Google MFA decision - accepted'),
    (SELECT COUNT(*) FROM api_log WHERE method='POST' AND request_url LIKE '%/device/code%'),
    (SELECT COUNT(*) FROM oauth_trusted_user WHERE client_id=@client
        AND REPLACE(user_id,'-','')=@uuid AND persist_login=1),
    (SELECT COUNT(*) FROM api_token WHERE client_id=@client AND REPLACE(user_id,'-','')=@uuid),
    (SELECT COUNT(*) FROM api_token WHERE client_id=@client AND REPLACE(user_id,'-','')=@uuid AND revoked=0),
    (SELECT COUNT(*) FROM api_refresh_token WHERE client_id=@client AND REPLACE(user_id,'-','')=@uuid),
    (SELECT COUNT(*) FROM api_refresh_token WHERE client_id=@client AND REPLACE(user_id,'-','')=@uuid AND revoked=0),
    (SELECT COUNT(*) FROM api_log WHERE user_id=@staff AND client_id=@client AND method='GET'
        AND request_url LIKE '%/fhir/Patient?%'),
    (SELECT COUNT(*) FROM api_log WHERE user_id=@staff AND client_id=@client AND method='GET'
        AND request_url LIKE '%/fhir/LicenseVerification/access%');
ROLLBACK;
"""
FIELDS = (
    "authorizations",
    "mfa_accepted",
    "mfa_other",
    "consent_posts",
    "persistent_approvals",
    "issued",
    "unrevoked",
    "refresh_rows",
    "refresh_unrevoked",
    "search_requests",
    "capability_requests",
)


def counts(cfg):
    for name in ("isolated-lab", "retained-clinic", "clinic-ready", "assigned-desktop"):
        clinic.owned(clinic.LAB / name)
    clinic.require(
        json.loads((clinic.LAB / "assigned-desktop").read_bytes())
        == cfg.clinic_settings()
    )
    clinic.require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,79}", cfg.provider_client))
    path = clinic.LAB / "fixture.json"
    clinic.owned(path)
    staff = uuid.UUID(json.loads(path.read_bytes())["uuid"]).hex
    registered = clinic.LAB / "scopes"
    clinic.owned(registered)
    scopes = registered.read_bytes().strip()
    clinic.require(scopes and b"offline_access" not in scopes.split())
    sock = clinic.LAB / "mysql.sock"
    info = sock.lstat()
    clinic.require(stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid())
    row = subprocess.check_output(
        [
            "mariadb",
            "--no-defaults",
            "--protocol=socket",
            "--socket=" + str(sock),
            "-N",
            "-B",
            "workslab",
        ],
        input=SQL.format(
            client=cfg.provider_client,
            staff=staff,
            scope_hash=hashlib.sha256(scopes).hexdigest(),
        ).encode(),
        timeout=4,
        stderr=subprocess.DEVNULL,
    )
    return parse_counts(row)


def parse_counts(row):
    values = [int(s) for s in row.split()]
    clinic.require(
        values[:2] == [0, 1] and len(values) == len(FIELDS) + 2 and min(values) >= 0
    )
    result = dict(zip(FIELDS, values[2:]))
    clinic.require(
        result["unrevoked"] <= result["issued"]
        and result["refresh_unrevoked"] <= result["refresh_rows"]
    )
    return result


def logins(app):
    path = clinic.LAB / "fixture.json"
    clinic.owned(path)
    staff = json.loads(path.read_bytes())["staffEmail"]
    ssh, host = app.controller_ssh()
    data = subprocess.check_output(
        [
            *ssh,
            host,
            "cd ~/dod-netbird-pilot && python3 -B -c " + shlex.quote(CONTROLLER),
        ],
        input=json.dumps({"profile": app.cfg.fingerprint(), "staff": staff}).encode(),
        stderr=subprocess.DEVNULL,
        timeout=12,
    )
    values = json.loads(data)
    clinic.require(isinstance(values, list))
    assigned, other = values
    clinic.require(
        all(type(t) is int and 0 <= t <= time.time() + 60 for t in (assigned, other))
    )
    return {
        "assigned_login": stamp(assigned) if assigned else None,
        "other_login": stamp(other) if other else None,
    }


def stamp(when):
    return strftime("%Y-%m-%dT%H:%M:%SZ", gmtime(when))


class LoginTrial:
    """Correlate one fresh assigned login and one synthetic search, never a stale token."""

    def __init__(self, baseline):
        clinic.require(
            not any(
                baseline[k]
                for k in ("unrevoked", "refresh_unrevoked", "persistent_approvals")
            )
        )
        self.base = baseline.copy()
        self.first = {}

    def sample(self, row, observed):
        for key in ("mfa_accepted", "issued", "search_requests"):
            diff = row[key] - self.base[key]
            if diff not in (0, 1) or (not diff and key in self.first):
                raise ValueError("Ambiguous trial")
            if diff:
                self.first.setdefault(key, observed)
        if row["mfa_other"] != self.base["mfa_other"] or row["persistent_approvals"]:
            raise ValueError("Unexpected authorization decision")
        login = row["assigned_login"]
        if login == self.base["assigned_login"] or not login:
            return None
        if self.first.setdefault("login", login) != login:
            raise ValueError("More than one login")
        if "search_requests" not in self.first:
            return None
        # The installed macOS Python 3.9 expects a numeric UTC offset.
        epoch = datetime.strptime(login, "%Y-%m-%dT%H:%M:%S%z").timestamp()
        if "issued" not in self.first or "mfa_accepted" not in self.first:
            raise ValueError("Search without fresh MFA and grant")
        if (
            not epoch
            <= self.first["mfa_accepted"]
            <= self.first["issued"]
            <= self.first["search_requests"]
        ):
            raise ValueError("Check event order and host clocks")
        return {
            "login_to_observed_grant_s": round(self.first["issued"] - epoch, 1),
            "login_to_observed_search_s": round(
                self.first["search_requests"] - epoch, 1
            ),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--watch", type=int, default=0, help="Seconds to observe changes, up to 1800"
    )
    parser.add_argument(
        "--trial",
        choices=("warm", "cold"),
        help="Require the selected VM state and report one fresh login through an audited search",
    )
    args = parser.parse_args()
    cfg = deployment.load()
    clinic.require(0 <= args.watch <= 1800 and cfg.assignment == "https")
    app = workspace.Workspace(cfg)
    trial = None
    if args.trial:
        clinic.require(args.watch > 0)
        health = app.health()
        clinic.require(
            all(health.values())
            and health["vm"] == {"warm": "running", "cold": "stopped"}[args.trial]
        )
    last = {}
    end = time.monotonic() + args.watch
    next_login = 0
    while True:
        snapshot = {}
        if time.monotonic() >= next_login:
            snapshot.update(logins(app))
            next_login = time.monotonic() + 10
        snapshot.update(counts(cfg))
        observed = time.time()
        changed = {
            key: value
            for key, value in snapshot.items()
            if key not in last or last[key] != value
        }
        if changed:
            print(json.dumps({"observed": stamp(observed), **changed}), flush=True)
            last.update(changed)
        if args.trial:
            if trial is None:
                trial = LoginTrial(last)
            result = trial.sample(last, observed)
            if result:
                print(json.dumps({"trial": args.trial, **result}), flush=True)
                return
        if time.monotonic() >= end:
            if args.trial:
                sys.exit(
                    "No complete fresh login and synthetic search observed within the trial."
                )
            break
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
        sys.exit(
            "Cannot verify the pilot, expected VM state or a single assigned login. Check health and trial conditions."
        )
