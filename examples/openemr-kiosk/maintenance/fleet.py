"""Private workspace inventory and scheduled one-at-a-time guest replacement."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

from broker.assignment import changing, directory, index, read
from maintenance import advisories
from maintenance.identity import asset

CONFIG = Path("/etc/dod-fleet")
BROKER = Path("/etc/dod-workspace")
STATE = Path("/var/lib/dod-fleet")


def save(file, data, group=None):
    with tempfile.NamedTemporaryFile(dir=file.parent, mode="w", delete=False) as tmp:
        path = Path(tmp.name)
        try:
            json.dump(data, tmp, sort_keys=True)
            tmp.flush()
            if group is not None:
                os.fchown(tmp.fileno(), 0, group)
                os.fchmod(tmp.fileno(), 0o640)
            os.fsync(tmp.fileno())
            os.replace(path, file)
            fd = os.open(file.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            path.unlink(missing_ok=True)


def load(file):
    return json.loads(file.read_bytes())


def require(ok, message):
    if not ok:
        raise Refusal(message)


class Refusal(ValueError):
    """A fixed operator diagnostic that contains no remote or assignment data."""


def remote(desk, op, ticket=""):
    # No shell, forwarded agent, host key learning or caller-selected command.
    key = asset(desk)
    args = [
        "ssh",
        "-T",
        "-F",
        "/dev/null",
        "-oBatchMode=yes",
        "-oIdentityAgent=none",
        "-oConnectTimeout=8",
        "-oStrictHostKeyChecking=yes",
        "-oIdentitiesOnly=yes",
        "-oGlobalKnownHostsFile=/dev/null",
        "-oHostKeyAlias=" + key,
        "-oUserKnownHostsFile=" + str(CONFIG / "known_hosts"),
        "-i",
        str(CONFIG / "id_ed25519"),
        "root@" + desk.peer,
        # Only an enrolled forced command should handle this request.
        "/usr/bin/false",
    ]
    payload = json.dumps({"op": op, "asset": key, "ticket": ticket}).encode()
    result = subprocess.run(
        args,
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=45,
        check=True,
    )
    return parse_response(result.stdout, key, op)


def parse_response(payload, key, op):
    require(len(payload) < 2_000_000, "Unexpected guest response")
    response = json.loads(payload)
    require(response["asset"] == key, "Guest identity changed")
    if op != "inventory":
        return response["state"]
    require(
        isinstance(response["packages"], dict)
        and isinstance(response["sources"], list)
        and all(
            isinstance(row, list)
            and len(row) == 2
            and all(isinstance(field, str) and 0 < len(field) <= 512 for field in row)
            for row in response["sources"]
        )
        and re.fullmatch("[a-zA-Z0-9_.+-]{1,96}", response["release"])
        and response["architecture"] in ("arm64", "amd64")
        and type(response["reboot"]) is bool
        and response["kernel"]
        and response["packages"].get("chromium")
        and response["sources"]
        and any(p == "chromium" for p, v in response["sources"]),
        "Incomplete guest inventory",
    )
    return response


def fingerprint(report):
    reviewed = {k: report[k] for k in ("snapshot", "findings", "unmatched_sources")}
    return hashlib.sha256(json.dumps(reviewed, sort_keys=True).encode()).hexdigest()


def owns(path, ticket):
    """A roster change or other administrator can also close admission."""
    try:
        info = path.lstat()
        return (
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.geteuid()
            and not info.st_mode & 0o077
            and re.fullmatch("[0-9a-f]{32}", ticket) is not None
            and info.st_size == 32
            and path.read_text() == ticket
        )
    except OSError:
        return False


def hold(path, ticket):
    if not os.path.lexists(path):
        with path.open("x") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(ticket)
            out.flush()
            os.fsync(out.fileno())
    require(owns(path, ticket), "Maintenance hold belongs to another operation")


def unhold(path, ticket):
    require(owns(path, ticket), "Maintenance hold changed")
    path.unlink()


def previous_assignment(job):
    ticket = job["ticket"]
    require(re.fullmatch("[0-9a-f]{32}", ticket), "Unexpected replacement ticket")
    previous = read(STATE / (ticket + ".previous"))
    require(asset(previous) == job["old"], "Unexpected previous assignment")
    return previous


def roster_idle():
    require(not changing(BROKER / "maintenance"), "Roster change in progress")


def inventory():
    active = directory(BROKER / "assignments", None)
    candidates = [read(p) for p in (CONFIG / "candidates").glob("*.json")]
    # The original can disappear from the assignments during a failed reload.
    # Continue scanning it so recovery can require a current live review too.
    pending = STATE / "job.json"
    if pending.exists():
        job = load(pending)
        if job["phase"] in ("switching", "rolling-back") and not any(
            asset(d) == job["old"] for d in active.values()
        ):
            candidates.append(previous_assignment(job))
    assets = {asset(d): d for d in [*active.values(), *candidates]}
    return assets


def watch():
    path = STATE / "upstream.json"
    now = int(time.time())
    previous = (
        load(path) if path.exists() else {"checked": now - 30 * 86400, "notices": {}}
    )
    require(previous["checked"] <= now, "Check management host clock")
    incoming = advisories.upstream(previous["checked"] - 3600)
    old = previous["notices"]
    changes = {k: v for k, v in incoming.items() if old.get(k) != v}
    save(path, {"checked": now, "notices": {**old, **changes}, "changed": len(changes)})
    print("Upstream advisories for review", len(changes))
    for name, notice in changes.items():
        print(name, notice["project"])
    return 10 if changes else 0


def covers_kernel_and_browser(report):
    snap = report["snapshot"]
    return (
        bool(snap.get("kernel_source"))
        and ["linux", snap["kernel_source"]] in snap["sources"]
        and any(source == "chromium" for source, _ in snap["sources"])
        and not {"linux", "chromium"}.intersection(report["unmatched_sources"])
    )


def boot_matches_packages(snapshot):
    """A fallback boot can have a complete advisory scan and no reboot flag."""
    arch = snapshot.get("architecture")
    kernel = snapshot.get("kernel")
    packages = snapshot.get("packages")
    if (
        arch not in ("arm64", "amd64")
        or not isinstance(kernel, str)
        or not isinstance(packages, dict)
    ):
        return False
    # Only the Debian cloud and generic flavours used by the image workflow.
    match = re.fullmatch(
        r"[0-9][0-9a-zA-Z.+~]*(?:-[0-9][0-9a-zA-Z.+~]*)?-(?P<family>(?:cloud-)?"
        + arch
        + ")",
        kernel,
    )
    if not match:
        return False
    version = packages.get("linux-image-" + kernel)
    return bool(
        isinstance(version, str)
        and version
        and version == packages.get("linux-image-" + match["family"])
    )


def efi_matches_packages(snapshot):
    # Only Arm64 uses the specific cloud EFI layout checked by the probe.
    return snapshot.get("architecture") == "amd64" or (
        snapshot.get("architecture") == "arm64"
        and snapshot.get("efi_grub") == "matched"
        and bool(snapshot["packages"].get("grub-efi-arm64-signed"))
    )


def needs_review(report):
    snap = report["snapshot"]
    return bool(
        report["known_exploited"]
        or report["fixable"]
        or snap["reboot"]
        or not report["live"]
        or not covers_kernel_and_browser(report)
        or not boot_matches_packages(snap)
        or not efi_matches_packages(snap)
    )


def refresh(collect=None, *, assets=None):
    save(STATE / "refresh.json", {"complete": False})
    if assets is None:
        assets = inventory()
    require(
        assets and all(key == asset(desk) for key, desk in assets.items()),
        "Invalid scan targets",
    )
    tracker, kev, metadata = advisories.feeds()
    alerts = 0
    scanned = {}
    for key, desk in assets.items():
        path = STATE / (key + ".json")
        now = int(time.time())
        try:
            snapshot = (collect or remote)(desk, "inventory")
            collected = now
            live = True
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            if not path.exists():
                print(key[:12], "unreachable, no previous inventory", flush=True)
                alerts += 1
                continue
            previous = load(path)
            snapshot, collected = previous["snapshot"], previous["collected"]
            require(
                snapshot["asset"] == key
                and previous["fingerprint"] == fingerprint(previous)
                and 0 < collected <= previous["checked"] <= now,
                "Cached inventory belongs to a different assignment",
            )
            live = False
        matches = advisories.scan(snapshot, tracker, kev)
        report = dict(
            **metadata,
            **matches,
            collected=collected,
            checked=now,
            live=live,
            snapshot=snapshot,
        )
        report["fingerprint"] = fingerprint(report)
        save(path, report)
        scanned[key] = report["fingerprint"]
        alerts += needs_review(report)
        print(
            key[:12],
            "live" if live else "cached",
            "KEV",
            matches["known_exploited"],
            "fixable",
            matches["fixable"],
            "total",
            len(matches["findings"]),
            "reboot",
            snapshot["reboot"],
            "kernel selection matches",
            boot_matches_packages(snapshot),
            "Arm64 EFI",
            snapshot.get("efi_grub", "unchecked"),
            flush=True,
        )
    save(
        STATE / "refresh.json",
        {
            "complete": len(scanned) == len(assets),
            "checked": int(time.time()),
            "alerts": alerts,
            "scanned": scanned,
        },
    )
    return 10 if alerts else 0


def eligible(desk, release, expected, *, recovery_ticket=None):
    key = asset(desk)
    report = load(STATE / (key + ".json"))
    snap = report["snapshot"]
    last = load(STATE / "refresh.json")
    now = time.time()
    require(
        last["complete"] is True
        and isinstance(last.get("scanned"), dict)
        and last["scanned"].get(key) == report["fingerprint"]
        and report["live"] is True
        and type(last.get("checked")) is int
        and type(report["checked"]) is int
        and report["checked"] == report["collected"]
        and now - 86400 < report["checked"] <= last["checked"] <= now,
        "Need a fresh live scan",
    )
    require(
        covers_kernel_and_browser(report),
        "Missing running kernel or browser coverage",
    )
    require(
        boot_matches_packages(snap),
        "Booted kernel differs from the installed kernel selection",
    )
    require(
        efi_matches_packages(snap),
        "Arm64 EFI files missing or inconsistent with packages",
    )
    require(snap["release"] != "unlabelled", "No commissioned release label")
    marker = BROKER / "maintenance" / key
    if os.path.lexists(marker) or recovery_ticket is not None:
        pending = load(STATE / "job.json") if (STATE / "job.json").exists() else None
        require(
            pending
            and owns(marker, pending["ticket"])
            and (
                recovery_ticket is None
                and pending["phase"] == "switching"
                and pending["new"] == key
                or recovery_ticket is not None
                and pending["phase"] in ("switching", "rolling-back")
                and pending["old"] == key
                and pending["ticket"] == recovery_ticket
            ),
            "Candidate has an existing maintenance hold",
        )
    require(
        snap["reboot"] is False
        and report["known_exploited"] == 0
        and isinstance(report["findings"], list)
        and all(
            isinstance(f, dict) and f.get("known_exploited") is False
            for f in report["findings"]
        ),
        "KEV or reboot pending",
    )
    require(
        not any(f["fixed"] and f["urgency"] == "high" for f in report["findings"]),
        "High urgency fix pending",
    )
    require(
        snap["asset"] == asset(desk)
        and snap["release"] == release
        and fingerprint(report) == expected == report["fingerprint"],
        "Review inventory again",
    )
    require(remote(desk, "inventory") == snap, "Guest changed after scan")


def validate(old, new, desks):
    require(
        (old.provider, old.host, old.email, old.proxy)
        == (new.provider, new.host, new.email, new.proxy)
        and getattr(old, "application", "") == getattr(new, "application", "")
        and getattr(old, "owner", "") == getattr(new, "owner", ""),
        "Assignment scope changed",
    )
    if old.provider == "ec2":
        require(
            (old.region, old.account) == (new.region, new.account), "AWS scope changed"
        )
    for desk in desks.values():
        require(
            desk.peer != new.peer
            and not set(desk.identifiers).intersection(new.identifiers),
            "Replacement overlaps a commissioned machine",
        )


def schedule(name, release, expected, start):
    roster_idle()
    jobfile = STATE / "job.json"
    require(not jobfile.exists(), "Complete the current replacement first")
    require(re.fullmatch(r"[a-zA-Z0-9_-]+\.json", name), "Invalid assignment filename")
    old = read(BROKER / "assignments" / name)
    candidate = CONFIG / "candidates" / name
    new = read(candidate)
    desks = directory(BROKER / "assignments", None)
    validate(old, new, desks)
    require(
        not os.path.lexists(BROKER / "maintenance" / asset(old)),
        "Original is already blocked",
    )
    eligible(new, release, expected)
    require(start + 3600 > time.time(), "Start window expired")
    job = {
        "name": name,
        "old": asset(old),
        "new": asset(new),
        "release": release,
        "expected": expected,
        "start": start,
        "ticket": secrets.token_hex(16),
        "phase": "scheduled",
    }
    save(jobfile, job)
    print("Scheduled one replacement", job["old"][:12], "->", job["new"][:12])


def phase(job, value):
    job["phase"] = value
    save(STATE / "job.json", job)
    print(job["ticket"][:8], value, flush=True)


def finish(job, value):
    save(
        STATE / (job["ticket"] + ".json"),
        dict(job, phase=value, finished=int(time.time())),
    )
    (STATE / "job.json").unlink()
    print(value)


def reload_broker(desks):
    subprocess.run(
        ["systemctl", "restart", "dod-workspace.service"], check=True, timeout=60
    )
    invocation = subprocess.check_output(
        ["systemctl", "show", "-p", "InvocationID", "--value", "dod-workspace.service"],
        timeout=5,
        text=True,
    ).strip()
    require(re.fullmatch("[a-f0-9]{32}", invocation), "Missing broker invocation")
    expected = [invocation, *sorted(map(asset, desks.values()))]
    receipt = Path("/run/dod-workspace/loaded")
    for _ in range(50):
        try:
            if receipt.read_text().splitlines() == expected:
                subprocess.run(
                    ["systemctl", "is-active", "--quiet", "dod-workspace.service"],
                    check=True,
                    timeout=5,
                )
                return
        except FileNotFoundError:
            pass
        time.sleep(0.2)
    raise Refusal("Broker did not acknowledge the new assignments")


def rollback(release, expected):
    """Return from an interrupted switch only, with the original route verified."""
    job = load(STATE / "job.json")
    require(
        job["phase"] in ("switching", "rolling-back"), "Expected an interrupted switch"
    )
    ticket = job["ticket"]
    original = previous_assignment(job)
    current = BROKER / "assignments" / job["name"]
    candidate = CONFIG / "candidates" / job["name"]
    new = read(candidate)
    require(asset(new) == job["new"], "Candidate changed")
    marker = BROKER / "maintenance" / job["old"]
    other = BROKER / "maintenance" / job["new"]

    def check():
        roster_idle()
        require(
            owns(marker, ticket) and owns(other, ticket), "Missing replacement holds"
        )
        require(
            read(candidate) == new and previous_assignment(job) == original,
            "Rollback inputs changed",
        )
        eligible(original, release, expected, recovery_ticket=ticket)

    check()
    loaded = directory(current.parent, None)
    active = read(current)
    require(
        active in (original, new) and loaded.get(original.grant) == active,
        "Unexpected active assignment",
    )
    restored = dict(loaded)
    restored[original.grant] = original
    index(restored.values(), None)
    validate(original, new, restored)
    require(remote(new, "drain", ticket) == "idle", "Candidate is busy")
    require(remote(original, "drain", ticket) == "idle", "Original guest is busy")
    job["rollback_release"] = release
    job["rollback_review"] = expected
    phase(job, "rolling-back")
    check()
    require(
        read(current) == active and directory(current.parent, None) == loaded,
        "Assignments changed during rollback",
    )
    if active != original:
        save(
            current,
            dict(provider=original.provider, **asdict(original)),
            group=current.stat().st_gid,
        )
    require(
        directory(current.parent, None) == restored, "Original assignment not restored"
    )
    reload_broker(restored)
    require(remote(original, "drain", ticket) == "idle", "Original guest is busy")
    require(remote(new, "drain", ticket) == "idle", "Candidate is busy")
    check()
    require(
        read(current) == original
        and directory(current.parent, None) == restored
        and read(candidate) == new
        and owns(marker, ticket)
        and owns(other, ticket),
        "Assignments or holds changed during rollback",
    )
    roster_idle()
    require(
        remote(original, "release", ticket) == "available",
        "Original guest still blocked",
    )
    unhold(marker, ticket)
    finish(job, "restored")
    # Leave both candidate holds, the candidate file and the receipt for review.


def advance(action, reviewed=None):
    jobfile = STATE / "job.json"
    if action == "tick" and not jobfile.exists():
        return
    job = load(jobfile)
    name, ticket = job["name"], job["ticket"]
    current = BROKER / "assignments" / name
    candidate = CONFIG / "candidates" / name
    new = read(candidate)
    old = read(current)
    marker = BROKER / "maintenance" / job["old"]
    other = BROKER / "maintenance" / job["new"]
    require(asset(new) == job["new"], "Candidate changed")
    state = job["phase"]
    if state == "rolling-back":
        require(action == "tick", "Resume rollback")
        return
    roster_idle()
    if state == "switching":
        require(asset(old) in (job["old"], job["new"]), "Unexpected active machine")
    else:
        require(asset(old) == job["old"], "Original assignment changed")

    def check():
        eligible(new, job["release"], job["expected"])

    if action == "cancel":
        require(state != "switching", "Complete the pending switch")
        # Once cancellation begins the timer must never start a new drain,
        # even if an SSH reply is lost after one side has been released.
        if state != "cancelling":
            job["cancel_from"] = state
            phase(job, "cancelling")
        state = job["cancel_from"]
        if state in ("draining", "awaiting-route") and os.path.lexists(marker):
            require(owns(marker, ticket), "Cannot cancel another maintenance hold")
            require(
                remote(old, "release", ticket) == "available", "Guest still blocked"
            )
            unhold(marker, ticket)
        if state != "scheduled":
            require(
                remote(new, "release", ticket) == "available", "Candidate still blocked"
            )
        finish(job, "cancelled")
        return
    if action == "tick":
        if state == "scheduled":
            if time.time() < job["start"]:
                return
            require(time.time() < job["start"] + 3600, "Missed maintenance window")
            check()
            phase(job, "preparing")
            state = "preparing"
        if state == "preparing":
            require(time.time() < job["start"] + 3600, "Missed maintenance window")
            require(remote(new, "drain", ticket) == "idle", "Candidate is busy")
            check()
            # Do not block broker wake for a stopped or unreachable original.
            remote(old, "inventory")
            phase(job, "draining")
            state = "draining"
        if state == "draining":
            hold(marker, ticket)
            if remote(old, "drain", ticket) == "idle":
                phase(job, "awaiting-route")
        return

    require(
        action == "switch" and state in ("awaiting-route", "switching"),
        "Wait for the drained desktop and verify the proxy change",
    )
    require(owns(marker, ticket), "Missing maintenance hold")
    if reviewed:
        eligible(new, job["release"], reviewed)
        job["expected"] = reviewed
        save(jobfile, job)
    check()
    require(remote(new, "drain", ticket) == "idle", "Candidate is busy")
    if asset(old) == job["old"]:
        validate(old, new, directory(current.parent, None))
        require(remote(old, "drain", ticket) == "idle", "Original guest is busy")
        phase(job, "switching")
        require(
            read(current) == old and read(candidate) == new,
            "Assignments changed during switch",
        )
        hold(other, ticket)
        save(STATE / (ticket + ".previous"), dict(provider=old.provider, **asdict(old)))
        save(
            current,
            dict(provider=new.provider, **asdict(new)),
            group=current.stat().st_gid,
        )
    desks = directory(current.parent, None)
    require(desks.get(new.grant) == new, "Unexpected replacement")
    require(owns(other, ticket), "Missing replacement hold")
    original = previous_assignment(job)
    roster_idle()
    reload_broker(desks)
    # Reload can take a minute. Recheck the exact guest and the loaded set
    # before the last action that can admit a session on the replacement.
    require(remote(original, "drain", ticket) == "idle", "Original guest is busy")
    require(remote(new, "drain", ticket) == "idle", "Candidate is busy")
    check()
    roster_idle()
    require(
        owns(marker, ticket)
        and owns(other, ticket)
        and previous_assignment(job) == original
        and read(candidate) == new
        and directory(current.parent, None) == desks,
        "Assignment or maintenance state changed during reload",
    )
    require(remote(new, "release", ticket) == "available", "Replacement still blocked")
    unhold(other, ticket)
    finish(job, "switched")
    # Keep the old guest blocked permanently. Never delete either VM.
    candidate.unlink()


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(required=True, dest="command")
    for op in ("refresh", "watch", "status", "tick"):
        commands.add_parser(op)
    commands.add_parser("cancel").add_argument(
        "--original-route", required=True, action="store_true"
    )
    plan = commands.add_parser("schedule")
    plan.add_argument("name", help="Assignment and candidate basename, including .json")
    plan.add_argument("release")
    plan.add_argument("expected", help="Reviewed candidate inventory fingerprint")
    plan.add_argument("--start", type=int, required=True, help="Unix time in seconds")
    switch = commands.add_parser("switch")
    switch.add_argument("--route-verified", required=True, action="store_true")
    switch.add_argument(
        "--reviewed", help="Approve a changed report after a fresh review"
    )
    restore = commands.add_parser(
        "rollback", help="Restore the original after an interrupted switch"
    )
    restore.add_argument("--original-route", required=True, action="store_true")
    restore.add_argument("release", help="Reviewed original release")
    restore.add_argument("expected", help="Reviewed original inventory fingerprint")
    args = cli.parse_args()
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.command == "refresh":
            return refresh()
        if args.command == "watch":
            return watch()
        if args.command == "status":
            last = STATE / "refresh.json"
            if not last.exists() or not load(last)["complete"]:
                print("Latest scan missing or incomplete")
            elif time.time() - load(last)["checked"] >= 86400:
                print("Package scan overdue")
            upstream = STATE / "upstream.json"
            if (
                not upstream.exists()
                or time.time() - load(upstream)["checked"] >= 86400
            ):
                print("Upstream advisory check missing or overdue")
            else:
                print("Upstream notices retained", len(load(upstream)["notices"]))
            if (STATE / "job.json").exists():
                job = load(STATE / "job.json")
                print(
                    "Job", job["phase"], job["start"], job["old"][:12], job["new"][:12]
                )
            for key in inventory():
                path = STATE / (key + ".json")
                if not path.exists():
                    print(key[:12], "not inventoried")
                    continue
                data = load(path)
                print(
                    key[:12],
                    data["snapshot"]["release"],
                    "live" if data["live"] else "cached",
                    "collected",
                    data["collected"],
                    "checked",
                    data["checked"],
                    "KEV",
                    data["known_exploited"],
                    "fixable",
                    data["fixable"],
                    "kernel selection matches",
                    boot_matches_packages(data["snapshot"]),
                    "Arm64 EFI",
                    data["snapshot"].get("efi_grub", "unchecked"),
                    "fingerprint",
                    data["fingerprint"],
                )
        elif args.command == "rollback":
            rollback(args.release, args.expected)
        elif args.command == "schedule":
            schedule(args.name, args.release, args.expected, args.start)
        else:
            advance(args.command, getattr(args, "reviewed", None))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Refusal as error:
        sys.exit(str(error))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as error:
        sys.exit(
            f"Maintenance failed ({type(error).__name__}). Check inventory and holds."
        )
