#!/usr/bin/env python3
"""Observe the empty pilot. Closing a desktop requires an explicit test option."""

import argparse
import hashlib
import json
import os
import re
import shlex
import stat
import statistics
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from time import gmtime, strftime

if __package__:
    from . import clinic, deployment, workspace
else:
    import clinic
    import deployment
    import workspace


# Observe the sole member of the commissioned desktop group. This is a
# timing signal only. Clinic audit events and access checks remain independent.
CONTROLLER = """
import json,sys,pilot,proxy_source
if json.load(sys.stdin) != {"profile":pilot.profile().fingerprint()}:
    raise ValueError("Controller profile mismatch")
proxy_source.lookup(timing=True)
"""

# Compare cumulative counts instead of mixing timestamp columns.
SQL = """
START TRANSACTION READ ONLY;
SET @staff = (SELECT id FROM users WHERE uuid=UNHEX('{staff}'));
SET @username = (SELECT username FROM users WHERE id=@staff);
SET @uuid = (SELECT LOWER(HEX(uuid)) FROM users WHERE id=@staff);
SET @client = (SELECT client_id FROM oauth_clients WHERE is_enabled=1 AND BINARY client_id='{client}');
SELECT
    (SELECT COUNT(*) FROM patient_data),
    @uuid IS NOT NULL AND @client = '{client}' AND
        (SELECT COUNT(*) FROM oauth_clients WHERE is_enabled=1)={expected} AND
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
        AND request_url LIKE '%/fhir/LicenseVerification/access%'),
    (SELECT COUNT(*) FROM globals WHERE gl_name='api_log_option' AND gl_value='1'),
    (SELECT COUNT(*) FROM api_log WHERE COALESCE(OCTET_LENGTH(request_body),0)>0
        OR COALESCE(OCTET_LENGTH(response),0)>0),
    (SELECT COUNT(*) FROM api_log WHERE LOWER(CONCAT_WS(' ',request_url,request)) REGEXP
        '([?&]|%26|%3f|[[:space:]])(code|state|access_token|refresh_token|id_token|client_secret|token|client_id|code_verifier|code_challenge)(=|%3d)|bearer([[:space:]]|%20)'),
    (SELECT COUNT(*) FROM log WHERE user=@username
        AND FROM_BASE64(comments)='Workspace Google MFA decision - stale evidence'),
    (SELECT COUNT(*) FROM log WHERE user=@username
        AND FROM_BASE64(comments)='Workspace Google MFA decision - no MFA confirmation'),
    (SELECT COUNT(*) FROM log WHERE user=@username
        AND FROM_BASE64(comments)='Workspace Google MFA decision - expired during consent');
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
    "metadata_policy",
    "logged_bodies",
    "sensitive_parameter_matches",
    "mfa_stale",
    "mfa_unconfirmed",
    "mfa_expired_during_consent",
)


def counts(cfg, *, site=None):
    for name in ("isolated-lab", "retained-clinic", "clinic-ready", "assigned-desktop"):
        clinic.owned(clinic.LAB / name)
    if site is None:
        site = cfg
        (cfg,) = site.clinicians()
        clinic.require(cfg == site.profiles()[0])
    record = clinic.retained_fixture(cfg, site=site)
    clinic.require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,79}", cfg.provider_client))
    path = clinic.LAB / "fixture.json"
    clinic.owned(path)
    staff = uuid.UUID(record["uuid"]).hex
    registered = clinic.LAB / "scopes"
    clinic.owned(registered)
    scopes = (
        " ".join(deployment.CREDENTIAL_SCOPES).encode()
        if clinic.credentialing(cfg)
        else registered.read_bytes().strip()
    )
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
            expected=len(site.clinicians()),
            staff=staff,
            scope_hash=hashlib.sha256(scopes).hexdigest(),
        ).encode(),
        timeout=4,
        stderr=subprocess.DEVNULL,
    )
    return parse_counts(row)


def drained(site):
    for member in site.clinicians():
        row = counts(member, site=site)
        clinic.require(
            not any(
                row[k]
                for k in ("unrevoked", "refresh_unrevoked", "persistent_approvals")
            )
        )


def parse_counts(row):
    values = [int(s) for s in row.split()]
    clinic.require(
        values[:2] == [0, 1] and len(values) == len(FIELDS) + 2 and min(values) >= 0
    )
    result = dict(zip(FIELDS, values[2:]))
    clinic.require(
        result["unrevoked"] <= result["issued"]
        and result["refresh_unrevoked"] <= result["refresh_rows"]
        and result["mfa_stale"]
        + result["mfa_unconfirmed"]
        + result["mfa_expired_during_consent"]
        <= result["mfa_other"]
    )
    return result


def logins(app):
    ssh, host = app.controller_ssh()
    data = subprocess.check_output(
        [
            *ssh,
            host,
            "cd ~/dod-netbird-pilot && python3 -B -c " + shlex.quote(CONTROLLER),
        ],
        input=json.dumps({"profile": app.cfg.fingerprint()}).encode(),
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


def search_timing():
    path = clinic.LAB / "search-timing.json"
    clinic.owned(path)
    clinic.require(path.stat().st_size <= 256)
    data = json.loads(path.read_bytes(), object_pairs_hook=deployment.unique)
    clinic.require(
        isinstance(data, dict)
        and set(data) == {"run", "total", "completed_ns"}
        and isinstance(data["run"], str)
        and re.fullmatch("[0-9a-f]{32}", data["run"])
        and type(data["total"]) is int
        and data["total"] >= 0
        and type(data["completed_ns"]) is int
        and 0 <= data["completed_ns"] <= time.time_ns()
        and (data["total"] == 0) == (data["completed_ns"] == 0)
    )
    return data


def verify_logging(row):
    clinic.require(
        row["metadata_policy"] == 1
        and not row["logged_bodies"]
        and not row["sensitive_parameter_matches"]
    )


class LoginTrial:
    """Correlate one fresh assigned login and one synthetic search, never a stale token."""

    def __init__(self, baseline, timing, started):
        clinic.require(
            not any(
                baseline[k]
                for k in ("unrevoked", "refresh_unrevoked", "persistent_approvals")
            )
        )
        self.base = baseline.copy()
        verify_logging(baseline)
        self.timing = timing.copy()
        self.started = started
        self.previous = started
        self.first = {}

    def sample(self, row, timing, observed):
        verify_logging(row)
        if timing["run"] != self.timing["run"] or observed < self.previous:
            raise ValueError("Clinic restarted or clock changed")
        delta = timing["total"] - self.timing["total"]
        if delta == 1:
            when = timing["completed_ns"] / 1e9
            if (
                not self.started <= when <= observed
                or self.first.setdefault("completed", when) != when
            ):
                raise ValueError("Unexpected response time")
        elif delta or "completed" in self.first or timing != self.timing:
            raise ValueError("Ambiguous search responses")
        for key in ("mfa_accepted", "issued", "search_requests"):
            diff = row[key] - self.base[key]
            if diff not in (0, 1) or (not diff and key in self.first):
                raise ValueError("Ambiguous trial")
            if diff:
                self.first.setdefault(key, observed)
                if key == "issued":
                    self.first.setdefault("before_issuance", self.previous)
        self.previous = observed
        if row["mfa_other"] != self.base["mfa_other"] or row["persistent_approvals"]:
            raise ValueError("Unexpected authorization decision")
        login = row["assigned_login"]
        if login == self.base["assigned_login"] or not login:
            if "login" in self.first:
                raise ValueError("Assigned login disappeared")
            return None
        if self.first.setdefault("login", login) != login:
            raise ValueError("More than one login")
        # The installed macOS Python 3.9 expects a numeric UTC offset.
        epoch = datetime.strptime(login, "%Y-%m-%dT%H:%M:%S%z").timestamp()
        if epoch < int(self.started) or (
            self.base["assigned_login"] and login <= self.base["assigned_login"]
        ):
            raise ValueError("Stale login")
        if "search_requests" not in self.first or "completed" not in self.first:
            return None
        if "issued" not in self.first or "mfa_accepted" not in self.first:
            raise ValueError("Search without fresh MFA and grant")
        if (
            not epoch
            <= self.first["mfa_accepted"]
            <= self.first["issued"]
            <= self.first["search_requests"]
            or not max(epoch, self.first["before_issuance"]) <= self.first["completed"]
        ):
            raise ValueError("Check event order and host clocks")
        return {
            "login_to_observed_grant_s": round(self.first["issued"] - epoch, 1),
            "login_to_search_response_s": round(self.first["completed"] - epoch, 3),
            "login_to_observed_search_s": round(
                self.first["search_requests"] - epoch, 1
            ),
        }


def confirmed_grant(trial, row):
    if not {"login", "mfa_accepted", "issued"} <= trial.first.keys():
        return False
    login = datetime.strptime(trial.first["login"], "%Y-%m-%dT%H:%M:%S%z").timestamp()
    clinic.require(
        login <= trial.first["mfa_accepted"] <= trial.first["issued"]
        and row["unrevoked"] == 1
        and row["issued"] == trial.base["issued"] + 1
        and row["consent_posts"] == trial.base["consent_posts"] + 1
    )
    return True


def arm_cleanup(cfg, trial, row, seconds):
    """Only for an explicit, single synthetic login on the retained pilot."""
    if not confirmed_grant(trial, row):
        return False
    clinic.require(60 <= seconds <= 900)
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(Path(__file__).with_name("check-session")),
            "--guard",
            str(seconds),
        ],
        input=json.dumps([cfg.fingerprint(), row["issued"]]).encode(),
        timeout=50,
        check=True,
    )
    return True


def revoke_after_search(cfg, trial, row):
    """Bind the guest operation to this completed search and new grant."""
    clinic.require(
        confirmed_grant(trial, row)
        and {"completed", "search_requests"} <= trial.first.keys()
        and row["search_requests"] == trial.base["search_requests"] + 1
        and row["refresh_rows"] == trial.base["refresh_rows"] + 1
        and row["refresh_unrevoked"] == 1
        and row["capability_requests"] == trial.base["capability_requests"]
    )
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(Path(__file__).with_name("check-session")),
            "--revoke-trial",
        ],
        input=json.dumps(
            [cfg.fingerprint(), row["issued"], row["search_requests"]]
        ).encode(),
        timeout=120,
        check=True,
    )


def wait_for_revocation(cfg, before):
    """Reject an overlapping grant, extra request or partial cleanup."""
    until = time.monotonic() + 15
    while time.monotonic() < until:
        row = counts(cfg)
        verify_logging(row)
        clinic.require(
            all(
                row[key] == before[key]
                for key in FIELDS
                if key not in ("unrevoked", "refresh_unrevoked")
            )
        )
        if not row["unrevoked"] and not row["refresh_unrevoked"]:
            return
        time.sleep(0.2)
    raise ValueError("Access or refresh cleanup not confirmed")


def observe(args, cfg):
    app = workspace.Workspace(cfg)
    trial = None
    last_receipt = None
    if args.trial:
        clinic.require(args.watch > 0)
        health = app.health()
        clinic.require(
            workspace.status_view.healthy(health)
            and health["vm"] == {"warm": "running", "cold": "stopped"}[args.trial]
        )
    last = {}
    end = time.monotonic() + args.watch
    after_login = False
    armed = False
    next_login = 0
    while True:
        snapshot = {}
        now = time.monotonic()
        # Give a late sign-in a final controller read before the first
        # window closes. Keep at least ten seconds between controller reads.
        if trial and not after_login and now >= end and now < next_login:
            time.sleep(next_login - now)
            now = time.monotonic()
        if now >= next_login:
            snapshot.update(logins(app))
            next_login = time.monotonic() + 10
        # Observe a completed response first. Its API log row must already
        # exist. A request can still be in flight while reading the counts.
        if args.trial:
            timing = search_timing()
        elif args.search_receipts:
            receipt = search_timing()
            if last_receipt is not None:
                clinic.require(
                    receipt["run"] == last_receipt["run"]
                    and (
                        receipt == last_receipt
                        or (
                            receipt["total"] > last_receipt["total"]
                            and receipt["completed_ns"] > last_receipt["completed_ns"]
                        )
                    )
                )
            snapshot["completed_searches"] = receipt["total"]
            last_receipt = receipt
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
        try:
            verify_logging(last)
        except ValueError:
            sys.exit(
                "Review the synthetic clinic API logging settings and metadata before testing."
            )
        if args.trial:
            if trial is None:
                trial = LoginTrial(last, timing, observed)
            result = trial.sample(last, timing, observed)
            if "login" in trial.first and not after_login:
                after_login = True
                # A slow sign-in must not use up the search observation window.
                # The elapsed time still starts at the controller's login stamp.
                end = time.monotonic() + (args.search_watch or args.watch)
                print(
                    "Fresh assigned login observed. Watching for the search.",
                    flush=True,
                )
            if args.cleanup_after and not armed:
                armed = arm_cleanup(cfg, trial, last, args.cleanup_after)
            if armed and not result and not last["unrevoked"]:
                sys.exit("Test grant ended before a complete search. Trial incomplete.")
            if result:
                if args.revoke_after_search:
                    revoke_after_search(cfg, trial, last)
                return result
        if time.monotonic() >= end:
            if args.trial and not after_login and "assigned_login" not in snapshot:
                continue
            if args.trial:
                if not after_login:
                    sys.exit("No fresh assigned login observed. Trial incomplete.")
                sys.exit(
                    "Login observed but no complete synthetic search. Trial incomplete."
                )
            break
        time.sleep(1)


def series_dir(cfg, name):
    clinic.require(re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name))
    root = deployment.BASE
    clinic.owned(root, stat.S_ISDIR)
    for part in ("benchmarks", cfg.fingerprint(), name):
        root = root / part
        root.mkdir(mode=0o700, exist_ok=True)
        clinic.owned(root, stat.S_ISDIR)
    return root


def save_trial(path, state, result):
    # Commit a failure before observing. A crash or interruption must not
    # silently remove the attempt from the denominator.
    duration = None if result is None else result["login_to_search_response_s"]
    tmp = path.with_suffix(".tmp")
    with tmp.open("x") as file:
        os.fchmod(file.fileno(), 0o600)
        json.dump({"trial": state, "seconds": duration}, file)
    tmp.replace(path)


def summary(folder):
    groups = {"warm": [], "cold": []}
    for path in folder.glob("*.json"):
        clinic.owned(path)
        clinic.require(path.stat().st_size <= 256)
        record = json.loads(path.read_bytes(), object_pairs_hook=deployment.unique)
        clinic.require(isinstance(record, dict) and set(record) == {"trial", "seconds"})
        value = record["seconds"]
        clinic.require(
            value is None or type(value) in (int, float) and 0 <= value < 3600
        )
        groups[record["trial"]].append(value)
    for mode, values in groups.items():
        times = [v for v in values if v is not None]
        item = {
            "attempts": len(values),
            "incomplete": len(values) - len(times),
            "completed": len(times),
        }
        if times:
            item.update(
                median_search_response_s=round(statistics.median(times), 4),
                slowest_search_response_s=max(times),
            )
        groups[mode] = item
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--watch", type=int, default=0, help="Seconds to observe changes, up to 1800"
    )
    parser.add_argument(
        "--search-watch",
        type=int,
        help="Trial observation seconds after detecting login (defaults to --watch)",
    )
    cleanup = parser.add_mutually_exclusive_group()
    cleanup.add_argument(
        "--cleanup-after",
        type=int,
        help="End just this synthetic desktop 60 to 900 seconds after arming on grant",
    )
    cleanup.add_argument(
        "--revoke-after-search",
        action="store_true",
        help="Revoke the assigned test desktop as soon as a fresh trial search completes",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--trial",
        choices=("warm", "cold"),
        help="Require one fresh login and a completed synthetic search",
    )
    mode.add_argument(
        "--search-receipts",
        action="store_true",
        help="Also show completed synthetic searches since the clinic started",
    )
    mode.add_argument(
        "--summary",
        action="store_true",
        help="Summarize the selected local series without contacting the clinic",
    )
    parser.add_argument(
        "--series", help="Private local test series, e.g. safari-build-a"
    )
    args = parser.parse_args()
    if args.revoke_after_search and not args.trial:
        parser.error("--revoke-after-search requires --trial and --watch")
    if args.search_watch is not None and (
        not args.trial or not 1 <= args.search_watch <= 1800
    ):
        parser.error("--search-watch requires a trial and 1 to 1800 seconds")
    if args.cleanup_after is not None and (
        not args.trial or not 60 <= args.cleanup_after <= 900
    ):
        parser.error("--cleanup-after requires a trial and 60 to 900 seconds")
    if (
        (args.summary and (not args.series or args.watch))
        or (args.series and not (args.summary or args.trial))
        or (args.trial and not args.watch)
    ):
        parser.error("Use --series with --summary or with --trial and --watch")
    cfg = deployment.load()
    clinic.require(0 <= args.watch <= 1800 and cfg.assignment == "https")
    if args.series:
        folder = series_dir(cfg, args.series)
        if args.summary:
            print(json.dumps(summary(folder), sort_keys=True))
            return
        path = folder / (uuid.uuid4().hex + ".json")
        save_trial(path, args.trial, None)
    result = observe(args, cfg)
    if result:
        if args.series:
            save_trial(path, args.trial, result)
        print(json.dumps({"trial": args.trial, **result}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
        sys.exit(
            "Cannot verify the pilot, expected VM state or a single assigned login. Check health and trial conditions."
        )
